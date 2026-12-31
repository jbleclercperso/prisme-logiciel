// Calage vidéo / touches : dérive retrouvée, et refus d'une vidéo qui ne correspond pas
const fs = require('fs'), Core = require('../src/core.js'), assert = require('assert'), d = process.argv[2];
const load = n => { const b = fs.readFileSync(`${d}/${n}.f32`); return new Float32Array(b.buffer, b.byteOffset, b.length >> 2); };
(async () => {
  const log = JSON.parse(fs.readFileSync(`${d}/log.json`)).phrases.map(p => p.keys), x = load('cal'); let T = Date.now();
  const m = await Core.sync(x, 44100, log); console.log(m, Date.now() - T, 'ms'); assert(m);
  const err = log.flat().map(k => Math.abs(k.t * m.a + m.b - (k.t - 1234.5) / (1 + 6e-5) - 0.05)); console.log('erreur max', (Math.max(...err) * 1000).toFixed(1), 'ms'); assert(Math.max(...err) < 0.03);
  const R = Core.rng(3); let t = 0; const other = log.map(p => p.map(k => ({ c: k.c, t: t += 0.1 + 0.2 * R() }))), w = await Core.sync(x, 44100, other); console.log('mauvaise vidéo →', w); assert(!w);
  const seg = x.subarray(0, 44100 * 60); const s = await Core.sync(seg, 44100, log); console.log('vidéo tronquée →', s);
})().catch(e => { console.error(e); process.exit(1); });
