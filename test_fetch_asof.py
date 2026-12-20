"""Offline tests for the epoch matching in fetch_asof (no network)."""
import datetime as dt
import pathlib
import tempfile

import fetch_asof as fa

T1 = dt.datetime(2026, 12, 18, 22, 15, 56)


def _rows():
    mk = lambda n, e: {"NORAD_CAT_ID": str(n), "EPOCH": e}
    return [mk(1, "2026-12-18 06:30:00"), mk(1, "2026-12-18 12:00:00"), mk(1, "2026-12-18 20:00:00"),
            mk(2, "2026-12-10 03:00:00"), mk(2, "2026-12-17 03:00:00"), mk(3, "2026-12-18 09:00:00")]


def test_picks_the_set_socrates_used():
    targets = {"1": dt.datetime(2026, 12, 18, 6, 31), "2": dt.datetime(2026, 12, 10, 3, 5)}
    best, fell = fa.nearest_to(_rows(), targets, T1)
    assert best["1"]["EPOCH"].startswith("2026-12-18T06:30"), best["1"]      # not the newest (20:00)
    assert best["2"]["EPOCH"].startswith("2026-12-10T03:00"), best["2"]      # not the newest (12-17)
    assert best["3"]["EPOCH"].startswith("2026-12-18T09:00")                  # no target: newest
    assert fell == []
    print("ok nearest set")


def test_falls_back_when_nothing_is_close():
    best, fell = fa.nearest_to(_rows(), {"1": dt.datetime(2026, 12, 18, 9, 0)}, T1)
    assert fell == ["1"] and best["1"]["EPOCH"].startswith("2026-12-18T20:00"), (fell, best["1"])
    print("ok fallback")


def test_implied_epochs_from_csv():
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "s.csv"
        p.write_text("asset_norad,debris_norad,tca_utc,miss_km,gp_days_asset,gp_days_debris,status\n"
                     "1,9,2026-12-20 18:00:00,1.0,2.0,3.0,+-\n1,9,2026-12-20 19:36:00,2.0,2.0,3.0,+-\n")
        e = fa.implied_epochs(p)
    # event 1 implies 2026-12-18 18:00, event 2 implies 19:36: the median is 18:48
    assert abs((e["1"] - dt.datetime(2026, 12, 18, 18, 48)).total_seconds()) < 1, e
    assert abs((e["9"] - dt.datetime(2026, 12, 17, 18, 48)).total_seconds()) < 1, e   # 3 days before the TCAs
    print("ok implied epochs")


if __name__ == "__main__":
    test_picks_the_set_socrates_used(); test_falls_back_when_nothing_is_close(); test_implied_epochs_from_csv()
