# Conjunction risk ranker

Ranks satellite close approaches by expected loss, not just by miss distance, and estimates its own uncertainty from data.

## Status

- Daily snapshots of orbital data: running since 2026-12-20 (GitHub Action).
- Screening (asset vs debris close approaches): working, see below.
- Collision probability and expected-loss ranking (`risk.py`): working, tested against an analytic result and Monte Carlo. It currently runs on a PLACEHOLDER uncertainty model.
- Uncertainty model (error growth vs element age): not fitted yet, needs historical element sets.
- Validation against published conjunction reports: not started.

## Run the screening

```
pip install -r requirements-analysis.txt
python screen.py data/raw/2026-12-20 --days 2 --miss-km 5
```

It propagates every object with SGP4, finds asset/debris pairs that approach on a 30 s grid (KD-tree), solves each pair's time of closest approach, and refines it with SGP4. Output: `results/screen_<date>.csv`, one row per encounter, including how old each element set is at the time of closest approach (the input to the uncertainty model).

Checked against brute force at 0.05 s resolution: miss distances agree to within 30 m on the 15 closest encounters, and a 10 s grid finds the same pairs as the 30 s grid.

## Run the risk step

```
python risk.py results/screen_2026-12-20.csv data/raw/2026-12-20
python test_risk.py
```

For each encounter it re-solves the closest approach, gives each object a position error that grows with the age of its element set (radial, along-track, normal), combines the two in the plane perpendicular to the relative velocity, and integrates the 2D Gaussian over the combined hard-body disk. Output: `results/risk_<date>.csv` with collision probability and expected loss (probability times asset value).

Tests: the integral matches the non-central chi-square result for equal errors, and a 4M-sample Monte Carlo for a correlated, elongated case.

First finding: ranking by probability is not ranking by miss distance. On the 2026-12-20 snapshot the closest approach (54 m) ranks 20th by probability, because the objects involved have different element ages and so different uncertainty. This holds structurally, but the exact order depends on the uncertainty model, which is still a placeholder.

## Limitations (read first)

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
