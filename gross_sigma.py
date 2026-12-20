"""Does the published sigma warn about the satellites whose releases disagree by >5 km?
Usage: python gross_sigma.py results/release_compare_24.csv"""
import sys
import numpy as np, pandas as pd
d = pd.read_csv(sys.argv[1])
d["err_km"] = np.sqrt(d.dR**2 + d.dT**2 + d.dN**2)
d["sig_km"] = np.sqrt(d.sA_R**2 + d.sA_T**2 + d.sA_N**2 + d.sB_R**2 + d.sB_T**2 + d.sB_N**2)
d["z"] = d.err_km / d.sig_km
d["gross"] = d.err_km > 5
bad = set(d[d.gross].norad)
d["bad_sat"] = d.norad.isin(bad)
d["hbin"] = pd.cut(d.horizon_A_h, [0, 12, 24, 36, 48])
print("combined published sigma (km), median, by horizon: normal satellites vs the ones with a >5 km revision")
print(d.groupby(["hbin", "bad_sat"], observed=True).sig_km.median().unstack().round(2).to_string())
g = d[d.gross]
print(f"\nrows over 5 km: {len(g)}; error / combined sigma: median {g.z.median():.2f}, share beyond 1 sigma {(g.z > 1).mean():.0%}, beyond 3 sigma {(g.z > 3).mean():.0%}")
print("first horizon (h) at which each bad satellite exceeds 5 km:")
print(g.groupby("norad").horizon_A_h.min().round(1).sort_values().to_string())
