"""0.40 (E, intégrations) : fichiers vers le téléphone (faux récepteur LocalSend), alertes à seuils et réarmement,
réglages à la voix, mails suivis (faux IMAP / SMTP), QR code. Aucun envoi réel, aucune fenêtre."""
import hashlib
import io
import json
import os
import re
import socket
import socketserver
import ssl
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import redirect_stdout
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
TMP = Path(tempfile.mkdtemp(prefix="jarvis_integ_"))

from jarvis import config as C  # noqa: E402
C.DATA = TMP / "data"                       # jamais les vrais réglages ni l'état de JB
C.DATA.mkdir(parents=True, exist_ok=True)
from jarvis import alertes as A, artefacts, direct, qr, tools  # noqa: E402
from jarvis.tools import mail as M, telephone as T  # noqa: E402
from jarvis.tools.registry import runtime  # noqa: E402

CFG = C.load_config()
runtime.config = CFG


def _dernier_item(genre: str) -> dict:
    items = [i for i in artefacts._etat["items"] if i["genre"] == genre]
    assert items, f"aucun encadré {genre}"
    return items[-1]


# =========================================================================== faux récepteur LocalSend
def _certificat() -> tuple[str, str]:
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LocalSend User")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(dt.datetime(2020, 1, 1))
            .not_valid_after(dt.datetime(2040, 1, 1)).sign(key, hashes.SHA256()))
    c, k = TMP / "cert.pem", TMP / "key.pem"
    c.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    k.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return str(c), str(k)


class FauxTelephone:
    """Récepteur LocalSend v2 minimal, en HTTPS auto-signé, sur 127.0.0.1."""

    def __init__(self, mode: str = "ok"):
        self.mode, self.recus, self.prepares = mode, {}, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj=None):
                data = json.dumps(obj).encode() if obj is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                path, _, query = self.path.partition("?")
                q = dict(x.split("=", 1) for x in query.split("&") if "=" in x)
                if path == "/api/localsend/v2/register":
                    return self._json(200, {"alias": "Pixel de JB", "version": "2.1", "deviceModel": "Pixel",
                                            "deviceType": "mobile", "fingerprint": "abc123", "port": outer.port,
                                            "protocol": "https", "download": False})
                if path == "/api/localsend/v2/prepare-upload":
                    req = json.loads(body)
                    outer.prepares.append(req)
                    if outer.mode == "refus":
                        return self._json(403)
                    if outer.mode == "pin" and q.get("pin") != "4321":
                        return self._json(401)
                    outer.files = req["files"]
                    return self._json(200, {"sessionId": "s1", "files": {k: "tok-" + k for k in req["files"]}})
                if path == "/api/localsend/v2/upload":
                    if q.get("sessionId") != "s1" or q.get("token") != "tok-" + q.get("fileId", ""):
                        return self._json(403)
                    meta = outer.files[q["fileId"]]
                    if meta.get("sha256") and hashlib.sha256(body).hexdigest() != meta["sha256"]:
                        return self._json(422)
                    outer.recus[meta["fileName"]] = body
                    return self._json(200)
                if path == "/api/localsend/v2/cancel":
                    return self._json(200)
                self._json(404)

        cert, key = _certificat()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.srv.socket = ctx.wrap_socket(self.srv.socket, server_side=True)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def _reglages_tel(**kw):
    CFG["telephone"] = {**CFG.get("telephone", {}), "balayage": False, "telegram": False, "attente_acceptation": 10,
                        "port_page": 0, **kw}


def test_localsend_envoi_et_memoire():
    T._multicast = lambda attente: []            # jamais d'annonce sur le vrai réseau pendant les essais
    tel = FauxTelephone()
    try:
        f = TMP / "facture.pdf"
        f.write_bytes(os.urandom(70000))
        dev = T.interroger("127.0.0.1", tel.port, timeout=3)
        assert dev and dev["alias"] == "Pixel de JB" and dev["protocol"] == "https" and dev["type"] == "mobile"
        assert T.balayer(["127.0.0.1"], tel.port, timeout=3)[0]["alias"] == "Pixel de JB"
        _reglages_tel(adresse="127.0.0.1", port=tel.port)
        out = T.envoyer([f])
        assert out.startswith("C'est sur ton téléphone (Pixel de JB)"), out
        assert tel.recus["facture.pdf"] == f.read_bytes()
        info = tel.prepares[0]["info"]
        assert info["deviceType"] == "desktop" and info["version"] == "2.0" and info["protocol"] in ("http", "https")
        fiche = list(tel.prepares[0]["files"].values())[0]
        assert fiche["fileName"] == "facture.pdf" and fiche["size"] == 70000 and fiche["fileType"] == "application/pdf"
        memo = T.memoire()["telephone"]
        assert memo["alias"] == "Pixel de JB" and memo["port"] == tel.port
        assert _dernier_item("telephone")["donnees"]["etat"] == "ok"
        # mémorisé : retrouvé sans adresse réglée
        _reglages_tel(adresse="")
        tel.recus.clear()
        assert T.envoyer([f]).startswith("C'est sur ton téléphone")
        assert "facture.pdf" in tel.recus
    finally:
        tel.stop()


def test_localsend_refus_et_pin():
    T._multicast = lambda attente: []
    tel = FauxTelephone("refus")
    try:
        f = TMP / "photo.jpg"
        f.write_bytes(b"\xff\xd8" + os.urandom(500))
        _reglages_tel(adresse="127.0.0.1", port=tel.port)
        out = T.envoyer([f])
        assert out.startswith("ERREUR") and "refusé" in out and not tel.recus, out
        tel.mode = "pin"
        out = T.envoyer([f])
        assert "PIN" in out, out
        _reglages_tel(adresse="127.0.0.1", port=tel.port, pin="4321")
        assert T.envoyer([f]).startswith("C'est sur ton téléphone") and "photo.jpg" in tel.recus
    finally:
        tel.stop()
        _reglages_tel(pin="")


def test_repli_page_qr():
    T._multicast = lambda attente: []
    (C.DATA / "telephone.json").unlink(missing_ok=True)
    _reglages_tel(adresse="")
    f = TMP / "notice.pdf"
    f.write_bytes(b"%PDF-1.4 notice")
    out = T.envoyer([f])
    assert "QR code" in out and "LocalSend" in out, out          # pas encore connecté : le guide est donné
    item = _dernier_item("telephone")
    d = item["donnees"]
    assert d["etat"] == "qr" and d["qr"].startswith("<svg") and d["fichiers"][0]["nom"] == "notice.pdf"
    port, token = T._page["port"], T._page["token"]
    assert d["url"].endswith(f":{port}/{token}/")
    page = urllib.request.urlopen(f"http://127.0.0.1:{port}/{token}/", timeout=5).read().decode()
    assert "notice.pdf" in page
    data = urllib.request.urlopen(f"http://127.0.0.1:{port}/{token}/0/notice.pdf", timeout=5).read()
    assert data == f.read_bytes()
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/mauvais/0/x", timeout=5)
        assert False, "sans jeton, rien n'est servi"
    except urllib.error.HTTPError as e:
        assert e.code == 404
    T._page["fin"] = 0                            # la page s'éteint


def test_designation_des_fichiers():
    from jarvis.tools import files
    dl, img = TMP / "Downloads", TMP / "Pictures"
    dl.mkdir(exist_ok=True)
    (img / "Screenshots").mkdir(parents=True, exist_ok=True)
    vieux, recent = dl / "ancien.pdf", dl / "recu.pdf"
    vieux.write_bytes(b"1")
    os.utime(vieux, (time.time() - 3600, time.time() - 3600))
    recent.write_bytes(b"2")
    (dl / "image.png").write_bytes(b"3")
    os.utime(dl / "image.png", (time.time() - 7200, time.time() - 7200))
    cap = img / "Screenshots" / "Capture.png"
    cap.write_bytes(b"4")
    orig = files._known_folders
    files._known_folders = lambda: {**orig(), "telechargements": dl, "images": img}
    try:
        assert T.designer("le dernier PDF téléchargé") == [recent]
        assert T.designer("le dernier fichier téléchargé") == [recent]
        assert T.designer("la dernière capture d'écran") == [cap]
        assert T.designer("recu.pdf") == [recent]
        assert T.designer(str(vieux)) == [vieux]

        class Coeur:
            derniers_fichiers = [str(vieux), str(recent)]
        runtime.core = Coeur()
        os.utime(vieux, None)
        assert T.designer("ça") == [recent, vieux]               # fichiers glissés récemment, le dernier d'abord
        runtime.core = None
        out = tools.execute("envoyer_fichier_telephone", {"designation": "rien du tout"})
        assert out.startswith("ERREUR") and "quel fichier" in out
    finally:
        files._known_folders = orig
        runtime.core = None


def test_ordres_directs_integrations():
    for text, outil in [("envoie le dernier PDF téléchargé sur mon tel", "envoyer_fichier_telephone"),
                        ("Jarvis, envoie ça sur mon téléphone", "envoyer_fichier_telephone"),
                        ("transfère la dernière photo sur mon portable", "envoyer_fichier_telephone"),
                        ("affiche-moi les mails suivis auxquels je n'ai pas répondu et propose-moi des réponses", "mails_suivis"),
                        ("montre mes mails suivis", "mails_suivis"),
                        ("préviens-moi à 50 % de ma limite Claude", "alertes"),
                        ("où en est mon forfait Claude", "alertes")]:
        o = direct.match(text, CFG)
        assert o is not None and o.tool == outil, (text, o)
    assert direct.match("préviens-moi dans 10 minutes", CFG).tool == "minuteur"
    assert direct.match("envoie un mail à Paul", CFG) is None or direct.match("envoie un mail à Paul", CFG).tool != "envoyer_fichier_telephone"


# =========================================================================== QR code
def _lire_qr(m):
    """Relecture indépendante : format, démasquage, parcours en zigzag → octets de données (1 bloc)."""
    n = len(m)
    fmt = 0
    for i in range(6):
        fmt |= m[i][8] << i                       # première copie, colonne 8 (bits 0..5)
    fmt |= m[7][8] << 6 | m[8][8] << 7 | m[8][7] << 8
    for i in range(9, 15):
        fmt |= m[8][14 - i] << i
    fmt ^= 0x5412
    level, mask = fmt >> 13, (fmt >> 10) & 7
    reserve = [[False] * n for _ in range(n)]
    for y in range(n):
        for x in range(n):
            if (x < 9 and y < 9) or (x < 9 and y >= n - 8) or (x >= n - 8 and y < 9) or x == 6 or y == 6:
                reserve[y][x] = True
    ver = (n - 17) // 4
    if ver >= 2:                                  # un seul motif d'alignement jusqu'à la version 6
        c = n - 7
        for y in range(c - 2, c + 3):
            for x in range(c - 2, c + 3):
                reserve[y][x] = True
    masques = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
               lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
               lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
               lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0]
    bits = []
    col, montant = n - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        rangées = range(n - 1, -1, -1) if montant else range(n)
        for y in rangées:
            for x in (col, col - 1):
                if not reserve[y][x]:
                    bits.append(int(m[y][x]) ^ int(masques[mask](x, y)))
        montant = not montant
        col -= 2
    octets = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    return level, mask, ver, octets


def test_qr_code():
    texte = "http://192.168.1.20:53318/AbCdEfGhIjKl/"
    m = qr.matrice(texte)
    n = len(m)
    assert n in (29, 33) and qr.matrice(texte) == m                    # version 3 ou 4, déterministe
    for (x0, y0) in ((0, 0), (n - 7, 0), (0, n - 7)):                    # trois repères de coin
        assert all(m[y0][x0 + i] for i in range(7)) and all(m[y0 + 3][x0 + i] for i in (0, 2, 3, 4, 6))
        assert not m[y0 + 1][x0 + 1]
    level, mask, ver, octets = _lire_qr([[int(v) for v in row] for row in m])
    assert level == 0 and 0 <= mask < 8                                  # niveau M
    data = bytes(octets)
    if ver <= 3:                                                         # un seul bloc : lecture directe
        assert data[0] >> 4 == 0b0100
        longueur = ((data[0] & 0xF) << 4) | (data[1] >> 4)
        contenu = bytes(((data[1 + i] & 0xF) << 4) | (data[2 + i] >> 4) for i in range(longueur))
        assert contenu.decode() == texte, contenu
        ecc_len = qr._ECC_M[ver][0]
        total = qr._raw_modules(ver) // 8
        mots = list(data[:total])
        assert qr._rs_remainder(mots[:total - ecc_len], qr._rs_divisor(ecc_len)) == mots[total - ecc_len:]
    court = qr.matrice("http://10.0.0.2:53318/x/")
    level, mask, ver, octets = _lire_qr([[int(v) for v in row] for row in court])
    longueur = ((octets[0] & 0xF) << 4) | (octets[1] >> 4)
    assert bytes(((octets[1 + i] & 0xF) << 4) | (octets[2 + i] >> 4) for i in range(longueur)).decode() == "http://10.0.0.2:53318/x/"
    assert qr.svg(texte).startswith("<svg") and "path" in qr.svg(texte)


# =========================================================================== alertes
def test_seuils_et_rearmement():
    st: dict = {}
    seq = [(10, None), (26, 25), (30, None), (55, 50), (80, 75), (79, None), (20, None), (27, 25), (27, None)]
    for v, attendu in seq:
        assert A.franchir("c", v, [25, 50, 75, 90], "monte", 3, st) == attendu, (v, attendu, st)
    st = {}
    assert A.franchir("c", 80, [25, 50, 75, 90], "monte", 3, st) == 75   # saut : une seule annonce, la plus forte
    assert A.franchir("c", 85, [25, 50, 75, 90], "monte", 3, st) is None
    st = {}
    for v, attendu in [(60, None), (45, 50), (19, 20), (21, None), (25, None), (19, 20), (9, 10), (100, None), (40, 50)]:
        assert A.franchir("d", v, [50, 20, 10], "descend", 2, st) == attendu, (v, attendu, st)


def test_messages_des_alertes():
    s = A.settings(CFG)
    st: dict = {}
    out = A.tour(s, {"claude": {"semaine": 51, "semaine_fin": None, "cinq_heures": None}}, st)
    assert [a["message"] for a in out] == ["Ton forfait Claude est à 50 % de la limite de la semaine."]
    out = A.tour(s, {"claude": {"semaine": 80, "semaine_fin": "2026-12-24T18:00:00+00:00"}}, st)
    assert out[0]["message"].startswith("Il ne te reste que 20 % de ta limite Claude de la semaine. Remise à zéro")
    out = A.tour(s, {"disques": [{"disque": "D:", "libre_go": 18.4, "total_go": 1000}]}, st)
    assert out[0]["message"] == "Il ne reste que 18 Go libres sur le disque D."
    assert A.tour(s, {"disques": [{"disque": "D:", "libre_go": 18.0, "total_go": 1000}]}, st) == []
    out = A.tour({**s, "claude_5h": [80]}, {"claude": {"cinq_heures": 83}}, st)
    assert "limite Claude des 5 heures" in out[0]["message"]


class _Usage(BaseHTTPRequestHandler):
    code = 200
    vu: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        _Usage.vu.append(self.headers.get("Authorization", ""))
        if _Usage.code != 200:
            self.send_response(_Usage.code)
            self.end_headers()
            return
        data = json.dumps({"five_hour": None, "seven_day": {"utilization": 24.0, "resets_at": "2026-12-24T18:00:00+00:00"},
                           "extra_usage": {"is_enabled": False}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_usage_claude_sans_fuite_de_jeton():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Usage)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/oauth/usage"
    orig = A._jeton
    A._jeton = lambda: "faux-jeton-secret-123"
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            A._cache.update(usage=None, t=0, indispo="")
            u = A.usage_claude(force=True, url=url)
            assert u["semaine"] == 24.0 and u["cinq_heures"] is None
            assert _Usage.vu[-1] == "Bearer faux-jeton-secret-123"
            _Usage.code = 401
            try:
                A.usage_claude(force=True, url=url)
                assert False
            except A.Indisponible as e:
                assert "expiré" in str(e) and "faux-jeton" not in str(e)
            A._jeton = lambda: ""
            try:
                A.usage_claude(force=True, url=url)
                assert False
            except A.Indisponible as e:
                assert "Connexion-Claude" in str(e)
        assert "faux-jeton" not in buf.getvalue()
    finally:
        A._jeton = orig
        _Usage.code = 200
        A._cache.update(usage=None, t=0, indispo="")
        srv.shutdown()
        srv.server_close()


class _Coeur:
    def __init__(self):
        self.dit, self.affiche = [], []
        self.config = CFG

    def notify(self, m):
        self.dit.append(m)

    def emit(self, kind, m):
        self.affiche.append(m)


def test_annonce_une_fois_et_silence_de_nuit():
    (C.DATA / "alertes.json").unlink(missing_ok=True)
    coeur = _Coeur()
    A._core = coeur
    orig = A.mesurer
    valeur = {"v": 52.0}
    A.mesurer = lambda s: {"claude": {"semaine": valeur["v"]}, "disques": []}
    CFG["alertes"] = {**CFG.get("alertes", {}), "silence": "", "mails_suivis": False}
    try:
        assert A.un_tour(CFG) == ["Ton forfait Claude est à 50 % de la limite de la semaine."]
        assert A.un_tour(CFG) == [] and len(coeur.dit) == 1                 # pas de répétition
        assert _dernier_item("alerte")["donnees"]["message"].startswith("Ton forfait Claude est à 50 %")
        assert json.loads((C.DATA / "alertes.json").read_text())["franchis"]["claude_semaine"] == [25.0, 50.0]
        CFG["alertes"]["silence"] = "00:00-23:59"                           # la nuit : affichée, pas dite
        valeur["v"] = 76
        A.un_tour(CFG)
        assert len(coeur.dit) == 1 and coeur.affiche and "ne te reste que 24 %" in coeur.affiche[-1]
        CFG["alertes"]["silence"] = ""
        said = A.un_tour(CFG)
        assert len(coeur.dit) == 2 and "24 %" in coeur.dit[-1] and said
    finally:
        A.mesurer = orig
        A._core = None
        CFG["alertes"]["silence"] = "22:30-08:00"


def test_reglages_a_la_voix_et_encadre():
    for phrase, cle, attendu in [("préviens-moi à 50 % de ma limite Claude", "claude_semaine", [50]),
                                 ("préviens-moi tous les 20 % de mon forfait Claude", "claude_semaine", [20, 40, 60, 80]),
                                 ("préviens-moi à 80 et 95 % de ma limite Claude des 5 heures", "claude_5h", [80, 95]),
                                 ("préviens-moi quand il reste moins de 30 gigas sur le disque", "disque_go", [30]),
                                 ("ne me préviens plus pour ma limite Claude", "claude_semaine", [])]:
        runtime.phrase = phrase
        o = direct.match(phrase, CFG)
        assert o is not None and o.tool == "alertes", phrase
        said = direct.run(o, tools.execute)
        assert CFG["alertes"][cle] == attendu, (phrase, CFG["alertes"][cle], said)
        saved = json.loads((C.DATA / "reglages_voix.json").read_text(encoding="utf-8"))
        assert saved["alertes"][cle] == attendu
        assert said and not said.startswith("ERREUR"), said
    assert "50 %" in A.phrase_reglage("claude_semaine", [50])
    r = artefacts.action("alertes_regler", {"cle": "claude_semaine", "valeur": "25, 50, 75, 90"})
    assert r["ok"] and CFG["alertes"]["claude_semaine"] == [25, 50, 75, 90], r
    r = artefacts.action("alertes_regler", {"cle": "voix", "valeur": "non"})
    assert r["ok"] and CFG["alertes"]["voix"] is False
    artefacts.action("alertes_regler", {"cle": "voix", "valeur": "oui"})
    r = artefacts.action("alertes_regler", {"cle": "claude_semaine", "valeur": "150"})
    assert not r["ok"]
    A._cache.update(usage={"semaine": 40.0, "semaine_fin": None, "cinq_heures": None, "cinq_heures_fin": None},
                    t=time.time(), indispo="")
    out = tools.execute("alertes", {"action": "etat"})
    assert "40 % de la limite de la semaine" in out, out
    assert _dernier_item("alertes")["donnees"]["claude"]["semaine"] == 40.0
    A._cache.update(usage=None, t=0)


# =========================================================================== faux IMAP / SMTP
MOI = "jb@example.com"


def _mail(frm, sujet, corps, jours, msgid, reply_to=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = frm, MOI, sujet
    m["Date"] = format_datetime(__import__("datetime").datetime.now().astimezone()
                                - __import__("datetime").timedelta(days=jours))
    m["Message-ID"] = msgid
    if reply_to:
        m["In-Reply-To"] = reply_to
    m.set_content(corps)
    return m.as_bytes()


ID_ALICE, ID_BOB = make_msgid(domain="alice.fr"), make_msgid(domain="bob.fr")
BOITES = {
    "INBOX": [],
    "[Gmail]/Suivis": [
        {"raw": _mail("Alice Martin <alice@alice.fr>", "Devis pour la terrasse", "Bonjour JB, as-tu pu regarder le devis ?",
                      5, ID_ALICE), "flags": {"\\Flagged"}},
        {"raw": _mail("Bob <bob@bob.fr>", "Rendez-vous", "On se voit jeudi ?", 3, ID_BOB), "flags": {"\\Flagged"}},
        {"raw": _mail(f"JB <{MOI}>", "Note", "pour moi", 2, make_msgid()), "flags": {"\\Flagged"}},
    ],
    "[Gmail]/Sent Mail": [{"raw": _mail(f"JB <{MOI}>", "Re: Rendez-vous", "Oui jeudi", 2, make_msgid(), ID_BOB),
                           "flags": set()}],
}
STORES: list = []


class FauxImap(socketserver.StreamRequestHandler):
    def ecrire(self, s):
        self.wfile.write(s if isinstance(s, bytes) else s.encode())

    def handle(self):
        self.ecrire("* OK faux IMAP pret\r\n")
        boite = None
        while True:
            line = self.rfile.readline()
            if not line:
                return
            tag, _, rest = line.decode().strip().partition(" ")
            cmd, _, args = rest.partition(" ")
            cmd = cmd.upper()
            if cmd == "CAPABILITY":
                self.ecrire("* CAPABILITY IMAP4rev1\r\n" + f"{tag} OK fait\r\n")
            elif cmd == "LOGIN":
                self.ecrire(f"{tag} OK connecte\r\n")
            elif cmd == "LIST":
                self.ecrire('* LIST (\\HasNoChildren) "/" "INBOX"\r\n'
                            '* LIST (\\HasNoChildren \\Flagged) "/" "[Gmail]/Suivis"\r\n'
                            '* LIST (\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"\r\n' + f"{tag} OK fait\r\n")
            elif cmd in ("SELECT", "EXAMINE"):
                boite = args.strip().strip('"')
                self.ecrire(f"* {len(BOITES.get(boite, []))} EXISTS\r\n{tag} OK [READ-WRITE] fait\r\n")
            elif cmd == "SEARCH":
                msgs = BOITES.get(boite, [])
                nums = []
                for i, m in enumerate(msgs, 1):
                    ok = True
                    if "UNANSWERED" in args and "\\Answered" in m["flags"]:
                        ok = False
                    if "FLAGGED" in args and "\\Flagged" not in m["flags"]:
                        ok = False
                    h = re.search(r'HEADER (\S+) "([^"]+)"', args)
                    if h and h.group(2) not in m["raw"].decode(errors="replace"):
                        ok = False
                    if ok:
                        nums.append(str(i))
                self.ecrire(f"* SEARCH {' '.join(nums)}\r\n{tag} OK fait\r\n")
            elif cmd == "FETCH":
                n = int(args.split()[0])
                m = BOITES[boite][n - 1]
                flags = " ".join(sorted(m["flags"]))
                self.ecrire(f"* {n} FETCH (FLAGS ({flags}) BODY[] {{{len(m['raw'])}}}\r\n".encode() + m["raw"] + b")\r\n")
                self.ecrire(f"{tag} OK fait\r\n")
            elif cmd == "STORE":
                n = int(args.split()[0])
                BOITES[boite][n - 1]["flags"].add("\\Answered")
                STORES.append((boite, n))
                self.ecrire(f"{tag} OK fait\r\n")
            elif cmd == "LOGOUT":
                self.ecrire(f"* BYE\r\n{tag} OK fait\r\n")
                return
            else:
                self.ecrire(f"{tag} OK fait\r\n")


ENVOYES: list = []


class FauxSmtp(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda s: self.wfile.write(s.encode())          # noqa: E731
        w("220 faux SMTP\r\n")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            c = line.decode().strip().upper()
            if c.startswith(("EHLO", "HELO")):
                w("250 faux\r\n")
            elif c == "DATA":
                w("354 vas-y\r\n")
                data = b""
                while not data.endswith(b"\r\n.\r\n"):
                    data += self.rfile.readline()
                ENVOYES.append(data.decode(errors="replace"))
                w("250 recu\r\n")
            elif c == "QUIT":
                w("221 bye\r\n")
                return
            else:
                w("250 ok\r\n")


def _serveurs_mail():
    imap = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FauxImap)
    smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FauxSmtp)
    for s in (imap, smtp):
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start()
    env = {"JARVIS_EMAIL_ADDRESS": MOI, "JARVIS_EMAIL_PASSWORD": "faux", "JARVIS_IMAP_HOST": "127.0.0.1",
           "JARVIS_IMAP_SSL": "0", "JARVIS_IMAP_PORT": str(imap.server_address[1]), "JARVIS_SMTP_HOST": "127.0.0.1",
           "JARVIS_SMTP_PORT": str(smtp.server_address[1]), "JARVIS_SMTP_STARTTLS": "0"}
    avant = {k: os.environ.get(k) for k in env}
    os.environ.update(env)

    def fin():
        for k, v in avant.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for s in (imap, smtp):
            s.shutdown()
            s.server_close()
    return fin


def test_mails_suivis_encadre_et_envoi_apres_clic():
    fin = _serveurs_mail()
    try:
        items = M.suivis_sans_reponse()
        assert [m["adresse"] for m in items] == ["alice@alice.fr"], items   # Bob a déjà sa réponse, le mien exclu
        assert items[0]["age_jours"] > 4.5
        out = tools.execute("mails_suivis", {})
        assert out.startswith("1 mail suivi sans réponse, le plus ancien il y a 5 jours"), out
        item = _dernier_item("mails_suivis")
        ligne = item["donnees"]["items"][0]
        assert ligne["de"] == "Alice Martin" and ligne["sujet"] == "Devis pour la terrasse" and ligne["age"] == "il y a 5 jours"
        ident = ligne["id"]
        r = artefacts.action("mail_ouvrir", {"id": ident})
        assert r["ok"] and "as-tu pu regarder le devis" in r["resultat"]["texte"]
        assert r["resultat"]["brouillon"].startswith("Bonjour Alice"), r            # trame (pas de cerveau ici)
        assert not ENVOYES                                                          # rien sans le clic
        r = artefacts.action("mail_envoyer", {"id": ident, "corps": "Bonjour Alice,\n\nOui, c'est bon pour moi.\n\nJB"})
        assert r["ok"] and "alice@alice.fr" in r["resultat"]["message"], r
        assert len(ENVOYES) == 1 and "Re: Devis pour la terrasse" in ENVOYES[0] and ID_ALICE in ENVOYES[0]
        assert "c'est bon pour moi" in ENVOYES[0]
        assert STORES and STORES[-1][0] == "[Gmail]/Suivis"
        assert M.suivis_sans_reponse() == []                                        # \Answered posé
    finally:
        fin()


def test_mails_accord_oral_et_refus():
    BOITES["[Gmail]/Suivis"][0]["flags"].discard("\\Answered")
    fin = _serveurs_mail()
    ENVOYES.clear()
    try:
        items = M.suivis_sans_reponse()
        ident = items[0]["id"]
        corps = "Bonjour Alice,\n\nJe regarde ce soir.\n\nJB"
        assert tools.execute("brouillon_mail", {"identifiant": ident, "corps": corps}).startswith("Brouillon affiché")
        assert _dernier_item("mails_suivis")["donnees"]["detail"]["brouillon"] == corps
        questions = []
        runtime.confirm = lambda q, d="": questions.append(q) or False                # il dit non
        runtime.phrase = "attends, change la fin"
        out = tools.execute("repondre_email", {"identifiant": ident, "corps": corps})
        assert out.startswith("Action annulée") and not ENVOYES and questions
        runtime.phrase = "oui, envoie"                                              # « oui, envoie » sur le brouillon montré
        questions.clear()
        out = tools.execute("repondre_email", {"identifiant": ident, "corps": corps})
        assert out.startswith("Réponse envoyée") and len(ENVOYES) == 1 and not questions, out
        runtime.phrase = "oui, envoie"                                              # texte différent de l'encadré : on redemande
        M._brouillons["m999"] = "autre"
        assert M._accord_oral("m999", "pas le même texte") is False
    finally:
        runtime.confirm = lambda q, d="": True
        runtime.phrase = ""
        fin()


def test_gmail_pas_connecte():
    avant = {k: os.environ.pop(k, None) for k in ("JARVIS_EMAIL_ADDRESS", "JARVIS_EMAIL_PASSWORD")}
    try:
        out = tools.execute("mails_suivis", {})
        assert out.startswith("ERREUR : Gmail n'est pas encore connecté") and "apppasswords" in out
        assert _dernier_item("mails_suivis")["donnees"]["connecte"] is False
        assert A._mails_du_jour({**A.D, "mails_heure": "00:00"}, {}) is None       # alerte quotidienne muette
    finally:
        for k, v in avant.items():
            if v is not None:
                os.environ[k] = v


def test_page_autonome_des_encadres():
    """Les rendus de plus.js sont incorporés dans la page autonome (vérifiée ensuite dans le navigateur)."""
    page = artefacts.page_autonome([_dernier_item("mails_suivis")])
    assert "R.mails_suivis" in page and "R.alertes" in page and "R.telephone" in page and "R.alerte" in page


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("OK", name)
            except Exception as e:
                import traceback
                fails += 1
                print("ECHEC", name, "|", " / ".join(traceback.format_exc().strip().splitlines()[-3:])[:500])
    print("échecs :", fails)
    sys.exit(1 if fails else 0)
