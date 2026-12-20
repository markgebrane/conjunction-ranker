import numpy as np
import backtest, risk, screen, pathlib, glob

def test_coverage_of_calibrated_draws():
    rng = np.random.default_rng(0)
    n = 40000
    A = rng.normal(size=(n, 2, 2)); cov2 = A @ np.swapaxes(A, 1, 2) + 0.1 * np.eye(2)
    L = np.linalg.cholesky(cov2)
    d2 = np.einsum("nij,nj->ni", L, rng.normal(size=(n, 2)))
    c = backtest.coverage(backtest.mahalanobis2(d2, cov2))
    for k in (1, 2, 3):
        assert abs(c[k] - backtest.NOMINAL[k]) < 0.01, (k, c[k])
    # a model that is 2x too optimistic must show it
    c2 = backtest.coverage(backtest.mahalanobis2(d2, cov2 / 4))
    assert c2[2] < 0.5

def test_identical_snapshots_give_zero_delta():
    """Plumbing check: with A == B the realized error must be exactly zero. Uses only the snapshot and the placeholder model."""
    import pandas as pd
    snap = next(p for p in ("data/raw/2026-12-20", "cr/data/raw/2026-12-20") if pathlib.Path(p).exists())
    recs = screen.load(snap)
    assets = [x for x in recs if x[0] in screen.ASSET_GROUPS][:5]
    debris = [x for x in recs if x[0] not in screen.ASSET_GROUPS][:4]
    epoch = max(__import__("datetime").datetime.fromisoformat(x[1]["EPOCH"]) for x in recs) + __import__("datetime").timedelta(hours=1)
    ev = pd.DataFrame([{"asset_norad": a[1]["NORAD_CAT_ID"], "debris_norad": d[1]["NORAD_CAT_ID"],
                        "tca_utc": epoch.strftime("%Y-%m-%d %H:%M:%S")} for a in assets for d in debris])
    res = backtest.backtest(ev, snap, snap, risk.PLACEHOLDER, max_b_age=30)
    assert len(res) == len(ev) and res.delta_km.max() < 1e-6, (len(res), len(ev))

if __name__ == "__main__":
    test_coverage_of_calibrated_draws(); print("ok coverage")
    test_identical_snapshots_give_zero_delta(); print("ok plumbing")
