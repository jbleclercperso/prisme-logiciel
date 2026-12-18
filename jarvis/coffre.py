"""Le coffre : clés d'API gardées chiffrées sur le PC, et carnet des API ajoutées depuis les paramètres.

Sous Windows, chaque clé est chiffrée par le système (DPAPI) : elle n'est lisible que par la session Windows
qui l'a enregistrée, sur ce PC. Ailleurs (essais sous Linux), le fichier est seulement fermé aux autres comptes.
Une clé n'est jamais renvoyée à l'écran, ni écrite dans un journal : les paramètres n'en montrent que la présence.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time

from . import config as _config

# clés que Jarvis sait déjà utiliser : nom → (libellé, à quoi elle sert)
CONNUES = {
    "JARVIS_BRAVE_CLE": ("Brave Search", "recherche sur Internet"),
    "JARVIS_EMAIL_ADDRESS": ("Adresse Gmail", "lire et envoyer tes e-mails"),
    "JARVIS_EMAIL_PASSWORD": ("Mot de passe d'application Gmail", "lire et envoyer tes e-mails"),
    "JARVIS_MAREE_CLE": ("WorldTides", "horaires des marées"),
    "JARVIS_HA_URL": ("Adresse de Home Assistant", "commander la maison"),
    "JARVIS_HA_TOKEN": ("Jeton Home Assistant", "commander la maison"),
    "JARVIS_TELEGRAM_TOKEN": ("Jeton du bot Telegram", "joindre Jarvis depuis le téléphone"),
    "JARVIS_AGENDA_ICS": ("Adresse secrète de l'agenda (ICS)", "lire ton agenda en ligne"),
}
NOM = re.compile(r"[A-Z][A-Z0-9_]{2,47}")
INTERDITS = re.compile(r"^(ANTHROPIC_|CLAUDE_|PATH$|PYTHON|HTTP_PROXY|HTTPS_PROXY|NO_PROXY|SSL_|REQUESTS_|"
                       r"COMSPEC$|SYSTEMROOT$|TEMP$|TMP$|APPDATA$|LOCALAPPDATA$|USERPROFILE$|HOME$)")


def _file():
    return _config.DATA / "coffre.json"


def _apis_file():
    return _config.DATA / "apis.json"


# --- chiffrement par Windows (DPAPI) ---------------------------------------------
def chiffre() -> bool:
    return sys.platform == "win32"


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    crypt, kernel = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):     # 0x1 : jamais de fenêtre
        raise OSError("Windows a refusé de " + ("chiffrer" if protect else "déchiffrer") + " la clé")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def _seal(value: str) -> dict:
    raw = value.encode("utf-8")
    if chiffre():
        return {"v": base64.b64encode(_dpapi(raw, True)).decode(), "dpapi": True, "maj": time.strftime("%Y-%m-%d")}
    return {"v": base64.b64encode(raw).decode(), "dpapi": False, "maj": time.strftime("%Y-%m-%d")}


def _open(entry: dict) -> str:
    raw = base64.b64decode(entry.get("v", ""))
    return (_dpapi(raw, False) if entry.get("dpapi") else raw).decode("utf-8")


def _read() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    path = _file()
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    if not chiffre():
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


# --- clés --------------------------------------------------------------------------
def check_name(name: str) -> str:
    """Nom de clé normalisé, ou ValueError avec la raison."""
    name = re.sub(r"[^A-Za-z0-9_]+", "_", str(name).strip()).strip("_").upper()
    if not NOM.fullmatch(name):
        raise ValueError("nom de clé invalide : lettres, chiffres et _ (3 à 48 caractères, commence par une lettre)")
    if INTERDITS.match(name):
        raise ValueError("ce nom est réservé : il changerait le fonctionnement de Jarvis ou de Windows")
    return name


def load_into_env() -> list[str]:
    """Au lancement : les clés du coffre deviennent disponibles pour les outils. Renvoie les noms chargés."""
    done = []
    for name, entry in _read().items():
        try:
            value = _open(entry)
        except Exception as e:
            print(f"[coffre] clé {name} illisible ({type(e).__name__}) : enregistre-la de nouveau dans les paramètres.")
            continue
        if value:
            os.environ[name] = value
            done.append(name)
    return done


def put(name: str, value: str) -> str:
    name = check_name(name)
    value = str(value).strip()
    if not value:
        raise ValueError("clé vide")
    if len(value) > 4000 or "\n" in value:
        raise ValueError("clé trop longue ou sur plusieurs lignes")
    data = _read()
    data[name] = _seal(value)
    _write(data)
    os.environ[name] = value
    _strip_env_file(name)               # elle ne reste pas en clair dans .env
    return name


def delete(name: str) -> bool:
    name = check_name(name)
    data = _read()
    found = data.pop(name, None) is not None
    if found:
        _write(data)
    found = _strip_env_file(name) or found
    found = os.environ.pop(name, None) is not None or found
    return found


def _strip_env_file(name: str) -> bool:
    path = _config.ROOT / ".env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    kept = [ln for ln in lines if ln.strip().partition("=")[0].strip() != name]
    if len(kept) == len(lines):
        return False
    path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return True


def listing() -> list[dict]:
    """Les clés, sans jamais leur valeur : nom, libellé, usage, présente, où elle est gardée."""
    stored = _read()
    apis = {a["cle"]: a["nom"] for a in apis_list() if a.get("cle")}
    out = []
    for name in list(CONNUES) + sorted(n for n in set(stored) | set(apis) if n not in CONNUES):
        label, use = CONNUES.get(name, (name, f"API « {apis[name]} »" if name in apis else "clé ajoutée par toi"))
        where = "coffre" if name in stored else "env" if os.environ.get(name) else ""
        out.append({"nom": name, "libelle": label, "usage": use, "presente": bool(where), "ou": where,
                    "maj": (stored.get(name) or {}).get("maj", ""), "connue": name in CONNUES})
    return out


def secrets_values() -> list[str]:
    """Les valeurs à ne jamais laisser paraître (pour les masquer dans un texte)."""
    names = set(_read()) | set(CONNUES) | {a.get("cle", "") for a in apis_list()}
    return [v for v in (os.environ.get(n, "") for n in names if n) if len(v) >= 6]


def mask(text: str) -> str:
    for value in secrets_values():
        text = text.replace(value, "•••")
    return text


# --- carnet des API ajoutées depuis les paramètres ----------------------------------
AUTH = ("bearer", "entete", "parametre", "aucune")


def apis_list() -> list[dict]:
    try:
        data = json.loads(_apis_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [a for a in data if isinstance(a, dict) and a.get("nom") and a.get("url")] if isinstance(data, list) else []


def api_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", _fold(name)).strip("_")
    if not slug:
        raise ValueError("donne un nom à cette API")
    return slug[:30]


def _fold(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()


def local_host(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") \
        or bool(re.fullmatch(r"(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.[\d.]+", host))


def api_put(nom: str, url: str, auth: str = "bearer", champ: str = "", description: str = "", cle: str = "") -> dict:
    """Ajoute ou remplace une API. cle : la clé elle-même (rangée au coffre) ; vide = clé inchangée."""
    from urllib.parse import urlparse
    slug = api_slug(nom)
    url = str(url).strip().rstrip("/")
    parts = urlparse(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise ValueError("adresse invalide : attendu https://…")
    if parts.scheme == "http" and not local_host(parts.hostname):
        raise ValueError("adresse en http refusée hors du réseau local : la clé partirait en clair (utilise https)")
    auth = auth if auth in AUTH else "bearer"
    champ = str(champ).strip()
    if auth in ("entete", "parametre") and not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", champ):
        raise ValueError("indique le nom de l'en-tête ou du paramètre qui porte la clé (ex. X-Api-Key)")
    entry = {"nom": slug, "url": url, "auth": auth, "champ": champ,
             "description": " ".join(str(description).split())[:300],
             "cle": "" if auth == "aucune" else "JARVIS_API_" + slug.upper()}
    if cle.strip() and entry["cle"]:
        put(entry["cle"], cle)
    items = [a for a in apis_list() if a["nom"] != slug] + [entry]
    _apis_file().parent.mkdir(exist_ok=True)
    _apis_file().write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    return entry


def api_delete(nom: str) -> bool:
    slug = api_slug(nom)
    items = apis_list()
    kept = [a for a in items if a["nom"] != slug]
    if len(kept) == len(items):
        return False
    _apis_file().write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        delete("JARVIS_API_" + slug.upper())
    except ValueError:
        pass
    return True


def apis_public() -> list[dict]:
    return [{**a, "cle_presente": bool(a.get("cle") and os.environ.get(a["cle"]))} for a in apis_list()]
