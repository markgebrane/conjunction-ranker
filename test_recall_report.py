"""Tests for recall_report on a small synthetic comparison."""
import pandas as pd

import recall_report as rr


def _soc():
    rows = [
        (1, 10, "2026-12-20 02:00:00", 1.0), (2, 10, "2026-12-20 03:00:00", 2.0),
        (3, 10, "2026-12-20 04:00:00", 3.0), (4, 10, "2026-12-20 05:00:00", 4.5),
        (5, 10, "2026-12-20 06:00:00", 4.9), (6, 10, "2026-12-20 07:00:00", 2.5),
    ]
    d = pd.DataFrame(rows, columns=["asset_norad", "debris_norad", "tca_utc", "miss_km"])
    d["tca"] = pd.to_datetime(d["tca_utc"])
    return d


def _ours():
    rows = [
        (1, 10, "2026-12-20 02:00:04", 1.1),   # matched
        (2, 10, "2026-12-20 03:02:00", 2.1),   # timing: 120 s off
        (3, 10, "2026-12-20 04:00:03", 3.1),   # matched
        (4, 10, "2026-12-20 05:00:02", 5.4),   # edge: we see it at 5.4 km, above the threshold
        # 5 is missing entirely
        (6, 10, "2026-12-20 12:00:00", 2.0),   # same pair, different encounter
        (7, 10, "2026-12-20 08:00:00", 2.0),   # extra: not in SOCRATES
    ]
    d = pd.DataFrame(rows, columns=["asset_norad", "debris_norad", "tca_utc", "miss_km"])
    d["tca"] = pd.to_datetime(d["tca_utc"])
    return d


def test_reasons():
    c = rr.classify(_soc(), _ours())
    got = dict(zip(c.asset_norad, c.reason))
    assert got == {1: "matched", 2: "timing", 3: "matched", 4: "edge", 5: "not found", 6: "other event"}, got
    print("ok reasons")


def test_recall_bins():
    c = rr.classify(_soc(), _ours())
    t = rr.recall_by_bin(c)
    assert t["n"].sum() == 6 and t["found"].sum() == 2
    assert t.loc["1-2 km", "recall"] == 1.0 and t.loc["4-5 km", "recall"] == 0.0
    print("ok bins")


def test_extras():
    soc = _soc()
    ex = rr.extras(_ours(), soc, 10.0, {1, 2, 3, 4, 5, 6, 7}, {10})
    # 2 (timing), 6 (other event) and 7 have no SOCRATES partner within tolerance
    assert sorted(ex.asset_norad) == [2, 6, 7], list(ex.asset_norad)
    print("ok extras")


if __name__ == "__main__":
    test_reasons(); test_recall_bins(); test_extras()
