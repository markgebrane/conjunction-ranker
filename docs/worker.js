/* Close-approach search for one selected object against the whole catalogue.
   Runs in a Web Worker so the page stays responsive (about 27,000 objects x 12 hours).

   Method:
   1. Radial filter: skip objects whose perigee-apogee range cannot come within MARGIN_KM of the
      target's range. An object is never closer than the gap between the two radius ranges, and
      only passes under REPORT_KM (200 km) are reported, so MARGIN_KM = 250 loses nothing; the extra
      50 km covers the short-period wobble of the element sets.
   2. Coarse scan: target and candidate positions every STEP_S seconds. The fastest head-on
      relative speed in low orbit is about 15.5 km/s, so a true miss distance of d shows up at
      the nearest sample as at most sqrt(d^2 + (15.5 * STEP_S / 2)^2); with STEP_S = 60 that is
      465 km extra, so GRID_KM = 500 keeps every pass closer than about 180 km.
   3. Refine each local minimum below GRID_KM by a ternary search on the distance (SGP4 again).
   4. An object is "moving together" with the target (docked module, visiting vehicle, same
      Starlink train, formation flyer) when its relative speed at the pass is below MIN_VREL_KMS
      AND it stays within REPORT_KM of the target for at least half of the window. Those are
      counted (as distinct objects), not listed. A slow pass that is not like that (a crossing
      between nearly co-planar orbits) stays in the list.
   Results are only as good as public element sets (kilometres). */
"use strict";
importScripts("vendor/satellite.min.js" + self.location.search);
const sat = self.satellite;
const MU = 398600.8;                 // km^3/s^2, the value satellite.js uses
const STEP_S = 60, GRID_KM = 500, MARGIN_KM = 250, MIN_VREL_KMS = 0.3, REPORT_KM = 200;

let recs = [], ids = [], epMs = [], rpKm = [], raKm = [], index = new Map(), current = 0;

function tsince(i, tMs) { return (tMs - epMs[i]) / 60000; }
function pos(i, tMs) {
  const r = sat.sgp4(recs[i], tsince(i, tMs));
  return r && r.position && typeof r.position.x === "number" ? r : null;
}
const tick = () => new Promise((res) => setTimeout(res, 0));

function init(objects) {
  recs = []; ids = []; epMs = []; rpKm = []; raKm = []; index = new Map();
  for (const o of objects) {
    let rec; try { rec = sat.json2satrec(o); } catch (e) { continue; }
    if (!rec || rec.error) continue;
    const a = Math.cbrt(MU / Math.pow(rec.no / 60, 2));   // rec.no is rad/min
    index.set(o.NORAD_CAT_ID, recs.length);
    recs.push(rec); ids.push(o.NORAD_CAT_ID);
    epMs.push((rec.jdsatepoch - 2440587.5) * 86400000);
    rpKm.push(a * (1 - rec.ecco)); raKm.push(a * (1 + rec.ecco));
  }
  return recs.length;
}

async function search(m) {
  const my = ++current;
  const k = index.get(m.targetId);
  if (k === undefined) { postMessage({ type: "error", token: m.token, message: "The selected object is not in the propagated list." }); return; }
  const t0 = m.t0, n = Math.floor(m.hours * 3600 / STEP_S) + 1, stepMs = STEP_S * 1000;
  // target track on the grid
  const T = new Float64Array(n * 3);
  for (let s = 0; s < n; s++) {
    const r = pos(k, t0 + s * stepMs);
    if (!r) { T[3 * s] = NaN; continue; }
    T[3 * s] = r.position.x; T[3 * s + 1] = r.position.y; T[3 * s + 2] = r.position.z;
  }
  const lim2 = GRID_KM * GRID_KM, d = new Float64Array(n);
  const best = new Map();            // id -> best pass for that object
  let considered = 0; const comoving = new Set();
  const dist = (i, t) => {
    const a = pos(k, t), b = pos(i, t);
    return a && b ? Math.hypot(a.position.x - b.position.x, a.position.y - b.position.y, a.position.z - b.position.z) : Infinity;
  };
  const total = recs.length;
  for (let i = 0; i < total; i++) {
    if (i % 200 === 0) {
      postMessage({ type: "progress", token: m.token, p: i / total });
      await tick();
      if (my !== current) return;     // a newer search or a cancel arrived
    }
    if (i === k) continue;
    if (rpKm[i] - raKm[k] > MARGIN_KM || rpKm[k] - raKm[i] > MARGIN_KM) continue;
    considered++;
    let anyNear = false;
    for (let s = 0; s < n; s++) {
      const r = pos(i, t0 + s * stepMs);
      if (!r || T[3 * s] !== T[3 * s]) { d[s] = Infinity; continue; }
      const dx = r.position.x - T[3 * s], dy = r.position.y - T[3 * s + 1], dz = r.position.z - T[3 * s + 2];
      const d2 = dx * dx + dy * dy + dz * dz;
      d[s] = d2; if (d2 < lim2) anyNear = true;
    }
    if (!anyNear) continue;
    let within = 0; const rep2 = REPORT_KM * REPORT_KM;
    for (let s = 0; s < n; s++) if (d[s] < rep2) within++;
    for (let s = 0; s < n; s++) {
      if (!(d[s] < lim2)) continue;
      if (s > 0 && d[s - 1] < d[s]) continue;           // not a local minimum
      if (s < n - 1 && d[s + 1] < d[s]) continue;
      let lo = t0 + Math.max(0, s - 1) * stepMs, hi = t0 + Math.min(n - 1, s + 1) * stepMs;
      for (let it = 0; it < 30; it++) {
        const m1 = lo + (hi - lo) / 3, m2 = hi - (hi - lo) / 3;
        if (dist(i, m1) < dist(i, m2)) hi = m2; else lo = m1;
      }
      const t = (lo + hi) / 2, a = pos(k, t), b = pos(i, t);
      if (!a || !b) continue;
      const dd = Math.hypot(a.position.x - b.position.x, a.position.y - b.position.y, a.position.z - b.position.z);
      if (dd > REPORT_KM) continue;
      const vrel = Math.hypot(a.velocity.x - b.velocity.x, a.velocity.y - b.velocity.y, a.velocity.z - b.velocity.z);
      if (vrel < MIN_VREL_KMS && within >= n / 2) { comoving.add(ids[i]); continue; }
      const old = best.get(ids[i]);
      if (!old || dd < old.d) best.set(ids[i], { id: ids[i], tca: t, d: dd, vrel });
    }
  }
  const passes = [...best.values()].sort((a, b) => a.d - b.d).slice(0, 8);
  postMessage({ type: "result", token: m.token, passes, stats: { objects: total, considered, comoving: comoving.size, found: best.size } });
}

onmessage = (e) => {
  const m = e.data;
  if (m.type === "init") postMessage({ type: "ready", n: init(m.objects) });
  else if (m.type === "search") search(m);
  else if (m.type === "cancel") current++;
};
