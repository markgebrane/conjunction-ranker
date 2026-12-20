"""Reader for SpaceX Starlink ephemeris files (Modified ITC, "MEME_<norad>_..." files).

Layout, from the one file read so far and the Spaceflight Safety Handbook for Operators v1.7:
  line 1  created:<UTC>
  line 2  ephemeris_start:<UTC> ephemeris_stop:<UTC> step_size:<seconds>
  line 3  ephemeris_source:<text>
  line 4  covariance frame (UVW = radial / along-track / cross-track, same axes as RTN)
  then, per time step, four lines:
    <yyyDDDhhmmss.sss> x y z vx vy vz            position km, velocity km/s, mean equator and equinox of J2000
    21 numbers over three lines                  lower-triangular 6x6 covariance, row by row

The handbook does not give covariance units for this format. They are read here as km^2 and km^2/s^2 (the
CDM convention); compare_ephem.py prints a sanity check that would expose a wrong guess.
"""
import datetime as dt
import re

import numpy as np

_TIME = re.compile(r"^\d{4}\d{3}\d{6}\.\d+$")
COV_DIAG_IDX = (0, 2, 5, 9, 14, 20)           # RR, TT, NN, R'R', T'T', N'N' in the row-by-row lower triangle
_EPOCH0 = dt.datetime(1970, 1, 1)


def to_ms(d):
    return int(round((d - _EPOCH0).total_seconds() * 1000))


def parse_time(tok):
    """'2026353190642.000' -> datetime(2026, 12, 19, 19, 6, 42): year, day of year, hhmmss.sss."""
    if not _TIME.match(tok):
        raise ValueError(f"not an ephemeris time field: {tok!r}")
    return dt.datetime(int(tok[:4]), 1, 1) + dt.timedelta(days=int(tok[4:7]) - 1, hours=int(tok[7:9]),
                                                         minutes=int(tok[9:11]), seconds=float(tok[11:]))


def _utc(text):
    return dt.datetime.strptime(text.strip().replace(" UTC", ""), "%Y-%m-%d %H:%M:%S")


def parse(text, stride=1):
    """Parse one file. stride > 1 keeps every stride-th time step. Returns a dict of arrays and header fields."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    first = next((i for i, ln in enumerate(lines) if _TIME.match(ln.split()[0])), None)
    if first is None:
        raise ValueError("no ephemeris data lines found")
    head = lines[:first]
    info = {"cov_frame": head[3] if len(head) > 3 else "", "source": ""}
    for ln in head:
        if ln.startswith("created:"):
            info["created_ms"] = to_ms(_utc(ln.split(":", 1)[1]))
        m = re.search(r"ephemeris_start:(.+?) UTC\s+ephemeris_stop:(.+?) UTC\s+step_size:(\S+)", ln)
        if m:
            info["start_ms"], info["stop_ms"] = to_ms(_utc(m.group(1))), to_ms(_utc(m.group(2)))
            info["step_s"] = float(m.group(3))
        if ln.startswith("ephemeris_source:"):
            info["source"] = ln.split(":", 1)[1].strip()
    body = lines[first:]
    if len(body) % 4:
        raise ValueError(f"{len(body)} data lines is not a multiple of 4")
    t, r, v, c = [], [], [], []
    for k in range(0, len(body) // 4, max(int(stride), 1)):
        a = body[4 * k:4 * k + 4]
        tok = a[0].split()
        if len(tok) != 7:
            raise ValueError(f"block {k}: state line has {len(tok)} fields, expected 7")
        cov = [float(x) for ln in a[1:] for x in ln.split()]
        if len(cov) != 21:
            raise ValueError(f"block {k}: {len(cov)} covariance values, expected 21")
        t.append(to_ms(parse_time(tok[0])))
        r.append([float(x) for x in tok[1:4]])
        v.append([float(x) for x in tok[4:7]])
        c.append([cov[i] for i in COV_DIAG_IDX])
    out = {"t_ms": np.array(t, dtype=np.int64), "r": np.array(r), "v": np.array(v), "cov_diag": np.array(c)}
    out.update(info)
    out.setdefault("start_ms", int(out["t_ms"][0]))
    out.setdefault("created_ms", int(out["t_ms"][0]))
    return out
