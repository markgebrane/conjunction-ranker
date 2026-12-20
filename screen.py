"""Screen one orbital-data snapshot for close approaches between assets and debris.

Pipeline: SGP4-propagate every object on a fixed time grid, find asset/debris pairs that come
close on that grid (KD-tree), then solve each pair's time of closest approach (TCA) and refine
it with SGP4. Writes a CSV, one row per conjunction, sorted by miss distance.

Positions are TEME, km. Only the miss distance and relative velocity matter here, so the common
frame cancels out. Treat results as screening output, not operational conjunction assessment:
public element sets carry no uncertainty and SGP4 error grows with element age.

    python screen.py data/raw/2026-12-20 --days 2 --miss-km 5
"""
import argparse
import datetime as dt
import glob
import gzip
import json
import pathlib

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sgp4 import omm
from sgp4.api import Satrec, SatrecArray, jday

PREFILTER_MARGIN_KM = 12.0  # linear-motion estimate is off by up to ~8 km at a 30 s step (relative accel ~0.018 km/s^2)
ASSET_GROUPS = {"starlink"}  # everything else in the snapshot is treated as debris


def load(folder):
    """Return a list of (group, fields, Satrec) for every record in a snapshot folder."""
    out = []
    for path in sorted(glob.glob(str(pathlib.Path(folder) / "*.json.gz"))):
        group = pathlib.Path(path).name.removesuffix(".json.gz")
        with gzip.open(path, "rt") as f:
            records = json.load(f)
        for fields in records:
            sat = Satrec()
            try:
                omm.initialize(sat, fields)
            except Exception:
                continue
            out.append((group, fields, sat))
    return out


def propagate(sats, jd, fr):
    """Positions and velocities, shape (n_sats, n_times, 3). Failed propagations become NaN."""
    err, r, v = SatrecArray(sats).sgp4(jd, fr)
    bad = err != 0
    r[bad] = np.nan
    v[bad] = np.nan
    return r, v


def far_away(pos):
    """cKDTree cannot take NaN: park failed objects far from everything."""
    pos = pos.copy()
    bad = ~np.isfinite(pos).all(axis=1)
    pos[bad] = 1e8 + 1e5 * np.arange(bad.sum())[:, None]
    return pos, bad


def closest_approach(dr, dv):
    """Linear-motion closest approach of a pair: seconds from now, miss distance (km)."""
    vv = np.einsum("ij,ij->i", dv, dv)
    tau = -np.einsum("ij,ij->i", dr, dv) / np.maximum(vv, 1e-12)
    miss = np.linalg.norm(dr + dv * tau[:, None], axis=1)
    return tau, miss


def refine(sa, sd, jd, fr_tca, iters=3, asset_state=None):
    """Polish one event with real SGP4 calls, starting from a TCA estimate (fraction of day).

    asset_state, if given, is a function (jd, fr) -> (r, v) or None that replaces the asset's SGP4 state (ephemeris input)."""
    for n in range(iters + 1):
        ea, ra, va = sa.sgp4(jd, fr_tca)
        ed, rd, vd = sd.sgp4(jd, fr_tca)
        ov = asset_state(jd, fr_tca) if asset_state else None
        if ov is not None:
            ea, ra, va = 0, ov[0], ov[1]
        if ea or ed:
            return None
        dr, dv = np.array(rd) - np.array(ra), np.array(vd) - np.array(va)
        if n == iters:
            break  # the last pass only measures the separation at the final TCA
        tau, _miss = closest_approach(dr[None], dv[None])
        fr_tca += tau[0] / 86400.0
    # the miss distance is the real SGP4 separation at the refined TCA, not the straight-line estimate
    return fr_tca, float(np.linalg.norm(dr)), float(np.linalg.norm(dv))


def _ephem_rv(ephem, norad, jd, fr):
    st = ephem.state_at(norad, jd, fr)
    return None if st is None else (st["r"], st["v"])


def screen(folder, days, step_s, miss_km, chunk=120, start=None, ephem=None):
    recs = load(folder)
    assets = [x for x in recs if x[0] in ASSET_GROUPS]
    debris = [x for x in recs if x[0] not in ASSET_GROUPS]
    print(f"{len(assets)} assets, {len(debris)} debris")

    # start at the newest element epoch, so no object is propagated backwards
    epoch = max(dt.datetime.fromisoformat(x[1]["EPOCH"]) for x in recs)
    if start is not None:                      # never earlier than the newest epoch; later is allowed (e.g. now)
        epoch = max(epoch, start)
    jd0, fr0 = jday(epoch.year, epoch.month, epoch.day, epoch.hour, epoch.minute, epoch.second + epoch.microsecond * 1e-6)
    n_steps = int(days * 86400 / step_s)
    # pairs this close at one grid step can still reach `miss_km` within the next: relative speed tops out near 15 km/s
    radius = 15.0 * step_s * 0.5 + miss_km + PREFILTER_MARGIN_KM + 5.0

    A = [x[2] for x in assets]
    D = [x[2] for x in debris]
    a_ids = [int(x[1]["NORAD_CAT_ID"]) for x in assets]
    a_eph = [i for i, n in enumerate(a_ids) if ephem is not None and n in ephem]     # assets that have an ephemeris
    if ephem is not None:
        print(f"ephemeris input: {len(a_eph)} of {len(assets)} assets, used within {ephem.max_horizon_h:g} h of a release start")
    events = []
    for k0 in range(0, n_steps, chunk):
        ks = np.arange(k0, min(k0 + chunk, n_steps))
        fr = fr0 + ks * step_s / 86400.0
        jd = np.full(len(ks), jd0)
        ra, va = propagate(A, jd, fr)
        rd, vd = propagate(D, jd, fr)
        if a_eph:
            import ephem_assets
            t_ms = ephem_assets.to_ms(jd, fr)
            for i in a_eph:
                st = ephem.state(a_ids[i], t_ms)
                ok = np.isfinite(st["r"]).all(axis=1)
                ra[i][ok], va[i][ok] = st["r"][ok], st["v"][ok]
        for c, k in enumerate(ks):
            pa, _ = far_away(ra[:, c])
            pd_, _ = far_away(rd[:, c])
            sdm = cKDTree(pa).sparse_distance_matrix(cKDTree(pd_), radius, output_type="ndarray")
            if len(sdm) == 0:
                continue
            i, j = sdm["i"], sdm["j"]
            dr = rd[j, c] - ra[i, c]
            dv = vd[j, c] - va[i, c]
            ok = np.isfinite(dr).all(axis=1) & np.isfinite(dv).all(axis=1)
            i, j, dr, dv = i[ok], j[ok], dr[ok], dv[ok]
            tau, miss = closest_approach(dr, dv)
            # the straight-line miss is only a prefilter: over a step, orbital curvature moves it by km
            keep = (np.abs(tau) <= step_s) & (miss < miss_km + PREFILTER_MARGIN_KM)
            for a, d, t, m in zip(i[keep], j[keep], tau[keep], miss[keep]):
                events.append((a, d, k * step_s + t, m))
        print(f"  {min(k0 + chunk, n_steps)}/{n_steps} steps, {len(events)} raw hits", flush=True)

    # the same encounter is seen from adjacent grid steps: keep the closest hit of each
    events.sort()
    merged, last = [], None
    for a, d, t, m in events:
        if last and last[0] == a and last[1] == d and abs(t - last[2]) < 2 * step_s:
            if m < last[3]:
                merged[-1] = last = (a, d, t, m)
            continue
        merged.append((a, d, t, m))
        last = merged[-1]

    rows = []
    for a, d, t, _ in merged:
        fn = (lambda jd_, fr_, n=a_ids[a]: _ephem_rv(ephem, n, jd_, fr_)) if (ephem is not None and a in a_eph) else None
        out = refine(A[a], D[d], jd0, fr0 + t / 86400.0, asset_state=fn)
        if out is None or out[1] > miss_km:
            continue
        fr_tca, miss, vrel = out
        tca = dt.datetime(2000, 1, 1) + dt.timedelta(days=(jd0 - 2451544.5) + fr_tca)
        age = lambda s: (jd0 + fr_tca) - (s.jdsatepoch + s.jdsatepochF)
        row_eph = {}
        if ephem is not None:
            st = ephem.state_at(a_ids[a], jd0, fr_tca) if a in a_eph else None
            row_eph = {"asset_source": "ephemeris" if st else "tle", "asset_ephem_horizon_h": round(float(st["horizon"]), 2) if st else float("nan")}
        rows.append({
            "asset": assets[a][1]["OBJECT_NAME"], "asset_norad": assets[a][1]["NORAD_CAT_ID"],
            "debris": debris[d][1]["OBJECT_NAME"], "debris_norad": debris[d][1]["NORAD_CAT_ID"],
            "debris_group": debris[d][0], "tca_utc": tca.strftime("%Y-%m-%d %H:%M:%S"),
            "miss_km": round(miss, 3), "rel_speed_kms": round(vrel, 2),
            "asset_elem_age_d": round(age(A[a]), 2), "debris_elem_age_d": round(age(D[d]), 2),
            **row_eph,
        })
    df = pd.DataFrame(rows).sort_values("miss_km").reset_index(drop=True) if rows else pd.DataFrame()
    return df, epoch


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="snapshot folder, e.g. data/raw/2026-12-20")
    ap.add_argument("--days", type=float, default=2.0, help="window length after the newest element epoch")
    ap.add_argument("--step", type=float, default=30.0, help="grid step in seconds")
    ap.add_argument("--miss-km", type=float, default=5.0, help="keep encounters closer than this")
    ap.add_argument("--from-now", action="store_true", help="start the window at the current UTC time instead of the newest element epoch, so every reported encounter is still in the future")
    ap.add_argument("--start", default=None, help="window start, UTC, e.g. 2026-12-20T01:00:00 (never earlier than the newest element epoch)")
    ap.add_argument("--out", default=None, help="CSV path (default results/screen_<folder name>.csv)")
    ap.add_argument("--ephem", default=None, help="folder of fetch_ephem.py runs (e.g. data/ephem): use SpaceX ephemerides for the Starlink positions where they cover")
    ap.add_argument("--ephem-max-horizon-h", type=float, default=24.0, help="use an ephemeris only this many hours after its release started")
    args = ap.parse_args()

    start = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) if args.from_now else (dt.datetime.fromisoformat(args.start) if args.start else None)
    ephem = None
    if args.ephem:
        import ephem_assets
        ephem = ephem_assets.EphemSource(args.ephem, args.ephem_max_horizon_h)
    df, epoch = screen(args.folder, args.days, args.step, args.miss_km, start=start, ephem=ephem)
    out = pathlib.Path(args.out or f"results/screen_{pathlib.Path(args.folder).name}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"window start {epoch:%Y-%m-%d %H:%M} UTC, {args.days} d; {len(df)} encounters under {args.miss_km} km -> {out}")
    if len(df):
        print(df.head(10).to_string(index=False))


if __name__ == "__main__":
    main()
