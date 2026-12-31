(() => {
'use strict';
const $ = id => document.getElementById(id), now = () => performance.now() / 1000, wait = ms => new Promise(r => setTimeout(r, ms));
// Rend la main sans être ralenti quand la fenêtre passe en arrière-plan
const breathe = () => new Promise(r => { const c = new MessageChannel(); c.port1.onmessage = r; c.port2.postMessage(0); });
const pct = v => v == null ? '–' : Math.round(Math.max(0, v) * 100) + ' %';
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const work = $('work'), video = $('video'), over = $('over');
let lm = null, tab = 'k', stream = null, ctx = null, mains = null, visage = null, files = null, model = null, onKey = null, onKeyUp = null;
let live = false, film = null, paused = false, busy = false, turn = 0;   // turn : change à chaque retour à l'accueil, pour ignorer les suites d'une étape abandonnée

// Pendant une étape (recopie, écoute, import, apprentissage), caméra, micro et onglets sont figés
function lock(v) { busy = v; for (const id of ['start', 's-cam', 's-mic', 'tab-k', 'tab-l']) $(id).disabled = v; }
function screen(html, on = {}) { work.innerHTML = html; for (const id in on) if ($(id)) $(id).onclick = on[id]; }
const warn = m => m ? `<p class="err box">${esc(m)}</p>` : '';
const home = msg => { turn++; onKey = onKeyUp = null; lock(false); return tab === 'k' ? kHome(msg) : lHome(msg); };

// ---------- Fichiers embarqués ----------
async function unpack(id) {
  const s = atob($(id).textContent), b = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
  $(id).remove();
  return new Uint8Array(await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}
async function fileset() {
  if (!files) files = { wasmLoaderPath: URL.createObjectURL(new Blob([await unpack('b-loader')], { type: 'text/javascript' })), wasmBinaryPath: URL.createObjectURL(new Blob([await unpack('b-wasm')], { type: 'application/wasm' })) };
  return files;
}
const bufs = {};
// Sans vraie carte graphique, le processeur est plus rapide que l'émulation
function slowGpu() {
  const g = document.createElement('canvas').getContext('webgl2'); if (!g) return true;
  const x = g.getExtension('WEBGL_debug_renderer_info'), n = x ? g.getParameter(x.UNMASKED_RENDERER_WEBGL) : '';
  return /swiftshader|basic render|llvmpipe|software/i.test(n);
}
async function landmarker(Kind, id, opts) {
  bufs[id] = bufs[id] || await unpack(id);
  const fs = await fileset(); let err;
  for (const delegate of slowGpu() ? ['CPU', 'GPU'] : ['GPU', 'CPU']) {
    try { return await Kind.createFromOptions(fs, { baseOptions: { modelAssetBuffer: bufs[id].slice(), delegate }, runningMode: 'VIDEO', ...opts }); } catch (e) { err = e; }
  }
  throw err;
}

// ---------- Micro ----------
const audio = { blocks: [], sr: 48000, off: [], level: 0, floor: 1 };
const WORKLET = `class R extends AudioWorkletProcessor{constructor(){super();this.b=new Float32Array(2048);this.n=0}process(i){const c=i[0]&&i[0][0];for(let k=0;k<128;k++){this.b[this.n++]=c?c[k]:0;if(this.n===2048){this.port.postMessage({t:(currentFrame+k+1)/sampleRate,b:this.b.slice()});this.n=0}}return true}}registerProcessor('rec',R)`;
function block({ data: { t, b } }) {
  audio.off.push(now() - t); if (audio.off.length > 240) audio.off.shift();
  audio.blocks.push({ t: t - b.length / audio.sr, b });
  while (audio.blocks.length && t - audio.blocks[0].t > 200) audio.blocks.shift();
  let p = 0; for (const v of b) p += v * v; p = Math.sqrt(p / b.length);
  audio.level = Math.max(p, audio.level * 0.8); audio.floor = p < audio.floor ? p : audio.floor * 1.002 + 1e-7;
}
async function listen(source) {
  try {                                // adresse data: car un blob est refusé quand la page est ouverte par double-clic
    await ctx.audioWorklet.addModule('data:text/javascript;base64,' + btoa(WORKLET));
    const node = new AudioWorkletNode(ctx, 'rec', { numberOfOutputs: 0 }); node.port.onmessage = block; source.connect(node);
  } catch (e) {
    const node = ctx.createScriptProcessor(2048, 1, 1), mute = ctx.createGain(); let n = 0; mute.gain.value = 0;
    node.onaudioprocess = ev => { n += 2048; block({ data: { t: n / ctx.sampleRate, b: ev.inputBuffer.getChannelData(0).slice() } }); };
    source.connect(node); node.connect(mute); mute.connect(ctx.destination); listen.keep = node;
  }
}
// Son entre deux instants de l'horloge de la page
function cut(a, b) {
  const off = Math.min(...audio.off), A = a - off, B = b - off, sr = audio.sr, x = new Float32Array(Math.max(0, Math.round((B - A) * sr)));
  for (const k of audio.blocks) { const s = Math.round((k.t - A) * sr); for (let i = Math.max(0, -s); i < k.b.length && s + i < x.length; i++) x[s + i] = k.b[i]; }
  return x;
}

// ---------- Caméra ----------
let handFrames = [], faceFrames = [], fps = 0, lastT = 0, stamp = 0, loop = 0;
const LIP = [61, 291, 0, 17, 13, 14, 37, 267, 84, 314, 81, 311, 178, 402, 152], SHAPES = ['jawOpen', 'mouthClose', 'mouthFunnel', 'mouthPucker', 'mouthRollLower', 'mouthRollUpper', 'mouthStretchLeft', 'mouthStretchRight', 'mouthPressLeft', 'mouthPressRight', 'mouthLowerDownLeft', 'mouthUpperUpLeft'];
function lipVec(p, shapes) {
  const w = video.videoWidth, h = video.videoHeight, X = i => [p[i].x * w, p[i].y * h], a = X(33), b = X(263);
  const dx = b[0] - a[0], dy = b[1] - a[1], s = Math.hypot(dx, dy) || 1, c = dx / s, n = dy / s, u = X(61), v = X(291), mx = (u[0] + v[0]) / 2, my = (u[1] + v[1]) / 2;
  const f = []; for (const i of LIP) { const q = X(i), x = (q[0] - mx) / s, y = (q[1] - my) / s; f.push(x * c + y * n, y * c - x * n); }
  const m = {}; for (const k of shapes) m[k.categoryName] = k.score;
  for (const k of SHAPES) f.push((m[k] || 0) * 0.15);
  return Float32Array.from(f);
}
function frame(id, t, meta) {
  if (id !== loop || !(live || film)) return;
  next(id);
  if (paused || video.readyState < 2 || !video.videoWidth) return;
  const T = film ? (meta ? meta.mediaTime : video.currentTime) : ((meta && meta.captureTime) || t) / 1000; if (T <= lastT) return;
  const dt = T - lastT, W = video.videoWidth, H = video.videoHeight; fps = fps * 0.9 + 0.1 / Math.max(0.005, dt); lastT = T; stamp += Math.max(2, Math.min(1000, Math.round(dt * 1000)));
  if (over.width !== W || over.height !== H) { over.width = W; over.height = H; } const g = over.getContext('2d'); g.clearRect(0, 0, W, H); g.fillStyle = '#5cc2a5';
  const dot = (x, y) => { g.beginPath(); g.arc(x * W, y * H, W / 160, 0, 7); g.fill(); };
  try {
    if (tab === 'k' && mains) {
      const h = mains.detect(video, W, H, stamp), n = (h[0] ? 1 : 0) + (h[1] ? 1 : 0);
      handFrames.push({ t: T, h }); if (!film) while (T - handFrames[0].t > 200) handFrames.shift();
      for (const q of h) if (q) for (const i of [4, 8, 12, 16, 20]) dot(q[i * 3], q[i * 3 + 1]);
      light('img', n === 2 ? 'ok' : n ? 'warn' : 'bad', `Image : ${n === 2 ? '2 mains vues' : n ? '1 seule main vue' : 'aucune main visible'} · ${Math.round(fps)} i/s`);
    } else if (tab === 'l' && visage) {
      const r = visage.look(video, W, H, stamp, null);
      if (r) { faceFrames.push({ t: T, f: lipVec(r.P, (r.r.faceBlendshapes[0] || { categories: [] }).categories) }); if (!film) while (T - faceFrames[0].t > 30) faceFrames.shift(); for (const i of LIP) dot(r.P[i].x, r.P[i].y); }
      light('img', r ? 'ok' : 'bad', `Image : ${r ? 'bouche suivie' : 'visage non trouvé'} · ${Math.round(fps)} i/s`);
    }
  } catch (e) { light('img', 'bad', 'Image : ' + e.message); }
}
function next(id) { if (video.requestVideoFrameCallback) video.requestVideoFrameCallback((t, m) => frame(id, t, m)); else requestAnimationFrame(t => frame(id, t)); }
function roll() { lastT = -1; handFrames = []; faceFrames = []; if (mains) mains.reset(); if (visage) visage.reset(); next(++loop); }
function light(k, c, t) { $('d-' + k).className = c; $('t-' + k).textContent = t; }
setInterval(() => {
  if (!live || film) return;
  const db = 20 * Math.log10(audio.level + 1e-6); $('vu').style.width = Math.max(0, Math.min(100, (db + 70) * 1.7)) + '%';
  const quiet = !audio.blocks.length || audio.level < 1e-5, loud = audio.floor > 0.02;
  light('son', quiet ? 'bad' : loud ? 'warn' : 'ok', quiet ? 'Son : rien reçu' : loud ? 'Son : pièce bruyante' : 'Son : ok');
}, 200);

async function open() {
  if (busy) return;
  const btn = $('start'); lock(true); btn.hidden = false; btn.textContent = 'Chargement…'; let msg = '';
  const cam = $('s-cam').value, mic = $('s-mic').value;
  if (stream) stream.getTracks().forEach(t => { t.onended = null; t.stop(); });
  stream = null; live = false; loop++;
  try {
    const s = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 60 }, ...(cam && { deviceId: { exact: cam } }) },
      // Les traitements « appel vidéo » effacent justement le bruit des touches
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, ...(mic && { deviceId: { exact: mic } }) } });
    stream = s; video.srcObject = s; await video.play();
    if (ctx) await ctx.close();
    ctx = new AudioContext(); await ctx.resume(); audio.sr = ctx.sampleRate; audio.blocks = []; audio.off = []; audio.floor = 1;
    await listen(ctx.createMediaStreamSource(s));
    const list = await navigator.mediaDevices.enumerateDevices(), used = k => { const t = s.getTracks().find(t => t.kind === k); return t ? t.getSettings().deviceId : ''; };
    const put = (el, kind, k) => { el.innerHTML = list.filter(d => d.kind === kind).map((d, i) => `<option value="${esc(d.deviceId)}">${esc(d.label || (k === 'video' ? 'Caméra ' : 'Micro ') + (i + 1))}</option>`).join(''); el.value = used(k); };
    put($('s-cam'), 'videoinput', 'video'); put($('s-mic'), 'audioinput', 'audio');
    await engine();
    for (const t of s.getTracks()) t.onended = () => { if (stream !== s) return; live = false; stream = null; loop++; btn.hidden = false; btn.textContent = 'Réactiver'; light('img', 'bad', 'Image : coupée'); light('son', 'bad', 'Son : coupé'); if (!film && !paused) home('La caméra ou le micro s\'est débranché.'); };
    live = true; roll(); btn.hidden = true;
  } catch (e) {
    if (stream) stream.getTracks().forEach(t => t.stop()); stream = null; video.srcObject = null; btn.textContent = 'Réessayer';
    msg = ({ NotAllowedError: 'Accès refusé : autorise la caméra et le micro (icône à gauche de l\'adresse).', NotFoundError: 'Aucune caméra ou aucun micro trouvé sur ce PC. Tu peux quand même passer par ton téléphone.', NotReadableError: 'Caméra ou micro déjà utilisé par un autre logiciel. Ferme-le, puis réessaie.', OverconstrainedError: 'Cet appareil n\'est plus branché.' }[e.name] || e.message);
    if (e.name === 'OverconstrainedError') $('s-cam').innerHTML = $('s-mic').innerHTML = '';
  }
  home(msg);
}
const hands = () => landmarker(Vision.HandLandmarker, 'b-hand', { numHands: 1, minHandDetectionConfidence: 0.2, minHandPresenceConfidence: 0.3, minTrackingConfidence: 0.3 });
async function engine() {
  if (tab === 'k' && !mains) mains = new Viseur.Mains(await hands(), await hands());
  if (tab === 'l' && !visage) visage = new Viseur.Cible(await landmarker(Vision.FaceLandmarker, 'b-face', { numFaces: 1, outputFaceBlendshapes: true }), 'faceLandmarks', 2);
}

// ---------- Import d'une vidéo ----------
// Son décodé d'un bloc ; images suivies pendant une lecture accélérée si le PC suit, ralentie sinon
let cancel = null;
const BAD = 'Image illisible par ce navigateur. Convertis la vidéo en MP4 (H.264) puis réimporte-la : rien n\'est à recommencer.';
async function importVideo(file, sound, progress) {
  if (file.size > 1.9e9) throw new Error('Vidéo trop lourde (2 Go au plus). Réduis-la en 720p puis réimporte-la : rien n\'est à recommencer.');
  await engine();
  let x = null, stop = null; const sr = 44100, stopped = new Promise((_, ko) => { stop = () => ko(new Error('Import annulé.')); }); stopped.catch(() => {}); cancel = stop;
  if (sound) {
    let b; try { b = await new OfflineAudioContext(1, 1, sr).decodeAudioData(await file.arrayBuffer()); } catch (e) { throw new Error('Son illisible ou absent de cette vidéo. Essaie un fichier MP4 avec le son.'); }
    x = b.getChannelData(0).slice(); const n = b.numberOfChannels; if (n > 1) { const y = b.getChannelData(1); for (let i = 0; i < x.length; i++) x[i] = (x[i] + y[i]) / 2; }
  }
  const url = URL.createObjectURL(file), sleep = () => { if (document.hidden) video.pause(); else video.play().catch(() => {}); };
  film = { url }; $('start').hidden = true; let guard = null;
  try {
    video.srcObject = null; video.src = url; video.muted = true;
    await Promise.race([stopped, new Promise((ok, ko) => { video.onloadeddata = ok; video.onerror = () => ko(new Error(BAD)); setTimeout(() => ko(new Error('La vidéo ne se charge pas.')), 30000); })]);
    if (!video.videoWidth) throw new Error(BAD);
    while (document.hidden) await Promise.race([stopped, wait(300)]);
    roll(); document.addEventListener('visibilitychange', sleep);
    let mark = 0, seen = 0, still = 0, was = -1, count = 0; const T0 = now(), tick = () => { count++; if (film) video.requestVideoFrameCallback && video.requestVideoFrameCallback(tick); }; if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(tick);
    await Promise.race([stopped, new Promise((ok, ko) => {
      video.onended = ok; video.onerror = () => ko(new Error('Lecture de la vidéo interrompue.'));
      guard = setInterval(() => {
        const t = video.currentTime, f = t / (video.duration || 1); progress(f, f > 0.03 ? (now() - T0) / f * (1 - f) : null);
        if (t - mark > 1.5 || t < mark) {   // vise au moins 22 images suivies par seconde de vidéo
          const d = (count - seen) / Math.max(0.1, t - mark); video.playbackRate = Math.max(0.25, Math.min(2.5, video.playbackRate * (d < 22 ? 0.8 : d > 23.5 ? 1.15 : 1))); mark = t; seen = count;
        }
        still = !document.hidden && t === was ? still + 1 : 0; was = t; if (still > 60) ko(new Error('Lecture de la vidéo bloquée.'));
      }, 250);
      video.play().catch(ko);
    })]);
    await wait(200);
    return { x, sr, hands: handFrames, face: faceFrames, dur: video.duration };
  } finally {
    cancel = null; clearInterval(guard); document.removeEventListener('visibilitychange', sleep); video.onended = video.onerror = video.onloadeddata = null;
    film = null; loop++; video.pause(); video.playbackRate = 1; video.removeAttribute('src'); video.load(); URL.revokeObjectURL(url); over.width = over.width;
    $('start').hidden = live; if (live) { video.srcObject = stream; await video.play().catch(() => {}); roll(); } else light('img', '', 'Image : en attente');
  }
}
const left = s => s == null ? '' : s < 60 ? 'Encore moins d\'une minute' : `Encore ${Math.round(s / 60)} min environ`;
// Écran d'import commun : barre, temps restant, annulation ; « then » reçoit la vidéo analysée
async function importScreen(file, sound, back, then) {
  lock(true); onKey = onKeyUp = null;
  screen(`<h2>Analyse de la vidéo</h2><p id="what">Lecture du fichier…</p>${bar}<p class="dim">Garde cette fenêtre visible, sinon l'analyse se met en pause.</p><div class="row"><button id="no">Annuler</button></div>`, { no: () => cancel && cancel() });
  try { const v = await importVideo(file, sound, (f, s) => { fill(f); if ($('what')) $('what').textContent = left(s) || 'Suivi en cours…'; }); if ($('no')) $('no').remove(); await then(v); lock(false); }
  catch (e) { lock(false); back(e.message); }
}
$('start').onclick = open; $('s-cam').onchange = $('s-mic').onchange = () => { if (live) open(); };
for (const k of ['k', 'l']) $('tab-' + k).onclick = async () => {
  if (tab === k || busy) return; tab = k; onKey = onKeyUp = null; for (const q of ['k', 'l']) $('tab-' + q).className = q === k ? 'on' : '';
  $('tip').textContent = k === 'k' ? 'Clavier et doigts bien visibles. Ne bouge plus rien une fois le calibrage commencé.' : 'Visage de face, bien éclairé, bouche dégagée.';
  over.width = over.width; let msg = '';
  if (live) { lock(true); screen('<p class="dim">Chargement…</p>'); await wait(30); try { await engine(); roll(); } catch (e) { msg = e.message; } }
  home(msg);
};

// ---------- Touches ----------
// Sert à l'apprentissage et à la note finale ; jamais transmis à la lecture.
let codes = {};
// { c : touche physique, sous son caractère sans Maj ; r : caractère réellement tapé }
function charOf(e) {
  if (e.ctrlKey && !e.altKey || e.metaKey) return null;
  if (e.key === 'Dead') return { c: '^', r: '^' };
  if (e.key.length !== 1) return null;
  let c = e.key.toLowerCase(), r = e.key; if ('âêîôûäëïöü'.includes(c)) { c = c.normalize('NFD')[0]; r = c; }
  if (!e.shiftKey && !e.altKey && !e.getModifierState('CapsLock')) codes[e.code] = c; else if (!/[a-zà-ÿ]/.test(c) || c === 'à' || c === 'ç' || c === 'è' || c === 'é') c = codes[e.code] || c;
  if (c === ';') c = '.'; if (c === '?') c = ',';
  return { c, r };
}
const plain = s => Core.toKeys(s.trim().replace(/\s+/g, ' ')).replace(/;/g, '.').replace(/\?/g, ',');
addEventListener('keydown', e => { if (onKey && !(e.ctrlKey && !e.altKey) && !/^F\d/.test(e.key)) { e.preventDefault(); if (!e.repeat) onKey(e, e.timeStamp / 1000); } });
addEventListener('keyup', e => { if (onKeyUp) onKeyUp(e, e.timeStamp / 1000); });

// ---------- Mémoire du dernier calibrage ----------
const db = () => new Promise((ok, ko) => { const r = indexedDB.open('lecture-frappe', 1); r.onupgradeneeded = () => r.result.createObjectStore('m'); r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error); });
const put = async (k, v) => { try { (await db()).transaction('m', 'readwrite').objectStore('m').put(v, k); } catch (e) {} };
const get = async k => { try { const d = await db(); return await new Promise(ok => { const r = d.transaction('m').objectStore('m').get(k); r.onsuccess = () => ok(r.result); r.onerror = () => ok(null); }); } catch (e) { return null; } };

// ---------- Clavier ----------
const bar = '<div class="bar"><b id="pb"></b></div>', fill = f => { if ($('pb')) $('pb').style.width = Math.round(Math.max(0, Math.min(1, f)) * 100) + '%'; };
const french = () => lm = lm || Core.buildLM(FR.mots, FR.paires);
async function kHome(msg) {
  const old = model || await get('clavier3'), log = await get('film3'); if (tab !== 'k' || busy) return;
  const late = log && log.phrases.length >= 8;
  screen(`${warn(msg)}<h2>1. Calibrage</h2><p>L'outil apprend tes gestes et le bruit de ton clavier : ${PHRASES.length} phrases à recopier, 8 à 12 minutes. Les fautes ne gênent pas.</p>
    <div class="two"><div><h3>Avec la caméra du PC</h3><p class="dim">Le plus simple. Une webcam qui ne voit que ton visage marche aussi, mais au son uniquement.</p><button class="go" id="cal" ${live ? '' : 'disabled'}>Calibrer en direct</button>${live ? '' : '<p class="dim">Active d\'abord la caméra.</p>'}</div>
    <div><h3>Avec ton téléphone</h3><p class="dim">Il filme tes mains, tu importes la vidéo ensuite. Meilleur pour lire les doigts.</p><button id="film">Calibrer avec une vidéo</button>${late ? '<p><button id="late">Importer la vidéo déjà filmée</button></p>' : ''}</div></div>
    ${old ? `<div class="row"><button id="old">Reprendre le dernier calibrage (${old.film ? 'vidéo' : 'direct'})</button></div>` : ''}
    <p class="dim">Pièce calme, bonne lumière. Clavier et caméra ne doivent plus bouger ensuite.</p>`,
  { cal: calibrate, film: filmStart, late: () => filmImport(), old: () => { model = old; codes = { ...old.codes }; kTest(); } });
}
// Fait recopier les phrases ; « each » reçoit chaque phrase validée et peut rendre un avertissement à afficher
function copy(each, finish) {
  let i = 0; lock(true); document.activeElement.blur(); const mine = ++turn;
  const show = note => {
    let keys = [], text = ''; const t0 = now() + 0.35;
    screen(`<h2>Recopie cette phrase</h2><p class="dim">${i + 1} / ${PHRASES.length} · Entrée pour passer à la suivante</p><div class="bar"><b style="width:${i / PHRASES.length * 100}%"></b></div>${warn(note)}
      <div class="big">${esc(PHRASES[i])}</div><div class="typed" id="ty"></div><div class="row">${i >= 12 ? '<button id="enough">Arrêter là (moins précis)</button>' : ''}<button id="quit">Abandonner</button></div>`,
    { enough: () => { onKey = null; finish(); }, quit: () => home() });
    onKey = async (e, t) => {
      if (e.key === 'Enter') {
        if (keys.length < 5) return;
        onKey = null; let n; try { n = await each(keys, Math.max(t0, keys[0].t - 0.5), t - 0.03); } catch (err) { return mine === turn ? home(err.message) : null; }
        if (mine !== turn) return;
        if (++i < PHRASES.length) show(n); else finish();
        return;
      }
      const c = charOf(e); if (c) { keys.push({ t, c: c.c }); text += c.r; } else if (e.key === 'Backspace') text = text.slice(0, -1);
      $('ty').textContent = Core.fromKeys(text);
    };
  };
  show();
}
async function learn(chunks, viaFilm, secret) {
  lock(true); onKey = null; screen(`<h2>Apprentissage</h2><p>Une à trois minutes selon le PC.</p>${bar}`); await wait(50); paused = true;
  let msg = ''; try { const m = await Core.train(chunks, french(), async f => { fill(f); await breathe(); }); m.film = viaFilm; m.codes = { ...codes }; model = m; put('clavier3', m); } catch (e) { msg = e.message; }
  paused = false; lock(false); if (msg) return home(msg); report(secret);
}
function calibrate() {
  const chunks = [];
  copy(async (keys, a, end) => {
    await wait(450);                                     // laisse arriver les derniers blocs de son
    const c = Core.prepare({ x: cut(a, end + 0.12), sr: audio.sr, t0: a, frames: handFrames.filter(f => f.t > a - 0.3 && f.t < end + 0.4), keys });
    let top = 0; for (const v of c.nov) if (v > top) top = v;
    if (top < 0.3) throw new Error('Le micro n\'entend rien. Vérifie qu\'il n\'est pas coupé, ou choisis-en un autre dans la liste, puis recommence.');
    chunks.push(c); const seen = c.frames.filter(f => f.h[0] || f.h[1]).length / Math.max(1, c.frames.length);
    return chunks.length < 4 && seen < 0.5 ? 'Tes mains ne sont pas dans l\'image : seul le son servira. Pour utiliser l\'image, abandonne et recadre la caméra.' : '';
  }, () => learn(chunks, false));
}
function filmStart() {
  screen(`<h2>Calibrage filmé</h2><ol><li>iPhone : avant de filmer, Réglages, Appareil photo, Formats, « Le plus compatible ».</li><li>Choisis 720p ou 1080p, 30 images par seconde.</li><li>Cale le téléphone devant toi, de face ou de trois quarts, à moins d'un mètre, un peu en hauteur. Tes doigts doivent rester visibles. Sur un portable, place-le sur le côté pour que l'écran ne les cache pas.</li><li>Lance l'enregistrement, puis recopie les phrases ici, sans jamais couper la vidéo.</li></ol>
    <div class="row"><button class="go" id="go">Le téléphone filme, commencer</button><button id="re">Retour</button></div>`,
  { re: () => home(), go: () => { const log = { phrases: [], secret: null }; copy(async (keys, a, end) => { log.phrases.push({ keys, end }); await put('film3', log); }, () => filmSecret(log)); } });
}
// Dernière prise de la même vidéo : le test, sans que personne ne touche au téléphone
function filmSecret(log) {
  let keys = []; lock(true); document.activeElement.blur();
  screen(`<h2>Ne touche pas au téléphone</h2><p>Il filme toujours. Tape maintenant ton texte secret, une ou deux phrases. Rien ne s'affiche, c'est voulu.</p><p class="dim">Ces touches ne servent qu'à te noter. Entrée pour finir.</p><div class="row"><button id="skip">Passer cette étape</button></div>`, { skip: () => filmImport() });
  onKey = async (e, t) => {
    if (e.key === 'Enter') { if (keys.length < 5) return; onKey = null; log.secret = { keys, end: t - 0.08 }; await put('film3', log); return filmImport(); }
    const c = charOf(e); if (c) keys.push({ t, ...c });
  };
}
const chooser = '<input type="file" id="file" accept="video/*,.mov,.mp4,.webm,.mkv">';
async function filmImport(msg) {
  onKey = null; lock(false); const log = await get('film3'); if (!log) return home();
  screen(`${warn(msg)}<h2>Importe la vidéo du calibrage</h2><p>Arrête l'enregistrement et passe la vidéo sur ce PC. ${log.phrases.length} phrases relevées${log.secret ? ', plus ton texte secret' : ''} : elles sont gardées, tu peux fermer la page et revenir.</p>${chooser}<p class="dim">Une vidéo passée par une messagerie perd en qualité : préfère un câble ou un partage de fichier.</p><div class="row"><button id="re">Retour</button></div>`, { re: () => home() });
  $('file').onchange = e => { const f = e.target.files[0]; if (f) importScreen(f, true, filmImport, async v => {
    $('what').textContent = 'Calage du son sur tes touches…'; fill(0);
    const m = await Core.sync(v.x, v.sr, log.phrases.map(p => p.keys), async q => { fill(q); await breathe(); });
    if (!m) throw new Error('Le bruit des touches ne correspond pas aux phrases recopiées. Vérifie que c\'est la bonne vidéo, entière, avec le son.');
    const at = t => t * m.a + m.b, D = v.x.length / v.sr, take = (a, z) => ({ x: v.x.subarray(Math.round(a * v.sr), Math.round(z * v.sr)), sr: v.sr, t0: a, frames: v.hands.filter(q => q.t > a - 0.3 && q.t < z + 0.3) }), chunks = [];
    for (const p of log.phrases) {
      const keys = p.keys.map(k => ({ t: at(k.t), c: k.c })), a = Math.max(0, keys[0].t - 0.4), z = keys[keys.length - 1].t + 0.35; if (keys[0].t < 0.2 || z > D) continue;
      chunks.push(Core.prepare({ ...take(a, z), keys })); await breathe();
    }
    if (chunks.length < 8) throw new Error('La vidéo ne couvre pas assez de phrases.');
    let secret = null; if (log.secret) { const a = at(log.phrases[log.phrases.length - 1].end) + 0.4, z = Math.min(D, at(log.secret.end)); if (z - a > 2) secret = { chunk: take(a, z), keys: log.secret.keys }; }
    await learn(chunks, true, secret);
  }); };
}
function report(secret) {
  const r = model.report, low = r.ensemble < 0.4;
  screen(`<h2>Calibrage terminé</h2><p class="dim">Touches retrouvées sur des phrases mises de côté</p>
    <table><tr><td>Son seul</td><td>${pct(r.son)}</td></tr><tr><td>Image seule</td><td>${pct(r.image)}</td></tr><tr><td>Son + image</td><td>${pct(r.ensemble)}</td></tr><tr><td>Son + image + français</td><td>${pct(r.corrige)}</td></tr></table>
    <p class="dim">Pour comparer, sans rien entendre ni voir : ${pct(r.base)} en répondant toujours la touche la plus courante, ${pct(r.vide)} avec le français.</p>
    ${r.recall < 0.9 ? warn(`Le micro n'a entendu que ${pct(r.recall)} de tes touches. Rapproche-le du clavier.`) : ''}${r.seen < 0.3 ? warn('Tes mains étaient presque toujours hors champ : seul le son est utilisé.') : ''}${low ? warn('Résultat faible : micro plus près, plus de lumière, puis recommence.') : ''}
    <div class="row">${secret ? '<button class="go" id="sec">Lire mon texte secret</button>' : ''}<button ${secret ? '' : 'class="go"'} id="go">${model.film ? 'Tester une autre vidéo' : 'Passer au test'}</button><button id="re">Refaire</button></div>`,
  { go: () => kTest(), re: () => home(), sec: async () => { screen('<h2>Lecture…</h2>'); await wait(50); result(Core.read(secret.chunk, model, french()), secret.keys, false); } });
}
function kTest(msg) {
  onKey = null; lock(false);
  if (model.film) return filmTest(msg);
  if (!live) return screen(`<h2>Active d'abord la caméra</h2><p>Ce calibrage a été fait en direct. Clique sur « Activer caméra et micro », puis reprends-le.</p><div class="row"><button id="re">Retour</button></div>`, { re: () => home() });
  screen(`${warn(msg)}<h2>2. Test à l'aveugle</h2><p>Tape ce que tu veux, 2 minutes au plus, sans corriger tes fautes. La lecture ne reçoit que le son et l'image.</p>
    <p class="dim">Pour en avoir le cœur net : clique dans le Bloc-notes et tape là-bas, à côté de cette fenêtre. La page ne voit alors aucune touche : pas de note, juste la lecture.</p>
    <div class="row"><button class="go" id="go">Commencer</button><button id="re">Refaire le calibrage</button></div>`, { re: () => home(), go: blindTest });
}
async function blindTest() {
  lock(true); screen('<h2>Attends…</h2>'); await wait(700);
  let t0 = now(), fixed = false, done = false; const keys = [];
  screen(`<h2 class="rec">● Écoute en cours</h2><p>Tape maintenant. Rien ne s'affiche, c'est voulu.</p><p class="dim"><span id="sec">0</span> s · À la fin, attends une seconde, puis Échap ou « Terminé ».</p><div class="row"><button class="go" id="stop">Terminé</button><button id="quit">Abandonner</button></div>`);
  // Le clic qui mène au Bloc-notes n'est pas une frappe
  const away = () => { if (!keys.length) t0 = now() + 0.4; };
  const end = () => { done = true; clearInterval(iv); removeEventListener('blur', away); onKey = null; };
  // Même coupe avec ou sans touches connues : juste avant le geste qui arrête
  const stop = async t => {
    if (done) return; end(); screen('<h2>Lecture…</h2>'); await wait(450);
    if (!live) return;
    result(Core.read({ x: cut(t0, t), sr: audio.sr, t0, frames: handFrames.filter(f => f.t > t0 - 0.3 && f.t < t + 0.3) }, model, french()), keys, fixed);
  };
  const iv = setInterval(() => { if (!$('stop')) return end(); const s = Math.floor(now() - t0); $('sec').textContent = Math.max(0, s); if (s >= 120) stop(now()); }, 250);
  $('stop').onpointerdown = e => stop(e.timeStamp / 1000 - 0.12); $('stop').onclick = () => stop(now() - 0.2); $('quit').onclick = () => { end(); kTest(); };
  addEventListener('blur', away);
  onKey = (e, t) => { if (e.key === 'Escape') return stop(t - 0.05); if (e.key === 'Backspace') fixed = true; const c = charOf(e); if (c) keys.push({ t, ...c }); };
  document.activeElement.blur();
}
function filmTest(msg, text = '') {
  screen(`${warn(msg)}<h2>2. Test sur une vidéo</h2><p>Filme-toi en train de taper, même place et même cadrage que le calibrage, puis importe la vidéo. 3 minutes au plus.</p>
    <p class="lab">Facultatif, pour avoir une note : tape ici pendant que tu filmes, ou colle ton texte. Il n'est jamais transmis à la lecture.</p><textarea id="vrai" rows="3" spellcheck="false" autocomplete="off"></textarea>
    <p>${chooser}</p><div class="row"><button id="re">Refaire le calibrage</button></div>`, { re: () => home() });
  $('vrai').value = text;
  $('file').onchange = e => { const f = e.target.files[0], raw = $('vrai').value; if (f) importScreen(f, true, m => filmTest(m, raw), async v => {
    screen('<h2>Lecture…</h2>'); await wait(50); const c = plain(raw);
    result(Core.read({ x: v.x.subarray(0, 190 * v.sr), sr: v.sr, t0: 0, frames: v.hands }, model, french()), [...c].map(q => ({ c: q, r: q })), false);
  }); };
}
function mark(got, truth) { return Core.align(got, truth).ops.map(o => o.op === '=' ? esc(o.a) : o.op === '-' ? '<s>_</s>' : `<s>${esc(o.a)}</s>`).join(''); }
function result(r, keys, fixed) {
  lock(false);
  const truth = keys.map(k => k.c).join(''), s = truth && Core.score(r.corrige, truth), L = v => Core.score(v, truth).lettres, line = (n, v) => v == null ? '' : `<tr><td>${n}</td><td>${pct(L(v))}</td></tr>`;
  const odd = [...new Set(keys.filter(k => !model.classes.includes(k.c)).map(k => k.r))];
  screen(`<div class="main"><div class="lab">Ce que l'outil a lu</div><div class="out">${esc(Core.fromKeys(r.corrige)) || '<span class="dim">rien</span>'}</div></div>
    <div class="lab">Lecture brute, touche par touche, sans l'aide du français${truth ? ` : ${pct(L(r.brut))} de lettres justes` : ''}</div><div class="out">${truth ? mark(r.brut, truth) : esc(Core.fromKeys(r.brut)) || '–'}</div>
    ${truth ? `<div class="lab">Ce que tu as vraiment tapé</div><div class="out">${esc(Core.fromKeys(keys.map(k => k.r).join('')))}</div>
    <table><tr><td>Mots justes</td><td>${pct(s.mots)}</td></tr><tr><td>Lettres justes</td><td>${pct(s.lettres)}</td></tr>${line('Son + français, sans l\'image', r.son)}${line('Image + français, sans le son (sauf pour repérer les frappes)', r.image)}</table>
    <p class="dim">Pour comparer, le français seul, sans rien entendre ni voir : ${pct(L(r.hasard))} de lettres.</p>` : '<p class="dim">Texte réel inconnu de la page : compare toi-même.</p>'}
    ${odd.length ? `<p class="dim">Jamais apprises, donc illisibles : ${esc(odd.join(' '))}. Chiffres et symboles ne font pas partie du calibrage.</p>` : ''}
    ${fixed ? '<p class="dim">Tu as utilisé Retour arrière : cette touche fausse un peu la lecture.</p>' : ''}${r.moved ? '<p class="dim">Tes mains n\'étaient pas au même endroit de l\'image qu\'au calibrage : position corrigée automatiquement.</p>' : ''}
    ${r.seen < 0.5 ? warn(`Mains vues sur ${pct(r.seen)} des frappes seulement : lecture surtout au son.`) : ''}
    <div class="row"><button class="go" id="go">Nouveau test</button><button id="re">Refaire le calibrage</button></div>`, { go: () => kTest(), re: () => home() });
}

// ---------- Lèvres ----------
const REPS = 4; let lips = null;
const LIP_DEFAULT = ['bonjour', 'merci beaucoup', "j'ai faim", 'on se voit demain', 'appelle moi ce soir', 'je ne sais pas'];
async function lHome(msg) {
  lips = lips || await get('levres'); if (tab !== 'l' || busy) return;
  screen(`${warn(msg)}<h2>1. Tes phrases</h2><p>De 2 à 12, une par ligne. Tu les diras ${REPS} fois chacune sans voix, puis l'outil devra retrouver laquelle tu articules.</p>
    <textarea id="ls" rows="7">${esc((lips ? [...new Set(lips.map(b => b.label))] : LIP_DEFAULT).join('\n'))}</textarea>
    <div class="row"><button class="go" id="go" ${live ? '' : 'disabled'}>Commencer</button>${lips ? '<button id="old">Reprendre le dernier apprentissage</button>' : ''}</div>${live ? '' : '<p class="dim">Active d\'abord la caméra.</p>'}`,
  { old: () => lTest(), go: () => { const L = [...new Set($('ls').value.split('\n').map(s => s.trim()).filter(Boolean))].slice(0, 12); if (L.length >= 2) lLearn(L); else home('Il faut au moins deux phrases.'); } });
}
// Espace maintenu = la bouche est enregistrée
function hold(cb) {
  let t0 = null; document.activeElement.blur(); const say = (m, c = 'dim') => { if ($('st')) { $('st').textContent = m; $('st').className = c; } };
  onKey = (e, t) => { if (e.code === 'Space' && t0 === null) { t0 = t; say('● Parle sans voix…', 'rec'); } };
  onKeyUp = async (e, t) => {
    if (e.code !== 'Space' || t0 === null) return; const a = t0, mine = onKeyUp; t0 = null; say('Analyse…'); await wait(150); if (onKeyUp !== mine) return;
    const f = Core.lipTrim(faceFrames.filter(f => f.t >= a && f.t <= t + 0.1));
    if (!f) return say('Trop court, bouche immobile ou mal vue. Recommence.');
    cb(Core.lipSeq(f));
  };
}
function lLearn(L) {
  const todo = []; for (let r = 0; r < REPS; r++) todo.push(...[...L].sort(() => Math.random() - 0.5)); const bank = []; let i = 0; lock(true);
  const show = () => {
    screen(`<h2>Maintiens Espace, articule sans voix, relâche</h2><p class="dim">${i + 1} / ${todo.length}</p><div class="bar"><b style="width:${i / todo.length * 100}%"></b></div><div class="big">${esc(todo[i])}</div><p id="st" class="dim">Prêt</p><div class="row"><button id="quit">Abandonner</button></div>`, { quit: () => home() });
    hold(seq => { bank.push({ label: todo[i], seq }); if (++i < todo.length) show(); else { lips = bank; put('levres', bank); lTest(); } });
  };
  show();
}
function lTest(msg, first) {
  lock(false); const n = new Set(lips.map(b => b.label)).size; let ok = 0, tot = 0;
  screen(`${warn(msg)}<h2>2. Test</h2><p>Choisis une de tes phrases dans ta tête. Maintiens Espace, articule sans voix, relâche.</p><p class="dim">Contrôle sur tes ${lips.length} répétitions : ${pct(Core.lipLoo(lips))} (hasard : ${pct(1 / n)}). L'outil ne connaît que ces ${n} phrases.</p><p id="st" class="dim">Prêt</p><div id="res"></div><p id="sc" class="dim"></p><p class="lab">Ou une vidéo de toi, une seule phrase par vidéo :</p>${chooser}<div class="row"><button id="re">Changer les phrases</button></div>`, { re: () => home() });
  const show = seq => {
    const r = Core.lipRank(seq, lips); $('st').textContent = 'Prêt pour la suivante';
    $('res').innerHTML = `<div class="big">${esc(r[0].label)}</div><table>${r.slice(0, 3).map(x => `<tr><td>${esc(x.label)}</td><td>${pct(x.p)}</td></tr>`).join('')}</table><div class="row"><button id="y">C'était ça</button><button id="n">Non</button></div>`;
    const vote = v => { tot++; ok += v; $('y').disabled = $('n').disabled = true; $('sc').textContent = `Score : ${ok} / ${tot}`; document.activeElement.blur(); };
    $('y').onclick = () => vote(1); $('n').onclick = () => vote(0);
  };
  $('file').onchange = e => { const f = e.target.files[0]; if (f) importScreen(f, false, m => lTest(m), async v => { const q = Core.lipTrim(v.face); if (!q) throw new Error('Bouche mal vue ou immobile dans cette vidéo.'); lTest('', Core.lipSeq(q)); }); };
  if (live) hold(show); else $('st').textContent = 'Active la caméra pour essayer en direct.';
  if (first) show(first);
}
if (!navigator.mediaDevices || !window.AudioWorkletNode || !window.DecompressionStream) screen('<h2>Navigateur non compatible</h2><p>Ouvre ce fichier avec Chrome ou Edge à jour.</p>'); else home();
})();
