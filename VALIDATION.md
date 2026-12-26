# Validation plan and limits

Status: draft, written 2026-12-26. Numbers marked TBD are filled in only after the test has run.
This file says what is tested, against what, and what the project does not claim. It does not replace the README.

## 1. Scope

The project screens public orbital data for close approaches (pairs closer than 5 km within 24 h, 20 s step, top 6 per object) and ranks them. The public page is a screening tool. It is not a collision warning service and must not be used for manoeuvre decisions.

Every number on the page falls into one of four layers. Each layer has its own truth source and its own ceiling.

| Layer | Question | Truth used | Ceiling | Status |
|---|---|---|---|---|
| 1. Input data | Are the element sets fresh, complete and correctly transcribed? | Source files, catalogue counts, cross-source key match | Checks the pipeline, not physics | Running (age gates, counts); key match TBD |
| 2. Orbit error | How wrong is SGP4 as a function of element age? | Starlink ephemerides (metre level) | Starlink only (about a third of objects); no debris | Error model exists; provenance to be re-checked |
| 3. Miss distance and probability | Is the stated uncertainty honest? | Later element set for the same pair (pseudo-truth) | Pseudo-truth has its own error of about 1 km | Archive collecting since 2026-12-25; first evaluation TBD |
| 4. Recall | Do we find what a reference screen finds? | SOCRATES list | Same SGP4 inputs, so regression test only | Done earlier; see limits |

## 2. Data sources

- Public page and public dataset: CelesTrak GP data only.
- Space-Track GP data: private archive, used only for cross-checks. Nothing derived from it is published at present.
- Space-Track's published terms (Help, Data Requests, "Redistribution of Basic SSA Information") give blanket approval for redistribution of basic SSA data (TLE and OMM, SATCAT, decay) on condition of appropriate citation. If Space-Track data is ever published, cite it, for example: "Orbital data: Space-Track.org (USSPACECOM / 18th Space Defense Squadron)". This wording is a suggestion, not their required text. The terms can change without notice, so keep a dated copy of the page.
- Anything beyond basic data (conjunction data messages, operator ephemerides) is outside that approval.

## 3. Layer 1: input data

Checks already enforced in the pipeline:
- Element sets older than 10 days are dropped, and the count is reported (`stale_dropped`).
- Asset ephemerides older than 1.0 day are not used (`ASSET_MAX_AGE_D`).
- Failed source groups are listed (`failed_groups`), and a run with a failed group does not publish silently.

Checks still to run:
- Key match: for every (norad_id, epoch) present in both CelesTrak and Space-Track, compare all orbital elements. Expected result: identical, because both come from the same source. Any mismatch is a pipeline bug. Result: TBD.
- Rows with epochs in the future are flagged in the private archive (10 on 2026-12-25). They must be excluded from any truth comparison.

## 4. Layer 2: orbit error against ephemerides

Method: for Starlink satellites, propagate each element set with SGP4 and compare position with the published ephemeris at the same time. Bin the error by element age (0 to 6 h, 6 to 12 h, and so on up to 3 days). Report median and 95th percentile per bin.

Rules:
- The published ephemeris uncertainty stays at 1x until this test supports another value. No shrinking on intuition.
- Results apply to Starlink only. For other classes, the page says the uncertainty is unverified.

Result: TBD.

## 5. Layer 3: miss distance, calibration and Pc

Predictions archive: every run is stored (pair, time of closest approach, miss, relative speed, element epochs, class, truncation flag). The evaluator then measures:
- Survival: of predicted events at a given lead time, how many still appear in the last run before the pass. Events where either object already had a full top-6 list are excluded, because a pass missing from a full list may only have been pushed out.
- Realised miss: the same event recomputed with a strictly newer element set from the public dataset, never the set the prediction used.

Calibration test: for each lead-time bin, the share of events where the realised miss falls inside the predicted 1 sigma and 2 sigma interval. A calibrated model gives about 68% and 95%.

Proposed acceptance (set now, before looking at results): in bins with at least 200 events, 1 sigma coverage between 61% and 75%, and 2 sigma coverage between 91% and 99%. Bins under 20 events print n/a. These thresholds are a proposal and should be revised only before the first evaluation, not after.

Pc: cannot be validated directly, because real collisions are far too rare. Pc stays labelled "experimental, not validated" on the page and in any post. Calibration of the miss distribution is the strongest claim available.

## 6. Layer 4: recall

Recall against SOCRATES measures whether the screening code finds what a reference screen finds from the same kind of input. It is a regression test. It does not show that real conjunctions are found, and results must not be described that way. Recall by miss-distance bin is reported so weak bins are visible.

## 7. Known limits

- Selection bias: events are chosen because they look close. Their realised miss tends to be larger (regression to the mean). For passes at 4 to 5 km, "realised under 5 km" will hover near 50% even for a perfect model.
- Pseudo-truth floor: a later SGP4 run differs from reality by about 1 km, so the test cannot resolve errors below that.
- Closest pass per pair: only the closest pass per pair per run is kept, so repeat passes within the window are not scored.
- Coverage leans toward payloads. Debris has sparser and older element sets.
- Precision, not recall: the archive scores predictions that were made, not events that were missed.
- Stale or unmodelled manoeuvres are not detected for most objects.

## 8. What this project does not claim

- It does not claim to predict collisions.
- It does not claim a validated probability of collision.
- It does not claim recall against real conjunctions.
- It does not publish individual passes.
- It does not claim accuracy for debris beyond what layers 1 and 3 show.

## 9. Evaluation schedule

- 2026-12-29 or 12-30: first evaluation on the archive (about 3 to 4 days of runs). Report only what the bins support.
- Weekly after that, with the same method and thresholds.
- Any change to the method is logged below with the reason.

## 10. Revision log

- 2026-12-26: first draft.
