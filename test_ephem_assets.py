"""Offline tests for the ephemeris asset input: EphemSource, screen.py --ephem and risk.py --ephem, on synthetic releases."""
import datetime as dt
import gzip
import json
import pathlib
import tempfile

import numpy as np

import backtest
import ephem_assets
import frames
import mitc
import risk
import screen
from sgp4.api import jday

SNAP = next(p for p in ("data/raw/2026-12-20", "cr/data/raw/2026-12-20") if pathlib.Path(p).exists())
NORAD = 44714


def _records():
    out = {}
    for g in ("starlink",):
        with gzip.open(pathlib.Path(SNAP) / f"{g}.json.gz", "rt") as f:
            out[g] = json.load(f)
    star = [r for r in out["starlink"] if int(r["NORAD_CAT_ID"]) == NORAD]
    # synthetic debris: same altitude and node as the asset but a steeper orbit, strung out in phase, so that orbits cross and a
    # few of them pass within tens of km on every revolution
    deb = []
    for k, dm in enumerate(np.arange(-1.5, 1.5, 0.1)):
        r = dict(star[0], OBJECT_NAME=f"SYNTH-{k}", NORAD_CAT_ID=300001 + k)
        r["INCLINATION"] = float(star[0]["INCLINATION"]) + 30.0
        r["MEAN_ANOMALY"] = (float(star[0]["MEAN_ANOMALY"]) + dm) % 360.0
        deb.append(r)
    return star, deb


def _release_files(folder, sat, start, shift_s=0.0, cov=1e-6, n=433):
    """Write one synthetic release (SGP4 truth) the way fetch_ephem.py stores it. shift_s moves the satellite along its orbit
    by that many seconds (0.4 s is about 3 km along-track) with consistent position and velocity."""
    ep = dt.datetime(1858, 11, 17) + dt.timedelta(days=sat.jdsatepoch + sat.jdsatepochF - 2400000.5)
    times = [start + dt.timedelta(seconds=600 * k) for k in range(n)]
    t_ms = np.array([mitc.to_ms(t) for t in times])
    fr = sat.jdsatepochF + (np.array([(t - ep).total_seconds() for t in times]) + shift_s) / 86400.0
    e, r, v = sat.sgp4_array(np.full(n, sat.jdsatepoch), fr)
    assert (e == 0).all()
    R = frames.rotation_teme_to_j2000(t_ms)
    rj, vj = np.einsum("nij,nj->ni", R, r), np.einsum("nij,nj->ni", R, v)
    d = pathlib.Path(folder) / "20261220T000000"
    d.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(d / f"{int(sat.satnum)}.npz", t_ms=t_ms, r=rj, v=vj, cov_diag=np.tile([cov] * 3 + [1e-12] * 3, (n, 1)),
                        created_ms=int(t_ms[0]), start_ms=int(t_ms[0]), stop_ms=int(t_ms[-1]), source="synthetic", cov_frame="UVW", filename="x")


def _make_world(tmp, shift_s):
    from sgp4 import omm
    from sgp4.api import Satrec
    star, deb = _records()
    snap = pathlib.Path(tmp) / "snap"
    snap.mkdir()
    for name, recs in (("starlink", star), ("synthetic-debris", deb)):
        with gzip.open(snap / f"{name}.json.gz", "wt") as f:
            json.dump(recs, f)
    sat = Satrec()
    omm.initialize(sat, star[0])
    # the window starts at the newest element epoch; the release starts an hour before it
    epoch = max(dt.datetime.fromisoformat(r["EPOCH"]) for r in star + deb)
    _release_files(pathlib.Path(tmp) / "eph", sat, epoch - dt.timedelta(hours=1), shift_s)
    return snap, pathlib.Path(tmp) / "eph", sat, epoch


def test_state_matches_sgp4_shifted_along_track():
    with tempfile.TemporaryDirectory() as tmp:
        snap, eph, sat, epoch = _make_world(tmp, shift_s=0.4)
        src = ephem_assets.EphemSource(eph, max_horizon_h=24.0)
        times = [epoch + dt.timedelta(seconds=37 + 30 * k) for k in range(200)]          # off the 10-minute grid
        jd, fr = np.empty(200), np.empty(200)
        for i, t in enumerate(times):
            jd[i], fr[i] = jday(t.year, t.month, t.day, t.hour, t.minute, t.second)
        st = src.state(NORAD, ephem_assets.to_ms(jd, fr))
        e, r, v = sat.sgp4_array(jd, fr)
        d = np.einsum("nij,nj->ni", backtest.rtn_basis(r, v), st["r"] - r)
        want = np.linalg.norm(v, axis=1) * 0.4                                      # 0.4 s of orbital motion, about 3 km
        assert np.abs(d[:, 1] - want).max() < 0.03 and np.abs(d[:, 0]).max() < 0.03 and np.abs(d[:, 2]).max() < 0.03, (d.min(0), d.max(0), want.min())
        assert np.allclose(st["sig"], 1e-3) and 0.9 < st["horizon"].min() and st["horizon"].max() < 24
        # outside the horizon cap or before the release started there is no state
        late = src.state(NORAD, ephem_assets.to_ms(jd[:1] + 2.0, fr[:1]))
        early = src.state(NORAD, ephem_assets.to_ms(jd[:1] - 2.0, fr[:1]))
        assert np.isnan(late["r"]).all() and np.isnan(early["r"]).all()
        assert src.state(99999, [1.0e12])["r"].shape == (1, 3) and np.isnan(src.state(99999, [1.0e12])["r"]).all()
    print("ok state = SGP4 shifted 0.4 s (about 3 km along-track), sigma 1 m, NaN outside the horizon")


def test_screen_and_risk_with_ephemeris():
    with tempfile.TemporaryDirectory() as tmp:
        snap, eph, sat, epoch = _make_world(tmp, shift_s=0.0)
        base, _ = screen.screen(snap, 0.5, 30.0, 60.0)
        src = ephem_assets.EphemSource(eph, 24.0)
        same, _ = screen.screen(snap, 0.5, 30.0, 60.0, ephem=src)
        assert len(base) >= 3, len(base)
        assert (same.asset_source == "ephemeris").all()
        first = lambda df: df.sort_values("tca_utc").drop_duplicates(["asset_norad", "debris_norad"])
        base, same = first(base), first(same)
        m = base.merge(same, on=["asset_norad", "debris_norad"], suffixes=("_b", "_e"))
        assert len(m) == len(base) == len(same)
        assert (m.miss_km_b - m.miss_km_e).abs().max() < 0.1, (m.miss_km_b - m.miss_km_e).abs().max()
        # risk: the ephemeris sigma (1 m) replaces the age curve, and the asset is no longer limited by its element-set age
        # (asset_max_age is set to 0.01 d so the age gate bites inside this 12 h window)
        r0 = risk.assess(base, snap, asset_max_age=0.01)
        r1 = risk.assess(same.drop(columns=["asset_source", "asset_ephem_horizon_h"]), snap, asset_max_age=0.01, ephem=src)
        assert (r1.asset_source == "ephemeris").all() and (r1.asset_ephem_horizon_h > 0).all()
        assert (r0.confidence == "low").any() and (r1.confidence == "ok").all(), (r0.confidence.tolist(), r1.confidence.tolist())
        r0, r1 = r0.set_index(["debris_norad", "tca_utc"]), r1.set_index(["debris_norad", "tca_utc"])
        j = r0.join(r1, rsuffix="_e", how="inner")
        assert len(j) >= 3 and (j.sigma_plane_major_km_e < j.sigma_plane_major_km).all(), (len(j), j.sigma_plane_major_km.tolist(), j.sigma_plane_major_km_e.tolist())
        print(f"ok screen/risk with a zero-offset ephemeris: {len(base)} events, max miss change {(m.miss_km_b - m.miss_km_e).abs().max() * 1000:.0f} m")

        # a 0.4 s (about 3 km along-track) shift must change the geometry, and only through the ephemeris
        _release_files(eph, sat, epoch - dt.timedelta(hours=1), 0.4)
        moved, _ = screen.screen(snap, 0.5, 30.0, 60.0, ephem=ephem_assets.EphemSource(eph, 24.0))
        mm = base.merge(first(moved), on=["asset_norad", "debris_norad"], suffixes=("_b", "_e"))
        assert len(mm) > 0 and (mm.miss_km_b - mm.miss_km_e).abs().max() > 0.5
        print(f"ok a 0.4 s along-track shift moves the encounters by up to {(mm.miss_km_b - mm.miss_km_e).abs().max():.1f} km")


def test_default_path_unchanged():
    with tempfile.TemporaryDirectory() as tmp:
        snap, _, _, _ = _make_world(tmp, 0.0)
        df, _ = screen.screen(snap, 0.5, 30.0, 60.0)
        assert "asset_source" not in df.columns
        assert "asset_source" not in risk.assess(df, snap).columns
    print("ok without --ephem the output has no new columns")


if __name__ == "__main__":
    test_state_matches_sgp4_shifted_along_track(); test_screen_and_risk_with_ephemeris(); test_default_path_unchanged()
