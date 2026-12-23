#!/usr/bin/env python3
"""Precompute close approaches for every object on the live page.

Reads docs/data/sats.json (public CelesTrak element sets only), propagates every object over the
next WINDOW hours with SGP4, finds every pair that passes within MAX_MISS_KM, and writes
docs/data/passes.json with the closest few passes per object. The page shows that list the moment
an object is selected, so nobody has to wait for the in-browser search.

Method (all pairs, no altitude shortcut):
  1. Positions and velocities of all objects every STEP_S seconds (vectorised SGP4).
  2. At every step a KD-tree finds all pairs closer than R_KM. R_KM is large enough that any pass
     closer than CAND_KM shows up at the step nearest to it, even at head-on speeds up to 20 km/s:
     sqrt(CAND_KM^2 + (20 * STEP_S / 2)^2).
  3. For each such pair the straight-line relative motion over the half-step on either side of
     the sample gives a time of closest approach inside that interval (so each pass is found at
     one step only), and pairs whose straight-line miss distance is above CAND_KM are dropped.
  4. Each candidate is refined with Newton steps on real SGP4 states (time of closest approach,
     miss distance, relative speed at that time).
  5. Pairs that move together (relative speed under 0.3 km/s and within 200 km for at least half
     of the window: docked modules, visiting vehicles, a Starlink train, neighbours in the
     geostationary belt) are counted, not listed.

Differences from the in-browser search (docs/worker.js): this window is 24 h instead of 12 h, it
lists passes under MAX_MISS_KM (20 km) instead of 200 km, it compares every pair instead of one
object against the rest, and a slow pass (relative speed under 0.3 km/s) that is not co-moving is
not listed. Element sets are public data with errors of kilometres; a pass at 5 km here is not a
warning.

Run:  python tools/build_passes.py docs/data/sats.json --out docs/data/passes.json
              [--previous old_passes.json] [--hours 24] [--step 20] [--t0 2026-12-23T08:00:00]
Needs numpy, scipy and sgp4 (pip install numpy scipy sgp4). Exit code 0 = file written and checked.
"""
import argparse, json, os, sys, time
from datetime import datetime, timezone

import numpy as np

MAX_MISS_KM = 5.0         # a pass closer than this is listed (the usual screening distance)
TOP_K = 6                 # passes kept per object
CAND_MARGIN_KM = 3.0      # straight-line candidate threshold above MAX_MISS_KM (curvature error is below 1 km)
VMAX_KMS = 20.0           # fastest relative speed assumed when sizing the pair radius
MIN_VREL_KMS = 0.3        # slower than this and near for half the window = moving together
COMOVE_KM = 200.0
CHUNK = 60                # time steps propagated at once (memory)
MAX_CANDIDATES = 3_000_000
SECONDS_PER_DAY = 86400.0


def parse_utc(s):
    d = datetime.fromisoformat(str(s).replace("Z", ""))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def load_satrecs(objects):
    from sgp4.api import Satrec
    from sgp4 import omm
    sats, keep = [], []
    for k, o in enumerate(objects):
        f = dict(o)
        f.update(EPHEMERIS_TYPE=0, CLASSIFICATION_TYPE="U", ELEMENT_SET_NO=999, REV_AT_EPOCH=1)
        try:
            s = Satrec()
            omm.initialize(s, f)
        except Exception:
            continue
        sats.append(s); keep.append(k)
    return sats, keep


def refine(sa, sb, jd0, fr0, t, t_lo, t_hi):
    """Newton iterations on the time of closest approach using real SGP4 states.
    Returns (t, miss_km, vrel_kms) or None. t is seconds after the start time."""
    for _ in range(4):
        fr = fr0 + t / SECONDS_PER_DAY
        ea, ra, va = sa.sgp4(jd0, fr)
        eb, rb, vb = sb.sgp4(jd0, fr)
        if ea or eb:
            return None
        dr = (rb[0] - ra[0], rb[1] - ra[1], rb[2] - ra[2])
        dv = (vb[0] - va[0], vb[1] - va[1], vb[2] - va[2])
        vv = dv[0] * dv[0] + dv[1] * dv[1] + dv[2] * dv[2]
        if vv < 1e-12:
            return None
        dt = -(dr[0] * dv[0] + dr[1] * dv[1] + dr[2] * dv[2]) / vv
        t += dt
        if abs(dt) < 0.02:
            break
    if not (t_lo <= t <= t_hi):
        return None
    fr = fr0 + t / SECONDS_PER_DAY
    ea, ra, va = sa.sgp4(jd0, fr)
    eb, rb, vb = sb.sgp4(jd0, fr)
    if ea or eb:
        return None
    d = ((rb[0] - ra[0]) ** 2 + (rb[1] - ra[1]) ** 2 + (rb[2] - ra[2]) ** 2) ** 0.5
    vrel = ((vb[0] - va[0]) ** 2 + (vb[1] - va[1]) ** 2 + (vb[2] - va[2]) ** 2) ** 0.5
    return t, d, vrel


def build(doc, hours=24.0, step=20.0, t0=None, max_miss=MAX_MISS_KM, top_k=TOP_K, max_seconds=900, log=print):
    from scipy.spatial import cKDTree
    from sgp4.api import SatrecArray, jday

    started = time.time()
    objects = doc["objects"]
    sats, keep = load_satrecs(objects)
    n = len(sats)
    ids = np.array([objects[k]["NORAD_CAT_ID"] for k in keep], dtype=np.int64)
    arr = SatrecArray(sats)
    t0 = t0 or datetime.now(timezone.utc).replace(microsecond=0)
    jd0, fr0 = jday(t0.year, t0.month, t0.day, t0.hour, t0.minute, t0.second + t0.microsecond / 1e6)
    n_steps = int(hours * 3600 / step) + 1
    t_end = (n_steps - 1) * step
    half = step / 2.0
    cand_km = max_miss + CAND_MARGIN_KM
    r_km = (cand_km ** 2 + (VMAX_KMS * half) ** 2) ** 0.5
    log(f"{n} objects, {n_steps} steps of {step:g} s, pair radius {r_km:.0f} km")

    cand = []                # arrays of (i, j, t_linear_seconds)
    slow_codes = []          # pairs within COMOVE_KM moving slowly relative to each other, per step
    n_cand = 0
    n_pairs_seen = 0
    for c0 in range(0, n_steps, CHUNK):
        ks = np.arange(c0, min(n_steps, c0 + CHUNK))
        e, r, v = arr.sgp4(np.full(len(ks), jd0), fr0 + ks * step / SECONDS_PER_DAY)
        for q, k in enumerate(ks):
            P = r[:, q, :]; V = v[:, q, :]
            ok = (e[:, q] == 0) & np.isfinite(P).all(axis=1)
            idx = np.flatnonzero(ok)
            if len(idx) < 2:
                continue
            pr = cKDTree(P[idx]).query_pairs(r_km, output_type="ndarray")
            if not len(pr):
                continue
            n_pairs_seen += len(pr)
            a = idx[pr[:, 0]]; b = idx[pr[:, 1]]
            dr = P[b] - P[a]; dv = V[b] - V[a]
            vv = np.einsum("ij,ij->i", dv, dv)
            slow = vv < MIN_VREL_KMS ** 2
            if slow.any():
                near = slow & (np.einsum("ij,ij->i", dr, dr) < COMOVE_KM ** 2)
                if near.any():
                    slow_codes.append(a[near].astype(np.int64) * n + b[near])
            fast = ~slow
            a, b, dr, dv, vv = a[fast], b[fast], dr[fast], dv[fast], vv[fast]
            if not len(a):
                continue
            tau = -np.einsum("ij,ij->i", dr, dv) / vv
            inside = (tau >= -half) & (tau < half)
            if not inside.any():
                continue
            a, b, dr, dv, tau = a[inside], b[inside], dr[inside], dv[inside], tau[inside]
            dmin = np.linalg.norm(dr + dv * tau[:, None], axis=1)
            sel = dmin < cand_km
            if sel.any():
                cand.append(np.column_stack([a[sel], b[sel], k * step + tau[sel]]))
                n_cand += int(sel.sum())
                if n_cand > MAX_CANDIDATES:
                    raise RuntimeError(f"more than {MAX_CANDIDATES} candidate passes; refusing to continue")
        if time.time() - started > max_seconds:
            raise RuntimeError(f"stopped after {max_seconds} s (screening was at step {int(ks[-1])} of {n_steps})")
        if (c0 // CHUNK) % 10 == 0:
            log(f"  step {int(ks[-1])}/{n_steps}, {n_cand} candidates, {time.time() - started:.0f} s")
    screened = time.time() - started

    # moving together: near and slow for at least half of the steps
    comove = set()
    if slow_codes:
        codes, counts = np.unique(np.concatenate(slow_codes), return_counts=True)
        for code in codes[counts >= n_steps / 2.0]:
            comove.add((int(code // n), int(code % n)))
    co_count = {}
    for a, b in comove:
        co_count[int(ids[a])] = co_count.get(int(ids[a]), 0) + 1
        co_count[int(ids[b])] = co_count.get(int(ids[b]), 0) + 1

    # refine the candidates and keep the best pass per pair
    best = {}
    if cand:
        C = np.concatenate(cand)
        log(f"refining {len(C)} candidate passes")
        for a, b, t in C:
            a = int(a); b = int(b)
            if (a, b) in comove:
                continue
            res = refine(sats[a], sats[b], jd0, fr0, float(t), 0.0, t_end)
            if res is None:
                continue
            tt, d, vrel = res
            if d > max_miss or vrel < MIN_VREL_KMS:
                continue
            old = best.get((a, b))
            if old is None or d < old[1]:
                best[(a, b)] = (tt, d, vrel)

    per = {}
    t0_unix = t0.timestamp()
    for (a, b), (tt, d, vrel) in best.items():
        tca = int(round(t0_unix + tt))
        per.setdefault(int(ids[a]), []).append([int(ids[b]), tca, round(d, 2), round(vrel, 2)])
        per.setdefault(int(ids[b]), []).append([int(ids[a]), tca, round(d, 2), round(vrel, 2)])
    for k in per:
        per[k].sort(key=lambda x: x[2])
        per[k] = per[k][:top_k]

    out = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sats_generated_utc": doc.get("generated_utc"),
        "t0_utc": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_h": hours, "step_s": step, "max_miss_km": max_miss, "top_k": top_k,
        "objects": n, "pairs": len(best), "comoving_pairs": len(comove),
        "seconds": round(time.time() - started, 1),
        "p": {str(k): v for k, v in per.items()},
        "co": {str(k): v for k, v in co_count.items()},
    }
    log(f"{len(best)} passes under {max_miss:g} km, {len(comove)} moving-together pairs, "
        f"screening {screened:.0f} s, total {time.time() - started:.0f} s")
    return out


def check(doc, n_sats=None, previous=None, now=None):
    """Problems with a passes document (empty list = fine)."""
    bad = []
    now = now or datetime.now(timezone.utc)
    for k in ("generated_utc", "t0_utc", "window_h", "max_miss_km", "objects", "pairs", "p", "co"):
        if k not in doc:
            bad.append(f"missing field {k}")
    if bad:
        return bad
    if not isinstance(doc["p"], dict):
        return ["p is not an object"]
    age_h = (now - parse_utc(doc["generated_utc"])).total_seconds() / 3600
    if age_h > 2 or age_h < -0.1:
        bad.append(f"generated_utc is {age_h:.1f} h from now")
    if n_sats is not None and doc["objects"] < 0.9 * n_sats:
        bad.append(f"only {doc['objects']} of {n_sats} objects were propagated")
    if doc["pairs"] < 1:
        bad.append("no passes at all (a real catalogue always has some)")
    t0 = parse_utc(doc["t0_utc"]).timestamp(); t1 = t0 + doc["window_h"] * 3600
    for oid, lst in doc["p"].items():
        if len(lst) > doc.get("top_k", 99):
            bad.append(f"{oid}: too many passes"); break
        for row in lst:
            if len(row) != 4 or not (t0 - 1 <= row[1] <= t1 + 1) or not (0 <= row[2] <= doc["max_miss_km"] + 1e-6) or row[3] < 0:
                bad.append(f"{oid}: malformed pass {row}"); break
        if bad and bad[-1].startswith(oid):
            break
    if isinstance(previous, dict) and previous.get("pairs", 0) >= 50 and doc["pairs"] < 0.4 * previous["pairs"]:
        bad.append(f"passes fell from {previous['pairs']} to {doc['pairs']} (more than 60%)")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sats"); ap.add_argument("--out", default="docs/data/passes.json")
    ap.add_argument("--previous"); ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--step", type=float, default=20.0); ap.add_argument("--t0")
    ap.add_argument("--max-miss", type=float, default=MAX_MISS_KM)
    ap.add_argument("--max-seconds", type=float, default=900)
    a = ap.parse_args()
    doc = json.load(open(a.sats))
    t0 = parse_utc(a.t0) if a.t0 else None
    out = build(doc, a.hours, a.step, t0, a.max_miss, TOP_K, a.max_seconds)
    prev = None
    if a.previous and os.path.exists(a.previous):
        try:
            prev = json.load(open(a.previous))
        except Exception:
            prev = None
    problems = check(out, n_sats=len(doc["objects"]), previous=prev, now=None if not a.t0 else parse_utc(out["generated_utc"]))
    if problems:
        print("passes file refused:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    os.replace(tmp, a.out)
    print(f"wrote {a.out}: {out['pairs']} passes, {os.path.getsize(a.out) / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
