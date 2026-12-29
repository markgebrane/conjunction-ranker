#!/usr/bin/env python3
"""How good are the archived close-approach predictions? Two measurements, both offline.

Input: a folder of pred-*.parquet files (tools/archive_predictions.py) and a folder of the public
element-set dataset (elsets-*.parquet, tools/append_elsets.py). No network, no download.

Events. The same pass is predicted by every run whose window contains it, at shorter and shorter
lead time. Rows of one pair whose predicted times of closest approach lie within --tol-s of each
other are one event.

1. Does the prediction survive?  (archive only)
   The last run before the pass (lead under --ref-max-lead-h) either still lists it or it does not.
   For each lead-time bin: the share of predictions whose pass was still listed in the last run,
   and how far its predicted miss distance and time moved by then. A pass listed at 20 h that has
   vanished by 2 h was not a real near miss.

2. How close was it really?  (archive + later element sets)
   For each event, take for both objects the element set whose epoch is nearest to the time of
   closest approach, within --window-h, and which is STRICTLY NEWER than the one the last
   prediction used (otherwise the check would compare a prediction with itself). Propagate both to
   the pass and find the closest approach again. Compare each earlier prediction with that.

What this does not prove (printed again at the end of every report):
 - The later estimate is another SGP4 propagation of public element sets, good to about 1 km near
   its epoch. Differences below that cannot be told apart. It is not ground truth.
 - Only passes predicted under the screening distance are checked, so a pass the screening missed
   is invisible here (this measures precision, not recall). The passes job also keeps only the
   closest pass of each pair per run, so a pair that meets twice in a window lists only one of the
   two passes in a given run.
 - Predicted-close passes are selected for being close, so on average the later estimate comes out
   farther away (regression to the mean). This lowers the "still under X km" share even for a
   perfect predictor of the noise-free case. Read it as a floor.
 - Only events whose objects got a newer element set are scored. Starlink and active satellites
   are updated far more often than debris, so the scored sample leans towards them; the report
   splits the coverage by class.

Run:  python tools/evaluate_predictions.py pred_dir elsets_dir [--json report.json]
Needs numpy, pyarrow, sgp4. Exit code 0 = report written, 1 = nothing to evaluate.
"""
import argparse, glob, json, os, sys
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LEAD_EDGES_H = [0, 3, 6, 9, 12, 15, 18, 21, 24.0001]
PAYLOAD = {"starlink", "active", "station"}
MIN_N = 20          # a bin with fewer scored predictions prints no statistics


def load_predictions(pred_dir):
    import pyarrow.parquet as pq
    parts, meta = [], {}
    for fn in sorted(glob.glob(os.path.join(pred_dir, "pred-*.parquet"))):
        t = pq.read_table(fn)
        if t.num_rows == 0:
            continue
        m = {k.decode(): v.decode() for k, v in (t.schema.metadata or {}).items()}
        meta = m or meta
        parts.append({
            "a": t.column("a").to_numpy(), "b": t.column("b").to_numpy(), "tca": t.column("tca").to_numpy(),
            "t0": t.column("t0").to_numpy(), "miss": t.column("miss_km").to_numpy().astype(np.float64),
            "vrel": t.column("vrel_kms").to_numpy().astype(np.float64),
            "ea": t.column("epoch_a").to_numpy(), "eb": t.column("epoch_b").to_numpy(),
            "cls_a": np.array(t.column("cls_a").to_pylist(), dtype=object),
            "cls_b": np.array(t.column("cls_b").to_pylist(), dtype=object),
            "trunc": t.column("trunc").to_numpy(zero_copy_only=False)})
    if not parts:
        return None, meta
    P = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    key = np.stack([P["a"], P["b"], P["tca"], P["t0"]], axis=1)
    _, first = np.unique(key, axis=0, return_index=True)           # the same run archived twice counts once
    first.sort()
    return {k: v[first] for k, v in P.items()}, meta


def cluster_events(a, b, tca, tol_s=900):
    """Event id per row: same pair and predicted times within tol_s of the previous row's."""
    order = np.lexsort((tca, b, a))
    sa, sb, st = a[order], b[order], tca[order]
    new = np.ones(len(a), dtype=bool)
    new[1:] = (sa[1:] != sa[:-1]) | (sb[1:] != sb[:-1]) | ((st[1:] - st[:-1]) > tol_s)
    ev_sorted = np.cumsum(new) - 1
    ev = np.empty(len(a), dtype=np.int64)
    ev[order] = ev_sorted
    return ev


def lead_bin(lead_h):
    return np.clip(np.searchsorted(LEAD_EDGES_H, lead_h, side="right") - 1, 0, len(LEAD_EDGES_H) - 2)


def bin_label(i):
    lo, hi = LEAD_EDGES_H[i], LEAD_EDGES_H[i + 1]
    return f"{lo:g}-{min(hi, 24):g} h"


def group_of(ca, cb):
    return "payload" if (ca in PAYLOAD and cb in PAYLOAD) else "involves debris/rocket/analyst/unknown"


PAIR_CLASSES = ("starlink-starlink", "other-payload", "involves-debris")


def pair_class(ca, cb):
    """starlink-starlink pairs share an orbital shell and element-set cadence, so they behave unlike the rest."""
    if ca == "starlink" and cb == "starlink":
        return PAIR_CLASSES[0]
    return PAIR_CLASSES[1] if (ca in PAYLOAD and cb in PAYLOAD) else PAIR_CLASSES[2]


def load_elsets(elsets_dir, ids):
    """norad id -> (epochs seconds sorted, rows) for the wanted ids only."""
    import pyarrow.parquet as pq
    import pyarrow.compute as pc
    import pyarrow as pa
    cols = ["norad_id", "epoch", "mean_motion", "eccentricity", "inclination", "ra_of_asc_node", "arg_of_pericenter",
            "mean_anomaly", "bstar", "mean_motion_dot", "mean_motion_ddot"]
    out = {}
    id_arr = pa.array(sorted(ids), type=pa.int64())
    chunks = []
    for fn in sorted(glob.glob(os.path.join(elsets_dir, "elsets-*.parquet"))):
        t = pq.read_table(fn, columns=cols)
        t = t.filter(pc.is_in(t.column("norad_id"), value_set=id_arr))
        if t.num_rows:
            chunks.append(t)
    if not chunks:
        return out
    t = pa.concat_tables(chunks)
    nid = t.column("norad_id").to_numpy()
    ep = t.column("epoch").cast(pa.int64()).to_numpy() / 1e6
    data = {c: t.column(c).to_numpy() for c in cols[2:]}
    order = np.lexsort((ep, nid))
    nid, ep = nid[order], ep[order]
    data = {c: v[order] for c, v in data.items()}
    bounds = np.flatnonzero(np.r_[True, nid[1:] != nid[:-1], True])
    for i in range(len(bounds) - 1):
        lo, hi = bounds[i], bounds[i + 1]
        out[int(nid[lo])] = (ep[lo:hi], {c: v[lo:hi] for c, v in data.items()})
    return out


def make_satrec(oid, epoch_s, row, k):
    from sgp4.api import Satrec
    from sgp4 import omm
    f = {"OBJECT_NAME": str(oid), "OBJECT_ID": "2000-001A", "NORAD_CAT_ID": int(oid),
         "EPOCH": datetime.fromtimestamp(epoch_s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f"),
         "MEAN_MOTION": float(row["mean_motion"][k]), "ECCENTRICITY": float(row["eccentricity"][k]),
         "INCLINATION": float(row["inclination"][k]), "RA_OF_ASC_NODE": float(row["ra_of_asc_node"][k]),
         "ARG_OF_PERICENTER": float(row["arg_of_pericenter"][k]), "MEAN_ANOMALY": float(row["mean_anomaly"][k]),
         "BSTAR": float(row["bstar"][k]), "MEAN_MOTION_DOT": float(row["mean_motion_dot"][k]),
         "MEAN_MOTION_DDOT": float(row["mean_motion_ddot"][k]),
         "EPHEMERIS_TYPE": 0, "CLASSIFICATION_TYPE": "U", "ELEMENT_SET_NO": 999, "REV_AT_EPOCH": 1}
    s = Satrec()
    omm.initialize(s, f)
    return s


def pick_elset(elsets, oid, tca, newer_than, window_s):
    """Index of the element set nearest to tca with epoch > newer_than and within window_s, or None."""
    e = elsets.get(oid)
    if e is None:
        return None
    ep = e[0]
    ok = np.flatnonzero((ep > newer_than + 1.0) & (np.abs(ep - tca) <= window_s))
    if not len(ok):
        return None
    return int(ok[np.argmin(np.abs(ep[ok] - tca))])


def realised(sa, sb, tca):
    """(offset_s, miss_km) of the closest approach near tca from two satrecs, or None."""
    import build_passes as B
    from sgp4.api import jday
    d = datetime.fromtimestamp(tca, timezone.utc)
    jd0, fr0 = jday(d.year, d.month, d.day, d.hour, d.minute, d.second)
    r = B.refine(sa, sb, jd0, fr0, 0.0, -900.0, 900.0)
    if r is not None:
        return r[0], r[1]
    best = None                                              # fallback: coarse scan, then refine around the minimum
    for t in np.arange(-900.0, 900.0 + 1e-9, 5.0):
        fr = fr0 + t / 86400.0
        ea, ra, va = sa.sgp4(jd0, fr); eb, rb, vb = sb.sgp4(jd0, fr)
        if ea or eb:
            continue
        dd = ((rb[0] - ra[0]) ** 2 + (rb[1] - ra[1]) ** 2 + (rb[2] - ra[2]) ** 2) ** 0.5
        if best is None or dd < best[1]:
            best = (float(t), dd)
    if best is None:
        return None
    r = B.refine(sa, sb, jd0, fr0, best[0], best[0] - 10.0, best[0] + 10.0)
    return (r[0], r[1]) if r is not None else best


def stats(x):
    x = np.asarray(x, dtype=np.float64)
    return {"median": float(np.median(x)), "p90": float(np.percentile(x, 90))}


def evaluate(pred_dir, elsets_dir=None, tol_s=900, ref_max_lead_h=4.0, window_h=12.0, thresholds=(5.0, 10.0), log=print, only=None, min_newer_h=0.0, vrel_min=None, vrel_max=None, gate=None, gate_asset_d=1.0, gate_debris_d=4.5):
    if gate not in (None, "inside", "outside"):
        raise ValueError("gate must be 'inside' or 'outside'")
    if only is not None and only not in PAIR_CLASSES:
        raise ValueError(f"only must be one of {PAIR_CLASSES}")
    P, meta = load_predictions(pred_dir)
    if P is None:
        return None
    n_rows = len(P["a"])
    lead_s = (P["tca"] - P["t0"]).astype(np.float64)
    lead_h = lead_s / 3600.0
    ev = cluster_events(P["a"], P["b"], P["tca"], tol_s)
    n_ev = int(ev.max()) + 1
    run_t0 = np.unique(P["t0"])
    ref_lead = ref_max_lead_h * 3600.0

    # per event: reference row = prediction with the shortest lead that is still under ref_lead
    cand = lead_s <= ref_lead
    ref_row = np.full(n_ev, -1, dtype=np.int64)
    idx = np.flatnonzero(cand)
    if len(idx):
        o = idx[np.lexsort((lead_s[idx], ev[idx]))]
        first = np.r_[True, ev[o][1:] != ev[o][:-1]]
        ref_row[ev[o][first]] = o[first]
    # last row of every event (shortest lead overall) and its time, for events with no reference
    o_all = np.lexsort((lead_s, ev))
    first_all = np.r_[True, ev[o_all][1:] != ev[o_all][:-1]]
    last_row = np.full(n_ev, -1, dtype=np.int64)
    last_row[ev[o_all][first_all]] = o_all[first_all]
    ev_tca = np.where(ref_row >= 0, P["tca"][np.maximum(ref_row, 0)], P["tca"][last_row])
    # did a run exist in the window before the pass, one that could have listed it?
    k = np.searchsorted(run_t0, ev_tca, side="right") - 1
    had_final_run = (k >= 0) & (run_t0[np.maximum(k, 0)] >= ev_tca - ref_lead)
    listed_final = had_final_run & (ref_row >= 0)
    # The passes job keeps only the closest pass of each pair per run. If the pair is listed in a late run
    # with a different pass, this event was displaced by a closer one: it did not vanish, so it is not
    # counted as a failed prediction.
    pair_runs = set(zip(P["a"].tolist(), P["b"].tolist(), P["t0"].tolist()))
    displaced = np.zeros(n_ev, dtype=bool)
    first_row = np.full(n_ev, -1, dtype=np.int64)
    first_row[ev[::-1]] = np.arange(len(ev))[::-1]
    for e_id in np.flatnonzero(had_final_run & ~listed_final):
        r0 = first_row[e_id]
        a0, b0, tc = int(P["a"][r0]), int(P["b"][r0]), ev_tca[e_id]
        lo = np.searchsorted(run_t0, tc - ref_lead, side="left"); hi = np.searchsorted(run_t0, tc, side="right")
        displaced[e_id] = any((a0, b0, int(t)) in pair_runs for t in run_t0[lo:hi])
    # Crowding: the passes job lists at most top_k passes per object. If an object's list in the last run was
    # already full without this pass, a missing pass may simply have been pushed out by closer ones, so it says
    # nothing about the prediction. Such events are left out of the 'still listed' share (kept for scoring).
    top_k = int(float(meta.get("top_k", 0) or 0))
    crowded = np.zeros(n_ev, dtype=bool)
    if top_k > 0:
        cnt = {}
        for t0v, av, bv in zip(P["t0"].tolist(), P["a"].tolist(), P["b"].tolist()):
            cnt[(t0v, av)] = cnt.get((t0v, av), 0) + 1
            cnt[(t0v, bv)] = cnt.get((t0v, bv), 0) + 1
        for e_id in np.flatnonzero(had_final_run):
            r0 = first_row[e_id]
            run_k = int(run_t0[k[e_id]])
            in_k = (int(P["a"][r0]), int(P["b"][r0]), run_k) in pair_runs
            for o in (int(P["a"][r0]), int(P["b"][r0])):
                if cnt.get((run_k, o), 0) - (1 if in_k else 0) >= top_k:
                    crowded[e_id] = True
    judged_surv = had_final_run & ~displaced & ~crowded
    log(f"{n_rows} predictions in {len(run_t0)} runs, {n_ev} events; {int(had_final_run.sum())} had a run in their last "
        f"{ref_max_lead_h:g} h, {int(listed_final.sum())} of those were still listed there, {int(displaced.sum())} were "
        f"displaced by a closer pass of the same pair")

    row_ok = had_final_run[ev]                                 # rows of events that can be scored
    row_ok_surv = judged_surv[ev]                              # rows of events whose survival can be judged
    row_surv = listed_final[ev]
    ref_miss = np.where(ref_row >= 0, P["miss"][np.maximum(ref_row, 0)], np.nan)
    ref_tca = np.where(ref_row >= 0, P["tca"][np.maximum(ref_row, 0)], np.nan)
    far = lead_s > ref_lead                                    # rows made well before the last run
    groups = np.array([group_of(x, y) for x, y in zip(P["cls_a"], P["cls_b"])], dtype=object)
    ev_group = np.empty(n_ev, dtype=object)
    ev_group[ev] = groups
    pair_cls = np.array([pair_class(x, y) for x, y in zip(P["cls_a"], P["cls_b"])], dtype=object)
    ev_pair = np.empty(n_ev, dtype=object)
    ev_pair[ev] = pair_cls
    rowsel = np.ones(n_rows, dtype=bool) if only is None else (pair_cls == only)   # the table below covers these rows only
    if vrel_min is not None:
        rowsel &= P["vrel"] >= vrel_min       # relative speed at the pass, km/s: slow co-orbiting pairs vs fast crossings
    if vrel_max is not None:
        rowsel &= P["vrel"] < vrel_max
    # The risk code does not trust Pc when an element set is older than 1 day (assets) or 4.5 days (debris).
    # 'inside' = both objects' sets, at the predicted pass, are within those limits. Unknown epoch counts as outside.
    pay_a = np.array([c in PAYLOAD for c in P["cls_a"]], dtype=bool); pay_b = np.array([c in PAYLOAD for c in P["cls_b"]], dtype=bool)
    age_a = (P["tca"] - P["ea"]) / 86400.0; age_b = (P["tca"] - P["eb"]) / 86400.0
    inside = (P["ea"] > 0) & (P["eb"] > 0) & (age_a <= np.where(pay_a, gate_asset_d, gate_debris_d)) & (age_b <= np.where(pay_b, gate_asset_d, gate_debris_d))
    if gate == "inside":
        rowsel &= inside
    elif gate == "outside":
        rowsel &= ~inside

    report = {"meta": meta, "predictions": int(n_rows), "events": n_ev, "runs": int(len(run_t0)),
              "events_judged": int(had_final_run.sum()), "events_listed_in_last_run": int(listed_final.sum()),
              "events_displaced": int(displaced.sum()), "events_crowded": int(crowded.sum()),
              "ref_max_lead_h": ref_max_lead_h, "tol_s": tol_s, "bins": [], "coverage": {}}

    bins = lead_bin(lead_h)
    # ---- 2. realised miss ----
    real_miss = np.full(n_ev, np.nan); real_tca = np.full(n_ev, np.nan); real_gap_h = np.full(n_ev, np.nan)
    used_age_h = np.full(n_ev, np.nan)       # how old the element sets behind the prediction were at the pass
    newer_min_h = np.full(n_ev, np.nan); newer_max_h = np.full(n_ev, np.nan)   # how much newer the scoring sets are
    cov = {"events_judged": int(had_final_run.sum()), "no_newer_elset": 0, "scored": 0, "no_epoch": 0, "sgp4_failed": 0}
    if elsets_dir and os.path.isdir(elsets_dir):
        rep_row = np.where(ref_row >= 0, ref_row, last_row)
        need = np.flatnonzero(had_final_run)
        ids = set(P["a"][rep_row[need]].tolist()) | set(P["b"][rep_row[need]].tolist())
        elsets = load_elsets(elsets_dir, ids)
        cache = {}

        def sat(oid, i):
            key = (oid, i)
            if key not in cache:
                e = elsets[oid]
                try:
                    cache[key] = make_satrec(oid, float(e[0][i]), e[1], i)
                except Exception:
                    cache[key] = None
            return cache[key]

        for e_id in need:
            r = rep_row[e_id]
            a, b, tca = int(P["a"][r]), int(P["b"][r]), float(ev_tca[e_id])
            if P["ea"][r] <= 0 or P["eb"][r] <= 0:
                cov["no_epoch"] += 1
                continue
            used_age_h[e_id] = (tca - min(float(P["ea"][r]), float(P["eb"][r]))) / 3600.0
            ia = pick_elset(elsets, a, tca, float(P["ea"][r]) + min_newer_h * 3600.0, window_h * 3600.0)
            ib = pick_elset(elsets, b, tca, float(P["eb"][r]) + min_newer_h * 3600.0, window_h * 3600.0)
            if ia is None or ib is None:
                cov["no_newer_elset"] += 1
                continue
            sa, sb = sat(a, ia), sat(b, ib)
            res = realised(sa, sb, tca) if (sa is not None and sb is not None) else None
            if res is None:
                cov["sgp4_failed"] += 1
                continue
            real_tca[e_id] = tca + res[0]
            real_miss[e_id] = res[1]
            real_gap_h[e_id] = max(abs(elsets[a][0][ia] - tca), abs(elsets[b][0][ib] - tca)) / 3600.0
            ga, gb = (elsets[a][0][ia] - float(P["ea"][r])) / 3600.0, (elsets[b][0][ib] - float(P["eb"][r])) / 3600.0
            newer_min_h[e_id], newer_max_h[e_id] = min(ga, gb), max(ga, gb)
            cov["scored"] += 1
    report["coverage"] = cov
    cov_by_group = {}
    for g in sorted(set(ev_group[had_final_run].tolist())):
        sel = had_final_run & (ev_group == g)
        cov_by_group[g] = {"events_judged": int(sel.sum()), "scored": int((sel & np.isfinite(real_miss)).sum())}
    report["coverage_by_group"] = cov_by_group
    cov_by_pair = {}
    for g in PAIR_CLASSES:
        sel = had_final_run & (ev_pair == g)
        cov_by_pair[g] = {"events_judged": int(sel.sum()), "scored": int((sel & np.isfinite(real_miss)).sum())}
    report["coverage_by_pair_class"] = cov_by_pair
    report["only"] = only
    def q3(x):
        x = np.asarray(x, dtype=np.float64); x = x[np.isfinite(x)]
        return None if not len(x) else {"p10": float(np.percentile(x, 10)), "median": float(np.median(x)), "p90": float(np.percentile(x, 90))}
    diag = {}
    for g in PAIR_CLASSES:
        sc = (ev_pair == g) & np.isfinite(real_miss)
        jd = (ev_pair == g) & had_final_run
        vr = P["vrel"][pair_cls == g]
        diag[g] = {"inside_gate_share": float(inside[pair_cls == g].mean()) if (pair_cls == g).any() else None, "vrel_kms": q3(vr), "scored_events": int(sc.sum()), "used_age_h_scored": q3(used_age_h[sc]), "used_age_h_judged": q3(used_age_h[jd]),
                   "newer_gap_min_h": q3(newer_min_h[sc]), "newer_gap_max_h": q3(newer_max_h[sc])}
    report["epoch_diag"] = diag
    report["min_newer_h"] = min_newer_h
    report["vrel_min"] = vrel_min; report["vrel_max"] = vrel_max
    report["gate"] = gate; report["gate_limits_d"] = {"asset": gate_asset_d, "debris": gate_debris_d}
    report["median_epoch_gap_h"] = float(np.nanmedian(real_gap_h)) if np.isfinite(real_gap_h).any() else None

    for i in range(len(LEAD_EDGES_H) - 1):
        inb = (bins == i) & row_ok & rowsel
        entry = {"lead": bin_label(i), "judged": int(inb.sum())}
        sel = (bins == i) & row_ok_surv & far & rowsel
        entry["survival_n"] = int(sel.sum())
        if sel.sum() >= MIN_N:
            sv = sel & row_surv
            entry["still_listed_share"] = float(sv.sum() / sel.sum())
            if sv.sum() >= MIN_N:
                entry["moved_miss_km"] = stats(np.abs(P["miss"][sv] - ref_miss[ev[sv]]))
                entry["moved_tca_s"] = stats(np.abs(P["tca"][sv] - ref_tca[ev[sv]]))
        sc = inb & np.isfinite(real_miss[ev])
        entry["scored_n"] = int(sc.sum())
        if sc.sum() >= MIN_N:
            rm = real_miss[ev[sc]]
            entry["abs_miss_error_km"] = stats(np.abs(P["miss"][sc] - rm))
            entry["abs_tca_error_s"] = stats(np.abs(P["tca"][sc] - real_tca[ev[sc]]))
            for th in thresholds:
                entry[f"realised_under_{th:g}_km"] = float((rm < th).mean())
        report["bins"].append(entry)
    return report


def fmt(report):
    L = []
    c = report["coverage"]
    L.append(f"{report['predictions']} predictions from {report['runs']} runs = {report['events']} events "
             f"({report['events_judged']} judged, {report['events_listed_in_last_run']} still listed in their last "
             f"{report['ref_max_lead_h']:g} h, {report['events_displaced']} displaced by a closer pass of the same pair, "
             f"{report['events_crowded']} with a full top-{report['meta'].get('top_k', '?')} list in the last run; both kinds are "
             f"left out of the 'still listed' share)")
    L.append(f"scored against later element sets: {c.get('scored', 0)} events; no newer element set: {c.get('no_newer_elset', 0)}; "
             f"no epoch: {c.get('no_epoch', 0)}; sgp4 failed: {c.get('sgp4_failed', 0)}")
    for g, v in report["coverage_by_group"].items():
        L.append(f"  {g}: {v['scored']} of {v['events_judged']} events scored")
    for g, v in report.get("coverage_by_pair_class", {}).items():
        L.append(f"  pair class {g}: {v['scored']} of {v['events_judged']} events scored")
    def _q(v):
        return "n/a" if not v else f"{v['p10']:.1f}/{v['median']:.1f}/{v['p90']:.1f}"
    if report.get("min_newer_h"):
        L.append(f"SCORED ONLY WITH ELEMENT SETS AT LEAST {report['min_newer_h']:g} h NEWER than the ones each prediction used")
    L.append("element-set diagnostics, p10/median/p90 in hours (age of the sets the prediction used at the pass | how much newer the scoring sets are, the less-updated object | the more-updated object):")
    for g, v in report.get("epoch_diag", {}).items():
        sh = v.get("inside_gate_share")
        L.append(f"  {g}: {'n/a' if sh is None else format(100 * sh, '.1f') + '%'} of predictions inside the age gate | relative speed at the pass {_q(v.get('vrel_kms'))} km/s | {v['scored_events']} scored | age scored {_q(v['used_age_h_scored'])} | age all judged {_q(v['used_age_h_judged'])} | newer min {_q(v['newer_gap_min_h'])} | newer max {_q(v['newer_gap_max_h'])}")
    if report.get("gate"):
        lim = report["gate_limits_d"]
        L.append(f"THE TABLE BELOW COVERS PASSES {report['gate'].upper()} THE AGE GATE (element sets at the pass: assets up to {lim['asset']:g} d, debris up to {lim['debris']:g} d)")
    if report.get("vrel_min") is not None or report.get("vrel_max") is not None:
        lo = report.get("vrel_min"); hi = report.get("vrel_max")
        L.append(f"THE TABLE BELOW COVERS PASSES WITH RELATIVE SPEED {'from ' + format(lo, 'g') + ' km/s ' if lo is not None else ''}{'below ' + format(hi, 'g') + ' km/s' if hi is not None else ''}".rstrip())
    if report.get("only"):
        L.append(f"THE TABLE BELOW IS RESTRICTED TO: {report['only']} (the counts above are for all pairs)")
    if report.get("median_epoch_gap_h") is not None:
        L.append(f"median gap between the later element sets and the pass: {report['median_epoch_gap_h']:.1f} h")
    L.append("")
    L.append("lead      judged  still listed   moved miss (med/p90 km)   moved tca (med/p90 s)  | scored  miss error (med/p90 km)  tca error (med/p90 s)  <5 km  <10 km")
    for e in report["bins"]:
        sl = f"{100 * e['still_listed_share']:5.1f}%" if "still_listed_share" in e else "   n/a"
        mm = f"{e['moved_miss_km']['median']:6.2f}/{e['moved_miss_km']['p90']:6.2f}" if "moved_miss_km" in e else "        n/a"
        mt = f"{e['moved_tca_s']['median']:6.1f}/{e['moved_tca_s']['p90']:6.1f}" if "moved_tca_s" in e else "        n/a"
        if "abs_miss_error_km" in e:
            me = f"{e['abs_miss_error_km']['median']:6.2f}/{e['abs_miss_error_km']['p90']:6.2f}"
            te = f"{e['abs_tca_error_s']['median']:6.1f}/{e['abs_tca_error_s']['p90']:6.1f}"
            u5 = f"{100 * e.get('realised_under_5_km', float('nan')):5.1f}%"
            u10 = f"{100 * e.get('realised_under_10_km', float('nan')):5.1f}%"
        else:
            me = te = "        n/a"; u5 = u10 = "  n/a"
        L.append(f"{e['lead']:<9} {e['judged']:6d}  {sl}       {mm}      {mt}   | {e['scored_n']:6d}  {me}       {te}      {u5}  {u10}")
    L += ["", "Read with care:",
          " - The later estimate is another SGP4 run on public element sets (about 1 km near its epoch): not ground truth.",
          " - Only passes the screening listed are checked: this is precision, not recall.",
          " - Predicted-close passes are picked for being close, so the later estimate is farther on average: a floor.",
          f" - Bins with fewer than {MIN_N} predictions print n/a. Debris is rarely re-measured, so the scored sample leans to payloads."]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pred_dir"); ap.add_argument("elsets_dir", nargs="?")
    ap.add_argument("--json"); ap.add_argument("--tol-s", type=float, default=900)
    ap.add_argument("--only", choices=PAIR_CLASSES, help="restrict the table to one kind of pair")
    ap.add_argument("--gate", choices=["inside", "outside"], help="table covers only passes inside (or outside) the risk code's element-set age gate")
    ap.add_argument("--gate-asset-d", type=float, default=1.0); ap.add_argument("--gate-debris-d", type=float, default=4.5)
    ap.add_argument("--vrel-min", type=float, help="table covers only passes with relative speed at least this (km/s)")
    ap.add_argument("--vrel-max", type=float, help="table covers only passes with relative speed below this (km/s)")
    ap.add_argument("--min-newer-h", type=float, default=0.0, help="score only with element sets at least this many hours newer than the ones the prediction used")
    ap.add_argument("--ref-max-lead-h", type=float, default=4.0); ap.add_argument("--window-h", type=float, default=12.0)
    a = ap.parse_args()
    rep = evaluate(a.pred_dir, a.elsets_dir, a.tol_s, a.ref_max_lead_h, a.window_h, only=a.only, min_newer_h=a.min_newer_h, vrel_min=a.vrel_min, vrel_max=a.vrel_max,
                   gate=a.gate, gate_asset_d=a.gate_asset_d, gate_debris_d=a.gate_debris_d)
    if rep is None:
        print("no predictions found", file=sys.stderr)
        return 1
    print(fmt(rep))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(rep, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
