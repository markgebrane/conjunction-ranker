"""Turn screening encounters into collision probabilities and an expected-loss ranking.

For each encounter from screen.py: re-solve the geometry at the closest approach with SGP4, give each
object a position uncertainty that grows with the age of its element set, combine the two in the
encounter plane (perpendicular to the relative velocity), and integrate the resulting 2D Gaussian
over the combined hard-body disk. That integral is the collision probability.

    python risk.py results/screen_2026-12-20.csv data/raw/2026-12-20 --model model/error_model.json

Without --model it falls back to a PLACEHOLDER error model, which only checks the machinery. With --model it uses
the curves fitted by fit_error.py per object class. Those curves are valid only up to the oldest element age they
were fitted on (about 7 days); encounters that rely on older element sets are flagged `extrapolated`.
"""
import argparse
import datetime as dt
import json
import pathlib

import numpy as np
import pandas as pd
from sgp4.api import jday

import screen

# 1-sigma position error in km along Radial, Transverse (along-track), Normal: sigma = a + b*age + c*age^2 (age in days).
# This is the PLACEHOLDER, used only when no --model is given. Fitted curves come from fit_error.py.
MODEL = {"R": (0.2, 0.1, 0.0), "T": (1.0, 2.0, 0.0), "N": (0.3, 0.2, 0.0)}
PLACEHOLDER = {"asset": MODEL, "debris": MODEL}
HARD_BODY_KM = 0.010          # combined radius of the two objects: an assumption, 10 m
ASSET_VALUE_USD = 500_000     # PLACEHOLDER replacement cost per asset: an assumption, set it with --asset-value
MANEUVER_PC = 1e-4            # flag threshold; commonly used by operators, verify before citing
# Confidence gate, from the held-out test in crossval.py: Starlinks maneuver, so a propagated element set is
# off by more than 20 km for 11% of objects at 0.5-1 d, 42% at 1-2 d and 72% at 2-3 d; debris stays at ~0%
# up to 4.5 d. Above these ages the Gaussian error model is not trustworthy, whatever the fitted sigma says.
ASSET_MAX_AGE_D = 1.0
DEBRIS_MAX_AGE_D = 4.5


def sigma_rtn(age_days, model=MODEL):
    """(n, 3) array of 1-sigma errors (km) in R, T, N for element sets of the given ages (days)."""
    age = np.maximum(np.asarray(age_days, float), 0.0)
    p = {k: tuple(model[k]) + (0.0,) * (3 - len(model[k])) for k in "RTN"}
    return np.stack([p[k][0] + p[k][1] * age + p[k][2] * age**2 for k in "RTN"], axis=-1)


def load_model(path):
    """Fitted curves per class from fit_error.py's JSON: ({'asset': {...}, 'debris': {...}}, oldest age fitted, days)."""
    j = json.loads(pathlib.Path(path).read_text())
    models, max_age = {}, []
    for cls, r in j["classes"].items():
        models[cls] = {c: (p["a_km"], p["b_km_per_day"], p["c_km_per_day2"]) for c, p in r["fit"].items()}
        max_age.append(r["max_age_fitted_d"])
    for need in ("asset", "debris"):
        if need not in models:
            raise SystemExit(f"model file has no '{need}' class")
    return models, min(max_age)


def covariance_teme(r, v, sigma):
    """3x3 position covariance in the TEME frame from RTN sigmas. r, v: (n, 3); sigma: (n, 3)."""
    rh = r / np.linalg.norm(r, axis=1, keepdims=True)
    n = np.cross(r, v)
    nh = n / np.linalg.norm(n, axis=1, keepdims=True)
    th = np.cross(nh, rh)
    basis = np.stack([rh, th, nh], axis=-1)                    # columns R, T, N
    return np.einsum("nij,nj,nkj->nik", basis, sigma**2, basis)


def encounter_plane(dr, dv):
    """Orthonormal in-plane axes (u1 along the miss vector, u2) and the miss distance, per row."""
    w = dv / np.linalg.norm(dv, axis=1, keepdims=True)
    miss = dr - np.einsum("ij,ij->i", dr, w)[:, None] * w
    d = np.linalg.norm(miss, axis=1)
    # if the miss is exactly zero any in-plane direction will do
    fallback = np.cross(w, np.array([1.0, 0.0, 0.0]))
    fallback /= np.linalg.norm(fallback, axis=1, keepdims=True)
    u1 = np.where(d[:, None] > 1e-9, miss / np.maximum(d, 1e-9)[:, None], fallback)
    u2 = np.cross(w, u1)
    return u1, u2, d


def collision_probability(d, cov2, radius, n_r=24, n_t=72):
    """P(|X| < radius) for X ~ N((d, 0), cov2) in the encounter plane; vectorised over events.

    d: (n,) miss distances; cov2: (n, 2, 2) combined covariance in the plane (u1, u2 axes).
    Gauss-Legendre in radius, uniform in angle. Valid while radius is not much larger than the
    smallest sigma, which holds here (sigma is hundreds of metres, the radius is metres).
    """
    xg, wg = np.polynomial.legendre.leggauss(n_r)
    rr, wr = 0.5 * radius * (xg + 1), 0.5 * radius * wg
    th = (np.arange(n_t) + 0.5) * 2 * np.pi / n_t
    X, Y = rr[:, None] * np.cos(th)[None, :], rr[:, None] * np.sin(th)[None, :]
    inv = np.linalg.inv(cov2)
    det = np.linalg.det(cov2)
    dx = X[None] - np.asarray(d)[:, None, None]
    dy = np.broadcast_to(Y[None], dx.shape)
    q = inv[:, 0, 0, None, None] * dx**2 + 2 * inv[:, 0, 1, None, None] * dx * dy + inv[:, 1, 1, None, None] * dy**2
    dens = np.exp(-0.5 * q) / (2 * np.pi * np.sqrt(det))[:, None, None]
    return (dens * rr[None, :, None] * wr[None, :, None] * (2 * np.pi / n_t)).sum(axis=(1, 2))


def state(sat, jd, fr):
    err, r, v = sat.sgp4(jd, fr)
    return None if err else (np.array(r), np.array(v))


def confidence(age_a, age_d, asset_max=ASSET_MAX_AGE_D, debris_max=DEBRIS_MAX_AGE_D):
    """("ok" | "low", reason) per encounter from the element ages at TCA (days)."""
    bad_a = np.asarray(age_a, float) > asset_max
    bad_d = np.asarray(age_d, float) > debris_max
    reason = np.where(bad_a & bad_d, "asset+debris age", np.where(bad_a, "asset age", np.where(bad_d, "debris age", "")))
    return np.where(bad_a | bad_d, "low", "ok"), reason


def assess(events, folder, models=PLACEHOLDER, max_age_fitted=None, radius=HARD_BODY_KM, asset_value=ASSET_VALUE_USD,
           asset_max_age=ASSET_MAX_AGE_D, debris_max_age=DEBRIS_MAX_AGE_D, ephem=None, ephem_sigma_scale=1.0):
    recs = screen.load(folder)
    by_id = {x[1]["NORAD_CAT_ID"]: x[2] for x in recs}
    rows, dr, dv, ages = [], [], [], []
    for e in events.itertuples():
        sa, sd = by_id[e.asset_norad], by_id[e.debris_norad]
        t = dt.datetime.strptime(e.tca_utc, "%Y-%m-%d %H:%M:%S")
        jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute, t.second)
        norad = int(e.asset_norad)
        fn = (lambda jd_, fr_, n=norad: screen._ephem_rv(ephem, n, jd_, fr_)) if (ephem is not None and norad in ephem) else None
        out = screen.refine(sa, sd, jd, fr, asset_state=fn)            # the CSV time is rounded to a second: re-solve it
        if out is None:
            continue
        fr_tca = out[0]
        a, d = state(sa, jd, fr_tca), state(sd, jd, fr_tca)
        eph = ephem.state_at(norad, jd, fr_tca) if fn else None       # None: no ephemeris here, the element set is used
        if eph is not None:
            a = (eph["r"], eph["v"])
        if a is None or d is None:
            continue
        tca = dt.datetime(2000, 1, 1) + dt.timedelta(days=(jd - 2451544.5) + fr_tca)
        rows.append((e, tca, a, d, (jd + fr_tca) - (sa.jdsatepoch + sa.jdsatepochF), (jd + fr_tca) - (sd.jdsatepoch + sd.jdsatepochF), eph))
    ra = np.array([x[2][0] for x in rows]); va = np.array([x[2][1] for x in rows])
    rd = np.array([x[3][0] for x in rows]); vd = np.array([x[3][1] for x in rows])
    age_a = np.array([x[4] for x in rows]); age_d = np.array([x[5] for x in rows])
    is_eph = np.array([x[6] is not None for x in rows], bool)

    u1, u2, dmiss = encounter_plane(rd - ra, vd - va)
    sig_a = sigma_rtn(age_a, models['asset'])
    if is_eph.any():                                   # the published ephemeris sigma replaces the age curve; never shrunk by default
        sig_a[is_eph] = np.array([x[6]["sig"] for x in rows if x[6] is not None]) * ephem_sigma_scale
    cov = covariance_teme(ra, va, sig_a) + covariance_teme(rd, vd, sigma_rtn(age_d, models['debris']))
    P = np.stack([u1, u2], axis=1)                     # (n, 2, 3)
    cov2 = P @ cov @ np.swapaxes(P, 1, 2)
    pc = collision_probability(dmiss, cov2, radius)

    out = pd.DataFrame({
        "asset": [x[0].asset for x in rows], "asset_norad": [x[0].asset_norad for x in rows],
        "debris": [x[0].debris for x in rows], "debris_norad": [x[0].debris_norad for x in rows],
        "debris_group": [x[0].debris_group for x in rows], "tca_utc": [x[1].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] for x in rows],
        "miss_km": dmiss.round(4), "rel_speed_kms": np.linalg.norm(vd - va, axis=1).round(2),
        "asset_elem_age_d": age_a.round(2), "debris_elem_age_d": age_d.round(2),
        "sigma_plane_major_km": np.sqrt(np.linalg.eigvalsh(cov2)[:, 1]).round(3),
        "pc": pc, "expected_loss_usd": pc * asset_value,
    })
    age_a_gate = np.where(is_eph, 0.0, age_a)           # an ephemeris asset is not limited by its old element set
    if ephem is not None:
        out["asset_source"] = np.where(is_eph, "ephemeris", "tle")
        out["asset_ephem_horizon_h"] = [round(float(x[6]["horizon"]), 2) if x[6] is not None else np.nan for x in rows]
    out["extrapolated"] = (np.maximum(age_a_gate, age_d) > max_age_fitted) if max_age_fitted else False
    out["confidence"], out["low_confidence_reason"] = confidence(age_a_gate, age_d, asset_max_age, debris_max_age)
    ok = (out["confidence"] == "ok") & ~out["extrapolated"]
    out["maneuver_flag"] = (out["pc"] >= MANEUVER_PC) & ok
    out["needs_review"] = (out["pc"] >= MANEUVER_PC) & ~ok      # a high Pc from old elements: refresh the data, do not act on it
    # trustworthy rows first: a large Pc from a stale element set must not sit at the top of the ranking
    return out.assign(_ok=~ok).sort_values(["_ok", "pc"], ascending=[True, False]).drop(columns="_ok").reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("screening_csv")
    ap.add_argument("folder", help="the snapshot folder the screening was run on")
    ap.add_argument("--asset-value", type=float, default=ASSET_VALUE_USD, help="USD per asset (placeholder default)")
    ap.add_argument("--radius-m", type=float, default=HARD_BODY_KM * 1000, help="combined hard-body radius in metres")
    ap.add_argument("--model", default=None, help="fitted error model JSON from fit_error.py (default: placeholder)")
    ap.add_argument("--asset-max-age", type=float, default=ASSET_MAX_AGE_D, help="days; older asset element sets are marked low confidence")
    ap.add_argument("--debris-max-age", type=float, default=DEBRIS_MAX_AGE_D, help="days; older debris element sets are marked low confidence")
    ap.add_argument("--ephem", default=None, help="folder of fetch_ephem.py runs: use SpaceX ephemeris state and covariance for Starlink assets where they cover")
    ap.add_argument("--ephem-max-horizon-h", type=float, default=24.0, help="use an ephemeris only this many hours after its release started")
    ap.add_argument("--ephem-sigma-scale", type=float, default=1.0, help="multiplier on the published ephemeris sigma (1 = as published; do not go below 1 without independent truth)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    ephem = None
    if args.ephem:
        import ephem_assets
        ephem = ephem_assets.EphemSource(args.ephem, args.ephem_max_horizon_h)
    events = pd.read_csv(args.screening_csv)
    models, max_age = (load_model(args.model) if args.model else (PLACEHOLDER, None))
    out = assess(events, args.folder, models, max_age, radius=args.radius_m / 1000, asset_value=args.asset_value,
                 asset_max_age=args.asset_max_age, debris_max_age=args.debris_max_age, ephem=ephem,
                 ephem_sigma_scale=args.ephem_sigma_scale)
    path = pathlib.Path(args.out or str(args.screening_csv).replace("screen_", "risk_"))
    out.to_csv(path, index=False)
    if args.model:
        print(f"uncertainty model: fitted ({args.model}), valid for element ages up to {max_age:.1f} d; older ones are flagged 'extrapolated'")
    else:
        print("WARNING: uncertainty model is a PLACEHOLDER (not fitted). Probabilities check the machinery only.")
    n_ok = int((out["confidence"] == "ok").sum())
    print(f"{len(out)} encounters -> {path}; {n_ok} high confidence (asset age <= {args.asset_max_age} d, debris age <= {args.debris_max_age} d), {len(out) - n_ok} low confidence")
    print(f"  extrapolated (element set older than the fitted range): {int(out.extrapolated.sum())}")
    if ephem is not None:
        print(f"  asset state from SpaceX ephemeris: {int((out.asset_source == 'ephemeris').sum())} of {len(out)} encounters (within {args.ephem_max_horizon_h:g} h of a release start)")
    for thr in (1e-4, 1e-5, 1e-6):
        print(f"  Pc >= {thr:g}: {(out.pc >= thr).sum()} ({(out[~out.extrapolated].pc >= thr).sum()} excluding extrapolated)")
    print(f"  summed expected loss: ${out.expected_loss_usd.sum():,.2f} (asset value ${args.asset_value:,.0f}, placeholder)")
    show = out[~out.extrapolated][["asset", "debris", "tca_utc", "miss_km", "asset_elem_age_d", "debris_elem_age_d", "sigma_plane_major_km", "pc", "expected_loss_usd"]].head(10)
    print(show.to_string(index=False, float_format=lambda v: f"{v:.3g}"))


if __name__ == "__main__":
    main()
