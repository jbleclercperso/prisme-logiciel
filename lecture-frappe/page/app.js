'use strict';
{
const $ = id => document.getElementById(id), voir = (id, oui) => { $(id).toggleAttribute('hidden', !oui); }, el = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x !== undefined) e.textContent = x; return e; };
const garde = { lire(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } }, ecrire(k, v) { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
const jour = ms => new Date(ms).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }), pc = p => Math.round(p * 100) + ' %', plage = x => `${Math.round(x.bas * 100)} à ${Math.round(x.haut * 100)}`;

// ---------- Rangement privé, commun au téléphone et à l'ordinateur ----------
let base = null;
const rangement = (async () => { try { if (!window.claude || !claude.use) return null; const [db, user] = await Promise.all([claude.use('db'), claude.use('user')]), id = db && user && await user.id(); return id ? base = db.collection('data/users/' + id) : null; } catch { return null; } })();
const pret = () => base ? Promise.resolve(base) : Promise.race([rangement, new Promise(r => setTimeout(() => r(null), 15000))]);
// Essai : { v, epoque (s), clavier, phrases, secrets } ; frappes repliées en une chaîne et une liste de millisecondes
const plie = k => ({ s: k.map(q => q.c).join(''), t: k.map(q => Math.round(q.t * 1000)) }), deplie = x => [...x.s].map((c, i) => ({ c, t: x.t[i] / 1000 }));
const versTexte = E => ({ v: 1, epoque: E.epoque, clavier: E.clavier, phrases: E.phrases.map(p => ({ c: p.clavier, ...plie(p.keys) })), secrets: E.secrets.map(p => ({ c: p.clavier, g: p.genre, a: p.a, z: p.z, ...plie(p.keys) })) });
function depuisTexte(x) { if (!x || x.v !== 1 || !Array.isArray(x.phrases) || !Array.isArray(x.secrets) || typeof x.epoque !== 'number') return null; const ok = p => ['azerty', 'qwerty', 'chiffres'].includes(p.c) && typeof p.s === 'string' && Array.isArray(p.t) && [...p.s].length === p.t.length && p.t.every(Number.isFinite); if (![...x.phrases, ...x.secrets].every(ok) || !x.phrases.length) return null;
  return { epoque: x.epoque, clavier: x.clavier, phrases: x.phrases.map(p => ({ clavier: p.c, keys: deplie(p) })), secrets: x.secrets.filter(p => p.s && Number.isFinite(p.a) && Number.isFinite(p.z)).map(p => ({ clavier: p.c, genre: String(p.g), a: p.a, z: p.z, keys: deplie(p) })) }; }

// ---------- Plan de placement ----------
// Résultats de la simulation 3D par emplacement : angle de côté, part des lettres d'un message, part des chiffres au premier choix
const SIM = window.SIMULATION || [];
function plan(svg) {
  const W = svg.clientWidth || 600, H = svg.clientHeight || 400, grand = svg.dataset.plan === 'grand', cx = grand ? W * 0.4 : W * 0.4, cy = H - (grand ? 120 : 62), R = grand ? Math.min(H - 215, W * 0.44) : H - 98, u = grand ? 1 : 0.62, xy = (a, r) => [cx + r * Math.sin(a * Math.PI / 180), cy - r * Math.cos(a * Math.PI / 180)], n = v => v.toFixed(1);
  const cam = (a, or) => { const [x, y] = xy(a, R); return `<g transform="translate(${n(x)} ${n(y)}) rotate(${a}) scale(${u})"><rect x="-17" y="-26" width="34" height="26" fill="${or ? 'var(--jaune)' : 'var(--bg)'}" stroke="var(--ink)" stroke-width="1.5"/><path d="M-9 0h18l5 9h-28z" fill="var(--ink)"/></g>`; };
  let s = `<path d="M${xy(-12, R).map(n)}A${n(R)} ${n(R)} 0 0 1 ${xy(grand ? 96 : 62, R).map(n)}" fill="none" stroke="var(--ink)" stroke-width="1" stroke-dasharray="2 6"/>`;
  const [bx, by] = xy(35, R - 8 * u); s += `<path d="M${n(bx)} ${n(by)}L${n(cx - 34 * u)} ${n(cy - 24 * u)}L${n(cx + 40 * u)} ${n(cy + 14 * u)}z" fill="var(--jaune)" opacity=".45"/>`;
  // personne vue de dessus : épaules, tête, avant-bras, téléphone
  s += `<g transform="translate(${n(cx)} ${n(cy)}) scale(${u})" stroke="var(--ink)" stroke-width="1.5" fill="var(--bg)"><path d="M-78 92C-78 62 -44 56 0 56S78 62 78 92z"/><circle cy="66" r="27"/><path d="M-66 74C-62 34 -40 12 -20 2l8 12C-28 24 -46 44 -48 76zM66 74C62 34 40 12 20 2l-8 12C28 24 46 44 48 76z"/><rect x="-11" y="-24" width="22" height="44" rx="4" fill="var(--ink)"/><path d="M-20 2q8 -10 14 -4l-6 12zM20 2q-8 -10 -14 -4l6 12z"/></g>`;
  if (grand) { const L = SIM.length ? SIM : [{ a: 0, nom: 'face' }, { a: 35, nom: '35°' }, { a: 60, nom: '60°' }, { a: 90, nom: 'profil' }]; for (const p of L) { const or = p.a === 35; s += cam(p.a, or); const [x, y] = xy(p.a, R + 40), anc = p.a < 12 ? 'middle' : 'start', X = p.a < 12 ? x : x + 2; s += `<text x="${n(X)}" y="${n(y - (p.lettres ? 24 : 6))}" text-anchor="${anc}">${p.nom}</text>` + (p.lettres ? `<text x="${n(X)}" y="${n(y - 4)}" text-anchor="${anc}" style="font-size:22px">${p.lettres} %</text>` : ''); } const [mx, my] = xy(35, R * 0.52); s += `<text x="${n(mx + 14)}" y="${n(my + 14)}">70 cm</text>`; }
  else { s += cam(35, true); const [x, y] = xy(35, R); s += `<text x="${n(x + 22)}" y="${n(y + 2)}">caméra, à 70 cm</text>`; }
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.innerHTML = s;
}
const roPlan = new ResizeObserver(L => L.forEach(e => e.target.clientWidth && plan(e.target))); document.querySelectorAll('.plan').forEach(s => roPlan.observe(s));

// ---------- Quel appareil ? ----------
let role = matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < 600 ? 'tel' : 'pc';
function montre(r) { role = r; voir('tel', r === 'tel'); voir('pc', r === 'pc'); scrollTo(0, 0); if (r === 'pc') ordinateur(); }
document.querySelectorAll('[data-role]').forEach(b => b.addEventListener('click', () => montre(b.dataset.role)));

// ==================== Téléphone ====================
let E = null, suite = [], pos = 0, champ = null, avant = '', cour = null;
const heure = e => { const n = performance.now(), ts = e && e.timeStamp > 0 ? e.timeStamp : n; return (Date.now() - Math.max(0, n - ts)) / 1000 - E.epoque; };
const hasard = n => crypto.getRandomValues(new Uint32Array(1))[0] % n, melange = a => { for (let i = a.length - 1; i > 0; i--) { const j = hasard(i + 1); [a[i], a[j]] = [a[j], a[i]]; } return a; }, tire = (L, n) => Array.from({ length: n }, () => L[hasard(L.length)]).join('');
const AIDE_MOT = 'Tape lettre par lettre, sans les suggestions. On reprend ce texte.', AIDE_EFF = 'Sans effacer : on reprend ce texte.';
function programme(clavier) {
  const S = [], ch = []; for (let i = 0; i < 20; i++) ch.push(...'0123456789'); melange(ch);
  PHRASES.forEach(t => S.push({ type: 'cal', clavier, texte: t, quoi: 'Phrases' })); S.push({ type: 'pause', titre: 'Maintenant, des chiffres', note: 'Même position. Laisse la caméra tourner.' });
  for (let i = 0; i < 20; i++) S.push({ type: 'cal', clavier: 'chiffres', texte: ch.slice(i * 10, i * 10 + 10).join(''), quoi: 'Suites de chiffres' });
  S.push({ type: 'pause', titre: 'Les textes secrets', note: 'Le programme ne verra pas ceux-là : il devra les deviner. Si tu te trompes, continue sans effacer.' });
  for (let i = 0; i < 3; i++) S.push({ type: 'secret', genre: 'message', clavier, quoi: 'Messages de ton choix' }); for (let i = 0; i < 3; i++) S.push({ type: 'secret', genre: 'hasard', clavier, texte: tire('abcdefghijklmnopqrstuvwxyz', 30), quoi: 'Lettres au hasard' });
  S.push({ type: 'pause', titre: 'Derniers chiffres : des codes', note: 'Des codes tirés au hasard, comme un code de carte ou de déverrouillage.' }); for (const [n, k] of [[4, 10], [6, 6]]) for (let i = 0; i < k; i++) S.push({ type: 'secret', genre: 'code', clavier: 'chiffres', texte: tire('0123456789', n), quoi: `Codes à ${n} chiffres` }); return S;
}
const brouillon = () => garde.ecrire('frappe-en-cours', { E: versTexte(E), suite, pos, quand: Date.now() });
const etats = ['t-debut', 't-saisie', 't-pause', 't-fin'], ecran = id => { etats.forEach(x => voir(x, x === id)); scrollTo(0, 0); };
$('t-go').addEventListener('click', () => { const clavier = document.querySelector('input[name=clavier]:checked').value; garde.ecrire('frappe-clavier', clavier); E = { epoque: Date.now() / 1000, clavier, phrases: [], secrets: [] }; suite = programme(clavier); pos = 0; item(true); });
{ const b = garde.lire('frappe-en-cours'); if (b && b.suite && Date.now() - b.quand < (b.pos >= b.suite.length ? 24 * 3600e3 : 15 * 60e3)) voir('t-reprise', true); const k = garde.lire('frappe-clavier'); if (k === 'qwerty') $('k-qwerty').checked = true; }
$('t-reprise').addEventListener('click', () => { const b = garde.lire('frappe-en-cours'), e = b && depuisTexte(b.E); if (!e) return voir('t-reprise', false); E = e; suite = b.suite; pos = b.pos; item(true); });
$('t-renvoyer').addEventListener('click', () => expedie());
$('t-suite').addEventListener('click', () => { pos++; item(true); });
$('t-passer').addEventListener('click', () => { while (suite[pos].type === 'cal') pos++; item(true); });
function ouvre(num) { const c = $(num ? 't-chiffres' : 't-lettres'); voir('t-lettres', !num); voir('t-chiffres', num); if (champ !== c) { champ = c; } avant = c.value; c.focus(); }
function item(neuf) {
  const s = suite[pos]; if (!s) return fin(); if (s.type === 'pause') { document.activeElement && document.activeElement.blur(); $('t-titre').textContent = s.titre; $('t-note').textContent = s.note; return ecran('t-pause'); }
  ecran('t-saisie'); ouvre(s.clavier === 'chiffres'); cour = { keys: [], rang: 0, a: heure() + (neuf ? 0.6 : 0.3), libre: '' };
  const G = suite.filter(x => x.quoi === s.quoi), r = G.indexOf(s); $('t-quoi').textContent = s.quoi; $('t-compte').textContent = `${r + 1} sur ${G.length}`; $('t-jauge').style.width = 100 * pos / suite.length + '%';
  $('t-aide').textContent = s.genre === 'message' ? 'Écris ce que tu veux, une vingtaine de lettres ou plus : lettres et espaces seulement, sans accents, chiffres ni ponctuation.' : ''; voir('t-valider', s.genre === 'message'); $('t-valider').disabled = true; voir('t-passer', s.type === 'cal' && r >= (s.clavier === 'chiffres' ? 10 : 20)); $('t-passer').textContent = s.clavier === 'chiffres' ? 'Assez de chiffres, passer à la suite' : 'Assez de phrases, passer à la suite'; dessine();
}
function dessine() {
  const s = suite[pos], t = $('t-texte'); t.className = s.clavier === 'chiffres' ? 'gros' : s.genre === 'hasard' ? 'lettres' : ''; t.replaceChildren(); if (s.genre === 'message') { t.textContent = cour.libre; t.append(el('span', 'la', '\u00a0')); return; }
  const i = cour.rang; t.append(el('span', 'fait', s.texte.slice(0, i)), el('span', 'la', s.texte[i] === ' ' ? '\u2423' : s.texte[i] || ''), document.createTextNode(s.texte.slice(i + 1)));
}
function reprend(msg) { const s = suite[pos]; if (s.type === 'cal') { cour.keys.forEach(k => { k.c = '⌫'; }); } else { cour.keys = []; cour.a = heure() + 0.4; } cour.rang = 0; cour.libre = ''; $('t-aide').textContent = msg; $('t-valider').disabled = true; dessine(); }
function frappe(e) {
  const c = e.target, b = c.value, a = avant; avant = b; if (!cour || a === b) return; const s = suite[pos], t = heure(e); if (!s || s.type === 'pause') return;
  let p = 0; while (p < a.length && p < b.length && a[p] === b[p]) p++; let q = 0; while (q < a.length - p && q < b.length - p && a[a.length - 1 - q] === b[b.length - 1 - q]) q++; const ote = a.length - p - q, mis = b.slice(p, b.length - q); let k = null;
  if (mis.length === 1 && ote === 0) k = mis === '.' && a.endsWith(' ') ? ' ' : mis; else if (mis.endsWith(' ') && b.endsWith(' ') && !a.endsWith(' ') && (s.texte && s.texte[cour.rang] === ' ' || ote > 0 && Math.abs(mis.length - 1 - ote) <= 1)) k = ' '; else if (!mis && ote) { if (s.type === 'secret') return reprend(AIDE_EFF); cour.keys.push({ t, c: '⌫' }); cour.rang = Math.max(0, cour.rang - 1); return dessine(); } else if (mis.length === 1 && ote === 1) { const base_ = x => x.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); if (base_(mis) === base_(a.slice(p, p + 1))) return; k = mis; } else return reprend(AIDE_MOT);
  if (s.genre === 'message' && k.length === 1 && !/^[a-z ]$/.test(k.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase())) return reprend('Lettres et espaces seulement : on reprend ce texte.');
  cour.keys.push({ t, c: k }); cour.rang++; if (s.genre === 'message') { cour.libre += k; $('t-valider').disabled = cour.libre.trim().length < 12; return dessine(); }
  if (cour.rang >= s.texte.length) return termine(); dessine(); if ($('t-aide').textContent) $('t-aide').textContent = '';
}
function termine(tValide) {
  const s = suite[pos], K = cour.keys, der = K[K.length - 1].t; if (s.type === 'cal') E.phrases.push({ clavier: s.clavier, keys: K }); else E.secrets.push({ clavier: s.clavier, genre: s.genre, a: +Math.min(K[0].t - 0.25, Math.max(cour.a, K[0].t - 1.2)).toFixed(3), z: +(tValide ? Math.min(der + 0.45, Math.max(der + 0.4, tValide - 0.15)) : der + 0.45).toFixed(3), keys: K });
  pos++; brouillon(); item(false);
}
for (const id of ['t-lettres', 't-chiffres']) { $(id).addEventListener('input', frappe); for (const n of ['focus', 'click', 'dblclick']) $(id).addEventListener(n, e => { const c = e.target, f = () => { try { c.setSelectionRange(c.value.length, c.value.length); } catch {} }; f(); setTimeout(f, 0); }); $(id).addEventListener('blur', () => setTimeout(() => { if (!$('t-saisie').hidden && document.activeElement !== champ && document.activeElement !== $('t-valider')) $('t-aide').textContent = 'Touche la zone de frappe pour rouvrir le clavier.'; }, 200)); $(id).addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); if (suite[pos] && suite[pos].genre === 'message' && !$('t-valider').disabled) termine(heure(e)); } }); }
$('t-valider').addEventListener('pointerdown', e => e.preventDefault()); $('t-valider').addEventListener('click', e => { if (!$('t-valider').disabled) termine(heure(e)); });
async function fin() {
  document.activeElement && document.activeElement.blur(); ecran('t-fin'); pos = suite.length; brouillon(); const x = versTexte(E); garde.ecrire('frappe-dernier', x); expedie();
}
// Envoi à l'ordinateur, avec un nouvel essai si le réseau vacille ; le brouillon n'est effacé qu'une fois l'essai posé
async function expedie() {
  $('t-envoi').textContent = 'Envoi à ton ordinateur…'; $('t-copier').classList.remove('fort'); voir('t-renvoyer', false); const x = versTexte(E); let fini = false;
  const lent = setTimeout(() => { if (!fini) { $('t-copier').classList.add('fort'); $('t-aide2').textContent = 'L\'envoi traîne. Tu peux déjà copier l\'essai et te l\'envoyer.'; } }, 15000);
  const b = await pret();
  try { if (!b) throw { code: 'absente' }; const d = b.doc('essai-' + Math.round(E.epoque)), v = { genre: 'essai', quand: E.epoque, x };
    try { await d.set(v); } catch (e) { if (e && e.code !== 'unavailable') throw e; await new Promise(r => setTimeout(r, 1000 + Math.random() * 2000)); await d.set(v); }
    fini = true; garde.ecrire('frappe-en-cours', null); $('t-envoi').textContent = 'Essai envoyé à ton ordinateur.'; $('t-aide2').textContent = ''; $('t-copier').classList.remove('fort'); voir('t-renvoyer', false);
  } catch { fini = true; $('t-envoi').textContent = 'Envoi automatique impossible pour l\'instant : copie l\'essai et colle-le sur l\'ordinateur, ou réessaie.'; $('t-aide2').textContent = ''; $('t-copier').classList.add('fort'); voir('t-renvoyer', true); } finally { clearTimeout(lent); }
}
addEventListener('online', () => { if (!$('t-fin').hidden && !$('t-renvoyer').hidden) expedie(); });
$('t-copier').addEventListener('click', () => copie(JSON.stringify(versTexte(E)), $('t-copier')));
$('t-encore').addEventListener('click', () => ecran('t-debut'));
async function copie(txt, bouton) { const avant_ = bouton.textContent; try { await navigator.clipboard.writeText(txt); bouton.textContent = 'Copié'; } catch { const a = el('textarea'); a.value = txt; bouton.after(a); a.select(); let ok = false; try { ok = document.execCommand('copy'); } catch {} if (ok) { a.remove(); bouton.textContent = 'Copié'; } else { bouton.textContent = 'Copie le texte ci-dessous'; return; } } setTimeout(() => { bouton.textContent = avant_; }, 2500); }

// ==================== Ordinateur ====================
let essais = [], choisi = null, mesures = [], ouvert = false, W = null, source = null, cadre = { x: 0.3, y: 0.4, w: 0.3, h: 0.3 }, courant = null, attend = false, arret = null, url = null, manuel = false, touche = false; const ouverture = Date.now() / 1000;
const V = $('v');
function ordinateur() {
  if (ouvert) return; ouvert = true; const local = garde.lire('frappe-dernier'); if (local) ajoute(local, false); (garde.lire('frappe-mesures') || []).forEach(m => mesures.push(m)); historique(); travail().then(w => w.postMessage({ type: 'prechauffe' })).catch(() => {});
  rangement.then(b => { if (!b) return; b.onSnapshot(s => { for (const d of s.docs) { const x = d.data(); if (x.genre === 'essai') ajoute(x.x, true); else if (x.genre === 'mesure' && x.m && !mesures.some(m => m.id === d.id)) mesures.push({ ...x.m, id: d.id }); } historique(); }, () => {}); });
}
function ajoute(x, sur) { const e = depuisTexte(x); if (!e) return false; if (!essais.some(q => q.epoque === e.epoque)) { essais.push(e); essais.sort((a, b) => b.epoque - a.epoque); if (!choisi || !manuel || e === essais[0] && e.epoque > ouverture) { choisi = essais[0]; manuel = false; } listeEssais(); if (attend && choisi) { attend = false; lance(); } } return true; }
function listeEssais() {
  const n = $('essais'); n.replaceChildren(); $('p1-t').textContent = essais.length ? 'Essai reçu.' : 'Ouvre cette page sur ton téléphone pendant que la caméra tourne.'; if (window.QR) voir('qr', !essais.length);
  essais.slice(0, 5).forEach((e, i) => { const l = el('label'), r = el('input'); r.type = 'radio'; r.name = 'essai'; r.id = 'essai-' + i; r.checked = e === choisi; r.addEventListener('change', () => { choisi = e; manuel = true; }); l.append(r, el('span', '', `${jour(e.epoque * 1000)}, ${e.phrases.reduce((s, p) => s + p.keys.length, 0)} frappes et ${e.secrets.length} textes secrets`)); n.append(l); });
}
$('p-coller').addEventListener('click', () => { voir('p-colle', true); $('p-colle').focus(); });
$('p-colle').addEventListener('input', () => { let x = null; try { x = JSON.parse($('p-colle').value); } catch {} if (x && ajoute(x, false)) { choisi = essais.find(e => e.epoque === x.epoque); manuel = true; listeEssais(); voir('p-colle', false); $('p-colle').value = ''; } else if ($('p-colle').value.trim()) $('p1-t').textContent = 'Ce texte n\'est pas un essai complet : recopie-le en entier.'; });
if (window.QR) { const q = window.QR, n = $('qr'); n.setAttribute('viewBox', `0 0 ${q.n} ${q.n}`); n.innerHTML = `<path d="${q.d}" stroke="#000" fill="none"/>`; voir('qr', true); }

const erreur = m => { $('erreur').textContent = m || ''; voir('erreur', !!m); if (m) $('erreur').scrollIntoView({ block: 'center' }); };
const phase = p => { voir('cadre', p === 'cadre'); voir('cours', p === 'cours'); voir('rapport', p === 'rapport'); if (p) $(p).scrollIntoView({ block: 'start' }); };

// ---------- Travail en arrière-plan ----------
let enCours = null;
function travail() { return enCours || (enCours = (async () => {
  const essaie = w => new Promise((ok, non) => { const m = setTimeout(() => non(new Error('muet')), 20000); w.addEventListener('message', function f(e) { if (e.data.type === 'pret') { clearTimeout(m); w.removeEventListener('message', f); ok(w); } }); w.addEventListener('error', e => { clearTimeout(m); non(e); }); w.postMessage({ type: 'la' }); });
  let w; try { w = await essaie(new Worker('travail.js')); } catch { // certains cadres refusent un fichier : même code, assemblé sur place
    const src = await (await fetch('travail.js')).text(), noms = [...src.match(/importScripts\((.*)\)/)[1].matchAll(/'([^']+)'/g)].map(m => m[1]), parts = await Promise.all(noms.map(async n => (await fetch(n)).text())); const racine = new URL('.', document.baseURI).href;
    w = await essaie(new Worker(URL.createObjectURL(new Blob([`self.RACINE=${JSON.stringify(racine)};\n`, parts.join('\n;\n'), '\n;\n', src.replace(/importScripts\(.*\);/, '')], { type: 'text/javascript' })))); }
  w.addEventListener('message', recoit); w.addEventListener('error', e => { phase(null); erreur('Le calcul s\'est arrêté : ' + (e.message || 'erreur inconnue')); }); return W = w; })().catch(e => { enCours = null; throw e; })); }
const reste = s => s == null || !isFinite(s) ? '' : s > 90 ? `encore ${Math.round(s / 60)} min` : `encore ${Math.max(1, Math.round(s))} s`;
function recoit({ data: m }) {
  if (m.type === 'progres') { $('c-quoi').textContent = m.texte; $('c-jauge').style.width = 100 * m.part + '%'; $('c-reste').textContent = reste(m.reste); }
  else if (m.type === 'vue') { const c = $('c-vue').getContext('2d'), I = c.createImageData(m.largeur, m.hauteur); for (let i = 0; i < m.g.length; i++) { I.data[4 * i] = I.data[4 * i + 1] = I.data[4 * i + 2] = 128 + m.g[i]; I.data[4 * i + 3] = 255; } c.putImageData(I, 0, 0); if (source && source.direct) $('c-reste').textContent = `${Math.floor(m.t / 60)} min ${String(Math.floor(m.t % 60)).padStart(2, '0')} s filmées`; }
  else if (m.type === 'repli') relit(); else if (m.type === 'lue') { lue = true; choisi ? lance() : attente(); } else if (m.type === 'resultat') resultat(m.mesures); else if (m.type === 'erreur') { phase('cadre'); erreur(m.message); if (source && source.direct && lue) $('c-go').textContent = 'Relancer l\'analyse'; }
}
let lue = false;
const attente = () => { attend = true; $('c-quoi').textContent = 'Vidéo prête. J\'attends l\'essai du téléphone.'; $('c-reste').textContent = 'Il arrive tout seul quand tu as fini de taper, ou colle-le plus haut.'; $('c-jauge').style.width = '100%'; };
function lance() { phase('cours'); $('c-quoi').textContent = 'Apprentissage de tes gestes'; $('c-reste').textContent = ''; $('c-jauge').style.width = 0; courant = choisi; W.postMessage({ type: 'analyse', journal: choisi }); }

// ---------- Vidéo importée ----------
$('p-video').addEventListener('change', e => { const f = e.target.files[0]; e.target.value = ''; if (f) importe(f); });
for (const t of ['dragover', 'dragenter']) $('depot').addEventListener(t, e => { e.preventDefault(); $('depot').classList.add('sur'); }); for (const t of ['dragleave', 'drop']) $('depot').addEventListener(t, e => { e.preventDefault(); $('depot').classList.remove('sur'); }); $('depot').addEventListener('drop', e => { const f = e.dataTransfer.files[0]; if (f) importe(f); });
const attends = (n, ms) => new Promise((ok, non) => { const m = setTimeout(() => non(new Error('long')), ms); V.addEventListener(n, () => { clearTimeout(m); ok(); }, { once: true }); V.addEventListener('error', () => { clearTimeout(m); non(new Error('illisible')); }, { once: true }); });
function coupe() { if (arret) { arret(); arret = null; } if (W) W.postMessage({ type: 'stop' }); if (V.srcObject) { V.srcObject.getTracks().forEach(t => t.stop()); V.srcObject = null; } if (url) { URL.revokeObjectURL(url); url = null; } V.removeAttribute('src'); lue = false; attend = false; }
async function importe(f) {
  coupe(); erreur(''); touche = false; const moi = source = { fichier: f, nom: f.name.replace(/\.[^.]+$/, '') }; url = URL.createObjectURL(f); V.src = url;
  try { await attends('loadeddata', 20000); if (!V.videoWidth) throw 0; } catch { if (moi !== source) return; coupe(); source = null; phase(null); return erreur('Ce navigateur ne sait pas lire cette vidéo. Sur iPhone, choisis Réglages, Appareil photo, Formats, « Le plus compatible », ou essaie avec Chrome ou Edge.'); }
  if (moi !== source) return; $('c-go').textContent = 'Analyser'; $('c-go').disabled = true; phase('cadre'); $('c-note').textContent = 'Recherche des mains…'; const z = await propose().catch(() => null); if (moi !== source) return; $('c-go').disabled = false; if (!touche) pose(z); $('c-note').textContent = z ? 'Déplace-le ou change sa taille si besoin.' : 'Mains non trouvées. Déplace-le sur tes mains et règle sa taille par le coin.';
}
// Cherche l'endroit où ça bouge vite et souvent : les doigts
async function propose() {
  const L = 160, H = Math.max(40, Math.round(L * V.videoHeight / V.videoWidth)), c = el('canvas'); c.width = L; c.height = H; const g = c.getContext('2d', { willReadFrequently: true }), D = isFinite(V.duration) ? V.duration : 20, moi = source, N = 14, S = [];
  const lis = async t => { V.currentTime = t; await attends('seeked', 4000); g.drawImage(V, 0, 0, L, H); const d = g.getImageData(0, 0, L, H).data, o = new Float32Array(L * H); for (let i = 0; i < o.length; i++) o[i] = d[4 * i] * 0.3 + d[4 * i + 1] * 0.59 + d[4 * i + 2] * 0.11; return o; };
  for (let i = 0; i < N; i++) { const t = D * (0.15 + 0.7 * i / N), a = await lis(t), b = await lis(Math.min(D, t + 0.1)), z = await lis(Math.min(D, t + 0.2)); if (moi !== source) return null; S.push(a.map((v, j) => Math.min(30, Math.max(0, Math.min(Math.abs(b[j] - v), 30) + Math.min(Math.abs(z[j] - b[j]), 30) - 6)))); }
  const M = new Float32Array(L * H); for (let j = 0; j < M.length; j++) { const v = S.map(s => s[j]).sort((a, b) => a - b); M[j] = v[N >> 1] + v[Math.floor(N * 0.75)]; } V.currentTime = D * 0.4; return zone(M, L, H);
}
function zone(M, L, H) {                 // meilleur rectangle 72×58 : beaucoup de mouvement dedans, peu autour
  const I = new Float64Array((L + 1) * (H + 1)); for (let y = 0; y < H; y++) for (let x = 0; x < L; x++) I[(y + 1) * (L + 1) + x + 1] = M[y * L + x] + I[y * (L + 1) + x + 1] + I[(y + 1) * (L + 1) + x] - I[y * (L + 1) + x]; const T = I[I.length - 1], som = (x, y, w, h) => { const a = Math.max(0, x), b = Math.max(0, y), c = Math.min(L, x + w), d = Math.min(H, y + h); return I[d * (L + 1) + c] - I[b * (L + 1) + c] - I[d * (L + 1) + a] + I[b * (L + 1) + a]; }; if (T < 50) return null; let best = null;
  for (let w = Math.round(L * 0.12); w <= L * 0.6; w = Math.round(w * 1.12) + 1) { const h = Math.round(w * 58 / 72); if (h > H) break; for (let y = 0; y + h <= H; y += 2) for (let x = 0; x + w <= L; x += 2) { const s = som(x, y, w, h) / Math.pow(w * h, 0.42); if (!best || s > best.s) best = { s, x, y, w, h }; } }
  const k = 1.25, w = best.w * k, h = best.h * k; return borne({ x: (best.x + best.w / 2 - w / 2) / L, y: (best.y + best.h / 2 - h / 2) / H, w: w / L, h: h / H });
}
const rapportH = () => (V.videoWidth || 16) / (V.videoHeight || 9) * 58 / 72;
function borne(c) { let w = Math.max(0.06, Math.min(c.w, 1, 1 / rapportH())), h = w * rapportH(); return { w, h, x: Math.max(0, Math.min(1 - w, c.x)), y: Math.max(0, Math.min(1 - h, c.y)) }; }
function pose(c) { cadre = borne(c || { x: 0.3, y: 0.35, w: 0.4, h: 0.4 }); const b = $('boite').style; b.left = 100 * cadre.x + '%'; b.top = 100 * cadre.y + '%'; b.width = 100 * cadre.w + '%'; b.height = 100 * cadre.h + '%'; }
$('scene').addEventListener('pointerdown', e => { touche = true; const R = $('scene').getBoundingClientRect(), coin = e.target.id === 'coin', c0 = { ...cadre }, X = e.clientX, Y = e.clientY; if (e.target.id !== 'boite' && !coin) { pose({ ...cadre, x: (X - R.left) / R.width - cadre.w / 2, y: (Y - R.top) / R.height - cadre.h / 2 }); Object.assign(c0, cadre); } $('scene').setPointerCapture(e.pointerId); const f = q => { const dx = (q.clientX - X) / R.width, dy = (q.clientY - Y) / R.height; if (coin) { const w = Math.min(c0.w + dx, 1 - c0.x, (1 - c0.y) / rapportH()); pose({ ...c0, w }); } else pose({ ...c0, x: c0.x + dx, y: c0.y + dy }); }, z = () => { $('scene').removeEventListener('pointermove', f); $('scene').removeEventListener('pointerup', z); $('scene').removeEventListener('pointercancel', z); }; $('scene').addEventListener('pointermove', f); $('scene').addEventListener('pointerup', z); $('scene').addEventListener('pointercancel', z); });
$('boite').addEventListener('keydown', e => { touche = true; const k = { ArrowLeft: [-0.01, 0], ArrowRight: [0.01, 0], ArrowUp: [0, -0.01], ArrowDown: [0, 0.01] }[e.key]; if (k) { e.preventDefault(); pose({ ...cadre, x: cadre.x + k[0], y: cadre.y + k[1] }); } else if (e.key === '+' || e.key === '-') { const f = e.key === '+' ? 1.05 : 0.95; pose({ x: cadre.x + cadre.w * (1 - f) / 2, y: cadre.y + cadre.h * (1 - f) / 2, w: cadre.w * f }); } });
// La zone lue est un peu plus large que le cadre : de quoi suivre le téléphone quand il bouge
function fenetre() { const w = Math.min(cadre.w * 1.28, 1, 1 / rapportH()), h = w * rapportH(); return { w, h, x: Math.max(0, Math.min(1 - w, cadre.x + cadre.w / 2 - w / 2)), y: Math.max(0, Math.min(1 - h, cadre.y + cadre.h / 2 - h / 2)) }; }
$('c-go').addEventListener('click', async () => { erreur(''); try { await travail(); } catch { return erreur('Le calcul ne démarre pas dans ce navigateur. Essaie avec Chrome ou Edge à jour.'); }
  if (source.direct) { if (lue) { if (choisi) lance(); else { phase('cours'); attente(); } } else if (!arret) demarre(); return; } phase('cours'); $('c-quoi').textContent = 'Lecture de la vidéo'; $('c-jauge').style.width = 0; $('c-reste').textContent = ''; $('c-stop').textContent = 'Arrêter'; W.postMessage({ type: 'fichier', file: source.fichier, cadre: fenetre() }); });
$('c-annule').addEventListener('click', () => { coupe(); source = null; phase(null); erreur(''); scrollTo(0, 0); });
$('c-stop').addEventListener('click', () => { if (source && source.direct && arret) { arret(); arret = null; W.postMessage({ type: 'fini' }); $('c-stop').textContent = 'Arrêter'; return; } W.postMessage({ type: 'stop' }); if (arret) { arret(); arret = null; } attend = false; if (source && source.direct) { coupe(); source = null; phase(null); } else phase('cadre'); });
$('r-autre').addEventListener('click', () => { coupe(); source = null; phase(null); $('p2').scrollIntoView({ block: 'center' }); $('p-video').focus(); });

// Image affichée → gris de la zone lue
let toile = null; function gris(k) { const sx = k.x * V.videoWidth, sy = k.y * V.videoHeight, sw = k.w * V.videoWidth, sh = k.h * V.videoHeight, q = Math.min(1, 560 / sw), w = Math.max(92, Math.round(sw * q)), h = Math.max(74, Math.round(sh * q)); if (!toile || toile.canvas.width !== w || toile.canvas.height !== h) { const c = el('canvas'); c.width = w; c.height = h; toile = c.getContext('2d', { willReadFrequently: true }); toile.imageSmoothingQuality = 'high'; } toile.drawImage(V, sx, sy, sw, sh, 0, 0, w, h); const d = toile.getImageData(0, 0, w, h).data, g = new Uint8Array(w * h); for (let i = 0, j = 0; i < g.length; i++, j += 4) g[i] = (d[j] * 77 + d[j + 1] * 151 + d[j + 2] * 28) >> 8; return { g, w, h }; }
function envoie(k, t) { const { g, w, h } = gris(k); W.postMessage({ type: 'image', g: g.buffer, w, h, t }, [g.buffer]); }
// Repli : on fait défiler la vidéo quand son format ne se décode pas directement
async function relit() {
  const k = fenetre(), D = V.duration; let fini = false, der = -1, lues = 0, vu = Date.now(); $('c-quoi').textContent = 'Lecture de la vidéo'; W.postMessage({ type: 'debut' });
  if (V.error) { try { V.load(); await attends('loadeddata', 20000); } catch { phase('cadre'); return erreur('Cette vidéo est abîmée ou incomplète : copie-la à nouveau, ou essaie avec Chrome ou Edge.'); } }
  V.currentTime = 0; V.playbackRate = 1; const T0 = Date.now();
  const bout = () => { if (fini) return; fini = true; arret = null; clearInterval(garde_); V.pause(); W.postMessage({ type: 'fini' }); };
  // Vidéo abîmée : la lecture se fige sans « ended ». On garde ce qui est lu si assez d'images, sinon on arrête proprement.
  const cale = () => { if (fini) return; fini = true; arret = null; clearInterval(garde_); V.pause(); if (lues >= 100) W.postMessage({ type: 'fini' }); else { W.postMessage({ type: 'stop' }); phase('cadre'); erreur('Cette vidéo s\'est arrêtée en cours de lecture : elle est sans doute abîmée ou incomplète. Copie-la à nouveau.'); } };
  const garde_ = setInterval(() => { if (!fini && Date.now() - vu > 10000) cale(); }, 2000);
  const f = (_, m) => { if (fini) return; const t = m ? m.mediaTime : V.currentTime; if (t > der) { der = t; vu = Date.now(); lues++; envoie(k, t); if (isFinite(D)) { const q = t / D; $('c-jauge').style.width = 100 * q + '%'; $('c-reste').textContent = reste((Date.now() - T0) / Math.max(q, 0.01) * (1 - q) / 1000) + '. Garde cette page visible.'; } } V.requestVideoFrameCallback ? V.requestVideoFrameCallback(f) : setTimeout(f, 30); };
  V.addEventListener('ended', bout, { once: true }); V.addEventListener('error', cale, { once: true }); arret = () => { fini = true; clearInterval(garde_); V.pause(); }; V.requestVideoFrameCallback ? V.requestVideoFrameCallback(f) : setTimeout(f, 30); V.play().catch(() => { fini = true; clearInterval(garde_); phase('cadre'); erreur('La lecture de cette vidéo est bloquée par le navigateur.'); });
}

// ---------- Caméra de l'ordinateur ----------
$('p-direct').addEventListener('click', async () => {
  coupe(); erreur(''); try { const s = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1920 }, height: { ideal: 1080 }, frameRate: { ideal: 30 } }, audio: false }); source = { direct: true, nom: 'Caméra de l\'ordinateur' }; V.srcObject = s; await V.play(); } catch { source = null; return erreur('La caméra n\'est pas accessible ici. Filme avec un autre appareil et importe la vidéo.'); }
  $('c-go').textContent = 'Démarrer'; $('c-go').disabled = false; touche = false; pose(null); phase('cadre'); $('c-note').textContent = 'Prends ta position, pose le cadre sur tes mains et ton téléphone, puis démarre.';
});
function demarre() {
  const k = fenetre(), T0 = performance.now(); let on = true, der = -1; W.postMessage({ type: 'debut', epoque: Date.now() / 1000 }); phase('cours'); $('c-quoi').textContent = 'Ça filme. Tape sur ton téléphone.'; $('c-jauge').style.width = 0; $('c-stop').textContent = 'J\'ai fini de taper';
  const f = now => { if (!on) return; const t = ((now || performance.now()) - T0) / 1000; if (t - der > 0.02) { der = t; envoie(k, t); } V.requestVideoFrameCallback ? V.requestVideoFrameCallback(f) : setTimeout(() => f(), 30); }; V.requestVideoFrameCallback ? V.requestVideoFrameCallback(f) : f(); arret = () => { on = false; if (V.srcObject) { V.srcObject.getTracks().forEach(t => t.stop()); V.srcObject = null; } };
}

// ---------- Rapport ----------
const surDix = x => `${x.k} code${x.k > 1 ? 's' : ''} sur ${x.n}`, code = (m, n) => (m.codes || []).find(c => c.long === n);
function verdict(m) { const L = m.lettres, c = code(m, 4), a = []; if (L && m.aveugle && L.bas <= m.aveugle.p) a.push(`${pc(L.p)} des lettres d'un message, mais le français seul en retrouve déjà ${pc(m.aveugle.p)} sans image`); else if (L) a.push(`${pc(L.p)} des lettres d'un message${m.aveugle ? ` (${pc(m.aveugle.p)} par le français seul)` : ''}`); if (c) a.push(c.un.k ? `${surDix(c.un)} à 4 chiffres du premier coup` : `aucun code à 4 chiffres du premier coup`); return a.length ? 'La caméra retrouve ' + a.join(' et ') + '.' : 'Aucun texte secret n\'a pu être lu.'; }
function barre(nom, x, ref, or, unite) { if (unite) x = { ...x, unite }; const d = el('div', 'barre'), v = el('b', '', pc(x.p) + ' '); v.append(el('small', '', `(${plage(x)}, ${x.unite || x.n + ' mesures'})`)); const b = el('div', or ? 'or' : ''), i = el('i'); i.style.width = 100 * x.p + '%'; b.append(i); const u = el('u'); u.style.left = 100 * x.bas + '%'; u.style.width = 100 * (x.haut - x.bas) + '%'; b.append(u); if (ref != null) { const s = el('s'); s.style.left = 100 * ref + '%'; s.title = 'repère : ' + pc(ref); b.append(s); } d.append(el('span', '', nom), v, b); return d; }
const RANGS = { azerty: ['azertyuiop', 'qsdfghjklm', "wxcvbn'", ' '], qwerty: ['qwertyuiop', 'asdfghjkl', 'zxcvbnm', ' '], chiffres: ['123', '456', '789', '0'] };
function clavier(n, nom, T) { n.replaceChildren(); if (!nom) return; for (const r of RANGS[nom]) { const l = el('div', 'rang'); for (const c of r) { const t = T[c], k = el('div', 'touche' + (c === ' ' ? ' esp' : ''), c === ' ' ? 'espace ' : c), p = t && t.n ? t.ok / t.n : null; k.append(el('small', '', p == null ? '–' : String(Math.round(100 * p)))); if (p != null) { k.style.background = `color-mix(in srgb, var(--jaune) ${Math.round(100 * p)}%, var(--bg))`; if (p > 0.45) k.style.color = '#111'; k.title = `${t.ok} sur ${t.n}`; } l.append(k); } n.append(l); } }
// Marque les lettres fausses ou en trop (alignement au plus court)
function marque(lu, vrai) { const s = el('span'), A = [...lu], B = [...vrai], P = x => x.normalize('NFD').replace(/[\u0300-\u036f]/g, ''), a = A.length, b = B.length, D = Array.from({ length: a + 1 }, (_, i) => Array.from({ length: b + 1 }, (_, j) => i || j ? (i ? j ? 0 : i : j) : 0)); for (let i = 1; i <= a; i++) for (let j = 1; j <= b; j++) D[i][j] = Math.min(D[i - 1][j] + 1, D[i][j - 1] + 1, D[i - 1][j - 1] + (P(A[i - 1]) !== P(B[j - 1]))); const faux = new Set(); let i = a, j = b; while (i > 0 || j > 0) { if (i && j && D[i][j] === D[i - 1][j - 1] + (P(A[i - 1]) !== P(B[j - 1]))) { if (P(A[i - 1]) !== P(B[j - 1])) faux.add(i - 1); i--; j--; } else if (i && D[i][j] === D[i - 1][j] + 1) { faux.add(i - 1); i--; } else j--; } A.forEach((c, q) => s.append(faux.has(q) ? el('mark', '', c === ' ' ? '\u00a0' : c) : document.createTextNode(c))); if (!A.length) s.textContent = '(rien vu)'; return s; }
function affiche(m) {
  $('r-titre').textContent = verdict(m); const h = m.hasard, c = m.chiffres, k = m.calibrage, bits = [h && `${h.bits.toFixed(1)} bits sur 4,8 par lettre`.replace('.', ','), c && `${c.bits.toFixed(1)} bits sur 3,3 par chiffre`.replace('.', ',')].filter(Boolean);
  $('r-sous').textContent = [bits.length ? `Chaque appui livre ${bits.join(' et ')}.` : '', k.vus != null ? `Appuis repérés pendant l'apprentissage : ${pc(k.vus)}, fausses alertes : ${pc(k.faux)}.` : ''].join(' ').trim(); const B = $('r-barres'); B.replaceChildren(); const put = (...a) => a[1] && B.append(barre(...a));
  const msg = m.messages ? `${m.messages} message${m.messages > 1 ? 's' : ''}` : 'mesures'; put('Lettres d\'un message, avec l\'aide du français', m.lettres, m.aveugle && m.aveugle.p, true, msg); put('Mots entiers d\'un message', m.mots, null, true, msg); if (h) { put('Lettre au hasard, trouvée au premier choix', h.premier, 1 / 27); put('Lettre au hasard, parmi les trois premiers choix', h.trois, 3 / 27); } if (c) { put('Chiffre trouvé au premier choix', c.premier, 0.1); put('Chiffre parmi les trois premiers choix', c.trois, 0.3); } for (const q of m.codes) { put(`Code à ${q.long} chiffres, au premier essai`, q.un, 0, true); put(`Code à ${q.long} chiffres, en trois essais`, q.trois, 0); put(`Code à ${q.long} chiffres, en dix essais`, q.dix, 0); }
  clavier($('r-clavier'), m.claviers.find(x => x !== 'chiffres'), m.touches); clavier($('r-pave'), m.claviers.includes('chiffres') ? 'chiffres' : null, m.touches);
  const T = $('r-textes'); T.replaceChildren(); for (const t of m.textes || []) { const l = el('div', 'texte'); l.append(marque(t.lu, t.vrai), el('span', 'vrai', t.vrai), el('small', '', t.genre === 'code' ? (t.rang === 1 ? 'trouvé du premier coup' : t.rang ? `trouvé au ${t.rang}e essai` : 'pas dans les dix premiers') : t.genre === 'hasard' ? 'lettres au hasard' : 'message')); T.append(l); }
}
async function resultat(m) {
  phase('rapport'); affiche(m); const id = 'mesure-' + Date.now(), r = { ...m, quand: Date.now() / 1000, essai: courant.epoque, nom: source ? source.nom.slice(0, 60) : 'Essai' }; delete r.textes; dernier = m; mesures.push({ ...r, id }); historique(); sauve(); const b = await pret(); if (b) b.doc(id).set({ genre: 'mesure', m: r }).catch(() => {});
}
let dernier = null; const sauve = () => garde.ecrire('frappe-mesures', [...mesures].sort((a, b) => b.quand - a.quand).slice(0, 40));
function historique() { voir('histo', mesures.length > 0); { const a = document.activeElement; if (a && a.matches && a.matches('#h-corps input')) return; } const T = $('h-corps'); T.replaceChildren(); mesures.sort((a, b) => b.quand - a.quand).slice(0, 40).forEach(m => { const l = el('tr'), n = el('input'), t = el('td'), v = x => el('td', '', x ? pc(x.p) : '–'), c4 = code(m, 4), c6 = code(m, 6); n.value = m.nom || ''; n.id = 'nom-' + m.id; n.setAttribute('aria-label', 'Nom de l\'essai'); n.addEventListener('change', async () => { if (!mesures.includes(m)) return; m.nom = n.value.slice(0, 60); sauve(); const b = await pret(), { id, ...x } = m; if (b) b.doc(id).set({ genre: 'mesure', m: x }).catch(() => {}); }); t.append(n); const s = el('td'), x = el('button', 'lien', 'Supprimer'); x.addEventListener('click', async () => { mesures = mesures.filter(q => q !== m); sauve(); historique(); const b = await pret(); if (b) b.doc(m.id).delete().catch(() => {}); }); s.append(x); l.append(t, el('td', '', m.lettres ? pc(m.lettres.p) + (m.aveugle ? ` (${pc(m.aveugle.p)})` : '') : '–'), v(m.mots), v(m.chiffres && m.chiffres.premier), v(c4 && c4.un), v(c6 && c6.un), s); T.append(l); }); }
$('r-copier').addEventListener('click', () => { const m = dernier; if (!m) return; const L = [verdict(m)], p = (n, x) => x && L.push(`${n} : ${pc(x.p)} (95 % : ${plage(x)} ; ${x.k}/${x.n})`); p('Lettres d\'un message', m.lettres); p('Mots', m.mots); p('Français seul, sans image', m.aveugle); if (m.hasard) { p('Lettre au hasard, 1er choix', m.hasard.premier); p('Lettre au hasard, 3 premiers', m.hasard.trois); L.push(`Bits par lettre : ${m.hasard.bits.toFixed(2)}`); } if (m.chiffres) { p('Chiffre, 1er choix', m.chiffres.premier); p('Chiffre, 3 premiers', m.chiffres.trois); L.push(`Bits par chiffre : ${m.chiffres.bits.toFixed(2)}`); } for (const c of m.codes) { p(`Code à ${c.long}, 1 essai`, c.un); p(`Code à ${c.long}, 3 essais`, c.trois); p(`Code à ${c.long}, 10 essais`, c.dix); } for (const t of m.textes) L.push(`${t.lu}\t${t.vrai}`); copie(L.join('\n'), $('r-copier')); });
$('plan-note').textContent = SIM.length ? 'Lettres d\'un message retrouvées selon l\'angle, dans une simulation 3D. Ton essai dira ce qu\'il en est pour toi.' : 'Le meilleur départ : 35° de côté, un peu au-dessus des mains, à 70 cm.';
montre(role);
}
