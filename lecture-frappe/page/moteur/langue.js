// Français : probabilité de chaque lettre sachant ce qui précède (lexique + suites de deux et trois mots), et lecture en faisceau.
// Les textes se lisent sans accents, comme les touches ; les accents reviennent avec le mot choisi.
(function (root) {
'use strict';
const plain = s => s.toLowerCase().replace(/œ/g, 'oe').replace(/’/g, "'").normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const cnt = q => 4 * Math.pow(1.06, q);          // comptes stockés sur un octet, en échelle logarithmique

// Tables compactes → { n1, o2, w2, q2, o3, w3, q3 } : suites rangées par premier mot, puis triplets rangés par suite
function lire(u8) {
  let i = 0; const v = () => { let x = 0, s = 0, b; do { b = u8[i++]; x |= (b & 127) << s; s += 7; } while (b & 128); return x >>> 0; }, W = v(), N2 = v(), N3 = v();
  const n1 = new Float64Array(W); for (let k = 0; k < W; k++) n1[k] = v();
  const table = (R, N) => { const o = new Uint32Array(R + 1), w = new Uint16Array(N); for (let k = 0; k < R; k++) o[k + 1] = o[k] + v(); for (let k = 0; k < R; k++) for (let j = o[k], p = -1; j < o[k + 1]; j++) w[j] = p = p + 1 + v(); const q = u8.slice(i, i + N); i += N; return { o, w, q }; };
  const a = table(W, N2), b = table(N2, N3); return { W, n1, o2: a.o, w2: a.w, q2: a.q, o3: b.o, w3: b.w, q3: b.q };
}
const cherche = (w, a, b, x) => { let lo = a, hi = b - 1; while (lo <= hi) { const m = (lo + hi) >> 1; if (w[m] === x) return m; if (w[m] < x) lo = m + 1; else hi = m - 1; } return -1; };

function langue(mots, S, { l2 = 0.7, l3 = 0.4 } = {}) {  // mots : [mot, fréquence][], par fréquence décroissante
  const next = [new Map()], mass = [0], end = [0], forms = new Map(), ng = [0, 1, 2, 3].map(() => new Map());
  mots.forEach(([w, f], id) => {
    const p = plain(w); if (/[^a-z']/.test(p)) return; let n = 0; mass[0] += f; for (const ch of p) { let k = next[n].get(ch); if (k === undefined) { k = next.length; next.push(new Map()); mass.push(0); end.push(0); next[n].set(ch, k); } n = k; mass[n] += f; } end[n] += f;
    if (!forms.has(p)) forms.set(p, []); forms.get(p).push({ w, f, id: S && id < S.W ? id : -1 });
    const s = ' ' + p + ' ', g = Math.sqrt(f); for (let i = 1; i < s.length; i++) for (let o = 0; o < 4; o++) if (i - o >= 0) { const c = s.slice(i - o, i); let m = ng[o].get(c); if (!m) ng[o].set(c, m = { n: 0, c: new Map() }); m.n += g; m.c.set(s[i], (m.c.get(s[i]) || 0) + g); }
  });
  const total = mass[0], charP = (ctx, ch) => { let p = 1 / 28; for (let o = 0; o < 4; o++) { if (o > ctx.length) break; const m = ng[o].get(ctx.slice(ctx.length - o)); if (!m) break; p = ((m.c.get(ch) || 0) + 20 * p) / (m.n + 20); } return p; };
  const start = { n: 0, w: '', a: -1, b: -1, ctx: ' ', t: '' };
  // Mot fini : bonus de contexte, et forme accentuée la plus probable après les deux mots précédents
  function ferme(st, fin) {
    const F = forms.get(st.w); if (!F) return [0, { n: 0, w: '', a: -1, b: -1, ctx: ' ', t: st.t + st.w + fin }]; let sum = 0, best = F[0], bp = -1, tot = 0; const a = st.a, n = a >= 0 && S.n1[a] > 20 ? S.n1[a] : 0, e = a >= 0 && st.b >= 0 ? cherche(S.w2, S.o2[st.b], S.o2[st.b + 1], a) : -1;
    for (const f of F) { const pu = f.f / total; tot += pu; let p = pu; if (f.id >= 0) { if (n) { const j = cherche(S.w2, S.o2[a], S.o2[a + 1], f.id); p = l2 * (j < 0 ? 0 : Math.min(1, cnt(S.q2[j]) / n)) + (1 - l2) * pu; } if (e >= 0) { const j = cherche(S.w3, S.o3[e], S.o3[e + 1], f.id); p = l3 * (j < 0 ? 0 : Math.min(1, cnt(S.q3[j]) / cnt(S.q2[e]))) + (1 - l3) * p; } } else if (n) p = (1 - l2) * pu; sum += p; if (p > bp) { bp = p; best = f; } }
    return [Math.log(sum / tot), { n: 0, w: '', a: best.id, b: a, ctx: ' ', t: st.t + best.w + fin }];
  }
  function step(st, ch) {               // → [log-probabilité, état suivant]
    if (ch === ' ') {
      if (!st.w) return [st.t.endsWith("'") ? -4 : -9, { ...st, ctx: ' ' }];
      const pw = st.n >= 0 ? end[st.n] / mass[st.n] : 0, lp = Math.log(0.97 * pw + 0.03 * charP(st.ctx, ' ') + 1e-9), [b, ns] = ferme(st, ' '); return [lp + b, ns];
    }
    const k = st.n >= 0 ? next[st.n].get(ch) : undefined, w = st.w + ch, lp = Math.log((k !== undefined ? 0.97 * mass[k] / mass[st.n] : 0) + (st.n >= 0 ? 0.03 : 1) * charP(st.ctx, ch) + 1e-9), ns = { n: k === undefined ? -1 : k, w, a: st.a, b: st.b, ctx: (st.ctx + ch).slice(-3), t: st.t };
    if (ch === "'" && k !== undefined && end[k] > 0.5 * mass[k]) { const [b, q] = ferme(ns, ''); return [lp + b, q]; }
    return [lp, ns];
  }
  return { start, step, ferme };
}

// Chaque sommet détecté est soit une touche, soit rien. rows : log-probabilités [rien, touches…] ; w : poids du français ; bo : compense son coût par lettre
function decode(rows, classes, lm, w, bo = 2.5, width = 150) {
  const C = classes.length, bonus = bo * w; let beam = [{ s: '', st: lm.start, v: 0 }];
  for (const p of rows) {
    const top = [], pool = new Map(); let best = -1e9; for (let c = 1; c < C; c++) if (p[c] > best) best = p[c]; for (let c = 1; c < C; c++) if (p[c] > best - 7) top.push(c);
    const push = (s, st, v) => { const o = pool.get(s); if (!o) pool.set(s, { s, st, v }); else if (v > o.v) { o.v = v; o.st = st; } };
    for (const h of beam) { if (p[0] > -9) push(h.s, h.st, h.v + p[0]); for (const c of top) { const r = lm.step(h.st, classes[c]); push(h.s + classes[c], r[1], h.v + p[c] + w * r[0] + bonus); } }
    beam = [...pool.values()].sort((a, b) => b.v - a.v); if (beam.length > width) beam.length = width;
  }
  for (const h of beam) if (h.st.w) { const r = lm.step(h.st, ' '); h.v += w * r[0]; h.st = r[1]; }
  const h = beam.sort((a, b) => b.v - a.v)[0]; return { s: h.s, texte: h.st.t.trim(), v: h.v };
}
root.Langue = { plain, lire, langue, decode, cnt };
if (typeof module !== 'undefined') module.exports = root.Langue;
})(typeof globalThis !== 'undefined' ? globalThis : this);
