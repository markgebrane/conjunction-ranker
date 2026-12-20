"""Out-of-sample check of the fitted position-error curves, object by object.

fit_error.py fitted sigma(age) from Space-Track history. This script tests those curves on data the fit never
saw: two of your own daily snapshots, A (older) and B (newer). For every object whose element set CHANGED between
them (B's epoch is later than A's), propagate A's set forward to B's epoch and compare with B's own position there.
B is treated as truth at its own epoch (its error there is the smallest the data can give), so the residual is the
prediction error of an element set of age = B.epoch - A.epoch, expressed in Radial / Transverse / Normal axes.

If the curves are calibrated, about 68% of |residual| fall below the fitted 1-sigma in each axis (that is how
fit_error.py defines sigma), and the 3D scaled residual stays inside its 95% bound about 95% of the time.

    python backtest.py data/raw/2026-12-20 data/raw/2026-12-21 --model model/error_model.json

Objects with no newer set in B are skipped (nothing to compare). Run it again whenever a newer snapshot exists, and
pair a snapshot with several later ones to cover older ages: tests at 5-7 days need a week of daily snapshots.
"""
import argparse

import numpy as np
import pandas as pd

import risk
import screen

AGE_BINS = [0, 0.5, 1, 2, 3, 4.5, 7, 100]
CHI2_3D_95 = 7.8147


def objects(folder):
    out = {}
    for group, fields, sat in screen.load(folder):
        out[str(fields["NORAD_CAT_ID"])] = ("asset" if group in screen.ASSET_GROUPS else "debris", sat)
    return out


def rtn_basis(r, v):
    rh = r / np.linalg.norm(r, axis=-1, keepdims=True)
    nh = np.cross(r, v)
    nh /= np.linalg.norm(nh, axis=-1, keepdims=True)
    th = np.cross(nh, rh)
    return np.stack([rh, th, nh], axis=-2)           # rows R, T, N


def residuals(A, B):
    """Per-object (class, age_d, dR, dT, dN) for objects whose element set is newer in B."""
    rows = []
    for k, (cls, sb) in B.items():
        if k not in A:
            continue
        sa = A[k][1]
        age = (sb.jdsatepoch + sb.jdsatepochF) - (sa.jdsatepoch + sa.jdsatepochF)
        if age <= 1e-6:
            continue
        ea, ra, va = sa.sgp4(sb.jdsatepoch, sb.jdsatepochF)
        eb, rb, vb = sb.sgp4(sb.jdsatepoch, sb.jdsatepochF)
        if ea or eb:
            continue
        ra, rb, vb = np.array(ra), np.array(rb), np.array(vb)
        d = rtn_basis(rb, vb) @ (ra - rb)
        rows.append((k, cls, age, *d))
    return pd.DataFrame(rows, columns=["norad", "cls", "age_d", "dR", "dT", "dN"])


def score(res, models):
    """Add scaled residuals z and the 3D quantity q using the fitted sigma for each object's class and age."""
    res = res.copy()
    for cls in ("asset", "debris"):
        m = res.cls == cls
        if m.any():
            s = risk.sigma_rtn(res.loc[m, "age_d"].to_numpy(), models[cls])
            for i, c in enumerate("RTN"):
                res.loc[m, "z" + c] = res.loc[m, "d" + c].to_numpy() / s[:, i]
    res["q"] = res.zR**2 + res.zT**2 + res.zN**2
    return res


def summarize(res):
    tab = []
    for cls in ("asset", "debris"):
        for lo, hi in zip(AGE_BINS[:-1], AGE_BINS[1:]):
            g = res[(res.cls == cls) & (res.age_d >= lo) & (res.age_d < hi)]
            if len(g) < 5:
                continue
            tab.append({"class": cls, "age_bin_d": f"{lo}-{hi}" if hi < 100 else f">{lo}", "n": len(g),
                        "in1sig_R": (g.zR.abs() <= 1).mean(), "in1sig_T": (g.zT.abs() <= 1).mean(),
                        "in1sig_N": (g.zN.abs() <= 1).mean(), "q_in95": (g.q <= CHI2_3D_95).mean(),
                        "median|zT|": g.zT.abs().median(), "gross_>20km": (np.linalg.norm(g[["dR", "dT", "dN"]], axis=1) > 20).mean()})
    return pd.DataFrame(tab)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot_a", help="older snapshot folder")
    ap.add_argument("snapshot_b", help="newer snapshot folder")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default="results/backtest.csv")
    args = ap.parse_args()
    models, max_age = risk.load_model(args.model)
    A, B = objects(args.snapshot_a), objects(args.snapshot_b)
    for name, d in (("A", A), ("B", B)):
        if not d:
            raise SystemExit(f"snapshot {name} is empty or missing: check the folder path")
    res = residuals(A, B)
    if res.empty:
        raise SystemExit("no object has a newer element set in B: take B later")
    res = score(res, models)
    res.to_csv(args.out, index=False)
    print(f"{len(res)} objects changed between the snapshots ({len(A)} in A, {len(B)} in B); ages {res.age_d.min():.2f} to {res.age_d.max():.2f} d")
    t = summarize(res)
    pd.set_option("display.width", 200)
    print("Share inside the fitted 1-sigma (nominal 68%), and inside the 3D 95% bound (nominal 95%):")
    print(t.round(2).to_string(index=False))
    print("Reading: well below 68% means the curve is too optimistic for that class and age (Pc overstated); well above means too wide.")


if __name__ == "__main__":
    main()
