// Lecture des appuis d'un pouce ou d'un doigt sur le clavier d'un téléphone, à partir des images stabilisées.
// Tout est appris sur la personne pendant le calibrage : rien n'est préappris, rien ne marche sur quelqu'un d'autre.
(function (root) {
'use strict';
const Reseau = root.Reseau || require('./reseau.js'), Langue = root.Langue || require('./langue.js'), { mm } = root.Calcul || require('./calcul.js'), { rng, trainNet, predict } = Reseau, { plain } = Langue;
// Claviers tactiles : position de chaque touche, en largeurs de touche de lettre (x) et en rangées (y). Le pavé numérique occupe la même place à l'écran.
const ROWS = { azerty: ['azertyuiop', 'qsdfghjklm', "wxcvbn'"], qwerty: ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'], chiffres: ['123', '456', '789', ' 0 '] };
// v : forme du pavé. +1 : quatre colonnes, chiffres à gauche (Android) ; +2 : clavier de lettres surmonté d'une rangée de chiffres, donc rangées plus basses
function layout(name = 'azerty', v = 0) {
  const K = {}; if (name === 'chiffres') { ROWS.chiffres.forEach((r, y) => [...r].forEach((c, i) => { if (c !== ' ') K[c] = [v & 1 ? (i - 1.5) * 2.5 : (i - 1) * 10 / 3, v & 2 ? 1.25 * y - 0.875 : y]; })); return K; }
  ROWS[name].forEach((r, y) => [...r].forEach((c, i) => { K[c] = [i - 4.5 + (y === 1 && name === 'qwerty' ? 0.5 : y === 2 ? 1.5 : 0), y]; })); K[' '] = [0, 3]; return K;
}

// ---------- Composantes principales (par la matrice des produits entre images) ----------
function pca(V, K, seed = 1) {         // V : vecteurs → { mu, U : K lignes, s }
  const N = V.length, D = V[0].length, mu = new Float32Array(D), R = rng(seed), M = Math.min(N, K + 10); for (const v of V) for (let d = 0; d < D; d++) mu[d] += v[d] / N;
  const X = new Float32Array(N * D), Xt = new Float32Array(N * D), P = N + (4 - N % 4) % 4, T = new Float32Array(D * P); V.forEach((v, i) => { for (let d = 0; d < D; d++) { const x = v[d] - mu[d]; X[i * D + d] = x; T[d * P + i] = x; } });
  const G = mm(X, N, X, N, D), H = new Float32Array(N * P); for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) H[i * P + j] = G[i * N + j] / N; let Q = new Float32Array(M * P).map((_, i) => i % P < N ? R() - 0.5 : 0), s = [];
  const ortho = () => { s = []; for (let i = 0; i < M; i++) { const a = i * P; for (let r = 0; r < 2; r++) for (let j = 0; j < i; j++) { const b = j * P; let q = 0; for (let k = 0; k < N; k++) q += Q[a + k] * Q[b + k]; for (let k = 0; k < N; k++) Q[a + k] -= q * Q[b + k]; } let n = 0; for (let k = 0; k < N; k++) n += Q[a + k] ** 2; n = Math.sqrt(n) || 1; s.push(n); for (let k = 0; k < N; k++) Q[a + k] /= n; } };
  ortho(); for (let it = 0; it < 14; it++) { const Y = mm(Q, M, H, N, P); Q = new Float32Array(M * P); for (let i = 0; i < M; i++) Q.set(Y.subarray(i * N, (i + 1) * N), i * P); ortho(); }
  const U = mm(Q, M, T, D, P); for (let i = 0; i < M; i++) { let n = 0; for (let d = 0; d < D; d++) n += U[i * D + d] ** 2; n = Math.sqrt(n) || 1; for (let d = 0; d < D; d++) U[i * D + d] /= n; } return { mu, U: U.slice(0, K * D), K, D, s: s.slice(0, K).map(Math.sqrt) };
}
function project(P, V) {               // toutes les images d'un coup → V.length × K
  const { mu, D, K } = P, out = new Float32Array(V.length * K), B = 256, X = new Float32Array(B * D); for (let a = 0; a < V.length; a += B) { const n = Math.min(B, V.length - a); for (let i = 0; i < n; i++) { const v = V[a + i], o = i * D; for (let d = 0; d < D; d++) X[o + d] = v[d] - mu[d]; } out.set(mm(X, n, P.U, K, D), a * K); } return out;
}

// ---------- Régression à noyau : position touchée = f(image) ----------
function chol(A, n) { for (let j = 0; j < n; j++) { const b = j * n; let s = A[b + j]; for (let k = 0; k < j; k++) s -= A[b + k] ** 2; const d = Math.sqrt(Math.max(s, 1e-9)); A[b + j] = d; const m = j - j % 4; for (let i = j + 1; i < n; i++) { const a = i * n; let p = 0, q = 0, r = 0, t = 0, k = 0; for (; k < m; k += 4) { p += A[a + k] * A[b + k]; q += A[a + k + 1] * A[b + k + 1]; r += A[a + k + 2] * A[b + k + 2]; t += A[a + k + 3] * A[b + k + 3]; } for (; k < j; k++) p += A[a + k] * A[b + k]; A[a + j] = (A[a + j] - p - q - r - t) / d; } } return A; }
function cholSolve(L, n, y) { const x = Float64Array.from(y); for (let i = 0; i < n; i++) { for (let k = 0; k < i; k++) x[i] -= L[i * n + k] * x[k]; x[i] /= L[i * n + i]; } for (let i = n - 1; i >= 0; i--) { x[i] /= L[i * n + i]; const v = x[i]; for (let k = 0; k < i; k++) x[k] -= L[i * n + k] * v; } return x; }
const kern = (ab, aa, bb, g) => Math.exp(-g.ga * Math.max(0, aa + bb - 2 * ab)) + g.li * ab;

// ---------- Modèle complet ----------
// Une prise : { t0, fps, v : images stabilisées, p : positions du téléphone, keys : [{ t, c }] } ; t en secondes dans la vidéo
const POS = [-0.15, -0.1, -0.05, 0.05, 0.1, 0.15], TAP = [-0.16, -0.1, -0.05, 0.05, 0.1, 0.16], K = 150, KT = 40, CALME = 1.5;
// Image moins sa moyenne sur ±1,5 s : efface la posture, la lumière et la dérive, garde le geste
function relief(v, i, r, out) { const n = v.length, a = Math.max(0, i - r), b = Math.min(n - 1, i + r), D = v[0].length; out = new Float32Array(D); for (let j = a; j <= b; j += 2) { const x = v[j]; for (let d = 0; d < D; d++) out[d] -= x[d]; } const k = 1 / (Math.floor((b - a) / 2) + 1), y = v[i]; for (let d = 0; d < D; d++) out[d] = y[d] + out[d] * k; return out; }
function series(take, pc) {            // composantes par image + petits mouvements du téléphone, sans sa dérive lente
  const A = project(pc, take.v), n = take.v.length, r = Math.max(2, Math.round(take.fps * 0.35)), R = Math.round(take.fps * CALME), c = new Float64Array(K), Z = [], w = pc.s.map(s => 1 / Math.pow(s + 1e-3, 0.1)); let lo = 0, hi = 0;
  for (let i = 0; i < n; i++) { while (hi < Math.min(n, i + R + 1)) { const o = hi++ * K; for (let k = 0; k < K; k++) c[k] += A[o + k]; } while (lo < i - R) { const o = lo++ * K; for (let k = 0; k < K; k++) c[k] -= A[o + k]; } const z = new Float32Array(K), o = i * K; for (let k = 0; k < K; k++) z[k] = (A[o + k] - c[k] / (hi - lo)) * w[k]; Z.push(z); }
  const M = take.p.map((p, i) => { const m = [0, 0, 0, 0]; let c = 0; for (let j = Math.max(0, i - r); j <= Math.min(n - 1, i + r); j++) { c++; for (let k = 0; k < 4; k++) m[k] += take.p[j][k]; } return m.map((v, k) => (p[k] - v / c) * (k < 2 ? 60 : 1.5)); });
  return { fps: take.fps, t0: take.t0 || 0, t: take.t, Z, M, n };
}
function at(S, t, A = S.Z) {
  let u; if (S.t) { let lo = 0, hi = S.n - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (S.t[m] <= t) lo = m; else hi = m; } u = lo + Math.max(0, Math.min(0.999, (t - S.t[lo]) / Math.max(1e-3, S.t[hi] - S.t[lo]))); } else u = Math.max(0, Math.min(S.n - 1.001, (t - S.t0) * S.fps));
  const a = u | 0, f = u - a, x = A[a], y = A[Math.min(S.n - 1, a + 1)], o = new Float32Array(x.length); for (let k = 0; k < o.length; k++) o[k] = x[k] * (1 - f) + y[k] * f; return o;
}
function feat(S, t, OFF, moves) {      // image à l'instant t, puis ses changements autour
  const N = moves ? KT : K, c = at(S, t), q = 1 / Math.sqrt((OFF.length + 1) * N), f = new Float32Array((OFF.length + 1) * N + (moves ? 4 * (OFF.length + 1) : 0)); let j = 0; for (let k = 0; k < N; k++) f[j++] = c[k] * q; for (const d of OFF) { const z = at(S, t + d); for (let k = 0; k < N; k++) f[j++] = (z[k] - c[k]) * q; }
  if (moves) for (const d of [0, ...OFF]) { const m = at(S, t + d, S.M); for (let k = 0; k < 4; k++) f[j++] = m[k]; } return f;
}
async function fitTap(ser, takes, idx, seed, tick) {     // « y a-t-il un appui à cet instant ? »
  const X = [], y = [], R = rng(seed); for (const i of idx) { const T = takes[i].keys.map(k => k.t), S = ser[i], end = S.t ? S.t[S.n - 1] : S.t0 + S.n / S.fps; for (const t of T) for (const j of [0, 0.012 * (R() - 0.5) * 2]) { X.push(feat(S, t + j, TAP, true)); y.push(1); }
    for (let t = (S.t ? S.t[0] : S.t0) + 0.1; t < end - 0.1; t += 0.045 * (0.5 + R())) { let m = 9; for (const k of T) m = Math.min(m, Math.abs(k - t)); for (const k of takes[i].autres || []) m = Math.min(m, Math.abs(k - t) - 0.05); if (m > 0.05) { X.push(feat(S, t, TAP, true)); y.push(0); } } }
  return trainNet(X, y, 2, { hidden: 40, epochs: 9, lr: 0.003, wd: 2e-3, noise: 0.08, smooth: 0.02, seed, tick });
}
// Tous les appuis connus et leurs produits entre eux, une fois pour toutes ; chaque essai n'en prend qu'une partie
const DF = (POS.length + 1) * K + (4 - (POS.length + 1) * K % 4) % 4;
function matrice(L) { const F = new Float32Array(L.length * DF); L.forEach((x, i) => F.set(x, i * DF)); return F; }
function appuis(ser, takes) { const A = [], X = []; takes.forEach((k, i) => { for (const q of k.keys) { A.push({ i, c: q.c, pos: k.lay[q.c] }); X.push(feat(ser[i], q.t, POS, false)); } }); A.F = matrice(X); A.G = mm(A.F, A.length, A.F, A.length, DF); return A; }
function fitPos(A, idx, g) {           // « où sur le clavier ? » : x sans la barre d'espace, trop large pour situer le doigt
  const on = new Set(idx), all = [], L = [], N = A.length, G = A.G; A.forEach((s, j) => { if (!on.has(s.i)) return; all.push(j); if (s.c !== ' ') L.push(j); }); let md = 0; for (let i = 0; i < 400; i++) { const a = L[(i * 5) % L.length], b = L[(i * 7 + 3) % L.length]; md += (G[a * N + a] + G[b * N + b] - 2 * G[a * N + b]) / 400; }
  const h = { ga: g.a / md, li: g.l / md }, nn = Float64Array.from({ length: N }, (_, i) => G[i * N + i]);
  const one = (J, ax) => { const n = J.length, Q = new Float64Array(n * n), m = J.reduce((s, j) => s + A[j].pos[ax], 0) / n; for (let i = 0; i < n; i++) { const o = J[i] * N; for (let j = 0; j <= i; j++) Q[i * n + j] = kern(G[o + J[j]], nn[J[i]], nn[J[j]], h); Q[i * n + i] += g.n; } const s = cholSolve(chol(Q, n), n, J.map(j => A[j].pos[ax] - m)), al = new Float64Array(N); J.forEach((j, i) => { al[j] = s[i]; }); return { m, al }; };
  return { F: A.F, N, nn, h, x: one(L, 0), y: one(all, 1) };
}
function situe(P, D, o, xx) { let x = P.x.m, y = P.y.m; for (let j = 0; j < P.N; j++) { if (!P.y.al[j] && !P.x.al[j]) continue; const k = kern(D[o + j], xx, P.nn[j], P.h); x += P.x.al[j] * k; y += P.y.al[j] * k; } return [x, y]; }
// Positions des sommets détectés, par paquets
function places(S, P, C) { if (!C.length) return []; const X = C.map(c => feat(S, c.t, POS, false)), F = matrice(X), D = mm(F, C.length, P.F, P.N, DF); return C.map((c, i) => { let xx = 0; for (const v of X[i]) xx += v * v; const [x, y] = situe(P, D, i * P.N, xx); return { ...c, x, y }; }); }
function taps(S, net) {                // probabilité d'appui au fil du temps → sommets
  const a = (S.t ? S.t[0] : S.t0) + 0.05, z = (S.t ? S.t[S.n - 1] : S.t0 + S.n / S.fps) - 0.05, H = 0.01, P = []; const nets = Array.isArray(net) ? net : [net]; for (let t = a; t < z; t += H) { const x = feat(S, t, TAP, true); P.push(nets.reduce((s, n) => s + predict(n, x)[1], 0) / nets.length); }
  const Q = P.map((_, i) => { let s = 0, w = 0; for (let d = -2; d <= 2; d++) if (i + d >= 0 && i + d < P.length) { const g = [1, 0.7, 0.3][Math.abs(d)]; s += g * Math.exp(P[i + d]); w += g; } return s / w; }), out = [];
  for (let i = 1; i < Q.length - 1; i++) { if (Q[i] < 0.03) continue; let ok = true; for (let d = -6; d <= 6 && ok; d++) if (d && Q[i + d] !== undefined && (Q[i + d] > Q[i] || Q[i + d] === Q[i] && d < 0)) ok = false; if (ok) { const e = Q[i - 1] - 2 * Q[i] + Q[i + 1]; out.push({ t: a + (i + (e < 0 ? 0.5 * (Q[i - 1] - Q[i + 1]) / e : 0)) * H, h: Q[i] }); } }
  return out;
}
const logit = p => Math.log(Math.max(1e-4, p) / Math.max(1e-4, 1 - p));
function row(c, m, clavier) {          // sommet → log-probabilités [rien, touches du clavier affiché…]
  const { classes: C, lay, off, cov: S, q: b } = m.claviers[clavier], q = 1 / (1 + Math.exp(-(b[0] + b[1] * logit(c.h)))), l = new Float32Array(C.length); let mx = 0;
  for (let k = 1; k < C.length; k++) { const [X, Y] = lay[C[k]], sp = C[k] === ' '; let dx = c.x - X - off[k][0], dy = c.y - Y - off[k][1]; if (sp) dx = Math.sign(dx) * Math.max(0, Math.abs(dx) - 2.5); const e = (S[2] * dx * dx - 2 * S[1] * dx * dy + S[0] * dy * dy) / (S[0] * S[2] - S[1] * S[1]); l[k] = (sp ? 0.35 : 1) * (0.93 * Math.exp(-0.5 * e) + 0.07 * Math.exp(-0.5 * e / 9) / 9) + 1e-6; mx += l[k]; }
  for (let k = 1; k < C.length; k++) l[k] = Math.log(q * l[k] / mx + 1e-9); l[0] = Math.log(1 - q + 1e-6); return l;
}
// Associe les sommets aux vraies frappes, dans l'ordre du temps
function match(c, keys, tol = 0.09) { const used = new Set(), out = c.map(() => null), E = []; c.forEach((p, i) => keys.forEach((k, j) => { const d = Math.abs(p.t - k.t); if (d < tol) E.push([d, i, j]); })); E.sort((a, b) => a[0] - b[0]); for (const [, i, j] of E) if (!out[i] && !used.has(j)) { out[i] = keys[j]; used.add(j); } return { out, hit: used.size }; }
// Lexique (mots et fréquences) et tables de suites de mots → modèle de français
const vocab = (mots, suites) => ({ lm: Langue.langue(mots, Langue.lire(suites)) });
const lit = (rows, C, V, w, width) => Langue.decode(rows, C, V.lm, w, 3.3, width);
const GRID = [{ a: 0.5, l: 0.3, n: 0.02 }, { a: 0.5, l: 0.5, n: 0.08 }, { a: 1, l: 0.5, n: 0.3 }];
// takes : { clavier: 'azerty' | 'qwerty' | 'chiffres', keys, v, p, … }. Lettres et chiffres s'apprennent ensemble : même écran, même main.
async function train(takes, V, { progress = async () => {} } = {}) {
  const F = 4, noms = [...new Set(takes.map(k => k.clavier))], L = Object.fromEntries(noms.map(n => [n, layout(n)])); takes = takes.map(k => ({ ...k, lay: L[k.clavier], keys: k.keys.map(q => ({ t: q.t, c: plain(q.c) })).filter(q => L[k.clavier][q.c]), autres: k.keys.filter(q => !L[k.clavier][plain(q.c)]).map(q => q.t) })); const N = takes.reduce((s, k) => s + k.keys.length, 0); if (N < 150) throw new Error('Pas assez de frappes pour apprendre : il en faut au moins 150.');
  const nf = takes.reduce((a, k) => a + k.v.length, 0), step = Math.max(1, Math.ceil(nf / 1100)), ech = []; let u = 0; for (const k of takes) for (let i = 0; i < k.v.length; i++) if (u++ % step === 0) ech.push(relief(k.v, i, Math.round(k.fps * CALME))); await progress(0.02); const pc = pca(ech, K), ser = takes.map(k => series(k, pc)); await progress(0.15);
  const App = appuis(ser, takes), ids = takes.map((_, i) => i), fold = i => i % F, per = ids.map(i => ids.filter(j => fold(j) !== i)); let done = 0; const J = GRID.length + 2 * (F + 1), tick = async f => progress(0.15 + 0.8 * (done + f) / J);
  // Forme du pavé numérique de ce téléphone : celle qui tombe le mieux là où un modèle appris sur les lettres seules voit les appuis
  let forme = 0; if (L.chiffres && noms.length > 1) { const let1 = ids.filter(i => takes[i].clavier !== 'chiffres'), p = fitPos(App, let1.filter((_, i) => i % 3), GRID[1]), test = new Set(let1.filter((_, i) => i % 3 === 0)), vu = App.map((s, j) => situe(p, App.G, j * App.length, p.nn[j])), pente = [0, 1].map(k => { let a = 0, b = 1e-6; const m = k ? p.y.m : p.x.m; App.forEach((s, j) => { if (test.has(s.i) && s.c !== ' ') { a += (vu[j][k] - m) * (s.pos[k] - m); b += (s.pos[k] - m) ** 2; } }); return Math.max(0.2, Math.min(1, a / b)); }); let be = Infinity;
    for (let v = 0; v < 4; v++) { const l = layout('chiffres', v); let e = 0; App.forEach((s, j) => { if (takes[s.i].clavier === 'chiffres') e += Math.min(16, (vu[j][0] - p.x.m - pente[0] * (l[s.c][0] - p.x.m)) ** 2) + Math.min(8, 2 * (vu[j][1] - p.y.m - pente[1] * (l[s.c][1] - p.y.m)) ** 2); }); if (e < be * (v ? 0.95 : 1)) { be = e; forme = v; } }
    if (forme) { L.chiffres = layout('chiffres', forme); takes.forEach(k => { if (k.clavier === 'chiffres') k.lay = L.chiffres; }); for (const s of App) if (takes[s.i].clavier === 'chiffres') s.pos = L.chiffres[s.c]; } }
  // Finesse de la régression : choisie sur des phrases mises de côté
  let g = GRID[0], ge = 1e9; { const tr = ids.filter(i => i % 3), te = ids.filter(i => i % 3 === 0); for (const q of GRID) { const p = fitPos(App, tr, q); let e = 0; App.forEach((s, j) => { if (s.i % 3 || s.c === ' ') return; const [x, y] = situe(p, App.G, j * App.length, p.nn[j]); e += (x - s.pos[0]) ** 2 + (y - s.pos[1]) ** 2; }); if (e < ge) { ge = e; g = q; } done++; await tick(0); } }
  const oof = []; for (let f = 0; f < F; f++) { const net = await fitTap(ser, takes, per[f], f + 1, tick); done++; const pos = fitPos(App, per[f], g); done++; await tick(0); for (const i of ids) if (fold(i) === f) oof[i] = places(ser[i], pos, taps(ser[i], net)); }
  const net = [await fitTap(ser, takes, ids, 9, tick), await fitTap(ser, takes, ids, 10, tick)]; done++; const pos = fitPos(App, ids, g); done++; await tick(0);
  // Fiabilité des sommets (régression logistique) et dispersion des positions, sur les mêmes phrases mises de côté
  const pairs = [], D = [], qui = []; for (const i of ids) { const m = match(oof[i], takes[i].keys); qui[i] = m.out; oof[i].forEach((c, j) => { const k = m.out[j]; pairs.push([logit(c.h), k ? 1 : 0, takes[i].clavier]); if (k && k.c !== ' ') D.push([c.x - takes[i].lay[k.c][0], c.y - takes[i].lay[k.c][1], k.c]); }); }
  // Vraie probabilité d'un appui selon la hauteur du sommet ; q0 : réglage de départ, gardé quand il y a peu d'exemples
  const fiab = (P, q0, w0) => { let q = q0.slice(); for (let it = 0; it < 40; it++) { let g0 = w0 * (q0[0] - q[0]), g1 = w0 * (q0[1] - q[1]), a = w0, b = 0, c = w0; for (const [x, y] of P) { const p = 1 / (1 + Math.exp(-(q[0] + q[1] * x))), w = p * (1 - p); g0 += y - p; g1 += (y - p) * x; a += w; b += w * x; c += w * x * x; } const det = a * c - b * b; q = [q[0] + (c * g0 - b * g1) / det, q[1] + (a * g1 - b * g0) / det]; } return q; }, q = fiab(pairs, [0, 1], 1e-3);
  const med = a => a.sort((x, y) => x - y)[a.length >> 1] || 0, model = { claviers: {}, pc, net, pos, w: 1 }, spread = (D, off, C) => { const S = [0, 0, 0]; let n = 0; for (const [x, y, k] of D) { const o = off[C.indexOf(k)], a = x - o[0], b = y - o[1]; if (Math.hypot(a, b) > 3) continue; n++; S[0] += a * a; S[1] += a * b; S[2] += b * b; } return { S, n }; };
  let commun = null; for (const nom of noms.slice().sort((a, b) => (a === 'chiffres') - (b === 'chiffres'))) {
    const lay = L[nom], classes = ['∅', ...Object.keys(lay)], E = D.filter(d => lay[d[2]]), g0 = [med(E.map(d => d[0])), med(E.map(d => d[1]))];
    // Centre réel de chaque touche : écart moyen constaté, d'autant plus suivi que la touche a été vue
    const off = classes.map(c => { const T = E.filter(d => d[2] === c && Math.hypot(d[0] - g0[0], d[1] - g0[1]) < 2.5), w = 1 / (T.length + 6); return [0, 1].map(j => g0[j] + T.reduce((s, d) => s + d[j] - g0[j], 0) * w); });
    const { S, n } = spread(E, off, classes), z = commun || [0.5, 0, 0.25], cov = S.map((v, j) => (v + 40 * z[j]) / (n + 40)); cov[0] += 0.01; cov[2] += 0.005; if (!commun) commun = cov;
    const prior = new Float32Array(classes.length).fill(1); let nb = 0; for (const k of takes) if (k.clavier === nom) for (const c of k.keys) { prior[classes.indexOf(c.c)]++; nb++; } for (let i = 0; i < prior.length; i++) prior[i] = Math.log(prior[i] / nb); model.claviers[nom] = { classes, lay, off, cov, prior, q: fiab(pairs.filter(x => x[2] === nom), q, 2) };
  }
  // Bilan honnête du calibrage : chaque phrase est lue par un modèle qui ne l'a pas vue
  const rows = oof.map((c, i) => c.map(p => row(p, model, takes[i].clavier))), truth = takes.map(k => k.keys.map(c => c.c).join('')), let_ = ids.filter(i => takes[i].clavier !== 'chiffres'); let fr = null;
  if (let_.length) { let best = 1e9; const n = let_.reduce((s, i) => s + truth[i].length, 0); for (const w of [0.6, 1, 1.5]) { let e = 0; for (const i of let_) { e += Reseau.distance(lit(rows[i], model.claviers[takes[i].clavier].classes, V, w, 40).s, truth[i]); await tick(0); } if (e < best) { best = e; model.w = w; fr = Math.max(0, 1 - e / n); } } }
  const bilan = I => { const r = { frappes: 0, vus: 0, app: 0, faux: 0, un: 0, trois: 0, dist: 0, nd: 0, err: 0, touches: {} }; for (const i of I) { const C = model.claviers[takes[i].clavier].classes, lay = takes[i].lay; r.frappes += truth[i].length; r.err += Reseau.distance(raw(rows[i], C), truth[i]); oof[i].forEach((c, j) => { const k = qui[i][j]; if (!k) { if (1 - Math.exp(rows[i][j][0]) >= 0.5) r.faux++; return; } r.app++; if (1 - Math.exp(rows[i][j][0]) >= 0.5) r.vus++; const p = rows[i][j], o = [...p.keys()].slice(1).sort((a, b) => p[b] - p[a]), t = r.touches[k.c] || (r.touches[k.c] = { n: 0, ok: 0 }); t.n++; if (C[o[0]] === k.c) { r.un++; t.ok++; } if (o.slice(0, 3).some(x => C[x] === k.c)) r.trois++; if (k.c !== ' ') { r.dist += Math.hypot(c.x - lay[k.c][0], c.y - lay[k.c][1]); r.nd++; } }); } return I.length ? { frappes: r.frappes, vus: r.vus / r.frappes, faux: r.faux / r.frappes, premier: r.un / r.app, trois: r.trois / r.app, distance: r.dist / r.nd, brut: Math.max(0, 1 - r.err / r.frappes), touches: r.touches } : null; };
  model.oof = rows.map((r, i) => ({ clavier: takes[i].clavier, rows: r, vrai: truth[i], qui: qui[i].map(k => k ? k.c : ''), manque: takes[i].keys.length - qui[i].filter(Boolean).length })); model.report = { lettres: bilan(let_), chiffres: bilan(ids.filter(i => takes[i].clavier === 'chiffres')), francais: fr, regl: g, forme };
  await progress(1); return model;
}
const raw = (rows, C) => rows.map(p => { if (1 - Math.exp(p[0]) < 0.5) return ''; let b = 1; for (let i = 2; i < p.length; i++) if (p[i] > p[b]) b = i; return C[b]; }).join('');
function read(take, model, V, clavier) {
  const k = model.claviers[clavier] || chiffresDepuisLettres(model), S = series(take, model.pc), C = places(S, model.pos, taps(S, model.net)), rows = C.map(c => row(c, model, clavier)), out = { clavier, brut: raw(rows, k.classes), appuis: C.map((c, i) => ({ t: c.t, x: c.x, y: c.y, p: 1 - Math.exp(rows[i][0]), row: rows[i] })) };
  if (clavier === 'chiffres') return { ...out, lu: out.brut, texte: out.brut };
  const n = Math.round(rows.reduce((s, r) => s + 1 - Math.exp(r[0]), 0)), blind = Float32Array.from(k.prior); blind[0] = -20; const r = lit(rows, k.classes, V, model.w, 150);
  return { ...out, lu: r.s, texte: r.texte, hasard: lit(Array(n).fill(blind), k.classes, V, model.w, 40).s };
}
// Aucun chiffre au calibrage : le pavé occupe la même place que les lettres, on part de leur dispersion
function chiffresDepuisLettres(m) { const lay = layout('chiffres'), classes = ['∅', ...Object.keys(lay)], k = Object.values(m.claviers)[0]; return m.claviers.chiffres = { classes, lay, off: classes.map(() => [0, 0]), cov: k.cov, q: k.q, prior: new Float32Array(classes.length).fill(Math.log(0.1)) }; }
// Code de longueur connue : les k suites les plus probables. Chaque appui vu est une touche ou une fausse alerte.
function codes(rows, C, n, k = 10) {
  const add = (a, b) => { const m = Math.max(a, b); return m + Math.log(Math.exp(a - m) + Math.exp(b - m)); }; let B = new Map([['', 0]]);
  rows.forEach((p, i) => { const N = new Map(), put = (s, v) => N.set(s, N.has(s) ? add(N.get(s), v) : v), left = rows.length - i - 1; for (const [s, v] of B) { if (s.length + left >= n) put(s, v + p[0]); if (s.length < n) for (let c = 1; c < C.length; c++) if (p[c] > -12) put(s + C[c], v + p[c]); } B = new Map([...N].sort((a, b) => b[1] - a[1]).slice(0, 4000)); });
  return [...B].filter(x => x[0].length === n).sort((a, b) => b[1] - a[1]).slice(0, k).map(x => x[0]);
}

// ---------- Une vidéo entière et le journal du téléphone ----------
// Le téléphone et la caméra n'ont pas la même horloge : on cherche le décalage où les mouvements reviennent toujours pareils autour des appuis.
function motion(vid) {                 // agitation des doigts, à 50 Hz
  const n = vid.v.length, D = vid.v[0].length, w = new Float64Array(D), st = Math.max(1, Math.floor(n / 3000)); for (let i = 2; i < n; i += st) for (let d = 0; d < D; d++) { const q = vid.v[i][d] - vid.v[i - 1][d]; w[d] += q * q; }
  const cut = Float64Array.from(w).sort()[Math.floor(D * 0.9)], idx = []; for (let d = 0; d < D; d++) if (w[d] >= cut) idx.push(d); const m = new Float32Array(n); for (let i = 1; i < n; i++) { let s = 0; for (const d of idx) s += Math.abs(vid.v[i][d] - vid.v[i - 1][d]); m[i] = s / idx.length / Math.max(0.008, Math.min(0.1, vid.t[i] - vid.t[i - 1])); } m[0] = m[1];
  const T0 = vid.t[0], N = Math.floor((vid.t[n - 1] - T0) * 50), g = new Float32Array(N); for (let i = 0, j = 0; i < N; i++) { const t = T0 + i / 50; while (j < n - 2 && vid.t[j + 1] < t) j++; const f = Math.max(0, Math.min(1, (t - vid.t[j]) / Math.max(1e-3, vid.t[j + 1] - vid.t[j]))); g[i] = Math.log(1 + m[j] * (1 - f) + m[j + 1] * f); }
  const o = new Float32Array(N), c = new Float64Array(N + 1); for (let i = 0; i < N; i++) c[i + 1] = c[i] + g[i]; let s = 0; for (let i = 0; i < N; i++) { const a = Math.max(0, i - 40), b = Math.min(N, i + 41); o[i] = g[i] - (c[b] - c[a]) / (b - a); s += o[i] * o[i]; } s = Math.sqrt(s / N) + 1e-6; for (let i = 0; i < N; i++) o[i] = Math.max(-3, Math.min(3, o[i] / s)); return { g: o, T0 };
}
function profile(M, T, l, W = 12) { const p = new Float64Array(2 * W + 1); let n = 0; for (const t of T) { const i = Math.round((t + l - M.T0) * 50); if (i < W || i >= M.g.length - W) continue; n++; for (let k = -W; k <= W; k++) p[k + W] += M.g[i + k]; } if (n) for (let k = 0; k < p.length; k++) p[k] /= n; return { p, n }; }
async function sync(vid, T, near, tick) {
  const M = motion(vid), dur = vid.t[vid.t.length - 1], span = T[T.length - 1] - T[0], S = []; if (dur < span * 0.7) return null; const lo = near == null ? vid.t[0] - T[0] - span * 0.1 : near - 6, hi = near == null ? dur - T[T.length - 1] + span * 0.1 : near + 6, C = [], N = Math.max(30, Math.round((hi - lo) * 50)), K = T.map(t => Math.round((t + lo - M.T0) * 50));
  for (let l = 0; l < N; l++) { let s = 0, n = 0; for (const k of K) { const i = k + l; if (i >= 0 && i < M.g.length) { s += M.g[i]; n++; } } C.push(n > T.length * 0.6 ? s / Math.sqrt(n) : 0); if (l % 2000 === 0) await tick(l / N); }
  const W = 10; let best = -1, bs = -1; for (let l = 0; l < N; l++) { let s = 0; for (let k = -W; k <= W; k++) s += (C[l + k] || 0) ** 2; S.push(s); if (s > bs) { bs = s; best = l; } }
  let sec = 0, m = 0, c = 0; S.forEach((v, l) => { if (Math.abs(l - best) > 60) { if (v > sec) sec = v; m += v; c++; } }); m /= c || 1; const q = bs / Math.max(1e-6, near == null ? sec : Math.max(sec, m)), b0 = lo + best / 50; if (q < 1.25 || bs / (2 * W + 1) < 3) return null;
  // Dérive des horloges : même signature retrouvée tronçon par tronçon
  const ref = profile(M, T, b0).p, P = [], G = 60; for (let a = 0; a + G <= T.length; a += G) { const s = T.slice(a, a + G); let bl = 0, bv = -1e9; for (let d = -0.2; d <= 0.2; d += 0.01) { const p = profile(M, s, b0 + d); let v = 0; for (let k = 0; k < ref.length; k++) v += p.p[k] * ref[k]; if (v > bv) { bv = v; bl = d; } } P.push([s[G >> 1], bl]); }
  const med = a => a.sort((x, y) => x - y)[a.length >> 1] || 0, sl = []; for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) if (P[j][0] - P[i][0] > 60) sl.push((P[j][1] - P[i][1]) / (P[j][0] - P[i][0])); let k = med(sl); if (Math.abs(k) > 4e-4) k = 0; return { a: 1 + k, b: b0 + med(P.map(([t, l]) => l - k * t)), q };
}
function cut(vid, a, z) { let i = 0, j = vid.t.length - 1; while (i < j && vid.t[i] < a) i++; while (j > i && vid.t[j] > z) j--; return { fps: (j - i) / Math.max(0.1, vid.t[j] - vid.t[i]), t: vid.t.slice(i, j + 1), v: vid.v.slice(i, j + 1), p: vid.p.slice(i, j + 1) }; }
// Retard entre l'appui vu et l'appui noté par le téléphone : celui qui rend les positions les plus lisibles
async function retard(takes, tick) {
  const sub = takes.filter((_, i) => i % 2 === 0), ech = []; sub.forEach(k => { for (let i = 0; i < k.v.length; i += 12) ech.push(relief(k.v, i, Math.round(k.fps * CALME))); }); const pc = pca(ech.slice(0, 700), K), ser = sub.map(k => series(k, pc)), ids = sub.map((_, i) => i); let best = 0, be = 1e9, L = [-0.2, -0.15, -0.1, -0.05, 0, 0.05, 0.1]; const done = new Set();
  const err = l => { const S = sub.map(k => { const lay = layout(k.clavier); return { ...k, lay, keys: k.keys.map(q => ({ t: q.t + l, c: plain(q.c) })).filter(q => lay[q.c]) }; }), A = appuis(ser, S), p = fitPos(A, ids.filter(i => i % 3), GRID[1]); let e = 0, n = 0; A.forEach((s, j) => { if (s.i % 3 || s.c === ' ') return; const [x, y] = situe(p, A.G, j * A.length, p.nn[j]); e += Math.min(9, (x - s.pos[0]) ** 2) + Math.min(9, 2 * (y - s.pos[1]) ** 2); n++; }); return e / n; };
  for (const l of L) { const e = err(l); done.add(l); if (e < be) { be = e; best = l; } await tick(done.size / 9); } for (const l of [best - 0.025, best + 0.025]) { const e = err(l); if (e < be) { be = e; best = l; } await tick(1); } return best;
}
// journal : { phrases: [{ clavier, keys: [{ t, c }] }], secrets: [{ clavier, a, z }], epoque } ; vid : { t, v, p, epoque }
async function analyse(vid, journal, V, progress = async () => {}) {
  const ph = journal.phrases.filter(k => k.keys.length > 4), T = ph.flatMap(k => k.keys.map(q => q.t)), near = vid.epoque && journal.epoque ? journal.epoque - vid.epoque : null;
  const calage = n => sync(vid, T, n, f => progress(0.05 * f, 'Calage de la vidéo sur ton téléphone')), s = near !== null && await calage(near) || await calage(null); if (!s) throw new Error('La vidéo ne correspond pas aux phrases tapées, ou les doigts n\'y sont pas visibles. Vérifie que c\'est la bonne vidéo, entière, et que le cadre entoure bien tes mains.');
  // Ne pas déborder sur les appuis de la phrase voisine quand tout s'enchaîne vite
  const tous = T.concat((journal.secrets || []).flatMap(q => [q.a + 0.3, q.z])).sort((x, y) => x - y), avant = t => { let r = -1e6; for (const x of tous) if (x < t - 1e-6) r = x; return r; }, apres = t => { for (const x of tous) if (x > t + 1e-6) return x; return 1e6; };
  const at = t => t * s.a + s.b, D = vid.t[vid.t.length - 1]; let takes = ph.map(({ clavier, keys: k }) => { const keys = k.map(q => ({ t: at(q.t), c: q.c })), p = avant(k[0].t), n = apres(k[k.length - 1].t), a = Math.max(keys[0].t - 0.9, (at(p) + keys[0].t) / 2), z = Math.min(keys[keys.length - 1].t + 0.7, (at(n) + keys[keys.length - 1].t) / 2); return a < vid.t[0] || z > D ? null : { ...cut(vid, a, z), clavier, keys }; }).filter(k => k && k.v.length > 30 && k.fps > 8); if (takes.length < 8) throw new Error('La vidéo ne couvre pas assez de phrases du calibrage.');
  const lag = await retard(takes, f => progress(0.05 + 0.15 * f, 'Réglage de l\'instant des appuis')); takes = takes.map(k => ({ ...k, keys: k.keys.map(q => ({ t: q.t + lag, c: q.c })) }));
  const model = await train(takes, V, { progress: f => progress(0.2 + 0.75 * f, 'Apprentissage de tes gestes') }); model.lag = lag; model.sync = s; const out = [];
  for (const q of journal.secrets || []) { const a = at(q.a) + lag, z0 = at(q.z) + lag - 0.2, z = Math.min(D, z0), hors = z0 > D + 0.15 || a < vid.t[0] - 0.15; out.push(hors ? { hors: true } : z - a > 1 ? read(cut(vid, a, z), model, V, q.clavier) : null); await progress(0.95 + 0.05 * out.length / journal.secrets.length, 'Lecture'); }
  return { model, lectures: out };
}
root.Doigts = { layout, plain, pca, project, ROWS, vocab, train, read, match, sync, analyse, cut, raw, codes, _: { series, fitTap, taps, feat, relief, K, POS, TAP } };
if (typeof module !== 'undefined') module.exports = root.Doigts;
})(typeof globalThis !== 'undefined' ? globalThis : this);
