# Live satellite page

A 3D globe of about 300 real objects (Starlink sample, stations, four debris clouds), moving live in the browser from public CelesTrak element sets. It also finds the closest passes among the objects shown and gives an illustrative collision probability.

## How it works

1. `.github/workflows/live-data.yml` runs every 3 hours and runs `tools/fetch_live.py`.
2. The script makes one request per group to CelesTrak, one after another with a 6 second pause, stops at the first error, and writes `docs/data/sats.json`. If anything fails, the old file stays.
3. The workflow commits the file if it changed.
4. `docs/index.html` is served by GitHub Pages. In the browser, `satellite.js` (SGP4) turns the element sets into positions for the current second.

CelesTrak publishes new GP data about every 2 hours and asks for one download per update. Every 3 hours stays inside that. Do not shorten the schedule.

## Set up (once)

1. Copy these files into the repo root (nothing here replaces an existing file, but check that you have no `docs/` folder or workflow with the same names): `docs/`, `tools/fetch_live.py`, `.github/workflows/live-data.yml`, `LIVE.md`.
2. Commit and push.
3. On GitHub: Actions, then "live-data", then "Run workflow". Wait for it to go green. It should add one commit that creates `docs/data/sats.json`.
4. On GitHub: Settings, then Pages. Under "Build and deployment" pick "Deploy from a branch", branch `main`, folder `/docs`. Save.
5. After a minute or two the page is at `https://markgebrane.github.io/conjunction-ranker/`.

If `asof_ids.json` exists in the repo root, the objects in it are always included in the sample.

## Things to check after the first real run

- The red "test data" banner must not appear. The page header should say how old the data is and show about 300 objects.
- Pages must rebuild after each data commit. Open Actions and look for "pages-build-deployment" after a data commit. If it does not run, the page keeps showing old data, and the header's data age will show it.
- GitHub can pause scheduled workflows in a public repo after a long period of no activity (about 60 days). If the data age keeps growing, re-run the workflow by hand.

## Limits

- Public element sets, not operator data. Fresh ones are typically within a few kilometres; the error grows with age.
- The close-approach list only covers the objects shown, and its distances inherit those errors.
- The probability is an illustration with an assumed uncertainty. It is not validated.
- CelesTrak's usage policy does not say whether republishing its data is allowed. The page credits CelesTrak. If you want certainty, ask them before promoting the page widely.
