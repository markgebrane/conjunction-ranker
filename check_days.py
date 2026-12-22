"""Per-day 68th percentile of along-track and radial error, assets >= 440 km, element-set age 1-2 d."""
import random
import sys

import numpy as np
import pandas as pd

import fit_error as fe

objs, kept, skipped, _ = fe.load_history(sys.argv[1])
rng = random.Random(1)
rows = []
for norad, (cls, sets) in objs.items():
    if cls != "asset":
        continue
    cand = []
    for j in range(1, len(sets)):
        for i in range(j - 1, -1, -1):
            age = sets[j][0] - sets[i][0]
            if age > 2.0:
                break
            if age >= 1.0:
                cand.append((i, j, age))
    if len(cand) > 100:
        cand = rng.sample(cand, 100)
    for i, j, age in cand:
        if fe.altitude_km(sets[i][1]) < 440:
            continue
        d = fe.rtn_diff(sets[i][1], sets[j][1])
        if d is not None:
            rows.append((sets[j][0] - 2400000.5, age, *d))
df = pd.DataFrame(rows, columns=["mjd", "age", "dR", "dT", "dN"])
df["day"] = (pd.Timestamp("1858-11-17") + pd.to_timedelta(np.floor(df.mjd), unit="D")).dt.date
out = df.groupby("day").apply(lambda x: pd.Series({
    "n": len(x), "age": x.age.median(),
    "T68": np.percentile(x.dT.abs(), 68.27), "R68": np.percentile(x.dR.abs(), 68.27)}))
print(out.round(2).to_string())
