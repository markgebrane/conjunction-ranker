"""Backtest the position-uncertainty model against what actually happened.

Take encounters predicted from an EARLIER snapshot A. Once a LATER snapshot B exists, B's element sets have
epochs close to the encounter times, so B's positions at those times are a near-truth. For each encounter:

    delta = (debris - asset position at TCA from B) - (same from A)        projected on the encounter plane
    predicted covariance = cov(A element ages) + cov(B element ages)       from the fitted error model

If the model is calibrated, delta' * inv(cov) * delta follows a chi-square with 2 degrees of freedom, so
about 39% of encounters fall inside the 1-sigma ellipse, 86% inside 2-sigma and 99% inside 3-sigma.

    python backtest.py results/screen_2026-12-20.csv data/raw/2026-12-20 data/raw/2026-12-21 --model model/error_model.json

This tests the covariance (the part that drives Pc), not Pc itself, which has no observable ground truth.
Only encounters whose B element sets are younger than --max-b-age days at TCA are used, so B's own error stays small.
"""
import argparse
import datetime as dt

import numpy as np
import pandas as pd
from sgp4.api import jday

import risk
import screen

NOMINAL = {1: 1 - np.exp(-0.5), 2: 1 - np.exp(-2.0), 3: 1 - np.exp(-4.5)}   # chi-square, 2 dof, at k sigma
MEDIAN_Q = 2 * np.log(2)                                                    # chi-square 2 dof median


def coverage(q):
    """Fraction of Mahalanobis^2 values inside the 1, 2, 3-sigma ellipses (nominal 0.393, 0.865, 0.989)."""
    q = np.asarray(q)
    return {k: float((q <= k * k).mean()) for k in (1, 2, 3)}


def mahalanobis2(delta2, cov2):
    return np.einsum("ni,nij,nj->n", delta2, np.linalg.inv(cov2), delta2)


def backtest(events, folder_a, folder_b, models, max_b_age=0.5):
    a_by = {x[1]["NORAD_CAT_ID"]: x[2] for x in screen.load(folder_a)}
    b_by = {x[1]["NORAD_CAT_ID"]: x[2] for x in screen.load(folder_b)}
    keep = []
    for e in events.itertuples():
        if e.asset_norad not in b_by or e.debris_norad not in b_by:
            continue
        sa, sd = a_by[e.asset_norad], a_by[e.debris_norad]
        ta, tb = b_by[e.asset_norad], b_by[e.debris_norad]
        t = dt.datetime.strptime(e.tca_utc[:19], "%Y-%m-%d %H:%M:%S")
        jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute, t.second)
        out = screen.refine(sa, sd, jd, fr)
        if out is None:
            continue
        fr = out[0]
        sts = [risk.state(s, jd, fr) for s in (sa, sd, ta, tb)]
        if any(s is None for s in sts):
            continue
        ep = lambda s: s.jdsatepoch + s.jdsatepochF
        age = [abs(jd + fr - ep(s)) for s in (sa, sd, ta, tb)]
        if max(age[2], age[3]) > max_b_age:
            continue
        keep.append((e, sts, age))
    if not keep:
        return pd.DataFrame()
    (Ra, Rd, Ta, Tb) = [np.array([k[1][i][0] for k in keep]) for i in range(4)]
    (Va, Vd) = [np.array([k[1][i][1] for k in keep]) for i in range(2)]
    (VTa, VTb) = [np.array([k[1][i][1] for k in keep]) for i in (2, 3)]
    age = np.array([k[2] for k in keep])
    u1, u2, dmiss = risk.encounter_plane(Rd - Ra, Vd - Va)
    P = np.stack([u1, u2], axis=1)
    delta = (Tb - Ta) - (Rd - Ra)                                   # truth-from-B minus prediction-from-A, relative position
    d2 = np.einsum("nij,nj->ni", P, delta)
    cov = (risk.covariance_teme(Ra, Va, risk.sigma_rtn(age[:, 0], models["asset"]))
           + risk.covariance_teme(Rd, Vd, risk.sigma_rtn(age[:, 1], models["debris"]))
           + risk.covariance_teme(Ta, VTa, risk.sigma_rtn(age[:, 2], models["asset"]))
           + risk.covariance_teme(Tb, VTb, risk.sigma_rtn(age[:, 3], models["debris"])))
    cov2 = P @ cov @ np.swapaxes(P, 1, 2)
    q = mahalanobis2(d2, cov2)
    return pd.DataFrame({
        "asset_norad": [k[0].asset_norad for k in keep], "debris_norad": [k[0].debris_norad for k in keep],
        "pred_miss_km": dmiss.round(3), "delta_km": np.linalg.norm(d2, axis=1).round(3),
        "sigma_major_km": np.sqrt(np.linalg.eigvalsh(cov2)[:, 1]).round(3), "mahal2": q,
        "age_a_d": age[:, 0].round(2), "age_d_d": age[:, 1].round(2),
    })


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("screen_csv")
    ap.add_argument("snapshot_a")
    ap.add_argument("snapshot_b")
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-b-age", type=float, default=0.5)
    ap.add_argument("--out", default="results/backtest.csv")
    args = ap.parse_args()
    models, _ = risk.load_model(args.model)
    res = backtest(pd.read_csv(args.screen_csv), args.snapshot_a, args.snapshot_b, models, args.max_b_age)
    if res.empty:
        raise SystemExit("no usable encounters (B too old at TCA, or objects missing from B)")
    res.to_csv(args.out, index=False)
    c = coverage(res.mahal2)
    print(f"{len(res)} encounters used")
    for k in (1, 2, 3):
        print(f"  inside {k}-sigma: {c[k]:.1%}  (nominal {NOMINAL[k]:.1%})")
    print(f"  median Mahalanobis^2: {res.mahal2.median():.2f}  (nominal {MEDIAN_Q:.2f}); >1 means model too optimistic")
    print(f"  median |delta|: {res.delta_km.median():.3f} km, median predicted sigma: {res.sigma_major_km.median():.3f} km")


if __name__ == "__main__":
    main()
