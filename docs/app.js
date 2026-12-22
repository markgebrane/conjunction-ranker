(function () {
  const sat = window.satellite, C = window.CollisionCore;
  const $ = (id) => document.getElementById(id);
  const RE = 6378.137;
  const COL = { starlink: "#59d2e8", station: "#6fd49a", debris: "#ff6f6f", sel: "#ffb454" };
  const NAMES = { starlink: "Starlink", station: "Station", debris: "Debris" };

  let objs = [], coast = [], meta = null;
  let simT = Date.now(), speed = 1, lastFrame = performance.now();
  const view = { lon: 0.8, lat: 0.45, zoom: 1 };
  const show = { starlink: true, station: true, debris: true };
  let selected = -1, pair = null, drawn = [], trail = null;
  const cv = $("globe"), g = cv.getContext("2d");
  let W = 600, H = 600, dpr = 1;

  function fail(msg) { const b = $("banner"); b.hidden = false; b.textContent = msg; }

  // ---------- load
  function boot(sats, cst) {
    meta = sats; coast = cst.map((r) => r.map(([lo, la]) => unit(la, lo)));
    for (const o of sats.objects) {
      let rec; try { rec = sat.json2satrec(o); } catch (e) { continue; }
      if (!rec || rec.error) continue;
      objs.push({ name: o.OBJECT_NAME, id: o.NORAD_CAT_ID, cls: o.cls, rec, epoch: Date.parse(o.EPOCH + "Z") });
    }
    if (!/CelesTrak/i.test(sats.source || "")) fail("Test data, not real positions: " + (sats.source || "unknown source") + ".");
    updateScope(); resize(); updateAge(); requestAnimationFrame(frame);
  }
  function updateScope() {
    const n = { starlink: 0, station: 0, debris: 0 };
    for (const o of objs) if (n[o.cls] !== undefined) n[o.cls]++;
    const sc = $("scope"); if (!sc) return;
    sc.textContent = objs.length + " objects are shown: a sample of " + n.starlink + " Starlink satellites, " + n.station +
      " stations and " + n.debris + " pieces of debris from well-known breakups. It is a sample, not the whole catalogue.";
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

  // ---------- state of the sky at simT
  let cur = [];
  function propagateAll(ms) {
    const d = new Date(ms), gm = sat.gstime(d); cur = new Array(objs.length);
    for (let i = 0; i < objs.length; i++) {
      const p = sat.propagate(objs[i].rec, d);
      if (!p || !p.position || typeof p.position.x !== "number") { cur[i] = null; continue; }
      const e = sat.eciToEcf(p.position, gm);
      cur[i] = { x: e.x, y: e.y, z: e.z, eci: p.position, vel: p.velocity };
    }
    return gm;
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
  function draw(gm) {
    g.clearRect(0, 0, W, H);
    const R = Math.min(W, H) * 0.42 * view.zoom, cx = W / 2, cy = H / 2;
    const gr = g.createRadialGradient(cx - R * 0.3, cy - R * 0.3, R * 0.1, cx, cy, R);
    gr.addColorStop(0, "#16264a"); gr.addColorStop(1, "#0a1226");
    g.beginPath(); g.arc(cx, cy, R, 0, 2 * Math.PI); g.fillStyle = gr; g.fill();
    g.strokeStyle = "#22305a"; g.lineWidth = 1; g.stroke();
    // graticule
    for (let la = -60; la <= 60; la += 30) { const pts = []; for (let lo = -180; lo <= 180; lo += 6) pts.push(unit(la, lo)); drawPoly(pts, "rgba(89,120,200,.18)", 1); }
    for (let lo = -180; lo < 180; lo += 30) { const pts = []; for (let la = -90; la <= 90; la += 6) pts.push(unit(la, lo)); drawPoly(pts, "rgba(89,120,200,.18)", 1); }
    for (const ring of coast) drawPoly(ring, "rgba(142,171,230,.75)", 1);

    // selected orbit
    const k = selected;
    if (k >= 0 && cur[k]) {
      if (!trail || trail.k !== k || Math.abs(trail.t - simT) > 120000) trail = makeTrail(k);
      if (trail.pts.length) { const pts = trail.pts.map((e) => { const q = sat.eciToEcf(e, gm); return [q.x / RE, q.y / RE, q.z / RE]; }); drawPoly(pts, "rgba(255,180,84,.55)", 1.5); }
    }
    // objects
    drawn = [];
    for (let i = 0; i < objs.length; i++) {
      const o = objs[i], c = cur[i];
      if (!c || !show[o.cls]) continue;
      const p = proj(c.x / RE, c.y / RE, c.z / RE);
      if (p.depth < 0 && p.u * p.u + p.v * p.v < 1) continue;
      const isSel = i === selected || (pair && (i === pair.i || i === pair.j));
      g.beginPath(); g.arc(p.x, p.y, isSel ? 4.5 : 2.2, 0, 2 * Math.PI);
      g.fillStyle = isSel ? COL.sel : COL[o.cls] || "#fff"; g.globalAlpha = p.depth < 0 ? 0.45 : 1; g.fill(); g.globalAlpha = 1;
      drawn.push({ i, x: p.x, y: p.y });
    }
    if (pair && cur[pair.i] && cur[pair.j]) {
      const a = cur[pair.i], b = cur[pair.j], pa = proj(a.x / RE, a.y / RE, a.z / RE), pb = proj(b.x / RE, b.y / RE, b.z / RE);
      g.strokeStyle = COL.sel; g.lineWidth = 1; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(pa.x, pa.y); g.lineTo(pb.x, pb.y); g.stroke(); g.setLineDash([]);
    }
  }
  function makeTrail(k) {
    const o = objs[k], period = 2 * Math.PI / o.rec.no; // minutes
    const pts = [], n = 120;
    for (let s = 0; s <= n; s++) {
      const p = sat.propagate(o.rec, new Date(simT + (s / n) * period * 60000));
      if (p && p.position && typeof p.position.x === "number") pts.push(p.position);
    }
    return { k, t: simT, pts };
  }

  // ---------- selection panel
  function info(rows) {
    const dl = $("sel"); dl.textContent = "";
    for (const [a, b] of rows) { const dt = document.createElement("dt"), dd = document.createElement("dd"); dt.textContent = a; dd.textContent = b; dl.append(dt, dd); }
  }
  function updateSel() {
    if (selected < 0 || !cur[selected]) { if (selected < 0) info([["Nothing selected", "click a dot"]]); return; }
    const o = objs[selected], c = cur[selected], gm = sat.gstime(new Date(simT));
    const geo = sat.eciToGeodetic(c.eci, gm), v = Math.hypot(c.vel.x, c.vel.y, c.vel.z);
    const ageD = (simT - o.epoch) / 86400000;
    info([["Name", o.name], ["NORAD id", String(o.id)], ["Type", NAMES[o.cls] || o.cls],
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
    const ages = objs.map((o) => (Date.now() - o.epoch) / 3600000).sort((a, b) => a - b);
    const med = ages.length ? ages[Math.floor(ages.length / 2)] : NaN;
    const stale = mins > 8 * 60;
    const el = $("age"); el.className = "badge" + (stale ? " bad" : "");
    el.innerHTML = "";
    const b = document.createElement("b"); b.textContent = (mins >= 120 ? Math.floor(mins / 60) + " h " + (mins % 60) + " m" : mins + " min") + " old";
    el.append("Data fetched ", b, " | median element set age " + (isNaN(med) ? "?" : med.toFixed(1) + " h") + " | " + objs.length + " objects");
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
  cv.addEventListener("wheel", (e) => { e.preventDefault(); view.zoom = Math.max(0.6, Math.min(4, view.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1))); }, { passive: false });
  function pick(cx, cy) {
    const r = cv.getBoundingClientRect(), x = cx - r.left, y = cy - r.top;
    let best = -1, bd = 14;
    for (const d of drawn) { const dd = Math.hypot(d.x - x, d.y - y); if (dd < bd) { bd = dd; best = d.i; } }
    selected = best; pair = null; trail = null; $("pcbox").hidden = true; updateSel();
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

  // ---------- close approaches
  function findPairs() {
    const t0 = simT, step = 30000, N = Math.floor(12 * 3600000 / step), n = objs.length;
    const store = new Float32Array(N * n * 3).fill(NaN);
    for (let k = 0; k < N; k++) {
      const d = new Date(t0 + k * step);
      for (let i = 0; i < n; i++) {
        const p = sat.propagate(objs[i].rec, d);
        if (p && p.position && typeof p.position.x === "number") { const o = (k * n + i) * 3; store[o] = p.position.x; store[o + 1] = p.position.y; store[o + 2] = p.position.z; }
      }
    }
    const cand = [];
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      if (objs[i].cls === objs[j].cls) continue;
      let best = Infinity, bk = -1;
      for (let k = 0; k < N; k++) {
        const a = (k * n + i) * 3, b = (k * n + j) * 3;
        const dx = store[a] - store[b], dy = store[a + 1] - store[b + 1], dz = store[a + 2] - store[b + 2];
        const d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < best) { best = d2; bk = k; }
      }
      if (bk >= 0 && best < 400 * 400) cand.push({ i, j, d: Math.sqrt(best), k: bk });
    }
    cand.sort((a, b) => a.d - b.d);
    const out = [];
    for (const c of cand.slice(0, 60)) {
      let lo = t0 + Math.max(0, c.k - 1) * step, hi = t0 + Math.min(N - 1, c.k + 1) * step;
      const f = (t) => { const d = new Date(t), a = sat.propagate(objs[c.i].rec, d), b = sat.propagate(objs[c.j].rec, d); if (!a.position || !b.position) return Infinity; return Math.hypot(a.position.x - b.position.x, a.position.y - b.position.y, a.position.z - b.position.z); };
      for (let it = 0; it < 40; it++) { const m1 = lo + (hi - lo) / 3, m2 = hi - (hi - lo) / 3; if (f(m1) < f(m2)) hi = m2; else lo = m1; }
      const t = (lo + hi) / 2, d = new Date(t), a = sat.propagate(objs[c.i].rec, d), b = sat.propagate(objs[c.j].rec, d);
      if (!a.position || !b.position) continue;
      const dist = Math.hypot(a.position.x - b.position.x, a.position.y - b.position.y, a.position.z - b.position.z);
      const vrel = Math.hypot(a.velocity.x - b.velocity.x, a.velocity.y - b.velocity.y, a.velocity.z - b.velocity.z);
      out.push({ i: c.i, j: c.j, tca: t, d: dist, vrel });
    }
    out.sort((a, b) => a.d - b.d);
    return out.slice(0, 8);
  }
  $("find").addEventListener("click", () => {
    if (!objs.length) return;
    $("hits").textContent = ""; $("hits-cap").textContent = "Searching 12 hours ahead...";
    setTimeout(() => {
      const res = findPairs(), ol = $("hits"); ol.textContent = "";
      if (!res.length) { $("hits-cap").textContent = "No passes closer than 400 km among these objects in the next 12 hours."; return; }
      for (const r of res) {
        const li = document.createElement("li"), b = document.createElement("button"), s = document.createElement("small");
        b.type = "button"; b.textContent = objs[r.i].name + "  x  " + objs[r.j].name;
        const mins = Math.round((r.tca - simT) / 60000);
        s.textContent = r.d.toFixed(1) + " km apart, " + r.vrel.toFixed(1) + " km/s, in " + Math.floor(mins / 60) + " h " + (mins % 60) + " m";
        b.append(s); b.addEventListener("click", () => choose(r)); li.append(b); ol.append(li);
      }
      $("hits-cap").textContent = "Closest passes among the " + objs.length + " objects shown, found at the time you pressed the button. Public element sets have errors of kilometres, so the distances are not precise.";
    }, 30);
  });
  let chosen = null;
  function choose(r) {
    chosen = r; pair = r; selected = r.i; trail = null; simT = r.tca - 120000; speed = 1; lastFrame = performance.now();
    document.querySelectorAll("#speeds button[data-s]").forEach((x) => x.classList.toggle("on", x.dataset.s === "1"));
    $("pcbox").hidden = false; pcUpdate();
  }
  function pcUpdate() {
    if (!chosen) return;
    const sg = +$("sg").value, hr = +$("hr").value; $("sg-o").textContent = sg.toFixed(1) + " km"; $("hr-o").textContent = hr.toFixed(1) + " m";
    const sc = sg * Math.SQRT2, p = C.pc(chosen.d, sc, sc, 0, hr / 1000);
    $("pc").textContent = p < 1e-15 ? "effectively 0" : "Pc " + p.toExponential(2) + "  (about 1 in " + Math.round(1 / p).toLocaleString("en-US") + ")";
    $("pc-cap").textContent = "Illustration. Uses your assumed uncertainty at a distance of " + chosen.d.toFixed(1) + " km and " + chosen.vrel.toFixed(1) + " km/s, not a measured covariance. The real project estimates uncertainty from data and has not validated this probability.";
  }
  $("sg").addEventListener("input", pcUpdate); $("hr").addEventListener("input", pcUpdate);
  $("sg-o").textContent = "2.0 km"; $("hr-o").textContent = "10.0 m";
})();
