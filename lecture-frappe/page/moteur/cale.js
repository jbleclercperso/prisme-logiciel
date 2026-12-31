// Stabilisation : ramène chaque image de la zone des mains dans le repère du téléphone (translation, rotation, taille),
// pour ne garder que le mouvement propre des pouces. Aucune dépendance.
(function (root) {
'use strict';
const TW = 72, TH = 58;                 // image de référence
// Réduction pondérée par la surface : chaque point du départ compte au prorata de ce qu'il couvre, donc aucun saut d'une image à l'autre
const AXES = new Map();
function axis(n, N) {                   // → pour chaque sortie : premier point, poids
  const key = n + '/' + N; let A = AXES.get(key); if (A) return A; const k = n / N; A = [];
  for (let x = 0; x < N; x++) { const a = x * k, b = (x + 1) * k, i0 = Math.floor(a), w = []; for (let i = i0; i < Math.min(n, Math.ceil(b - 1e-9)); i++) w.push((Math.min(b, i + 1) - Math.max(a, i)) / k); A.push([i0, w]); }
  AXES.set(key, A); return A;
}
function shrink(src, w, h, W, H, out) {
  if (W > w || H > h) { for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const X = Math.max(0, Math.min(w - 1.001, (x + 0.5) * w / W - 0.5)), Y = Math.max(0, Math.min(h - 1.001, (y + 0.5) * h / H - 0.5)), i = X | 0, j = Y | 0, f = X - i, g = Y - j, o = j * w + i; out[y * W + x] = (src[o] * (1 - f) + src[o + 1] * f) * (1 - g) + (src[o + w] * (1 - f) + src[o + w + 1] * f) * g; } return out; }
  const ax = axis(w, W), ay = axis(h, H), row = new Float32Array(W); out.fill(0, 0, W * H); let last = -1;
  for (let y = 0; y < H; y++) { const [j0, wy] = ay[y]; for (let b = 0; b < wy.length; b++) { const j = j0 + b; if (j !== last) { const o = j * w; for (let x = 0; x < W; x++) { const [i0, wx] = ax[x]; let s = 0; for (let a = 0; a < wx.length; a++) s += src[o + i0 + a] * wx[a]; row[x] = s; } last = j; } const q = wy[b], O = y * W; for (let x = 0; x < W; x++) out[O + x] += row[x] * q; } }
  return out;
}
function blur(a, W, H, tmp) {
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const i = y * W + x; tmp[i] = (a[x ? i - 1 : i] + 2 * a[i] + a[x < W - 1 ? i + 1 : i]) / 4; }
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const i = y * W + x; a[i] = (tmp[y ? i - W : i] + 2 * tmp[i] + tmp[y < H - 1 ? i + W : i]) / 4; }
  return a;
}
class Cale {
  // La fenêtre reçue est plus large que la référence : marge m de chaque côté
  constructor(T = null, m = 0.14) { this.m = m; this.W = Math.round(TW * (1 + 2 * m)); this.H = Math.round(TH * (1 + 2 * m)); this.a = new Float32Array(this.W * this.H); this.tmp = new Float32Array(this.W * this.H); this.p = [0, 0, 0, 0]; this.T = null; this.sum = null; this.n = 0; if (T) { this.reference(Float32Array.from(T)); this.n = 1e9; } }
  // Échantillonne la fenêtre avec p = [échelle−1, rotation, tx, ty], coordonnées centrées
  warp(p, out) {
    const { W, H, a } = this, cx = W / 2 - 0.5, cy = H / 2 - 0.5, c = 1 + p[0], s = p[1];
    for (let y = 0, i = 0; y < TH; y++) for (let x = 0; x < TW; x++, i++) {
      const u = x - TW / 2 + 0.5, v = y - TH / 2 + 0.5; let X = c * u - s * v + p[2] + cx, Y = s * u + c * v + p[3] + cy;
      X = X < 0 ? 0 : X > W - 1.001 ? W - 1.001 : X; Y = Y < 0 ? 0 : Y > H - 1.001 ? H - 1.001 : Y; const x0 = X | 0, y0 = Y | 0, fx = X - x0, fy = Y - y0, j = y0 * W + x0;
      out[i] = (a[j] * (1 - fx) + a[j + 1] * fx) * (1 - fy) + (a[j + W] * (1 - fx) + a[j + W + 1] * fx) * fy; }
    return out;
  }
  reference(T) {
    this.T = T; const N = TW * TH; this.gx = new Float32Array(N); this.gy = new Float32Array(N); this.J = [0, 1, 2, 3].map(() => new Float32Array(N));
    for (let y = 1; y < TH - 1; y++) for (let x = 1; x < TW - 1; x++) { const i = y * TW + x, gx = (T[i + 1] - T[i - 1]) / 2, gy = (T[i + TW] - T[i - TW]) / 2, u = x - TW / 2 + 0.5, v = y - TH / 2 + 0.5; this.J[0][i] = gx * u + gy * v; this.J[1][i] = -gx * v + gy * u; this.J[2][i] = gx; this.J[3][i] = gy; }
  }
  // Moindres carrés pondérés : les zones qui bougent à part (pouces, vêtements) sont peu à peu ignorées
  fit(p, its) {
    const N = TW * TH, { T, J } = this, I = this.I || (this.I = new Float32Array(N)), r = this.r || (this.r = new Float32Array(N)); let q = p.slice(), sig = 1e9;
    for (let it = 0; it < its; it++) {
      this.warp(q, I); let mi = 0, mt = 0; for (let i = 0; i < N; i++) { mi += I[i]; mt += T[i]; } mi /= N; mt /= N; let a = 0, b = 1e-6; for (let i = 0; i < N; i++) { a += (I[i] - mi) * (T[i] - mt); b += (I[i] - mi) ** 2; } const g = Math.max(0.3, Math.min(3, a / b)); let e = 0;
      for (let i = 0; i < N; i++) { r[i] = g * (I[i] - mi) - (T[i] - mt); e += Math.min(Math.abs(r[i]), 40); } sig = 1.5 * e / N + 1; const A = new Float64Array(16), y = new Float64Array(4);
      for (let i = 0; i < N; i++) { const w = 1 / (1 + (r[i] / sig) ** 2); for (let k = 0; k < 4; k++) { const jk = J[k][i] * w; y[k] += jk * r[i]; for (let l = k; l < 4; l++) A[k * 4 + l] += jk * J[l][i]; } }
      for (let k = 0; k < 4; k++) { for (let l = 0; l < k; l++) A[k * 4 + l] = A[l * 4 + k]; A[k * 5] *= 1.001; A[k * 5] += 1e-6; }
      const d = solve(A, y, 4); // composition inverse : W(q) ∘ W(d)⁻¹
      const c = 1 + d[0], s = d[1], det = c * c + s * s, ci = c / det, si = -s / det, tx = -(ci * d[2] - si * d[3]), ty = -(si * d[2] + ci * d[3]), C = 1 + q[0], S = q[1];
      q = [C * ci - S * si - 1, S * ci + C * si, C * tx - S * ty + q[2], S * tx + C * ty + q[3]];
      if (Math.abs(d[0]) * 40 + Math.abs(d[1]) * 40 + Math.abs(d[2]) + Math.abs(d[3]) < 0.01) break;
    }
    return { q, sig };
  }
  // gris : fenêtre w×h → { v: image calée (réduite), p: position, e: écart à la référence }
  add(gray, w, h) {
    shrink(gray, w, h, this.W, this.H, this.a); blur(this.a, this.W, this.H, this.tmp);
    if (!this.T) this.reference(this.warp(this.p, new Float32Array(TW * TH)).slice());
    let { q, sig } = this.fit(this.p, 12); if (Math.abs(q[0]) > 0.5 || Math.abs(q[1]) > 0.7 || Math.abs(q[2]) > TW * 0.6 || Math.abs(q[3]) > TH * 0.6) { q = [0, 0, 0, 0]; }
    this.p = q; const I = this.warp(q, new Float32Array(TW * TH));
    if (this.n < 90) { this.n++; if (!this.sum) this.sum = I.slice(); else for (let i = 0; i < I.length; i++) this.sum[i] += (I[i] - this.sum[i]) / this.n; if (this.n % 30 === 0) this.reference(this.sum.slice()); }
    let m = 0, s = 0; for (let i = 0; i < I.length; i++) m += I[i]; m /= I.length; for (let i = 0; i < I.length; i++) s += (I[i] - m) ** 2; s = Math.sqrt(s / I.length) + 2;
    const v = new Int8Array(I.length); for (let i = 0; i < I.length; i++) v[i] = Math.max(-127, Math.min(127, Math.round((I[i] - m) / s * 40)));
    return { v, p: q, e: sig };
  }
}
function solve(A, y, n) { A = Float64Array.from(A); y = Float64Array.from(y); for (let i = 0; i < n; i++) for (let r = i + 1; r < n; r++) { const f = A[r * n + i] / A[i * n + i]; for (let c = i; c < n; c++) A[r * n + c] -= f * A[i * n + c]; y[r] -= f * y[i]; } for (let i = n - 1; i >= 0; i--) { for (let c = i + 1; c < n; c++) y[i] -= A[i * n + c] * y[c]; y[i] /= A[i * n + i]; } return y; }
root.Cale = { Cale, TW, TH, solve, shrink };
if (typeof module !== 'undefined') module.exports = root.Cale;
})(typeof globalThis !== 'undefined' ? globalThis : this);
