"""SpaceX's Starlink ephemerides as the asset position and covariance, inside the horizon where they are checked.

EphemSource(folder, max_horizon_h).state(norad, t_ms) returns, at each UTC time (epoch milliseconds), the position and velocity in
TEME km and km/s (the frame SGP4 uses, so assets and debris share one), the published 1-sigma in R/T/N (km) and the forecast
horizon (hours since the release started). It uses the freshest release that has started by that time and gives NaN outside
`max_horizon_h`, so callers fall back to the element set there. Positions are interpolated from the stored 10-minute points
with a quintic Hermite (about 15 m, tested in test_releases.py).

Needs astropy through frames.py. screen.py and risk.py import this module only when --ephem is given.
"""
import numpy as np

import compare_ephem
import compare_releases
import frames


def to_ms(jd, fr):
    """UTC epoch milliseconds from a Julian date given as (whole + fraction), the way SGP4 takes it."""
    return ((jd - 2440587.5) + fr) * 86400000.0


class EphemSource:
    def __init__(self, folder, max_horizon_h=24.0):
        self.eph = compare_ephem.load_ephem(folder)
        if not self.eph:
            raise SystemExit(f"no ephemeris files under {folder}/<run>/<norad>.npz: run fetch_ephem.py first")
        self.max_horizon_h = float(max_horizon_h)
        self._rot = {}

    def __contains__(self, norad):
        return int(norad) in self.eph

    def _rotation(self, t_ms):
        """TEME -> J2000, held constant within each UTC hour: the rotation drifts by well under 1 m per hour at orbital radius."""
        hour = np.floor(np.asarray(t_ms, float) / 3.6e6).astype(np.int64)
        uh, inv = np.unique(hour, return_inverse=True)
        for h in uh:
            if h not in self._rot:
                self._rot[h] = frames.rotation_teme_to_j2000(np.array([(h + 0.5) * 3.6e6]))[0]
        return np.stack([self._rot[h] for h in uh])[inv]

    def state(self, norad, t_ms):
        t_ms = np.atleast_1d(np.asarray(t_ms, float))
        n = len(t_ms)
        r, v = np.full((n, 3), np.nan), np.full((n, 3), np.nan)
        sig, hor = np.full((n, 3), np.nan), np.full(n, np.nan)
        rel = self.eph.get(int(norad))
        if rel:
            starts = np.array([e["start_ms"] for e in rel], float)
            j = np.searchsorted(starts, t_ms, side="right") - 1
            for u in np.unique(j[j >= 0]):
                B = rel[u]
                m = np.flatnonzero(j == u)
                h = (t_ms[m] - B["start_ms"]) / 3.6e6
                k = np.searchsorted(B["t_ms"], t_ms[m], side="right") - 1
                ok = (h <= self.max_horizon_h) & (k >= 0) & (k < len(B["t_ms"]) - 1)
                m, k, h = m[ok], k[ok], h[ok]
                if not len(m):
                    continue
                rj, vj = compare_releases.hermite5(t_ms[m], B["t_ms"][k].astype(float), B["t_ms"][k + 1].astype(float),
                                                   B["r"][k], B["v"][k], B["r"][k + 1], B["v"][k + 1])
                R = self._rotation(t_ms[m])
                r[m] = np.einsum("nji,nj->ni", R, rj)       # J2000 -> TEME is the transpose
                v[m] = np.einsum("nji,nj->ni", R, vj)
                sig[m] = np.sqrt(np.maximum(B["cov_diag"][k][:, :3], 0.0))
                hor[m] = h
        return {"r": r, "v": v, "sig": sig, "horizon": hor}

    def state_at(self, norad, jd, fr):
        """One time given as (jd, fr). Returns the state dict's first row or None when not covered."""
        s = self.state(norad, [to_ms(jd, fr)])
        return None if not np.isfinite(s["r"][0]).all() else {k: v[0] for k, v in s.items()}
