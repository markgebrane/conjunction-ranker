"""Compare a TLE-only screen with an ephemeris screen of the same window.
Only the assets that have an ephemeris are compared; the other assets are identical by construction.
Usage: python ab_diff.py results/ab_tle.csv results/ab_ephem.csv data/ephem
"""
import sys, glob, os
import numpy as np, pandas as pd

def ephem_ids(folder):
    runs = sorted(d for d in glob.glob(os.path.join(folder, "*")) if os.path.isdir(d))
    ids = set()
    for r in runs:
        for f in glob.glob(os.path.join(r, "*.npz")):
            ids.add(int(os.path.basename(f).split(".")[0]))
    return ids

def match(a, b, tol_s):
    """greedy one-to-one pairing on (asset, debris) with TCA within tol_s."""
    a = a.copy(); b = b.copy()
    a["t"] = pd.to_datetime(a.tca_utc); b["t"] = pd.to_datetime(b.tca_utc)
    used = set(); pairs = []
    bg = {k: g for k, g in b.groupby(["asset_norad", "debris_norad"])}
    for i, r in a.iterrows():
        g = bg.get((r.asset_norad, r.debris_norad))
        if g is None: continue
        d = (g.t - r.t).abs().dt.total_seconds()
        d = d[[j for j in d.index if j not in used]]
        if len(d) and d.min() <= tol_s:
            j = d.idxmin(); used.add(j); pairs.append((i, j, float(d.min())))
    return pairs

def main(tle_csv, eph_csv, folder, tol_s=120.0, thr=5.0):
    ids = ephem_ids(folder)
    A = pd.read_csv(tle_csv); B = pd.read_csv(eph_csv)
    A = A[A.asset_norad.isin(ids)].reset_index(drop=True)
    B = B[B.asset_norad.isin(ids)].reset_index(drop=True)
    pairs = match(A, B, tol_s)
    ia = {p[0] for p in pairs}; ib = {p[1] for p in pairs}
    only_a = A.loc[[i for i in A.index if i not in ia]]
    only_b = B.loc[[j for j in B.index if j not in ib]]
    print(f"assets with ephemeris: {len(ids)}")
    print(f"encounters < {thr} km on those assets: TLE-only run {len(A)}, ephemeris run {len(B)}")
    print(f"matched (same pair, TCA within {tol_s:.0f} s): {len(pairs)}")
    print(f"only in TLE run (would be false alarms if the ephemeris is right): {len(only_a)}")
    print(f"only in ephemeris run (TLE screen misses them):                  {len(only_b)}")
    if len(A):
        print(f"share of TLE-run encounters that the ephemeris does not confirm: {len(only_a)/len(A):.0%}")
    if len(B):
        print(f"share of ephemeris-run encounters that the TLE screen misses:  {len(only_b)/len(B):.0%}")
    if pairs:
        dm = np.array([B.miss_km[j] - A.miss_km[i] for i, j, _ in pairs])
        dt = np.array([p[2] for p in pairs])
        src = np.array([B.asset_source[j] for _, j, _ in pairs])
        print(f"matched: miss change median |{np.median(np.abs(dm)):.2f}| km, 90% {np.quantile(np.abs(dm),.9):.2f} km, "
              f"TCA shift median {np.median(dt):.1f} s, 90% {np.quantile(dt,.9):.1f} s")
        print("matched by source in the ephemeris run:", dict(pd.Series(src).value_counts()))
    for name, df, col in (("only in TLE run", only_a, "miss_km"), ("only in ephemeris run", only_b, "miss_km")):
        if len(df):
            near = int((df[col] > thr - 1.0).sum())
            print(f"{name}: {near} of {len(df)} sit within 1 km of the {thr:.0f} km cut (edge effects, not clear errors)")
            if "asset_source" in df:
                print(f"{name} by source:", dict(df.asset_source.value_counts()))
    return len(A), len(B), len(pairs), len(only_a), len(only_b)

if __name__ == "__main__":
    main(*sys.argv[1:4])
