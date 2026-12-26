# Validation: what is checked, what is not

Status: updated 2026-12-26. This page has two halves. "Overview" says what each kind of check can and cannot show. "Measured results" holds the first measurements (a single snapshot, 2026-12-19 to 2026-12-20). "Ongoing checks" at the end describes what is being collected now and how it will be judged. Numbers marked TBD are filled in only after the test has run.

## Overview

The project screens public orbital data for close approaches (pairs closer than 5 km within 24 h, 20 s step, top 6 per object) and ranks them. The public page is a screening tool. It is not a collision warning service and must not be used for manoeuvre decisions.

Every number on the page falls into one of four layers. Each layer has its own truth source and its own ceiling.

| Layer | Question | Truth used | Ceiling | Status |
|---|---|---|---|---|
| 1. Input data | Are the element sets fresh, complete and correctly transcribed? | Source files, catalogue counts, cross-source key match | Checks the pipeline, not physics | Age gates and counts running; key match and coverage gap measured once (see Input checks) |
| 2. Orbit error | How wrong are public element sets as a function of age? | SpaceX ephemerides (Starlink only) | About a third of objects; no debris | Measured once on 100 Starlinks (see Measured results, parts 2 and 3); repeats on later days TBD |
| 3. Miss distance and probability | Is the stated uncertainty honest? | Starlink ephemerides, and later element sets for the same pair | Later element set has its own error of about 1 km | Per-axis calibration measured once (part 3); event-level archive collecting since 2026-12-25, first evaluation TBD |
| 4. Detection | Do we find what a reference screen finds? | SOCRATES list | Same kind of propagation and inputs, so a regression test only | 64 of 64 matched events found (part 1) |

Data sources:
- Public page and public dataset: CelesTrak GP data only.
- Space-Track GP data: private archive, used only for cross-checks. Nothing derived from it is published at present, and Space-Track history files and SpaceX ephemeris files are kept out of the repository.
- Space-Track's published terms (Help, Data Requests, "Redistribution of Basic SSA Information") give blanket approval for redistribution of basic SSA data (TLE and OMM, SATCAT, decay) on condition of appropriate citation. If Space-Track data is ever published, cite it, for example: "Orbital data: Space-Track.org (USSPACECOM / 18th Space Defense Squadron)". This wording is a suggestion, not their required text. The terms can change without notice, so keep a dated copy of the page. Anything beyond basic data (conjunction data messages, operator ephemerides) is outside that approval.

## Measured results (first snapshot, 2026-12-19 to 2026-12-20)



This page states what has been tested, on how much data, and what it does and does not show. Dates are 2026-12-19 to 2026-12-20 unless noted. Every result below comes from one snapshot, so treat each as a first measurement, not a rate.

### 1. Detection: do we find the same close approaches as SOCRATES?

Method: element sets are rebuilt as they were at the time SOCRATES computed its list (`fetch_asof.py`, from Space-Track history), then screened with the same window start (`screen.py`), then compared event by event (`recall_report.py`).

Result: all 64 SOCRATES events in the evaluated window were found. The window is 2026-12-20 01:00 to 2026-12-22 01:00 UTC. The input file `socrates_asof.csv` is a filtered extract of SOCRATES, not its full list: 81 events over 2026-12-19 to 2026-12-25 for 64 distinct asset satellites (Starlinks), of which 64 fall inside the window and 17 outside it. How the extract was chosen is not recorded in this repository. With 64 of 64, the lower bound on recall is about 94% (95% confidence), for those events only.

What this shows: the screener agrees with an independent public screener on geometry.
What it does not show: that the close approaches are physically real, or that any collision probability is right. Both tools use the same kind of orbit propagation (SGP4) and public element sets, so they can share the same error. Precision is only meaningful for the objects SOCRATES covers.
What it does not cover: this is 64 events in one 2-day window, with Starlinks as the asset, using element sets from Space-Track history. It is not a recall figure for the live page, which uses CelesTrak groups and misses some objects (see Input checks), and it says little about debris.

### 2. How wrong are public element sets? Starlink, against SpaceX's own published trajectories

Sample: 100 Starlinks, one release each, forecast horizon of 36 hours or less (the clean window). SpaceX ephemeris data is read from its public mirror and is not committed to this repository.

| Element-set age | Median distance from the ephemeris | 90th percentile |
|---|---|---|
| 0 to 0.5 d | 1.45 km | 3.9 km |
| 0.5 to 1 d | 3.9 km | 8.65 km |
| 1 to 2 d | 7.74 km | 18.95 km |

The error is almost all along-track. Radial and cross-track residuals are close to zero. The signed along-track residual (element set minus ephemeris) has a median of +0.96, +3.05, +6.29 and +7.87 km for ages 0 to 0.5, 0.5 to 1, 1 to 2 and 2 to 3 days: the element set is ahead of the real satellite by about 4 km per day. A plausible cause is drag decay in the element-set model that the satellites' own thrust counteracts. This is a guess, not a tested explanation. About a quarter of the satellites go the other way, so it is not uniform.

Consequence: after about one day, a Starlink position from public element sets is off by more than the 5 km screening threshold.

### 3. Is the fitted uncertainty calibrated? (asset class, same 100 Starlinks)

Share of residuals inside the fitted one-sigma, nominal 68%:

| Age | Radial | Along-track | Cross-track |
|---|---|---|---|
| 0 to 0.5 d | 0.84 | 0.88 | 0.55 |
| 0.5 to 1 d | 0.87 | 0.94 | 0.67 |
| 1 to 2 d | 0.95 | 0.96 | 0.79 |

Radial and along-track sigma are wider than needed. Cross-track sigma is slightly too narrow at fresh ages. The 3D 95% bound is not optimistic (0.95, 0.97, 0.98 for the three age bins). No recalibration has been applied.

### 4. How reliable is SpaceX's own forecast? (release against the next release)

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

### 5. What is not validated

- The collision probability itself. No independent probability exists to compare it with, and none of the checks above tests it.
- The false-alarm rate for Starlinks in general. The 100 satellites were chosen because SOCRATES listed them in close approaches, so they are enriched for such events: 72 encounters under 5 km in one day, against 4 to 6 for random samples of 100 Starlinks. Counts from the selected set must not be quoted as rates.
- The debris side. There is no operator-quality data for debris. Its element sets are older (several days at times) and contribute most of the combined uncertainty once the asset position is good.
- Asset value ($500,000) and hard-body radius (10 m) remain placeholders.
- Everything above is a single snapshot of about 100 satellites. Repeats on later days are needed before any figure here is called a result.

### Reproduce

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

## Ongoing checks

### Predictions archive (collecting since 2026-12-25)

Every run is stored: pair, time of closest approach, miss, relative speed, element epochs, class, and a flag for lists that were full. The evaluator then measures two things:
- Survival: of predicted events at a given lead time, how many still appear in the last run before the pass. Events where either object already had a full top-6 list are excluded, because a pass missing from a full list may only have been pushed out.
- Realised miss: the same event recomputed with a strictly newer element set from the public dataset, never the set the prediction used.

Class pairs are reported separately, and Starlink to Starlink first. They are the largest group in the archive, and the measured Starlink element-set drift (part 2 above) means results for them should not be pooled with other classes.

### Calibration and pre-registered expectations

Test: for each lead-time bin, the share of events where the realised miss falls inside the predicted 1 sigma and 2 sigma interval. A calibrated model gives about 68% and 95%.

Proposed acceptance, set before the first evaluation: in bins with at least 200 events, 1 sigma coverage between 61% and 75%, and 2 sigma coverage between 91% and 99%. Bins under 20 events print n/a. Thresholds may be revised only before the first evaluation, never after.

Expectation, also set before the first evaluation: part 3 above found the fitted sigma too wide in radial and along-track and slightly too narrow in cross-track at fresh ages. The event-level test measures miss distance, not per-axis residuals, so the two are not directly comparable. If coverage comes out above the upper bound, that means the stated uncertainty is conservative, not that it passes.

Pc: cannot be validated directly, because real collisions are far too rare. Pc stays labelled "experimental, not validated" on the page and in any post. Calibration of the miss distribution is the strongest claim available.

### Known limits of the archive checks

- Selection bias: events are chosen because they look close. Their realised miss tends to be larger (regression to the mean). For passes at 4 to 5 km, "realised under 5 km" will hover near 50% even for a perfect model.
- Pseudo-truth floor: a later SGP4 run differs from reality by about 1 km, so the test cannot resolve errors below that.
- Closest pass per pair: only the closest pass per pair per run is kept, so repeat passes within the window are not scored.
- Coverage leans toward payloads. Debris has sparser and older element sets.
- Precision, not recall: the archive scores predictions that were made, not events that were missed.
- Manoeuvres are not detected for most objects.

### Input checks (first results)

- Key match, first run: the private Space-Track file for 2026-12-25 against 4 public CelesTrak daily files. 60,965 of 68,233 private keys (89.35%) also exist in the public files, and 2 of those 60,965 matched rows differ in any orbital element (0.003%). Both differences are small and look like an element set re-issued at the same epoch, not a parsing error; this was not checked row by row. Object names differ on 7,913 matched rows, in formatting only in the examples inspected (for example HULIANWANG DIGUI 249 against HULIANWANG DIGUI-249, or a provisional name against a designator).
- Coverage gap, first measurement: of 29,484 distinct objects with a new element set in the private archive on 2026-12-25, 2,853 (9.7%) appear in none of the public files. By the private archive's classes: 2,733 payloads, 69 debris, 50 rocket bodies and 1 unknown. CelesTrak's group list has no group for inactive payloads, so these are most likely defunct satellites outside the active group. The public screen does not see them. Space-Track data would cover them but is not used publicly (see Data sources).
- Coverage test, first result: the same screen was run twice for one day (window starting 2026-12-26 00:00 UTC, 1 day, 5 km), for a random 1,500 of 10,878 Starlinks against all other objects in the private Space-Track file of 2026-12-25. One run used every object, the other left out the 2,848 objects that no public CelesTrak file contains. The full run found 1,513 events and the CelesTrak-only run found 1,368, so 145 events (9.6%, 95% interval 8.2% to 11.2%) were lost. Measured against the full-catalogue baseline, the public screen finds 90.4% of events (88.8% to 91.8%). The loss was similar at every miss distance. The 145 events involve 46 unseen objects (143 payloads and 2 rocket bodies), and 15 of those objects cause 103 events. By name and catalogue number most of them are old satellites, for example several COSMOS satellites and ASAP-S. Two checks passed: no event was lost while the other object was visible, and the CelesTrak-only run produced no event that the full run lacks. Limits: Starlinks as the asset only, one day, element sets at most 3 days old, and Starlink pairs with other Starlinks are not included.
- Rows with epochs in the future are flagged in the private archive (10 on 2026-12-25). They must be excluded from any truth comparison.

## What this project does not claim

- It does not claim to predict collisions.
- It does not claim a validated probability of collision.
- It does not claim that detection against SOCRATES means real conjunctions are found.
- It does not publish individual passes.
- It does not claim accuracy for debris beyond what the checks above show.
- It does not screen objects that CelesTrak's groups omit, about 2,850 mostly defunct payloads on 2026-12-25. Conjunctions involving them are invisible to the page. In the first coverage test this was 9.6% of Starlink events.

## Evaluation schedule

- 2026-12-29 or 2026-12-30: first evaluation on the archive (about 3 to 4 days of runs). Report only what the bins support.
- Weekly after that, with the same method and thresholds.
- Repeat the Starlink ephemeris comparison on later days, since the measured results above are one snapshot.
- Any change to the method is logged below with the reason.

## Revision log

- 2026-12-26: the earlier measured results were kept unchanged. Overview and ongoing checks were added around them.
- 2026-12-26: first key-match and coverage measurements added.
- 2026-12-26: first coverage test added (CelesTrak-only input against the full Space-Track input).
