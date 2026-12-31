// az : angle de côté, el : hauteur, d : distance (m), px : hauteur de l'image complète, ang : champ vertical de la caméra (°)
const cam = (az, el, d) => { az *= Math.PI / 180; el *= Math.PI / 180; return { pos: [d * Math.sin(az) * Math.cos(el), d * Math.sin(el), -d * Math.cos(az) * Math.cos(el)] }; };
const B = { cam: cam(35, 15, 0.7), px: 720, fov: 42, style: 'deux', bruit: 5, jpeg: 0.8 }, C = { ref: { ...B, vie: 0 } };
B.vie = 1; C.vivant = B; C.irregulier = { ...B, irr: 1 };
C.face = { ...B, cam: cam(0, 15, 0.7) }; C.cote60 = { ...B, cam: cam(60, 15, 0.7) }; C.profil = { ...B, cam: cam(90, 15, 0.7) }; C.gauche = { ...B, cam: cam(-35, 15, 0.7) };
C.bas = { ...B, cam: cam(35, -5, 0.7) }; C.haut = { ...B, cam: cam(35, 30, 0.7) }; C.plat = { ...B, incline: 1.2 }; C.redresse = { ...B, incline: 0.45 };
C.p1080 = { ...B, px: 1080 }; C.p480 = { ...B, px: 480 }; C.p360 = { ...B, px: 360 }; C.loin = { ...B, cam: cam(35, 15, 1.5) }; C.loin1080 = { ...C.loin, px: 1080 }; C.pres1080 = { ...B, cam: cam(35, 15, 0.45), px: 1080 };
C.sombre = { ...B, nuit: 0.3, bruit: 22, bouge: true }; C.flou = { ...B, flou: 2.5 }; C.messagerie = { ...B, px: 480, jpeg: 0.25 }; C.i60 = { ...B, ips: 60 }; C.i15 = { ...B, ips: 15, bouge: true };
C.un = { ...B, style: 'un' }; C.index = { ...B, style: 'index' }; C.remue = { ...B, tremble: 3, vie: 2 }; C.fonce = { ...B, skin: 0x6b4430 }; C.pire = { ...B, cam: cam(20, 5, 1.2), px: 480, nuit: 0.4, bruit: 16, bouge: true, jpeg: 0.4 };
C.deplace = { ...B, cam2: cam(39, 17, 0.74) };
C.android = { ...B, pave4: true };
module.exports = C;
