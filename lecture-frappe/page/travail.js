// Travail en arrière-plan : lit la vidéo, stabilise les images, apprend les gestes, lit les textes secrets. Rien ne sort du navigateur.
'use strict';
importScripts('moteur/reseau.js', 'moteur/calcul.js', 'moteur/langue.js', 'moteur/cale.js', 'moteur/doigts.js', 'moteur/demux.js', 'moteur/mesures.js');
const { Cale: Calage, shrink } = Cale, dit = (type, x = {}) => postMessage({ type, ...x }), pause = ms => new Promise(r => setTimeout(r, ms));
let C = null, vid = null, essai = 0;

// Dictionnaire et suites de mots, chargés une fois
let francais = null;
const chargeFrancais = () => francais || (francais = (async () => {
  const [mots, suites] = await Promise.all(['donnees/mots.json', 'donnees/suites.json'].map(async u => { const r = await fetch(new URL(u, self.RACINE || self.location.href)); if (!r.ok) throw new Error('Dictionnaire introuvable.'); return r.json(); }));
  const u8 = Uint8Array.from(atob(suites.tables), c => c.charCodeAt(0)); return Doigts.vocab(mots, new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()));
})().catch(e => { francais = null; throw e; }));

function debut() { C = new Calage(); vid = { t: [], v: [], p: [], epoque: null }; }
// Une image de la zone (gris, w×h) à l'instant t. Au plus 34 images par seconde : au-delà, rien à gagner
function image(g, w, h, t) {
  const n = vid.t.length; if (n && t - vid.t[n - 1] < 0.029) return; const r = C.add(g, w, h); vid.t.push(t); vid.v.push(r.v); vid.p.push([...r.p, r.e]);
  if (n % 6 === 0) dit('vue', { g: r.v, largeur: Cale.TW, hauteur: Cale.TH, n: n + 1, t });
}

// ---------- Fichier vidéo : décodage direct, plus rapide que la lecture ----------
// cadre : { x, y, w, h } en parts de l'image affichée. La vidéo d'un téléphone est souvent enregistrée couchée, avec une rotation à appliquer.
function couche(c, rot) { return rot === 90 ? { x: c.y, y: 1 - c.x - c.w, w: c.h, h: c.w } : rot === 180 ? { x: 1 - c.x - c.w, y: 1 - c.y - c.h, w: c.w, h: c.h } : rot === 270 ? { x: 1 - c.y - c.h, y: c.x, w: c.h, h: c.w } : c; }
function redresse(s, W, H, rot) { const o = new Float32Array(W * H); for (let y = 0, i = 0; y < H; y++) for (let x = 0; x < W; x++, i++) o[i] = rot === 90 ? s[(W - 1 - x) * H + y] : rot === 180 ? s[W * H - 1 - i] : s[x * H + H - 1 - y]; return o; }
async function fichier(file, cadre, moi) {
  const f = typeof VideoDecoder === 'undefined' ? null : await Demux.ouvrir(file).catch(e => { if (e && /^Not(Readable|Found)Error$/.test(e.name)) throw e; return null; }); if (!f || f.images.length < 10) return dit('repli');
  const conf = { codec: f.codec, codedWidth: f.largeur, codedHeight: f.hauteur, ...(f.description ? { description: f.description } : {}) }, sup = await VideoDecoder.isConfigSupported(conf).catch(() => null); if (!sup || !sup.supported) return dit('repli');
  debut(); const k = couche(cadre, f.rotation); if (f.miroir) k.y = 1 - k.y - k.h; const kk = k, pair = v => Math.max(0, Math.round(v / 2) * 2), R = { x: pair(k.x * f.largeur), y: pair(k.y * f.hauteur) }; R.width = Math.min(pair(k.w * f.largeur), f.largeur - f.largeur % 2 - R.x); R.height = Math.min(pair(k.h * f.hauteur), f.hauteur - f.hauteur % 2 - R.y); if (R.width < 24 || R.height < 24) return dit('erreur', { message: 'Le cadre est trop petit.' });
  const tourne = f.rotation === 90 || f.rotation === 270, sw = tourne ? C.H : C.W, sh = tourne ? C.W : C.H, petit = new Float32Array(sw * sh); let buf = new Uint8Array(0), gris = null, ctx = null, file_ = [], erreur = null, occupe = false, dernier = -1;
  const traite = async fr => { try {
    const t = fr.timestamp / 1e6; if (t - dernier < 0.029) return; dernier = t; let g, w = R.width; const v = fr.visibleRect || { x: 0, y: 0 };
    if (/^(I420|I422|I444|NV12)A?$/.test(fr.format || '')) { const rect = { x: R.x + pair(v.x), y: R.y + pair(v.y), width: R.width, height: R.height }, n = fr.allocationSize({ rect }); if (buf.length < n) buf = new Uint8Array(n); const L = await fr.copyTo(buf, { rect }); g = buf.subarray(L[0].offset); w = L[0].stride; }
    else { if (!ctx) ctx = new OffscreenCanvas(R.width, R.height).getContext('2d', { willReadFrequently: true }); ctx.drawImage(fr, R.x, R.y, R.width, R.height, 0, 0, R.width, R.height); const d = ctx.getImageData(0, 0, R.width, R.height).data; if (!gris) gris = new Uint8Array(R.width * R.height); for (let i = 0, j = 0; i < gris.length; i++, j += 4) gris[i] = (d[j] * 77 + d[j + 1] * 151 + d[j + 2] * 28) >> 8; g = gris; }
    if (w !== R.width) { const c = new Uint8Array(R.width * R.height); for (let y = 0; y < R.height; y++) c.set(g.subarray(y * w, y * w + R.width), y * R.width); g = c; }
    shrink(g, R.width, R.height, sw, sh, petit); if (f.miroir) { const o = new Float32Array(petit.length); for (let y = 0; y < sh; y++) o.set(petit.subarray((sh - 1 - y) * sw, (sh - y) * sw), y * sw); petit.set(o); } image(f.rotation ? redresse(petit, C.W, C.H, f.rotation) : petit, C.W, C.H, t); } catch (e) { erreur = erreur || e; } finally { fr.close(); } };
  const vide = async () => { if (occupe) return; occupe = true; while (file_.length) await traite(file_.shift()); occupe = false; };
  const dec = new VideoDecoder({ output: fr => { file_.push(fr); vide(); }, error: e => { erreur = erreur || e; } }); dec.configure(conf); const S = f.images, T0 = Date.now(); let dit_ = 0, i = S.findIndex(s => s.cle); if (i < 0) i = 0;
  try {
  while (i < S.length && !erreur) {
    if (moi !== essai) { dec.close(); file_.forEach(x => x.close()); return; }
    let j = i, z = S[i].o; while (j < S.length && S[j].o >= z - 1 && S[j].o + S[j].n - S[i].o < 6e6 && j - i < 240) { z = S[j].o + S[j].n; j++; } if (j === i) { z = S[i].o + S[i].n; j = i + 1; } const a = S[i].o, d = new Uint8Array(await file.slice(a, z).arrayBuffer());
    for (; i < j && !erreur; i++) { const s = S[i]; while ((dec.decodeQueueSize > 10 || file_.length > 6) && !erreur && moi === essai) await pause(1); if (dec.state !== 'configured') break; dec.decode(new EncodedVideoChunk({ type: s.cle ? 'key' : 'delta', timestamp: Math.round(s.t * 1e6), data: d.subarray(s.o - a, s.o - a + s.n) })); }
    if (Date.now() - dit_ > 200) { dit_ = Date.now(); const q = i / S.length; dit('progres', { part: q, texte: 'Lecture de la vidéo', reste: q > 0.02 ? (Date.now() - T0) / q * (1 - q) / 1000 : null }); }
  }
  if (!erreur) await dec.flush().catch(e => { erreur = e; }); } finally { try { if (dec.state !== 'closed') dec.close(); } catch {} file_.forEach(x => { try { x.close(); } catch {} }); } while (occupe && moi === essai) await pause(2); if (moi !== essai) return; if (erreur || vid.t.length < 30) return dit('repli'); dit('lue', { images: vid.t.length, duree: vid.t[vid.t.length - 1] });
}

// ---------- Analyse ----------
async function analyse(journal, moi) {
  if (!vid || vid.t.length < 100) throw new Error('La vidéo est trop courte.'); const V = await chargeFrancais(), T0 = Date.now(); let clock = 0;
  const progres = async (part, texte) => { if (moi !== essai) throw new Error('annule'); if (Date.now() - clock > 150) { clock = Date.now(); dit('progres', { part, texte, reste: part > 0.03 ? (Date.now() - T0) / part * (1 - part) / 1000 : null }); await pause(0); } };
  // Le programme ne reçoit des secrets que leur début, leur fin et le clavier affiché ; la vérité ne sert qu'ensuite, à compter les points
  const aveugle = { epoque: journal.epoque, phrases: journal.phrases, secrets: journal.secrets.map(({ clavier, a, z }) => ({ clavier, a, z })) }, r = await Doigts.analyse(vid, aveugle, V, progres);
  dit('resultat', { mesures: Mesures.bilan(r, journal), secondes: Math.round((Date.now() - T0) / 1000) });
}
onmessage = async ({ data: m }) => { try {
  if (m.type === 'la') dit('pret'); else if (m.type === 'debut') { essai++; debut(); vid.epoque = m.epoque || null; } else if (m.type === 'image') { if (vid) image(new Uint8Array(m.g), m.w, m.h, m.t); } else if (m.type === 'fini') dit('lue', { images: vid.t.length, duree: vid.t[vid.t.length - 1] || 0 });
  else if (m.type === 'fichier') { const moi = ++essai; await fichier(m.file, m.cadre, moi); } else if (m.type === 'analyse') { const moi = ++essai; await analyse(m.journal, moi); } else if (m.type === 'stop') essai++; else if (m.type === 'prechauffe') chargeFrancais().catch(() => {});
} catch (e) { if (e && /^Not(Readable|Found)Error$/.test(e.name)) dit('erreur', { message: 'Le fichier a changé ou n\'est plus accessible pendant la lecture. Choisis de nouveau la vidéo.' }); else if (e.message !== 'annule') dit('erreur', { message: e.message || String(e) }); } };
