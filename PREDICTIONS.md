# Prediction archive and checks

Every live-data run predicts close approaches (`passes.json`). This folder of tools keeps those
predictions and measures how good they were once time has passed. Nothing here is a collision warning.
Element sets are public CelesTrak data with errors of kilometres, and the probability numbers on the
page are experimental and not validated.

## What is archived

`tools/archive_predictions.py` turns one run (`passes.json` plus the `sats.json` it was computed from)
into one small Parquet file, `pred-YYYYMMDDTHHMMSSZ.parquet`, with one row per pass:

| column | meaning |
|---|---|
| a, b | NORAD ids, a < b |
| tca | predicted time of closest approach (seconds since 1970, UTC) |
| t0 | when the prediction was made (start of its 24 h window) |
| miss_km, vrel_kms | predicted miss distance and relative speed |
| epoch_a, epoch_b | epoch of the element set each object was predicted from |
| cls_a, cls_b | class of each object |
| trunc | an object's list was full, so some of its passes may be missing |

The passes job keeps only the closest pass of each pair in a window, so a pair that meets twice shows
one of the two passes in a given run.

## Two measurements

`tools/evaluate_predictions.py PRED_DIR ELSETS_DIR` reads the archive and the public element-set dataset
(`elsets-*.parquet`). No network and no download.

1. **Does a prediction survive?** The same pass is predicted by every run whose window contains it, at
   shorter and shorter lead time. For each lead-time bin: the share still listed in the last run before
   the pass, and how far the miss distance and time moved. A pass that was displaced by a closer pass of
   the same pair is counted separately, not as a failure.
2. **How close was it really?** For each pass, both objects are propagated from the element set nearest
   to the pass time that is strictly newer than the one the prediction used. Each earlier prediction is
   compared with that. An element set that is not newer is never used, otherwise a prediction would be
   scored against itself.

## What these numbers do not show

- The later estimate is another SGP4 run on public element sets, good to about 1 km near its epoch. It is
  not ground truth, and differences below about 1 km cannot be told apart.
- Only passes the screening listed are checked. This measures precision, not recall.
- Predicted-close passes are selected for being close, so the later estimate is farther on average. The
  "still under 5 km" share is a floor.
- Only passes whose objects received a newer element set are scored. Starlink and active satellites are
  updated far more often than debris, so the scored sample leans towards them. The report prints the
  coverage by class group.
- The passes job lists at most 6 passes per object, and about 7 in 10 predictions come from a full list. A pass that vanishes from a full list may only have been pushed out by closer ones, so those events are left out of the "still listed" share (their count is printed).
- Bins with fewer than 20 predictions print n/a.

## Run

    python tools/test_predictions.py
    python tools/archive_predictions.py docs/data/passes.json docs/data/sats.json --out out/
    python tools/evaluate_predictions.py pred_dir elsets_dir --json report.json

Needs numpy, scipy, sgp4 and pyarrow.
