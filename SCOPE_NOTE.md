# Scope note: what the live page does not show

Two versions of the same note: a short one for the page, and a longer one for LIVE.md.
No em dashes. ESA figures are from the Space Environment Report 2026 (Issue 10.1, dated 8 September 2026). Page counts are from CelesTrak on 22 December 2026.

## Short version, for the page (under the search card or in the footer)

**What this page does not show.** It plots what CelesTrak publishes as element sets: the active satellites, stations, about 10,000 objects with DEB in their name, the objects named R/B (rocket bodies) and CelesTrak's analyst objects. ESA estimates about 68,450 objects larger than 10 cm in orbit, about 11,300 of them active payloads, plus 1.5 million debris objects between 1 and 10 cm. Defunct satellites that CelesTrak no longer lists as active and objects it does not label are not on the page, and nothing below about 10 cm is tracked at all. So an empty close-approach list means nothing in this data came close. It does not mean the object is safe. Collision probabilities here are experimental and not validated.

## Long version, for LIVE.md

### Scope and what is missing

The live page uses only data that CelesTrak publishes as current element sets. For debris it asks CelesTrak for every object whose name contains DEB and keeps the names that contain " DEB". On 22 December 2026 that was 10,326 objects, of which about 10,100 were fresh enough (element set under 10 days old) to be plotted. Element sets with catalogue numbers of 100000 and above are included; CelesTrak ran out of five-digit numbers in July 2026.

ESA's Space Environment Report 2026 (Issue 10.1, 8 September 2026) puts the real population much higher. Using the MASTER model reference population of 1 February 2026, it estimates:

- about 68,450 objects larger than 10 cm, of which about 11,300 are active payloads;
- about 1.5 million debris objects from 1 cm to 10 cm;
- about 230 million debris objects from 1 mm to 1 cm.

Objects below roughly 10 cm are not tracked, so no public element set exists for them. Of the roughly 29,000 tracked objects that are not active payloads (my arithmetic from ESA's tracked and payload totals), the page shows the ones named as debris or as rocket bodies, plus the analyst objects. Unnamed objects and defunct satellites that are no longer listed as active are not shown. A fuller tracked catalogue is distributed through Space-Track, whose terms this project does not use on the public page.

What this means for reading the page:

1. A short close-approach list is a statement about the objects in this data only.
2. The probability numbers are experimental. The error model behind them has been checked against SpaceX's own ephemerides for Starlink at 450 to 500 km only. It has not been validated for debris or for other orbits.
3. Recall and miss-distance claims made elsewhere in this repository apply to the SOCRATES comparison set, not to the full debris environment.

Source: ESA Space Debris Office, Space Environment Report 2026, https://www.sdo.esoc.esa.int/environment_report/Space_Environment_Report_latest.pdf
