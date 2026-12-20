"""Does SpaceX's own ephemeris covariance describe how its forecasts actually move?  (No TLEs involved.)

Each release is a 72 h forecast and a new one appears about every 8 h. For release A, a later release B is a better estimate of
the same moment, so A - B at a time shortly after B started is A's forecast error at horizon (t - A.start). This compares that
error with A's published 1-sigma, radial / along-track / cross-track, by forecast horizon.

    python compare_releases.py data/ephem

How to read it:
  * With two releases only A's horizon of about 8-16 h exists. Every further release (fetch about every 8 h) extends the table
    by one 8 h step, so 36-72 h needs about 5-9 releases.
  * in1sig_* uses the combined sigma sqrt(sigma_A^2 + sigma_B^2); nominal is 68%. Well above 68% means the covariance is
    too wide, well below means it is optimistic.
  * The stored files are every 10 minutes, and two releases sit on grids offset by minutes, so B is interpolated with a
    quintic Hermite using two-body plus J2 acceleration (about 15 m error, checked in test_releases.py).
"""
import argparse

import numpy as np
import pandas as pd

import backtest
import compare_ephem

MU = 398600.4418  # km^3 / s^2
J2, RE = 1.08262668e-3, 6378.137


def accel(r):
    """Two-body plus J2 acceleration (km/s^2) in the J2000 axes. Without J2 the interpolation is 160 m off at 10 min steps."""
    rn = np.linalg.norm(r, axis=1)[:, None]
    zz = (r[:, 2:3] / rn) ** 2
    f = 1.5 * J2 * (RE / rn) ** 2
    fac = np.hstack([np.broadcast_to(1 + f * (1 - 5 * zz), (len(r), 2)), 1 + f * (3 - 5 * zz)])
    return -MU * r / rn ** 3 * fac


def hermite5(t, t0, t1, r0, v0, r1, v1):
    """Quintic Hermite interpolation of position and velocity between two states, using two-body plus J2 acceleration."""
    h = (t1 - t0)[:, None] / 1000.0
    s = ((t - t0) / (t1 - t0))[:, None]
    a0, a1 = accel(r0), accel(r1)
    s2, s3, s4, s5 = s ** 2, s ** 3, s ** 4, s ** 5
    H = [1 - 10 * s3 + 15 * s4 - 6 * s5, s - 6 * s3 + 8 * s4 - 3 * s5, 0.5 * s2 - 1.5 * s3 + 1.5 * s4 - 0.5 * s5,
         10 * s3 - 15 * s4 + 6 * s5, -4 * s3 + 7 * s4 - 3 * s5, 0.5 * s3 - s4 + 0.5 * s5]
    dH = [-30 * s2 + 60 * s3 - 30 * s4, 1 - 18 * s2 + 32 * s3 - 15 * s4, s - 4.5 * s2 + 6 * s3 - 2.5 * s4,
          30 * s2 - 60 * s3 + 30 * s4, -12 * s2 + 28 * s3 - 15 * s4, 1.5 * s2 - 4 * s3 + 2.5 * s4]
    c = [r0, h * v0, h ** 2 * a0, r1, h * v1, h ** 2 * a1]
    r = sum(Hk * ck for Hk, ck in zip(H, c))
    v = sum(dHk * ck for dHk, ck in zip(dH, c)) / h
    return r, v


def pairs(releases, truth_h):
    """Yield (A, B-index arrays...) rows for one satellite: A's grid times that a newer release B (the freshest started) covers."""
    starts = np.array([e["start_ms"] for e in releases])
    for i, A in enumerate(releases):
        t = A["t_ms"]
        j = np.searchsorted(starts, t, side="right") - 1
        hB = np.full(len(t), np.inf)
        for u in np.unique(j):
            if u > i:
                m = j == u
                hB[m] = (t[m] - releases[u]["start_ms"]) / 3.6e6
        ok = (j > i) & (hB <= truth_h)
        for u in np.unique(j[ok]):
            sel = np.flatnonzero(ok & (j == u))
            B = releases[u]
            k = np.searchsorted(B["t_ms"], t[sel], side="right") - 1
            good = (k >= 0) & (k < len(B["t_ms"]) - 1)
            if good.any():
                yield A, B, sel[good], k[good], hB[sel[good]]


def residuals(eph, truth_h=8.5):
    recs = []
    for norad, rel in eph.items():
        for A, B, sel, k, hB in pairs(rel, truth_h):
            t = A["t_ms"][sel].astype(float)
            rB, vB = hermite5(t, B["t_ms"][k].astype(float), B["t_ms"][k + 1].astype(float),
                              B["r"][k], B["v"][k], B["r"][k + 1], B["v"][k + 1])
            d = np.einsum("nij,nj->ni", backtest.rtn_basis(rB, vB), A["r"][sel] - rB)
            sA = np.sqrt(np.maximum(A["cov_diag"][sel][:, :3], 0.0))
            sB = np.sqrt(np.maximum(B["cov_diag"][k][:, :3], 0.0))
            hA = (A["t_ms"][sel] - A["start_ms"]) / 3.6e6
            for n in range(len(sel)):
                recs.append((norad, hA[n], hB[n], *d[n], *sA[n], *sB[n], A["start_ms"], B["start_ms"]))
    return pd.DataFrame(recs, columns=["norad", "horizon_A_h", "horizon_B_h", "dR", "dT", "dN", "sA_R", "sA_T", "sA_N", "sB_R", "sB_T", "sB_N", "A_start_ms", "B_start_ms"])


def summarize(res, bins=(0, 12, 24, 36, 48, 72)):
    res = res.copy()
    for ax in "RTN":
        tot = np.sqrt(res[f"sA_{ax}"] ** 2 + res[f"sB_{ax}"] ** 2)
        res[f"in1sig_{ax}"] = res[f"d{ax}"].abs() <= tot
    res["err_km"] = np.sqrt(res.dR ** 2 + res.dT ** 2 + res.dN ** 2)
    res["bin_h"] = pd.cut(res.horizon_A_h, list(bins))
    g = res.groupby("bin_h", observed=True)
    return pd.DataFrame({
        "n": g.size(), "sats": g.norad.nunique(),
        "med_err_m": g.err_km.median() * 1000, "med_dT_m": g.dT.apply(lambda x: x.abs().median()) * 1000,
        "sigA_T_m": g.sA_T.median() * 1000,
        "in1sig_R": g.in1sig_R.mean(), "in1sig_T": g.in1sig_T.mean(), "in1sig_N": g.in1sig_N.mean(),
        "gross_>5km": g.err_km.apply(lambda x: (x > 5).mean())}).reset_index()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ephem_folder")
    ap.add_argument("--truth-h", type=float, default=8.5, help="use a newer release as truth only within this many hours of its start")
    ap.add_argument("--out", default="results/release_compare.csv")
    args = ap.parse_args()
    eph = compare_ephem.load_ephem(args.ephem_folder)
    res = residuals(eph, args.truth_h)
    if res.empty:
        raise SystemExit("no pair of releases overlaps: fetch a second release at least 8 h after the first")
    res.to_csv(args.out, index=False)
    n_rel = int(np.median([len(v) for v in eph.values()]))
    print(f"{res.norad.nunique()} satellites, {n_rel} releases each, {len(res)} comparisons; A's horizon spans "
          f"{res.horizon_A_h.min():.1f}-{res.horizon_A_h.max():.1f} h")
    pd.set_option("display.width", 200)
    print("\nForecast error of an older release against the next one, versus its own published sigma (nominal 68%):")
    print(summarize(res).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
