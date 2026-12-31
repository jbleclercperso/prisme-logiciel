// Lecteur minimal de MP4 / MOV : trouve la piste vidéo et la place de chaque image dans le fichier, pour la décoder vite et avec ses vrais instants.
(function (root) {
'use strict';
const lire = async (f, a, n) => new DataView(await f.slice(a, a + n).arrayBuffer()), nom = (v, o) => String.fromCharCode(v.getUint8(o), v.getUint8(o + 1), v.getUint8(o + 2), v.getUint8(o + 3));
const u64 = (v, o) => v.getUint32(o) * 4294967296 + v.getUint32(o + 4);
function boites(v, a, z) {               // boîtes contenues entre a et z → [{ t, a, z }]
  const L = []; while (a + 8 <= z) { let n = v.getUint32(a), h = 8; const t = nom(v, a + 4); if (n === 1) { if (a + 16 > z) break; n = u64(v, a + 8); h = 16; } else if (n === 0) n = z - a; if (n < h || a + n > z) break; L.push({ t, a: a + h, z: a + n }); a += n; } return L;
}
const hex = (n, l) => n.toString(16).padStart(l, '0');
function codec(t, v, c) {                // nom exact du codage, tiré de sa boîte de réglages
  if (t === 'avcC') return 'avc1.' + hex(v.getUint8(c.a + 1), 2) + hex(v.getUint8(c.a + 2), 2) + hex(v.getUint8(c.a + 3), 2);
  if (t === 'hvcC') { const b = v.getUint8(c.a + 1), f = v.getUint32(c.a + 2); let r = 0; for (let i = 0; i < 32; i++) if (f & (1 << i)) r |= 1 << (31 - i); let s = 'hvc1.' + ['', 'A', 'B', 'C'][b >> 6] + (b & 31) + '.' + (r >>> 0).toString(16) + '.' + (b & 32 ? 'H' : 'L') + v.getUint8(c.a + 12); const k = []; for (let i = 0; i < 6; i++) k.push(v.getUint8(c.a + 6 + i)); while (k.length && !k[k.length - 1]) k.pop(); return s + k.map(x => '.' + x.toString(16).toUpperCase()).join(''); }
  if (t === 'vpcC') return 'vp09.' + String(v.getUint8(c.a + 4)).padStart(2, '0') + '.' + String(v.getUint8(c.a + 5)).padStart(2, '0') + '.' + String(v.getUint8(c.a + 6) >> 4).padStart(2, '0');
  if (t === 'av1C') { const b = v.getUint8(c.a + 1), d = v.getUint8(c.a + 2); return 'av01.' + (b >> 5) + '.' + String(b & 31).padStart(2, '0') + (d & 128 ? 'H' : 'M') + '.' + (d & 64 ? (d & 32 ? '12' : '10') : '08'); } return null;
}
// → { codec, description, largeur, hauteur, rotation (0, 90, 180, 270), images: [{ o, n, t, cle }] (ordre de décodage, t en secondes), duree } ou null
async function ouvrir(f) {
  let moov = null; for (let a = 0; a + 8 <= f.size;) { const v = await lire(f, a, 16); if (v.byteLength < 8) break; let n = v.getUint32(0); const t = nom(v, 4); if (n === 1 && v.byteLength >= 16) n = u64(v, 8); else if (n === 0) n = f.size - a; if (n < 8) break; if (t === 'moof') return null; if (t === 'moov') { if (n > 200e6) return null; moov = await lire(f, a, n); break; } a += n; }
  if (!moov) return null; const v = moov, sous = (b, t) => boites(v, b.a, b.z).find(x => x.t === t), racine = boites(v, 8, v.byteLength); if (racine.some(b => b.t === 'mvex')) return null;
  for (const trak of racine.filter(b => b.t === 'trak')) {
    const mdia = sous(trak, 'mdia'), hdlr = mdia && sous(mdia, 'hdlr'); if (!hdlr || nom(v, hdlr.a + 8) !== 'vide') continue; const minf = sous(mdia, 'minf'), stbl = minf && sous(minf, 'stbl'), tkhd = sous(trak, 'tkhd'), mdhd = sous(mdia, 'mdhd'); if (!stbl || !tkhd || !mdhd) return null;
    const m = tkhd.a + (v.getUint8(tkhd.a) ? 52 : 40), A = v.getInt32(m) / 65536, B = v.getInt32(m + 4) / 65536, Cc = v.getInt32(m + 12) / 65536, Dd = v.getInt32(m + 16) / 65536, rotation = (Math.round(Math.atan2(B, A) * 2 / Math.PI) * 90 + 360) % 360, miroir = A * Dd - B * Cc < 0, ech = v.getUint8(mdhd.a) ? v.getUint32(mdhd.a + 20) : v.getUint32(mdhd.a + 12), T = {}; for (const b of boites(v, stbl.a, stbl.z)) T[b.t] = b;
    if (!T.stsd || !T.stts || !T.stsc || !T.stsz || !(T.stco || T.co64)) return null; const e = boites(v, T.stsd.a + 8, T.stsd.z)[0]; if (!e) return null; const largeur = v.getUint16(e.a + 24), hauteur = v.getUint16(e.a + 26); let cod = null, description; for (const b of boites(v, e.a + 78, e.z)) { const c = codec(b.t, v, b); if (c) { cod = c; if (b.t === 'avcC' || b.t === 'hvcC') description = new Uint8Array(v.buffer.slice(v.byteOffset + b.a, v.byteOffset + b.z)); } } if (!cod) return null;
    const N = v.getUint32(T.stsz.a + 8), fixe = v.getUint32(T.stsz.a + 4), S = new Array(N); for (let i = 0; i < N; i++) S[i] = { o: 0, n: fixe || v.getUint32(T.stsz.a + 12 + 4 * i), t: 0, cle: !T.stss };
    { let i = 0, t = 0; const n = v.getUint32(T.stts.a + 4); for (let k = 0; k < n; k++) { const c = v.getUint32(T.stts.a + 8 + 8 * k), d = v.getUint32(T.stts.a + 12 + 8 * k); for (let j = 0; j < c && i < N; j++) { S[i++].t = t; t += d; } } }
    if (T.ctts) { let i = 0; const n = v.getUint32(T.ctts.a + 4); for (let k = 0; k < n; k++) { const c = v.getUint32(T.ctts.a + 8 + 8 * k), d = v.getInt32(T.ctts.a + 12 + 8 * k); for (let j = 0; j < c && i < N; j++) S[i++].t += d; } }
    if (T.stss) { const n = v.getUint32(T.stss.a + 4); for (let k = 0; k < n; k++) { const s = S[v.getUint32(T.stss.a + 8 + 4 * k) - 1]; if (s) s.cle = true; } }
    { const co = T.co64 || T.stco, gros = !!T.co64, nc = v.getUint32(co.a + 4), ns = v.getUint32(T.stsc.a + 4); let i = 0; for (let k = 0; k < ns; k++) { const a = v.getUint32(T.stsc.a + 8 + 12 * k), par = v.getUint32(T.stsc.a + 12 + 12 * k), z = k + 1 < ns ? v.getUint32(T.stsc.a + 20 + 12 * k) : nc + 1; for (let c = a; c < z; c++) { let o = gros ? u64(v, co.a + 8 + 8 * (c - 1)) : v.getUint32(co.a + 8 + 4 * (c - 1)); for (let j = 0; j < par && i < N; j++) { S[i].o = o; o += S[i++].n; } } } if (i < N) return null; }
    let t0 = Infinity, t1 = 0; for (const s of S) { s.t /= ech; t0 = Math.min(t0, s.t); t1 = Math.max(t1, s.t); } for (const s of S) s.t -= t0; return { codec: cod, description, largeur, hauteur, rotation, miroir, images: S, duree: t1 - t0 };
  }
  return null;
}
root.Demux = { ouvrir };
if (typeof module !== 'undefined') module.exports = root.Demux;
})(typeof globalThis !== 'undefined' ? globalThis : this);
