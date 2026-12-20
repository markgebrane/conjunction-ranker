"""Checks for the probability engine. Run with `python test_risk.py` (pytest also works)."""
import numpy as np
from scipy.stats import ncx2

import risk


def test_isotropic_matches_marcum_q():
    # for equal sigma in both axes the answer is a non-central chi-square CDF: an independent route to the same number
    for sigma, d, radius in [(1.0, 0.5, 0.3), (2.0, 3.0, 0.5), (0.5, 0.0, 0.2), (1.0, 4.0, 0.4)]:
        cov = np.array([[[sigma**2, 0], [0, sigma**2]]])
        got = risk.collision_probability(np.array([d]), cov, radius)[0]
        want = ncx2.cdf((radius / sigma) ** 2, 2, (d / sigma) ** 2)
        assert abs(got - want) <= 1e-4 * want + 1e-12, (sigma, d, radius, got, want)


def test_anisotropic_matches_monte_carlo():
    rng = np.random.default_rng(1)
    cov = np.array([[[1.0**2, 0.4], [0.4, 3.0**2]]])       # correlated, elongated
    d, radius, n = 1.2, 0.8, 4_000_000
    xy = rng.multivariate_normal([d, 0.0], cov[0], size=n)
    hit = (np.hypot(xy[:, 0], xy[:, 1]) < radius).mean()
    se = np.sqrt(hit * (1 - hit) / n)
    got = risk.collision_probability(np.array([d]), cov, radius)[0]
    assert abs(got - hit) < 4 * se, (got, hit, se)


def test_probability_falls_with_miss_distance():
    cov = np.repeat(np.array([[[1.0, 0], [0, 4.0]]]), 5, axis=0)
    pc = risk.collision_probability(np.array([0.0, 0.5, 1.0, 2.0, 4.0]), cov, 0.01)
    assert (np.diff(pc) < 0).all()


def test_uncertainty_grows_with_age():
    s = risk.sigma_rtn(np.array([0.0, 1.0, 5.0]))
    assert (np.diff(s, axis=0) > 0).all()


def test_projection_ignores_motion_along_relative_velocity():
    # shifting the relative position along the relative velocity must not change the in-plane miss
    dr, dv = np.array([[3.0, 4.0, 0.5]]), np.array([[0.0, 0.0, 12.0]])
    _, _, d1 = risk.encounter_plane(dr, dv)
    _, _, d2 = risk.encounter_plane(dr + 7.0 * dv / 12.0, dv)
    assert np.allclose(d1, d2) and np.allclose(d1, 5.0)


def test_quadratic_term_and_loader(tmp_path=None):
    import json, pathlib, tempfile
    s = risk.sigma_rtn(np.array([2.0]), {"R": (0, 0, 0), "T": (0.1, 0.2, 0.3), "N": (0, 0, 0)})
    assert np.isclose(s[0, 1], 0.1 + 0.2 * 2 + 0.3 * 4)
    fit = {k: {"a_km": 0.0, "b_km_per_day": 0.1, "c_km_per_day2": 0.01} for k in "RTN"}
    j = {"classes": {"asset": {"fit": fit, "max_age_fitted_d": 5.7}, "debris": {"fit": fit, "max_age_fitted_d": 5.5}}}
    p = pathlib.Path(tempfile.mkdtemp()) / "m.json"
    p.write_text(json.dumps(j))
    models, max_age = risk.load_model(p)
    assert max_age == 5.5 and models["asset"]["T"] == (0.0, 0.1, 0.01)


def test_confidence_gate():
    c, r = risk.confidence(np.array([0.5, 1.5, 0.5, 2.0]), np.array([2.0, 2.0, 6.0, 6.0]))
    assert list(c) == ["ok", "low", "low", "low"]
    assert list(r) == ["", "asset age", "debris age", "asset+debris age"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok  ", name)
