"""Cross-validate the fitted error curves: fit on part of the history, test on data the fit never saw.

fit_error.py fits sigma(age) on all pairs of element sets. Here the pairs are split first, the curves are fitted on the
training part only, and the test part is scored against those curves exactly as backtest.py does: share of
residuals inside the fitted 1-sigma (nominal 68%, which is how sigma is defined), median |z| (nominal 0.67), share
of the 3D scaled residual inside its 95% bound.

    python crossval.py data/history/2026-12-20                      # time split: train on the early part, test on the last 10 days
    python crossval.py data/history/2026-12-20 --split objects      # train on half the objects, test on the other half

Time split: train pairs have BOTH sets before the cutoff; test pairs have BOTH sets after it, so no element set
appears on both sides. That tests ages up to --max-age days with no waiting. Object split tests objects the fit never saw.

What this does and does not show: it checks that the curves are stable and not overfitted. Every residual here is a
difference between two element sets, so it cannot show the error of a single set against the real position (that needs an
independent precise ephemeris). Starlink maneuvers also count as error, so expect heavy tails for the asset class.
"""
import argparse
import random

import numpy as np
import pandas as pd

import backtest
import fit_error as fe


def collect_pairs(objs, max_age=7.0, max_pairs=400, seed=1):
    """Like fit_error.collect, but each row also carries the epochs of the older and newer set."""
    rng = random.Random(seed)
    rows = []
    for norad, (cls, sets) in objs.items():
        cand = []
        for j in range(1, len(sets)):
            for i in range(j - 1, -1, -1):
                age = sets[j][0] - sets[i][0]
                if age > max_age:
                    break
                cand.append((i, j, age))
        if len(cand) > max_pairs:
            cand = rng.sample(cand, max_pairs)
        for i, j, age in cand:
            d = fe.rtn_diff(sets[i][1], sets[j][1])
            if d is not None:
                rows.append((cls, norad, age) + d + (sets[i][0], sets[j][0]))
    return rows


def split_rows(rows, mode, test_days=10.0, seed=7):
    if mode == "time":
        cutoff = max(r[7] for r in rows) - test_days
        train = [r for r in rows if r[7] < cutoff]
        test = [r for r in rows if r[6] >= cutoff]
        return train, test, f"cutoff {test_days:g} days before the newest element set"
    ids = sorted({r[1] for r in rows})
    random.Random(seed).shuffle(ids)
    half = set(ids[: len(ids) // 2])
    return [r for r in rows if r[1] in half], [r for r in rows if r[1] not in half], f"{len(half)} objects train / {len(ids) - len(half)} test"


def models_from(result):
    """fit_error.fit output -> {class: {R: (a, b, c), ...}} for the classes that got a full fit."""
    return {cls: {c: (p["a_km"], p["b_km_per_day"], p["c_km_per_day2"]) for c, p in r["fit"].items()}
            for cls, r in result.items() if len(r["fit"]) == 3}


def frame(rows):
    return pd.DataFrame([r[:6] for r in rows], columns=["cls", "norad", "age_d", "dR", "dT", "dN"])


def crossval(rows, mode="time", test_days=10.0):
    train, test, how = split_rows(rows, mode, test_days)
    fitted = fe.fit([r[:6] for r in train])
    models = models_from(fitted)
    te = frame(test)
    te = te[te.cls.isin(models)]
    if te.empty:
        return how, len(train), len(test), models, pd.DataFrame(), pd.DataFrame()
    scored = backtest.score(te, models)
    ftr = frame(train)
    tr = backtest.score(ftr[ftr.cls.isin(models)], models)
    return how, len(train), len(test), models, backtest.summarize(scored), backtest.summarize(tr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="history folder written by fetch_history.py (the one fit_error.py used)")
    ap.add_argument("--split", choices=["time", "objects"], default="time")
    ap.add_argument("--test-days", type=float, default=10.0)
    ap.add_argument("--max-age", type=float, default=7.0)
    ap.add_argument("--max-pairs", type=int, default=400)
    args = ap.parse_args()
    objs, kept, skipped, err = fe.load_history(args.folder)
    print(f"{kept} element sets for {len(objs)} objects ({skipped} skipped)")
    rows = collect_pairs(objs, args.max_age, args.max_pairs)
    how, ntr, nte, models, test_t, train_t = crossval(rows, args.split, args.test_days)
    print(f"{args.split} split ({how}): {ntr} train pairs, {nte} test pairs")
    if test_t.empty:
        raise SystemExit("test part is empty or no class could be fitted: widen --test-days or use --split objects")
    pd.set_option("display.width", 200)
    print("\nTEST (never seen by the fit). Share inside the fitted 1-sigma, nominal 68%; q_in95 nominal 95%:")
    print(test_t.round(2).to_string(index=False))
    print("\nTRAIN, for comparison (what the fit was tuned to):")
    print(train_t.round(2).to_string(index=False))
    print("\nReading: test close to train and near 68% = curves are stable. Test far below train = overfitted or the process changed.")


if __name__ == "__main__":
    main()
