# Live satellite page

A 3D globe of every active satellite in the public CelesTrak catalogue (about 17,000: Starlink, other active satellites, stations) plus every object CelesTrak names as debris (about 10,000), the rocket bodies it names R/B and its analyst objects, moving live in the browser from public element sets. Select any object (click, or search by name or NORAD id) and the page searches the whole catalogue for its closest passes in the next 12 hours. It also gives an illustrative collision probability.

## How it works

1. `.github/workflows/live-data.yml` runs every 3 hours. It runs `tools/fetch_live.py`, which makes 5 CelesTrak requests (stations, the active catalogue, a search for names containing DEB, a search for names containing R/B, and the analyst group; one after another, 6 second pause, stops at the first error; the last two are optional and skipped if CelesTrak refuses them), drops element sets older than 10 days, classifies Starlink by name, and writes `docs/data/sats.json` (about 11 MB, about 1.8 MB over the wire once gzipped by Pages; estimate).
2. `tools/check_data.py` checks the file (source, enough objects per class, no duplicates, nothing stale, fresh timestamp) and, on scheduled runs, that it is not more than 15% smaller than the file that is live now. If any check fails, nothing is deployed and the old site stays up.
3. The workflow deploys the `docs/` folder to GitHub Pages with the official Pages actions. The data file is NOT committed, so the repository history does not grow with every refresh.
4. A push that changes the page or the workflow redeploys the site using the data file already live. It never calls CelesTrak.
5. In the browser, `satellite.js` (SGP4, served from `docs/vendor/`) turns the element sets into positions. All objects are propagated at two keyframes (30 s apart, 120 s at high speed) and interpolated every frame; the selected object is always propagated exactly.
6. The close-approach search runs in a Web Worker (`docs/worker.js`): it skips objects whose altitude band cannot meet the target's, scans the rest every 60 s for 12 hours, refines each local minimum below 500 km by a ternary search, and drops co-moving neighbours (relative speed under 0.3 km/s). The altitude filter uses a 250 km margin, which is exact for the 200 km that is reported. With about 27,000 objects a search took 11 to 12 s in a headless Chrome test on a shared 2-core machine; a desktop should be faster.

CelesTrak publishes new GP data about every 2 hours and asks for one download per update. Every 3 hours stays inside that. Do not shorten the schedule, and do not run the workflow by hand repeatedly (each manual run is one CelesTrak download).
7. After every fresh fetch, `tools/build_passes.py` precomputes the closest passes for every object (see "Precomputed passes" below) and writes `docs/data/passes.json`. It makes no CelesTrak call. If it fails, the last good file is kept and the site is still deployed.
8. `.github/workflows/dataset.yml` runs after every fresh live-data run and stores the element sets that are new since the last run as release assets (see `DATASET.md`). It reads the file the site serves, makes no CelesTrak call, and cannot affect the site if it fails. It is the only workflow with `contents: write`.

## Precomputed passes

`tools/build_passes.py` reads `sats.json`, propagates all objects over the next 24 hours every 20 s with SGP4, and compares every pair (not just one object against the rest). At each step a KD-tree finds all pairs within about 200 km, which is wide enough that a pass under 8 km cannot be missed at relative speeds up to 20 km/s. The straight-line relative motion around each sample gives a candidate time of closest approach, and each candidate under 8 km is refined with Newton steps on real SGP4 states. Passes under 5 km are listed (closest 6 per object) with partner, time, miss distance and relative speed.

- Pairs that move together (relative speed under 0.3 km/s and within 200 km for at least half of the window) are counted, not listed. A slow pass that is not like that is not listed either; this differs from the browser search, which does list it.
- The file is checked before it is used: it must be fresh, cover at least 90% of the objects, contain only well-formed passes inside the window, and not have lost more than 60% of its passes against the file that is live. A refused file keeps the previous one.
- `tools/test_passes.py` compares the job with an independent brute-force search on 300 dense orbits: all 213 passes found, none extra, miss distance within 0.005 km.
- The page shows this list the moment an object is selected. The button runs the old in-browser search (12 hours, up to 200 km).
- Public element sets have errors of kilometres. A pass at 1 km here is a screening result, not a warning, and the page says so. Do not quote a collision probability from it before the probability model is validated.
- Add `docs/data/passes.json` to `.gitignore`, like `sats.json`. It is not committed.

## Daily history

`.github/workflows/snapshot.yml` has a second job, `growth`. Once a day (after the TLE snapshot, also if that failed) it downloads the `sats.json` that is live on the site, runs `tools/append_growth.py`, and commits one line to `docs/data/growth.csv`: date, catalogue size (rows CelesTrak returned for the active group), objects shown, count per class, stale sets dropped. It refuses data that is stale (over 12 hours) or fails the checks, and never writes two rows for the same day. It makes no CelesTrak call. The page reads the file and says how much the catalogue grew since the first row. A push made by the workflow token does not start other workflows, so this commit does not redeploy; the next scheduled live-data run publishes it (within 3 hours).

`python tools/test_growth.py` tests it.

## Set up (once)

Order matters:

1. Settings, Pages, "Build and deployment", Source: choose "GitHub Actions". (The live site keeps serving until the first deploy.)
2. Copy these files in, then commit and push: `docs/` (including `docs/worker.js` and `docs/vendor/`), `tools/fetch_live.py`, `tools/check_data.py`, `tools/test_live_data.py`, `.github/workflows/live-data.yml`, `LIVE.md`.
3. Stop tracking the data file and ignore it: add the line `docs/data/sats.json` to `.gitignore`, then `git rm --cached docs/data/sats.json`.
4. The push starts a run that reuses the live data and deploys. If it only prints a notice ("No usable data on the live site yet"), open Actions, then "live-data", then "Run workflow" once.
5. The page is at `https://markgebrane.github.io/conjunction-ranker/`.

## Tests

`python tools/test_live_data.py` (no network, no pytest) covers the data checks, the stale filter, Starlink classification, de-duplication, the drop-versus-live check, and that a failed fetch or failed check leaves the old file in place.

`python tools/test_elsets.py` (needs pyarrow) checks that each element set is stored once across runs and days, that bad inputs are refused, and that suspicious rows are flagged and kept.

`python tools/test_passes.py` (needs numpy, scipy, sgp4) checks the passes job against a brute-force search and checks that bad passes files are refused.

The worker was checked against an independent brute-force scan (Python `sgp4`, 10 s grid, every local minimum refined at 0.25 s) on three targets over 13,140 synthetic objects: the closest 5 to 8 passes agree within about 0.3 km, the differences being the scan's own resolution.

## Things to check after a run

- The red "test data" banner must not appear. The header should show the data age, the median element set age and the object count.
- Actions: each scheduled run should show a green "build" and "deploy". A red "build" means a fetch or a data check failed; the site is unchanged and the log says why.
- GitHub can pause scheduled workflows in a public repo after a long period without activity (about 60 days). If the data age keeps growing, re-run the workflow by hand.
- GitHub may delay or skip scheduled runs. 4 scheduled runs in 34 hours were seen against about 11 expected, so a data age of 8 to 12 hours happens. The header turns red after 8 hours.

## Limits

- Public element sets, not operator data. Fresh ones are typically within a few kilometres; the error grows with age.
- The satellites are the whole public active catalogue. Debris is every CelesTrak object with DEB in its name (10,326 on 22 December 2026, 10,100 or so after the stale filter). Rocket bodies are every object whose name contains R/B (and not DEB); analyst objects are CelesTrak's analyst group (tracked, but without an official catalogue number, so their element sets can be of lower quality and are kept as a separate class). Both lists are optional: if CelesTrak refuses either request, the update goes on without it, makes no further request, and the page says which list is missing (`failed_groups` in sats.json). Their counts are not known yet: the first real run sets them, and only then should a minimum be added to `check_data.py`. This is still not the whole tracked catalogue. CelesTrak offers no group for inactive satellites and no full-catalogue query, so defunct payloads that are no longer listed as active, unnamed objects and anything it does not publish are missing, and so are the many millions of pieces too small to track. The full tracked catalogue is distributed through Space-Track, whose terms do not allow redistribution, so it is not used here.
- The close-approach search covers every object on the page and only those, and its distances inherit the errors above. Passes under 200 km are listed; the closest 8 are shown.
- The catalogue grows over time (new launches). The header shows the current count; a history of daily counts is not stored yet.
- The probability is an illustration with an assumed uncertainty. It is not validated.
- CelesTrak's usage policy does not say whether republishing its data is allowed. The page credits CelesTrak. If you want certainty, ask them before promoting the page widely.
- The page still loads fonts from Google Fonts; it works with system fonts if that is blocked.
