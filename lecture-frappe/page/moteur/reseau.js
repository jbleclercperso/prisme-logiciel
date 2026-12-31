// Petit réseau de neurones, tirage au sort reproductible et comparaison de textes. Aucune dépendance.
(function (root) {
'use strict';
function rng(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

// ---------- Réseau à une couche cachée, appris par Adam ----------
async function trainNet(X, y, C, opt = {}) {
  const { hidden = 64, epochs = 30, lr = 0.003, wd = 1e-3, noise = 0.15, smooth = 0.05, seed = 1, tick } = opt;
  const N = X.length, D = X[0].length, R = rng(seed);
  const mu = new Float32Array(D), sd = new Float32Array(D);
  for (const x of X) for (let d = 0; d < D; d++) mu[d] += x[d] / N;
  for (const x of X) for (let d = 0; d < D; d++) sd[d] += (x[d] - mu[d]) ** 2 / N;
  for (let d = 0; d < D; d++) sd[d] = sd[d] > 1e-8 ? 1 / Math.sqrt(sd[d]) : 0;
  const Z = X.map(x => { const z = new Float32Array(D); for (let d = 0; d < D; d++) z[d] = Math.max(-5, Math.min(5, (x[d] - mu[d]) * sd[d])); return z; });
  const H = hidden, gauss = () => Math.sqrt(-2 * Math.log(R() + 1e-12)) * Math.cos(6.283185 * R());
  const mk = n => ({ w: new Float32Array(n), g: new Float32Array(n), m: new Float32Array(n), v: new Float32Array(n) });
  const W1 = mk(H * D), B1 = mk(H), W2 = mk(C * H), B2 = mk(C), P = [W1, B1, W2, B2];
  for (let i = 0; i < H * D; i++) W1.w[i] = gauss() * Math.sqrt(1 / D);
  for (let i = 0; i < C * H; i++) W2.w[i] = gauss() * Math.sqrt(1 / H);
  const order = Array.from({ length: N }, (_, i) => i), BS = 32;
  const h = new Float32Array(H), p = new Float32Array(C), dh = new Float32Array(H), z = new Float32Array(D);
  const NT = 1 << 16, table = new Float32Array(NT + D).map(() => noise * (R() + R() + R() - 1.5) * 2);
  let step = 0; const total = epochs * Math.ceil(N / BS); let clock = Date.now();
  for (let ep = 0; ep < epochs; ep++) {
    for (let i = N - 1; i > 0; i--) { const j = Math.floor(R() * (i + 1)); const t = order[i]; order[i] = order[j]; order[j] = t; }
    for (let s = 0; s < N; s += BS) {
      const e = Math.min(N, s + BS), k = 1 / (e - s);
      for (const q of P) q.g.fill(0);
      for (let n = s; n < e; n++) {
        const x = Z[order[n]], Y = y[order[n]];
        const o = Math.floor(R() * NT); for (let d = 0; d < D; d++) z[d] = x[d] + table[o + d]; for (let q = Math.round(D * 0.1); q > 0; q--) z[Math.floor(R() * D)] = 0;
        for (let a = 0; a < H; a++) { let u = B1.w[a]; const o = a * D; for (let d = 0; d < D; d++) u += W1.w[o + d] * z[d]; h[a] = u > 0 && R() > 0.2 ? u * 1.25 : 0; }
        softmax(h, W2.w, B2.w, H, C, p);
        dh.fill(0);
        for (let c = 0; c < C; c++) {
          const g = (p[c] - (c === Y ? 1 - smooth : 0) - smooth / C) * k, o = c * H;
          B2.g[c] += g;
          for (let a = 0; a < H; a++) { W2.g[o + a] += g * h[a]; dh[a] += g * W2.w[o + a]; }
        }
        for (let a = 0; a < H; a++) if (h[a] > 0) { const g = dh[a] * 1.25, o = a * D; B1.g[a] += g; for (let d = 0; d < D; d++) W1.g[o + d] += g * z[d]; }
      }
      step++;
      const rate = lr * 0.5 * (1 + Math.cos(Math.PI * step / total)) + 1e-5, c1 = 1 - 0.9 ** step, c2 = 1 - 0.999 ** step;
      for (const q of P) for (let i = 0; i < q.w.length; i++) {
        const g = q.g[i]; q.m[i] = 0.9 * q.m[i] + 0.1 * g; q.v[i] = 0.999 * q.v[i] + 0.001 * g * g;
        q.w[i] -= rate * (q.m[i] / c1 / (Math.sqrt(q.v[i] / c2) + 1e-8) + wd * q.w[i]);
      }
      if (tick && Date.now() - clock > 40) { await tick(step / total); clock = Date.now(); }
    }
  }
  return { D, H, C, mu, sd, W1: W1.w, B1: B1.w, W2: W2.w, B2: B2.w };
}
function softmax(h, W, B, H, C, p) {
  let mx = -1e9;
  for (let c = 0; c < C; c++) { let u = B[c]; const o = c * H; for (let a = 0; a < H; a++) u += W[o + a] * h[a]; p[c] = u; if (u > mx) mx = u; }
  let s = 0; for (let c = 0; c < C; c++) s += p[c] = Math.exp(p[c] - mx);
  for (let c = 0; c < C; c++) p[c] /= s;
}
function predict(net, x) {            // log-probabilités
  const { D, H, C } = net, h = new Float32Array(H), p = new Float32Array(C), z = new Float32Array(D);
  for (let d = 0; d < D; d++) z[d] = Math.max(-5, Math.min(5, (x[d] - net.mu[d]) * net.sd[d]));
  for (let a = 0; a < H; a++) { let u = net.B1[a]; const o = a * D; for (let d = 0; d < D; d++) u += net.W1[o + d] * z[d]; h[a] = u > 0 ? u : 0; }
  softmax(h, net.W2, net.B2, H, C, p);
  return p.map(v => Math.log(v + 1e-6));
}

// ---------- Calibrage ----------
// chunks : [{ x, sr, t0, frames, keys: [{ t, c }] }

// ---------- Comparaison de deux textes ----------
function align(a, b) {                 // a = lu, b = vrai → [{ op, a, b }]
  const n = a.length, m = b.length, d = Array.from({ length: n + 1 }, (_, i) => { const r = new Uint16Array(m + 1); r[0] = i; return r; });
  for (let j = 0; j <= m; j++) d[0][j] = j;
  for (let i = 1; i <= n; i++) for (let j = 1; j <= m; j++) d[i][j] = Math.min(d[i - 1][j - 1] + (a[i - 1] !== b[j - 1]), d[i - 1][j] + 1, d[i][j - 1] + 1);
  const out = []; let i = n, j = m;
  while (i || j) {
    if (i && j && d[i][j] === d[i - 1][j - 1] + (a[i - 1] !== b[j - 1])) { out.push({ op: a[i - 1] === b[j - 1] ? '=' : 'x', a: a[--i], b: b[--j] }); }
    else if (i && d[i][j] === d[i - 1][j] + 1) out.push({ op: '+', a: a[--i], b: '' });
    else out.push({ op: '-', a: '', b: b[--j] });
  }
  return { ops: out.reverse(), dist: d[n][m] };
}
const distance = (a, b) => align(a, b).dist;
function score(got, truth) {
  const c = Math.max(0, 1 - distance(got, truth) / Math.max(1, truth.length));
  const A = got.split(/[ ,.]+/).filter(Boolean), B = truth.split(/[ ,.]+/).filter(Boolean);
  return { lettres: c, mots: B.length ? align(A, B).ops.filter(o => o.op === '=').length / B.length : 0 };
}

root.Reseau = { rng, trainNet, predict, align, distance, score };
if (typeof module !== 'undefined') module.exports = root.Reseau;
})(typeof globalThis !== 'undefined' ? globalThis : this);
