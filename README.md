# Conjunction risk ranker

Ranks satellite close approaches by expected loss, not just by miss distance, and estimates its own uncertainty from data.

## Status

Data collection running. Screening, uncertainty model and ranking: not started.

## Limitations (read first)

- Public orbital element sets (TLEs) carry no uncertainty data. Any collision probability computed from them needs an assumed or fitted position error. This project fits that error from the growth of prediction error with element-set age.
- Probabilities here will not match operator numbers, which use proprietary tracking data and covariances.
- Asset values are public launch-cost estimates and are assumptions, not facts.

## Plan

1. Collect daily snapshots (`collect_tles.py`, scheduled in `.github/workflows/snapshot.yml`).
2. Screen pairs with SGP4 and find time and distance of closest approach.
3. Fit position error against element-set age using successive snapshots.
4. Compute 2D collision probability, rank by expected loss, add a simple maneuver rule.
5. Validate the high-risk list against CelesTrak's published SOCRATES conjunction reports.

## Data

Orbital data from CelesTrak (celestrak.org). Snapshots live in `data/raw/YYYY-MM-DD/`.
