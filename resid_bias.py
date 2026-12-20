"""Signed element-set minus ephemeris residuals (R radial, T along-track, N cross-track), by element age.
Usage: python resid_bias.py results/ephem_compare.csv
"""
import sys
import numpy as np, pandas as pd

def main(path, max_h=36.0):
    d = pd.read_csv(path)
    d = d[(d.cls == "asset") & (d.horizon_h <= max_h)]
    d["bin"] = pd.cut(d.age_d, [0, 0.5, 1, 2, 3, 7])
    print(f"rows {len(d)}, satellites {d.norad.nunique()}, horizon <= {max_h:.0f} h (km, element set minus ephemeris)")
    for c in ("dR", "dT", "dN"):
        g = d.groupby("bin", observed=True)[c]
        print(c, "median by age bin:", {str(k): round(v, 3) for k, v in g.median().items()})
        print(c, "mean   by age bin:", {str(k): round(v, 3) for k, v in g.mean().items()})
    s = d.groupby("norad")[["dR", "dT", "dN"]].median()
    print("per-satellite median residual quantiles 10/50/90 (km):")
    for c in s:
        print(" ", c, np.round(s[c].quantile([.1, .5, .9]).values, 3))
    print("share of satellites whose median |dR| exceeds 0.5 km:", round(float((s.dR.abs() > 0.5).mean()), 2))
    print("share of satellites whose median |dN| exceeds 2 km:", round(float((s.dN.abs() > 2).mean()), 2))

if __name__ == "__main__":
    main(sys.argv[1])
