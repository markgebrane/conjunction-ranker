// Collision probability in the encounter plane: same method as risk.py collision_probability.
// P(|X| < R), X ~ N((d, 0), S), S = rotation(theta) * diag(a^2, b^2) * rotation(theta)^T. Distances in km.
(function (root) {
  function legendre(n) {
    const x = new Array(n), w = new Array(n);
    for (let i = 0; i < n; i++) {
      let z = Math.cos(Math.PI * (i + 0.75) / (n + 0.5)), pp = 1;
      for (let it = 0; it < 100; it++) {
        let p1 = 1, p2 = 0;
        for (let j = 1; j <= n; j++) { const p3 = p2; p2 = p1; p1 = ((2 * j - 1) * z * p2 - (j - 1) * p3) / j; }
        pp = n * (z * p1 - p2) / (z * z - 1);
        const dz = p1 / pp; z -= dz;
        if (Math.abs(dz) < 1e-15) break;
      }
      x[i] = -z; w[i] = 2 / ((1 - z * z) * pp * pp);
    }
    return { x, w };
  }
  const NR = 24, NT = 72, GL = legendre(NR);
  function pc(d, a, b, thetaRad, R) {
    const c = Math.cos(thetaRad), s = Math.sin(thetaRad);
    const sxx = a * a * c * c + b * b * s * s, syy = a * a * s * s + b * b * c * c, sxy = (a * a - b * b) * s * c;
    const det = sxx * syy - sxy * sxy;
    const ixx = syy / det, iyy = sxx / det, ixy = -sxy / det;
    const norm = 1 / (2 * Math.PI * Math.sqrt(det));
    let sum = 0;
    for (let i = 0; i < NR; i++) {
      const r = 0.5 * R * (GL.x[i] + 1), wr = 0.5 * R * GL.w[i];
      for (let k = 0; k < NT; k++) {
        const th = (k + 0.5) * 2 * Math.PI / NT;
        const dx = r * Math.cos(th) - d, dy = r * Math.sin(th);
        const q = ixx * dx * dx + 2 * ixy * dx * dy + iyy * dy * dy;
        sum += Math.exp(-0.5 * q) * norm * r * wr * (2 * Math.PI / NT);
      }
    }
    return sum;
  }
  // impact energy of a debris piece of mass m (kg) at relative speed v (km/s) on a target of mass M (kg)
  function impact(m, v, M) {
    const J = 0.5 * m * Math.pow(v * 1000, 2);
    return { joules: J, tntKg: J / 4.184e6, emrJperG: J / (M * 1000) };
  }
  const api = { pc, impact, legendre };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.CollisionCore = api;
})(typeof self !== "undefined" ? self : this);
