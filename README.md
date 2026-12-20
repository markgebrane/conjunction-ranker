# Conjunction risk ranker

Ranks satellite close approaches by expected loss, not just by miss distance, and estimates its own uncertainty from data.

## Status

- Daily snapshots of orbital data: running since 2026-12-20 (GitHub Action).
- Screening (asset vs debris close approaches): working, see below.
- Uncertainty model (error growth vs element age): waiting for about 2 weeks of snapshots.
- Collision probability, expected-loss ranking, validation: not started.

## Run the screening

```
pip install -r requirements-analysis.txt
python screen.py data/raw/2026-12-20 --days 2 --miss-km 5
```

It propagates every object with SGP4, finds asset/debris pairs that approach on a 30 s grid (KD-tree), solves each pair's time of closest approach, and refines it with SGP4. Output: `results/screen_<date>.csv`, one row per encounter, including how old each element set is at the time of closest approach (the input to the uncertainty model).

Checked against brute force at 0.05 s resolution: miss distances agree to within 30 m on the 15 closest encounters, and a 10 s grid finds the same pairs as the 30 s grid.

## Limitations (read first)

- Public orbital element sets (TLEs) carry no uncertainty data. Any collision probability computed from them needs an assumed or fitted position error. This project fits that error from the growth of prediction error with element-set age.
- Miss distances below a few km are inside SGP4's own error at typical element ages, so a 54 m screening result is not a 54 m prediction. That is why the uncertainty model comes before any probability.
- Probabilities here will not match operator numbers, which use proprietary tracking data and covariances.
- Asset values will be public launch-cost estimates and are assumptions, not facts.
- The screening window starts at the newest element epoch in the snapshot, so its first hours may already be in the past.
- Assets are the Starlink group. Everything else in the snapshot is treated as debris. Asset-vs-asset pairs are not screened.

## Plan

1. Collect daily snapshots (`collect_tles.py`, scheduled in `.github/workflows/snapshot.yml`). Done.
2. Screen pairs with SGP4 (`screen.py`). Done.
3. Fit position error against element-set age using successive snapshots.
4. Compute 2D collision probability, rank by expected loss, add a simple maneuver rule.
5. Validate the high-risk list against CelesTrak's published SOCRATES conjunction reports.

## Data

Orbital data from CelesTrak (celestrak.org). Snapshots live in `data/raw/YYYY-MM-DD/`.
