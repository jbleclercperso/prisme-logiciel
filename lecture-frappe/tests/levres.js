// Lèvres : trajectoires simulées (débit, amplitude et bruit variables d'une répétition à l'autre)
const Core = require('../src/core.js'), assert = require('assert'), R = Core.rng(4), g = () => Math.sqrt(-2 * Math.log(R() + 1e-9)) * Math.cos(6.283 * R());
const V = {}; const D = 42; for (const v of 'aeiouyéèmbpfvrltdnskj ç\'à') V[v] = Float32Array.from({ length: D }, () => 0.05 * g());
const same = { b: 'm', p: 'm', v: 'f', t: 'l', d: 'l', n: 'l', s: 'l' }; for (const k in same) V[k] = V[same[k]];   // sosies labiaux
function say(txt, noise, fps = 30) {
  const speed = 0.09 * (0.75 + 0.5 * R()), amp = 0.8 + 0.4 * R(), at = [...txt].map(() => speed * (0.7 + 0.6 * R())), dur = at.reduce((a, b) => a + b), base = Float32Array.from({ length: D }, () => 0.3 * g()), out = [];
  for (let t = -0.4; t < dur + 0.4; t += 1 / fps) { let u = 0, i = 0; while (i < at.length - 1 && u + at[i] < t) u += at[i++]; const q = t < 0 || t > dur ? null : V[txt[i]] || V[' '], prev = out.length ? out[out.length - 1].z : new Float32Array(D), z = prev.map((p, d) => p + 0.45 * ((q ? q[d] * amp : 0) - p)); out.push({ t, z, f: z.map((x, d) => base[d] + x + noise * g()) }); }
  return out;
}
const L = ['bonjour', 'merci beaucoup', "j'ai faim", 'on se voit demain', 'appelle moi ce soir', 'je ne sais pas'];
for (const [noise, min] of [[0.002, 0.95], [0.006, 0.9], [0.012, 0.6]]) {
  const bank = []; for (let r = 0; r < 4; r++) for (const l of L) { const t = Core.lipTrim(say(l, noise)); assert(t); bank.push({ label: l, seq: Core.lipSeq(t) }); }
  let ok = 0, n = 0; for (let r = 0; r < 15; r++) for (const l of L) { const t = Core.lipTrim(say(l, noise)); n++; if (t && Core.lipRank(Core.lipSeq(t), bank)[0].label === l) ok++; }
  console.log(`bruit ${noise} : contrôle ${(100 * Core.lipLoo(bank)).toFixed(0)} %, test ${(100 * ok / n).toFixed(0)} % (hasard 17 %)`); assert(ok / n >= min);
}
assert.strictEqual(Core.lipTrim(Array.from({ length: 60 }, (_, i) => ({ t: i / 30, f: Float32Array.from({ length: D }, () => 0.001 * g()) }))), null);
