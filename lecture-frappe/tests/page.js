// Essai de la page complète (ouverte en file://) avec caméra et micro factices :
// chaque touche joue un vrai bruit de clavier et déplace la photo de mains ; pour les lèvres, seuls les points suivis bougent.
// node tests/page.js <page.html> <dossier .f32> <hands.jpg> <portrait.jpg> <k|l|f> <dossier captures> [dossier de film.js]
const { chromium } = require('playwright'), fs = require('fs'), { clips } = require('./simul.js');
const [page_, raw, handsJ, faceJ, mode, shots, film] = process.argv.slice(2);
const KEY = { ' ': '1', 'é': '2', 'è': '7', 'ç': '9', 'à': '0', "'": '4', ',': '5', '^': '3', 'ù': '8' };
(async () => {
  const b = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] }), p = await b.newPage({ viewport: { width: 1200, height: 760 } });
  const errs = []; p.on('pageerror', e => errs.push('page: ' + e.message)); p.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 200)); });
  const C = mode === 'k' ? clips(raw) : {}, enc = {}; for (const k in C) enc[k] = C[k].map(x => Buffer.from(x.buffer.slice(x.byteOffset, x.byteOffset + x.byteLength)).toString('base64'));
  await p.addInitScript(({ enc, KEY, img, mode }) => {
    window.__w = 0; window.__test = false; window.__mouth = 0;
    navigator.mediaDevices.enumerateDevices = async () => [{ kind: 'videoinput', deviceId: 'v', label: 'Caméra factice' }, { kind: 'audioinput', deviceId: 'a', label: 'Micro factice' }];
    navigator.mediaDevices.getUserMedia = async () => {
      const im = new Image(); im.src = img; await im.decode(); const c = document.createElement('canvas'); c.width = 640; c.height = 480; const g = c.getContext('2d'); let ox = 0, oy = 0;
      setInterval(() => {
        g.fillStyle = '#888'; g.fillRect(0, 0, 640, 480); const s = Math.min(600 / im.width, 440 / im.height), w = im.width * s, h = im.height * s, x = (640 - w) / 2 + ox + Math.random(), y = (480 - h) / 2 + oy + Math.random();
        g.drawImage(im, x, y, w, h);
      }, 33);
      const a = new AudioContext(), d = a.createMediaStreamDestination(), dec = {};
      for (const k in enc) dec[k] = enc[k].map(s => { const u = Uint8Array.from(atob(s), q => q.charCodeAt(0)), f = new Float32Array(u.buffer), q = a.createBuffer(1, f.length, 44100); q.copyToChannel(f, 0); return q; });
      const n = a.createBuffer(1, 44100 * 2, 44100), nd = n.getChannelData(0); for (let i = 0; i < nd.length; i++) nd[i] = (Math.random() - 0.5) * 0.001; const ns = a.createBufferSource(); ns.buffer = n; ns.loop = true; ns.connect(d); ns.start();
      const row = ['azertyuiop', 'qsdfghjklm', 'wxcvbn'];
      addEventListener('keydown', e => {
        let k = e.key.toLowerCase(); if ('êâîôû'.includes(k)) k = k.normalize('NFD')[0]; const L = dec[KEY[k] || k]; if (!L) return;
        const r = window.__test ? 17 + Math.floor(Math.random() * 8) : Math.floor(Math.random() * 17), q = a.createBufferSource(); q.buffer = L[r]; q.connect(d); q.start(a.currentTime + 0.01);
        const i = row.findIndex(s => s.includes(k)); ox = i < 0 ? 0 : (row[i].indexOf(k) - 4.5) * 5; oy = i < 0 ? 24 : i * 8 - 8;
      }, true);
      return new MediaStream([...c.captureStream(30).getVideoTracks(), ...d.stream.getAudioTracks()]);
    };
  }, { enc, KEY, mode, img: 'data:image/jpeg;base64,' + fs.readFileSync(mode === 'k' ? handsJ : faceJ).toString('base64') });
  await p.goto('file://' + page_); await p.screenshot({ path: `${shots}/${mode}0.png` });
  if (mode === 'l') await p.click('#tab-l');
  let T = Date.now();
  if (mode === 'f') {
    const log = JSON.parse(fs.readFileSync(film + '/log.json'));
    await p.evaluate(log => new Promise(ok => { const r = indexedDB.open('lecture-frappe', 1); r.onupgradeneeded = () => r.result.createObjectStore('m'); r.onsuccess = () => { const t = r.result.transaction('m', 'readwrite'); t.objectStore('m').put(log, 'film3'); t.oncomplete = ok; }; }), log);
    await p.reload(); await p.waitForSelector('#late'); await p.screenshot({ path: `${shots}/f0.png` });
    // mauvaise vidéo d'abord : doit être refusée proprement
    await p.click('#late'); await p.setInputFiles('#file', film + '/test.webm'); await p.waitForSelector('.err', { timeout: 60000 }); console.log('f mauvaise vidéo :', await p.textContent('.err'));
    T = Date.now(); await p.setInputFiles('#file', film + '/cal.webm'); await p.waitForTimeout(5000); await p.screenshot({ path: `${shots}/f1.png` });
    await p.waitForSelector('table, .err', { timeout: 600000 }); console.log('f import + apprentissage', Date.now() - T, 'ms\n' + await p.innerText('#work'));
    await p.click('#sec'); await p.waitForSelector('.main', { timeout: 60000 }); console.log('--- secret\n' + await p.innerText('#work')); await p.screenshot({ path: `${shots}/f4.png` });
    await p.click('#go'); await p.fill('#vrai', 'Je me filme avec mon téléphone pour voir si ça marche'); await p.screenshot({ path: `${shots}/f2.png` });
    await p.setInputFiles('#file', film + '/test.webm'); await p.waitForSelector('.main', { timeout: 90000 }); console.log('--- autre vidéo\n' + await p.innerText('#work')); await p.screenshot({ path: `${shots}/f3.png` });
    console.log('f erreurs', JSON.stringify([...new Set(errs)].slice(0, 6))); return b.close();
  }
  if (mode === 'l') await p.evaluate(() => { const o = Vision.FaceLandmarker.createFromOptions.bind(Vision.FaceLandmarker); Vision.FaceLandmarker.createFromOptions = async (...a) => { const f = await o(...a), d = f.detectForVideo.bind(f); f.detectForVideo = (...q) => { const r = d(...q); for (const L of r.faceLandmarks) for (const i of [14, 17, 84, 314, 178, 402, 152]) L[i] = { ...L[i], y: L[i].y + 0.012 * window.__mouth }; return r; }; return f; }; });
  await p.click('#start'); await p.waitForFunction(() => document.getElementById('start').hidden || /Impossible/.test(document.getElementById('work').textContent), null, { timeout: 60000 });
  console.log(mode, 'démarrage', Date.now() - T, 'ms'); await p.waitForTimeout(2500);
  const status = async () => console.log(mode, await p.textContent('.stat')); await status(); await p.screenshot({ path: `${shots}/${mode}1.png` });
  if (mode === 'k') {
    const type = async s => { for (const ch of s) { await p.evaluate(c => document.dispatchEvent(new KeyboardEvent('keydown', { key: c, code: 'K' + c, bubbles: true, cancelable: true })), ch); await p.waitForTimeout(60 + Math.random() * 60); } };
    await p.click('#cal'); await p.waitForTimeout(500);
    for (let i = 0; i < 12; i++) { const s = await p.textContent('.big'); await type(s); if (i === 3) await p.screenshot({ path: `${shots}/k2.png` }); await p.waitForTimeout(150); await p.keyboard.press('Enter'); await p.waitForTimeout(1100); }
    await status(); T = Date.now(); await p.click('#enough'); await p.waitForSelector('table, .err', { timeout: 200000 }); console.log('k apprentissage', Date.now() - T, 'ms'); console.log(await p.innerText('#work')); await p.screenshot({ path: `${shots}/k3.png` });
    await p.evaluate(() => { window.__test = true; }); await p.click('#go'); await p.click('#go'); await p.waitForSelector('#stop'); await p.waitForTimeout(300);
    await type('je fais un test pour voir si ça marche'); await p.waitForTimeout(1000); await p.click('#stop'); await p.waitForSelector('.main', { timeout: 40000 });
    console.log(await p.innerText('#work')); await p.screenshot({ path: `${shots}/k4.png` });
  } else {
    await p.fill('#ls', 'un\ndeux\ntrois'); await p.click('#go');
    const say = async w => { await p.keyboard.down('Space'); await p.waitForTimeout(150); const n = { un: 1, deux: 2, trois: 3 }[w]; await p.evaluate(async n => { const t = performance.now(); while (performance.now() - t < 1800) { const u = (performance.now() - t) / 1800; window.__mouth = Math.sin(Math.PI * n * u) ** 2 * (0.8 + 0.2 * Math.random()); await new Promise(r => setTimeout(r, 20)); } window.__mouth = 0; }, n); await p.waitForTimeout(150); await p.keyboard.up('Space'); await p.waitForTimeout(400); };
    for (let i = 0; i < 20 && await p.$('.bar'); i++) { await say(await p.textContent('.big')); if (i === 3) await p.screenshot({ path: `${shots}/l2.png` }); }
    console.log((await p.innerText('#work')).slice(0, 300));
    let ok = 0; for (const w of ['deux', 'un', 'trois', 'trois', 'un', 'deux']) { await say(w); const g = await p.textContent('#res .big').catch(() => '?'); ok += g === w; } console.log('l test', ok, '/ 6'); await p.screenshot({ path: `${shots}/l3.png` });
  }
  console.log(mode, 'erreurs', JSON.stringify([...new Set(errs)].slice(0, 6))); await b.close();
})().catch(e => { console.error(mode, e.message.slice(0, 600)); process.exit(1); });
