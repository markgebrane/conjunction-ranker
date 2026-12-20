"""Which satellites carry the >5 km revisions? Usage: python gross_by_sat.py results/release_compare_24.csv"""
import sys
import numpy as np, pandas as pd
d = pd.read_csv(sys.argv[1])
d["err_km"] = np.sqrt(d.dR**2 + d.dT**2 + d.dN**2)
d["gross"] = d.err_km > 5
print(f"rows {len(d)}, satellites {d.norad.nunique()}, rows over 5 km: {int(d.gross.sum())} ({d.gross.mean():.1%})")
g = d.groupby("norad").gross.agg(["sum", "size"]).assign(share=lambda x: x["sum"] / x["size"])
bad = g[g["sum"] > 0].sort_values("sum", ascending=False)
print(f"satellites with at least one row over 5 km: {len(bad)} of {len(g)}")
print("the 10 worst (norad, rows over 5 km, rows, share):")
print(bad.head(10).to_string())
top = bad["sum"].head(5).sum()
print(f"top 5 satellites hold {top / max(int(d.gross.sum()), 1):.0%} of the rows over 5 km")
e = d[d.gross]
if len(e):
    print("rows over 5 km by horizon of the older release (h):", dict(pd.cut(e.horizon_A_h, [0, 12, 24, 36, 48]).value_counts().sort_index()))
