import copy
import numpy as np
import pandas as pd
import backtest, risk, screen, pathlib

SNAP = next(p for p in ("data/raw/2026-12-20", "cr/data/raw/2026-12-20") if pathlib.Path(p).exists())


def test_same_snapshot_has_nothing_to_compare():
    A = backtest.objects(SNAP)
    assert backtest.residuals(A, A).empty


def test_known_answer_on_synthetic_newer_set():
    """B = A's own orbit re-expressed at a later epoch (elements advanced with SGP4's secular rates): residual must be small."""
    import datetime as dt
    from sgp4 import omm
    from sgp4.api import Satrec
    recs = [r for r in screen.load(SNAP) if r[0] != "starlink"][:30]
    A, B = {}, {}
    dt_d = 0.5
    for g, f, sat in recs:
        k = str(f["NORAD_CAT_ID"])
        A[k] = ("debris", sat)
        e = dt.datetime.fromisoformat(f["EPOCH"]) + dt.timedelta(days=dt_d)
        nf = dict(f)
        nf["EPOCH"] = e.strftime("%Y-%m-%dT%H:%M:%S.%f")
        m = dt_d * 1440.0
        nf["MEAN_ANOMALY"] = float(f["MEAN_ANOMALY"]) + np.degrees(sat.mdot * m)
        nf["RA_OF_ASC_NODE"] = float(f["RA_OF_ASC_NODE"]) + np.degrees(sat.nodedot * m)
        nf["ARG_OF_PERICENTER"] = float(f["ARG_OF_PERICENTER"]) + np.degrees(sat.argpdot * m)
        s2 = Satrec()
        omm.initialize(s2, nf)
        B[k] = ("debris", s2)
    res = backtest.residuals(A, B)
    assert len(res) >= 25
    assert np.allclose(res.age_d, dt_d, atol=1e-3)
    norm = np.linalg.norm(res[["dR", "dT", "dN"]], axis=1)
    assert np.median(norm) < 3.0, np.median(norm)      # the construction is approximate (drag, short periods): km-level, not tens of km


def test_scoring_and_summary_shapes():
    res = pd.DataFrame({"norad": ["1"] * 40, "cls": ["debris"] * 40, "age_d": [1.2] * 40,
                        "dR": np.linspace(-0.1, 0.1, 40), "dT": np.linspace(-0.5, 0.5, 40), "dN": np.linspace(-0.1, 0.1, 40)})
    m = {"asset": risk.MODEL, "debris": {"R": (0.1, 0, 0), "T": (0.5, 0, 0), "N": (0.1, 0, 0)}}
    t = backtest.summarize(backtest.score(res, m))
    assert len(t) == 1 and t.iloc[0]["in1sig_T"] == 1.0


if __name__ == "__main__":
    test_same_snapshot_has_nothing_to_compare(); print("ok empty")
    test_known_answer_on_synthetic_newer_set(); print("ok known answer")
    test_scoring_and_summary_shapes(); print("ok summary")
