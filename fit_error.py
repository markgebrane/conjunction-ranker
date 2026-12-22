"""Fit position error against element-set age from historical element sets.

Method (a standard "TLE vs later TLE" comparison): for one object take two element sets, an older one i
and a newer one j. Propagate the older one to the newer one's epoch and measure how far apart the two
positions are, split into radial / along-track / normal components in the newer set's frame. The gap in
epochs is the age of the older set. Repeat over many pairs and objects, take a robust spread per age bin
(68th percentile of |difference|, which tolerates the odd maneuver or bad set), and fit
    sigma(age) = a + b * age + c * age^2     per component, per object class,
with a, b, c >= 0 fitted to the relative error of each bin. The age^2 term is real: along-track error from a
mean-motion error grows linearly, and from drag error grows quadratically.

    python fit_error.py data/history/2026-12-20 --out model/error_model.json

Read the caveats before using the numbers:
  * The newer set is not the truth, it has its own error. The fitted spread is therefore an UPPER BOUND on
    the error of a single set of that age. risk.py adds the covariances of two objects, so using these
    numbers directly is conservative.
  * Satellites that maneuver (Starlink) show errors that are not "element set ageing", they are the
    spacecraft moving. Fit classes separately and expect "asset" to look worse than "debris".
  * The output JSON holds fitted parameters only and is safe to commit. The history itself is not
    (Space-Track terms): it stays in the gitignored data/history/.
"""
import argparse
import datetime as dt
import glob
import gzip
import json
import pathlib
import random

import numpy as np
from scipy.optimize import nnls
from sgp4 import omm
from sgp4.api import Satrec

BINS = [0.0, 0.5, 1.0, 2.0, 3.0, 4.5, 7.0]     # element-set age bins, days
GROSS_KM = 20.0                                 # a pair this far apart is counted as a gross outlier
COMPONENTS = ("R", "T", "N")
ALT_SPLIT_KM = 420.0       # assets below this altitude are fitted as their own class, "asset_low"
MU_KM3_S2 = 398600.4418
R_EARTH_KM = 6378.137


def altitude_km(sat):
    """Mean altitude from an element set's mean motion (sgp4 keeps it in rad/min)."""
    n = sat.no_kozai / 60.0
    return (MU_KM3_S2 / n ** 2) ** (1.0 / 3.0) - R_EARTH_KM

def normalize(fields):
    """Space-Track gives strings and may write the epoch with a space or without microseconds."""
    f = dict(fields)
    e = str(f["EPOCH"]).strip().replace(" ", "T")
    if "." not in e:
        e += ".000000"
    f["EPOCH"] = e
    return f


def make_sat(fields):
    sat = Satrec()
    omm.initialize(sat, normalize(fields))
    return sat


def load_history(folder):
    """{norad: (class, [(jd, Satrec), ...] sorted by epoch)}; also returns (kept, skipped, first_error)."""
    objs, kept, skipped, first_err = {}, 0, 0, None
    for path in sorted(glob.glob(str(pathlib.Path(folder) / "*.json.gz"))):
        cls = pathlib.Path(path).name.split("_")[0]
        with gzip.open(path, "rt") as f:
            records = json.load(f)
        for rec in records:
            try:
                sat = make_sat(rec)
                norad = int(rec["NORAD_CAT_ID"])
            except Exception as exc:
                skipped += 1
                first_err = first_err or repr(exc)
                continue
            objs.setdefault(norad, (cls, []))[1].append((sat.jdsatepoch + sat.jdsatepochF, sat))
            kept += 1
    for norad, (cls, sets) in objs.items():
        sets.sort(key=lambda x: x[0])
        dedup = [sets[0]] if sets else []
        for jd, sat in sets[1:]:
            if jd - dedup[-1][0] > 1e-6:       # drop repeated epochs
                dedup.append((jd, sat))
        objs[norad] = (cls, dedup)
    return objs, kept, skipped, first_err


def rtn_diff(old, new):
    """Position of `old` propagated to `new`'s epoch minus `new`'s own, in the R, T, N axes of `new` (km)."""
    jd, fr = new.jdsatepoch, new.jdsatepochF
    e1, r1, v1 = new.sgp4(jd, fr)
    e2, r2, _ = old.sgp4(jd, fr)
    if e1 or e2:
        return None
    r1, v1, r2 = np.array(r1), np.array(v1), np.array(r2)
    R = r1 / np.linalg.norm(r1)
    n = np.cross(r1, v1)
    N = n / np.linalg.norm(n)
    T = np.cross(N, R)
    d = r2 - r1
    return float(d @ R), float(d @ T), float(d @ N)


def collect(objs, max_age=7.0, max_pairs=400, seed=1, alt_split_km=ALT_SPLIT_KM):
    rng = random.Random(seed)
    rows = []
    for norad, (cls, sets) in objs.items():
        cand = []
        for j in range(1, len(sets)):
            for i in range(j - 1, -1, -1):
                age = sets[j][0] - sets[i][0]
                if age > max_age:
                    break
                cand.append((i, j, age))
        if len(cand) > max_pairs:
            cand = rng.sample(cand, max_pairs)
        for i, j, age in cand:                                    # 8 spaces
            d = rtn_diff(sets[i][1], sets[j][1])                  # 12
            if d is not None:                                     # 12
                c = cls                                           # 16
                if alt_split_km and cls == "asset" and altitude_km(sets[i][1]) < alt_split_km:   # 16
                    c = "asset_low"                               # 20
                rows.append((c, norad, age) + d)                  # 16
    return rows                                                   # 4


def robust_sigma(x):
    return float(np.percentile(np.abs(x), 68.27))


def fit(rows, bins=BINS):
    """Per class and component: the binned table and the fit sigma = a + b * age."""
    out = {}
    classes = sorted({r[0] for r in rows})
    for cls in classes:
        sub = np.array([r[2:] for r in rows if r[0] == cls], float)          # age, dR, dT, dN
        age = sub[:, 0]
        gross = float((np.linalg.norm(sub[:, 1:], axis=1) > GROSS_KM).mean())
        res = {"n_pairs": int(len(sub)), "gross_outlier_fraction": round(gross, 4), "bins": [], "fit": {}}
        centers, sig, counts = [], {c: [] for c in COMPONENTS}, []
        for lo, hi in zip(bins[:-1], bins[1:]):
            m = (age >= lo) & (age < hi)
            if m.sum() < 30:
                continue
            centers.append(float(np.median(age[m])))
            counts.append(int(m.sum()))
            for k, c in enumerate(COMPONENTS):
                sig[c].append(robust_sigma(sub[m, 1 + k]))
            res["bins"].append({"age_d": round(centers[-1], 3), "n": counts[-1],
                                **{f"sigma_{c}_km": round(sig[c][-1], 4) for c in COMPONENTS}})
        if len(centers) >= 4:
            x = np.array(centers)
            for c in COMPONENTS:
                y = np.array(sig[c])
                A = np.stack([np.ones_like(x), x, x ** 2], axis=1) / y[:, None]    # relative error per bin
                coef, _ = nnls(A, np.ones_like(y))
                pred = (A * y[:, None]) @ coef
                res["fit"][c] = {"a_km": round(float(coef[0]), 4), "b_km_per_day": round(float(coef[1]), 4),
                                 "c_km_per_day2": round(float(coef[2]), 4),
                                 "max_rel_error": round(float(np.max(np.abs(pred / y - 1))), 2)}
        res["max_age_fitted_d"] = float(max(centers)) if centers else None
        out[cls] = res
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="history folder written by fetch_history.py")
    ap.add_argument("--max-age", type=float, default=7.0, help="largest element-set age to use, days")
    ap.add_argument("--max-pairs", type=int, default=400, help="pairs sampled per object")
    ap.add_argument("--out", default="model/error_model.json")
    ap.add_argument("--alt-split-km", type=float, default=ALT_SPLIT_KM, help="fit assets below this altitude as class asset_low; 0 turns the split off")
    args = ap.parse_args()

    objs, kept, skipped, first_err = load_history(args.folder)
    print(f"{kept} element sets loaded for {len(objs)} objects, {skipped} skipped")
    if skipped:
        print(f"  first parse error: {first_err}")
    if not kept:
        raise SystemExit("nothing usable; send me the first parse error above")
    rows = collect(objs, args.max_age, args.max_pairs, alt_split_km=args.alt_split_km)
    result = fit(rows)
    for cls, r in result.items():
        print(f"\n== {cls}: {r['n_pairs']} pairs, gross outliers (>{GROSS_KM:g} km): {100 * r['gross_outlier_fraction']:.1f}%")
        print("  age_d      n   sigma_R   sigma_T   sigma_N  (km)")
        for b in r["bins"]:
            print(f"  {b['age_d']:5.2f} {b['n']:6d}  {b['sigma_R_km']:8.3f}  {b['sigma_T_km']:8.3f}  {b['sigma_N_km']:8.3f}")
        for c, p in r["fit"].items():
            print(f"  fit {c}: sigma = {p['a_km']:.3f} + {p['b_km_per_day']:.3f}*age + {p['c_km_per_day2']:.3f}*age^2   (worst bin off by {100 * p['max_rel_error']:.0f}%)")
    meta = {"fitted_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "max_age_days": args.max_age,
            "alt_split_km": args.alt_split_km,
            "note": "Pair-difference spread vs a newer element set: an upper bound on single-set error. Derived values only."}
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"meta": meta, "classes": result}, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
