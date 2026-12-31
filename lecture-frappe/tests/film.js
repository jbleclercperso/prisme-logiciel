// Fabrique de fausses vidéos de téléphone : photo de mains déplacée à chaque touche + vrais bruits de clavier.
// node tests/film.js <dossier .f32> <hands.jpg> <dossier de sortie>  → cal.webm, test.webm, log.json
const { spawnSync, spawn } = require('child_process'), fs = require('fs'), { clips, typed } = require('./simul.js'), Core = require('../src/core.js');
const [raw, jpg, out] = process.argv.slice(2), P = require('../src/phrases.json'), W = 480, H = 360, SR = 44100, C = clips(raw), R = Core.rng(11), ROW = ['azertyuiop', 'qsdfghjklm', 'wxcvbn'];
const iw = 210, ih = 315, im = spawnSync('ffmpeg', ['-v', 'error', '-i', jpg, '-vf', `scale=${iw}:${ih}`, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], { maxBuffer: 1e8 }).stdout;
function make(texts, range, name, lead, last) {
  const parts = texts.map((t, i) => typed(t, C, last && i === texts.length - 1 ? last : range, R, { wpm: 75, video: false })), n = parts.reduce((s, p) => s + p.x.length + SR, Math.round(lead * SR)), x = new Float32Array(n), keys = []; let o = Math.round(lead * SR);
  for (let i = 0; i < n; i++) x[i] = 0.002 * (R() - 0.5);
  for (const p of parts) { for (let i = 0; i < p.x.length; i++) x[o + i] += p.x[i]; keys.push(p.keys.map(k => ({ t: k.t + o / SR, c: k.c }))); o += p.x.length + SR; }
  fs.writeFileSync(`${out}/${name}.f32`, Buffer.from(x.buffer));
  return new Promise(ok => {
    const f = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', `${W}x${H}`, '-r', '30', '-i', '-', '-f', 'f32le', '-ar', String(SR), '-ac', '1', '-i', `${out}/${name}.f32`, '-c:v', 'libvpx', '-deadline', 'realtime', '-cpu-used', '8', '-b:v', '1500k', '-threads', '2', '-c:a', 'libopus', '-b:a', '128k', `${out}/${name}.webm`], { stdio: ['pipe', 'inherit', 'inherit'] });
    const flat = keys.flat(); let k = 0, i = 0, ox = 0, oy = 0; const N = Math.floor(n / SR * 30);
    (function go() {
      for (; i < N; i++) {
        while (k < flat.length && flat[k].t - 0.02 < i / 30) { const c = flat[k++].c, r = ROW.findIndex(s => s.includes(c)); ox = r < 0 ? 0 : (ROW[r].indexOf(c) - 4.5) * 5; oy = r < 0 ? 18 : r * 7 - 7; }
        const fr = Buffer.alloc(W * H * 3, 128), x0 = Math.round((W - iw) / 2 + ox), y0 = Math.round((H - ih) / 2 + oy);
        for (let y = 0; y < ih; y++) { const Y = y + y0; if (Y >= 0 && Y < H) im.copy(fr, (Y * W + x0) * 3, y * iw * 3, (y + 1) * iw * 3); }
        if (!f.stdin.write(fr)) { i++; f.stdin.once('drain', go); return; }
      }
      f.stdin.end();
    })();
    f.on('close', () => ok({ keys, n: n / SR }));
  });
}
(async () => {
  const [a, b] = await Promise.all([make([...P.slice(0, 14), 'voici mon texte secret, on va voir si tu le trouves'], [0, 17], 'cal', 7.3, [17, 25]), make(['je me filme avec mon téléphone pour voir si ça marche'], [17, 25], 'test', 2)]);
  // Horloge de la page : autre origine et dérive de 60 ppm
  const page = p => ({ keys: p.map(k => ({ t: k.t * (1 + 6e-5) + 1234.5, c: k.c, r: k.c })), end: p[p.length - 1].t * (1 + 6e-5) + 1235.2 }), all = a.keys.map(page);
  fs.writeFileSync(`${out}/log.json`, JSON.stringify({ phrases: all.slice(0, -1), secret: all[all.length - 1] }));
  console.log('calibrage', a.n.toFixed(0), 's ; test', b.n.toFixed(0), 's');
})();
