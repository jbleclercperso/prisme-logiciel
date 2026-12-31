// Suivi avec zoom automatique. MediaPipe perd les mains petites, de biais ou sombres ; on donne donc à chaque
// cible (main gauche, main droite, visage) son propre cadre serré, éclairci au besoin, puis on revient à l'image entière.
(function (root) {
'use strict';
const SIDE = 320, PLAN = [[0, 0, 1], [0.25, 0.25, 0.5], [0.25, 0.5, 0.5], [0, 0.35, 0.55], [0.45, 0.35, 0.55], [0.33, 0.33, 0.34], [0.33, 0.55, 0.34], [0.12, 0.45, 0.34], [0.54, 0.45, 0.34], [0.25, 0, 0.5], [0.33, 0.12, 0.34]];
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

class Cible {
  constructor(tracker, key, zoom) { this.tr = tracker; this.key = key; this.zoom = zoom; this.c = document.createElement('canvas'); this.g = this.c.getContext('2d'); this.m = document.createElement('canvas'); this.m.width = this.m.height = 24; this.mg = this.m.getContext('2d', { willReadFrequently: true }); this.reset(); }
  reset() { this.box = null; this.last = null; this.lost = 99; this.step = 0; this.n = 0; this.gain = 1; }
  // Cadre à regarder : [x, y, largeur, hauteur] en pixels de la source
  view(w, h, other) {
    if (this.box && this.lost < 4) return this.box;
    const k = this.step++, L = this.last, sq = (x, y, s) => [x - s / 2, y - s / 2, s, s], near = [];
    if (L) near.push(sq(L.x, L.y, L.s * this.zoom), sq(L.x, L.y, L.s * this.zoom * 1.6));
    if (other) for (const [a, b] of [[1.1, 0], [-1.1, 0], [1.7, 0.1], [-1.7, 0.1], [0.8, -0.5], [-0.8, -0.5], [0.8, 0.5], [-0.8, 0.5]]) near.push(sq(other.x + a * other.s, other.y + b * other.s, other.s * this.zoom * 0.9));
    const all = [...near, ...PLAN.map(([x, y, s]) => [x * w, y * h, s * w, s * h])];
    return this.box = all[k % all.length];
  }
  look(src, w, h, ts, other) {
    const b = this.view(w, h, other), [x, y, bw, bh] = b, k = Math.min(SIDE / Math.max(bw, bh), 3) * (bw >= w ? 1.4 : 1), cw = Math.max(48, Math.round(bw * k)), ch = Math.max(48, Math.round(bh * k)), g = this.g;
    if (this.c.width !== cw || this.c.height !== ch) { this.c.width = cw; this.c.height = ch; }
    if (this.n++ % 10 === 0 || this.lost) this.light(src, x, y, bw, bh);
    g.setTransform(1, 0, 0, 1, 0, 0); g.filter = 'none'; g.fillStyle = '#808080'; g.fillRect(0, 0, cw, ch); g.imageSmoothingQuality = 'high'; g.filter = this.gain > 1.05 ? `${this.gain > 1.5 ? 'blur(2.5px) ' : ''}brightness(${this.gain.toFixed(2)})` : 'none';
    g.drawImage(src, x, y, bw, bh, 0, 0, cw, ch); g.filter = 'none';
    if (other) {                       // masque l'autre main, pour ne jamais suivre deux fois la même
      const O = other.P.map(p => [(p.x * w - x) * k, (p.y * h - y) * k]), line = L => { g.beginPath(); L.forEach((i, n) => n ? g.lineTo(...O[i]) : g.moveTo(...O[i])); };
      g.strokeStyle = g.fillStyle; g.lineJoin = g.lineCap = 'round'; g.lineWidth = other.s * 0.12 * k;
      for (let f = 0; f < 5; f++) { line([0, 1, 2, 3, 4].map(j => j ? f * 4 + j : 0)); g.stroke(); }
      line([0, 1, 5, 9, 13, 17]); g.fill();
    }
    // Raté alors que la cible était là : le suivi interne vient d'être oublié, un second essai refait une détection complète
    let r = this.tr.detectForVideo(this.c, ts); if (!r[this.key][0] && this.lost < 6) r = this.tr.detectForVideo(this.c, ts + 1);
    const q = r[this.key][0];
    if (!q) { this.lost++; return null; }
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; const P = q.map(p => { const X = x + p.x * bw, Y = y + p.y * bh; if (X < x0) x0 = X; if (X > x1) x1 = X; if (Y < y0) y0 = Y; if (Y > y1) y1 = Y; return { x: X / w, y: Y / h, z: p.z * bw / w }; });
    const t = { x: (x0 + x1) / 2, y: (y0 + y1) / 2, s: Math.max(x1 - x0, y1 - y0), P, r };
    if (other && (dist(t, other) < 0.35 * other.s || t.s > 2.4 * other.s || t.s < 0.42 * other.s)) { this.lost = Math.max(4, this.lost + 1); return null; }
    this.lost = 0; this.step = 0; this.last = t;
    // Cadre stable : recalé seulement s'il est trop large, trop serré, ou si la cible approche du bord
    const want = t.s * this.zoom, edge = Math.min(x0 - x, x + bw - x1, y0 - y, y + bh - y1) / Math.max(bw, bh);
    if (Math.max(bw, bh) > want * 1.45 || Math.max(bw, bh) < want * 0.7 || edge < 0.05) { const s = want * 1.05; this.box = [t.x - s / 2, t.y - s / 2, s, s]; }
    return t;
  }
  light(src, x, y, bw, bh) {
    this.mg.fillRect(0, 0, 24, 24); this.mg.drawImage(src, x, y, bw, bh, 0, 0, 24, 24); const d = this.mg.getImageData(0, 0, 24, 24).data; let s = 0; for (let i = 0; i < d.length; i += 4) s += d[i] * 0.3 + d[i + 1] * 0.59 + d[i + 2] * 0.11;
    const m = s / (24 * 24 * 255), want = m < 0.3 ? Math.min(5, 0.34 / Math.max(0.02, m)) : 1; if (Math.abs(want - this.gain) > 0.25 * this.gain) this.gain = want;
  }
}

// Deux mains, chacune dans sa case tant qu'elle est suivie (0 = la plus à gauche dans l'image)
class Mains {
  constructor(a, b) { this.k = [new Cible(a, 'landmarks', 1.9), new Cible(b, 'landmarks', 1.9)]; this.reset(); }
  reset() { this.k.forEach(k => k.reset()); this.both = false; }
  detect(src, w, h, ts) {
    const out = [null, null], first = this.k[1].lost < this.k[0].lost ? 1 : 0;
    for (const s of [first, 1 - first]) { const o = this.k[1 - s], other = out[1 - s] || (o.last && o.lost < 12 ? o.last : null); if (s === 1 - first && !other) { this.k[s].lost = Math.max(this.k[s].lost, 99); continue; } out[s] = this.k[s].look(src, w, h, ts, other); }
    // Première fois que les deux sont vues, ou mains croisées depuis : on remet l'ordre
    if (out[0] && out[1]) { if (out[0].x > out[1].x + (this.both ? 0.3 * out[0].s : 0)) { this.k.reverse(); out.reverse(); } this.both = true; }
    else if (!this.both && out[1]) { this.k.reverse(); out.reverse(); }
    return out.map(t => { if (!t) return null; const o = new Float32Array(63); t.P.forEach((p, i) => { o[i * 3] = p.x; o[i * 3 + 1] = p.y; o[i * 3 + 2] = p.z; }); return o; });
  }
}
root.Viseur = { Cible, Mains };
})(typeof globalThis !== 'undefined' ? globalThis : this);
