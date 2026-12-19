"""Envoyer un fichier (PDF, photo, n'importe quoi) dans les fichiers du téléphone de JB.

Voie principale : LocalSend (application libre et gratuite, Android et iOS), protocole v2, en réseau local.
Jarvis joue l'émetteur :
  1. trouver le téléphone : celui déjà mémorisé, sinon annonce multicast (224.0.0.167:53317) + écoute des
     réponses, et balayage HTTP(S) du réseau local (POST /api/localsend/v2/register sur le port 53317) ;
  2. POST /api/localsend/v2/prepare-upload (HTTPS, certificat auto-signé du téléphone) → sessionId + jetons ;
  3. POST /api/localsend/v2/upload?sessionId&fileId&token avec le contenu brut.
Le téléphone est mémorisé après le premier envoi réussi (data/telephone.json).

Replis, dans l'ordre : Telegram (si le bot est configuré, fichiers de 50 Mo au plus), puis une page de
téléchargement servie par Jarvis sur le réseau local, avec un QR code montré dans l'encadré."""
from __future__ import annotations

import hashlib
import html as _html
import json
import mimetypes
import os
import re
import secrets
import socket
import threading
import time
from pathlib import Path

from .. import config as _config
from .registry import runtime, tool

PORT = 53317
MCAST = "224.0.0.167"
API = "/api/localsend/v2"
D = {"actif": True, "nom": "", "adresse": "", "port": PORT, "pin": "", "alias": "Jarvis (PC)", "balayage": True,
     "attente_acceptation": 12, "telegram": True, "page": True, "port_page": 53318, "page_minutes": 30}

GUIDE = ("Ton téléphone n'est pas encore connecté. Pour le brancher (une seule fois) : "
         "1) installe l'application gratuite LocalSend sur ton téléphone (Play Store ou App Store) ; "
         "2) ouvre-la, avec le téléphone sur le même Wi-Fi que le PC ; "
         "3) dans LocalSend, onglet « Recevoir », mets « Enregistrement rapide » (Quick Save) sur « Activé » : "
         "les fichiers arrivent sans que tu aies à valider ; "
         "4) redis-moi « envoie ça sur mon téléphone ». Je le retiens après le premier envoi.")


def settings() -> dict:
    return {**D, **((runtime.config or {}).get("telephone") or {})}


# --------------------------------------------------------------------------- mémoire
def _memo_path() -> Path:
    return _config.DATA / "telephone.json"


def memoire() -> dict:
    try:
        return json.loads(_memo_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _memoriser(**champs) -> None:
    d = memoire()
    d.update(champs)
    _memo_path().parent.mkdir(parents=True, exist_ok=True)
    _memo_path().write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def _empreinte() -> str:
    d = memoire()
    if not d.get("empreinte"):
        d["empreinte"] = secrets.token_hex(16)
        _memoriser(empreinte=d["empreinte"])
    return d["empreinte"]


def info() -> dict:
    """Ce que Jarvis annonce de lui-même (protocole http : il n'a pas de serveur HTTPS à présenter)."""
    return {"alias": settings()["alias"], "version": "2.0", "deviceModel": "Windows", "deviceType": "desktop",
            "fingerprint": _empreinte(), "port": PORT, "protocol": "http", "download": False}


def _session():
    import requests
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    s = requests.Session()
    s.verify = False                    # certificat auto-signé du téléphone (c'est la règle de LocalSend)
    s.trust_env = False                 # jamais par un proxy : tout reste sur le réseau local
    return s


def _url(dev: dict, route: str) -> str:
    return f"{dev.get('protocol') or 'https'}://{dev['ip']}:{int(dev.get('port') or PORT)}{API}/{route}"


# --------------------------------------------------------------------------- découverte
def _ips_locales() -> list[str]:
    ips = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:      # aucune donnée envoyée : choix de route
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for res in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(res[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.")))


def ip_reseau() -> str:
    """L'adresse du PC sur le réseau local (pour la page de repli)."""
    ips = _ips_locales()
    privees = [ip for ip in ips if ip.startswith(("192.168.", "10.")) or re.match(r"172\.(1[6-9]|2\d|3[01])\.", ip)]
    return (privees or ips or ["127.0.0.1"])[0]


def _appareil(data: dict, ip: str) -> dict | None:
    if not isinstance(data, dict) or not data.get("alias"):
        return None
    if data.get("fingerprint") == _empreinte():
        return None                                     # c'est nous-mêmes
    return {"alias": str(data.get("alias"))[:60], "ip": ip, "port": int(data.get("port") or PORT),
            "protocol": "http" if data.get("protocol") == "http" else "https",
            "type": data.get("deviceType") or "", "modele": data.get("deviceModel") or "",
            "fingerprint": str(data.get("fingerprint") or "")}


def interroger(ip: str, port: int = PORT, timeout: float = 0.8) -> dict | None:
    """POST /register sur cette adresse (HTTPS puis HTTP) : l'appareil LocalSend qui répond, ou None."""
    s = _session()
    for proto in ("https", "http"):
        try:
            r = s.post(f"{proto}://{ip}:{port}{API}/register", json=info(), timeout=timeout)
            if r.status_code == 200:
                dev = _appareil(r.json(), ip)
                if dev:
                    dev["port"], dev["protocol"] = port, proto
                    return dev
        except Exception:
            continue
    return None


def balayer(hotes: list[str] | None = None, port: int = PORT, timeout: float = 0.6) -> list[dict]:
    """Balayage HTTP(S) : chaque adresse du /24 de chaque carte réseau (ou la liste donnée)."""
    from concurrent.futures import ThreadPoolExecutor
    if hotes is None:
        hotes = []
        for ip in _ips_locales():
            base = ip.rsplit(".", 1)[0]
            hotes += [f"{base}.{i}" for i in range(1, 255) if f"{base}.{i}" != ip]
    with ThreadPoolExecutor(max_workers=64) as pool:
        found = list(pool.map(lambda h: interroger(h, port, timeout), hotes))
    return [d for d in found if d]


def _multicast(attente: float) -> list[dict]:
    """Annonce multicast (announce=true) et écoute : les appareils répondent par UDP ou s'annoncent seuls.
    (Ceux qui répondent en HTTP sur notre port 53317 sont attrapés par le serveur éphémère de `decouvrir`.)"""
    found: dict[str, dict] = {}
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", PORT))
        for ip in _ips_locales() or ["0.0.0.0"]:
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                socket.inet_aton(MCAST) + socket.inet_aton(ip))
            except OSError:
                pass
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.settimeout(0.3)
    except OSError:
        return []
    try:
        sock.sendto(json.dumps({**info(), "announce": True}).encode(), (MCAST, PORT))
        end = time.time() + attente
        while time.time() < end:
            try:
                data, (ip, _) = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                dev = _appareil(json.loads(data.decode("utf-8", "replace")), ip)
            except ValueError:
                dev = None
            if dev:
                found[dev["fingerprint"] or ip] = dev
    finally:
        sock.close()
    return list(found.values())


def _serveur_register(found: dict):
    """Petit serveur HTTP éphémère sur 53317 : un téléphone qui répond à l'annonce y fait POST /register."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a) -> None:
            pass

        def do_POST(self) -> None:
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                body = {}
            if self.path.startswith(f"{API}/register"):
                dev = _appareil(body, self.client_address[0])
                if dev:
                    found[dev["fingerprint"] or dev["ip"]] = dev
            data = json.dumps(info()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    try:
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    except OSError:
        return None                                     # LocalSend du PC occupe déjà le port : pas grave
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def decouvrir(attente: float = 2.5, balayage: bool | None = None) -> list[dict]:
    """Les appareils LocalSend du réseau local (téléphones d'abord)."""
    found: dict[str, dict] = {}
    srv = _serveur_register(found)
    try:
        for dev in _multicast(attente):
            found.setdefault(dev["fingerprint"] or dev["ip"], dev)
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
    if not found and (settings()["balayage"] if balayage is None else balayage):
        for dev in balayer():
            found.setdefault(dev["fingerprint"] or dev["ip"], dev)
    return sorted(found.values(), key=lambda d: (d.get("type") != "mobile", d["alias"]))


def _choisir(devs: list[dict], nom: str = "") -> dict | None:
    if not devs:
        return None
    nom = (nom or settings()["nom"] or "").lower().strip()
    if nom:
        for d in devs:
            if nom in d["alias"].lower() or nom in d.get("modele", "").lower():
                return d
    memo = memoire().get("telephone") or {}
    for d in devs:
        if memo and (d["fingerprint"] and d["fingerprint"] == memo.get("fingerprint") or d["alias"] == memo.get("alias")):
            return d
    mobiles = [d for d in devs if d.get("type") == "mobile"]
    return (mobiles or devs)[0]


def trouver(nom: str = "") -> dict | None:
    """Le téléphone : l'adresse réglée, le mémorisé s'il répond, sinon une découverte."""
    s = settings()
    if s["adresse"]:
        dev = interroger(s["adresse"], int(s["port"] or PORT), timeout=2.0)
        if dev:
            return dev
    memo = memoire().get("telephone")
    if memo and not nom:
        dev = interroger(memo["ip"], int(memo.get("port") or PORT), timeout=1.5)
        if dev:
            return dev
    return _choisir(decouvrir(), nom)


# --------------------------------------------------------------------------- envoi LocalSend
class Refus(Exception):
    pass


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def envoyer_localsend(dev: dict, fichiers: list[Path], pin: str = "", timeout_accord: float = 120) -> str:
    """Envoi complet vers cet appareil. Renvoie un compte rendu ; lève Refus si le téléphone refuse."""
    s = _session()
    files, par_id = {}, {}
    for p in fichiers:
        fid = secrets.token_hex(8)
        par_id[fid] = p
        files[fid] = {"id": fid, "fileName": p.name, "size": p.stat().st_size,
                      "fileType": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                      "sha256": _sha256(p) if p.stat().st_size < 300 * 2**20 else None, "preview": None,
                      "metadata": {"modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p.stat().st_mtime))}}
    params = {"pin": pin} if pin else None
    r = s.post(_url(dev, "prepare-upload"), params=params, json={"info": info(), "files": files},
               timeout=(5, timeout_accord))
    if r.status_code == 204:
        return "rien à transférer"
    if r.status_code == 401:
        raise Refus("le téléphone demande un code PIN : dis-le-moi (« le code est 1234 ») ou coupe le PIN dans LocalSend")
    if r.status_code == 403:
        raise Refus("l'envoi a été refusé sur le téléphone")
    if r.status_code == 409:
        raise Refus("le téléphone est déjà occupé par un autre transfert")
    if r.status_code == 429:
        raise Refus("trop de demandes, réessaie dans un instant")
    r.raise_for_status()
    rep = r.json()
    session, jetons = rep.get("sessionId"), rep.get("files") or {}
    envoyes = []
    for fid, token in jetons.items():
        p = par_id.get(fid)
        if p is None:
            continue
        with p.open("rb") as f:
            u = s.post(_url(dev, "upload"), params={"sessionId": session, "fileId": fid, "token": token},
                       data=f, headers={"Content-Type": "application/octet-stream"}, timeout=(5, 600))
        if u.status_code != 200:
            try:
                s.post(_url(dev, "cancel"), params={"sessionId": session}, timeout=3)
            except Exception:
                pass
            raise Refus(f"envoi de {p.name} interrompu (code {u.status_code})")
        envoyes.append(p.name)
    _memoriser(telephone={k: dev[k] for k in ("alias", "ip", "port", "protocol", "fingerprint", "type")},
               dernier_envoi=time.strftime("%d/%m/%Y %H:%M"))
    return ", ".join(envoyes) or "rien (le téléphone n'a rien accepté)"


# --------------------------------------------------------------------------- repli : page + QR code
_page: dict = {"srv": None, "token": "", "fichiers": [], "fin": 0.0, "port": 0}


def page_repli(fichiers: list[Path]) -> str:
    """Sert ces fichiers sur le réseau local (adresse à jeton, 30 min). Renvoie l'adresse à ouvrir."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import quote, unquote
    s = settings()
    _page.update(fichiers=[Path(p) for p in fichiers], fin=time.time() + 60 * float(s["page_minutes"]))
    if _page["srv"] is None:
        _page["token"] = secrets.token_urlsafe(9)

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def do_GET(self) -> None:
                parts = [unquote(x) for x in self.path.split("?")[0].strip("/").split("/")]
                if time.time() > _page["fin"] or not parts or parts[0] != _page["token"]:
                    return self._send(404, b"Lien expire.", "text/plain; charset=utf-8")
                if len(parts) >= 2 and parts[1].isdigit() and int(parts[1]) < len(_page["fichiers"]):
                    p = _page["fichiers"][int(parts[1])]
                    if not p.is_file():
                        return self._send(404, b"Fichier disparu.", "text/plain; charset=utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(p.name)}")
                    self.send_header("Content-Length", str(p.stat().st_size))
                    self.end_headers()
                    with p.open("rb") as f:
                        while chunk := f.read(1 << 20):
                            self.wfile.write(chunk)
                    return
                rows = "".join(
                    f'<a href="/{_page["token"]}/{i}/{quote(p.name)}"><b>{_html.escape(p.name)}</b>'
                    f'<span>{_taille(p)}</span></a>' for i, p in enumerate(_page["fichiers"]) if p.is_file())
                page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        "<title>Jarvis</title><style>body{font:16px system-ui;background:#0d0f16;color:#eef0f7;"
                        "margin:0;padding:24px}h1{font-size:20px}a{display:flex;justify-content:space-between;"
                        "gap:12px;padding:16px;margin:10px 0;border-radius:14px;background:#1b1f2c;color:#fff;"
                        "text-decoration:none}span{color:#9097ab}</style><h1>Fichiers envoyés par Jarvis</h1>"
                        + rows + "<p style='color:#9097ab'>Touchez un fichier pour le télécharger.</p>")
                self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

            def _send(self, code: int, data: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        port = int(s["port_page"] or 0)
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", port), H)
        except OSError:
            srv = ThreadingHTTPServer(("0.0.0.0", 0), H)
        srv.daemon_threads = True
        _page.update(srv=srv, port=srv.server_address[1])
        threading.Thread(target=srv.serve_forever, daemon=True, name="telephone-page").start()

        def arret() -> None:                            # la page s'éteint seule à l'échéance
            while time.time() < _page["fin"]:
                time.sleep(20)
            srv.shutdown()
            srv.server_close()
            _page["srv"] = None
        threading.Thread(target=arret, daemon=True).start()
    return f"http://{ip_reseau()}:{_page['port']}/{_page['token']}/"


def _taille(p: Path) -> str:
    from ..artefacts import taille
    try:
        return taille(p.stat().st_size)
    except OSError:
        return ""


def _encadre(genre: str, titre: str, donnees: dict, sous_titre: str = "") -> None:
    try:
        from .. import artefacts
        artefacts.montrer(genre, titre, donnees, sous_titre, ident="telephone")
    except Exception as e:
        print(f"[telephone] encadré : {type(e).__name__}: {e}")


def _montrer_qr(url: str, fichiers: list[Path], raison: str) -> None:
    from .. import qr
    _encadre("telephone", "Récupère-le sur ton téléphone", {
        "etat": "qr", "url": url, "qr": qr.svg(url, module=5), "raison": raison,
        "fichiers": [{"nom": p.name, "taille": _taille(p)} for p in fichiers],
        "aide": "Scanne le code avec l'appareil photo du téléphone (même Wi-Fi que le PC). "
                "Si la page ne s'ouvre pas, autorise Python dans le pare-feu de Windows pour les réseaux privés."},
        "LocalSend n'a pas répondu")


# --------------------------------------------------------------------------- désigner le fichier
_TYPES = {"pdf": (".pdf",), "photo": (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".bmp"),
          "image": (".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".bmp"),
          "video": (".mp4", ".mov", ".mkv", ".avi", ".webm"), "musique": (".mp3", ".flac", ".wav", ".m4a", ".ogg"),
          "document": (".pdf", ".docx", ".doc", ".odt", ".txt", ".xlsx", ".pptx"), "zip": (".zip", ".7z", ".rar")}


def _fold(t: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", str(t).lower()).encode("ascii", "ignore").decode()


def _type_de(texte: str) -> tuple[str, ...] | None:
    f = _fold(texte)
    for mot, exts in _TYPES.items():
        if re.search(rf"\b{mot}s?\b", f):
            return exts
    if re.search(r"\b(capture|screenshot)", f):
        return (".png", ".jpg")
    return None


def dernier_fichier(dossier: Path, exts: tuple[str, ...] | None = None) -> Path | None:
    try:
        cands = [p for p in dossier.iterdir() if p.is_file() and not p.name.endswith((".crdownload", ".part", ".tmp"))
                 and not p.name.startswith(("~$", "desktop.ini")) and (exts is None or p.suffix.lower() in exts)]
    except OSError:
        return None
    return max(cands, key=lambda p: p.stat().st_mtime, default=None)


def _pieces_recentes(minutes: float = 30) -> list[Path]:
    core = getattr(runtime, "core", None)
    out = []
    for x in reversed(list(getattr(core, "derniers_fichiers", []) or [])):
        p = Path(str(x))
        try:
            if p.is_file() and time.time() - p.stat().st_mtime < minutes * 60:
                out.append(p)
        except OSError:
            continue
        if out and len(out) >= 5:
            break
    return out


def designer(designation: str) -> list[Path]:
    """« ça », « le dernier PDF téléchargé », « la dernière capture », « facture.pdf », un chemin…"""
    from .files import _known_folders, resolve
    d = (designation or "").strip().strip('"')
    f = _fold(d)
    if d and (Path(d).is_absolute() or "/" in d or "\\" in d):
        p = resolve(d)
        return [p] if p.exists() else []
    known = _known_folders()
    exts = _type_de(f)
    ca = not f or re.fullmatch(r"(ca|cela|ceci|le fichier|ce fichier|les fichiers|ces fichiers|celui ci|celle ci|"
                               r"la piece jointe|le document|la photo|l'image|le pdf|cette photo|ce pdf|"
                               r"ce document|cette image)", f.replace("-", " "))
    if ca:
        recentes = _pieces_recentes()               # fichier glissé dans la conversation
        if recentes or not exts:
            return recentes
    if re.search(r"\bdernier|derniere|recent", f) or (exts and not re.search(r"\w+\.\w{2,4}\b", f)):
        if re.search(r"capture|screenshot", f):
            dossier = known["images"] / "Screenshots"
            if not dossier.is_dir():
                dossier = known["images"]
        elif re.search(r"telecharg|download", f) or not re.search(r"bureau|document|image|photo|video|musique", f):
            dossier = known["telechargements"]
        else:
            m = re.search(r"bureau|document|image|photo|video|musique", f)
            dossier = known[{"bureau": "bureau", "document": "documents", "image": "images", "photo": "images",
                             "video": "videos", "musique": "musique"}[m.group(0)]]
        p = dernier_fichier(dossier, exts)
        return [p] if p else []
    name = re.search(r"[\w\- ().]+\.\w{2,5}", d)
    if name:
        for folder in (known["telechargements"], known["bureau"], known["documents"], known["images"]):
            p = folder / name.group(0).strip()
            if p.is_file():
                return [p]
        try:
            from . import index                 # index du PC, s'il existe
            for hit in index.search(name.group(0), genre="fichier", limit=3):
                if Path(hit["ref"]).is_file() and Path(hit["ref"]).name.lower() == name.group(0).strip().lower():
                    return [Path(hit["ref"])]
        except Exception:
            pass
    return []


# --------------------------------------------------------------------------- l'outil
def _telegram(fichiers: list[Path]) -> bool:
    try:
        from .. import telegram
        bot = getattr(telegram, "_bot", None)
        if bot is None or not bot.chat_id or not settings()["telegram"]:
            return False
        if any(p.stat().st_size > 49 * 2**20 for p in fichiers):
            return False
        for p in fichiers:
            bot.send_file(p, "")
        return True
    except Exception:
        return False


def envoyer(fichiers: list[Path], appareil: str = "", attendre: float | None = None) -> str:
    """Envoie et renvoie la phrase à dire. Si le téléphone demande d'accepter, l'envoi continue en fond."""
    s = settings()
    noms = ", ".join(p.name for p in fichiers)
    dev = trouver(appareil) if s["actif"] else None
    if dev is not None:
        box: dict = {}

        def go() -> None:
            try:
                box["ok"] = envoyer_localsend(dev, fichiers, str(s["pin"] or ""))
            except Refus as e:
                box["refus"] = str(e)
            except Exception as e:
                box["erreur"] = f"{type(e).__name__}"
            if box.get("tard"):                         # la réponse est déjà partie : on prévient à la fin
                msg = (f"C'est arrivé sur ton téléphone : {box['ok']}." if "ok" in box else
                       f"L'envoi au téléphone n'a pas abouti : {box.get('refus') or box.get('erreur')}.")
                try:
                    runtime.notify(msg)
                except Exception:
                    pass

        t = threading.Thread(target=go, daemon=True, name="telephone-envoi")
        t.start()
        t.join(float(s["attente_acceptation"]) if attendre is None else attendre)
        if t.is_alive():
            box["tard"] = True
            _encadre("telephone", "Envoi au téléphone", {"etat": "attente", "appareil": dev["alias"],
                                                          "fichiers": [{"nom": p.name, "taille": _taille(p)} for p in fichiers]})
            return f"Accepte le fichier sur ton téléphone ({dev['alias']}) : {noms}. Je te dis quand c'est arrivé."
        if "ok" in box:
            _encadre("telephone", "Envoyé sur ton téléphone", {"etat": "ok", "appareil": dev["alias"],
                                                                "fichiers": [{"nom": p.name, "taille": _taille(p)} for p in fichiers]})
            return f"C'est sur ton téléphone ({dev['alias']}) : {box['ok']}."
        if "refus" in box:
            return f"ERREUR : {box['refus']}."
        raison = "LocalSend ne répond pas"
    else:
        raison = "téléphone introuvable"
    if _telegram(fichiers):
        return f"Je ne trouve pas LocalSend, je te l'ai envoyé par Telegram : {noms}."
    if s["page"]:
        url = page_repli(fichiers)
        _montrer_qr(url, fichiers, raison)
        connu = bool(memoire().get("telephone"))
        return ("Je ne trouve pas ton téléphone sur le réseau" + (" (LocalSend est-il ouvert ?)" if connu else "")
                + ". Scanne le QR code dans l'encadré pour récupérer " + noms + "."
                + ("" if connu else " " + GUIDE))
    return "ERREUR : " + GUIDE


@tool("envoyer_fichier_telephone",
      "Met un ou plusieurs FICHIERS (PDF, photo, vidéo, document…) directement dans les fichiers du téléphone "
      "de JB, par LocalSend sur le réseau local (sinon QR code de téléchargement). Pour « envoie ça sur mon "
      "téléphone » (fichier glissé dans la conversation), « envoie le dernier PDF téléchargé sur mon tel ». "
      "Donne les chemins s'ils sont connus, sinon la désignation telle qu'il l'a dite.",
      {"chemins": {"type": "array", "items": {"type": "string"}, "description": "Chemins complets des fichiers."},
       "designation": {"type": "string", "description": "Ce qu'il a dit : « ça », « le dernier PDF téléchargé », "
                                                         "« la dernière capture d'écran », « facture.pdf »…"},
       "appareil": {"type": "string", "description": "Nom du téléphone, s'il en a plusieurs (optionnel)."}})
def envoyer_fichier_telephone(chemins: list | None = None, designation: str = "", appareil: str = "") -> str:
    from .files import resolve
    fichiers: list[Path] = []
    for c in chemins or []:
        p = resolve(str(c))
        if p.is_file():
            fichiers.append(p)
        elif p.is_dir():
            return f"ERREUR : {p.name} est un dossier ; LocalSend envoie des fichiers. Compresse-le d'abord (outil archive)."
        else:
            fichiers += designer(str(c))
    if not fichiers:
        fichiers = designer(designation)
    fichiers = list(dict.fromkeys(fichiers))[:20]
    if not fichiers:
        return ("ERREUR : je ne sais pas quel fichier envoyer. Glisse-le dans la conversation ou dis par exemple "
                "« envoie le dernier PDF téléchargé sur mon téléphone ».")
    return envoyer(fichiers, appareil)


@tool("telephone",
      "Le téléphone de JB pour LocalSend : 'etat' (téléphone mémorisé, comment le brancher), 'chercher' (trouver "
      "les appareils LocalSend du réseau), 'oublier' (le téléphone mémorisé), 'pin' (code PIN à utiliser).",
      {"action": {"type": "string", "enum": ["etat", "chercher", "oublier", "pin"]},
       "valeur": {"type": "string", "description": "Le code PIN pour l'action 'pin'."}}, ["action"])
def telephone(action: str, valeur: str = "") -> str:
    memo = memoire().get("telephone")
    if action == "chercher":
        devs = decouvrir()
        if not devs:
            return "Aucun appareil LocalSend sur le réseau. " + GUIDE
        return "Appareils LocalSend trouvés : " + "; ".join(f"{d['alias']} ({d['type'] or '?'}, {d['ip']})" for d in devs)
    if action == "oublier":
        d = memoire()
        d.pop("telephone", None)
        _memo_path().write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return "J'ai oublié le téléphone. Il sera retrouvé au prochain envoi."
    if action == "pin":
        pin = re.sub(r"\D", "", valeur)
        cfg = runtime.config.setdefault("telephone", {})
        cfg["pin"] = pin
        _config.save_setting("telephone", "pin", pin)
        return "Code PIN retenu pour LocalSend." if pin else "Plus de code PIN pour LocalSend."
    if memo:
        return (f"Téléphone mémorisé : {memo['alias']} ({memo['ip']}), dernier envoi le "
                f"{memoire().get('dernier_envoi', '?')}. Astuce : dans LocalSend, onglet « Recevoir », "
                "« Enregistrement rapide » sur « Activé » pour recevoir sans valider.")
    return GUIDE
