"""Per fetch folder: file count, release creation-time range and first-grid start (UTC). Usage: python check_stamps.py data/ephem"""
import sys, glob, os
import numpy as np, pandas as pd
root = sys.argv[1] if len(sys.argv) > 1 else "data/ephem"
for d in sorted(x for x in glob.glob(os.path.join(root, "*")) if os.path.isdir(x)):
    fs = sorted(glob.glob(os.path.join(d, "*.npz")))
    if not fs:
        print(os.path.basename(d), "empty"); continue
    cr, st = [], []
    for f in fs:
        z = np.load(f, allow_pickle=True)
        cr.append(int(z["created_ms"])); st.append(int(z["start_ms"]))
    t = lambda v: pd.to_datetime(v, unit="ms").strftime("%m-%d %H:%M")
    print(f"{os.path.basename(d)}  {len(fs):3d} files  created {t(min(cr))} to {t(max(cr))}  start {t(min(st))} to {t(max(st))}")
