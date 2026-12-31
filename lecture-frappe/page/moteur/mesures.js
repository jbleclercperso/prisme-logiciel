// Compte les points : ce que le programme a lu, comparé à ce qui a vraiment été tapé. Proportions avec intervalle de confiance à 95 % (Wilson).
(function (root) {
'use strict';
const Reseau = root.Reseau || require('./reseau.js'), Doigts = root.Doigts || require('./doigts.js');
function part(k, n) { if (!n) return null; const z = 1.96, p = k / n, d = 1 + z * z / n, c = (p + z * z / (2 * n)) / d, h = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d; return { k, n, p, bas: Math.max(0, c - h), haut: Math.min(1, c + h) }; }
// Part retrouvée d'un texte : 1 − erreurs / longueur, jamais négative
const juste = (lu, vrai) => Math.max(0, vrai.length - Reseau.distance(lu, vrai));
const rang = (p, C, c) => { const v = p[C.indexOf(c)]; let r = 1; for (let i = 1; i < p.length; i++) if (p[i] > v) r++; return r; };
// Information apportée par un appui, en bits : de combien l'image réduit l'incertitude par rapport à une touche tirée au hasard
const info = (p, C, c) => { let s = 0; for (let i = 1; i < p.length; i++) s += Math.exp(p[i]); return Math.log2(p.length - 1) + (p[C.indexOf(c)] - Math.log(s)) / Math.LN2; };

// r : sortie de Doigts.analyse ; journal.secrets : [{ clavier, genre: 'message' | 'hasard' | 'code', a, z, keys }]
function bilan(r, journal) {
  const m = r.model, zero = () => ({ n: 0, un: 0, trois: 0, bits: 0 }), G = { hasard: zero(), chiffres: zero() }, T = { ok: 0, n: 0, mots: 0, nm: 0, aveugle: 0, brut: 0, msg: 0 }, D = { ok: 0, n: 0 }, codes = {}, touches = {}, textes = [];
  const note = (g, p, C, c) => { if (C.indexOf(c) <= 0) return; const k = rang(p, C, c); g.un += k === 1; g.trois += k <= 3; g.bits += info(p, C, c); touches[c] && (touches[c].ok += k === 1); };
  // Toutes les frappes connues d'un texte : vues (sommet apparié) ou non. Les non vues comptent dans le dénominateur, sans un, trois ni bits
  const compte = (g, keys, byKey, C) => { for (const key of keys) { const c = Doigts.plain(key.c); if (C.indexOf(c) <= 0) continue; g.n++; const t = touches[c] || (touches[c] = { n: 0, ok: 0 }); t.n++; const p = byKey && byKey.get(key); if (p) note(g, p, C, c); } };
  // Calibrage relu par des modèles qui n'avaient pas vu la phrase : beaucoup de frappes, donc des chiffres précis touche par touche
  const cal = { lettres: zero(), chiffres: zero() }; for (const o of m.oof) { const C = m.claviers[o.clavier].classes, g = o.clavier === 'chiffres' ? cal.chiffres : cal.lettres; o.qui.forEach((c, j) => { if (c && C.indexOf(c) > 0) { g.n++; (touches[c] || (touches[c] = { n: 0, ok: 0 })).n++; note(g, o.rows[j], C, c); } }); for (let q = o.manque || 0; q > 0; q--) g.n++; }
  r.lectures.forEach((l, i) => { const s = journal.secrets[i], vrai = s.keys.map(k => Doigts.plain(k.c)).join(''), chi = s.clavier === 'chiffres'; if (l && l.hors) { textes.push({ genre: s.genre, vrai, lu: '', hors: true }); return; } const C = l && m.claviers[l.clavier].classes;
    const keyT = s.keys.map(k => ({ t: k.t * m.sync.a + m.sync.b + m.lag, c: Doigts.plain(k.c) })), L = l ? Doigts.match(l.appuis, keyT).out : [], byKey = new Map(); if (l) L.forEach((kk, j) => { if (kk) byKey.set(s.keys[keyT.indexOf(kk)], l.appuis[j].row); }); const e = { genre: s.genre, vrai, lu: '', brut: l ? l.brut : '' }; textes.push(e);
    if (chi) { const g = codes[vrai.length] || (codes[vrai.length] = { n: 0, un: 0, trois: 0, dix: 0 }), P = l ? Doigts.codes(l.appuis.map(a => a.row), C, vrai.length, 10) : [], k = P.indexOf(vrai); e.lu = P[0] || l && l.brut || ''; e.essais = P.slice(0, 3); e.rang = k < 0 ? null : k + 1; g.n++; g.un += k === 0; g.trois += k >= 0 && k < 3; g.dix += k >= 0; D.n += vrai.length; D.ok += juste(e.lu, vrai); if (l) compte(G.chiffres, s.keys, byKey, C); }
    else { e.lu = l ? (s.genre === 'hasard' ? l.brut : l.texte) : ''; if (l && s.genre === 'hasard') compte(G.hasard, s.keys, byKey, C); if (s.genre === 'message') { const w = vrai.trim().split(/\s+/).length; T.msg++; T.n += vrai.length; T.nm += w; if (l) { T.ok += juste(l.lu, vrai); T.brut += juste(l.brut, vrai); T.aveugle += juste(l.hasard, vrai); T.mots += Math.round(Reseau.score(l.lu, vrai).mots * w); } } } });
  const g = x => x.n ? { n: x.n, premier: part(x.un, x.n), trois: part(x.trois, x.n), bits: x.bits / x.n } : null, rep = m.report;
  // Lettres d'un même message ne sont pas indépendantes : effectif réduit pour un intervalle honnête (mots : facteur prudent)
  const groupe = (k, n, f) => { if (!n) return null; const r = Math.max(1, Math.round(n / f)), w = part(Math.round(k / n * r), r); return { k, n, p: k / n, bas: w.bas, haut: w.haut }; };
  return { lettres: groupe(T.ok, T.n, 4), mots: groupe(T.mots, T.nm, 2), brut: groupe(T.brut, T.n, 4), aveugle: groupe(T.aveugle, T.n, 4), messages: T.msg, hasard: g(G.hasard), chiffres: g(G.chiffres), chiffresLus: part(D.ok, D.n), codes: Object.entries(codes).map(([long, c]) => ({ long: +long, n: c.n, un: part(c.un, c.n), trois: part(c.trois, c.n), dix: part(c.dix, c.n) })),
    calibrage: { lettres: g(cal.lettres), chiffres: g(cal.chiffres), vus: rep.lettres && rep.lettres.vus, faux: rep.lettres && rep.lettres.faux, vusC: rep.chiffres && rep.chiffres.vus, fauxC: rep.chiffres && rep.chiffres.faux }, touches, textes, claviers: Object.keys(m.claviers), forme: rep.forme || 0, calage: { decalage: m.sync.b, nettete: m.sync.q, retard: m.lag } };
}
root.Mesures = { bilan, part };
if (typeof module !== 'undefined') module.exports = root.Mesures;
})(typeof globalThis !== 'undefined' ? globalThis : this);
