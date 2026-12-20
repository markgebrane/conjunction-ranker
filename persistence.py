"""Do the satellites with a >5 km revision in one release pair repeat in the next pair?
Needs a file written by the updated compare_releases.py (it has A_start_ms). Usage: python persistence.py results/release_compare_24.csv"""
import sys
import numpy as np, pandas as pd
d = pd.read_csv(sys.argv[1])
d["err_km"] = np.sqrt(d.dR**2 + d.dT**2 + d.dN**2)
d["pair"] = d.groupby("norad").A_start_ms.transform(lambda s: s.rank(method="dense")).astype(int)
g = d.groupby(["norad", "pair"]).err_km.apply(lambda x: (x > 5).any()).unstack()
g = g.dropna()
print(f"satellites with two release pairs: {len(g)}")
if len(g) and g.shape[1] >= 2:
    a, b = g.iloc[:, 0], g.iloc[:, 1]
    print(f"over 5 km in pair 1: {int(a.sum())}, in pair 2: {int(b.sum())}, in both: {int((a & b).sum())}, in pair 1 only: {int((a & ~b).sum())}, in pair 2 only: {int((~a & b).sum())}")
    if a.sum():
        print(f"of the satellites bad in pair 1, {(a & b).sum() / a.sum():.0%} are bad again in pair 2")
    if (~a).sum():
        print(f"of the satellites fine in pair 1, {((~a) & b).sum() / (~a).sum():.0%} are bad in pair 2")
