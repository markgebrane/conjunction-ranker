# Element-set dataset

A growing, deduplicated table of public orbital element sets, built from the same CelesTrak data the live page uses. It is meant for testing and fitting position-error models, not as a catalogue of conjunction events.

## Where it is

GitHub release assets, one release per month (`data-YYYY-MM`), one pair of files per UTC day:

- `elsets-YYYY-MM-DD.parquet`
- `elsets-YYYY-MM-DD.manifest.json` (row count, SHA-256, epoch range, class counts, quality-flag counts, the snapshots that were appended)

Nothing is committed to the repository, so its history does not grow.

## How it is built

`.github/workflows/dataset.yml` runs after every fresh live-data run (about every 3 hours). It reads the `sats.json` that the site serves, so it makes no CelesTrak request of its own. `tools/append_elsets.py` keeps only element sets whose (NORAD id, epoch) is not in the last 11 days of files. Each element set is therefore stored exactly once, on the day it was first seen. The first run stores everything currently live (about 27,000 rows with epochs up to 10 days old); later runs add only what CelesTrak has updated, so a day is much smaller.

History starts on the first run. CelesTrak does not offer a bulk history, so nothing earlier can be added from this source.

## Columns

| column | meaning |
|---|---|
| norad_id | NORAD catalogue number (integer; six digits for the newest objects) |
| object_name, object_id, cls | name, international designator, class used by the page (starlink, active, station, debris, rocket, analyst) |
| epoch | element-set epoch, UTC |
| mean_motion, eccentricity, inclination, ra_of_asc_node, arg_of_pericenter, mean_anomaly | the mean elements, in CelesTrak units (revolutions per day, degrees) |
| bstar, mean_motion_dot, mean_motion_ddot | drag and rate terms as published |
| first_seen_utc | when the file this row came from was generated |
| epoch_age_h_at_first_seen | hours between epoch and first_seen_utc |
| qc_flags | semicolon separated, empty when clean |
| source | always CelesTrak GP (public) |

## Quality flags

Rows are flagged and kept, never dropped, so a clean subset is a filter anyone can repeat.

- `future_epoch`: epoch more than 5 minutes after the file was generated
- `low_perigee`: perigee below 150 km (decaying; SGP4 is unreliable)
- `bstar_extreme`: absolute BSTAR above 0.1
- `invalid_elements`: eccentricity outside [0, 1) or mean motion not positive

Upstream of this table, the live data already drops element sets older than 10 days and is refused when too small or too different from the previous file (`tools/check_data.py`).

## Loading it

```python
import pandas as pd, glob
df = pd.concat(pd.read_parquet(f) for f in sorted(glob.glob("elsets-*.parquet")))
clean = df[df.qc_flags == ""]
```

## What it is not

- It has no labels. Element sets are not truth. To fit or test an error model you need a reference, for example the next element set for the same object, or an independent ephemeris.
- It is not complete: it holds the active catalogue, stations, objects named DEB or R/B, and CelesTrak's analyst group. CelesTrak has no group for defunct satellites and no full-catalogue query, and the full Space-Track catalogue is not used.
- The `analyst` class is tracked objects without an official catalogue number; filter it out if you want only catalogued objects. Space-Track data is not used here and is not redistributed.
- Public element sets have errors of kilometres. Do not read a miss distance computed from them as a warning.
- Check CelesTrak's terms before redistributing the files beyond this repository.
