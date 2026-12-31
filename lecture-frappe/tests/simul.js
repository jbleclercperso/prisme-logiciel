// Banc d'essai : vrais bruits de touches (jeu Harrison et al. 2023, dossier de .f32 mono 44,1 kHz) + mains simulées.
// Les frappes servant au test ne sont jamais celles du calibrage.
const fs = require('fs'), path = require('path'), Core = require('../src/core.js');
const SR = 44100, KEY = { ' ': '1', 'é': '2', 'è': '7', 'ç': '9', 'à': '0', "'": '4', ',': '5', '.': '6', '^': '3', 'ù': '8' };
const ROWS = ["²&é\"'(-è_çà)=", 'azertyuiop^$', 'qsdfghjklmù', 'wxcvbn,;:!'];
function clips(dir) {
  const out = {};
  for (const f of fs.readdirSync(dir)) {
    const b = fs.readFileSync(path.join(dir, f)), x = new Float32Array(b.buffer, b.byteOffset, b.length >> 2);
    const S = Core.logMel(x, SR), n = S.T, e = new Float32Array(n), L = Math.round(0.35 / S.hop);
    const nov = Core.novelty(S); const idx = [...nov.keys()].sort((a, c) => nov[c] - nov[a]), got = [];
    for (const i of idx) { if (got.length >= 25) break; if (got.every(g => Math.abs(g - i) > L)) got.push(i); }
    out[path.basename(f, '.f32').toLowerCase()] = got.sort((a, b) => a - b).map(i => { const s = Math.round((S.t0 + i * S.hop - 0.02) * SR); return x.slice(Math.max(0, s), s + Math.round(0.24 * SR)); });
  }
  // Pas d'enregistrement pour « - » : la touche 4 rejouée 8 % plus vite tient lieu de treizième touche
  if (out['4']) out['-'] = out['4'].map(x => Float32Array.from({ length: Math.floor(x.length / 1.08) }, (_, i) => { const p = i * 1.08, k = Math.floor(p); return x[k] + (p - k) * ((x[k + 1] || 0) - x[k]); }));
  return out;
}
function pos(c) { if (c === ' ') return [5, 4]; if (c === '.') c = ';'; for (let r = 0; r < 4; r++) { const i = ROWS[r].indexOf(c); if (i >= 0) return [i + [0, .5, .75, 1.25][r] , r]; } return [5, 2]; }
// Frappe à deux mains, quatre doigts ; caméra en face, donc profondeur du clavier écrasée
function hands(keys, dur, R, noise) {
  const g = () => Math.sqrt(-2 * Math.log(R() + 1e-9)) * Math.cos(6.283 * R()), frames = [];
  const home = [[3, 2], [8, 2]], ev = keys.map(k => { const p = pos(k.c); return { t: k.t, s: p[0] < 5.5 ? 0 : 1, p }; });
  for (let t = 0; t < dur; t += 1 / 30) {
    const h = [0, 1].map(s => {
      let w = 0, x = 0, y = 0, tap = null;
      for (const e of ev) { if (e.s !== s) continue; const k = Math.exp(-(((e.t - t) / 0.1) ** 2)); w += k; x += k * e.p[0]; y += k * e.p[1]; if (Math.abs(e.t - t) < 0.06) tap = e; }
      const bx = (x + 0.3 * home[s][0]) / (w + 0.3), by = (y + 0.3 * home[s][1]) / (w + 0.3), o = new Float32Array(63);
      const fi = tap ? (s ? Math.max(0, Math.min(3, Math.round(tap.p[0]) - 6)) : Math.max(0, Math.min(3, 4 - Math.round(tap.p[0])))) : -1;
      for (let p = 0; p < 21; p++) { const f = Math.floor((p - 1) / 4); o[p * 3] = 0.2 + 0.045 * (bx + (s ? 1 : -1) * (f - 1.5) * 0.9) + noise * g(); o[p * 3 + 1] = 0.6 + 0.018 * by + (fi >= 0 && f === fi + 1 ? 0.02 : 0) + noise * g(); o[p * 3 + 2] = noise * 2 * g(); }
      return o;
    });
    frames.push({ t: t + 0.03, h });
  }
  return frames;
}
function typed(text, C, range, R, { wpm = 45, noise = 0.006, bg = 0.0006, video = true } = {}) {
  const s = Core.toKeys(text), keys = []; let t = 0.6; const gap = 12 / wpm;
  for (const c of s) { keys.push({ t, c }); t += gap * (0.6 + 0.8 * R()); }
  const x = new Float32Array(Math.round((t + 0.6) * SR));
  for (let i = 0; i < x.length; i++) x[i] = bg * (R() - 0.5) * 2;
  for (const k of keys) {
    const L = C[KEY[k.c] || k.c], q = L[range[0] + Math.floor(R() * (range[1] - range[0]))], o = Math.round((k.t + 0.05) * SR), a = 0.8 + 0.4 * R();
    for (let i = 0; i < q.length && o + i < x.length; i++) x[o + i] += a * q[i] * Math.min(1, (q.length - i) / 800);
  }
  return { x, sr: SR, t0: 0, frames: video ? hands(keys, t + 0.6, R, noise) : [], keys };
}
module.exports = { clips, typed };

if (require.main === module) (async () => {
  const [dir, wpm = 45, noise = 0.006, video = '1', bg = 0.0006, nCal = 30] = process.argv.slice(2);
  const fr = require('../src/francais.json'), P = require('../src/phrases.json'), lm = Core.buildLM(fr.mots, fr.paires);
  const C = clips(dir), R = Core.rng(5), o = { wpm: +wpm, noise: +noise, video: video === '1', bg: +bg };
  let T = Date.now();
  const cal = P.slice(0, +nCal).map(p => Core.prepare(typed(p, C, [0, 17], R, o)));
  const m = await Core.train(cal, lm); const r = m.report;
  console.log(`-- ${wpm} mots/min, bruit main ${noise}, video ${video}, fond ${bg}`, 'train', Date.now() - T, 'ms', JSON.stringify(r), 'lag', m.lag.toFixed(3), 'lmw', m.lmw);
  const tests = ['bonjour je fais un test pour voir si ça marche vraiment', "est ce que tu peux lire ce que j'écris sur mon clavier", 'rendez vous demain matin devant la boulangerie', 'mon chien a mangé tout le jambon', 'xk7' .replace('7','') + 'qzb wpmf'];
  const acc = { brut: 0, corrige: 0, son: 0, image: 0, mots: 0 }; let n = 0;
  for (const t of tests) {
    const c = typed(t, C, [17, 25], R, o), truth = c.keys.map(k => k.c).join(''); c.keys = undefined;   // aucune touche transmise
    T = Date.now(); const g = Core.read(c, m, lm);
    if (t !== tests[4]) { n++; for (const k of ['brut', 'corrige', 'son', 'image']) acc[k] += g[k] ? Core.score(g[k], truth).lettres : 0; acc.mots += Core.score(g.corrige, truth).mots; }
    console.log(`   [${Core.fromKeys(truth)}]\n    brut    ${Core.fromKeys(g.brut)}\n    corrigé ${Core.fromKeys(g.corrige)}   (${Date.now() - T} ms, ${g.peaks} bruits)`);
  }
  for (const k in acc) acc[k] = +(acc[k] / n).toFixed(2);
  console.log('   lettres', JSON.stringify(acc));
})();
