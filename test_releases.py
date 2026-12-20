"""Offline tests for compare_releases.py on synthetic releases built from a real element set."""
import datetime as dt
import pathlib

import numpy as np

import compare_releases as cr
import frames
import mitc
import screen
import test_ephem as te
import backtest


def _release(sat, start, n=433, step=600, drift=None, cov=(1e-6, 1e-6, 1e-6)):
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    times = [start + dt.timedelta(seconds=step * k) for k in range(n)]
    t_ms = np.array([mitc.to_ms(t) for t in times])
    jd = np.full(n, sat.jdsatepoch)
    fr = sat.jdsatepochF + np.array([(t - ep).total_seconds() for t in times]) / 86400.0
    e, r, v = sat.sgp4_array(jd, fr)
    assert (e == 0).all()
    R = frames.rotation_teme_to_j2000(t_ms)
    rj, vj = np.einsum("nij,nj->ni", R, r), np.einsum("nij,nj->ni", R, v)
    if drift is not None:
        h = (t_ms - t_ms[0]) / 3.6e6
        rj = rj + (drift * h)[:, None] * backtest.rtn_basis(rj, vj)[:, 1, :]
    return {"t_ms": t_ms, "r": rj, "v": vj, "cov_diag": np.tile(list(cov) + [1e-12] * 3, (n, 1)),
            "start_ms": int(t_ms[0]), "stop_ms": int(t_ms[-1]), "created_ms": int(t_ms[0])}


def _sat():
    return te._sat()


def test_interpolation_accuracy():
    sat = _sat()
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    t0 = ep + dt.timedelta(hours=1)
    fine = _release(sat, t0, n=433 * 10, step=60)
    coarse = {k: v[::10] if isinstance(v, np.ndarray) else v for k, v in fine.items()}
    k = np.arange(0, len(coarse["t_ms"]) - 1)
    t_mid = coarse["t_ms"][k].astype(float) + 300_000.0                 # half-way between coarse points, a fine grid time
    r, v = cr.hermite5(t_mid, coarse["t_ms"][k].astype(float), coarse["t_ms"][k + 1].astype(float),
                       coarse["r"][k], coarse["v"][k], coarse["r"][k + 1], coarse["v"][k + 1])
    idx = 10 * k + 5
    err_r = np.linalg.norm(r - fine["r"][idx], axis=1).max() * 1000
    err_v = np.linalg.norm(v - fine["v"][idx], axis=1).max() * 1e6
    assert err_r < 60, err_r          # metres
    assert err_v < 60, err_v          # mm/s
    print(f"ok interpolation: max {err_r:.1f} m, {err_v:.1f} mm/s")


def test_recovers_known_forecast_drift():
    sat = _sat()
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    a0 = ep + dt.timedelta(hours=1)
    A = _release(sat, a0, drift=0.1)                                              # 0.1 km along-track per hour of horizon
    B = _release(sat, a0 + dt.timedelta(seconds=28500))                           # starts 7 h 55 min later, grid offset by 5 min
    res = cr.residuals({int(sat.satnum): [A, B]}, truth_h=8.5)
    assert len(res) > 40
    assert res.horizon_A_h.between(7.9, 16.5).all()
    expect = 0.1 * res.horizon_A_h
    assert np.allclose(res.dT, expect, atol=0.08), (res.dT - expect).abs().max()
    assert res.dR.abs().max() < 0.08 and res.dN.abs().max() < 0.08
    print(f"ok drift recovered over {len(res)} comparisons, horizon {res.horizon_A_h.min():.1f}-{res.horizon_A_h.max():.1f} h")


def test_no_pairs_without_a_newer_release():
    sat = _sat()
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    A = _release(sat, ep + dt.timedelta(hours=1))
    assert cr.residuals({int(sat.satnum): [A]}).empty
    print("ok single release gives nothing")


def test_summary_runs():
    sat = _sat()
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    a0 = ep + dt.timedelta(hours=1)
    rel = [_release(sat, a0, drift=0.2), _release(sat, a0 + dt.timedelta(hours=8)), _release(sat, a0 + dt.timedelta(hours=16))]
    s = cr.summarize(cr.residuals({int(sat.satnum): rel}))
    assert len(s) >= 2 and (s.n > 0).all()
    print("ok summary:", list(s.bin_h.astype(str)))


if __name__ == "__main__":
    test_interpolation_accuracy(); test_recovers_known_forecast_drift(); test_no_pairs_without_a_newer_release(); test_summary_runs()
