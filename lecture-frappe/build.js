// Assemble la page unique : node build.js <dossier des téléchargements> <fichier de sortie>
// Le dossier contient mp/package (npm @mediapipe/tasks-vision), hand_landmarker.task et face_landmarker.task.
const fs = require('fs'), path = require('path'), zlib = require('zlib');
const [dl, out] = process.argv.slice(2), src = f => fs.readFileSync(path.join(__dirname, 'src', f), 'utf8');
const pack = f => zlib.gzipSync(fs.readFileSync(path.join(dl, f)), { level: 9 }).toString('base64');
const blob = (id, f) => `<script type="text/plain" id="${id}">${pack(f)}</script>\n`;
const safe = s => s.replace(/<\/script/gi, '<\\/script');
const data = 'const FR=' + src('francais.json') + ',PHRASES=' + src('phrases.json') + ';';
const vision = 'var Vision=(function(){var exports={},module={exports:exports};' + fs.readFileSync(path.join(dl, 'mp/package/vision_bundle.cjs'), 'utf8').replace(/\/\/# sourceMappingURL.*/, '') + '\nreturn module.exports;})();';
const parts = {
  STYLE: src('style.css'),
  BLOBS: blob('b-loader', 'mp/package/wasm/vision_wasm_internal.js') + blob('b-wasm', 'mp/package/wasm/vision_wasm_internal.wasm') + blob('b-hand', 'hand_landmarker.task') + blob('b-face', 'face_landmarker.task'),
  SCRIPTS: [data, vision, src('core.js'), src('viseur.js'), src('app.js')].map(s => '<script>' + safe(s) + '</script>').join('\n'),
};
const html = src('page.html').replace(/\{\{(\w+)\}\}/g, (_, k) => parts[k]);
fs.writeFileSync(out, html);
console.log(out, (html.length / 1e6).toFixed(1) + ' Mo');
