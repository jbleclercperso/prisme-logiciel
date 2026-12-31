// Mains 3D qui écrivent sur un téléphone. Repère du téléphone : x à droite, y vers le haut de l'écran, z sort de l'écran (vers l'utilisateur).
import * as THREE from 'three';
import { GLTFLoader } from '/three/examples/jsm/loaders/GLTFLoader.js';
const V = (x, y, z) => new THREE.Vector3(x, y, z), PW = 0.0716, PH = 0.1476, PD = 0.008, KX = PW / 10, KY = 0.0086, ROWS = ['azertyuiop', 'qsdfghjklm', " wxcvbn' "];
const PAVE = ['123', '456', '789', ' 0 '];
const keyPos = c => { if (c >= '0' && c <= '9') { const r = PAVE.findIndex(x => x.includes(c)); return V(window.PAVE4 ? (PAVE[r].indexOf(c) - 1.5) * PW / 4 : (PAVE[r].indexOf(c) - 1) * PW / 3, -PH / 2 + 0.013 + (3 - r) * KY, PD / 2); } if (c === ' ') return V(0, -PH / 2 + 0.013, PD / 2); for (let r = 0; r < 3; r++) { const i = c === ' ' ? -1 : ROWS[r].indexOf(c); if (i >= 0) return V((i - 4.5 + (r === 2 ? 0.5 : 0)) * KX, -PH / 2 + 0.013 + (3 - r) * KY, PD / 2); } return V(0.028, -PH / 2 + 0.013, PD / 2); };
const seedR = s => () => { s |= 0; s = s + 0x6D2B79F5 | 0; let t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const FN = ['index-finger', 'middle-finger', 'ring-finger', 'pinky-finger'], CH = ['phalanx-proximal', 'phalanx-intermediate', 'phalanx-distal', 'tip'], TH = ['thumb-metacarpal', 'thumb-phalanx-proximal', 'thumb-phalanx-distal', 'thumb-tip'];
class Hand {
  constructor(gltf, side, scene, skin) {
    this.side = side; this.root = gltf.scene; scene.add(this.root); this.root.updateMatrixWorld(true); this.b = {};
    this.root.traverse(o => { if (o.isSkinnedMesh) { o.material = skin; o.frustumCulled = false; o.castShadow = o.receiveShadow = true; this.mesh = o; } });
    for (const b of this.mesh.skeleton.bones) this.b[b.name] = b;
    this.rest = {}; for (const n in this.b) { const p = V(0, 0, 0), q = new THREE.Quaternion(), s = V(1, 1, 1); this.b[n].matrixWorld.decompose(p, q, s); this.rest[n] = { p, q }; this.s = s; }
    for (const n in this.rest) if (n !== 'wrist') this.rest[n].p.sub(this.rest.wrist.p).multiplyScalar(1.15).add(this.rest.wrist.p); this.s = this.s.clone().multiplyScalar(1.15);
    const w = this.rest.wrist.p, m = this.rest['middle-finger-phalanx-proximal'].p, i = this.rest['index-finger-phalanx-proximal'].p, k = this.rest['pinky-finger-phalanx-proximal'].p;
    const f = m.clone().sub(w).normalize(), r = (side ? k.clone().sub(i) : i.clone().sub(k)).normalize(), up = r.clone().cross(f).normalize(); r.copy(f).cross(up);
    this.inv = new THREE.Matrix4().makeBasis(r, up, f.clone().negate()).setPosition(w).invert(); this.th = {};
    this.sleeve = new THREE.Mesh(new THREE.CapsuleGeometry(0.036, 0.26, 6, 16), new THREE.MeshStandardMaterial({ color: 0x33415c, roughness: 0.95 })); this.sleeve.castShadow = true; scene.add(this.sleeve);
  }
  // M : pose du poignet dans le monde (x droite de la main, y dos de la main, −z doigts) ; curl : plis des quatre doigts ; tip : cible du pouce ou de l'index
  pose(M, curl, tip, who = 'pouce') {
    const T = M.clone().multiply(this.inv), Tq = new THREE.Quaternion().setFromRotationMatrix(T), J = {}; for (const n in this.rest) J[n] = { p: this.rest[n].p.clone().applyMatrix4(T), q: Tq.clone().multiply(this.rest[n].q) };
    const chain = (names, a) => { const o = names.map(n => ({ p: J[n].p.clone(), q: J[n].q.clone() })), turn = (i, axis, ang) => { const Q = new THREE.Quaternion().setFromAxisAngle(axis.clone().applyQuaternion(o[i].q), ang); for (let k = i; k < 4; k++) { if (k > i) o[k].p.sub(o[i].p).applyQuaternion(Q).add(o[i].p); o[k].q.premultiply(Q); } }; turn(0, V(0, 1, 0), a[0]); turn(0, V(1, 0, 0), -a[1]); turn(1, V(1, 0, 0), -a[2]); turn(2, V(1, 0, 0), -a[3]); return o; };
    const ik = (names, key, rest, lo, hi) => { let bw = 1e-5; if (this.biais && key === 't') { rest = rest.map((r, k) => r + this.biais[k]); bw = 6e-5; }
      let a = this.th[key] || rest.slice(); for (let it = 0; it < 14; it++) { const e = tip.clone().sub(chain(names, a)[3].p); if (e.length() < 2e-4) break;
        const Jc = a.map((_, k) => { const b = a.slice(); b[k] += 1e-3; return chain(names, b)[3].p.sub(chain(names, a)[3].p).multiplyScalar(1e3); }), bias = a.map((v, k) => (rest[k] - v) * bw);
        const n = 4, A = [], y = []; for (let i = 0; i < n; i++) { A.push([]); for (let j = 0; j < n; j++) A[i].push(Jc[i].dot(Jc[j]) + (i === j ? 1.5e-5 + (bw > 1e-5 ? bw : 0) : 0)); y.push(Jc[i].dot(e) + bias[i]); }
        for (let i = 0; i < n; i++) for (let r = i + 1; r < n; r++) { const f = A[r][i] / A[i][i]; for (let c = i; c < n; c++) A[r][c] -= f * A[i][c]; y[r] -= f * y[i]; } const x = []; for (let i = n - 1; i >= 0; i--) { let s = y[i]; for (let c = i + 1; c < n; c++) s -= A[i][c] * x[c]; x[i] = s / A[i][i]; }
        a = a.map((v, k) => Math.max(lo[k], Math.min(hi[k], v + Math.max(-0.4, Math.min(0.4, x[k]))))); }
      this.th[key] = a; chain(names, a).forEach((o, k) => { J[names[k]] = o; }); const d = tip.clone().sub(J[names[3]].p); this.err = d.length(); [0.4, 0.8, 1, 1].forEach((k, i) => J[names[i]].p.addScaledVector(d, k)); };
    for (let f = 0; f < 4; f++) { const names = CH.map(c => FN[f] + '-' + c); if (who === 'index' && f === 0) { ik(names, 'i', [0, 0.4, 0.5, 0.3], [-0.5, -0.5, 0, 0], [0.5, 1.5, 1.6, 1.0]); continue; } chain(names, curl[f]).forEach((o, k) => { J[names[k]] = o; }); }
    if (who === 'pouce') ik(TH, 't', [0, 0, 0.3, 0.4], [-1.3, -1.0, -0.2, -0.3], [1.3, 1.1, 1.0, 1.3]); else chain(TH, [0, 0.1, 0.2, 0.2]).forEach((o, k) => { J[TH[k]] = o; });
    const inv = new THREE.Matrix4().copy(this.b.wrist.parent.matrixWorld).invert(), m = new THREE.Matrix4(); for (const n in J) { m.compose(J[n].p, J[n].q, this.s).premultiply(inv); m.decompose(this.b[n].position, this.b[n].quaternion, this.b[n].scale); }
    const az = V(0, 0, 1).transformDirection(M), p = V(0, 0, 0).setFromMatrixPosition(M); this.sleeve.position.copy(p).addScaledVector(az, 0.2); this.sleeve.quaternion.setFromUnitVectors(V(0, 1, 0), az); return J;
  }
}
let R3, scene, cam, H, phone, W, HH, lampe;
window.setup = async ({ w = 960, h = 540, skin = 0xd9a07f, coque = 0x24262b, seed = 3 } = {}) => {
  W = w; HH = h; const R = seedR(seed); R3 = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }); R3.setSize(w, h, false); R3.shadowMap.enabled = true; scene = new THREE.Scene(); scene.background = new THREE.Color(0x9a948a); cam = new THREE.PerspectiveCamera(50, w / h, 0.01, 10);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x887766, 1.4)); const l = lampe = new THREE.DirectionalLight(0xfff2e0, 2.0); l.position.set(0.7, 1.5, -0.8); l.castShadow = true; l.shadow.mapSize.set(512, 512); Object.assign(l.shadow.camera, { left: -.4, right: .4, top: .4, bottom: -.4 }); scene.add(l);
  // Peau et vêtement avec un grain, comme une vraie image
  const grain = (c, amp, n = 128) => { const k = document.createElement('canvas'); k.width = k.height = n; const g = k.getContext('2d'); g.fillStyle = '#' + new THREE.Color(c).getHexString(); g.fillRect(0, 0, n, n); for (let i = 0; i < 1500; i++) { g.fillStyle = R() > 0.5 ? `rgba(255,255,255,${amp * R()})` : `rgba(0,0,0,${amp * R()})`; const s = 1 + 6 * R(); g.fillRect(R() * n, R() * n, s, s); } const t = new THREE.CanvasTexture(k); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = t.wrapT = THREE.RepeatWrapping; return t; };
  const add = (geo, map, x, y, z) => { const m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map, roughness: 0.9 })); m.position.set(x, y, z); m.receiveShadow = true; scene.add(m); return m; };
  const shirt = grain(0x46556f, 0.12); shirt.repeat.set(4, 4); add(new THREE.CapsuleGeometry(0.19, 0.42, 8, 24), shirt, 0, 0.0, 0.36); add(new THREE.SphereGeometry(0.1, 24, 18), grain(skin, 0.08), 0, 0.42, 0.3);
  for (let i = 0; i < 14; i++) add(new THREE.BoxGeometry(0.1 + 0.4 * R(), 0.1 + 0.5 * R(), 0.1), grain(new THREE.Color(R(), R(), R()).lerp(new THREE.Color(0x888888), 0.6), 0.1), -1.6 + 3.2 * R(), -0.7 + 1.6 * R(), 1.4 + 0.5 * R());
  phone = new THREE.Group(); const body = new THREE.Mesh(new THREE.BoxGeometry(PW, PH, PD), new THREE.MeshStandardMaterial({ color: coque, roughness: 0.35, metalness: 0.2 })); body.castShadow = body.receiveShadow = true; phone.add(body);
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(PW * 0.95, PH * 0.96), new THREE.MeshBasicMaterial({ color: 0xd5dae2 })); scr.position.z = PD / 2 + 1e-4; phone.add(scr); const bump = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.03, 0.003), new THREE.MeshStandardMaterial({ color: 0x3a3d44, roughness: 0.3 })); bump.position.set(0.018, 0.052, -PD / 2 - 0.001); phone.add(bump); for (const [x, y] of [[0.011, 0.058], [0.025, 0.058], [0.011, 0.045]]) { const o = new THREE.Mesh(new THREE.CylinderGeometry(0.0055, 0.0055, 0.002, 20), new THREE.MeshStandardMaterial({ color: 0x08090b, roughness: 0.1 })); o.rotation.x = Math.PI / 2; o.position.set(x, y, -PD / 2 - 0.003); phone.add(o); }
  scene.add(phone); const mat = new THREE.MeshStandardMaterial({ map: grain(skin, 0.1), roughness: 0.6 }), L = new GLTFLoader(), g = await Promise.all(['left', 'right'].map(s => L.loadAsync(`/hands/${s}.glb`))); H = g.map((x, i) => new Hand(x, i, scene, mat));
  if (window.initVision) await initVision();
};
// Prises en main, dans le repère du téléphone : poignet, direction des doigts, dos de la main
const C4 = [[0, 0.8, 0.9, 0.5], [0, 0.95, 1.0, 0.5], [0, 1.0, 1.05, 0.5], [0, 1.0, 1.05, 0.5]];
const GRIP = [
  { w: V(-0.052, -0.118, -0.022), f: V(0.36, 0.92, -0.12), up: V(-0.55, 0.1, -0.83), curl: C4 },
  { w: V(0.052, -0.118, -0.022), f: V(-0.36, 0.92, -0.12), up: V(0.55, 0.1, -0.83), curl: C4 }];
window.GRIP = GRIP; window.THREE = THREE; Object.defineProperty(window, 'HANDS', { get: () => H });
const euler = (a, m) => { const M = new THREE.Matrix4().compose(V(a[0], a[1], a[2]), new THREE.Quaternion().setFromEuler(new THREE.Euler(a[3], a[4], a[5], 'YXZ')), V(1, 1, 1)); if (!m) return M; const F = new THREE.Matrix4().makeScale(-1, 1, 1); return F.clone().multiply(M).multiply(F); };
window.TENUE = [0.0607, -0.1518, -0.0219, 1.2803, 2.3576, 2.1515];
const basis = (g) => { const z = g.f.clone().normalize().negate(), y = g.up.clone(); y.addScaledVector(z, -y.dot(z)).normalize(); return new THREE.Matrix4().makeBasis(y.clone().cross(z), y, z).setPosition(g.w); };
const REPOS = [V(-0.017, -0.040, 0.016), V(0.017, -0.040, 0.016)];
// styles : deux (pouces), un (pouce droit, main droite seule), index (index droit, téléphone dans la main gauche)
window.plan = (keys, style, seed, vie) => { const R = seedR(seed), g = () => Math.sqrt(-2 * Math.log(R() + 1e-9)) * Math.cos(6.283 * R()); let last = 1; return keys.map(k => { const p = keyPos(k.c); let s = 1; if (style === 'deux') { s = k.c === ' ' ? 1 - last : p.x > 0.001 ? 1 : p.x < -0.001 ? 0 : last; last = s; if (k.c === ' ') p.x = s ? 0.012 : -0.012; } p.x += (vie ? 0.0015 : 0.0011) * g(); p.y += (vie ? 0.0016 : 0.0013) * g(); return { t: k.t, c: k.c, s, p, r: vie ? [0.12 * g(), 0.1 * g(), 0.15 * g(), 0.15 * g()].map(v => v * (window.IRR || 0.4)) : null, up: 0.13 + 0.07 * R(), dn: 0.10 + 0.06 * R(), h: 0.007 + 0.005 * R() }; }); };
// Hésitations : le pouce s'approche d'une touche sans appuyer
window.feintes = (ev, seed) => { const R = seedR(seed + 900), out = ev.slice(); for (let i = 1; i < ev.length; i++) if (ev[i].t - ev[i - 1].t > 0.3 && R() < 0.12) { const L = ev[0].c >= '0' && ev[0].c <= '9' ? '0123456789' : 'azertyuiopqsdfghjklmwxcvbn', s = R() < 0.5 ? 0 : 1, c = [...L].filter(c => (keyPos(c).x >= 0) === !!s); out.push({ t: (ev[i].t + ev[i - 1].t) / 2, s: ev[i].s === ev[i - 1].s ? 1 - ev[i].s : s, p: keyPos(c[Math.floor(R() * c.length)]), up: 0.12, dn: 0.12, h: 0.007, faux: 0.004 + 0.003 * R() }); } return out.sort((a, b) => a.t - b.t); };
const smooth = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x), noise = (t, s) => Math.sin(t * 0.9 + s) + 0.6 * Math.sin(t * 2.3 + 2.1 * s) + 0.35 * Math.sin(t * 5.1 + 3.7 * s) + 0.12 * Math.sin(t * 11.3 + 1.3 * s);
window.tipAt = (ev, t, s, style) => { const mine = ev.filter(e => e.s === s), rest = style === 'index' ? V(0.01, -0.03, 0.03) : REPOS[s].clone(); let p = rest.clone(); 
  let a = null, b = null; for (const e of mine) { if (e.t <= t) a = e; else if (!b) b = e; } const lift = V(0, 0.001, 0), at = e => e.p.clone().add(lift);
  if (a) { p = at(a); const w = smooth((t - a.t - 0.045) / 0.35); p.lerp(rest, 0.55 * w); if (a.r) { p.x += 0.0012 * noise(t * 1.3, s + 3) * w; p.y += 0.0012 * noise(t * 1.1, s + 7) * w; } p.z = PD / 2 + 0.0065 + a.h * smooth((t - a.t - 0.035) / a.dn); } if (b) { const q = smooth(1 - (b.t - 0.02 - t) / b.up); p.lerp(V(at(b).x, at(b).y, PD / 2 + 0.0065 + b.h), q); p.z -= b.h * smooth(1 - (b.t - t) / 0.055) ; p.z = Math.max(p.z, PD / 2 + 0.0055 + (b.faux || 0)); if (a && a.faux && t - a.t < 0.05) p.z = Math.max(p.z, PD / 2 + 0.0055 + a.faux); } return p; };
window.pose = (ev, t, style, seed, o = {}) => {
  const k = o.tremble === undefined ? 1 : o.tremble; let push = 0, px = 0; for (const e of ev) { if (e.faux) continue; const d = t - e.t; if (d > -0.02 && d < 0.25) { const r = Math.exp(-Math.max(0, d) / 0.05) * (d < 0 ? 1 + d / 0.02 : 1); push += r; px += r * e.p.x; } }
  phone.position.set(0.003 * k * noise(t, seed), 0.003 * k * noise(t, seed + 5), 0.0025 * k * noise(t, seed + 9) - 0.0004 * push); phone.rotation.set(-(o.incline === undefined ? 0.75 : o.incline) + 0.012 * k * noise(t, seed + 2) + 0.004 * push, 0.012 * k * noise(t, seed + 3) - 0.15 * px, 0.012 * k * noise(t, seed + 4) + (o.roulis || 0), 'YXZ'); const v = o.vie || 0, sl = (j) => v * (Math.sin(seed * 1.7 * (1 + j * 0.37) + j) + 0.5 * noise(t * 0.25, seed + 20 + j));
  if (v) { phone.rotation.x += 0.05 * sl(1); phone.rotation.y += 0.035 * sl(2); phone.rotation.z += 0.035 * sl(3); phone.position.add(V(0.006 * sl(4), 0.006 * sl(5), 0.005 * sl(6))); lampe.intensity = 2 * (1 + 0.04 * sl(7)); }
  phone.updateMatrixWorld(true); const P = phone.matrixWorld, wr = [];
  for (const s of [0, 1]) { const G = GRIP[s]; if (style === 'un' && s === 0) { H[0].root.visible = H[0].sleeve.visible = false; continue; } H[s].root.visible = H[s].sleeve.visible = true; const tip = tipAt(ev, t, s, style);
    if (style === 'index' && s === 1) { const g = { w: tip.clone().add(V(0.05, -0.10, 0.11)), f: V(-0.25, 0.75, -0.6), up: V(0.25, 0.6, 0.75) }; H[1].pose(P.clone().multiply(basis(g)), [[0, 0.4, 0.5, 0.3], [0, 1.0, 1.2, 0.7], [0, 1.1, 1.3, 0.7], [0, 1.1, 1.3, 0.7]], tip.applyMatrix4(P), 'index'); continue; }
    let u = null, w = null; if (v) for (const e of ev) if (e.s === s && e.r) { if (e.t <= t) u = e; else if (!w) w = e; }   // posture du pouce : propre à chaque appui, transition continue
    H[s].biais = !v ? null : !u ? w && w.r : !w ? u.r : u.r.map((x, j) => x + (w.r[j] - x) * smooth((t - u.t - 0.04) / Math.max(0.05, w.t - u.t - 0.06))); const B = euler(v ? TENUE.map((q, j) => q + (j < 3 ? 0.0018 : 0.035) * sl(8 + j + 6 * s)) : TENUE, s === 0), goal = style === 'index' ? V(-0.03, -0.01, 0.012) : tip; B.setPosition(V(0, 0, 0).setFromMatrixPosition(B).add(V((tip.x - REPOS[s].x) * 0.05, (tip.y - REPOS[s].y) * 0.06, 0)));
    // Les doigts qui tiennent restent en place : seul le pouce avance, base comprise, pour les touches lointaines
    const at = goal.clone().applyMatrix4(P); H[s].pose(P.clone().multiply(B), G.curl, at); } };
window.view = C => { cam.fov = C.fov || 40; cam.position.set(...C.pos); cam.up.set(0, 1, 0); cam.lookAt(...(C.at || [0, 0, 0])); cam.updateProjectionMatrix(); if (C.tilt) cam.rotateZ(C.tilt); };
window.shot = () => { R3.render(scene, cam); return R3.domElement; };
window.err = () => H.map(h => h.err);
window.ready = true;
// Rendu d'une seule fenêtre autour des mains, dans l'image complète de hauteur px : rapide et fidèle à la résolution réelle
const c1 = document.createElement('canvas'), c2 = document.createElement('canvas'), g2 = c2.getContext('2d', { willReadFrequently: true });
window.film = async ({ c, ev, i0, n, seed, FW, FH }) => {      // → gris 8 bits, n images FW×FH
  const fps = c.ips || 30, k = c.px / HH, out = new Uint8Array(n * Math.min(200, FH) * Math.round(FW * Math.min(200, FH) / FH)), sc = window.SC; window.view({ pos: c.cam.pos, fov: c.fov, at: c.at || [0, -0.055, 0] }); cam.aspect = 16 / 9;
  const FHp = c.px, FWp = Math.round(c.px * 16 / 9), ss = Math.max(1, Math.min(1.5, 300 / FH)), OH = Math.min(200, FH), OW = Math.round(FW * OH / FH); R3.setSize(FW * ss, FH * ss, false); cam.setViewOffset(FWp, FHp, (FWp - FW) / 2, (FHp - FH) / 2, FW, FH); cam.updateProjectionMatrix(); c1.width = Math.round(FW * ss); c1.height = Math.round(FH * ss); if (!window.c4) window.c4 = document.createElement('canvas'); c4.width = OW; c4.height = OH; const g4 = c4.getContext('2d', { willReadFrequently: true }); g4.imageSmoothingQuality = 'high'; c2.width = FW; c2.height = FH; const g1 = c1.getContext('2d'); let jpg = null;
  for (let i = 0; i < n; i++) { const t = (i0 + i) / fps, sub = c.bouge ? 3 : 1; for (let q = 0; q < sub; q++) { pose(ev, t - (sub > 1 ? (q - 1) / sub / fps * 0.9 : 0), c.style, seed, c); R3.render(scene, cam); g1.globalAlpha = 1 / (q + 1); g1.drawImage(R3.domElement, 0, 0); }
    g2.filter = `${c.flou ? `blur(${c.flou}px)` : ''} ${c.nuit ? `brightness(${c.nuit})` : ''}`.trim() || 'none'; g2.imageSmoothingQuality = 'high'; g2.drawImage(c1, 0, 0, FW, FH); g2.filter = 'none';
    if (c.bruit) { const d = g2.getImageData(0, 0, FW, FH), a = d.data; let s = ((i0 + i) * 7919 + seed * 31) | 0; for (let j = 0; j < a.length; j += 4) { s = Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + j | 0; const v = (((s >>> 8) & 255) + ((s >>> 16) & 255) - 255) / 255 * c.bruit * 1.7; a[j] += v; a[j + 1] += v * 0.9; a[j + 2] += v * 1.2; } g2.putImageData(d, 0, 0); }
    if (c.jpeg) { const im = await createImageBitmap(await new Promise(r => c2.toBlob(r, 'image/jpeg', c.jpeg))); g2.drawImage(im, 0, 0); im.close(); } if (i === 0) jpg = c2.toDataURL('image/jpeg', 0.9);
    g4.drawImage(c2, 0, 0, OW, OH); const d = g4.getImageData(0, 0, OW, OH).data, o = i * OW * OH; for (let j = 0; j < OW * OH; j++) out[o + j] = (d[j * 4] * 77 + d[j * 4 + 1] * 151 + d[j * 4 + 2] * 28) >> 8; }
  let s = ''; const B = 32768; for (let i = 0; i < out.length; i += B) s += String.fromCharCode.apply(null, out.subarray(i, i + B)); return { b: btoa(s), jpg };
};
