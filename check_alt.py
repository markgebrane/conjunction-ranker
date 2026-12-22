"""Re-score results/backtest.csv with the altitude-split model."""
import glob, gzip, json, sys
import numpy as np
import pandas as pd

MODEL = sys.argv[1] if len(sys.argv) > 1 else "model/error_model_alt.json"
SNAP = sys.argv[2] if len(sys.argv) > 2 else "data/raw/2026-12-21"
SPLIT = float(sys.argv[3]) if len(sys.argv) > 3 else 420.0
CHI2_3D_95 = 7.8147

m = json.load(open(MODEL))["classes"]


def sigma(cls, age, comp):
    p = m[cls]["fit"][comp]
    return p["a_km"] + p["b_km_per_day"] * age + p["c_km_per_day2"] * age ** 2


r = pd.read_csv("results/backtest.csv")
mm = {}
for f in glob.glob(SNAP + "/*.json.gz"):
    for o in json.load(gzip.open(f)):
        mm[int(o["NORAD_CAT_ID"])] = float(o.get("MEAN_MOTION", 0))
n = r.norad.map(lambda k: mm.get(int(k), 0))
r["alt"] = ((398600.4418 / (n * 2 * np.pi / 86400) ** 2) ** (1 / 3) - 6378.137).where(n > 0)
r["mc"] = np.where((r.cls == "asset") & (r.alt < SPLIT), "asset_low", r.cls)
r = r[r.age_d < 7].copy()
for c in "RTN":
    r["z" + c] = r["d" + c] / np.array([sigma(k, a, c) for k, a in zip(r.mc, r.age_d)])
r["q"] = r.zR ** 2 + r.zT ** 2 + r.zN ** 2
r["bin"] = pd.cut(r.age_d, [0, 0.5, 1, 2, 3, 4.5, 7])
g = r.groupby(["mc", "bin"], observed=True)
out = g.apply(lambda x: pd.Series({"n": len(x), "R": (x.zR.abs() <= 1).mean(), "T": (x.zT.abs() <= 1).mean(),
                                   "N": (x.zN.abs() <= 1).mean(), "q95": (x.q <= CHI2_3D_95).mean(),
                                   "med|zT|": x.zT.abs().median()}))
print(out.round(2).to_string())
b = r[(r.mc == "asset") & (r.age_d >= 1) & (r.age_d < 2)]
print("backtest 68th pct |d| km R/T/N:", [round(float(np.percentile(b["d" + c].abs(), 68.27)), 2) for c in "RTN"])
print("fitted sigma at 1.5 d     R/T/N:", [round(sigma("asset", 1.5, c), 2) for c in "RTN"])