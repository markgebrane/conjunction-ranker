# Conjunction risk ranker

Ranks satellite close approaches by expected loss, not just by miss distance, and estimates its own uncertainty from data.

## Status

-Daily snapshots of orbital data: running since 2026-12-20 (GitHub Action).
-Screening (asset vs debris close approaches): working. Checked against SOCRATES: all 64 events in the matched set were found (lower bound on recall about 94%). This checks geometry against another SGP4 screener, not physical accuracy.
-Uncertainty model (error growth vs element age): fitted on Space-Track history and tested out of sample (backtest.py, crossval.py).
-Collision probability and expected-loss ranking (risk.py): working and tested against an analytic result and Monte Carlo. NOT validated against any independent probability. Asset value and hard-body radius are placeholders.
-Optional Starlink ephemeris input (--ephem, off by default): reads SpaceX's published trajectories for the first hours of the window. Its limits are measured in VALIDATION.md.

## Run the screening

```
pip install -r requirements-analysis.txt
python screen.py data/raw/2026-12-20 --days 2 --miss-km 5
```

It propagates every object with SGP4, finds asset/debris pairs that approach on a 30 s grid (KD-tree), solves each pair's time of closest approach, and refines it with SGP4. Output: `results/screen_<date>.csv`, one row per encounter, including how old each element set is at the time of closest approach (the input to the uncertainty model).

Checked against brute force at 0.05 s resolution: miss distances agree to within 30 m on the 15 closest encounters, and a 10 s grid finds the same pairs as the 30 s grid.

## Run the risk step

```
python risk.py results/screen_2026-12-20.csv data/raw/2026-12-20 --model model/error_model.json
python test_risk.py
```

For each encounter it re-solves the closest approach, gives each object a position error that grows with the age of its element set (radial, along-track, normal), combines the two in the plane perpendicular to the relative velocity, and integrates the 2D Gaussian over the combined hard-body disk. Output: `results/risk_<date>.csv` with collision probability and expected loss (probability times asset value).

Tests: the integral matches the non-central chi-square result for equal errors, and a 4M-sample Monte Carlo for a correlated, elongated case.

First finding (not yet validated): ranking by probability is not ranking by miss distance. On the 2026-12-20 snapshot, with error curves fitted to 30 days of Space-Track history, only 2 of the 10 closest approaches are in the top 10 by collision probability, and the rank correlation between probability and miss distance is -0.44. The 54 m approach ranks 6th. Of 771 encounters under 5 km, 23 reach a probability of 1e-5 and none reach 1e-4. Encounters that rely on an element set older than the fitted range (about 6 days) are flagged `extrapolated` and left out of the headline counts.

## Fit the error model

```
python fetch_history.py data/raw/2026-12-20 --per-class 150 --days 30   # needs SPACETRACK_USER / SPACETRACK_PASS
python fit_error.py data/history/2026-12-20 --out model/error_model.json
python test_fit.py
```

Each older element set is propagated to the epoch of a newer one and compared there, giving position error against element-set age, per object class, as sigma = a + b * age in radial, along-track and normal directions. The test plants a known mean-motion error in synthetic histories and checks the fit recovers it. The downloaded history is not committed (Space-Track terms); only the fitted parameters are.

## Limitations (read first)
- Public element sets for Starlink drift ahead of SpaceX's own trajectories by about 4 km per day along-track, so after about a day the position is off by more than the 5 km screening threshold. Measured on 100 satellites in one snapshot (VALIDATION.md).
- The fitted error is a spread against a newer element set, which has its own error, so it is an upper bound on single-set error.
- The Starlink (asset) curve is not pure element-set ageing: 65% of its pairs differ by more than 20 km, because the satellites maneuver and fly in dense drag. It describes what an outside observer using public element sets can know, not what the operator knows about its own spacecraft.
- The curves are fitted on ages up to about 6 days; beyond that the quadratic term is an extrapolation and results are flagged.
- The sample is 150 Starlink objects and 150 debris objects over 30 days, not the full catalog.
- Public orbital element sets (TLEs) carry no uncertainty data. Any collision probability computed from them needs an assumed or fitted position error. This project fits that error from the growth of prediction error with element-set age.
- Miss distances below a few km are inside SGP4's own error at typical element ages, so a 54 m screening result is not a 54 m prediction. That is why the uncertainty model comes before any probability.
- Probabilities here will not match operator numbers, which use proprietary tracking data and covariances.
- Asset value (default $500,000 per satellite) is a placeholder assumption, not a sourced figure. Combined hard-body radius defaults to 10 m, also an assumption.
- The screening window starts at the newest element epoch in the snapshot, so its first hours may already be in the past.
- Assets are the Starlink group. Everything else in the snapshot is treated as debris. Asset-vs-asset pairs are not screened.

## Plan

1. Collect daily snapshots (`collect_tles.py`, scheduled in `.github/workflows/snapshot.yml`). Done.
2. Screen pairs with SGP4 (`screen.py`). Done.
3. Fit position error against element-set age using successive snapshots (or historical element sets).
4. Compute 2D collision probability, rank by expected loss, flag maneuver candidates (`risk.py`, placeholder model for now).
5. Validate the high-risk list against CelesTrak's published SOCRATES conjunction reports.

## Data

Orbital data from CelesTrak (celestrak.org). Snapshots live in `data/raw/YYYY-MM-DD/`.
