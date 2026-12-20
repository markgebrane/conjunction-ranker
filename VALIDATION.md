# Validation: what is checked, what is not

This page states what has been tested, on how much data, and what it does and does not show. Dates are 2026-12-19 to 2026-12-20 unless noted. Every result below comes from one snapshot, so treat each as a first measurement, not a rate.

## 1. Detection: do we find the same close approaches as SOCRATES?

Method: element sets are rebuilt as they were at the time SOCRATES computed its list (`fetch_asof.py`, from Space-Track history), then screened with the same window start (`screen.py`), then compared event by event (`recall_report.py`).

Result: all 64 SOCRATES events in the matched set were found. With 64 of 64, the lower bound on recall is about 94% (95% confidence).

What this shows: the screener agrees with an independent public screener on geometry.
What it does not show: that the close approaches are physically real, or that any collision probability is right. Both tools use the same kind of orbit propagation (SGP4) and public element sets, so they can share the same error. Precision is only meaningful for the objects SOCRATES covers.

## 2. How wrong are public element sets? Starlink, against SpaceX's own published trajectories

Sample: 100 Starlinks, one release each, forecast horizon of 36 hours or less (the clean window). SpaceX ephemeris data is read from its public mirror and is not committed to this repository.

| Element-set age | Median distance from the ephemeris | 90th percentile |
|---|---|---|
| 0 to 0.5 d | 1.45 km | 3.9 km |
| 0.5 to 1 d | 3.9 km | 8.65 km |
| 1 to 2 d | 7.74 km | 18.95 km |

The error is almost all along-track. Radial and cross-track residuals are close to zero. The signed along-track residual (element set minus ephemeris) has a median of +0.96, +3.05, +6.29 and +7.87 km for ages 0 to 0.5, 0.5 to 1, 1 to 2 and 2 to 3 days: the element set is ahead of the real satellite by about 4 km per day. A plausible cause is drag decay in the element-set model that the satellites' own thrust counteracts. This is a guess, not a tested explanation. About a quarter of the satellites go the other way, so it is not uniform.

Consequence: after about one day, a Starlink position from public element sets is off by more than the 5 km screening threshold.

## 3. Is the fitted uncertainty calibrated? (asset class, same 100 Starlinks)

Share of residuals inside the fitted one-sigma, nominal 68%:

| Age | Radial | Along-track | Cross-track |
|---|---|---|---|
| 0 to 0.5 d | 0.84 | 0.88 | 0.55 |
| 0.5 to 1 d | 0.87 | 0.94 | 0.67 |
| 1 to 2 d | 0.95 | 0.96 | 0.79 |

Radial and along-track sigma are wider than needed. Cross-track sigma is slightly too narrow at fresh ages. The 3D 95% bound is not optimistic (0.95, 0.97, 0.98 for the three age bins). No recalibration has been applied.

## 4. How reliable is SpaceX's own forecast? (release against the next release)

Sample: 100 Starlinks, two releases each; 40 of them have three. Comparisons of an older release against a newer one.

| Horizon of the older release | Median difference | Share over 5 km |
|---|---|---|
| 0 to 12 h | 43 m | 0.0% (0 of 3,483) |
| 12 to 24 h | 108 m | 2% |
| 24 to 36 h | 226 m | 5% |
| 36 to 48 h | 348 m | 11% |

Seven of the 100 satellites carry every comparison over 5 km, and their published covariance was not larger than the others. The published uncertainty did not warn about them. In a first persistence check on 40 satellites, 1 of 5 repeated in the next pair, which is too few to conclude anything.

Consecutive releases share inputs, so a small difference does not prove the forecast is accurate. It is a lower bound on the real error.

Decision: the ephemeris input (`--ephem`) is optional and off by default. Its default limit is 24 hours from the release start. For trials, 12 hours is the horizon the data supports (`--ephem-max-horizon-h 12`). The default will change only after further snapshots.

## 5. What is not validated

- The collision probability itself. No independent probability exists to compare it with, and none of the checks above tests it.
- The false-alarm rate for Starlinks in general. The 100 satellites were chosen because SOCRATES listed them in close approaches, so they are enriched for such events: 72 encounters under 5 km in one day, against 4 to 6 for random samples of 100 Starlinks. Counts from the selected set must not be quoted as rates.
- The debris side. There is no operator-quality data for debris. Its element sets are older (several days at times) and contribute most of the combined uncertainty once the asset position is good.
- Asset value ($500,000) and hard-body radius (10 m) remain placeholders.
- Everything above is a single snapshot of about 100 satellites. Repeats on later days are needed before any figure here is called a result.

## Reproduce

```
python recall_report.py ...          # section 1
python compare_ephem.py ... --max-horizon-h 36   # sections 2 and 3
python resid_bias.py results/ephem_compare.csv   # section 2, signed residuals
python compare_releases.py data/ephem --truth-h 24 --out results/release_compare_24.csv   # section 4
python gross_by_sat.py results/release_compare_24.csv
python gross_sigma.py results/release_compare_24.csv
python persistence.py results/release_compare_24.csv
python ab_diff.py results/ab_tle.csv results/ab_ephem.csv data/ephem   # selection effect, section 5
```

Space-Track history and SpaceX ephemeris files are not committed (terms of use).
