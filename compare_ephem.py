"""Test the TLE-propagation error curves against SpaceX's own Starlink ephemerides.

For each satellite and each ephemeris time t, take every element set (from your daily snapshots) with epoch before t, propagate
it with SGP4 to t, rotate TEME to J2000, and measure the position difference to the ephemeris in the ephemeris's own
radial / along-track / cross-track axes. The element-set age is t - epoch. The table is the same as backtest.py's: share of
residuals inside the fitted 1-sigma (nominal 68%), inside the 3D 95% bound, median |zT| (nominal 0.67), gross errors > 20 km.

    python compare_ephem.py data/ephem --snapshots data/raw/2026-12-1* data/raw/2026-12-2* --model model/error_model.json

How to read it:
  * The ephemeris is a forecast too (it includes the planned maneuvers); its own 1-sigma at each time is printed.
    If it is not far below the TLE errors the comparison is not a fair test. Use --max-horizon-h to keep only
    times close to the ephemeris release, where it is most accurate.
  * Sanity check: at age < 0.5 d the median distance should be a few km. Tens of km or more means a wrong frame or
    wrong units, not a bad model; stop and look before trusting anything below that line.
  * With several releases in data/ephem the freshest one is used at each time.
"""
import argparse
import glob
import pathlib

import numpy as np
import pandas as pd
from sgp4.api import Satrec, jday

import backtest
import frames
import risk
import screen


def load_ephem(folder):
    """{norad: [release dicts sorted by start]} from every <folder>/<run>/<norad>.npz."""
    out = {}
    for p in sorted(pathlib.Path(folder).glob("*/*.npz")):
        z = np.load(p, allow_pickle=False)
        out.setdefault(int(p.stem), []).append({k: z[k] for k in ("t_ms", "r", "v", "cov_diag")} | {
            "start_ms": int(z["start_ms"]), "stop_ms": int(z["stop_ms"]), "created_ms": int(z["created_ms"])})
    for k in out:
        out[k].sort(key=lambda e: e["start_ms"])
    return out


def freshest(releases, max_horizon_h):
    """Rows (t_ms, r, v, cov_diag, horizon_h) using, at each time, the latest release that has started."""
    rows = []
    for i, e in enumerate(releases):
        nxt = releases[i + 1]["start_ms"] if i + 1 < len(releases) else np.inf
        m = (e["t_ms"] < nxt) & ((e["t_ms"] - e["start_ms"]) / 3.6e6 <= max_horizon_h)
        for j in np.flatnonzero(m):
            rows.append((e["t_ms"][j], e["r"][j], e["v"][j], e["cov_diag"][j], (e["t_ms"][j] - e["start_ms"]) / 3.6e6))
    return rows


def rtn_basis(r, v):
    return backtest.rtn_basis(r, v)


def gp_sets(snapshot_folders):
    """{norad: [Satrec, ...]} over all snapshots; Starlink group only."""
    out = {}
    for f in snapshot_folders:
        for group, fields, sat in screen.load(f):
            if group in screen.ASSET_GROUPS:
                out.setdefault(int(fields["NORAD_CAT_ID"]), []).append(sat)
    return out


def residuals(eph, sets, max_age=7.0, max_horizon_h=72.0):
    recs = []
    for norad, releases in eph.items():
        rows = freshest(releases, max_horizon_h)
        if not rows or norad not in sets:
            continue
        t_ms = np.array([x[0] for x in rows]); r_e = np.array([x[1] for x in rows]); v_e = np.array([x[2] for x in rows])
        cd = np.array([x[3] for x in rows]); hor = np.array([x[4] for x in rows])
        dts = pd.to_datetime(t_ms, unit="ms")
        jd, fr = np.empty(len(dts)), np.empty(len(dts))
        for i, d in enumerate(dts):
            jd[i], fr[i] = jday(d.year, d.month, d.day, d.hour, d.minute, d.second + d.microsecond * 1e-6)
        R = frames.rotation_teme_to_j2000(t_ms)
        B = rtn_basis(r_e, v_e)
        for sat in sets[norad]:
            age = (jd - sat.jdsatepoch) + (fr - sat.jdsatepochF)
            ok = (age > 0) & (age <= max_age)
            if not ok.any():
                continue
            err, r_g, _ = sat.sgp4_array(jd[ok], fr[ok])
            good = err == 0
            r_j = np.einsum("nij,nj->ni", R[ok], r_g)
            d = np.einsum("nij,nj->ni", B[ok], r_j - r_e[ok])
            sig = np.sqrt(np.maximum(cd[ok][:, :3], 0.0))
            for k in np.flatnonzero(good):
                recs.append((norad, "asset", age[ok][k], hor[ok][k], d[k, 0], d[k, 1], d[k, 2], *sig[k]))
    return pd.DataFrame(recs, columns=["norad", "cls", "age_d", "horizon_h", "dR", "dT", "dN", "eph_sR", "eph_sT", "eph_sN"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ephem_folder", help="folder holding the fetch_ephem.py runs, e.g. data/ephem")
    ap.add_argument("--snapshots", nargs="+", required=True, help="daily snapshot folders (globs allowed)")
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-age", type=float, default=7.0)
    ap.add_argument("--max-horizon-h", type=float, default=72.0)
    ap.add_argument("--out", default="results/ephem_compare.csv")
    args = ap.parse_args()

    folders = sorted({p for g in args.snapshots for p in glob.glob(g)})
    eph, sets = load_ephem(args.ephem_folder), gp_sets(folders)
    if not eph:
        raise SystemExit(f"no ephemeris files under {args.ephem_folder}/<run>/<norad>.npz: run fetch_ephem.py first")
    if not sets:
        raise SystemExit("no Starlink element sets found in the snapshot folders")
    models, _ = risk.load_model(args.model)
    res = residuals(eph, sets, args.max_age, args.max_horizon_h)
    if res.empty:
        raise SystemExit("no overlap between ephemeris times and element-set epochs")
    pd.set_option("display.width", 200)
    near = res[res.age_d < 0.5]
    print(f"{res.norad.nunique()} satellites, {len(res)} comparisons from {len(folders)} snapshot(s); ephemeris 1-sigma median "
          f"R/T/N = {1000 * res.eph_sR.median():.1f}/{1000 * res.eph_sT.median():.1f}/{1000 * res.eph_sN.median():.1f} m (units read as km^2)")
    if len(near):
        dist = np.linalg.norm(near[["dR", "dT", "dN"]], axis=1)
        print(f"sanity: element age < 0.5 d, median distance {np.median(dist):.2f} km (a few km is normal; tens of km means a frame or unit problem)")
        if np.median(dist) > 30:
            print("WARNING: median distance above 30 km at young ages. Check the frame/units before reading the table.")
    res = backtest.score(res, models)
    res.to_csv(args.out, index=False)
    print("\nShare inside the fitted 1-sigma (nominal 68%), 3D 95% bound (nominal 95%); truth = SpaceX ephemeris:")
    print(backtest.summarize(res).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
