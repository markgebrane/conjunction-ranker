"""Where do the discordant encounters sit? Usage: python ab_diag.py results/ab_tle.csv results/ab_ephem.csv data/ephem"""
import sys
import numpy as np, pandas as pd
from ab_diff import ephem_ids, match

def main(tle_csv, eph_csv, folder, tol_s=120.0):
    ids = ephem_ids(folder)
    A = pd.read_csv(tle_csv); B = pd.read_csv(eph_csv)
    A = A[A.asset_norad.isin(ids)].reset_index(drop=True)
    B = B[B.asset_norad.isin(ids)].reset_index(drop=True)
    pairs = match(A, B, tol_s)
    ia = {p[0] for p in pairs}; ib = {p[1] for p in pairs}
    oa = A.loc[[i for i in A.index if i not in ia]]
    ob = B.loc[[j for j in B.index if j not in ib]]
    dm = np.array([B.miss_km[j] - A.miss_km[i] for i, j, _ in pairs])
    print(f"matched: signed miss change (ephemeris minus TLE) mean {dm.mean():+.2f} km, median {np.median(dm):+.2f} km, "
          f"larger in {int((dm>0).sum())} of {len(dm)}")
    bins = [0, 1, 2, 3, 4, 5]
    print("miss-distance histogram, 0-1,1-2,2-3,3-4,4-5 km")
    print("  TLE run      ", np.histogram(A.miss_km, bins)[0])
    print("  ephemeris run", np.histogram(B.miss_km, bins)[0])
    print("  only in TLE  ", np.histogram(oa.miss_km, bins)[0])
    print("  only in eph  ", np.histogram(ob.miss_km, bins)[0])
    h = lambda df: pd.to_datetime(df.tca_utc).dt.hour
    hb = [0, 4, 8, 12, 16, 20, 24]
    print("TCA hour (UTC) histogram 00-04,04-08,...,20-24")
    print("  all TLE      ", np.histogram(h(A), hb)[0])
    print("  only in TLE  ", np.histogram(h(oa), hb)[0])
    print("  only in eph  ", np.histogram(h(ob), hb)[0])
    print("only-in-TLE: asset elem age median %.2f d, debris elem age median %.2f d" %
          (oa.asset_elem_age_d.median(), oa.debris_elem_age_d.median()))
    print("matched:     asset elem age median %.2f d, debris elem age median %.2f d" %
          (A.asset_elem_age_d.iloc[[p[0] for p in pairs]].median(), A.debris_elem_age_d.iloc[[p[0] for p in pairs]].median()))
    print("only-in-TLE debris groups:", dict(oa.debris_group.value_counts()))
    print("matched debris groups:    ", dict(A.debris_group.iloc[[p[0] for p in pairs]].value_counts()))

if __name__ == "__main__":
    main(*sys.argv[1:4])
