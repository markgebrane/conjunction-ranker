"""Offline tests for the ephemeris path: file reader, frame rotation and the comparison, on synthetic data."""
import datetime as dt
import pathlib
import tempfile

import numpy as np

import compare_ephem as ce
import fetch_ephem as fe
import frames
import mitc
import screen

# The first state of the real file for STARLINK-34356 (64303) read on 2026-12-20, copied verbatim.
HEAD = """created:2026-12-19 19:13:19 UTC
ephemeris_start:2026-12-19 19:06:42 UTC ephemeris_stop:2026-12-22 19:06:42 UTC step_size:60
ephemeris_source:blend
UVW
"""
BLOCK1 = """2026353190642.000 3185.3479842199 -1998.8124815142 5723.5557342303 6.7517489096 1.3742098738 -3.2718631962
4.5847138534e-07 -3.9318694833e-07 7.9821025576e-07 1.3921930261e-10 2.7210431823e-10 1.2877822187e-06 8.0903208586e-10
-9.3373066743e-10 6.7696740616e-13 1.9439915484e-12 -4.7279232488e-10 4.2418035895e-10 -1.2670889611e-12 -8.4271331220e-13
5.1694623614e-13 6.5410246823e-14 1.0453463407e-12 1.7206298484e-09 -3.5602190737e-16 -1.4575189599e-15 5.3768213464e-12
"""


def test_reads_the_real_block():
    e = mitc.parse(HEAD + BLOCK1)
    assert e["t_ms"][0] == mitc.to_ms(dt.datetime(2026, 12, 19, 19, 6, 42))
    assert np.allclose(e["r"][0], [3185.3479842199, -1998.8124815142, 5723.5557342303])
    assert np.allclose(e["v"][0], [6.7517489096, 1.3742098738, -3.2718631962])
    assert np.allclose(e["cov_diag"][0], [4.5847138534e-07, 7.9821025576e-07, 1.2877822187e-06,
                                           1.9439915484e-12, 5.1694623614e-13, 5.3768213464e-12])
    assert (e["cov_diag"] > 0).all() and e["cov_frame"] == "UVW" and e["step_s"] == 60.0
    assert e["stop_ms"] - e["start_ms"] == 72 * 3600 * 1000
    print("ok real block")


def test_rejects_bad_files():
    for bad in (HEAD, HEAD + BLOCK1.rsplit("\n", 2)[0] + "\n"):
        try:
            mitc.parse(bad)
        except ValueError:
            continue
        raise AssertionError("a broken file was accepted")
    print("ok bad files")


def test_manifest():
    txt = "MEME_100001_STARLINK-38128_3531805_Operational_1481997960_UNCLASSIFIED.txt\nMEME_64303_STARLINK-34356_3531906_Operational_1482001620_UNCLASSIFIED.txt\nREADME\n"
    assert fe.parse_manifest(txt)[1][0] == 64303 and len(fe.parse_manifest(txt)) == 2
    print("ok manifest")


def test_rotation_is_a_proper_precession():
    t = np.array([mitc.to_ms(dt.datetime(2026, 12, 19, 19, 6, 42))])
    R = frames.rotation_teme_to_j2000(t)[0]
    assert np.allclose(R @ R.T, np.eye(3), atol=1e-9) and abs(np.linalg.det(R) - 1) < 1e-9
    ang = np.degrees(np.arccos((np.trace(R) - 1) / 2))
    assert 0.36 < ang < 0.39, ang          # about 27 years of precession at 50.3 arcsec/yr is 0.377 degrees
    print("ok rotation")


def _sat():
    for folder in ("data/raw/2026-12-20", "cr/data/raw/2026-12-20"):
        if pathlib.Path(folder).exists():
            return next(x[2] for x in screen.load(folder) if x[0] in screen.ASSET_GROUPS)
    raise SystemExit("needs data/raw/2026-12-20 (a snapshot folder)")


def test_comparison_recovers_a_known_offset():
    sat = _sat()
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    t0 = ep + dt.timedelta(hours=2)
    times = [t0 + dt.timedelta(minutes=10 * k) for k in range(36)]
    t_ms = np.array([mitc.to_ms(t) for t in times])
    jd = np.array([sat.jdsatepoch] * 36)
    fr = np.array([sat.jdsatepochF + (t - ep).total_seconds() / 86400.0 for t in times])
    e, r, v = sat.sgp4_array(jd, fr)
    assert (e == 0).all()
    R = frames.rotation_teme_to_j2000(t_ms)
    rj, vj = np.einsum("nij,nj->ni", R, r), np.einsum("nij,nj->ni", R, v)
    B = ce.rtn_basis(rj, vj)
    shift = 2.0 * B[:, 1, :]                                     # the "truth" sits 2 km further along-track
    eph = {int(sat.satnum): [{"t_ms": t_ms, "r": rj + shift, "v": vj, "cov_diag": np.tile([1e-6, 1e-6, 1e-6, 1e-12, 1e-12, 1e-12], (36, 1)),
                              "start_ms": int(t_ms[0]), "stop_ms": int(t_ms[-1]), "created_ms": int(t_ms[0])}]}
    res = ce.residuals(eph, {int(sat.satnum): [sat]})
    assert len(res) == 36
    # the basis is built from the shifted state, so the axes tilt by 2 km / 7000 km: allow a few metres of leakage
    # (the epoch is rounded to a millisecond on the way in: up to 0.5 ms x 7.6 km/s = 4 m along-track)
    assert np.allclose(res.dT, -2.0, atol=5e-3) and np.abs(res.dR).max() < 5e-3 and np.abs(res.dN).max() < 5e-3, res.describe()
    assert res.age_d.min() > 0.08 and np.allclose(res.eph_sR, 1e-3)    # sqrt(1e-6 km^2) = 1 m
    print("ok known offset recovered")


if __name__ == "__main__":
    test_reads_the_real_block(); test_rejects_bad_files(); test_manifest(); test_rotation_is_a_proper_precession()
    test_comparison_recovers_a_known_offset()
