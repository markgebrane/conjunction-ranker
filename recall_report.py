"""Compare our screening events with SOCRATES events and explain every disagreement.

Recall    = share of SOCRATES events that we also found (same asset and debris, TCA within --tol s).
Precision = share of our events that SOCRATES also lists (only meaningful for the objects SOCRATES covers).

Each missed SOCRATES event is given a reason, so the misses can be fixed instead of guessed at:
  timing       we have the same pair, the TCA differs by more than --tol s but less than --near s
  edge         we have the same event but our miss distance is at or above the threshold
  other event  we have the same pair but a different encounter (TCA differs by more than --near s)
  not found    we have nothing for this pair
Run screen.py with a larger --miss-km (e.g. 8) first: events we see between 5 and 8 km are then
reported as "edge" instead of "not found".

    python recall_report.py --ours results/screen_asof_socrates.csv --socrates socrates_asof.csv \
        --start "2026-12-20 01:00:00" --days 2
"""
import argparse

import numpy as np
import pandas as pd

MISS_BINS = [0, 1, 2, 3, 4, 5]


def load_ours(path):
    d = pd.read_csv(path)
    d["tca"] = pd.to_datetime(d["tca_utc"])
    d["asset_norad"] = d["asset_norad"].astype(int)
    d["debris_norad"] = d["debris_norad"].astype(int)
    return d


def load_socrates(path):
    d = pd.read_csv(path)
    d["tca"] = pd.to_datetime(d["tca_utc"])
    d["asset_norad"] = d["asset_norad"].astype(int)
    d["debris_norad"] = d["debris_norad"].astype(int)
    return d


def classify(soc, ours, tol_s=10.0, near_s=300.0, miss_km=5.0):
    """One row per SOCRATES event: matched or the reason it was missed."""
    rows = []
    for _, s in soc.iterrows():
        cand = ours[(ours.asset_norad == s.asset_norad) & (ours.debris_norad == s.debris_norad)]
        if len(cand):
            dt_s = (cand["tca"] - s["tca"]).dt.total_seconds().abs()
            k = dt_s.idxmin()
            gap, ours_miss = float(dt_s[k]), float(cand.loc[k, "miss_km"])
        else:
            gap, ours_miss = np.nan, np.nan
        if gap <= tol_s:
            # found, but only counts as a hit if our own miss distance is under the threshold
            reason = "matched" if ours_miss < miss_km else "edge"
        elif gap <= near_s:
            reason = "edge" if ours_miss >= miss_km else "timing"
        elif len(cand):
            reason = "other event"
        else:
            reason = "not found"
        rows.append({**s.to_dict(), "reason": reason, "tca_gap_s": gap,
                     "ours_miss_km": ours_miss, "miss_diff_km": ours_miss - s["miss_km"]})
    return pd.DataFrame(rows)


def extras(ours, soc, tol_s=10.0, soc_assets=None, soc_debris=None):
    """Our events that SOCRATES lacks, restricted to objects SOCRATES was asked about."""
    o = ours
    if soc_assets is not None:
        o = o[o.asset_norad.isin(soc_assets) & o.debris_norad.isin(soc_debris)]
    keep = []
    for i, e in o.iterrows():
        c = soc[(soc.asset_norad == e.asset_norad) & (soc.debris_norad == e.debris_norad)]
        hit = len(c) and ((c["tca"] - e["tca"]).dt.total_seconds().abs() <= tol_s).any()
        keep.append(not hit)
    return o[np.array(keep, dtype=bool)] if len(o) else o


def recall_by_bin(cls):
    b = pd.cut(cls["miss_km"], MISS_BINS, right=False, labels=[f"{a}-{c} km" for a, c in zip(MISS_BINS[:-1], MISS_BINS[1:])])
    t = cls.assign(bin=b).groupby("bin", observed=False).apply(
        lambda g: pd.Series({"n": len(g), "found": int((g.reason == "matched").sum())}), include_groups=False)
    t["recall"] = (t["found"] / t["n"].where(t["n"] > 0)).round(2)
    return t


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ours", required=True, help="CSV written by screen.py on the as-of folder")
    ap.add_argument("--socrates", required=True, help="socrates_asof.csv")
    ap.add_argument("--start", required=True, help='window start, UTC, e.g. "2026-12-20 01:00:00"')
    ap.add_argument("--days", type=float, default=2.0)
    ap.add_argument("--tol", type=float, default=10.0, help="TCA tolerance for a match, seconds")
    ap.add_argument("--near", type=float, default=300.0, help="TCA gap still counted as the same encounter, seconds")
    ap.add_argument("--miss-km", type=float, default=5.0)
    args = ap.parse_args()

    start = pd.Timestamp(args.start)
    stop = start + pd.Timedelta(days=args.days)
    soc = load_socrates(args.socrates)
    soc = soc[(soc.tca >= start) & (soc.tca <= stop) & (soc.miss_km < args.miss_km)].reset_index(drop=True)
    ours_all = load_ours(args.ours)
    ours_all = ours_all[(ours_all.tca >= start) & (ours_all.tca <= stop)]
    ours = ours_all[ours_all.miss_km < args.miss_km]

    cls = classify(soc, ours_all, args.tol, args.near, args.miss_km)
    found = int((cls.reason == "matched").sum())
    print(f"window {start} to {stop} UTC, threshold {args.miss_km} km")
    print(f"SOCRATES events {len(cls)}, found by us {found} -> recall {found / max(len(cls), 1):.2f}")

    print("\nRecall by SOCRATES miss distance:")
    print(recall_by_bin(cls).to_string())

    print("\nWhy events were missed:")
    miss = cls[cls.reason != "matched"]
    print(miss.reason.value_counts().to_string() if len(miss) else "  none")
    if len(miss):
        cols = ["asset_norad", "debris_norad", "tca_utc", "miss_km", "reason", "tca_gap_s", "ours_miss_km", "status",
                "gp_days_asset", "gp_days_debris"]
        print(miss[cols].sort_values("miss_km").to_string(index=False))

    print("\nMatched events, miss-distance gap (ours minus SOCRATES, km):")
    m = cls[cls.reason == "matched"]["miss_diff_km"].abs()
    if len(m):
        print(f"  median {m.median():.2f}, p90 {m.quantile(0.9):.2f}, within 0.3 km {int((m <= 0.3).sum())} of {len(m)}")

    ex = extras(ours, soc_all := load_socrates(args.socrates), args.tol,
                set(soc_all.asset_norad), set(soc_all.debris_norad))
    ex = ex[(ex.tca >= start) & (ex.tca <= stop)]
    print(f"\nOur events SOCRATES lacks (same objects only): {len(ex)} of {len(ours[ours.asset_norad.isin(set(soc_all.asset_norad)) & ours.debris_norad.isin(set(soc_all.debris_norad))])}")
    if len(ex):
        b = pd.cut(ex["miss_km"], MISS_BINS, right=False)
        print(ex.groupby(b, observed=False).size().rename("count").to_string())
        print(ex[["asset_norad", "debris_norad", "tca_utc", "miss_km", "asset_elem_age_d", "debris_elem_age_d"]]
              .sort_values("miss_km").to_string(index=False))


if __name__ == "__main__":
    main()
