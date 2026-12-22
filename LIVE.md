# Live satellite page

A 3D globe of about 260 real objects (a Starlink sample, stations, debris from well-known breakups), moving live in the browser from public CelesTrak element sets. It also finds the closest passes among the objects shown and gives an illustrative collision probability.

## How it works

1. `.github/workflows/live-data.yml` runs every 3 hours. It runs `tools/fetch_live.py`, which makes one request per CelesTrak group (one after another, 6 second pause, stops at the first error), drops element sets older than 10 days, and writes `docs/data/sats.json`.
2. `tools/check_data.py` checks the file (source, enough objects per class, no duplicates, nothing stale, fresh timestamp). If any check fails, nothing is deployed and the old site stays up.
3. The workflow deploys the `docs/` folder to GitHub Pages with the official Pages actions. The data file is NOT committed, so the repository history does not grow with every refresh.
4. A push that changes the page or the workflow redeploys the site using the data file already live. It never calls CelesTrak.
5. In the browser, `satellite.js` (SGP4, served from `docs/vendor/`) turns the element sets into positions for the current second.

CelesTrak publishes new GP data about every 2 hours and asks for one download per update. Every 3 hours stays inside that. Do not shorten the schedule, and do not run the workflow by hand repeatedly (each manual run is one CelesTrak download).

## Set up (once)

Order matters:

1. Settings, Pages, "Build and deployment", Source: choose "GitHub Actions". (The live site keeps serving until the first deploy.)
2. Copy these files in, then commit and push: `docs/` (including `docs/vendor/`), `tools/fetch_live.py`, `tools/check_data.py`, `tools/test_live_data.py`, `.github/workflows/live-data.yml`, `LIVE.md`.
3. Stop tracking the data file and ignore it: add the line `docs/data/sats.json` to `.gitignore`, then `git rm --cached docs/data/sats.json`.
4. The push starts a run that reuses the live data and deploys. If it only prints a notice ("No usable data on the live site yet"), open Actions, then "live-data", then "Run workflow" once.
5. The page is at `https://markgebrane.github.io/conjunction-ranker/`.

## Tests

`python tools/test_live_data.py` (no network, no pytest) covers the data checks, the stale filter, and that a failed fetch or failed check leaves the old file in place.

## Things to check after a run

- The red "test data" banner must not appear. The header should show the data age, the median element set age and the object count.
- Actions: each scheduled run should show a green "build" and "deploy". A red "build" means a fetch or a data check failed; the site is unchanged and the log says why.
- GitHub can pause scheduled workflows in a public repo after a long period without activity (about 60 days). If the data age keeps growing, re-run the workflow by hand.
- GitHub may delay or skip scheduled runs. 4 scheduled runs in 34 hours were seen against about 11 expected, so a data age of 8 to 12 hours happens. The header turns red after 8 hours.

## Limits

- Public element sets, not operator data. Fresh ones are typically within a few kilometres; the error grows with age.
- The object list is a sample (about 260 objects), not the catalogue.
- The close-approach list only covers the objects shown, and its distances inherit those errors.
- The probability is an illustration with an assumed uncertainty. It is not validated.
- CelesTrak's usage policy does not say whether republishing its data is allowed. The page credits CelesTrak. If you want certainty, ask them before promoting the page widely.
- The page still loads fonts from Google Fonts; it works with system fonts if that is blocked.
