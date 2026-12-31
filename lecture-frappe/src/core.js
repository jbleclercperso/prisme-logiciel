// Cœur du décodage : aucune dépendance, aucun accès réseau, utilisable dans la page et sous Node.
(function (root) {
'use strict';
const HOP_S = 0.003, WIN = 512, BANDS = 32;
const NONE = '∅';

// ---------- Son ----------
function fftMag(re, im) {            // FFT radix-2 en place, taille WIN
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const h = len >> 1, step = n / len;
    for (let i = 0; i < n; i += len) for (let k = 0; k < h; k++) {
      const c = COS[k * step], s = SIN[k * step], a = i + k, b = a + h;
      const xr = re[b] * c - im[b] * s, xi = re[b] * s + im[b] * c;
      re[b] = re[a] - xr; im[b] = im[a] - xi; re[a] += xr; im[a] += xi;
    }
  }
}
const COS = new Float64Array(WIN / 2), SIN = new Float64Array(WIN / 2), HANN = new Float64Array(WIN);
for (let i = 0; i < WIN / 2; i++) { COS[i] = Math.cos(2 * Math.PI * i / WIN); SIN[i] = -Math.sin(2 * Math.PI * i / WIN); }
for (let i = 0; i < WIN; i++) HANN[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / WIN);

// Spectrogramme log-mel : { m, T, hop (s), t0 (s) }
function logMel(x, sr, t0 = 0) {
  const hop = Math.round(sr * HOP_S), T = Math.max(0, Math.floor((x.length - WIN) / hop) + 1);
  const mel = f => 2595 * Math.log10(1 + f / 700), inv = m => 700 * (10 ** (m / 2595) - 1);
  const lo = mel(200), hi = mel(Math.min(15000, sr / 2 * 0.95));
  const edge = i => inv(lo + (hi - lo) * i / BANDS) * WIN / sr;
  const band = new Int16Array(WIN / 2).fill(-1), count = new Float64Array(BANDS);
  for (let b = 0; b < BANDS; b++) {
    const a = Math.round(edge(b)), z = Math.max(a + 1, Math.round(edge(b + 1)));
    for (let k = a; k < z && k < WIN / 2; k++) if (band[k] < 0) { band[k] = b; count[b]++; }
  }
  const m = new Float32Array(T * BANDS), re = new Float64Array(WIN), im = new Float64Array(WIN), e = new Float64Array(BANDS);
  for (let t = 0; t < T; t++) {
    for (let i = 0; i < WIN; i++) { re[i] = x[t * hop + i] * HANN[i]; im[i] = 0; }
    fftMag(re, im); e.fill(0);
    for (let k = 1; k < WIN / 2; k++) if (band[k] >= 0) e[band[k]] += re[k] * re[k] + im[k] * im[k];
    for (let b = 0; b < BANDS; b++) m[t * BANDS + b] = Math.log(e[b] / Math.max(1, count[b]) + 1e-7);
  }
  return { m, T, hop: hop / sr, t0: t0 + WIN / 2 / sr };
}

// Force d'attaque : hausse d'énergie sur ~9 ms
function novelty(S) {
  const n = new Float32Array(S.T);
  for (let t = 3; t < S.T; t++) {
    let s = 0;
    for (let b = 4; b < BANDS; b++) { const d = S.m[t * BANDS + b] - S.m[(t - 3) * BANDS + b]; if (d > 0) s += d; }
    n[t] = s / (BANDS - 4);
  }
  return n;
}
const timeOf = (S, i) => S.t0 + i * S.hop, idxOf = (S, t) => Math.round((t - S.t0) / S.hop);

function peaks(S, nov, thr) {
  const out = [], r = Math.round(0.024 / S.hop);
  for (let t = 3; t < S.T; t++) {
    if (nov[t] < thr) continue;
    let ok = true;
    for (let k = -r; k <= r && ok; k++) { const v = nov[t + k]; if (v > nov[t] || (v === nov[t] && k < 0)) ok = false; }
    if (ok) out.push(timeOf(S, t));
  }
  return out;
}

// Décalage moyen entre l'événement clavier et le bruit dans l'enregistrement
function estimateLag(chunks) {
  let best = 0, bs = -1;
  for (let lag = -0.15; lag <= 0.45; lag += 0.003) {
    let s = 0, n = 0;
    for (const { S, nov, keys } of chunks) for (const k of keys) {
      const i = idxOf(S, k.t + lag); let v = 0;
      for (let d = -3; d <= 3; d++) { const w = nov[i + d]; if (w > v) v = w; }
      s += Math.min(v, 3); n++;
    }
    if (n && s / n > bs) { bs = s / n; best = lag; }
  }
  return { lag: best, strength: bs };
}

const A_OFF = [-3, 0, 2, 4, 6, 9, 12, 16, 21, 27, 34];
function audioFeat(S, t, shift = 0) {
  const i0 = idxOf(S, t) + shift, f = new Float32Array(A_OFF.length * BANDS + 1);
  let mean = 0, j = 0;
  for (const o of A_OFF) {
    const i = Math.max(0, Math.min(S.T - 1, i0 + o));
    for (let b = 0; b < BANDS; b++) { const v = S.m[i * BANDS + b]; f[j++] = v; mean += v; }
  }
  mean /= j;
  for (let k = 0; k < j; k++) f[k] -= mean;
  f[j] = mean;
  return f;
}

// ---------- Mains ----------
// frames : [{ t, h: [Float32Array(63)|null, Float32Array(63)|null] }]  (0 = main la plus à gauche dans l'image)
const PTS = [0, 4, 8, 12, 16, 20], V_OFF = [-0.12, -0.05, 0, 0.05];
const V_DIM = 2 * (1 + PTS.length * 3 * V_OFF.length);
function handAt(frames, side, t) {
  let lo = 0, hi = frames.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (frames[m].t < t) lo = m + 1; else hi = m; }
  let a = null, b = null;
  for (let i = lo - 1; i >= 0 && t - frames[i].t < 0.15; i--) if (frames[i].h[side]) { a = frames[i]; break; }
  for (let i = lo; i < frames.length && frames[i].t - t < 0.15; i++) if (frames[i].h[side]) { b = frames[i]; break; }
  if (!a && !b) return null;
  if (!a || !b) return (a || b).h[side];
  const w = (t - a.t) / Math.max(1e-6, b.t - a.t), o = new Float32Array(63);
  for (let k = 0; k < 63; k++) o[k] = a.h[side][k] * (1 - w) + b.h[side][k] * w;
  return o;
}
function videoFeat(frames, t) {
  const f = new Float32Array(V_DIM); let j = 0, seen = 0;
  for (let side = 0; side < 2; side++) {
    const ref = handAt(frames, side, t);
    f[j++] = ref ? 1 : 0; if (ref) seen++;
    for (const o of V_OFF) {
      const h = ref && (handAt(frames, side, t + o) || ref);
      for (const p of PTS) for (let c = 0; c < 3; c++) {
        // instant 0 : position absolue ; autres instants : déplacement
        f[j++] = !h ? 0 : (o === 0 ? h[p * 3 + c] : (h[p * 3 + c] - ref[p * 3 + c]) * 3);
      }
    }
  }
  return { f, seen };
}
// ---------- Petit réseau ----------
function rng(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }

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
  let step = 0; const total = epochs * Math.ceil(N / BS); let clock = Date.now();
  for (let ep = 0; ep < epochs; ep++) {
    for (let i = N - 1; i > 0; i--) { const j = Math.floor(R() * (i + 1)); const t = order[i]; order[i] = order[j]; order[j] = t; }
    for (let s = 0; s < N; s += BS) {
      const e = Math.min(N, s + BS), k = 1 / (e - s);
      for (const q of P) q.g.fill(0);
      for (let n = s; n < e; n++) {
        const x = Z[order[n]], Y = y[order[n]];
        for (let d = 0; d < D; d++) z[d] = R() < 0.1 ? 0 : x[d] + noise * (R() + R() + R() - 1.5) * 2;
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
// chunks : [{ x, sr, t0, frames, keys: [{ t, c }] }] ; les temps sont tous dans la même horloge.
// Le son est réduit à ses caractéristiques dès la fin de chaque phrase (prepare).
function prepare(chunk) {
  const S = logMel(chunk.x, chunk.sr, chunk.t0);
  return { S, nov: novelty(S), frames: chunk.frames, keys: chunk.keys };
}

function buildSamples(chunks) {
  const { lag, strength } = estimateLag(chunks), all = [];
  for (const c of chunks) for (const k of c.keys) {
    const i = idxOf(c.S, k.t + lag); let v = 0;
    for (let d = -10; d <= 10; d++) if (c.nov[i + d] > v) v = c.nov[i + d];
    all.push(v);
  }
  all.sort((a, b) => a - b);
  const thr = Math.max(0.12, (all[Math.floor(all.length * 0.03)] || 0) * 0.5);
  const counts = {};
  for (const c of chunks) for (const k of c.keys) counts[k.c] = (counts[k.c] || 0) + 1;
  const classes = [NONE, ...Object.keys(counts).filter(c => counts[c] >= 3).sort()];
  const samples = []; let found = 0, keysN = 0;
  chunks.forEach((c, g) => {
    const pk = peaks(c.S, c.nov, thr), used = new Set();
    for (const k of c.keys) {
      keysN++;
      let bi = -1, bd = 0.036;
      pk.forEach((p, i) => { const d = Math.abs(p - k.t - lag); if (d < bd && !used.has(i)) { bd = d; bi = i; } });
      if (bi >= 0) { used.add(bi); found++; }
      const y = classes.indexOf(k.c); if (y < 0) continue;
      const s = sample(c, bi >= 0 ? pk[bi] : k.t + lag, lag, y, g); s.miss = bi < 0; samples.push(s);     // non entendue : sert à apprendre, compte comme ratée
    }
    pk.forEach((p, i) => { if (!used.has(i)) samples.push(sample(c, p, lag, 0, g)); });
  });
  samples.sort((a, b) => a.g - b.g || a.t - b.t);
  return { samples, classes, lag, thr, strength, recall: found / Math.max(1, keysN) };
}
function sample(c, t, lag, y, g) {
  const v = videoFeat(c.frames, t - lag);
  return { t, y, g, a: [0, -1, 1].map(s => audioFeat(c.S, t, s)), v: v.f, seen: v.seen };
}

const augment = (s, kind) => kind === 'a' ? s.a : [s.v];
async function fitKind(samples, C, kind, tick, seed) {
  // Pièce bruyante : beaucoup de faux bruits. On en garde une partie, puis on rétablit leur poids réel.
  const real = samples.filter(s => s.y), fake = samples.filter(s => !s.y), keep = Math.max(200, Math.round(real.length * 0.7));
  const ratio = Math.max(1, fake.length / keep), some = ratio > 1 ? fake.filter((_, i) => Math.floor(i / ratio) !== Math.floor((i - 1) / ratio)) : fake;
  const X = [], y = [];
  for (const s of [...real, ...some]) for (const f of augment(s, kind)) { X.push(f); y.push(s.y); }
  const net = await trainNet(X, y, C, { hidden: kind === 'a' ? 64 : 48, epochs: kind === 'a' ? 14 : 45, seed, tick });
  net.B2[0] += Math.log(ratio);
  return net;
}

// Une seule main à l'image : toujours dans la même case
const single = frames => frames.map(f => f.h[0] || !f.h[1] ? f : { t: f.t, h: [f.h[1], null] });
// Position typique de chaque main (poignet et base des doigts), pour recaler un test filmé d'un peu ailleurs
function anchors(frames) {
  const med = a => a.sort((x, y) => x - y)[a.length >> 1];
  return [0, 1].map(s => { const H = frames.map(f => f.h[s]).filter(Boolean); if (H.length < 15) return null; const P = [0, 5, 9, 13, 17], c = h => [0, 1].map(d => P.reduce((v, p) => v + h[p * 3 + d], 0) / 5); return { x: med(H.map(h => c(h)[0])), y: med(H.map(h => c(h)[1])), s: med(H.map(h => Math.hypot(h[0] - h[27], h[1] - h[28]))) }; });
}
function realign(frames, ref) {
  const now = anchors(frames); if (!ref || ref.some((r, i) => !r !== !now[i]) || !ref.some(Boolean)) return { frames, moved: false };
  let a, b, tx, ty; const [r0, r1] = ref, [n0, n1] = now;
  if (r0 && r1) { const nx = n1.x - n0.x, ny = n1.y - n0.y, rx = r1.x - r0.x, ry = r1.y - r0.y, d = nx * nx + ny * ny || 1e-9; a = (nx * rx + ny * ry) / d; b = (nx * ry - ny * rx) / d; tx = r0.x - a * n0.x + b * n0.y; ty = r0.y - b * n0.x - a * n0.y; }
  else { const r = r0 || r1, n = n0 || n1; a = r.s / n.s; b = 0; tx = r.x - a * n.x; ty = r.y - a * n.y; }
  const size = (r0 || r1).s, off = Math.max(...[0, 1].map(i => ref[i] ? Math.hypot(ref[i].x - now[i].x, ref[i].y - now[i].y) : 0)) / size, k = Math.hypot(a, b);
  if (off < 0.12 && Math.abs(k - 1) < 0.08 || k < 0.25 || k > 4) return { frames, moved: false };
  return { moved: true, frames: frames.map(f => ({ t: f.t, h: f.h.map(h => { if (!h) return null; const o = new Float32Array(63); for (let i = 0; i < 63; i += 3) { o[i] = a * h[i] - b * h[i + 1] + tx; o[i + 1] = b * h[i] + a * h[i + 1] + ty; o[i + 2] = h[i + 2] * k; } return o; }) })) };
}

async function train(chunks, lm, progress = async () => {}) {
  const views = chunks.flatMap(c => c.frames), two = views.filter(f => f.h[0] && f.h[1]).length, any = views.filter(f => f.h[0] || f.h[1]).length, oneHand = any > 0 && two < 0.05 * any;
  if (oneHand) chunks = chunks.map(c => ({ ...c, frames: single(c.frames) }));
  const B = buildSamples(chunks), { samples, classes } = B, C = classes.length, K = 3;
  // strength : force moyenne des attaques là où tombent les frappes ; sous 0,8 le micro n'entend que du souffle
  if (B.recall < 0.5 || B.strength < 0.8) throw new Error("Le micro n'entend pas assez tes touches. Vérifie qu'il n'est pas coupé, rapproche-le du clavier, puis recommence.");
  const groups = [...new Set(samples.map(s => s.g))], fold = new Map(groups.map((g, i) => [g, i % K]));
  const seen = samples.reduce((n, s) => n + (s.seen > 0), 0) / samples.length, kinds = seen > 0.3 ? ['a', 'v'] : ['a'];
  const jobs = (K + 1) * kinds.length; let done = 0;
  const tick = f => progress((done + f) / jobs);
  const oof = { a: [], v: [] };
  for (const kind of kinds) for (let k = 0; k < K; k++) {
    const net = await fitKind(samples.filter(s => fold.get(s.g) !== k), C, kind, tick, k + 1);
    samples.forEach((s, i) => { if (fold.get(s.g) === k) oof[kind][i] = predict(net, kind === 'a' ? s.a[0] : s.v); });
    done++;
  }
  const nets = {};
  for (const kind of kinds) { nets[kind] = await fitKind(samples, C, kind, tick, 9); done++; }
  const prior = new Float32Array(C).fill(1);
  for (const s of samples) prior[s.y]++;
  const tot = prior.reduce((a, b) => a + b); for (let c = 0; c < C; c++) prior[c] = Math.log(prior[c] / tot);

  // Poids son / image choisis sur des phrases jamais vues par le réseau
  let w = { a: 1, v: 0 }, bl = -1e18;
  for (const wa of [0, 0.4, 0.6, 0.8, 1, 1.2]) for (const wv of kinds.includes('v') ? [0, 0.2, 0.4, 0.6, 0.8, 1, 1.2] : [0]) {
    if (!wa && !wv) continue;
    let l = 0;
    samples.forEach((s, i) => { l += fuse(oof.a[i], oof.v[i], { a: wa, v: wv }, prior)[s.y]; });
    if (l > bl) { bl = l; w = { a: wa, v: wv }; }
  }
  const model = { classes, lag: B.lag, thr: B.thr, nets, prior, w, lmw: 0.8, oneHand, ref: anchors(chunks.flatMap(c => c.frames)) };
  const acc = weights => { let ok = 0, n = 0; samples.forEach((s, i) => { if (!s.y) return; n++; const p = fuse(oof.a[i], oof.v[i], weights, prior); if (!s.miss && argmax(p, 1) === s.y) ok++; }); return n ? ok / n : 0; };
  const report = { keys: samples.filter(s => s.y).length, classes: C - 1, recall: B.recall, seen, strength: B.strength, w, base: 0, vide: 0,
    son: acc({ a: 1, v: 0 }), image: kinds.includes('v') ? acc({ a: 0, v: 1 }) : null, ensemble: acc(w) };
  // Niveaux de référence : toujours la touche la plus courante ; et le français seul, sans rien entendre ni voir
  const nb = {}; for (const s of samples) if (s.y) nb[s.y] = (nb[s.y] || 0) + 1; report.base = Math.max(...Object.values(nb)) / report.keys;
  // Poids du français choisi de la même façon
  if (lm) {
    let best = 1e9;
    for (const lmw of [0.9, 0.7, 0.5]) {
      let err = 0;
      for (const g of groups) {
        const rows = [], truth = [];
        samples.forEach((s, i) => { if (s.g !== g) return; if (!s.miss) rows.push(fuse(oof.a[i], oof.v[i], w, prior)); if (s.y) truth.push(classes[s.y]); });
        err += distance(decode(rows, model, lm, lmw, 40), truth.join(''));
        await tick(0);
      }
      if (err < best) { best = err; model.lmw = lmw; report.corrige = 1 - err / report.keys; }
    }
    let err = 0; for (const g of groups) { const t = samples.filter(s => s.g === g && s.y).map(s => classes[s.y]).join(''); err += distance(blind(t.length, model, lm), t); await tick(0); }
    report.vide = Math.max(0, 1 - err / report.keys);
  }
  model.report = report;
  return model;
}
function fuse(pa, pv, w, prior) {
  const C = prior.length, o = new Float32Array(C);
  const W = Math.max(0, 1 - (pa ? w.a : 0) - (pv ? w.v : 0)), over = Math.max(0, (pa ? w.a : 0) + (pv ? w.v : 0) - 1);
  let mx = -1e9;
  for (let c = 0; c < C; c++) { o[c] = (pa ? w.a * pa[c] : 0) + (pv ? w.v * pv[c] : 0) + (W - over) * prior[c]; if (o[c] > mx) mx = o[c]; }
  let s = 0; for (let c = 0; c < C; c++) s += Math.exp(o[c] - mx);
  s = mx + Math.log(s); for (let c = 0; c < C; c++) o[c] -= s;
  return o;
}
// Texte que le français seul inventerait pour n frappes
function blind(n, model, lm) { const p = Float32Array.from(model.prior); p[0] = -20; return decode(Array(n).fill(p), model, lm, model.lmw, 40); }
function argmax(p, from = 0) { let b = from; for (let i = from + 1; i < p.length; i++) if (p[i] > p[b]) b = i; return b; }

// ---------- Vidéo filmée à part : calage sur les touches relevées par la page ----------
// phrases : [[{ t, c }]] à l'horloge de la page ; x : son de la vidéo. Rend t → a·t + b, ou null si rien ne correspond.
async function sync(x, sr, phrases, tick = async () => {}) {
  const STEP = 0.012, dur = x.length / sr, G = new Float32Array(Math.ceil(dur / STEP) + 2), parts = [], LEN = 20;
  for (let t = 0; t < dur - 0.1; t += LEN) {
    const S = logMel(x.subarray(Math.round(t * sr), Math.min(x.length, Math.round((t + LEN + 0.1) * sr))), sr, t), nov = novelty(S);
    for (let i = 0; i < S.T; i++) { const g = Math.floor(timeOf(S, i) / STEP); if (nov[i] > G[g]) G[g] = nov[i]; }
    parts.push({ S, nov }); await tick(t / dur * 0.7);
  }
  const top = Float32Array.from(G).sort()[Math.floor(G.length * 0.99)] || 1;
  let m = 0; for (let i = 0; i < G.length; i++) { G[i] = Math.min(1, G[i] / top); m += G[i] / G.length; }
  const all = phrases.flat().map(k => k.t), pick = all.length > 400 ? all.filter((_, i) => Math.floor(i * 400 / all.length) !== Math.floor((i - 1) * 400 / all.length)) : all;
  const t0 = all[0], K = Int32Array.from(pick, t => Math.round((t - t0) / STEP)), span = K[K.length - 1], slack = Math.round(span * 0.15);
  if (G.length < span * 0.8) return null;
  const sc = []; let best = -1, bs = -1e9;
  for (let s = -slack; s < G.length - span + slack; s++) {
    let v = 0; for (const k of K) { const i = k + s; if (i > 0 && i < G.length - 1) v += Math.max(G[i - 1], G[i], G[i + 1]) - m; }
    sc.push(v); if (v > bs) { bs = v; best = s; }
    if (s % 4000 === 0) await tick(0.7 + 0.3 * (s + slack) / G.length);
  }
  const mean = sc.reduce((a, b) => a + b, 0) / sc.length, sd = Math.sqrt(sc.reduce((a, b) => a + (b - mean) ** 2, 0) / sc.length) || 1;
  let second = -1e9; sc.forEach((v, i) => { if (Math.abs(i - slack - best) > 12 && v > second) second = v; });
  const quality = (bs - mean) / sd, margin = (bs - second) / sd;
  if (quality < 4 || margin < 0.7) return null;
  // Les deux horloges dérivent un peu : ajustement phrase par phrase, puis droite robuste
  const off = best * STEP - t0, P = [];
  const at = t => { const p = parts[Math.max(0, Math.min(parts.length - 1, Math.floor(t / LEN)))], i = idxOf(p.S, t); let v = 0; for (let d = -1; d <= 1; d++) if (p.nov[i + d] > v) v = p.nov[i + d]; return Math.min(v, top); };
  for (const ph of phrases) {
    let bl = 0, bv = -1; for (let l = -0.06; l <= 0.06; l += 0.003) { let v = 0; for (const k of ph) v += at(k.t + off + l); if (v > bv) { bv = v; bl = l; } }
    P.push([ph[Math.floor(ph.length / 2)].t, bl]);
  }
  const med = a => a.sort((x, y) => x - y)[Math.floor(a.length / 2)] || 0, sl = [];
  for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) if (P[j][0] - P[i][0] > 60) sl.push((P[j][1] - P[i][1]) / (P[j][0] - P[i][0]));
  let k = med(sl); if (Math.abs(k) > 3e-4) k = 0;
  return { a: 1 + k, b: off + med(P.map(([t, l]) => l - k * t)), quality, margin };
}

// ---------- Lecture à l'aveugle ----------
// N'utilise que le son et les images.
function read(chunk, model, lm) {
  const al = realign(model.oneHand ? single(chunk.frames) : chunk.frames, model.ref), c = prepare({ ...chunk, frames: al.frames, keys: [] }), pk = peaks(c.S, c.nov, model.thr);
  const A = [], V = []; let seen = 0;
  for (const t of pk) {
    const v = videoFeat(c.frames, t - model.lag); if (v.seen) seen++;
    A.push(predict(model.nets.a, audioFeat(c.S, t)));
    V.push(model.nets.v && v.seen ? predict(model.nets.v, v.f) : null);
  }
  const go = w => pk.map((_, i) => fuse(A[i], V[i], V[i] ? w : { a: w.a || 1, v: 0 }, model.prior));
  const raw = rows => rows.map(p => argmax(p)).filter(i => i).map(i => model.classes[i]).join('');
  const both = go(model.w), out = { moved: al.moved, peaks: pk.length, seen: pk.length ? seen / pk.length : 0,
    brut: raw(both), corrige: decode(both, model, lm, model.lmw), son: decode(go({ a: 1, v: 0 }), model, lm, model.lmw) };
  // Image seule : les bruits sans main visible sont laissés de côté, jamais complétés par le son
  if (model.nets.v && out.seen >= 0.5) out.image = decode(V.filter(Boolean).map(v => fuse(null, v, { a: 0, v: 1 }, model.prior)), model, lm, model.lmw);
  out.hasard = blind(out.brut.length, model, lm);
  return out;
}

// ---------- Français ----------
// Circonflexe et tréma se tapent en deux touches, sur la même touche morte : « ê » = « ^ » puis « e ».
const toKeys = s => s.toLowerCase().replace(/’/g, "'").replace(/œ/g, 'oe').replace(/[âêîôûäëïöü]/g, ch => '^' + ch.normalize('NFD')[0]);
const TREMA = new Map();              // noêl → noël : le lexique départage les deux accents de la touche morte
const fromKeys = s => s.replace(/\^([aeiou])/g, (_, l) => (l + '\u0302').normalize('NFC')).replace(/\^/g, '').replace(/[a-zà-ÿœ]+/g, w => TREMA.get(w) || w);

function buildLM(words, bigrams, suites) { // words : [mot, fréquence][] ; bigrams : [mot1, mot2, fréquence][] ; suites : { n1, k2, n2, k3, l2, l3 } (comptes de 1, 2 et 3 mots)
  const next = [new Map()], mass = [0], end = [0], freq = new Map();
  const ng = [new Map(), new Map(), new Map(), new Map()];
  const add = (w, f) => {
    let n = 0; mass[0] += f;
    for (const ch of w) { let k = next[n].get(ch); if (k === undefined) { k = next.length; next.push(new Map()); mass.push(0); end.push(0); next[n].set(ch, k); } n = k; mass[n] += f; }
    end[n] += f; freq.set(w, (freq.get(w) || 0) + f);
    const s = ' ' + w + ' ', g = Math.sqrt(f);
    for (let i = 1; i < s.length; i++) for (let o = 0; o < 4; o++) if (i - o >= 0) {
      const ctx = s.slice(i - o, i); let m = ng[o].get(ctx); if (!m) ng[o].set(ctx, m = { n: 0, c: new Map() });
      m.n += g; m.c.set(s[i], (m.c.get(s[i]) || 0) + g);
    }
  };
  const circ = w => w.replace(/[ëïü]/g, c => ({ 'ë': 'ê', 'ï': 'î', 'ü': 'û' }[c])), known = new Set(words.map(x => x[0]));
  for (const [w, f] of words) {
    if (/[ëïü]/.test(w) && !known.has(circ(w))) TREMA.set(circ(w), w);
    const k = toKeys(w); add(k, f);
    const plain = k.replace(/\^/g, '').replace(/[éè]/g, 'e').replace(/à/g, 'a').replace(/ç/g, 'c').replace(/ù/g, 'u');
    if (plain !== k) add(plain, f * 0.05);
  }
  const bi = new Map(), first = new Map();
  for (const [a, b, f] of bigrams) { const x = toKeys(a), y = toKeys(b); if (!bi.has(x)) bi.set(x, new Map()); bi.get(x).set(y, f); first.set(x, (first.get(x) || 0) + f); }
  const total = mass[0];
  const isSep = ch => ch === ' ' || ch === ',' || ch === '.';
  const charP = (ctx, ch) => {        // n-grammes de lettres, pour les mots inconnus
    let p = 1 / 45;
    for (let o = 0; o < 4; o++) { if (o > ctx.length) break; const m = ng[o].get(ctx.slice(ctx.length - o)); if (!m) break; const k = 20; p = ((m.c.get(ch) || 0) + k * p) / (m.n + k); }
    return p;
  };
  const start = { n: 0, w: '', prev: '', pp: '', ctx: ' ' };
  function step(st, ch) {              // → [log-probabilité, état suivant]
    const ctx = (st.ctx + ch).slice(-3);
    if (isSep(ch)) {
      const pt = ch !== ' ';            // après une ponctuation, l'espace est attendu ; ailleurs un second espace ne l'est pas
      if (!st.w) return [pt ? -7 : st.pt ? -0.2 : -9, { n: 0, w: '', prev: st.prev, pp: st.pp, ctx: ' ', pt }];
      const pw = st.n >= 0 ? end[st.n] / mass[st.n] : 0, pc = charP(st.ctx, ' ');
      let lp = Math.log(0.97 * pw + 0.03 * pc + 1e-9) + (ch === ' ' ? -0.06 : -3.2);
      return [lp + pair(st), { n: 0, w: '', prev: st.w, pp: st.prev, ctx: ' ', pt }];
    }
    const k = st.n >= 0 ? next[st.n].get(ch) : undefined, w = st.w + ch;
    const lp = Math.log((k !== undefined ? 0.97 * mass[k] / mass[st.n] : 0) + (st.n >= 0 ? 0.03 : 1) * charP(st.ctx, ch) + 1e-9);
    const ns = { n: k === undefined ? -1 : k, w, prev: st.prev, pp: st.pp, ctx };
    if (ch === "'" && k !== undefined && end[k] > 0.5 * mass[k]) return [lp + pair(ns), { n: 0, w: '', prev: w, pp: st.prev, ctx: ' ' }];
    return [lp, ns];
  }
  function pair(st) {                  // bonus si les deux mots se suivent souvent
    if (suites) {                      // probabilité du mot sachant les deux précédents, mélangée à sa fréquence seule
      const f = freq.get(st.w); if (!f) return 0; const pu = f / total, { l2, l3 } = suites; let p = pu; const n1 = suites.n1.get(st.prev);
      if (n1 > 20) { const c = suites.k2.get(st.prev + ' ' + st.w) || 0; p = l2 * c / n1 + (1 - l2) * pu; }
      if (st.pp && l3) { const k = st.pp + ' ' + st.prev, n2 = suites.n2.get(k); if (n2 >= 20) p = l3 * (suites.k3.get(k + ' ' + st.w) || 0) / n2 + (1 - l3) * p; }
      return Math.log(p / pu);
    }
    const f = freq.get(st.w), m = f && bi.get(st.prev); if (!m) return 0;
    const b = (m.get(st.w) || 0) / first.get(st.prev);
    return Math.log(0.6 + 0.4 * b / (f / total));
  }
  return { start, step };
}

// Recherche en faisceau : chaque bruit détecté est soit une touche, soit rien
function decode(rows, model, lm, lmw, width = 120) {
  if (!lm) return rows.map(p => argmax(p)).filter(i => i).map(i => model.classes[i]).join('');
  const { classes, prior } = model, C = classes.length, alpha = (model.al === undefined ? 0.6 : model.al) * Math.min(1, lmw);
  const bonus = (model.bo === undefined ? 2 : model.bo) * lmw;             // compense le coût du français par lettre
  let beam = [{ s: '', st: lm.start, v: 0 }];
  for (const p of rows) {
    const top = []; let best = -1e9;
    for (let c = 1; c < C; c++) if (p[c] > best) best = p[c];
    for (let c = 1; c < C; c++) if (p[c] > best - 7) top.push(c);
    const pool = new Map();
    const push = (s, st, v) => { const o = pool.get(s); if (!o || v > o.v) pool.set(s, { s, st, v }); };
    for (const h of beam) {
      if (p[0] > -9) push(h.s, h.st, h.v + p[0]);
      for (const c of top) { const [l, st] = lm.step(h.st, classes[c]); push(h.s + classes[c], st, h.v + p[c] - alpha * (prior[c] + 3) + lmw * l + bonus); }
    }
    beam = [...pool.values()].sort((a, b) => b.v - a.v).slice(0, width);
  }
  for (const h of beam) if (h.st.w) h.v += lmw * lm.step(h.st, ' ')[0];
  return beam.sort((a, b) => b.v - a.v)[0].s;
}

// ---------- Score ----------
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

// ---------- Lèvres : comparaison à une liste de phrases apprises ----------
function lipSeq(frames) {              // frames : [{ t, f: Float32Array }] → 40 pas, centrés, réduits
  const T = 40, n = frames.length, D = frames[0].f.length, out = [];
  const t0 = frames[0].t, t1 = frames[n - 1].t;
  for (let i = 0, k = 0; i < T; i++) {
    const t = t0 + (t1 - t0) * i / (T - 1);
    while (k < n - 2 && frames[k + 1].t < t) k++;
    const a = frames[k], b = frames[Math.min(n - 1, k + 1)], w = b.t > a.t ? Math.max(0, Math.min(1, (t - a.t) / (b.t - a.t))) : 0;
    const f = new Float32Array(D); for (let d = 0; d < D; d++) f[d] = a.f[d] * (1 - w) + b.f[d] * w; out.push(f);
  }
  for (let d = 0; d < D; d++) { let m = 0; for (const f of out) m += f[d] / T; for (const f of out) f[d] -= m; }
  out.dur = t1 - t0;
  return out;
}
// Garde la partie où la bouche bouge
function lipTrim(frames) {
  if (frames.length < 8) return null;
  const mv = frames.map((f, i) => { let s = 0; const a = frames[Math.max(0, i - 2)].f; for (let d = 0; d < f.f.length; d++) s += Math.abs(f.f[d] - a[d]); return s; });
  const by = [...mv].sort((a, b) => b - a), top = by[Math.min(7, Math.floor(mv.length * 0.1))], rest = by[Math.floor(mv.length * 0.8)], thr = top * 0.25;
  if (top < 0.05 || (top < 0.15 && top < 3.5 * rest)) return null;     // bouche immobile : simple tremblement du suivi
  let a = mv.findIndex(v => v > thr), b = mv.length - 1; while (b > a && mv[b] <= thr) b--;
  a = Math.max(0, a - 3); b = Math.min(frames.length - 1, b + 3);
  return b - a >= 6 ? frames.slice(a, b + 1) : null;
}
function lipScale(seqs) { const D = seqs[0][0].length, s = new Float32Array(D); let n = 0; for (const q of seqs) for (const f of q) { n++; for (let d = 0; d < D; d++) s[d] += f[d] * f[d]; } const m = Math.max(...s.map(v => Math.sqrt(v / n))); return s.map(v => 1 / Math.max(m * 0.15, Math.sqrt(v / n))); }
function dtw(a, b, sc) {
  const n = a.length, m = b.length, R = 8; let prev = new Float64Array(m + 1).fill(1e9); prev[0] = 0;
  for (let i = 1; i <= n; i++) {
    const cur = new Float64Array(m + 1).fill(1e9);
    for (let j = Math.max(1, i - R); j <= Math.min(m, i + R); j++) { let s = 0; const x = a[i - 1], y = b[j - 1]; for (let d = 0; d < x.length; d++) { const e = (x[d] - y[d]) * sc[d]; s += e * e; } cur[j] = Math.sqrt(s) + Math.min(prev[j - 1], prev[j], cur[j - 1]); }
    prev = cur;
  }
  return prev[m] / (n + m) * (1 + 0.5 * Math.abs(Math.log(a.dur / b.dur)));
}
function lipRank(seq, bank, sc = lipScale(bank.map(b => b.seq))) {     // bank : [{ label, seq }] → phrases triées, avec une confiance
  const by = new Map();
  for (const b of bank) { const d = dtw(seq, b.seq, sc); if (!by.has(b.label)) by.set(b.label, []); by.get(b.label).push(d); }
  const r = [...by].map(([label, d]) => { d.sort((x, y) => x - y); const k = d.slice(0, 2); return { label, d: k.reduce((x, y) => x + y) / k.length }; }).sort((x, y) => x.d - y.d);
  const s = r.map(x => Math.exp(-12 * (x.d / r[0].d - 1))), z = s.reduce((x, y) => x + y);
  r.forEach((x, i) => { x.p = s[i] / z; });
  return r;
}
function lipLoo(bank) { if (new Set(bank.map(b => b.label)).size < 2) return 0; let ok = 0; bank.forEach((b, i) => { const rest = bank.filter((_, j) => j !== i); if (rest.length && lipRank(b.seq, rest)[0].label === b.label) ok++; }); return ok / bank.length; }

const api = { NONE, logMel, novelty, peaks, prepare, estimateLag, buildSamples, train, read, sync, buildLM, decode, toKeys, fromKeys, align, distance, score, videoFeat, realign, blind, trainNet, predict, lipSeq, lipTrim, lipRank, lipLoo, rng };
if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Core = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
