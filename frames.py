"""TEME (what SGP4 returns) to the J2000 mean equator and equinox frame that Starlink ephemerides use.

Done with astropy's TEME and GCRS frames. GCRS differs from the J2000 mean frame by the 23 mas frame bias, about
0.7 m at orbit radius: far below the kilometre-level TLE errors this is used to measure, but not nothing, so do not use
this module to compare two metre-class ephemerides. It needs no network: Earth-rotation data is not used by
TEME -> GCRS apart from a path that cancels, and astropy's auto-download is switched off.
"""
import numpy as np


def _astropy():
    from astropy import units as u
    from astropy.coordinates import GCRS, TEME, CartesianRepresentation
    from astropy.time import Time
    from astropy.utils import iers
    iers.conf.auto_download = False
    iers.conf.iers_degraded_accuracy = "ignore"
    return u, GCRS, TEME, CartesianRepresentation, Time


def rotation_teme_to_j2000(t_ms):
    """(n, 3, 3) matrices R with r_j2000 = R @ r_teme at the given UTC times (ms since 1970)."""
    u, GCRS, TEME, Cart, Time = _astropy()
    t_ms = np.asarray(t_ms, dtype=np.int64)
    n = len(t_ms)
    times = Time(t_ms / 1000.0, format="unix", scale="utc")
    R = np.empty((n, 3, 3))
    scale = 7000.0
    for j in range(3):
        e = np.zeros((n, 3)); e[:, j] = scale
        src = TEME(Cart(e[:, 0] * u.km, e[:, 1] * u.km, e[:, 2] * u.km), obstime=times)
        out = src.transform_to(GCRS(obstime=times)).cartesian.xyz.to_value(u.km).T
        R[:, :, j] = out / scale
    return R


def teme_to_j2000(r, t_ms):
    """Rotate TEME positions (n, 3) km to J2000."""
    R = rotation_teme_to_j2000(t_ms)
    return np.einsum("nij,nj->ni", R, np.asarray(r, float))
