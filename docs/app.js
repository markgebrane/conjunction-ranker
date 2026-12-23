(function () {
  const VER = ((document.currentScript && document.currentScript.src.split("?")[1]) || "");   // "v=abc1234", set by the workflow
  const sat = window.satellite, C = window.CollisionCore;
  const $ = (id) => document.getElementById(id);
  const RE = 6378.137;
  const COL = { starlink: "#59d2e8", active: "#b7a6ff", station: "#6fd49a", debris: "#ff6f6f", rocket: "#9aa7b8", analyst: "#e58fb8", sel: "#ffb454" };
  const NAMES = { starlink: "Starlink", active: "Active satellite", station: "Station", debris: "Debris", rocket: "Rocket body", analyst: "Analyst object" };
  const CLS = ["active", "starlink", "debris", "rocket", "analyst", "station"];     // also the draw order: stations end up on top
  const show = { starlink: true, active: true, station: true, debris: true, rocket: true, analyst: true };

  let recs = [], meta = null, coast = [];
  let name = [], nid = [], clsOf = [], epMs = [], byCls = {};
  let N = 0;
  let simT = Date.now(), speed = 1, lastFrame = performance.now();
  const view = { lon: 0.8, lat: 0.45, zoom: 1 };
  let selected = -1, pair = null, trail = null, chosen = null;
  const cv = $("globe"), g = cv.getContext("2d");
  let W = 600, H = 600, dpr = 1;

  // positions: two ECI keyframes, interpolated every frame (the orbit is nearly straight over 30-120 s)
  let A = null, B = null, E = null, SX = null, SY = null, VIS = null;
  const kf = { tA: 0, tB: 0, step: 0, ok: false };

  function fail(msg) { const b = $("banner"); b.hidden = false; b.textContent = msg; }

  // ---------- load
  function boot(sats, cst) {
    meta = sats; coast = cst.map((r) => r.map(([lo, la]) => unit(la, lo)));
    const raw = [];
    for (const o of sats.objects) {
      let rec; try { rec = sat.json2satrec(o); } catch (e) { continue; }
      if (!rec || rec.error) continue;
      recs.push(rec); raw.push(o);
      name.push(o.OBJECT_NAME); nid.push(o.NORAD_CAT_ID); clsOf.push(o.cls);
      epMs.push((rec.jdsatepoch - 2440587.5) * 86400000);
    }
    N = recs.length;
    for (const c of CLS) byCls[c] = [];
    for (let i = 0; i < N; i++) (byCls[clsOf[i]] || (byCls[clsOf[i]] = [])).push(i);
    for (const c of Object.keys(byCls)) byCls[c] = Int32Array.from(byCls[c]);
    A = new Float32Array(3 * N); B = new Float32Array(3 * N); E = new Float32Array(3 * N);
    SX = new Float32Array(N); SY = new Float32Array(N); VIS = new Uint8Array(N);
    if (!/CelesTrak/i.test(sats.source || "")) fail("Test data, not real positions: " + (sats.source || "unknown source") + ".");
    startWorker(raw);
    loadPasses();
    updateScope(); showGrowth(); resize(); updateAge(); requestAnimationFrame(frame);
  }
  function updateScope() {
    const s = $("scope"); if (!s) return;       // an older cached copy of the page may lack it
    const n = (c) => (byCls[c] ? byCls[c].length : 0);
    const cat = meta && meta.group_rows && meta.group_rows.active;
    s.textContent = N.toLocaleString("en-US") + " objects are shown: " + n("starlink").toLocaleString("en-US") + " Starlink and " +
      n("active").toLocaleString("en-US") + " other active satellites" + (cat ? " (the whole public active catalogue, " + cat.toLocaleString("en-US") + " entries in the latest update)" : "") +
      ", " + n("station") + " stations and " + n("debris").toLocaleString("en-US") + " pieces of debris (every object CelesTrak names as debris)" +
      (n("rocket") ? ", " + n("rocket").toLocaleString("en-US") + " rocket bodies (names containing R/B)" : "") +
      (n("analyst") ? " and " + n("analyst").toLocaleString("en-US") + " analyst objects (tracked, without an official catalogue number)" : "") +
      ". Defunct satellites that CelesTrak no longer lists as active, and anything too small to track, are not shown." +
      (meta && meta.failed_groups && meta.failed_groups.length ? " Not available in this update: " + meta.failed_groups.join(", ") + "." : "");
  }
  // growth.csv: one row per day, written by the daily-snapshot workflow. Optional: the page works without it.
  function showGrowth() {
    const el = $("growth"); if (!el) return;
    fetch("data/growth.csv").then((r) => (r.ok ? r.text() : "")).then((txt) => {
      const lines = txt.trim().split("\n"); if (lines.length < 2) return;
      const head = lines[0].split(","), col = head.indexOf("catalogue_rows"), dcol = head.indexOf("date");
      const rows = lines.slice(1).map((l) => l.split(",")).filter((r) => r[col] && !isNaN(+r[col]));
      if (!rows.length) return;
      const last = rows[rows.length - 1], first = rows[0];
      if (rows.length < 2) { el.textContent = "Daily catalogue history starts " + first[dcol] + "."; return; }
      const d = +last[col] - +first[col], days = Math.round((Date.parse(last[dcol]) - Date.parse(first[dcol])) / 86400000);
      el.textContent = "The active catalogue has " + (d >= 0 ? "grown by " : "shrunk by ") + Math.abs(d).toLocaleString("en-US") +
        " entries in " + days + " day" + (days === 1 ? "" : "s") + " (since " + first[dcol] + ").";
    }).catch(() => {});
  }
  Promise.all([
    fetch("data/sats.json", { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error("sats " + r.status); return r.json(); }),
    fetch("data/coast.json").then((r) => r.json())
  ]).then(([s, c]) => boot(s, c)).catch((e) => fail("Could not load the satellite data (" + e.message + "). If this is a new copy of the repository, run the live-data workflow once."));
  if (!sat) fail("The propagation library did not load. Check your connection and reload.");

  function unit(latDeg, lonDeg) {
    const la = latDeg * Math.PI / 180, lo = lonDeg * Math.PI / 180;
    return [Math.cos(la) * Math.cos(lo), Math.cos(la) * Math.sin(lo), Math.sin(la)];
  }

  // ---------- projection: unit vector in the Earth-fixed frame to screen
  function proj(x, y, z) {
    const c = Math.cos(view.lon), s = Math.sin(view.lon), cl = Math.cos(view.lat), sl = Math.sin(view.lat);
    const xr = x * c + y * s, yr = -x * s + y * c;
    const depth = xr * cl + z * sl, up = z * cl - xr * sl;
    const R = Math.min(W, H) * 0.42 * view.zoom;
    return { x: W / 2 + yr * R, y: H / 2 - up * R, depth, u: yr, v: up };
  }

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = cv.clientWidth || 600; H = cv.clientHeight || 600;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  window.addEventListener("resize", resize);

  // ---------- positions of everything at simT
  function keyframe(t, out) {
    for (let i = 0; i < N; i++) {
      const r = sat.sgp4(recs[i], (t - epMs[i]) / 60000), p = r && r.position;
      if (p && typeof p.x === "number") { out[3 * i] = p.x; out[3 * i + 1] = p.y; out[3 * i + 2] = p.z; } else out[3 * i] = NaN;
    }
  }
  function ensureKeyframes() {
    const step = speed > 60 ? 120000 : 30000;
    if (!kf.ok || kf.step !== step || simT < kf.tA || simT > kf.tB + step) {
      kf.step = step; kf.tA = simT; kf.tB = simT + step; keyframe(kf.tA, A); keyframe(kf.tB, B); kf.ok = true;
    } else if (simT > kf.tB) {                       // roll forward: B becomes A, compute a new B
      const t = A; A = B; B = t; kf.tA = kf.tB; kf.tB = kf.tA + step; keyframe(kf.tB, B);
    }
  }
  function propagateAll(ms) {
    ensureKeyframes();
    const f = (ms - kf.tA) / (kf.tB - kf.tA), gm = sat.gstime(new Date(ms)), cg = Math.cos(gm), sg = Math.sin(gm);
    for (let i = 0; i < N; i++) {
      const ax = A[3 * i];
      if (ax !== ax) { E[3 * i] = NaN; continue; }
      let bx = B[3 * i], by = B[3 * i + 1], bz = B[3 * i + 2];
      if (bx !== bx) { bx = ax; by = A[3 * i + 1]; bz = A[3 * i + 2]; }
      const x = ax + f * (bx - ax), y = A[3 * i + 1] + f * (by - A[3 * i + 1]), z = A[3 * i + 2] + f * (bz - A[3 * i + 2]);
      E[3 * i] = x * cg + y * sg; E[3 * i + 1] = -x * sg + y * cg; E[3 * i + 2] = z;
    }
    return gm;
  }
  // exact state of one object (used for the panel, the trail and a chosen pass)
  function exact(i, ms) {
    const r = sat.sgp4(recs[i], (ms - epMs[i]) / 60000);
    return r && r.position && typeof r.position.x === "number" ? r : null;
  }

  // ---------- drawing
  function drawPoly(pts, color, width) {
    g.strokeStyle = color; g.lineWidth = width; g.beginPath();
    let pen = false;
    for (const q of pts) {
      const p = proj(q[0], q[1], q[2]);
      if (p.depth < 0) { pen = false; continue; }
      if (pen) g.lineTo(p.x, p.y); else { g.moveTo(p.x, p.y); pen = true; }
    }
    g.stroke();
  }
  function project() {
    const c = Math.cos(view.lon), s = Math.sin(view.lon), cl = Math.cos(view.lat), sl = Math.sin(view.lat);
    const R = Math.min(W, H) * 0.42 * view.zoom, cx = W / 2, cy = H / 2, k = 1 / RE;
    for (let i = 0; i < N; i++) {
      if (!show[clsOf[i]] || E[3 * i] !== E[3 * i]) { VIS[i] = 0; continue; }
      const x = E[3 * i] * k, y = E[3 * i + 1] * k, z = E[3 * i + 2] * k;
      const xr = x * c + y * s, yr = -x * s + y * c;
      const depth = xr * cl + z * sl, up = z * cl - xr * sl;
      if (depth < 0 && yr * yr + up * up < 1) { VIS[i] = 0; continue; }   // behind the globe
      SX[i] = cx + yr * R; SY[i] = cy - up * R; VIS[i] = depth < 0 ? 2 : 1;
    }
  }
  function dot(i, r) { g.beginPath(); g.arc(SX[i], SY[i], r, 0, 2 * Math.PI); g.fill(); }
  function draw(gm) {
    g.clearRect(0, 0, W, H);
    const R = Math.min(W, H) * 0.42 * view.zoom, cx = W / 2, cy = H / 2;
    const gr = g.createRadialGradient(cx - R * 0.3, cy - R * 0.3, R * 0.1, cx, cy, R);
    gr.addColorStop(0, "#16264a"); gr.addColorStop(1, "#0a1226");
    g.beginPath(); g.arc(cx, cy, R, 0, 2 * Math.PI); g.fillStyle = gr; g.fill();
    g.strokeStyle = "#22305a"; g.lineWidth = 1; g.stroke();
    for (let la = -60; la <= 60; la += 30) { const pts = []; for (let lo = -180; lo <= 180; lo += 6) pts.push(unit(la, lo)); drawPoly(pts, "rgba(89,120,200,.18)", 1); }
    for (let lo = -180; lo < 180; lo += 30) { const pts = []; for (let la = -90; la <= 90; la += 6) pts.push(unit(la, lo)); drawPoly(pts, "rgba(89,120,200,.18)", 1); }
    for (const ring of coast) drawPoly(ring, "rgba(142,171,230,.75)", 1);

    // selected orbit
    const k = selected;
    if (k >= 0 && E[3 * k] === E[3 * k]) {
      if (!trail || trail.k !== k || Math.abs(trail.t - simT) > 120000) trail = makeTrail(k);
      if (trail.pts.length) { const pts = trail.pts.map((e) => { const q = sat.eciToEcf(e, gm); return [q.x / RE, q.y / RE, q.z / RE]; }); drawPoly(pts, "rgba(255,180,84,.55)", 1.5); }
    }
    // objects: far side first (dim), then near side, one fill colour per class
    project();
    const sz = view.zoom > 2.5 ? 3 : 2, h = sz / 2;
    for (const pass of [2, 1]) {
      g.globalAlpha = pass === 2 ? 0.4 : 1;
      for (const c of CLS) {
        const list = byCls[c]; if (!list || !show[c]) continue;
        g.fillStyle = COL[c];
        for (let j = 0; j < list.length; j++) { const i = list[j]; if (VIS[i] === pass) g.fillRect(SX[i] - h, SY[i] - h, sz, sz); }
      }
    }
    g.globalAlpha = 1;
    g.fillStyle = COL.sel;
    if (selected >= 0 && VIS[selected]) dot(selected, 5);
    if (pair && pair.j >= 0 && VIS[pair.j]) dot(pair.j, 5);
    if (pair && VIS[pair.i] && VIS[pair.j]) {
      g.strokeStyle = COL.sel; g.lineWidth = 1; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(SX[pair.i], SY[pair.i]); g.lineTo(SX[pair.j], SY[pair.j]); g.stroke(); g.setLineDash([]);
    }
  }
  function makeTrail(k) {
    const period = 2 * Math.PI / recs[k].no;     // minutes
    const pts = [], n = 120;
    for (let s = 0; s <= n; s++) {
      const p = exact(k, simT + (s / n) * period * 60000);
      if (p) pts.push(p.position);
    }
    return { k, t: simT, pts };
  }
  function centerOn(i) {
    if (E[3 * i] !== E[3 * i]) return;
    view.lon = Math.atan2(E[3 * i + 1], E[3 * i]);
    view.lat = Math.max(-1.5, Math.min(1.5, Math.asin(E[3 * i + 2] / Math.hypot(E[3 * i], E[3 * i + 1], E[3 * i + 2]))));
  }

  // ---------- selection panel
  function info(rows) {
    const dl = $("sel"); dl.textContent = "";
    for (const [a, b] of rows) { const dt = document.createElement("dt"), dd = document.createElement("dd"); dt.textContent = a; dd.textContent = b; dl.append(dt, dd); }
  }
  function updateSel() {
    if (selected < 0) { info([["Nothing selected", "click a dot"]]); return; }
    const r = exact(selected, simT); if (!r) { info([["Name", name[selected]], ["State", "no valid position (decayed?)"]]); return; }
    const gm = sat.gstime(new Date(simT)), geo = sat.eciToGeodetic(r.position, gm), v = Math.hypot(r.velocity.x, r.velocity.y, r.velocity.z);
    const ageD = (simT - epMs[selected]) / 86400000;
    info([["Name", name[selected]], ["NORAD id", String(nid[selected])], ["Type", NAMES[clsOf[selected]] || clsOf[selected]],
      ["Altitude", geo.height.toFixed(0) + " km"], ["Speed", v.toFixed(2) + " km/s"],
      ["Latitude", sat.degreesLat(geo.latitude).toFixed(1) + " deg"], ["Longitude", sat.degreesLong(geo.longitude).toFixed(1) + " deg"],
      ["Element set age", ageD.toFixed(2) + " days"]]);
  }

  // ---------- loop
  let infoTick = 0;
  function frame(now) {
    const dt = now - lastFrame; lastFrame = now;
    if (speed > 0) simT += dt * speed;
    const gm = propagateAll(simT);
    draw(gm);
    if (now - infoTick > 400) { infoTick = now; updateSel(); updateClock(); updateAge(); }
    requestAnimationFrame(frame);
  }
  function updateClock() {
    const live = speed === 1 && Math.abs(simT - Date.now()) < 3000;
    $("clock").textContent = new Date(simT).toISOString().slice(0, 19).replace("T", " ") + " UTC" + (live ? "  (live)" : "");
  }
  function updateAge() {
    if (!meta) return;
    const mins = Math.round((Date.now() - Date.parse(meta.generated_utc)) / 60000);
    const ages = []; for (let i = 0; i < N; i += 7) ages.push((Date.now() - epMs[i]) / 3600000);   // every 7th is plenty for a median
    ages.sort((a, b) => a - b);
    const med = ages.length ? ages[Math.floor(ages.length / 2)] : NaN;
    const stale = mins > 8 * 60;
    const el = $("age"); el.className = "badge" + (stale ? " bad" : "");
    el.innerHTML = "";
    const b = document.createElement("b"); b.textContent = (mins >= 120 ? Math.floor(mins / 60) + " h " + (mins % 60) + " m" : mins + " min") + " old";
    el.append("Data fetched ", b, " | median element set age " + (isNaN(med) ? "?" : med.toFixed(1) + " h") + " | " + N.toLocaleString("en-US") + " objects");
  }

  // ---------- interaction
  let drag = null;
  cv.addEventListener("pointerdown", (e) => { cv.setPointerCapture(e.pointerId); drag = { x: e.clientX, y: e.clientY, moved: 0, lon: view.lon, lat: view.lat }; });
  cv.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.moved = Math.max(drag.moved, Math.hypot(dx, dy));
    const k = 1 / (Math.min(W, H) * 0.42 * view.zoom);
    view.lon = drag.lon - dx * k; view.lat = Math.max(-1.5, Math.min(1.5, drag.lat + dy * k));
  });
  cv.addEventListener("pointerup", (e) => {
    if (drag && drag.moved < 5) pick(e.clientX, e.clientY);
    drag = null;
  });
  cv.addEventListener("wheel", (e) => { e.preventDefault(); view.zoom = Math.max(0.6, Math.min(8, view.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1))); }, { passive: false });
  function select(i) {
    selected = i; pair = null; chosen = null; trail = null; $("pcbox").hidden = true; $("hits").textContent = "";
    $("find").disabled = !(i >= 0 && workerReady);
    $("hits-cap").textContent = i >= 0 ? "Ready. The search checks every object in the catalogue against " + name[i] + " for the next 12 hours." : "Select an object (click a dot or use the search box above) to see its closest passes with every other object in the next 24 hours.";
    if (i >= 0) showPre();
    updateSel();
  }
  function pick(cx, cy) {
    const r = cv.getBoundingClientRect(), x = cx - r.left, y = cy - r.top;
    let best = -1, bd = 12;
    for (let i = 0; i < N; i++) {
      if (!VIS[i]) continue;
      const dd = Math.hypot(SX[i] - x, SY[i] - y) + (VIS[i] === 2 ? 3 : 0);   // prefer the near side when two overlap
      if (dd < bd) { bd = dd; best = i; }
    }
    select(best);
  }
  $("speeds").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-s]"); if (!b) return;
    speed = +b.dataset.s; lastFrame = performance.now();
    if (speed === 1) { simT = Date.now(); pair = null; }  // "Real time" means now, not "play at 1x from wherever the clock is"
    document.querySelectorAll("#speeds button[data-s]").forEach((x) => x.classList.toggle("on", x === b));
  });
  $("now").addEventListener("click", () => { simT = Date.now(); speed = 1; pair = null; document.querySelectorAll("#speeds button[data-s]").forEach((x) => x.classList.toggle("on", x.dataset.s === "1")); });
  $("show").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-c]"); if (!b) return;
    show[b.dataset.c] = !show[b.dataset.c]; b.classList.toggle("on", show[b.dataset.c]);
  });

  // ---------- find an object by name or NORAD id
  $("q").addEventListener("input", () => {
    const q = $("q").value.trim().toUpperCase(), ol = $("qres"); ol.textContent = "";
    if (q.length < 2) return;
    const hits = [], num = /^\d+$/.test(q);
    for (let i = 0; i < N && hits.length < 8; i++) if (num ? String(nid[i]).startsWith(q) : name[i].toUpperCase().includes(q)) hits.push(i);
    for (const i of hits) {
      const li = document.createElement("li"), b = document.createElement("button"), s = document.createElement("small");
      b.type = "button"; b.textContent = name[i]; s.textContent = "NORAD " + nid[i] + " | " + (NAMES[clsOf[i]] || clsOf[i]);
      b.append(s);
      b.addEventListener("click", () => { if (!show[clsOf[i]]) { show[clsOf[i]] = true; const t = document.querySelector('#show button[data-c="' + clsOf[i] + '"]'); if (t) t.classList.add("on"); } select(i); centerOn(i); ol.textContent = ""; $("q").value = ""; });
      li.append(b); ol.append(li);
    }
    if (!hits.length) { const li = document.createElement("li"); li.className = "cap"; li.textContent = "No match."; ol.append(li); }
  });

  // ---------- close approaches: the selected object against the whole catalogue, in a worker
  let worker = null, workerReady = false, token = 0;
  function startWorker(raw) {
    try { worker = new Worker("worker.js" + (VER ? "?" + VER : "")); } catch (e) { worker = null; $("hits-cap").textContent = "This browser cannot run the search (no Web Worker support)."; return; }
    worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === "ready") { workerReady = true; $("find").disabled = selected < 0; }
      else if (m.type === "progress" && m.token === token) $("prog-bar").style.width = Math.round(m.p * 100) + "%";
      else if (m.type === "result" && m.token === token) showResults(m);
      else if (m.type === "error" && m.token === token) { $("prog").hidden = true; $("find").disabled = false; $("hits-cap").textContent = m.message; }
    };
    worker.onerror = () => { $("prog").hidden = true; $("hits-cap").textContent = "The search worker failed to start. Reload the page."; };
    worker.postMessage({ type: "init", objects: raw });
  }
  let idIndex = null;
  function idToIndex(id) { if (!idIndex) { idIndex = new Map(); for (let i = 0; i < N; i++) idIndex.set(nid[i], i); } return idIndex.get(id); }
  $("find").addEventListener("click", () => {
    if (selected < 0 || !workerReady) return;
    token++; $("hits").textContent = ""; $("pcbox").hidden = true; pair = null;
    $("prog").hidden = false; $("prog-bar").style.width = "0%"; $("find").disabled = true;
    $("hits-cap").textContent = "Searching " + N.toLocaleString("en-US") + " objects, 12 hours ahead...";
    worker.postMessage({ type: "search", token, targetId: nid[selected], t0: simT, hours: 12 });
  });
  function renderList(tgt, passes, t0) {
    const ol = $("hits"); ol.textContent = "";
    for (const r of passes) {
      const j = idToIndex(r.id); if (j === undefined) continue;
      const li = document.createElement("li"), b = document.createElement("button"), s = document.createElement("small");
      b.type = "button"; b.textContent = name[j];
      const mins = Math.round((r.tca - t0) / 60000);
      s.textContent = r.d.toFixed(1) + " km apart, " + r.vrel.toFixed(1) + " km/s, in " + Math.floor(mins / 60) + " h " + (mins % 60) + " m | " + (NAMES[clsOf[j]] || clsOf[j]);
      b.append(s); b.addEventListener("click", () => choose({ i: tgt, j, tca: r.tca, d: r.d, vrel: r.vrel })); li.append(b); ol.append(li);
    }
  }
  function showResults(m) {
    $("prog").hidden = true; $("find").disabled = false;
    const tgt = selected, t0 = simT;
    const st = m.stats, note = " " + st.considered.toLocaleString("en-US") + " of " + st.objects.toLocaleString("en-US") + " objects share an altitude band with " + name[tgt] + " and were scanned" +
      (st.comoving ? "; " + st.comoving + " object" + (st.comoving > 1 ? "s" : "") + " that stay" + (st.comoving > 1 ? "" : "s") + " within 200 km of it all the time (docked modules, visiting vehicles or the same Starlink train) " + (st.comoving > 1 ? "are" : "is") + " not listed" : "") + ".";
    if (!m.passes.length) { $("hits").textContent = ""; $("hits-cap").textContent = "No pass closer than 200 km in the next 12 hours." + note; return; }
    renderList(tgt, m.passes, t0);
    $("hits-cap").textContent = "Fresh search for " + name[tgt] + ": closest passes in the next 12 hours, up to 200 km, found at the time you pressed the button. Public element sets have errors of kilometres, so the distances are not precise." + note;
  }
  // ---------- precomputed passes (data/passes.json, built by tools/build_passes.py every few hours)
  let PASS = null;
  function loadPasses() {
    fetch("data/passes.json", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then((j) => {
      if (!j || typeof j.p !== "object" || !j.p || !j.t0_utc || !(j.window_h > 0) || !(j.max_miss_km > 0)) return;
      j._t0 = Date.parse(j.t0_utc); j._end = j._t0 + j.window_h * 3600000;
      if (!(j._t0 > 0) || Date.now() > j._end) return;           // too old to be useful: fall back to the live search
      PASS = j; if (selected >= 0) showPre();
    }).catch(() => {});
  }
  function showPre() {
    if (!PASS || selected < 0) return;
    const tgt = selected, t0 = simT, id = String(nid[tgt]);
    const rows = (PASS.p[id] || []).filter((r) => r[1] * 1000 >= t0 - 60000).map((r) => ({ id: r[0], tca: r[1] * 1000, d: r[2], vrel: r[3] }));
    const ageH = Math.max(0, (Date.now() - Date.parse(PASS.generated_utc)) / 3600000);
    const until = new Date(PASS._end).toISOString().slice(11, 16) + " UTC";
    const co = PASS.co && PASS.co[id] ? " " + PASS.co[id] + " object" + (PASS.co[id] > 1 ? "s" : "") + " that move" + (PASS.co[id] > 1 ? "" : "s") + " together with it (docked modules, visiting vehicles, a Starlink train, neighbours in the geostationary belt) " + (PASS.co[id] > 1 ? "are" : "is") + " not listed." : "";
    const how = "Every object was compared with every other one, using public element sets (errors of kilometres, so distances are not precise). Computed " + (ageH < 1 ? "less than an hour" : Math.round(ageH) + " h") + " ago, covers until " + until + ", lists passes under " + PASS.max_miss_km + " km.";
    renderList(tgt, rows, t0);
    $("hits-cap").textContent = (rows.length ? "Closest passes for " + name[tgt] + " (closest first). " : "No pass under " + PASS.max_miss_km + " km for " + name[tgt] + " in this window. That does not mean it is safe: wider passes and objects missing from the data are not covered. ") + how + co + " The button runs a fresh 12 hour search up to 200 km.";
  }
  function choose(r) {
    chosen = r; pair = r; selected = r.i; trail = null; simT = r.tca - 120000; speed = 1; lastFrame = performance.now();
    document.querySelectorAll("#speeds button[data-s]").forEach((x) => x.classList.toggle("on", x.dataset.s === "1"));
    $("pcbox").hidden = false; pcUpdate(); centerOn(r.i);
  }
  function pcUpdate() {
    if (!chosen) return;
    const sg = +$("sg").value, hr = +$("hr").value; $("sg-o").textContent = sg.toFixed(1) + " km"; $("hr-o").textContent = hr.toFixed(1) + " m";
    const sc = sg * Math.SQRT2, p = C.pc(chosen.d, sc, sc, 0, hr / 1000);
    $("pc").textContent = p < 1e-15 ? "effectively 0" : "Pc " + p.toExponential(2) + " (about 1 in " + Math.round(1 / p).toLocaleString("en-US") + ")";
    $("pc-cap").textContent = (chosen.vrel < 1 ? "Slow encounter: the straight-line, short-encounter assumption behind this number is poor at this speed. " : "") + "Illustration. Uses your assumed uncertainty at a distance of " + chosen.d.toFixed(1) + " km and " + chosen.vrel.toFixed(1) + " km/s, not a measured covariance. The real project estimates uncertainty from data and has not validated this probability.";
  }
  $("sg").addEventListener("input", pcUpdate); $("hr").addEventListener("input", pcUpdate);
  $("sg-o").textContent = "2.0 km"; $("hr-o").textContent = "10.0 m";
})();
