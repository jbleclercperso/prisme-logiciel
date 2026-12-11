"""Prisme à distance : la bibliothèque dans un navigateur, protégée par un mot de passe.

L'application de bureau ne s'ouvre pas par un lien : c'est un programme Qt.
Ce module sert donc la même collection en HTML, et réutilise tout ce qui a
déjà coûté cher — l'index des dossiers, les vignettes déjà fabriquées. Un
téléphone au bout du monde voit alors la bibliothèque du NAS, et lit les
vidéos sans rien télécharger d'entier.

Trois précautions, parce qu'il s'agit d'ouvrir une collection personnelle :

* **Le serveur écoute ce PC et le réseau de la maison** (le Wi-Fi), jamais
  l'internet directement : c'est le tunnel — Cloudflare, Tailscale — qui le
  rend joignable de l'extérieur, sans jamais ouvrir un port sur la box. On y
  entre par un mot de passe, ou par le lien d'invitation (`INVITE_PATH`).
* **Aucun chemin ne circule.** Chaque vidéo est désignée par une empreinte, et
  le serveur ne sert que ce que l'index connaît : demander
  `../../Windows/System32` ne mène nulle part.
* **Le mot de passe n'est jamais gardé en clair**, et les essais sont freinés
  puis bloqués — par visiteur, pas pour tout le monde : derrière le tunnel,
  chacun est reconnu à l'adresse que le tunnel a vue.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import edition, profils
from .access import JOURNAL
from .brand_data import LETTRAGE_PNG
from .query import parse, tester
from .textfold import fold

# La version perso sert aussi des visiteurs ; la version vendue, seulement la
# bibliotheque de son proprietaire, sur son telephone (edition.py). Ces
# adresses-la n'y repondent pas : accueil, preferences, presence, sondages,
# missions. Le code de verrouillage, lui, reste (`/api/pin`, et `/api/profil`
# qui dit seulement s'il y en a un).
VISITORS = edition.perso()
VISITOR_ROUTES = frozenset((
    "/api/pourvous", "/api/tag", "/api/ici",
    "/api/sondages", "/api/sondage", "/api/missions", "/api/mission",
    "/api/mission/morceau",
))

# Ce qui suit ne sert qu'a la bibliotheque du PC (`Library`) : l'index, le
# cache des vignettes, Qt. Le serveur qui tourne sur le NAS (`nas/serveur.py`)
# n'a que Python, et sa propre bibliotheque, tiree du catalogue que Prisme y
# depose : ces imports ne se font donc qu'a l'usage.

# Combien de temps une session reste ouverte sans qu'on ait à se réauthentifier.
SESSION_HOURS = 24 * 14
# Essais manques avant blocage, pour un meme visiteur. Le premier blocage dure
# `LOCKOUT` secondes, et double a chaque nouvel echec, jusqu'a `LOCKOUT_MAX` :
# un blocage fixe laissait un essai toutes les cinq minutes, indefiniment.
MAX_TRIES = 8
LOCKOUT = 300
LOCKOUT_MAX = 6 * 3600
# Un visiteur sans echec depuis ce temps repart de zero : les fautes de frappe
# d'hier ne comptent pas contre aujourd'hui.
FORGET = 24 * 3600
# Une verification a la fois (le PBKDF2 prend un quart de seconde de
# processeur) ; au-dela de cette attente, on demande de revenir plutot que
# d'empiler des fils qui attendent.
CHECK_WAIT = 10
# Morceaux envoyés au navigateur : assez gros pour que le partage suive, assez
# petits pour qu'un saut dans la vidéo réponde tout de suite.
CHUNK = 512 * 1024
# Ce qu'on rend d'un coup quand le navigateur demande « la suite » sans borne :
# de quoi lancer la lecture, sans lire le fichier entier sur le NAS.
OPEN_RANGE = CHUNK * 8
# Les dossiers partent par pages : la premiere s'affiche au bout de quelques
# kilo-octets, au lieu d'attendre sept mega-octets en 4G.
PAGE = 300
PAGE_MAX = 1000
# En dessous, compresser coute plus que ce que l'on gagne.
GZIP_MIN = 1024
JSON_KIND = "application/json; charset=utf-8"


# ---------------------------------------------------------------------------
# Le mot de passe : jamais en clair, nulle part
# ---------------------------------------------------------------------------

def hash_password(password: str, salt: str = "") -> tuple:
    """(sel, empreinte) — PBKDF2, deux cent mille tours.

    Même si le fichier de configuration tombait entre de mauvaises mains, le
    mot de passe ne s'en déduirait pas en un temps raisonnable.
    """
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000)
    return salt, digest.hex()


def password_ok(password: str, salt: str, expected: str) -> bool:
    if not salt or not expected:
        return False
    _salt, found = hash_password(password, salt)
    # Comparaison à temps constant : autrement, la durée de la réponse
    # renseignerait sur le nombre de caractères devinés.
    return hmac.compare_digest(found, expected)


# ---------------------------------------------------------------------------
# L'invitation : un lien qui suffit pour entrer
# ---------------------------------------------------------------------------
# Taper un mot de passe de douze caracteres sur un telephone, pour chaque
# personne a qui l'on veut montrer la bibliotheque, c'etait trop. Le lien
# porte une cle tiree au hasard (144 bits : introuvable a l'essai) ; l'ouvrir
# ouvre une session, comme le mot de passe. Changer la cle ferme toutes les
# sessions : l'ancien lien ne mene plus nulle part.
INVITE_PATH = "/entrer/"


def new_invite() -> str:
    return secrets.token_urlsafe(18)


def invite_ok(given: str, expected: str) -> bool:
    if not given or not expected:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def lan_address() -> str:
    """L'adresse de ce PC sur le Wi-Fi ou le réseau de la maison, ou "".

    Une « connexion » UDP n'envoie rien : elle demande seulement au système
    par quelle carte il sortirait, et donc sous quelle adresse on le voit.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.254.254.254", 1))
        found = probe.getsockname()[0]
    except OSError:
        return ""
    finally:
        probe.close()
    return "" if found.startswith("127.") or found == "0.0.0.0" else found


# ---------------------------------------------------------------------------
# Le catalogue : ce que le serveur accepte de montrer
# ---------------------------------------------------------------------------

# Ce que le partage ne montre pas (`telcache.py`) : regle depuis le PC, il
# vaut pour la page servie par le PC ; le NAS applique la meme liste.
HIDDEN = None


def set_hidden(entries: dict) -> None:
    """La liste des dossiers et videos caches sur le telephone."""
    global HIDDEN
    from .telcache import Matcher
    HIDDEN = Matcher(entries)


class Library:
    """Les dossiers et les vidéos connus de l'index, désignés par empreinte.

    Rien n'est relu sur le partage pour dresser cette liste : c'est l'index
    que l'application a rempli en analysant, et il tient en mémoire.
    """

    def __init__(self, root: Path, expand: bool = True, width: int = 480):
        self.root = Path(root)
        self.expand = expand
        self.width = width
        self.folders: list = []
        self.videos: dict = {}        # empreinte -> chemin
        self.by_folder: dict = {}     # empreinte de dossier -> [empreintes]
        self.built_at = 0.0
        # Change a chaque refresh : c'est l'ETag du catalogue, et ce qui dit
        # au navigateur que la grille qu'il garde est encore la bonne.
        self.version = ""
        self._lock = threading.Lock()
        self._whole = None            # (version, json, json compresse)
        self._folded = None           # (version, [(empreinte, nom replie)])
        # Les videos arrivees depuis la derniere analyse (les liens envoyes du
        # telephone, `liens.py`) : empreinte -> (chemin, infos). Montrees dans
        # leur dossier tant que le catalogue ne les connait pas.
        self.extras: dict = {}
        self.refresh()

    @staticmethod
    def mark(path) -> str:
        """L'empreinte courte qui désigne un fichier dans les adresses.

        Le chemin lui-même ne circule pas : il dirait où vivent les fichiers,
        et permettrait d'en demander d'autres.
        """
        return hashlib.sha1(str(path).encode("utf-8", "replace")).hexdigest()[:16]

    def refresh(self) -> None:
        from .scan import MODE_FOLDERS, cached_items, human_size, under_veiled
        folders = []
        videos = {}
        by_folder = {}
        hide = HIDDEN if HIDDEN else None
        for item in cached_items(self.root, MODE_FOLDERS, self.expand):
            # Strict : l'interrupteur « montrer les dossiers masques » vaut
            # pour l'ecran du PC, jamais pour le partage.
            if (item.is_tag or not item.videos or under_veiled(item.path, strict=True)
                    or (hide is not None and hide.path(item.path))):
                # Ce qui est masqué ici l'est aussi au dehors : l'adresse
                # publique ne doit pas montrer ce que la fenêtre cache.
                continue
            key = self.mark(item.path)
            inside = []
            for video in item.videos:
                if under_veiled(video, strict=True):
                    continue
                if hide is not None and hide.path(video):
                    # Cachee sur le telephone (`telcache.py`).
                    continue
                mark = self.mark(video)
                videos[mark] = Path(video)
                inside.append(mark)
            if not inside:
                continue
            by_folder[key] = inside
            folders.append({
                "id": key,
                "name": ("Sans dossier" if item.loose_only
                         else item.path.name or str(item.path)),
                "count": item.video_count or len(inside),
                "size": human_size(item.size),
                "cover": inside[0] if inside else "",
                "shelf": self._shelf_of(item),
            })
        folders.sort(key=lambda entry: entry["name"].lower())
        now = time.time()
        with self._lock:
            self.folders, self.videos, self.by_folder = folders, videos, by_folder
            self._merge_extras(catalogue=True)
            self.built_at = now
            self.version = f"{time.time_ns():x}"
            # Le reste se refait a la premiere demande, sur le fil du serveur :
            # replier cent mille noms ici retarderait la fenetre.
            self._whole = None
            self._folded = None

    # Le dossier des videos arrivees du telephone, en tete de la liste.
    EXTRAS_ID = "telecharges"

    def add_download(self, path, mark: str = "", info: dict | None = None) -> str:
        """Une video arrivee du telephone : visible tout de suite, sans
        attendre l'analyse. Rend son empreinte."""
        mark = mark or self.mark(path)
        with self._lock:
            self.extras[mark] = (Path(path), dict(info or {}))
            self._merge_extras()
            self.version = f"{time.time_ns():x}"
            self._whole = None
            self._folded = None
        return mark

    def _merge_extras(self, catalogue: bool = False) -> None:
        """Sous le verrou : les videos arrivees, dans leur dossier. `catalogue` :
        `videos` vient d'etre relu -- ce qu'il connait n'est plus a part."""
        from .liens import FOLDER_NAME
        if not self.extras:
            return
        for mark, (path, _info) in list(self.extras.items()):
            if (catalogue and mark in self.videos) or not path.exists():
                del self.extras[mark]
                if not catalogue:
                    self.videos.pop(mark, None)
        self.folders = [f for f in self.folders if f.get("id") != self.EXTRAS_ID]
        self.by_folder.pop(self.EXTRAS_ID, None)
        fresh = list(self.extras)
        if not fresh:
            return
        for mark in fresh:
            self.videos[mark] = self.extras[mark][0]
        fresh.sort(key=lambda mark: -self._extra_time(mark))
        self.by_folder[self.EXTRAS_ID] = fresh
        self.folders.insert(0, {"id": self.EXTRAS_ID, "name": FOLDER_NAME,
                                "count": len(fresh), "size": "", "cover": fresh[0],
                                "shelf": ""})

    def _extra_time(self, mark: str) -> float:
        try:
            return self.extras[mark][0].stat().st_mtime
        except OSError:
            return 0.0

    def _shelf_of(self, item) -> str:
        """Le dossier « + » de la racine d'ou vient ce dossier, ou ""."""
        try:
            parts = Path(item.path).relative_to(self.root).parts
        except ValueError:
            return ""
        if not parts:
            return ""
        return parts[0] if parts[0].startswith("+") else ""

    def shelf_entries(self, shelf: str | None = None) -> list:
        """Ce que montre la page, a un niveau donne.

        Sans `shelf` : les rayons -- un dossier « + » et tous ses dossiers,
        comme une seule carte -- et les dossiers qui n'en ont pas. Avec : les
        dossiers de ce rayon. Sur le telephone, « + Ass » se cherchait en vain
        parmi six cents dossiers melanges ; le voici, avec les siens."""
        with self._lock:
            version, folders = self.version, self.folders
            kept = getattr(self, "_top", None)
        if shelf:
            return [f for f in folders if f.get("shelf") == shelf]
        if kept is not None and kept[0] == version:
            return kept[1]
        shelves: dict = {}
        top = []
        for f in folders:
            name = f.get("shelf") or ""
            if not name:
                top.append(f)
                continue
            entry = shelves.get(name)
            if entry is None:
                entry = shelves[name] = {"id": "rayon:" + name, "name": name,
                                         "count": 0, "folders": 0, "size": "",
                                         "cover": f.get("cover", ""), "rayon": True}
                top.append(entry)
            entry["count"] += f.get("count", 0)
            entry["folders"] += 1
        # Les videos arrivees du telephone d'abord : c'est la qu'on les attend.
        top.sort(key=lambda entry: (entry.get("id") != self.EXTRAS_ID,
                                    entry["name"].lower()))
        with self._lock:
            if self.version == version:
                self._top = (version, top)
        return top

    def folders_page(self, start: int, count: int, shelf: str | None = None) -> tuple:
        """(version, total, entrees de `start` a `start + count`)."""
        with self._lock:
            version = self.version
        found = self.shelf_entries(shelf)
        start = max(0, start)
        return version, len(found), found[start:start + max(0, count)]

    def whole(self) -> tuple:
        """(version, json, json compresse) de tout le catalogue, fait une fois.

        Le reserialiser a chaque demande tenait le verrou global de Python
        pendant cent cinquante millisecondes — autant de gel pour la fenetre.
        """
        with self._lock:
            version, folders, kept = self.version, self.folders, self._whole
        if kept is not None and kept[0] == version:
            return kept
        body = json.dumps(
            {"folders": folders, "total": len(folders), "version": version},
            ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        kept = (version, body, gzip.compress(body, compresslevel=5, mtime=0))
        with self._lock:
            if self.version == version:
                self._whole = kept
        return kept

    def _folded_names(self) -> list:
        """[(empreinte, nom replie)] des videos, replies une fois par catalogue."""
        with self._lock:
            # Une copie : un telechargement du telephone qui se termine
            # ajoute au catalogue pendant qu'on le parcourt (« dictionary
            # changed size »), et la recherche du visiteur mourait sans reponse.
            version, videos, kept = self.version, list(self.videos.items()), self._folded
        if kept is not None and kept[0] == version:
            return kept[1]
        names = [(mark, fold(path.name)) for mark, path in videos]
        with self._lock:
            if self.version == version:
                self._folded = (version, names)
        return names

    def thumb_file(self, path: Path, mark: str = "") -> Path:
        """Ou se trouve la vignette de cette video (`mark` : son empreinte)."""
        from .media import BLIND_START, thumb_path
        return thumb_path(path, BLIND_START, self.width)

    # La telé agrandit les vignettes (1 a 3 colonnes, grande image du haut) :
    # 480 px y sont floues. Une version large est fabriquee a la demande, une a
    # la fois, en arriere-plan ; en attendant, la petite sert.
    LARGE = 960
    _large_busy: set = set()
    _large_pool = None

    def _large_ready(self, path: Path, mark: str):
        try:
            from .media import BLIND_START, cached_thumb
            return cached_thumb(path, BLIND_START, self.LARGE)
        except Exception:
            return None

    def _large_make(self, path: Path, mark: str) -> None:
        from .media import BLIND_START, extract_thumb
        extract_thumb(path, BLIND_START, self.LARGE)

    def large_thumb(self, path: Path, mark: str = ""):
        """La vignette large de cette video si elle existe ; sinon la fait faire
        sans attendre et rend None."""
        found = self._large_ready(path, mark)
        if found is not None:
            return found
        key = mark or str(path)
        with self._lock:
            if key in self._large_busy:
                return None
            if Library._large_pool is None:
                from concurrent.futures import ThreadPoolExecutor
                Library._large_pool = ThreadPoolExecutor(max_workers=1)
            self._large_busy.add(key)

        def make():
            try:
                self._large_make(path, mark)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._large_busy.discard(key)
        Library._large_pool.submit(make)
        return None

    def folder_id(self, mark: str) -> str:
        """L'empreinte du dossier de cette video (« Rester dans le dossier »)."""
        # Sans verrou : video_entry est appelee sous verrou ici et la ; au pire
        # la table se refait deux fois.
        by_folder = self.by_folder
        if getattr(self, "_fid_of", None) is not by_folder:
            self._fid_map = {one: key for key, marks in list(by_folder.items()) for one in marks}
            self._fid_of = by_folder
        return self._fid_map.get(mark, "")

    def video_entry(self, mark: str) -> dict | None:
        from .index import INDEX
        from .scan import human_duration
        path = self.videos.get(mark)
        if path is None:
            return None
        if mark in self.extras:
            info = self.extras[mark][1]
            if info.get("duration") or info.get("height"):
                return {"id": mark, "name": path.name, "folder": path.parent.name,
                        "fid": self.folder_id(mark),
                        "duration": info.get("duration", ""),
                        "height": info.get("height", 0), "width": info.get("width", 0)}
        info = INDEX.probe(path) or {}
        return {
            "id": mark,
            "name": path.name,
            "folder": path.parent.name,
            "fid": self.folder_id(mark),
            "duration": human_duration(info["duration"]) if info.get("duration") else "",
            "height": info.get("height") or 0,
            "width": info.get("width") or 0,
        }

    SORTS = ("taille", "duree", "recent", "nom")

    def videos_page(self, start: int, count: int, sort: str = "") -> tuple:
        """(version, total, videos de `start` a `start + count`), rangees par
        dossier puis par nom : l'onglet « Vidéos » de la page distante.

        `sort` (le bouton « Trier » de la tele) : « taille » et « duree » les
        plus grosses ou longues d'abord, « recent » les plus neuves d'abord,
        « nom » de A a Z. L'ordre est calcule une fois par version et par tri."""
        sort = sort if sort in self.SORTS else ""
        with self._lock:
            version, folders, by_folder = self.version, self.folders, self.by_folder
            kept = getattr(self, "_orders", {})
            order = kept.get(sort) if getattr(self, "_order_of", None) == version else None
        if order is None:
            order = [mark for folder in folders for mark in by_folder.get(folder["id"], [])]
            if sort:
                # Sur le NAS, interroger 40 000 fichiers prend des minutes :
                # le tri se calcule a part, et l'ordre par dossier sert en
                # attendant (avant, l'onglet restait noir).
                self._sort_later(version, list(order), sort)
            else:
                with self._lock:
                    if self.version == version:
                        if getattr(self, "_order_of", None) != version:
                            self._orders, self._order_of = {}, version
                        self._orders[sort] = order
        start = max(0, start)
        page = [entry for entry in (self.video_entry(mark)
                                    for mark in order[start:start + max(0, count)])
                if entry]
        return version, len(order), page

    def _sort_later(self, version: str, order: list, sort: str) -> None:
        busy = getattr(self, "_sorting", None)
        if busy is None:
            busy = self._sorting = set()
        key = (version, sort)
        if key in busy:
            return
        busy.add(key)

        def run():
            try:
                done = self._sorted(order, sort)
            except Exception:                              # noqa: BLE001
                done = order
            with self._lock:
                if self.version == version:
                    if getattr(self, "_order_of", None) != version:
                        self._orders, self._order_of = {}, version
                    self._orders[sort] = done
            busy.discard(key)

        threading.Thread(target=run, name="prisme-tri", daemon=True).start()

    def _sorted(self, order: list, sort: str) -> list:
        videos = self.videos
        entries = getattr(self, "entries", None) or {}

        def seconds(text: str) -> int:
            total = 0
            for part in str(text or "").split(":"):
                total = total * 60 + (int(part) if part.isdigit() else 0)
            return total

        def stat(mark):
            try:
                return videos[mark].stat()
            except (OSError, KeyError):
                return None

        if sort == "nom":
            return sorted(order, key=lambda m: fold(videos[m].name) if m in videos else "")
        if sort == "duree" and entries:
            # Le NAS : la duree est deja dans le catalogue.
            return sorted(order, key=lambda m: seconds((entries.get(m) or {}).get("duration")),
                          reverse=True)
        if sort == "duree":
            from .index import INDEX

            def length(mark):
                if mark in self.extras:
                    raw = self.extras[mark][1].get("seconds")
                    if raw:
                        return raw
                path = videos.get(mark)
                info = (INDEX.probe(path) or {}) if path else {}
                return info.get("duration") or 0
            return sorted(order, key=length, reverse=True)
        field = "st_size" if sort == "taille" else "st_mtime"
        return sorted(order, key=lambda m: getattr(stat(m), field, 0), reverse=True)

    def search_folders(self, text: str, limit: int = 60) -> list:
        """Les dossiers dont le nom repond a la recherche."""
        if not text.strip():
            return []
        test = tester(parse(text))
        with self._lock:
            folders = self.folders
        return [f for f in folders if test(fold(f["name"]))][:limit]

    def random(self, count: int = 1, shape: str = "", folder: str = "") -> list:
        """Quelques videos au hasard, dans toute la bibliotheque ou un dossier.

        `shape` : « vertical » ou « horizontal », pour le mur de la tele ; une
        video dont on ignore la forme n'y entre pas. On tire dans le vivier
        jusqu'a en avoir assez, sans le parcourir tout entier."""
        import random
        count = min(max(1, count), 50)
        with self._lock:
            marks = list(self.by_folder.get(folder, ()) if folder else self.videos)
        if not shape:
            picked = random.sample(marks, min(count, len(marks)))
        else:
            random.shuffle(marks)
            picked = marks[:600]
        found = []
        for mark in picked:
            entry = self.video_entry(mark)
            if not entry:
                continue
            if shape:
                width, height = entry.get("width") or 0, entry.get("height") or 0
                if not (width and height) or (height > width) != (shape == "vertical"):
                    continue
            found.append(entry)
            if len(found) >= count:
                break
        return found

    def for_likes(self, likes: list, limit: int = 60) -> list:
        """« Pour vous » : des videos de chaque preference, a tour de role,
        melangees chaque jour autrement. Une seule passe sur les noms, gardee
        une heure par catalogue."""
        import random
        likes = [like for like in likes if like in profils.LIKE_TERMS][:20]
        if not likes:
            return []
        day = time.strftime("%Y%m%d%H")
        key = (self.version, tuple(likes), day, limit)
        kept = getattr(self, "_for_likes", {})
        if key in kept:
            marks = kept[key]
        else:
            tests = [tester(parse(profils.like_query(like))) for like in likes]
            buckets = [[] for _ in likes]
            for mark, folded in self._folded_names():
                for test, bucket in zip(tests, buckets):
                    if len(bucket) < 400 and test(folded):
                        bucket.append(mark)
            shuffle = random.Random(f"{day}{likes}")
            for bucket in buckets:
                shuffle.shuffle(bucket)
            marks, seen = [], set()
            while len(marks) < limit and any(buckets):
                for bucket in buckets:
                    while bucket:
                        mark = bucket.pop()
                        if mark not in seen:
                            seen.add(mark)
                            marks.append(mark)
                            break
            if len(kept) > 50:
                kept = {}
            kept[key] = marks
            self._for_likes = kept
        found = [self.video_entry(mark) for mark in marks[:limit]]
        return [entry for entry in found if entry]

    def search(self, text: str, limit: int = 300) -> list:
        # La recherche est analysee une fois, et les noms sont deja replies :
        # on la reanalysait pour chacun des cent mille noms.
        test = tester(parse(text))
        found = []
        for mark, folded in self._folded_names():
            if test(folded):
                entry = self.video_entry(mark)
                if entry:
                    found.append(entry)
                if len(found) >= limit:
                    break
        return found


# ---------------------------------------------------------------------------
# Le serveur
# ---------------------------------------------------------------------------

def visitor(peer: str, forwarded: str = "") -> str:
    """L'adresse du visiteur : celle du pair, ou celle que le tunnel a vue.

    Derriere cloudflared ou Tailscale, tout arrive de 127.0.0.1 : compter les
    essais par pair revenait a les compter pour tout le monde, et un inconnu
    bloquait le proprietaire. Les deux tunnels ecrivent l'adresse du vrai
    visiteur a la FIN de X-Forwarded-For (Cloudflare l'ajoute, Tailscale la
    pose seule) ; le debut de la liste, lui, vient du visiteur et ne prouve
    rien. On ne croit cet en-tete que d'un pair local — le tunnel : sur le
    reseau, n'importe qui pourrait l'ecrire.
    """
    if not forwarded:
        return peer
    try:
        if not ipaddress.ip_address(peer).is_loopback:
            return peer
        return str(ipaddress.ip_address(forwarded.split(",")[-1].strip()))
    except ValueError:
        return peer


def bucket(address: str) -> str:
    """Ce qui compte les essais : l'adresse, ou son /64 en IPv6.

    Une seule box IPv6 dispose de milliards d'adresses : les compter une par
    une laisserait changer d'adresse a chaque essai.
    """
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    if found.version == 6:
        if found.ipv4_mapped is not None:
            return str(found.ipv4_mapped)
        return str(ipaddress.ip_network(f"{found}/64", strict=False))
    return str(found)


def byte_range(asked: str, total: int):
    """Lit un en-tete Range. Rend None (tout envoyer), () (demande hors du
    fichier : 416) ou (premier, dernier) octets, bornes comprises.

    Un en-tete mal forme est ignore, comme le veut la norme : on envoie tout.
    Un debut au-dela de la fin n'est pas « la fin du fichier » — c'est une
    demande impossible, et Safari attend qu'on le dise.
    """
    if total <= 0 or not asked.startswith("bytes="):
        return None
    start, dash, end = asked[len("bytes="):].split(",")[0].strip().partition("-")
    start, end = start.strip(), end.strip()

    def number(text: str) -> bool:
        return text.isascii() and text.isdigit()

    if not dash or (start and not number(start)) or (end and not number(end)):
        return None
    if start:
        first = int(start)
        last = int(end) if end else first + OPEN_RANGE - 1
        if last < first:
            return None
    elif end:
        suffix = int(end)                      # les derniers octets
        if suffix == 0:
            return ()
        first, last = max(0, total - suffix), total - 1
    else:
        return None
    if first >= total:
        return ()
    return first, min(last, total - 1)


class Guard:
    """Sessions ouvertes, et essais manqués par visiteur."""

    def __init__(self):
        self.sessions: dict = {}
        # visiteur -> (echecs, bloque jusqu'a, dernier echec)
        self.tries: dict = {}
        # visiteur -> essais en cours de verification
        self.pending: dict = {}
        self.lock = threading.Lock()
        # Le hachage, un a la fois : une rafale ne prend jamais qu'un coeur,
        # et la fenetre de Prisme garde les autres.
        self.checking = threading.Lock()

    def open(self, label: str = "") -> str:
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.sessions[token] = (time.time() + SESSION_HOURS * 3600, label)
        return token

    def label(self, token: str) -> str:
        with self.lock:
            found = self.sessions.get(token)
        return found[1] if found else "" 

    def valid(self, token: str) -> bool:
        if not token:
            return False
        with self.lock:
            found = self.sessions.get(token)
            if found is None:
                return False
            if found[0] < time.time():
                self.sessions.pop(token, None)
                return False
        return True

    def close(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)

    def _state(self, who: str, now: float) -> tuple:
        count, until, last = self.tries.get(who, (0, 0.0, 0.0))
        if count and until <= now and now - last > FORGET:
            self.tries.pop(who, None)
            return 0, 0.0, 0.0
        return count, until, last

    def admit(self, who: str) -> float:
        """Reserve un essai. Zero s'il est accepte, sinon les secondes a attendre.

        La reservation se fait sous le verrou, AVANT le hachage : verifier
        d'abord et compter apres laissait quarante essais simultanes passer
        la barre des huit.
        """
        now = time.time()
        with self.lock:
            count, until, _last = self._state(who, now)
            if until > now:
                return until - now
            busy = self.pending.get(who, 0)
            if count >= MAX_TRIES:
                # Apres un blocage : un seul essai, et le suivant attend son
                # verdict.
                if busy:
                    return 1.0
            elif count + busy >= MAX_TRIES:
                return 1.0
            self.pending[who] = busy + 1
            return 0.0

    def settle(self, who: str, ok) -> None:
        """Rend la reservation. `ok` : vrai, faux, ou None si rien n'a ete verifie."""
        now = time.time()
        with self.lock:
            busy = self.pending.get(who, 0) - 1
            if busy > 0:
                self.pending[who] = busy
            else:
                self.pending.pop(who, None)
            if ok is None:
                return
            if ok:
                self.tries.pop(who, None)
                return
            count, _until, _last = self._state(who, now)
            count += 1
            until = 0.0
            if count >= MAX_TRIES:
                until = now + min(LOCKOUT * 2 ** min(count - MAX_TRIES, 16),
                                  LOCKOUT_MAX)
            self.tries[who] = (count, until, now)
            if len(self.tries) > 10_000:
                # Des milliers d'adresses : ne garder que ce qui bloque encore.
                for key in [key for key, (_c, end, last) in self.tries.items()
                            if end <= now and now - last > LOCKOUT]:
                    self.tries.pop(key, None)


def _public_name(address: str) -> bool:
    """Ce nom d'hote a-t-il, pour Internet, une adresse publique ? Demande a
    un DNS public (Google, en https) ; dans le doute, oui."""
    import urllib.request
    from urllib.parse import urlparse as _parse
    host = _parse(address).hostname or ""
    if not host:
        return False
    try:
        with urllib.request.urlopen(
                f"https://dns.google/resolve?name={quote(host)}&type=A", timeout=5) as answer:
            told = json.loads(answer.read().decode("utf-8", "replace"))
    except Exception:                                   # noqa: BLE001
        return True
    found = [entry.get("data", "") for entry in told.get("Answer") or []
             if entry.get("type") == 1]
    if not found:
        return False
    tailnet = ipaddress.ip_network("100.64.0.0/10")
    try:
        return any(ipaddress.ip_address(ip) not in tailnet for ip in found)
    except ValueError:
        return True


class _Listener(ThreadingHTTPServer):
    """Le serveur HTTP, seul sur son port.

    Sous Windows, SO_REUSEADDR (pose par defaut) laisse un second programme
    ecouter sur le meme port : un ancien Prisme reste en vie, ou un intrus
    local, recevait alors une partie des visites — mots de passe compris.
    """

    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if os.name == "nt" and exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    # Les connexions ouvertes : arreter le partage les coupe. Fermer la seule
    # ecoute laissait un telephone deja connecte (HTTP/1.1 garde la ligne)
    # continuer a parcourir et a lire -- partage decoche, ou mot de passe
    # change.
    def process_request(self, request, client_address):
        with self._open_lock:
            self._open.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        with self._open_lock:
            self._open.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request, client_address) -> None:
        # Une ligne coupee (telephone parti, partage arrete, delai depasse)
        # n'est pas une erreur a imprimer.
        if isinstance(sys.exc_info()[1], (OSError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def cut_all(self) -> None:
        with self._open_lock:
            open_now, self._open = list(self._open), set()
        for request in open_now:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def __init__(self, *args, **kwargs):
        self._open = set()
        self._open_lock = threading.Lock()
        super().__init__(*args, **kwargs)


class Server:
    """Le serveur, et ce qu'il faut pour le démarrer et l'arrêter proprement."""

    def __init__(self, root: Path, salt: str, digest: str, port: int = 8713,
                 host: str = "127.0.0.1", expand: bool = True, width: int = 480,
                 invite: str = "", library=None):
        # Celle du PC, tiree de l'index ; ou celle qu'on donne (le NAS).
        self.library = library if library is not None else Library(root, expand, width)
        # Les photos (le NAS seulement, `nas/serveur.py`) : une autre bibliotheque, que
        # la page demande avec « kind=photo » ; None, ce serveur n'en a pas.
        self.photos = None
        self.salt, self.digest = salt, digest
        # La cle du lien d'invitation (`INVITE_PATH`), ou "" : pas de lien.
        self.invite = invite
        # L'adresse https ou la page s'installe comme une application (le NAS
        # derriere Tailscale), ou "" : celle ou l'on est.
        self.secure = ""
        # Qui est la en ce moment, et ce qu'il regarde : visiteur -> fiche.
        self.live: dict = {}
        self.live_lock = threading.Lock()
        self.guard = Guard()
        # Les icones de l'application (taille -> PNG), pour l'ecran d'accueil.
        self.icons: dict = {}
        # Ou ranger les demandes envoyees du telephone (`demandes.py`) :
        # le PC et le NAS le disent chacun ; None, aucune n'est recue.
        self.requests_path = None
        # La file des liens envoyes du telephone (`liens.LinkJobs`), ou None :
        # un lien n'est alors qu'une demande, a traiter a la main.
        self.downloads = None
        self.host, self.port = host, port
        self.httpd = None
        self.thread = None

    # Un visiteur sans signe de vie depuis ce temps n'est plus « connecte ».
    LIVE_SECONDS = 90

    def secure_works(self) -> bool:
        """L'adresse https (Tailscale Funnel) repond-elle d'Internet ? Verifie
        au plus toutes les cinq minutes."""
        if not self.secure.startswith("https://"):
            return False
        now = time.time()
        known = getattr(self, "_secure_seen", None)
        if known is not None and known[0] == self.secure and now - known[1] < 300:
            return known[2]
        # A part, et trois secondes d'attente au plus : la resolution du nom
        # n'obeit pas au delai, et pouvait retenir la page longtemps.
        address, result = self.secure, []

        def probe() -> None:
            import urllib.request
            if not _public_name(address):
                # Le nom ne mene, pour Internet, qu'au reseau Tailscale prive
                # (100.x) : Funnel est coupe, le telephone en 4G n'y arrive pas
                # -- meme si le NAS, lui, s'y joint.
                result.append(False)
                self._secure_seen = (address, time.time(), False)
                return
            try:
                with urllib.request.urlopen(address.rstrip("/") + "/sw.js", timeout=5) as answer:
                    result.append(answer.status == 200)
            except Exception:                           # noqa: BLE001
                result.append(False)
            self._secure_seen = (address, time.time(), result[0])

        worker = threading.Thread(target=probe, name="prisme-https", daemon=True)
        worker.start()
        worker.join(3.0)
        return bool(result and result[0])

    def seen(self, label: str, ip: str = "") -> None:
        """Un visiteur vient de demander quelque chose."""
        now = time.time()
        with self.live_lock:
            entry = self.live.setdefault(label, {"label": label, "video": "",
                                                 "name": "", "at": 0.0,
                                                 "playing": False, "beat": 0.0})
            entry["seen"] = now
            entry["ip"] = ip

    def set_view(self, label: str, view: str) -> None:
        """Ou en est ce visiteur dans la page : un dossier, une recherche…"""
        with self.live_lock:
            entry = self.live.setdefault(label, {"label": label, "video": "",
                                                 "name": "", "at": 0.0, "ip": "",
                                                 "playing": False, "beat": 0.0})
            entry["seen"] = time.time()
            entry["view"] = view

    def watching(self, label: str, mark: str, name: str, at: float,
                 playing: bool) -> None:
        """Ou en est ce visiteur, dans quelle video."""
        now = time.time()
        with self.live_lock:
            entry = self.live.setdefault(label, {"label": label, "ip": ""})
            entry.update(seen=now, beat=now, video=mark, name=name,
                         at=float(at or 0.0), playing=bool(playing))

    def viewers(self) -> list:
        """Les visiteurs du moment, avec leur position estimee a maintenant."""
        now = time.time()
        found = []
        with self.live_lock:
            for label, entry in list(self.live.items()):
                if now - entry.get("seen", 0) > self.LIVE_SECONDS:
                    del self.live[label]
                    continue
                shown = dict(entry)
                if shown.get("playing") and shown.get("beat"):
                    shown["at"] = shown.get("at", 0.0) + (now - shown["beat"])
                found.append(shown)
        found.sort(key=lambda entry: entry["label"])
        return found

    def start(self) -> int:
        handler = _make_handler(self)
        try:
            self.httpd = _Listener((self.host, self.port), handler)
        except OSError:
            if not self.port:
                raise
            # Le port habituel est pris (un autre programme, un ancien Prisme) :
            # un port libre vaut mieux qu'un partage qui ne s'ouvre pas.
            self.httpd = _Listener((self.host, 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="prisme-web", daemon=True)
        self.thread.start()
        return self.port

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd.cut_all()
            self.httpd = None
        self.thread = None

    @property
    def running(self) -> bool:
        return self.httpd is not None

    @property
    def profiles_path(self):
        """Les profils de la page mobile, a cote des demandes."""
        return profils.path_for(self.requests_path)

    @property
    def mission_paths(self) -> tuple:
        """(missions, envois, dossier des videos recues) : `missions.py`."""
        from . import missions
        return missions.paths_for(self.requests_path)

    @property
    def survey_paths(self) -> tuple:
        """(sondages, reponses), a cote des demandes (`sondages.py`)."""
        from . import sondages
        return sondages.paths_for(self.requests_path)


def _make_handler(server: Server):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Prisme"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        # Un telephone parti sans fermer (veille, reseau perdu) libere sa
        # ligne au bout de deux minutes : elle retenait un fil pour toujours.
        timeout = 120

        # -- plomberie ---------------------------------------------------
        def log_message(self, *_args) -> None:
            """Silence : le journal par défaut écrit sur la sortie d'erreur,
            que l'application n'a pas quand elle tourne sans console."""

        def _who(self) -> str:
            peer = self.client_address[0] if self.client_address else "?"
            return visitor(peer, self.headers.get("X-Forwarded-For", ""))

        def _agent(self) -> str:
            return self.headers.get("User-Agent", "")

        def _label(self) -> str:
            """Le nom du visiteur : tire de l'identifiant que la page s'est
            donne, d'abord -- une personne, un nom, quel que soit son
            telephone. Sans lui (mot de passe, page d'avant), celui de sa
            session, ou de son appareil."""
            from .access import describe
            me = self._me()
            if me:
                return describe(self._who(), self._agent(), tag=me[:6])
            return (server.guard.label(self._token())
                    or describe(self._who(), self._agent()))

        def _key(self, query: dict | None = None) -> str:
            """La cle du lien, jointe a la demande par la page (en-tete) ou a
            l'adresse d'une image, d'une video (`?cle=`)."""
            given = self.headers.get("X-Prisme-Cle", "")
            if not given and query:
                given = query.get("cle", [""])[0]
            return given

        def _allowed(self, query: dict | None = None) -> bool:
            """Une session ouverte, ou la cle du lien : l'une suffit. Le cookie
            seul echouait dans les navigateurs integres aux lecteurs de QR
            code, qui ne le gardent pas -- et l'on tombait sur un mot de passe
            qui n'existait pas."""
            if server.guard.valid(self._token()):
                return True
            return invite_ok(self._key(query), server.invite)

        def _has_password(self) -> bool:
            return bool(server.salt and server.digest)

        def _token(self) -> str:
            raw = self.headers.get("Cookie", "")
            for piece in raw.split(";"):
                name, _, value = piece.strip().partition("=")
                if name == "prisme":
                    return value
            return ""

        def _send(self, code, body=b"", kind="text/html; charset=utf-8",
                  extra=None) -> None:
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            # Une bibliotheque personnelle n'a rien a faire dans un cadre
            # etranger, ni dans un moteur de recherche.
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            if kind.startswith("text/html"):
                # Seuls les scripts et le style ecrits ici s'executent : un nom
                # de fichier piege ne pourrait rien lancer, meme insere tel quel.
                self.send_header("Content-Security-Policy", CSP)
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        # Le plus gros corps qu'une requete legitime envoie : le mot de passe,
        # ou un battement « je regarde ».
        BODY_CAP = 8192

        def _read_body(self) -> bytes | None:
            """Lit le corps annonce en entier, ou ferme la connexion apres la reponse.

            Un corps laisse dans la connexion etait relu comme la requete
            suivante : derriere le tunnel, qui garde ses connexions ouvertes
            et les partage entre visiteurs, un inconnu pouvait glisser une
            requete cachee (« /logout ») dans celle du proprietaire. Rend None
            quand le corps est trop gros ou illisible : la connexion ne sert
            alors plus a rien d'autre.
            """
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                return None
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.close_connection = True
                return None
            if length < 0 or length > self.BODY_CAP:
                self.close_connection = True
                return None
            try:
                body = self.rfile.read(length) if length else b""
            except OSError:
                self.close_connection = True
                return None
            if len(body) != length:
                self.close_connection = True
                return None
            return body

        def _no_body(self) -> None:
            """Une requete sans corps attendu (GET, HEAD) qui en porte un : on
            ne le lit pas, on ferme apres la reponse."""
            if (self.headers.get("Transfer-Encoding")
                    or (self.headers.get("Content-Length") or "0").strip() != "0"):
                self.close_connection = True

        def _gzip_ok(self) -> bool:
            for part in self.headers.get("Accept-Encoding", "").split(","):
                name, _, rest = part.strip().partition(";")
                if name.strip().lower() == "gzip":
                    return rest.replace(" ", "") not in ("q=0", "q=0.0", "q=0.00")
            return False

        def _blob(self, body: bytes, kind: str = JSON_KIND, tag: str = "",
                  packed: bytes | None = None, code=HTTPStatus.OK) -> None:
            """Envoie un texte : rien s'il est deja dans le navigateur (ETag),
            compresse sinon — le catalogue passe de sept mega-octets a deux."""
            extra = {"Vary": "Accept-Encoding"}
            if tag:
                extra["ETag"] = tag
                # Le navigateur garde la reponse, mais redemande a chaque fois
                # si elle vaut encore : un « 304 » ne pese rien.
                extra["Cache-Control"] = "private, no-cache"
                known = self.headers.get("If-None-Match", "")
                if known.strip() == "*" or tag in [
                        one.strip().removeprefix("W/") for one in known.split(",")]:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    for name, value in extra.items():
                        self.send_header(name, value)
                    self.end_headers()
                    return
            if len(body) >= GZIP_MIN and self._gzip_ok():
                body = packed if packed is not None else gzip.compress(
                    body, compresslevel=5, mtime=0)
                extra["Content-Encoding"] = "gzip"
            self._send(code, body, kind, extra)

        def _json(self, payload, code=HTTPStatus.OK, tag: str = "") -> None:
            self._blob(json.dumps(payload, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8"),
                       tag=tag, code=code)

        # -- routes ------------------------------------------------------
        def do_GET(self) -> None:          # noqa: N802
            self._no_body()
            parsed = urlparse(self.path)
            route = unquote(parsed.path)
            query = parse_qs(parsed.query)
            self._query = query
            if not VISITORS and route in VISITOR_ROUTES:
                return self._send(HTTPStatus.NOT_FOUND, "Rien ici.")

            if route == "/login":
                # Le mot de passe n'est plus qu'un secours : sans lui, il n'y a
                # que le lien, et la page le dit.
                if not self._has_password():
                    return self._send(HTTPStatus.SEE_OTHER, b"",
                                      extra={"Location": "/"})
                return self._send(HTTPStatus.OK, LOGIN_PAGE)
            if route.startswith(INVITE_PATH):
                return self._invited(route[len(INVITE_PATH):], query)
            if route == "/sw.js":
                # Le petit script de fond qu'exigent certains Chrome pour
                # installer la page comme une application. Il laisse tout
                # passer tel quel (rien n'est garde en memoire).
                return self._send(HTTPStatus.OK, SERVICE_WORKER,
                                  "application/javascript; charset=utf-8",
                                  extra={"Service-Worker-Allowed": "/",
                                         "Cache-Control": "no-cache"})
            if route == "/manifest.webmanifest":
                # L'icone de l'ecran d'accueil s'ouvre a « start_url ». Sur
                # iPhone, l'application posee la ne partage pas la memoire de
                # Safari : sans la cle dans son adresse, elle s'ouvrait sans
                # acces. La page la demande avec sa cle ; seule la bonne est
                # reprise (rien d'autre ne s'y ecrit).
                card = dict(MANIFEST)
                given = (query.get("cle") or [""])[0]
                if given and invite_ok(given, server.invite):
                    card["start_url"] = "/#cle=" + quote(given)
                    # L'appareil aussi : l'icone retrouve son profil.
                    me = profils.valid_me((query.get("moi") or [""])[0])
                    if me:
                        card["start_url"] += "&moi=" + me
                return self._send(HTTPStatus.OK, json.dumps(card),
                                  "application/manifest+json; charset=utf-8")
            if route in BRAND_ROUTES:
                return self._send(HTTPStatus.OK, BRAND_ROUTES[route], "image/png",
                                  {"Cache-Control": "public, max-age=604800"})
            if route in ICON_ROUTES:
                image = server.icons.get(ICON_ROUTES[route], b"")
                if not image:
                    return self._send(HTTPStatus.NOT_FOUND, b"", "image/png")
                return self._send(HTTPStatus.OK, image, "image/png",
                                  {"Cache-Control": "public, max-age=604800"})
            if route == "/":
                # La page seule ne contient rien : ce qu'elle montre passe par
                # /api, qui demande la cle. Elle sait dire « lien invalide ».
                return self._send(HTTPStatus.OK, APP_PAGE)
            if self._allowed(query):
                server.seen(self._label(), self._who())
            else:
                if route.startswith("/thumb/"):
                    return self._send(HTTPStatus.UNAUTHORIZED, b"", "image/jpeg")
                return self._json({"error": "lien requis",
                                   "password": self._has_password()},
                                  HTTPStatus.UNAUTHORIZED)

            if route == "/api/install":
                # L'adresse https seulement si elle repond : la page y envoyait
                # le telephone pour poser l'icone, et s'il n'y avait rien au
                # bout (Funnel coupe), on tournait en rond.
                return self._json({"secure": server.secure if server.secure_works() else "",
                                   "declared": server.secure})
            if route == "/api/liens":
                # Ou en sont les liens de la personne.
                jobs = server.downloads.mine(self._labels()) if server.downloads else []
                return self._json({"jobs": jobs, "auto": server.downloads is not None})
            if route == "/api/profil":
                return self._profile()
            if route == "/api/sondages":
                return self._surveys()
            if route == "/api/missions":
                return self._missions()
            if route == "/api/pourvous":
                # Les videos des preferences choisies a l'accueil.
                profile = profils.find(server.profiles_path, self._me(), self._label())
                likes = list((profile or {}).get("likes") or [])
                return self._json({"likes": likes,
                                   "videos": server.library.for_likes(likes)})
            if route == "/api/tag":
                # Une preference epinglee : toutes ses videos.
                like = query.get("like", [""])[0]
                if like not in profils.LIKE_TERMS:
                    return self._json({"videos": []})
                return self._json({"videos": server.library.search(
                    profils.like_query(like))})
            if route == "/api/photos":
                # Ce serveur montre-t-il des photos ? La page n'offre le mode photo que si oui.
                return self._json({"photos": server.photos is not None})
            if route == "/api/folders":
                return self._folders(query)
            if route == "/api/folder":
                return self._folder(query.get("id", [""])[0])
            if route == "/api/search":
                text = query.get("q", [""])[0]
                # Les mots ajoutes par la traduction : la page les dit.
                from .traduction import translations
                also = list(dict.fromkeys(
                    word for group in parse(text, translate=False)[0]
                    for term in group for word in translations(term)))
                lib = self._lib(query)
                return self._json({"videos": lib.search(text),
                                   "folders": lib.search_folders(text),
                                   "also": also})
            if route == "/api/videos":
                try:
                    start = max(0, int(query.get("start", ["0"])[0] or 0))
                    count = int(query.get("count", [str(PAGE)])[0] or PAGE)
                except ValueError:
                    start, count = 0, PAGE
                version, total, page = self._lib(query).videos_page(
                    start, max(0, min(count, PAGE_MAX)), query.get("tri", [""])[0])
                return self._json({"videos": page, "total": total,
                                   "version": version})
            if route == "/api/favorites":
                # Les favoris de la personne, quel que soit son navigateur :
                # l'icone d'un iPhone ne se presente pas comme Safari.
                marks, seen = [], set()
                for one in self._labels():
                    for mark in JOURNAL.favorites(one):
                        if mark not in seen:
                            seen.add(mark)
                            marks.append(mark)
                found = [server.library.video_entry(m) for m in marks]
                return self._json({"videos": [v for v in found if v]})
            if route == "/api/video":
                # Une seule video, celle d'un lien partage.
                found = self._lib(query).video_entry(query.get("id", [""])[0])
                if found is None:
                    return self._json({"error": "introuvable"}, HTTPStatus.NOT_FOUND)
                return self._json({"video": found})
            if route == "/api/random":
                try:
                    count = int(query.get("n", ["1"])[0] or 1)
                except ValueError:
                    count = 1
                shape = query.get("forme", [""])[0]
                return self._json({"videos": self._lib(query).random(
                    count, shape if shape in ("vertical", "horizontal") else "",
                    query.get("dossier", [""])[0])})
            if route.startswith("/thumb/"):
                return self._thumb(route[len("/thumb/"):],
                                   query.get("l", [""])[0] == "1")
            if route.startswith("/video/"):
                return self._video(route[len("/video/"):])
            if route == "/logout":
                server.guard.close(self._token())
                return self._send(HTTPStatus.SEE_OTHER, b"", extra={
                    "Location": "/",
                    "Set-Cookie": "prisme=; Path=/; Max-Age=0; HttpOnly",
                })
            return self._send(HTTPStatus.NOT_FOUND, "Rien ici.")

        def do_HEAD(self) -> None:         # noqa: N802
            self.do_GET()

        def do_POST(self) -> None:         # noqa: N802
            if not VISITORS and urlparse(self.path).path in VISITOR_ROUTES:
                # Le corps n'est pas lu : la connexion se ferme avec la reponse.
                self.close_connection = True
                return self._send(HTTPStatus.NOT_FOUND, "Rien ici.")
            if urlparse(self.path).path == "/api/mission/morceau":
                # Un morceau de video : plus gros que tout le reste, lu a part.
                return self._mission_chunk()
            # Le corps d'abord, quelle que soit l'issue : un refus qui ne le
            # lisait pas le laissait dans la connexion (voir _read_body).
            body = self._read_body()
            if body is None:
                return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Trop long.")
            route = urlparse(self.path).path
            if route == "/api/watching":
                return self._watching(body)
            if route == "/api/favorite":
                return self._favorite(body)
            if route == "/api/demande":
                return self._demande(body)
            if route == "/api/profil":
                if not VISITORS:
                    return self._send(HTTPStatus.NOT_FOUND, "Rien ici.")
                return self._save_profile(body)
            if route == "/api/pin":
                return self._pin(body)
            if route == "/api/ici":
                return self._here(body)
            if route == "/api/sondage":
                return self._vote(body)
            if route == "/api/mission":
                return self._mission_start(body)
            if route != "/login":
                return self._send(HTTPStatus.NOT_FOUND, "Rien ici.")
            who = self._who()
            seat = bucket(who)
            left = server.guard.admit(seat)
            if left:
                return self._json(
                    {"error": f"Trop d'essais. Réessayez dans {int(left) + 1} s."},
                    HTTPStatus.TOO_MANY_REQUESTS)
            verdict = None
            try:
                raw = body.decode("utf-8", "replace")
                given = parse_qs(raw).get("password", [""])[0]
                # Un temps de reponse constant, et jamais instantane : c'est ce
                # qui decourage les essais en rafale.
                time.sleep(0.4)
                if not server.guard.checking.acquire(timeout=CHECK_WAIT):
                    return self._json(
                        {"error": "Trop de monde à la porte. Réessayez dans "
                                  "un instant."},
                        HTTPStatus.SERVICE_UNAVAILABLE)
                try:
                    verdict = password_ok(given, server.salt, server.digest)
                finally:
                    server.guard.checking.release()
            finally:
                server.guard.settle(seat, verdict)
            if not verdict:
                JOURNAL.entered(who, self._agent(), "refus", label=self._known_label())
                return self._json({"error": "Mot de passe refusé."},
                                  HTTPStatus.UNAUTHORIZED)
            label = JOURNAL.entered(who, self._agent(), label=self._known_label())
            return self._enter(label)

        def _enter(self, label: str, where: str = "/") -> None:
            """Ouvre une session et mene a la bibliotheque."""
            token = server.guard.open(label)
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            return self._send(
                HTTPStatus.SEE_OTHER, b"", extra={
                    "Location": where,
                    "Set-Cookie": (f"prisme={token}; Path=/; HttpOnly; "
                                   f"SameSite=Lax; Max-Age={SESSION_HOURS * 3600}"
                                   + secure),
                })

        def _invited(self, given: str, query: dict | None = None) -> None:
            """Le lien d'invitation : la bonne cle ouvre une session, sans mot
            de passe. Les essais sont comptes comme ceux du mot de passe.

            `?installer=1&moi=…` : la page s'est rouverte dans Chrome pour
            poser l'icone (voir `escapeUrl`) ; elle y reprend la question, et
            son profil."""
            who = self._who()
            seat = bucket(who)
            left = server.guard.admit(seat)
            if left:
                return self._send(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    f"Trop d'essais. Réessayez dans {int(left) + 1} s.",
                    "text/plain; charset=utf-8")
            verdict = invite_ok(given.strip("/"), server.invite)
            server.guard.settle(seat, verdict)
            if not verdict:
                JOURNAL.entered(who, self._agent(), "refus", label=self._known_label())
                # Un lien perime : on propose le mot de passe, sans rien dire
                # de plus de la cle.
                return self._send(HTTPStatus.SEE_OTHER, b"",
                                  extra={"Location": "/login"})
            label = JOURNAL.entered(who, self._agent(), "lien", label=self._known_label())
            where = "/#cle=" + quote(server.invite)
            me = profils.valid_me(((query or {}).get("moi") or [""])[0])
            if me:
                where += "&moi=" + me
            if (query or {}).get("installer"):
                where += "&installer=1"
            # Le lien partage par un ami : la page retient son code.
            code = profils.valid_code(((query or {}).get("parrain") or [""])[0])
            if code:
                where += "&parrain=" + code
            # Le lien d'une video partagee : la page s'ouvre dessus.
            shared = ((query or {}).get("video") or [""])[0]
            if re.fullmatch(r"[0-9a-f]{16}", shared):
                where += "&video=" + shared
            # La tablette : la page de la tele, au doigt (« tv=0 » l'oublie).
            tv = ((query or {}).get("tv") or [""])[0]
            if tv in ("0", "1"):
                where += "&tv=" + tv
            return self._enter(label, where)

        def _watching(self, body: bytes = b"") -> None:
            """Le navigateur dit ce qu'il regarde, et depuis combien de temps.

            Sans ce battement, on saurait seulement qu'une video a ete
            ouverte — pas si elle a ete vue trois secondes ou une heure.
            """
            if not self._allowed():
                return self._json({"error": "lien requis"},
                                  HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                return self._json({"ok": False}, HTTPStatus.BAD_REQUEST)
            if not isinstance(told, dict):
                return self._json({"ok": False}, HTTPStatus.BAD_REQUEST)
            mark = str(told.get("id", ""))
            path = server.library.videos.get(mark)
            if path is None:
                return self._json({"ok": False}, HTTPStatus.NOT_FOUND)
            label = self._label()
            JOURNAL.watched(self._who(), label, mark, path.name,
                            told.get("seconds", 0))
            try:
                at = float(told.get("at", 0) or 0)
            except (TypeError, ValueError):
                at = 0.0
            if not VISITORS:
                return self._json({"ok": True})
            server.watching(label, mark, path.name, at, bool(told.get("playing")))
            me = self._me()
            if me:
                book = server.profiles_path
                profils.attach(book, me, label)
                profils.reward(book, server.requests_path, me, label, self._seen)
            self._json({"ok": True})

        def _demande(self, body: bytes) -> None:
            """Une demande du telephone : un titre, un style de video."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                return self._json({"ok": False, "error": "Demande illisible."},
                                  HTTPStatus.BAD_REQUEST)
            if not isinstance(told, dict):
                return self._json({"ok": False, "error": "Demande illisible."},
                                  HTTPStatus.BAD_REQUEST)
            from . import demandes
            label = self._label()
            # Le prenom, s'il a ete donne : Prisme dit qui demande.
            profile = profils.find(server.profiles_path, self._me(), label)
            who = f"{profile['name']} · {label}" if profile and profile.get("name") else label
            kind, text = str(told.get("kind", "")), str(told.get("text", ""))
            if not VISITORS and (kind != "lien" or server.downloads is None):
                # Personne ne lirait la demande : on le dit tout de suite.
                return self._json({"ok": False, "error":
                                   "Le téléchargement des liens n'est pas disponible."},
                                  HTTPStatus.BAD_REQUEST)
            auto = False
            if kind == "lien" and server.downloads is not None:
                # Le serveur telecharge lui-meme ; la video ira dans les
                # favoris de la personne (`liens.py`).
                from .liens import first_url
                started = server.downloads.submit(first_url(text), label, who)
                if not started.get("ok"):
                    return self._json(started, HTTPStatus.BAD_REQUEST)
                auto = True
                if started.get("already"):
                    return self._json({"ok": True, "auto": True, "already": True})
                text = f"{text} (téléchargement automatique)"
            done = demandes.append(server.requests_path, who, kind, text)
            done["auto"] = auto
            self._json(done, HTTPStatus.OK if done.get("ok") or auto else HTTPStatus.BAD_REQUEST)

        def _me(self) -> str:
            """L'identifiant que la page s'est donne (`profils.py`) : dans
            l'en-tete, ou dans l'adresse d'une image, d'une video."""
            given = self.headers.get("X-Prisme-Moi", "")
            if not given:
                given = (getattr(self, "_query", {}).get("moi") or [""])[0]
            if not given:
                # Le cookie que la page pose : il suit aussi ce que le
                # navigateur demande seul (la video, le lien d'entree). Sans
                # lui, ces demandes portaient le nom du navigateur, qui change
                # a chaque mise a jour de Chrome : une meme personne avait dix
                # noms dans « Connexions ».
                for part in (self.headers.get("Cookie", "") or "").split(";"):
                    name, _eq, value = part.strip().partition("=")
                    if name == "prisme_moi":
                        given = value
                        break
            return profils.valid_me(given)

        def _known_label(self) -> str:
            """Le nom de la personne si la page s'est deja presentee ; sinon
            rien (le journal prend alors celui du navigateur)."""
            return self._label() if self._me() else ""

        def _seen(self, labels: list) -> int:
            """Les videos vues, et ce que valent les sondages finis."""
            from . import sondages
            return (JOURNAL.seen_count(labels, profils.MIN_SECONDS)
                    + sondages.bonus(server.survey_paths[1], self._me()))

        def _surveys(self) -> None:
            """Les sondages qui attendent cette personne, leurs videos, et ce
            qu'elle y a deja repondu (elle reprend la ou elle en etait)."""
            from . import sondages
            surveys_path, answers_path = server.survey_paths
            shelf = server.library
            found = []
            for entry in sondages.offer(surveys_path, answers_path, self._me(),
                                        shelf.videos):
                survey = entry["survey"]
                items = []
                for item in entry["items"]:
                    if survey["kind"] in sondages.TEXT_KINDS:
                        told = {"id": item["id"], "text": item["text"],
                                "detail": item["detail"]}
                        if item.get("options"):
                            told["options"] = item["options"]
                        if item.get("when"):
                            told["when"] = item["when"]
                        if item.get("precise"):
                            told["precise"] = item["precise"]
                        items.append(told)
                    elif survey["kind"] == "notes":
                        one = shelf.video_entry(item["mark"])
                        if one:
                            items.append({"id": item["id"], "v": one})
                    else:
                        first = shelf.video_entry(item["a"]["mark"])
                        second = shelf.video_entry(item["b"]["mark"])
                        if first and second:
                            items.append({"id": item["id"], "a": first, "b": second})
                if items:
                    found.append({"id": survey["id"], "kind": survey["kind"],
                                  "title": survey["title"], "message": survey["message"],
                                  "source": survey["source"],
                                  "reward": survey["reward"], "items": items,
                                  "options": survey["options"], "ends": survey["ends"],
                                  "answers": entry["answers"]})
            self._json({"surveys": found})

        def _missions(self) -> None:
            """Les missions proposees a cette personne, et ses envois."""
            from . import missions
            book, sends_path, _folder = server.mission_paths
            profile = profils.find(server.profiles_path, self._me(), self._label())
            self._json({"missions": missions.offers(book, sends_path, self._me()),
                        "email": (profile or {}).get("email", ""),
                        "chunk": missions.CHUNK})

        def _mission_start(self, body: bytes) -> None:
            """Un envoi de video commence : la mission, la taille, le nom."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                told = None
            if not isinstance(told, dict):
                return self._json({"ok": False, "error": "Demande illisible."},
                                  HTTPStatus.BAD_REQUEST)
            from . import missions
            label, me = self._label(), self._me()
            profile = profils.find(server.profiles_path, me, label) or {}
            book, sends_path, folder = server.mission_paths
            done = missions.start(book, sends_path, folder, me, label,
                                  profile.get("name", ""), profile.get("email", ""), told)
            self._json(done, HTTPStatus.OK if done.get("ok") else HTTPStatus.BAD_REQUEST)

        def _mission_chunk(self) -> None:
            """Un morceau d'une video de mission (`missions.put`). Le corps
            n'est lu qu'une fois l'acces et sa taille verifies ; sinon la
            connexion se ferme sans le lire."""
            from . import missions
            self._query = parse_qs(urlparse(self.path).query)
            if not self._allowed():
                self.close_connection = True
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                offset = int((self._query.get("debut") or ["-1"])[0])
            except ValueError:
                length, offset = -1, -1
            if (self.headers.get("Transfer-Encoding") or length <= 0
                    or length > missions.CHUNK_MAX or offset < 0):
                self.close_connection = True
                return self._json({"ok": False, "error": "Morceau refusé."},
                                  HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            try:
                data = self.rfile.read(length)
            except OSError:
                self.close_connection = True
                return
            if len(data) != length:
                self.close_connection = True
                return self._json({"ok": False, "error": "Morceau incomplet."},
                                  HTTPStatus.BAD_REQUEST)
            _book, sends_path, folder = server.mission_paths
            send_id = (self._query.get("id") or [""])[0]
            done = missions.put(sends_path, folder, self._me(), send_id, offset, data)
            if done.get("done") and not done.get("already"):
                self._mission_arrived(send_id)
            self._json(done, HTTPStatus.OK if done.get("ok") or done.get("retry")
                       else HTTPStatus.BAD_REQUEST)

        def _mission_arrived(self, send_id: str) -> None:
            """Une video complete : Prisme la voit dans « Demandes reçues »."""
            from . import demandes, missions
            book, sends_path, _folder = server.mission_paths
            send = missions.sends(sends_path).get(send_id) or {}
            mission = missions.load(book)["missions"].get(send.get("mission", ""), {})
            size = send.get("size", 0) / (1024 * 1024)
            demandes.append(server.requests_path, send.get("label", ""), "mission",
                            f"{send.get('name') or 'Un visiteur'} a envoyé sa vidéo pour la "
                            f"mission « {mission.get('title', '?')} » ({size:.0f} Mo)",
                            system=True)

        def _vote(self, body: bytes) -> None:
            """Une reponse a un sondage : une note, ou A / B."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                told = None
            if not isinstance(told, dict):
                return self._json({"ok": False, "error": "Réponse illisible."},
                                  HTTPStatus.BAD_REQUEST)
            from . import sondages
            label, me = self._label(), self._me()
            profile = profils.find(server.profiles_path, me, label)
            surveys_path, answers_path = server.survey_paths
            done = sondages.vote(surveys_path, answers_path, me, label,
                                 (profile or {}).get("name", ""), told,
                                 server.library.videos)
            if done.get("done"):
                labels = profils.labels_of(profile, label)
                done["seen"] = self._seen(labels)
                done["goal"] = profils.GOAL
                # Le sondage peut faire franchir l'objectif du bon d'achat :
                # verifie tout de suite, sans attendre la minute.
                profils.forget_check(me)
                profils.reward(server.profiles_path, server.requests_path, me, label,
                               self._seen)
            self._json(done, HTTPStatus.OK if done.get("ok") else HTTPStatus.BAD_REQUEST)

        def _profile(self) -> None:
            """Qui est cet appareil, et ou il en est du bon d'achat."""
            label = self._label()
            if not VISITORS:
                # Seulement : le code du proprietaire est-il demande ?
                return self._json({"profile": {
                    "pin": profils.owner_pin_set(server.profiles_path)}})
            if getattr(self, "_query", {}).get("ouverture"):
                # La page vient de s'ouvrir : une connexion, au nom de la
                # personne (le lien, lui, n'a que le nom du navigateur).
                JOURNAL.entered(self._who(), self._agent(), "page", label=label)
            # Un navigateur de plus pour la meme personne (l'icone de l'ecran
            # d'accueil, un Chrome mis a jour) : ses favoris la suivent.
            profils.attach(server.profiles_path, self._me(), label)
            profile = profils.find(server.profiles_path, self._me(), label)
            self._json({"profile": profils.public(profile),
                        "seen": self._seen(profils.labels_of(profile, label)),
                        "goal": profils.GOAL, "minimum": profils.MIN_SECONDS,
                        "prize": profils.PRIZE, "friendGoal": profils.FRIEND_GOAL,
                        "friendPrize": profils.FRIEND_PRIZE,
                        "sponsor": profils.sponsorship(server.profiles_path, self._me())
                        if profile else {},
                        "kept": server.profiles_path is not None})

        def _save_profile(self, body: bytes) -> None:
            """Les reponses du premier accueil : prenom, email, preferences."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                told = None
            if not isinstance(told, dict):
                return self._json({"ok": False, "error": "Réponse illisible."},
                                  HTTPStatus.BAD_REQUEST)
            label = self._label()
            done = profils.save(server.profiles_path, server.requests_path,
                                self._me(), label, told)
            if done.get("ok"):
                done["seen"] = self._seen(profils.labels_of(
                    profils.find(server.profiles_path, self._me(), label), label))
                done["goal"] = profils.GOAL
                done["sponsor"] = profils.sponsorship(server.profiles_path, self._me())
            self._json(done, HTTPStatus.OK if done.get("ok") else HTTPStatus.BAD_REQUEST)

        def _favorite(self, body: bytes) -> None:
            """Un favori de plus, ou de moins, pour cet appareil."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                return self._json({"ok": False}, HTTPStatus.BAD_REQUEST)
            mark = str(told.get("id", "")) if isinstance(told, dict) else ""
            path = server.library.videos.get(mark)
            if path is None:
                return self._json({"ok": False}, HTTPStatus.NOT_FOUND)
            on = bool(told.get("on"))
            if on:
                JOURNAL.set_favorite(self._label(), mark, path.name, True)
            else:
                # Retire partout ou la personne l'avait mise.
                for one in self._labels():
                    JOURNAL.set_favorite(one, mark, path.name, False)
            self._json({"ok": True, "on": on})

        def _here(self, body: bytes) -> None:
            """La page est ouverte : un signe toutes les vingt secondes, pour
            que le visiteur reste compte « en ligne » tant qu'il parcourt, et
            ou il en est (un dossier, une recherche)."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace") or "{}")
            except (ValueError, OSError):
                told = {}
            label = self._label()
            view = str((told or {}).get("view") or "")[:120] if isinstance(told, dict) else ""
            server.seen(label, self._who())
            server.set_view(label, view)
            # Les sondages qui l'attendent : un sondage envoye pendant qu'elle
            # parcourt s'annonce sans attendre la prochaine ouverture.
            from . import sondages
            surveys_path, answers_path = server.survey_paths
            self._json({"ok": True, "sondages": sondages.pending(
                surveys_path, answers_path, self._me(), server.library.videos)})

        def _labels(self) -> list:
            """Les noms d'appareil de la personne : ceux de son profil, et
            celui d'ou elle demande."""
            label = self._label()
            return profils.labels_of(
                profils.find(server.profiles_path, self._me(), label), label)

        def _pin(self, body: bytes) -> None:
            """Le code de verrouillage du visiteur (`profils.pin_action`)."""
            if not self._allowed():
                return self._json({"error": "lien requis"}, HTTPStatus.UNAUTHORIZED)
            try:
                told = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, OSError):
                told = None
            if not isinstance(told, dict):
                return self._json({"ok": False, "error": "Demande illisible."},
                                  HTTPStatus.BAD_REQUEST)
            if not VISITORS:
                # Le code se pose au PC ; le telephone ne fait que le taper.
                if told.get("action") != "check":
                    return self._json({"ok": False, "error": "Le code se règle dans Prisme, sur le PC."},
                                      HTTPStatus.BAD_REQUEST)
                return self._json(profils.owner_pin_check(server.profiles_path,
                                                          str(told.get("pin") or "")))
            done = profils.pin_action(server.profiles_path, self._me(), self._label(), told)
            self._json(done)

        # -- contenus ----------------------------------------------------
        def _lib(self, query=None):
            """La bibliotheque de ce que la page regarde : les photos si elle les
            demande (`kind=photo`) et que ce serveur en a, sinon les videos."""
            if query is None:
                query = parse_qs(urlparse(self.path).query)
            if query.get("kind", [""])[0] == "photo" and server.photos is not None:
                return server.photos
            return server.library

        def _folders(self, query: dict) -> None:
            """Le catalogue des dossiers : par pages, ou d'un bloc sans `start`.

            La page distante demande la suite au fil du defilement ; le bloc
            entier reste pour qui ne pagine pas, fait une fois par catalogue.
            """
            shelf = self._lib(query)
            asked = query.get("start", [""])[0]
            if not asked:
                version, body, packed = shelf.whole()
                return self._blob(body, tag=f'"{version}"', packed=packed)
            try:
                start = max(0, int(asked))
                count = int(query.get("count", [str(PAGE)])[0] or PAGE)
            except ValueError:
                return self._json({"error": "page inconnue"},
                                  HTTPStatus.BAD_REQUEST)
            count = max(0, min(count, PAGE_MAX))
            version, total, page = shelf.folders_page(
                start, count, query.get("rayon", [""])[0] or None)
            self._json({"folders": page, "total": total, "version": version},
                       tag=f'"{version}.{start}.{count}"')

        def _folder(self, mark: str) -> None:
            lib = self._lib()
            inside = lib.by_folder.get(mark)
            if inside is None:
                return self._json({"error": "dossier inconnu"},
                                  HTTPStatus.NOT_FOUND)
            found = [lib.video_entry(one) for one in inside]
            self._json({"videos": [entry for entry in found if entry]})

        def _thumb(self, mark: str, large: bool = False) -> None:
            lib = self._lib()
            path = lib.videos.get(mark)
            if path is None:
                return self._send(HTTPStatus.NOT_FOUND, b"", "image/jpeg")
            image = lib.large_thumb(path, mark) if large else None
            waiting = large and image is None
            if image is None:
                image = lib.thumb_file(path, mark)
            if not image.exists():
                # Pas encore fabriquee : le navigateur affichera son cadre.
                return self._send(HTTPStatus.NOT_FOUND, b"", "image/jpeg")
            try:
                body = image.read_bytes()
            except OSError:
                return self._send(HTTPStatus.NOT_FOUND, b"", "image/jpeg")
            # La petite en attendant la large : a redemander bientot.
            self._send(HTTPStatus.OK, body, "image/jpeg",
                       {"Cache-Control": "private, max-age=" + ("30" if waiting else "86400")})

        def _video(self, mark: str) -> None:
            """Sert la vidéo en morceaux, pour qu'on puisse y sauter.

            Sans les « Range », un téléphone télécharge le fichier entier
            avant la première image, et déplacer le curseur recommence tout.
            """
            path = self._lib().videos.get(mark)
            if path is None:
                return self._send(HTTPStatus.NOT_FOUND, "Vidéo introuvable.")
            try:
                # Un seul appel au NAS par saut : le stat dit a la fois que le
                # fichier existe et combien il pese.
                total = path.stat().st_size
            except OSError:
                return self._send(HTTPStatus.NOT_FOUND, "Vidéo introuvable.")
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"

            span = byte_range(self.headers.get("Range", ""), total)
            if span == ():
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{total}")
                self.send_header("Content-Length", "0")
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                return
            first, last = span if span else (0, total - 1)
            length = max(0, last - first + 1)
            self.send_response(HTTPStatus.PARTIAL_CONTENT if span
                               else HTTPStatus.OK)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            if span:
                self.send_header("Content-Range", f"bytes {first}-{last}/{total}")
            self.end_headers()
            if self.command == "HEAD" or not length:
                return
            try:
                with open(path, "rb") as source:
                    source.seek(first)
                    left = length
                    while left > 0:
                        block = source.read(min(CHUNK, left))
                        if not block:
                            break
                        self.wfile.write(block)
                        left -= len(block)
            except (OSError, ConnectionError):
                # Le navigateur a change d'avis, ou saute ailleurs : c'est
                # normal, et il ne faut pas en faire une erreur.
                pass

    return Handler


# ---------------------------------------------------------------------------
# Les pages, tenues ici : rien à installer à côté du programme
# ---------------------------------------------------------------------------
#
# Le style et les scripts sont des chaines a part, et non des f-strings : leur
# empreinte entre dans l'en-tete Content-Security-Policy, qui n'autorise
# qu'eux. Tout autre script — un nom de fichier piege, une extension — reste
# lettre morte.

STYLE = """
:root { color-scheme: dark; --bg: #0b0d10; --panel: #11151b; --line: #1f2630;
  --ink: #e9eef4; --dim: #8b94a1; --accent: #4f8bf0; }
* { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
[hidden] { display: none !important; }
html, body { margin: 0; background: var(--bg); color: var(--ink);
  font-family: -apple-system, "Segoe UI", Roboto, system-ui, sans-serif;
  font-size: 15px; }
header { position: sticky; top: 0; z-index: 5; background: rgba(14,17,22,.96);
  border-bottom: 1px solid var(--line); padding: 8px 12px 10px;
  display: flex; flex-direction: column; gap: 8px; }
.top { display: flex; align-items: center; gap: 8px; }
.brand { font-weight: 700; font-size: 17px; letter-spacing: .3px;
  background: none; border: 0; padding: 4px 2px; color: var(--ink); }
.wordmark { display: block; height: 15px; width: auto; }
.logo { display: block; width: 30px; height: 30px; border-radius: 8px; }
.qbox { position: relative; flex: 1; min-width: 0; }
.qbox #q { width: 100%; padding-right: 48px; }
#q::-webkit-search-cancel-button { -webkit-appearance: none; display: none; }
.qgo { position: absolute; right: 4px; top: 4px; bottom: 4px; width: 40px; padding: 0;
  display: flex; align-items: center; justify-content: center; border: 0;
  border-radius: 8px; background: #1d2a40; color: #dbe7ff; }
.qgo svg { width: 18px; height: 18px; }
/* Les preferences epinglees : une ligne qui defile, au-dessus de tout. */
.pins { display: flex; gap: 7px; overflow-x: auto; scrollbar-width: none;
  margin: 0 -12px 12px; padding: 0 12px; }
.pins[hidden] { display: none; }
.pins::-webkit-scrollbar { display: none; }
.pin { flex: none; display: inline-flex; align-items: center; gap: 6px;
  border-radius: 999px; padding: 6px 12px; font-size: 13px; background: #141a22;
  border: 1px solid #263040; color: #cfd7e1; }
.pin svg { width: 13px; height: 13px; color: #8fb4ff; }
.pin.on { background: #1d2a40; border-color: #4f8bf0; color: #fff; }
.pin.edit { color: #8b94a1; background: none; }
/* « Pour vous » : une rangee qu'on fait glisser, pas une grille de plus. */
#forYou[hidden] { display: none; }
.strip { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(150px, 42%);
  gap: 10px; overflow-x: auto; scroll-snap-type: x mandatory; scrollbar-width: none;
  margin: 0 -12px 16px; padding: 0 12px 4px; }
.strip::-webkit-scrollbar { display: none; }
.strip .card { scroll-snap-align: start; }
@media (min-width: 700px) { .strip { grid-auto-columns: 220px; } }
/* Peu de resultats : on invite a demander ce qui manque. */
.few { display: flex; gap: 12px; align-items: flex-start; background: #121a28;
  border: 1px solid #2a3d5e; border-radius: 14px; padding: 14px; margin: 4px 0 14px;
  color: #c9d4e3; font-size: 14px; line-height: 1.5; }
.few[hidden] { display: none; }
.few b { color: #fff; display: block; margin-bottom: 2px; }
.few a { color: #8fb4ff; font-weight: 600; text-decoration: underline; cursor: pointer; }
.few .perk-ic svg { fill: currentColor; width: 17px; height: 17px; }
.few .perk-ic.line svg { fill: none; }
/* Le verrou : plein ecran, un clavier a chiffres, rien d'autre. */
#lock { position: fixed; inset: 0; z-index: 60; display: flex; align-items: center;
  justify-content: center; background: radial-gradient(120% 80% at 50% 0%, #17233a 0%,
  #0b0d10 60%); }
#lock[hidden] { display: none; }
.lock-in { width: 100%; max-width: 340px; text-align: center;
  padding: 24px 20px calc(20px + env(safe-area-inset-bottom)); }
#lock.veil .lock-in > :not(.lockicon) { visibility: hidden; }
.lockicon { display: block; width: 64px; height: 64px; border-radius: 16px;
  margin: 0 auto 16px; }
#lock h2 { font-size: 20px; margin: 0 0 4px; }
#lock p { color: #aeb8c5; font-size: 14px; margin: 0 0 20px; }
.pindots { display: flex; gap: 18px; justify-content: center; margin: 0 0 10px; }
.pindots i { width: 14px; height: 14px; border-radius: 50%; border: 2px solid #4f8bf0;
  transition: background .1s; }
.pindots i.on { background: #4f8bf0; }
.pindots.shake { animation: shake .4s; }
@keyframes shake { 20%, 60% { transform: translateX(-9px); }
  40%, 80% { transform: translateX(9px); } }
#lockErr { text-align: center; margin: 0 0 8px; }
.pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px 18px;
  max-width: 280px; margin: 0 auto 12px; }
.pad button { justify-self: center; width: 72px; height: 72px; border-radius: 50%;
  padding: 0; font-size: 27px; font-weight: 500; background: #161c25;
  border: 1px solid #263040; color: #fff; }
.pad button:active { background: #24324a; }
.pad .k0 { grid-column: 2; }
.pad .del { background: none; border: 0; font-size: 22px; color: #aeb8c5; }
.row2 { display: flex; gap: 8px; }
.row2 .wide { flex: 1; }
.wide.soft { background: #252c36; color: #e9eef4; }
.lockbig { display: flex; width: 58px; height: 58px; border-radius: 16px;
  margin: 8px auto 14px; }
.lockbig svg { width: 28px; height: 28px; }
.wordmark.big { height: 26px; margin: 0 auto; }
.acts { margin-left: auto; display: flex; gap: 6px; }
input[type=search], input[type=password] { width: 100%; min-width: 0;
  background: #151a21; border: 1px solid #262e39; border-radius: 10px;
  padding: 11px 13px; color: var(--ink); font-size: 16px; }
button { background: #1a1f27; border: 1px solid #2b323d; border-radius: 10px;
  padding: 9px 13px; color: #cdd5df; font-size: 14px; cursor: pointer; }
button:active { background: #232a35; }
main { padding: 12px; }
.crumb { color: var(--dim); font-size: 13px; padding: 2px 2px 10px; }
.section { color: var(--dim); font-size: 12px; text-transform: uppercase;
  letter-spacing: .6px; padding: 6px 2px 8px; }
.grid { display: grid; gap: 10px; margin-bottom: 14px;
  grid-template-columns: repeat(auto-fill, minmax(155px, 1fr)); }
@media (max-width: 420px) { .grid { grid-template-columns: 1fr 1fr; gap: 8px; } }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
  overflow: hidden; cursor: pointer; }
.card:active { border-color: #3a4452; }
.frame { position: relative; background: #05070a; }
.shot { width: 100%; aspect-ratio: 16/9; object-fit: cover; background: #05070a;
  display: block; }
/* La vignette arrive en fondu (opacite seule : rien ne bouge autour). */
img.shot { opacity: 0; transition: opacity .25s ease-out; }
img.shot.in { opacity: 1; }
img.shot.now { transition: none; }
.badge { position: absolute; right: 6px; bottom: 6px; background: rgba(0,0,0,.75);
  color: #fff; font-size: 12px; font-weight: 600; padding: 2px 6px;
  border-radius: 6px; font-variant-numeric: tabular-nums; }
.label { padding: 7px 9px 2px; font-size: 13px; line-height: 1.35;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; word-break: break-word; }
.dim { color: var(--dim); font-size: 12px; }
.note { padding: 0 9px 8px; }
#more { height: 1px; }
/* D'un ecran a l'autre (dossiers, videos, rangees) : un fondu bref plutot
   qu'une coupe. L'opacite seule : rien ne se recalcule pendant. */
#folders:not([hidden]), #grid:not([hidden]), #tvRows:not([hidden]) {
  animation: vue .2s ease-out backwards; }
@keyframes vue { from { opacity: 0; } }
.empty { color: #6f7885; padding: 40px 12px; text-align: center; line-height: 1.5; }
#player { position: fixed; inset: 0; background: #000; display: none; z-index: 10; }
#stage { position: absolute; inset: 0; background: #000; overflow: hidden; }
#stage video { width: 100%; height: 100%; object-fit: contain; background: #000;
  display: block; }
#stage img#photo { width: 100%; height: 100%; object-fit: contain; background: #000;
  display: block; }
#stage.photo #mute, #stage.photo #seek, #stage.photo #now, #stage.photo #total,
#stage.photo #fav, #stage.photo #share { display: none; }
/* Une seule barre, fine, toujours la, posee sur le bas de l'image. */
#obot { position: absolute; left: 0; right: 0; bottom: 0; z-index: 2;
  display: flex; align-items: center; gap: 2px;
  padding: 0 4px env(safe-area-inset-bottom); background: rgba(0,0,0,.55);
  color: #fff; font-size: 11px; font-variant-numeric: tabular-nums; }
#obot span { flex: none; min-width: 30px; text-align: center; opacity: .9; }
.ic { background: none; border: 0; padding: 0; border-radius: 50%;
  width: 34px; height: 34px; display: inline-flex; align-items: center;
  justify-content: center; color: #fff; flex: none; }
.ic:active { background: rgba(255,255,255,.18); }
.ic svg { width: 20px; height: 20px; fill: currentColor; }
.ic:disabled { opacity: .3; }
.ic.on { color: #ffb347; }
#iStarOn { fill: #f5c542; }
/* Le plein ecran tourne a la main : un quart de tour, tout l'ecran. */
#stage.turned { position: fixed; inset: auto; top: 0; left: 0; z-index: 20;
  width: 100vh; height: 100vw; transform-origin: top left;
  transform: rotate(90deg) translateY(-100%); }
@supports (height: 100dvh) {
  #stage.turned { width: 100dvh; height: 100dvw; }
}
#seek { flex: 1; min-width: 0; height: 28px; margin: 0 2px; background: transparent;
  -webkit-appearance: none; appearance: none; touch-action: none; }
#seek::-webkit-slider-runnable-track { height: 3px; border-radius: 2px;
  background: rgba(255,255,255,.35); }
#seek::-webkit-slider-thumb { -webkit-appearance: none; width: 14px; height: 14px;
  margin-top: -5.5px; border-radius: 50%; background: #fff; border: 0; }
#seek::-moz-range-track { height: 3px; border-radius: 2px; background: rgba(255,255,255,.35); }
#seek::-moz-range-progress { height: 3px; border-radius: 2px; background: #fff; }
#seek::-moz-range-thumb { width: 14px; height: 14px; border-radius: 50%;
  background: #fff; border: 0; }
#flash { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  background: rgba(0,0,0,.6); color: #fff; font-size: 18px; font-weight: 700;
  padding: 10px 16px; border-radius: 30px; pointer-events: none; opacity: 0;
  transition: opacity .25s; z-index: 3; }
#flash.on { opacity: 1; }
#flash.left { left: 22%; }
#flash.right { left: 78%; }
body.watching { overflow: hidden; }
.tab.on { border-color: #4f8bf0; color: #fff; }
.acts button { padding: 8px 10px; font-size: 13px; }
form.login { max-width: 340px; margin: 18vh auto; padding: 0 16px;
  display: flex; flex-direction: column; gap: 12px; }
.err { color: #e26d76; font-size: 13px; min-height: 18px; }
h1 { font-size: 17px; margin: 0; }
#install { position: fixed; inset: 0; z-index: 40; background: rgba(0,0,0,.55);
  display: flex; align-items: flex-end; justify-content: center; }
#install[hidden] { display: none; }
#install .sheet { background: #161b22; color: #e9eef4; width: 100%; max-width: 460px;
  border-radius: 18px 18px 0 0; padding: 22px 20px calc(18px + env(safe-area-inset-bottom));
  box-shadow: 0 -8px 30px rgba(0,0,0,.5); text-align: center; }
#install .appicon { width: 64px; height: 64px; border-radius: 15px; }
#install h2 { font-size: 17px; margin: 12px 0 6px; }
#install p { font-size: 14px; line-height: 1.45; color: #b8c1cc; margin: 0 0 12px; }
#install p b { color: #fff; }
#install .never { display: flex; gap: 8px; align-items: center; justify-content: center;
  font-size: 13px; color: #8b94a1; margin-bottom: 14px; }
#install .row { display: flex; gap: 10px; }
#install .row button { flex: 1; padding: 12px; border-radius: 12px; font-size: 15px;
  font-weight: 600; border: 0; }
#install .go { background: #2f6fed; color: #fff; }
#install .quiet { background: #252c36; color: #e9eef4; }
.searchrow { display: flex; gap: 8px; align-items: stretch; }
.searchrow #q { flex: 1; min-width: 0; }
.searchrow .ask { display: inline-flex; align-items: center; gap: 6px; flex: none;
  padding: 0 12px; border-radius: 10px; background: #1d2a40; color: #dbe7ff;
  border: 1px solid #2f4f86; font-size: 14px; font-weight: 600; }
.searchrow .ask svg { width: 16px; height: 16px; fill: currentColor; }
@media (max-width: 360px) { .searchrow .ask span { display: none; } }
#ask { position: fixed; inset: 0; z-index: 41; background: rgba(0,0,0,.55);
  display: flex; align-items: flex-end; justify-content: center; }
#ask[hidden] { display: none; }
#ask .sheet { background: #161b22; color: #e9eef4; width: 100%; max-width: 520px;
  border-radius: 18px 18px 0 0; padding: 22px 20px calc(18px + env(safe-area-inset-bottom));
  box-shadow: 0 -8px 30px rgba(0,0,0,.5); }
#ask h2 { font-size: 18px; margin: 0 0 6px; }
#ask p { font-size: 14px; line-height: 1.45; color: #b8c1cc; margin: 0 0 14px; }
#ask .kinds { display: flex; gap: 8px; margin-bottom: 12px; }
#ask .kind { flex: 1; padding: 10px 6px; border-radius: 12px; font-size: 14px;
  background: #1f2630; color: #c9d1db; border: 1px solid #2c3541; }
#ask .kind.on { background: #1d2a40; color: #fff; border-color: #4f8bf0; font-weight: 600; }
#ask textarea { width: 100%; box-sizing: border-box; background: #0b0e12; color: #fff;
  border: 1px solid #364050; border-radius: 12px; padding: 12px; font: inherit;
  font-size: 15px; resize: none; }
#ask textarea:focus { outline: none; border-color: #4f8bf0; }
#ask .count { text-align: right; font-size: 12px; color: #8b94a1; margin: 4px 2px 12px; }
#ask .row { display: flex; gap: 10px; }
#ask .row button { flex: 1; padding: 13px; border-radius: 12px; font-size: 15px;
  font-weight: 600; border: 0; }
#ask .go { background: #2f6fed; color: #fff; }
#ask .go:disabled { background: #22324f; color: #8da0bf; }
#ask .quiet { background: #252c36; color: #e9eef4; }
#ask .told { min-height: 20px; margin-top: 10px; text-align: center; font-size: 14px; }
#ask .told.ok { color: #5fd38d; }
#ask .told.bad { color: #e26d76; }

/* Le premier accueil : plein ecran, une question a la fois. */
#hello { position: fixed; inset: 0; z-index: 45; background: radial-gradient(120% 80% at
  50% 0%, #17233a 0%, #0b0d10 60%); overflow-y: auto; -webkit-overflow-scrolling: touch; }
#hello[hidden] { display: none; }
.hello-in { max-width: 460px; min-height: 100%; margin: 0 auto; display: flex;
  flex-direction: column; padding: calc(18px + env(safe-area-inset-top)) 20px
  calc(16px + env(safe-area-inset-bottom)); }
.dots { display: flex; gap: 6px; justify-content: center; margin-bottom: 22px; }
.dots i { width: 7px; height: 7px; border-radius: 4px; background: #2a3442;
  transition: width .25s, background .25s; }
.dots i.on { width: 22px; background: #4f8bf0; }
.dots i.done { background: #35507d; }
#hello section { flex: 1; animation: rise .35s ease both; }
#hello section[hidden] { display: none; }
@keyframes rise { from { opacity: 0; transform: translateY(14px); }
  to { opacity: 1; transform: none; } }
#hello h2 { font-size: 24px; line-height: 1.2; margin: 6px 0 8px; letter-spacing: -.2px; }
#hello .lead { color: #aeb8c5; font-size: 15px; line-height: 1.5; margin: 0 0 22px; }
#hello .wordmark.big { margin: 4px 0 22px; height: 30px; }
.field { display: block; margin-bottom: 16px; }
.field span { display: block; font-size: 13px; color: #aeb8c5; margin: 0 0 7px 2px; }
.field em { font-style: normal; color: #6f7885; }
.field input { width: 100%; background: #10151c; border: 1px solid #2b3542;
  border-radius: 12px; padding: 14px; color: #fff; font-size: 17px; }
.field input:focus { outline: none; border-color: #4f8bf0;
  box-shadow: 0 0 0 3px rgba(79,139,240,.2); }
/* Le bon d'achat : une carte doree, sobre, avec un reflet qui passe. */
.perk { position: relative; display: flex; gap: 14px; align-items: center; overflow: hidden;
  padding: 14px 16px; border-radius: 16px; margin: -2px 0 8px;
  background: linear-gradient(140deg, rgba(232,190,104,.14), rgba(232,190,104,.03) 55%,
    rgba(255,255,255,.02));
  border: 1px solid rgba(232,190,104,.32);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.06), 0 10px 26px rgba(0,0,0,.28); }
.perk::after { content: ""; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(105deg, transparent 40%, rgba(255,236,190,.12) 50%,
    transparent 60%);
  transform: translateX(-100%); animation: sheen 5s ease-in-out 1s infinite; }
@keyframes sheen { 0% { transform: translateX(-100%); }
  35%, 100% { transform: translateX(100%); } }
.perk-ic { flex: none; width: 42px; height: 42px; border-radius: 12px; display: flex;
  align-items: center; justify-content: center; color: #2a1d05;
  background: linear-gradient(145deg, #f3d48a, #b8862f);
  box-shadow: 0 4px 14px rgba(200,150,60,.35), inset 0 1px 0 rgba(255,255,255,.4); }
.perk-ic svg { width: 22px; height: 22px; }
.perk-ic.sm { width: 36px; height: 36px; border-radius: 10px; }
.perk-ic.sm svg { width: 19px; height: 19px; }
.perk-ic.alt { background: linear-gradient(145deg, #9db8ff, #4a6fd6); color: #0b1530;
  box-shadow: 0 4px 14px rgba(74,111,214,.35), inset 0 1px 0 rgba(255,255,255,.4); }
.perk b { display: block; color: #f6e3b4; font-size: 15px; letter-spacing: .1px; }
.perk small { display: block; color: #b7ab92; font-size: 13px; line-height: 1.4;
  margin-top: 2px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; padding-bottom: 8px; }
.chip { border-radius: 999px; padding: 9px 14px; font-size: 14px; background: #161c25;
  border: 1px solid #2b3542; color: #cfd7e1; transition: transform .12s, background .15s; }
.chip:active { transform: scale(.95); }
.chip.on { background: linear-gradient(135deg, #3a6fe0, #8a4fe8); border-color: transparent;
  color: #fff; font-weight: 600; }
.picked { color: #8b94a1; font-size: 13px; margin: 0 0 12px 2px; }
.tips { display: flex; flex-direction: column; gap: 12px; margin-top: 4px; }
.tip { display: flex; gap: 13px; background: #121821; border: 1px solid #222b37;
  border-radius: 14px; padding: 14px; }
.tip .em { font-size: 24px; line-height: 1; flex: none; }
.tip b { display: block; color: #fff; font-size: 15px; margin-bottom: 4px; }
.tip p { margin: 0; color: #aeb8c5; font-size: 14px; line-height: 1.45; }
.demo { display: flex; justify-content: center; margin: 2px 0 20px; }
.demo .ask { display: inline-flex; align-items: center; gap: 8px; padding: 11px 18px;
  border-radius: 12px; background: #1d2a40; color: #dbe7ff; border: 1px solid #2f4f86;
  font-size: 16px; font-weight: 600; animation: glow 1.8s ease-in-out infinite; }
.demo .ask svg { width: 18px; height: 18px; fill: currentColor; }
@keyframes glow { 0%, 100% { box-shadow: 0 0 0 0 rgba(79,139,240,.55); }
  50% { box-shadow: 0 0 0 10px rgba(79,139,240,0); } }
.party { font-size: 54px; text-align: center; margin: 8px 0 4px;
  animation: pop .6s cubic-bezier(.2,1.6,.4,1) both; }
@keyframes pop { from { transform: scale(.3); opacity: 0; } to { transform: none; opacity: 1; } }
.center { text-align: center; }
.meter { height: 8px; border-radius: 4px; background: #1d2530; overflow: hidden; margin: 6px 0 4px; }
.meter i { display: block; height: 100%; width: 0; border-radius: 4px;
  background: linear-gradient(90deg, #f5c542, #f08a4f); transition: width .6s; }
.meterline { display: flex; justify-content: space-between; font-size: 12px; color: #8b94a1; }
.meterline .gold { color: #e8c068; font-weight: 600; }
.aside { color: #8b94a1; font-size: 13px; line-height: 1.5; text-align: center;
  margin: 14px 4px 0; }
.aside b { color: #cfd7e1; font-weight: 600; }
.card2 { background: #121821; border: 1px solid #222b37; border-radius: 14px; padding: 14px;
  margin-top: 14px; }
.card2 h3 { font-size: 15px; margin: 0 0 4px; }
.card2 p { color: #aeb8c5; font-size: 14px; line-height: 1.45; margin: 0 0 12px; }
.how { color: #d5dce5; font-size: 14px; line-height: 1.55; margin: 0 0 12px; }
.how b { color: #fff; }
.how ol { margin: 0; padding-left: 20px; }
.how li { margin-bottom: 4px; }
.share { display: inline-block; width: 16px; height: 16px; vertical-align: -3px;
  fill: #4f8bf0; }
a.btn, .wide { display: block; width: 100%; text-align: center; padding: 13px;
  border-radius: 12px; font-size: 15px; font-weight: 600; border: 0; text-decoration: none; }
a.btn { background: #252c36; color: #e9eef4; margin-top: 8px; }
.wide.go, .hello-nav .go { background: #2f6fed; color: #fff; }
.hello-nav { display: flex; gap: 10px; padding-top: 18px; }
.hello-nav button { flex: 1; padding: 15px; border-radius: 14px; font-size: 16px;
  font-weight: 600; border: 0; }
.hello-nav .quiet { flex: 0 0 auto; background: #1b222c; color: #cfd7e1; }
.hello-nav .go:disabled { background: #22324f; color: #8da0bf; }
/* Les recompenses : une ligne fine au-dessus des dossiers, rien de plus. */
.perkline { display: flex; width: 100%; align-items: center; gap: 9px; margin: -4px 0 6px;
  padding: 6px 2px; background: none; border: 0; border-radius: 0; color: #8b94a1;
  font-size: 12px; text-align: left; font-variant-numeric: tabular-nums; }
.perkline:active { background: none; opacity: .7; }
.perkline[hidden] { display: none; }
.perkline .gi { display: inline-flex; color: #d8b46a; flex: none; }
.perkline .gi svg { width: 14px; height: 14px; }
.perkline .thin { flex: 1; height: 2px; background: #1d2530; border-radius: 1px;
  overflow: hidden; }
.perkline .thin i { display: block; height: 100%; background: linear-gradient(90deg,
  #e8c068, #c98a3a); }
.perkline .go { color: #d8b46a; font-weight: 600; flex: none; }
#perks { position: fixed; inset: 0; z-index: 41; background: rgba(0,0,0,.55);
  display: flex; align-items: flex-end; justify-content: center; }
#perks[hidden] { display: none; }
#perks .sheet { background: #12161c; color: #e9eef4; width: 100%; max-width: 520px;
  border-radius: 18px 18px 0 0; padding: 22px 18px calc(16px + env(safe-area-inset-bottom));
  box-shadow: 0 -8px 30px rgba(0,0,0,.5); max-height: 92vh; overflow-y: auto; }
#perks h2 { font-size: 19px; margin: 0 0 14px; }
.reward { background: #171c24; border: 1px solid #252e3a; border-radius: 16px;
  padding: 14px; margin-bottom: 12px; }
.reward.gold { border-color: rgba(232,190,104,.30); background: linear-gradient(140deg,
  rgba(232,190,104,.10), rgba(23,28,36,1) 60%); }
.reward-head { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; }
.reward-head b { display: block; font-size: 15px; color: #fff; }
.reward-head small { display: block; color: #aeb8c5; font-size: 13px; line-height: 1.45;
  margin-top: 2px; }
.reward .meter { margin: 0; height: 6px; }
.reward .stats { display: flex; gap: 8px; margin: 0 0 12px; }
.reward .stats span { flex: 1; background: #10141a; border: 1px solid #222a35;
  border-radius: 12px; padding: 9px; text-align: center; color: #8b94a1; font-size: 12px; }
.reward .stats b { display: block; color: #fff; font-size: 18px; }
.textlink { background: none; border: 0; padding: 10px 0 0; color: #8fb4ff;
  font-size: 14px; font-weight: 600; }
.textlink:active { background: none; }
#perks .told { min-height: 18px; margin-top: 8px; text-align: center; font-size: 13px;
  color: #5fd38d; word-break: break-all; }
#perks .foot { display: flex; justify-content: space-between; padding: 2px 4px 0; }
/* Le doigt pointe le bouton « Demande », une seule fois. */
#coach { position: fixed; inset: 0; z-index: 46; }
#coach[hidden] { display: none; }
#coachRing { position: fixed; border-radius: 12px; pointer-events: auto;
  box-shadow: 0 0 0 9999px rgba(3,6,10,.78), 0 0 0 3px #4f8bf0;
  animation: ring 1.6s ease-in-out infinite; }
@keyframes ring { 50% { box-shadow: 0 0 0 9999px rgba(3,6,10,.78), 0 0 0 7px #4f8bf0; } }
#coachBubble { position: fixed; background: #fff; color: #10151c; border-radius: 14px;
  padding: 14px 16px; width: min(300px, calc(100vw - 32px)); font-size: 14px;
  line-height: 1.45; box-shadow: 0 10px 30px rgba(0,0,0,.4); }
#coachBubble::before { content: ""; position: absolute; top: -7px; width: 14px; height: 14px;
  background: #fff; transform: rotate(45deg); right: var(--tail, 40px); }
#coachBubble b { display: block; font-size: 15px; margin-bottom: 3px; }
#coachBubble button { margin-top: 10px; background: #2f6fed; color: #fff; border: 0;
  font-weight: 600; width: 100%; padding: 10px; }

/* Le volume : le haut-parleur reste seul ; appui long, survol ou molette
   font paraitre un curseur fin au-dessus de lui, qui s'efface tout seul. */
#vol { position: absolute; z-index: 70; width: 44px; height: 168px; padding: 12px 0 10px;
  bottom: calc(100% + 6px); top: auto; left: 0;
  display: flex; flex-direction: column; align-items: center; gap: 8px;
  background: rgba(16,20,27,.94); border: 1px solid #2a3442; border-radius: 22px;
  box-shadow: 0 10px 30px rgba(0,0,0,.5); touch-action: none; user-select: none;
  -webkit-user-select: none; opacity: 0; transform: translateY(6px) scale(.96);
  transition: opacity .15s, transform .15s; pointer-events: none; }
#vol.on { opacity: 1; transform: none; pointer-events: auto; }
#vol.below { bottom: auto; top: calc(100% + 6px); transform: translateY(-6px) scale(.96); }
#vol.below.on { transform: none; }
#vol .fill, #vol .knob { pointer-events: none; }
.snd.muted svg.on, .snd:not(.muted) svg.off { display: none; }
#vol .track { position: relative; flex: 1; width: 6px; border-radius: 3px;
  background: rgba(255,255,255,.18); cursor: pointer; }
#vol .track::before { content: ""; position: absolute; inset: -6px -16px; }
#vol .fill { position: absolute; left: 0; right: 0; bottom: 0; border-radius: 3px;
  background: linear-gradient(0deg, #4f8bf0, #8fb4ff); }
#vol .knob { position: absolute; left: 50%; width: 16px; height: 16px; margin: 0 0 -8px -8px;
  border-radius: 50%; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.5); }
#vol .pct { color: #dbe3ee; font-size: 11px; font-weight: 600;
  font-variant-numeric: tabular-nums; }
#vol.muted .fill { background: #4a5260; }

/* La notification d'un sondage : une carte qui descend du haut. */
#toast { position: fixed; z-index: 42; left: 50%; top: calc(10px + env(safe-area-inset-top));
  width: min(440px, calc(100vw - 20px)); transform: translate(-50%, -140%);
  display: flex; align-items: center; gap: 12px; padding: 12px 12px 12px 14px;
  border-radius: 16px; background: rgba(22,28,38,.97); border: 1px solid #2e4f86;
  box-shadow: 0 14px 40px rgba(0,0,0,.55), 0 0 0 1px rgba(79,139,240,.12);
  transition: transform .45s cubic-bezier(.2,1.2,.3,1); }
#toast.on { transform: translate(-50%, 0); }
#toast[hidden] { display: none; }
#toast .tico { flex: none; width: 40px; height: 40px; border-radius: 12px; display: flex;
  align-items: center; justify-content: center; color: #0b1530;
  background: linear-gradient(145deg, #9db8ff, #4a6fd6);
  box-shadow: 0 4px 14px rgba(74,111,214,.4); }
#toast .tico svg { width: 22px; height: 22px; }
#toast .tx { flex: 1; min-width: 0; }
#toast .tx b { display: block; color: #fff; font-size: 14px; line-height: 1.25; }
#toast .tx small { display: block; color: #aeb8c5; font-size: 12.5px; line-height: 1.35;
  margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#toast .go { flex: none; background: #2f6fed; color: #fff; border: 0; font-weight: 600;
  padding: 9px 13px; border-radius: 10px; font-size: 14px; }
#toast .x { flex: none; background: none; border: 0; color: #8b94a1; padding: 6px;
  font-size: 18px; line-height: 1; }

/* Le sondage qui attend, en une ligne sous les recompenses. */
.pollline { display: flex; width: 100%; align-items: center; gap: 10px; margin: 0 0 10px;
  padding: 10px 12px; border-radius: 12px; text-align: left; font-size: 13px;
  color: #dbe7ff; background: linear-gradient(120deg, rgba(79,139,240,.16),
  rgba(138,79,232,.10)); border: 1px solid rgba(79,139,240,.35); }
.pollline[hidden] { display: none; }
.pollline .pi { flex: none; display: inline-flex; color: #8fb4ff; }
.pollline .pi svg { width: 18px; height: 18px; }
.pollline .pt { flex: 1; min-width: 0; }
.pollline .pt b { display: block; color: #fff; font-size: 14px; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.pollline .pt small { color: #9fb0c8; font-size: 12px; }
.pollline .pg { flex: none; color: #8fb4ff; font-weight: 700; }

/* Le sondage : plein ecran, une question a la fois. */
#poll { position: fixed; inset: 0; z-index: 44; background: #07090c; display: flex;
  flex-direction: column; color: var(--ink); }
#poll[hidden] { display: none; }
#poll .pbar { position: relative; z-index: 3; flex: none; display: flex;
  align-items: center; gap: 6px;
  padding: calc(6px + env(safe-area-inset-top)) 8px 6px; background: #0e1116;
  border-bottom: 1px solid #1a2029; }
#poll .pbar .ic svg { width: 21px; height: 21px; }
#poll .pcount { font-size: 13px; color: #cfd7e1; font-weight: 600;
  font-variant-numeric: tabular-nums; white-space: nowrap; }
#poll .pprog { flex: 1; height: 4px; border-radius: 2px; background: #1d2530;
  overflow: hidden; margin: 0 6px; }
#poll .pprog i { display: block; height: 100%; width: 0; border-radius: 2px;
  background: linear-gradient(90deg, #4f8bf0, #8a4fe8); transition: width .35s; }
#poll section { flex: 1; min-height: 0; display: flex; flex-direction: column; }
#poll section[hidden] { display: none; }
.pintro { overflow-y: auto; padding: 22px 20px calc(18px + env(safe-area-inset-bottom));
  max-width: 520px; width: 100%; margin: 0 auto; animation: rise .35s ease both; }
.pkind { display: inline-flex; align-items: center; gap: 7px; font-size: 12px; font-weight: 700;
  letter-spacing: .5px; text-transform: uppercase; color: #8fb4ff; background: #142038;
  border: 1px solid #2a4170; border-radius: 999px; padding: 5px 11px; }
.pkind svg { width: 14px; height: 14px; }
.pintro h2 { font-size: 25px; line-height: 1.2; margin: 14px 0 10px; letter-spacing: -.2px; }
.pmsg { color: #cfd7e1; font-size: 15px; line-height: 1.5; margin: 0 0 16px;
  padding: 12px 14px; border-left: 3px solid #4f8bf0; background: #10151d;
  border-radius: 0 10px 10px 0; }
.ppick { display: flex; flex-direction: column; gap: 8px; margin: 0 0 18px; }
.ppick > small { color: #8b96a5; font-size: 13px; text-transform: uppercase; letter-spacing: .6px; }
.ppick button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; text-align: left;
  width: 100%; padding: 11px 14px; border-radius: 12px; background: #131922; color: #e6ebf1;
  border: 1px solid #242d3a; font-size: 15px; }
.ppick button small { color: #8b96a5; font-size: 12.5px; }
.ppick button.on { border-color: #2f6fed; background: rgba(47,111,237,.14); }
.pfacts { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 18px; }
.pfacts span { background: #131922; border: 1px solid #242d3a; border-radius: 999px;
  padding: 7px 12px; font-size: 13px; color: #cfd7e1; }
.pfacts span.gold { color: #f6e3b4; border-color: rgba(232,190,104,.4);
  background: rgba(232,190,104,.08); }
.phow { display: flex; flex-direction: column; gap: 10px; margin: 0 0 20px; }
.phow div { display: flex; gap: 12px; align-items: flex-start; color: #aeb8c5;
  font-size: 14px; line-height: 1.45; }
.phow b { flex: none; width: 26px; height: 26px; border-radius: 50%; background: #1d2a40;
  color: #dbe7ff; display: flex; align-items: center; justify-content: center;
  font-size: 13px; }
.pintro .row { display: flex; gap: 10px; }
.pintro .row button { flex: 1; padding: 14px; border-radius: 13px; font-size: 16px;
  font-weight: 600; border: 0; }
.pintro .go { background: #2f6fed; color: #fff; }
.pintro .quiet { flex: 0 0 auto !important; background: #1b222c; color: #cfd7e1; }
/* Une video, sa note. */
.pstage { position: relative; flex: 1; min-height: 0; background: #000; overflow: hidden; }
.pstage video { width: 100%; height: 100%; object-fit: contain; display: block;
  background: #000; }
.pseek { position: absolute; left: 0; right: 0; bottom: 0; z-index: 2; display: flex;
  align-items: center; gap: 6px; padding: 0 10px 2px; color: #fff; font-size: 11px;
  font-variant-numeric: tabular-nums; background: linear-gradient(0deg,
  rgba(0,0,0,.6), transparent); }
.pseek input { flex: 1; min-width: 0; height: 26px; background: transparent;
  -webkit-appearance: none; appearance: none; touch-action: none; }
.pseek input::-webkit-slider-runnable-track { height: 3px; border-radius: 2px;
  background: rgba(255,255,255,.35); }
.pseek input::-webkit-slider-thumb { -webkit-appearance: none; width: 13px; height: 13px;
  margin-top: -5px; border-radius: 50%; background: #fff; border: 0; }
.pseek input::-moz-range-track { height: 3px; border-radius: 2px;
  background: rgba(255,255,255,.35); }
.pseek input::-moz-range-thumb { width: 13px; height: 13px; border-radius: 50%;
  background: #fff; border: 0; }
.pname { position: absolute; left: 10px; top: 8px; right: 10px; z-index: 2; color: #fff;
  font-size: 12px; text-shadow: 0 1px 3px #000; opacity: .85; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; pointer-events: none; }
.pflash { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  background: rgba(0,0,0,.6); color: #fff; font-size: 18px; font-weight: 700;
  padding: 10px 16px; border-radius: 30px; pointer-events: none; opacity: 0;
  transition: opacity .25s; z-index: 3; }
.pflash.on { opacity: 1; }
.pask { flex: none; background: #0e1116; border-top: 1px solid #1a2029;
  padding: 12px 12px calc(12px + env(safe-area-inset-bottom)); }
.pq { display: flex; align-items: baseline; justify-content: space-between; gap: 8px;
  margin: 0 4px 10px; }
.pq b { font-size: 15px; color: #fff; }
.pq .back { background: none; border: 0; color: #8fb4ff; font-size: 13px; padding: 2px 0; }
.pq .back:disabled { color: #3a4452; }
.stars { display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px;
  max-width: 520px; margin: 0 auto; }
.stars button { position: relative; height: 56px; border-radius: 14px; padding: 0;
  font-size: 22px; font-weight: 800; color: #fff; border: 2px solid transparent;
  background: var(--c); box-shadow: inset 0 -3px 0 rgba(0,0,0,.25);
  transition: transform .12s, box-shadow .12s, filter .12s; }
.stars button:active { transform: scale(.94); }
.stars button.on { border-color: #fff; transform: translateY(-3px);
  box-shadow: 0 6px 18px rgba(0,0,0,.45), inset 0 -3px 0 rgba(0,0,0,.25); }
.stars.picked button:not(.on) { filter: saturate(.35) brightness(.7); }
.stars button[data-n="1"] { --c: #c4475a; }
.stars button[data-n="2"] { --c: #d0703f; }
.stars button[data-n="3"] { --c: #c9a227; }
.stars button[data-n="4"] { --c: #6aa84f; }
.stars button[data-n="5"] { --c: linear-gradient(145deg, #3fb37f, #2f8fd0); }
.scale { display: flex; justify-content: space-between; max-width: 520px;
  margin: 7px auto 0; color: #8b94a1; font-size: 12px; padding: 0 2px; }
/* Le duel : deux videos, l'une au-dessus de l'autre (cote a cote en largeur). */
.duel { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 3px;
  background: #000; }
@media (orientation: landscape) { .duel { flex-direction: row; } }
.pane { position: relative; flex: 1; min-height: 0; min-width: 0; background: #000;
  overflow: hidden; border: 2px solid transparent; transition: border-color .2s; }
.pane.heard { border-color: var(--side); }
.pane video { width: 100%; height: 100%; object-fit: contain; display: block; }
.pane[data-side="a"] { --side: #2fb3a0; }
.pane[data-side="b"] { --side: #a37bf0; }
.side { position: absolute; left: 8px; top: 8px; z-index: 2; width: 30px; height: 30px;
  border-radius: 9px; display: flex; align-items: center; justify-content: center;
  font-weight: 800; font-size: 16px; color: #fff; background: var(--side);
  box-shadow: 0 2px 8px rgba(0,0,0,.5); }
.pane .pname { left: 46px; top: 14px; }
.ear { position: absolute; right: 8px; top: 8px; z-index: 2; width: 30px; height: 30px;
  border-radius: 50%; display: flex; align-items: center; justify-content: center;
  background: rgba(0,0,0,.55); color: #fff; opacity: .35; transition: opacity .2s; }
.ear svg { width: 17px; height: 17px; fill: currentColor; }
.pane.heard .ear { opacity: 1; color: var(--side); }
.pane.won { border-color: var(--side); }
.pane.won::after { content: "✓"; position: absolute; inset: 0; display: flex;
  align-items: center; justify-content: center; font-size: 64px; font-weight: 800;
  color: #fff; background: rgba(0,0,0,.4);
  background: color-mix(in srgb, var(--side) 45%, transparent);
  animation: pop .4s cubic-bezier(.2,1.6,.4,1) both; }
.picks { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; max-width: 560px;
  margin: 0 auto; }
.picks button { height: 54px; border-radius: 14px; border: 0; color: #fff; font-size: 16px;
  font-weight: 700; display: flex; align-items: center; justify-content: center; gap: 10px;
  background: var(--side); box-shadow: inset 0 -3px 0 rgba(0,0,0,.25); }
.picks button i { font-style: normal; width: 26px; height: 26px; border-radius: 8px;
  background: rgba(255,255,255,.22); display: inline-flex; align-items: center;
  justify-content: center; }
.picks button[data-side="a"] { --side: #239c8b; }
.picks button[data-side="b"] { --side: #8c62dc; }
.picks button.on { box-shadow: 0 0 0 3px #fff, inset 0 -3px 0 rgba(0,0,0,.25); }
.picks.picked button:not(.on) { filter: saturate(.3) brightness(.65); }
.ptip { text-align: center; color: #6f7885; font-size: 12px; margin-top: 8px; }
/* Une question en texte : une carte, et des reponses fermees. */
.ptext { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column;
  max-width: 520px; width: 100%; margin: 0 auto;
  padding: 18px 18px calc(16px + env(safe-area-inset-bottom)); }
.pcard { flex: 1; display: flex; flex-direction: column; justify-content: center;
  text-align: center; min-height: 180px; margin-bottom: 18px; padding: 26px 20px;
  border-radius: 22px; background: radial-gradient(120% 90% at 50% 0%, #1b2a47 0%,
  #121822 70%); border: 1px solid #263553; box-shadow: 0 18px 40px rgba(0,0,0,.35);
  animation: rise .35s ease both; }
.pcard .pnum { color: #8fb4ff; font-size: 12px; font-weight: 700; letter-spacing: .6px;
  text-transform: uppercase; margin-bottom: 12px; }
.pcard h2 { font-size: 26px; line-height: 1.22; margin: 0; letter-spacing: -.2px;
  word-break: break-word; }
.pcard p { color: #aeb8c5; font-size: 15px; line-height: 1.5; margin: 12px 0 0; }
.popts { display: flex; flex-direction: column; gap: 10px; }
.pnote { display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }
.pnote b { font-size: 15px; }
.pnote textarea { width: 100%; box-sizing: border-box; background: #0b0e12; color: #fff;
  border: 1px solid #2b3542; border-radius: 12px; padding: 10px 12px; font: inherit; font-size: 16px; }
.pnote textarea:focus { outline: none; border-color: #4f8bf0; }
.pnote button { padding: 13px; border-radius: 13px; border: 0; background: #2f6fed; color: #fff;
  font-size: 16px; font-weight: 600; }
.popts button { position: relative; display: flex; align-items: center; gap: 12px;
  min-height: 56px; padding: 12px 16px; border-radius: 15px; border: 1px solid
  rgba(255,255,255,.08); background: var(--c); color: #fff; font-size: 16px;
  font-weight: 650; text-align: left; box-shadow: inset 0 -3px 0 rgba(0,0,0,.22);
  transition: transform .12s, filter .15s, box-shadow .15s; }
.popts button:active { transform: scale(.97); }
.popts button i { font-style: normal; flex: none; width: 30px; height: 30px;
  border-radius: 9px; background: rgba(255,255,255,.18); display: inline-flex;
  align-items: center; justify-content: center; font-size: 15px; }
.popts button.on { box-shadow: 0 0 0 3px #fff, inset 0 -3px 0 rgba(0,0,0,.22); }
.popts.picked button:not(.on), .pscale.picked button:not(.on) {
  filter: saturate(.3) brightness(.62); }
.popts button[data-v="0"] { --c: #2a7fd4; }
.popts button[data-v="1"] { --c: #8a4fe8; }
.popts button[data-v="2"] { --c: #3a4452; }
.popts button[data-v="3"] { --c: #c98a3a; }
.popts button[data-v="4"] { --c: #2f9f73; }
.popts button[data-v="5"] { --c: #c4475a; }
.pscale { display: grid; grid-template-columns: repeat(6, 1fr); gap: 7px; }
.pscale button { height: 58px; padding: 0; border-radius: 14px; border: 0; color: #fff;
  font-size: 22px; font-weight: 800; background: var(--c);
  box-shadow: inset 0 -3px 0 rgba(0,0,0,.25); transition: transform .12s, filter .15s; }
.pscale button:active { transform: scale(.94); }
.pscale button.on { box-shadow: 0 0 0 3px #fff, inset 0 -3px 0 rgba(0,0,0,.25);
  transform: translateY(-3px); }
.pscale button[data-v="0"] { --c: #3a4452; }
.pscale button[data-v="1"] { --c: #c4475a; }
.pscale button[data-v="2"] { --c: #d0703f; }
.pscale button[data-v="3"] { --c: #c9a227; }
.pscale button[data-v="4"] { --c: #6aa84f; }
.pscale button[data-v="5"] { --c: linear-gradient(145deg, #3fb37f, #2f8fd0); }
.pends { display: flex; justify-content: space-between; gap: 12px; color: #8b94a1;
  font-size: 12px; margin: 8px 2px 0; }
.pends span:last-child { text-align: right; }
.ptext .pq { margin: 14px 2px 0; justify-content: flex-start; }
/* Les missions : « Video a la demande ». */
#jobs { position: fixed; inset: 0; z-index: 44; background: #07090c; display: flex;
  flex-direction: column; color: var(--ink); }
#jobs[hidden] { display: none; }
#jobs .pbar { position: relative; z-index: 3; flex: none; display: flex; align-items: center;
  gap: 8px; padding: calc(6px + env(safe-area-inset-top)) 8px 6px; background: #0e1116;
  border-bottom: 1px solid #1a2029; }
#jobs .pbar .ic svg { width: 21px; height: 21px; }
#jobs section { flex: 1; min-height: 0; overflow-y: auto; }
#jobs section[hidden] { display: none; }
.jwrap { max-width: 560px; margin: 0 auto;
  padding: 18px 16px calc(20px + env(safe-area-inset-bottom)); animation: rise .3s ease both; }
.jhead h2 { font-size: 24px; margin: 4px 0 6px; }
.jhead p { color: #aeb8c5; font-size: 14px; line-height: 1.5; margin: 0 0 16px; }
.jhead b { color: #f6e3b4; }
.jcard { display: block; width: 100%; text-align: left; margin-bottom: 12px; padding: 15px;
  border-radius: 16px; color: var(--ink); background: linear-gradient(150deg,
  rgba(232,190,104,.08), #121821 55%); border: 1px solid #2a3442; }
.jcard:active { border-color: #4a5260; }
.jtop { display: flex; align-items: flex-start; gap: 10px; }
.jtop b { flex: 1; font-size: 16px; line-height: 1.3; color: #fff; }
.jprice { flex: none; display: inline-flex; align-items: center; gap: 5px; padding: 5px 11px;
  border-radius: 999px; font-weight: 800; font-size: 14px; color: #2a1d05;
  background: linear-gradient(145deg, #f3d48a, #c99a3f);
  box-shadow: 0 3px 12px rgba(200,150,60,.3); }
.jcard p { margin: 8px 0 0; color: #aeb8c5; font-size: 13.5px; line-height: 1.45;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.jchip { display: inline-block; margin-top: 10px; padding: 4px 10px; border-radius: 999px;
  font-size: 12px; font-weight: 600; background: #1b222c; color: #cfd7e1; }
.jchip.attente { background: #1d2a40; color: #9fc0ff; }
.jchip.validee, .jchip.payee { background: #173524; color: #7bd88f; }
.jchip.refusee { background: #3a2226; color: #ffb4b8; }
.jchip.full { background: #2a2330; color: #c3a6e0; }
.jdetail h2 { font-size: 25px; line-height: 1.2; margin: 14px 0 12px; }
.jbrief { white-space: pre-wrap; color: #d5dce5; font-size: 15px; line-height: 1.55;
  padding: 14px 15px; border-radius: 14px; background: #10151d; border: 1px solid #222b37;
  margin-bottom: 14px; word-break: break-word; }
.jnote { display: flex; gap: 10px; color: #aeb8c5; font-size: 13px; line-height: 1.5;
  margin: 0 0 16px; }
.jnote b { color: #fff; word-break: break-all; }
.jmine { margin: 0 0 14px; }
.jmine div { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 0;
  border-top: 1px solid #1c232d; color: #aeb8c5; font-size: 13px; }
.jmine div .jchip { margin: 0; }
.jmine small { flex-basis: 100%; color: #ffb4b8; }
.jprog { margin-top: 12px; }
.jprog .meter i { transition: width .3s; background: linear-gradient(90deg, #4f8bf0, #8a4fe8); }
#jobs .told { min-height: 20px; margin-top: 10px; text-align: center; font-size: 14px; }
#jobs .told.ok { color: #5fd38d; }
#jobs .told.bad { color: #e26d76; }
/* La fin. */
.pend { flex: 1; overflow-y: auto; display: flex; flex-direction: column;
  justify-content: center; max-width: 460px; width: 100%; margin: 0 auto;
  padding: 24px 22px calc(22px + env(safe-area-inset-bottom)); text-align: center; }
.pend h2 { font-size: 25px; margin: 6px 0 8px; }
.pend p { color: #aeb8c5; font-size: 15px; line-height: 1.5; margin: 0 0 18px; }
.pend .gain { display: inline-flex; align-items: center; gap: 8px; margin: 0 auto 16px;
  padding: 9px 15px; border-radius: 999px; color: #f6e3b4; font-weight: 700;
  background: rgba(232,190,104,.10); border: 1px solid rgba(232,190,104,.38); }
.pend .meter { margin: 4px 0 6px; }
.pend .wide { margin-top: 18px; }
.perr { color: #e26d76; font-size: 13px; text-align: center; min-height: 0; margin-top: 6px; }
"""

LOGIN_SCRIPT = """
document.querySelector('form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const err = document.getElementById('err');
  err.textContent = 'Vérification…';
  const body = new URLSearchParams(new FormData(e.target));
  let r;
  try {
    r = await fetch('/login', {method: 'POST', body, redirect: 'follow'});
  } catch (_) {
    err.textContent = 'Serveur injoignable.';
    return;
  }
  if (r.redirected || r.ok) { location.href = '/'; return; }
  let message = 'Refusé.';
  try { message = (await r.json()).error || message; } catch (_) {}
  err.textContent = message;
});
"""

APP_SCRIPT = """
'use strict';
const $ = (id) => document.getElementById(id);
// La version vendue n'a pas de visiteurs (edition.py) : ni accueil, ni
// recompenses, ni code, ni sondages, ni missions, ni presence ; la page
// cache ce qui va avec (SOLO_STYLE).
// Prisme TV (Android TV, Fire TV) ouvre cette page en se nommant « PrismeTV » :
// c'est la page de son seul proprietaire, conduite a la telecommande.
// La tablette (Fully Kiosk, au doigt) prend la meme page de la tele : son
// lien porte « tv=1 », garde ensuite par l'appareil ; « tv=0 » l'oublie.
const tvByLink = /[#&]tv=([01])/.exec(location.hash);
if (tvByLink) {
  try {
    if (tvByLink[1] === '1') localStorage.setItem('prisme-tv', '1');
    else localStorage.removeItem('prisme-tv');
  } catch (_) {}
}
const tvApp = /PrismeTV/.test(navigator.userAgent);
let tvKept = false;
try { tvKept = localStorage.getItem('prisme-tv') === '1'; } catch (_) {}
const tv = tvApp || tvKept;
// Sans telecommande : on touche ce qu'on veut, et des boutons « Retour ».
const tactile = tv && !tvApp;
if (tactile) document.documentElement.classList.add('tactile');
const VISITORS = /*VISITEURS*/true && !tv;
if (!VISITORS) document.documentElement.classList.add('solo');
if (tv) document.documentElement.classList.add('tv');
const crumb = $('crumb'), shelf = $('folders'), grid = $('grid');
const hits = $('hits'), hitsHead = $('hitsHead'), videosHead = $('videosHead');
const empty = $('empty'), more = $('more'), player = $('player');
const video = $('video');
const PAGE = 300;
// Ce que la page regarde : des videos, ou des photos (la tele : le P de Prisme
// bascule). Les adresses du catalogue portent alors « kind=photo ».
let kind = 'video';
try { kind = localStorage.getItem('prisme-kind') === 'photo' ? 'photo' : 'video'; } catch (_) {}
function kinded(url) {
  if (kind !== 'photo') return url;
  const route = url.split('?')[0];
  const ok = route.startsWith('/thumb/') || route.startsWith('/video/')
    || ['/api/folders', '/api/folder', '/api/search', '/api/videos', '/api/random',
        '/api/video'].includes(route);
  return ok ? url + (url.includes('?') ? '&' : '?') + 'kind=photo' : url;
}
const noun = (n) => n + (kind === 'photo' ? ' photo(s)' : ' vidéo(s)');
const photoEl = $('photo');
let slide = false, slideTimer = 0;

// -- la cle du lien : gardee par le telephone, jointe a chaque demande -------
// Le lien d'invitation mene ici avec « #cle=… » : on la retient, et l'adresse
// redevient « / ». Sans cookie, sans mot de passe : la cle suffit.
let key = '';
try { key = localStorage.getItem('prisme-cle') || ''; } catch (_) {}
const given = /[#&]cle=([^&]+)/.exec(location.hash);
// Venu du lien Wi-Fi pour poser l'icone : on reprend la question ici.
const cameToInstall = /[#&]installer=1/.test(location.hash);
if (given) {
  key = decodeURIComponent(given[1]);
  try { localStorage.setItem('prisme-cle', key); } catch (_) {}
}
// L'appareil se donne un nom tire au hasard (« moi ») : son profil le suit,
// de Chrome a l'icone de l'ecran d'accueil.
let me = '';
try { me = localStorage.getItem('prisme-moi') || ''; } catch (_) {}
const givenMe = /[#&]moi=([0-9a-f]{32})/.exec(location.hash);
if (givenMe) me = givenMe[1];
// Venu par le lien d'un ami : son code de parrainage, garde jusqu'a l'inscription.
const givenSponsor = /[#&]parrain=([a-z0-9]{8})/.exec(location.hash);
// Venu par le lien d'une video partagee : on l'ouvre des l'arrivee.
const givenVideo = /[#&]video=([0-9a-f]{16})/.exec(location.hash);
// L'accueil d'un nouveau venu attend qu'il ait vu la video qu'on lui envoie :
// il passait par-dessus, et le lien semblait ne mener qu'a un formulaire.
let helloLater = false;
if (givenSponsor) {
  try { localStorage.setItem('prisme-parrain', givenSponsor[1]); } catch (_) {}
}
if (!/^[0-9a-f]{32}$/.test(me)) {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  me = Array.from(bytes, (b) => (b < 16 ? '0' : '') + b.toString(16)).join('');
}
try { localStorage.setItem('prisme-moi', me); } catch (_) {}
// Le meme identifiant en cookie : la video, les images et le lien d'entree,
// que le navigateur demande seul, sont alors comptes a la meme personne.
try {
  document.cookie = 'prisme_moi=' + me + '; path=/; max-age=31536000; SameSite=Lax' +
    (location.protocol === 'https:' ? '; Secure' : '');
} catch (_) {}
function selfHash() {
  return '#cle=' + encodeURIComponent(key) + '&moi=' + me;
}
// La cle reste dans l'adresse (apres #, jamais envoyee au serveur) : une
// icone posee sur l'ecran d'accueil garde l'adresse, et l'iPhone n'y partage
// pas la memoire du navigateur.
if (key && location.hash !== selfHash()) {
  history.replaceState(null, '', '/' + selfHash());
}
function withKey(url) {
  url = kinded(url);
  // L'identifiant aussi : une image, une video comptent pour la bonne personne.
  return key ? url + (url.includes('?') ? '&' : '?') + 'cle=' + encodeURIComponent(key) +
    '&moi=' + me : url;
}
function headers(extra) {
  const h = Object.assign({}, extra || {});
  if (key) h['X-Prisme-Cle'] = key;
  h['X-Prisme-Moi'] = me;
  return h;
}

function denied(password) {
  closePlayer();
  document.querySelector('main').replaceChildren();
  const box = document.createElement('div');
  box.className = 'empty';
  box.textContent = "Ce lien a été remplacé : il ne donne plus accès à la " +
    "bibliothèque. Si c'est la vôtre : sur le PC, Prisme › Partage à " +
    "distance › onglet « Téléphone », et scannez le code. Sinon, demandez " +
    "le nouveau lien à qui vous l'a envoyé.";
  document.querySelector('main').appendChild(box);
  if (password) {
    const a = document.createElement('p');
    const link = document.createElement('a');
    link.href = '/login'; link.textContent = "J'ai un mot de passe";
    link.style.color = '#8fb4ff';
    a.appendChild(link); box.appendChild(a);
  }
}

async function getJSON(url, signal) {
  try {
    const r = await fetch(kinded(url), {signal, headers: headers()});
    if (r.status === 401) {
      let told = {};
      try { told = await r.json(); } catch (_) {}
      denied(told.password);
      return null;
    }
    if (!r.ok) return null;
    return await r.json();
  } catch (_) {
    return null;
  }
}

// -- une carte : du texte pose comme texte, jamais interprete en HTML ------
function card(c) {
  const el = document.createElement('div');
  el.className = 'card';
  const frame = document.createElement('div');
  frame.className = 'frame';
  const blank = () => {
    const b = document.createElement('div');
    b.className = 'shot';
    return b;
  };
  if (c.shot) {
    const img = document.createElement('img');
    img.className = 'shot';
    img.loading = 'lazy';
    // Decodee hors du fil de la page : le defilement ne s'arrete pas pour elle.
    img.decoding = 'async';
    img.alt = '';
    img.onerror = () => img.replaceWith(blank());
    // L'image arrive en fondu, jamais d'un coup ; deja en memoire, tout de suite.
    img.onload = () => img.classList.add('in');
    // Grandes vignettes seulement quand les cartes sont grandes (1 ou 2 colonnes) :
    // a 5 colonnes la petite suffit, et la grande alourdit la tele (memoire, decodage).
    const wide = tv && Number(document.documentElement.dataset.cols || 5) <= 2;
    img.src = withKey(wide && c.shot.startsWith('/thumb/') ? c.shot + '?l=1' : c.shot);
    if (img.complete && img.naturalWidth) img.classList.add('in', 'now');
    frame.appendChild(img);
  } else {
    frame.appendChild(blank());
  }
  if (c.badge) {
    const badge = document.createElement('span');
    badge.className = 'badge';
    badge.textContent = c.badge;
    frame.appendChild(badge);
  }
  el.appendChild(frame);
  const label = document.createElement('div');
  label.className = 'label';
  label.textContent = c.title;
  el.appendChild(label);
  if (c.note) {
    const note = document.createElement('div');
    note.className = 'dim note';
    note.textContent = c.note;
    el.appendChild(note);
  }
  el.onclick = c.go;
  if (tv) {
    el.tabIndex = 0;
    if (c.preview) el.dataset.preview = c.preview;
  }
  return el;
}

function folderCard(f) {
  if (f.rayon) {
    return {shot: f.cover ? '/thumb/' + f.cover : '', title: f.name,
            badge: String(f.count), preview: f.cover,
            note: tv ? '' : f.folders + ' dossier(s) · ' + noun(f.count),
            go: () => openShelf(f.name, true)};
  }
  return {shot: f.cover ? '/thumb/' + f.cover : '', title: f.name,
          badge: String(f.count), preview: f.cover,
          // La tele : le titre seul, le nombre est deja sur la vignette.
          note: tv ? '' : noun(f.count) + (f.size ? ' · ' + f.size : ''),
          go: () => openFolder(f.id, f.name, true)};
}

function videoCard(v, list, index) {
  return {shot: '/thumb/' + v.id, title: v.name, badge: kind === 'photo' ? '' : (v.duration || ''), preview: v.id,
          note: [v.folder, v.height ? v.height + 'p' : ''].filter(Boolean).join(' · '),
          go: () => play(list, index)};
}

// -- deux grilles : les dossiers, gardes tels quels, et le reste ----------
const views = {
  folders: {el: shelf, pending: [], more: null, where: ''},
  videos: {el: grid, pending: [], more: null, where: ''},
};
let view = views.folders;
const folders = {total: -1, loaded: 0, version: '', scroll: 0, round: 0};
let nav = 0;
let shown = {v: 'folders'};
// Les preferences epinglees, « Pour vous », et le mot d'une vue vide.
let pinned = [], forYouList = [], fewText = '', emptyNote = '';
// Le signe de vie : a chaque changement de vue (apres un instant), et toutes
// les vingt secondes tant que la page est a l'ecran (`presence`).
let presenceTimer = null;
function schedulePresence() {
  clearTimeout(presenceTimer);
  presenceTimer = setTimeout(() => presence(), 800);
}

function showEmpty() {
  const none = !view.el.childElementCount && !view.pending.length && !view.more
    && hits.hidden;
  empty.hidden = !none;
  if (none) empty.textContent = emptyNote || 'Rien à montrer ici.';
}

function reveal(target) {
  if (view === views.folders && target !== view) folders.scroll = scrollY;
  view = target;
  shelf.hidden = target !== views.folders;
  grid.hidden = target !== views.videos;
  if (target === views.folders) { hits.hidden = true; hitsHead.hidden = true; videosHead.hidden = true; }
  emptyNote = '';
  schedulePresence();
  $('few').hidden = true;
  $('forYou').hidden = !(forYouList.length && (shown.v === 'folders' || shown.v === 'videos'));
  markPins();
  crumb.textContent = target.where;
  showEmpty();
}

function fill(target) {
  const frag = document.createDocumentFragment();
  for (const c of target.pending.splice(0, PAGE)) frag.appendChild(card(c));
  target.el.appendChild(frag);
}

function nearEnd() {
  return more.getBoundingClientRect().top < innerHeight + 1500;
}

let topping = false, again = false;
async function topUp() {
  if (topping) { again = true; return; }
  topping = true;
  try {
    do {
      again = false;
      const target = view;
      while (view === target && nearEnd()) {
        if (target.pending.length) { fill(target); continue; }
        if (!target.more || !(await target.more())) break;
      }
      if (view === target) showEmpty();
    } while (again);
  } finally {
    topping = false;
  }
}
if ('IntersectionObserver' in window) {
  new IntersectionObserver(() => topUp(), {rootMargin: '0px 0px 1500px 0px'}).observe(more);
} else {
  addEventListener('scroll', () => topUp(), {passive: true});
}

async function nextFolders() {
  const round = folders.round, start = folders.loaded;
  const d = await getJSON('/api/folders?start=' + start + '&count=' + PAGE);
  if (!d || round !== folders.round) return false;
  if (folders.version && d.version !== folders.version) {
    resetFolders();
    return true;
  }
  folders.version = d.version;
  folders.total = d.total;
  const list = d.folders || [];
  folders.loaded = start + list.length;
  // Les videos arrivees du telephone : pas sur la tele.
  for (const f of list) if (!(tv && f.id === 'telecharges')) views.folders.pending.push(folderCard(f));
  if (!list.length || folders.loaded >= folders.total) views.folders.more = null;
  views.folders.where = folders.total + ' dossier(s)';
  if (view === views.folders) crumb.textContent = views.folders.where;
  return true;
}

function resetFolders() {
  folders.round += 1;
  Object.assign(folders, {total: -1, loaded: 0, version: '', scroll: 0});
  shelf.replaceChildren();
  views.folders.pending = [];
  views.folders.more = nextFolders;
  views.folders.where = '';
}

function remember(state, soft) {
  if (soft && history.state && history.state.v === state.v) {
    history.replaceState(state, '');
  } else {
    history.pushState(state, '');
  }
}

async function showFolders(push) {
  const ticket = ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'folders'});
  shown = {v: 'folders'};
  $('q').value = '';
  mark('tabFolders');
  reveal(views.folders);
  scrollTo(0, folders.scroll);
  if (folders.total < 0) { topUp(); return; }
  const d = await getJSON('/api/folders?start=0&count=0');
  if (!d || ticket !== nav) return;
  if (d.version !== folders.version) {
    resetFolders();
    reveal(views.folders);
    topUp();
  }
}

function showVideos(list, where, found) {
  grid.replaceChildren();
  hits.replaceChildren();
  views.videos.pending = list.map((v, i) => videoCard(v, list, i));
  views.videos.more = null;
  views.videos.where = where;
  reveal(views.videos);
  const folderHits = found || [];
  hits.hidden = !folderHits.length;
  hitsHead.hidden = !folderHits.length;
  videosHead.hidden = !folderHits.length || !list.length;
  for (const f of folderHits) hits.appendChild(card(folderCard(f)));
  scrollTo(0, 0);
  showEmpty();
  topUp();
}

// -- un rayon : un dossier « + » et les siens ------------------------------
async function openShelf(name, push) {
  const ticket = ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'shelf', name});
  shown = {v: 'shelf', name};
  const d = await getJSON('/api/folders?rayon=' + encodeURIComponent(name) +
                          '&start=0&count=1000');
  if (ticket !== nav) return;
  const list = (d && d.folders) || [];
  grid.replaceChildren(); hits.replaceChildren();
  hits.hidden = true; hitsHead.hidden = true; videosHead.hidden = true;
  views.videos.pending = list.map(folderCard);
  views.videos.more = null;
  views.videos.where = name + ' — ' + list.length + ' dossier(s)';
  reveal(views.videos);
  scrollTo(0, 0);
  topUp();
}

// -- les favoris de ce telephone -------------------------------------------
let favs = new Set();
async function loadFavs() {
  const d = await getJSON('/api/favorites');
  favs = new Set(((d && d.videos) || []).map((v) => v.id));
  return (d && d.videos) || [];
}
// -- les liens envoyes : ou en est leur telechargement ------------------------
let linksTimer = null;
function linkLine(jobs) {
  const live = jobs.filter((j) => j.state === 'attente' || j.state === 'en cours');
  const recent = Date.now() / 1000 - 6 * 3600;
  const failed = jobs.filter((j) => j.state === 'échec' && j.at > recent);
  const parts = [];
  if (live.length) {
    const now = live.find((j) => j.state === 'en cours');
    parts.push('⏳ ' + live.length + ' vidéo(s) en téléchargement' +
      (now && now.progress > 0 ? ' — ' + Math.round(now.progress * 100) + ' %' : ''));
  }
  if (failed.length) parts.push('✕ ' + failed[0].error);
  return parts.join(' · ');
}
async function watchLinks() {
  clearTimeout(linksTimer);
  const d = await getJSON('/api/liens');
  const jobs = (d && d.jobs) || [];
  const live = jobs.some((j) => j.state === 'attente' || j.state === 'en cours');
  if (shown.v === 'favs') {
    const line = linkLine(jobs);
    const base = views.videos.where.split(' · ⏳')[0].split(' · ✕')[0];
    crumb.textContent = line ? base + ' · ' + line : base;
    // Une video vient d'arriver : la liste des favoris se refait.
    const arrived = jobs.some((j) => j.state === 'fait' && j.mark && !favs.has(j.mark));
    if (arrived) { showFavorites(false); return; }
  }
  if (live) linksTimer = setTimeout(watchLinks, 5000);
}

async function showFavorites(push) {
  const ticket = ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'favs'});
  shown = {v: 'favs'};
  $('q').value = '';
  const list = await loadFavs();
  if (ticket !== nav) return;
  mark('tabFavs');
  showVideos(list, list.length ? 'Favoris — ' + list.length + ' vidéo(s)'
                               : 'Pas encore de favori : l’étoile du lecteur en ajoute.');
  watchLinks();
}

async function openFolder(id, name, push) {
  const ticket = ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'folder', id, name});
  shown = {v: 'folder', id, name};
  const d = await getJSON('/api/folder?id=' + encodeURIComponent(id));
  if (ticket !== nav) return;
  const list = (d && d.videos) || [];
  showVideos(list, name + ' — ' + noun(list.length));
}

// -- la recherche : dossiers et videos, la derniere frappe gagne ------------
let typing = null, asking = null;
async function search(text, push) {
  if (!text) return showFolders(push);
  const ticket = ++nav;
  if (asking) asking.abort();
  const mine = asking = new AbortController();
  const d = await getJSON('/api/search?q=' + encodeURIComponent(text), mine.signal);
  if (ticket !== nav) return;
  asking = null;
  if (push) remember({v: 'search', q: text}, true);
  shown = {v: 'search', q: text};
  const list = (d && d.videos) || [], found = (d && d.folders) || [];
  const also = (d && d.also) || [];
  showVideos(list, '« ' + text + ' »' + (also.length ? ' (+ ' + also.join(', ') + ')' : '') +
             ' — ' + found.length + ' dossier(s), ' + list.length + ' vidéo(s)', found);
  // Peu de resultats : on invite a demander ce qui manque.
  if (list.length + found.length < 6) showFew(text);
  if (!list.length && !found.length) {
    emptyNote = 'Aucun résultat pour « ' + text + ' ».';
    showEmpty();
  }
}
function showFew(text) {
  fewText = text;
  $('few').hidden = false;
}

function typed() {
  clearTimeout(typing);
  const text = $('q').value.trim();
  typing = setTimeout(() => search(text, true), 300);
}
$('q').addEventListener('input', typed);
// Certains claviers (Samsung) n'envoient le mot qu'a la fin de la saisie.
$('q').addEventListener('compositionend', typed);
// La loupe, ou « Entree » : tout de suite, et le clavier se range.
function searchNow() {
  clearTimeout(typing);
  $('q').blur();
  search($('q').value.trim(), true);
}
$('q').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); searchNow(); }
});
$('qGo').onclick = searchNow;

// -- le lecteur : une seule barre, fine, toujours affichee -----------------
let watching = null, lastBeat = 0;
let queue = [], index = -1, shuffle = false, sameFolder = false;
const stage = $('stage'), seekBar = $('seek');
let dragging = false;

function beat(force) {
  if (!watching) return;
  const now = Date.now() / 1000;
  const delta = lastBeat ? now - lastBeat : 0;
  lastBeat = now;
  if (delta <= 0 && !force) return;
  fetch('/api/watching', {
    method: 'POST', headers: headers({'Content-Type': 'application/json'}),
    body: JSON.stringify({id: watching, seconds: Math.min(delta, 60),
                          at: video.currentTime || 0, playing: !video.paused}),
    keepalive: true,
  }).catch(() => {});
}

function clock(s) {
  s = Math.max(0, Math.round(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), r = s % 60;
  return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (r < 10 ? '0' : '') + r;
}

let flashTimer = null;
function flash(text, side) {
  const f = $('flash');
  f.textContent = text;
  f.className = 'on' + (side ? ' ' + side : '');
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => { f.className = side || ''; }, 600);
}

// Un dessin SVG n'a pas la propriete « hidden » des elements HTML : c'est
// l'attribut qu'il faut poser, sinon les deux icones d'un bouton s'affichent.
function shows(id, on) { $(id).toggleAttribute('hidden', !on); }

function realFull() {
  return !!(document.fullscreenElement || document.webkitFullscreenElement);
}
function isFull() {
  return realFull() || stage.classList.contains('turned');
}

function dress() {
  shows('iSound', !video.muted);
  shows('iMuted', video.muted);
  shows('iFull', !isFull());
  shows('iUnfull', isFull());
  shows('iStar', !favs.has(watching));
  shows('iStarOn', favs.has(watching));
  $('prev').disabled = !shuffle && index <= 0;
  $('next').disabled = !shuffle && index >= queue.length - 1;
  $('same').classList.toggle('on', sameFolder);
  $('same').title = sameFolder ? 'Les suivantes restent dans ce dossier (toucher pour tout rouvrir)'
                               : 'Rester dans le dossier de cette vidéo';
}

function paintSeek() {
  const d = video.duration || 0;
  if (!dragging) seekBar.value = d ? Math.round(1000 * video.currentTime / d) : 0;
  $('now').textContent = clock(dragging ? d * seekBar.value / 1000 : video.currentTime);
  $('total').textContent = d ? clock(d) : '0:00';
}

// Une photo : l'image prend la place de la video. En diaporama (hasard), elle
// passe seule a la suivante ; sinon, c'est la telecommande.
function armSlide() {
  clearTimeout(slideTimer);
  if (kind !== 'photo' || !slide || player.style.display !== 'block') return;
  slideTimer = setTimeout(() => step(1), 6000);
}
function showPhoto(v) {
  if (watching) beat(false);
  watching = null;
  document.title = v.name + ' — Prisme';
  try { video.pause(); video.removeAttribute('src'); video.load(); } catch (_) {}
  photoEl.onerror = () => { if (slide) setTimeout(() => step(1), 800); };
  photoEl.src = withKey('/video/' + v.id);
  dress(); armSlide();
}

function load(v) {
  stage.classList.toggle('photo', kind === 'photo');
  photoEl.hidden = kind !== 'photo';
  video.hidden = kind === 'photo';
  if (kind === 'photo') return showPhoto(v);
  if (watching) beat(false);
  document.title = v.name + ' — Prisme';
  video.src = withKey('/video/' + v.id);
  watching = v.id; lastBeat = 0;
  paintSeek(); dress();
  video.play().catch(() => {});
}

function play(list, i, random) {
  queue = list; index = i; shuffle = !!random; sameFolder = false;
  slide = kind === 'photo' && !!random;
  readyShareBase();
  if (player.style.display !== 'block') {
    player.style.display = 'block';
    document.body.classList.add('watching');
    // « Retour » ferme le lecteur, au lieu de quitter le site.
    remember({v: 'player'});
  }
  load(queue[index]);
}

async function step(delta) {
  if (shuffle && delta > 0 && index >= queue.length - 1) {
    const here = queue[index];
    const inFolder = sameFolder && here && here.fid;
    const d = await getJSON('/api/random?n=20' + (inFolder ? '&dossier=' + encodeURIComponent(here.fid) : ''));
    let more = (d && d.videos) || [];
    // Un petit dossier : pas deux fois la meme de suite, sauf s'il n'y a qu'elle.
    const fresh = more.filter((v) => !queue.some((q) => q.id === v.id));
    if (fresh.length) more = fresh;
    if (!more.length) return;
    queue = queue.concat(more);
  }
  const target = index + delta;
  if (target < 0 || target >= queue.length) return;
  index = target;
  load(queue[index]);
}

// « Rester dans le dossier » : les suivantes viennent du dossier de la video en
// cours, plus de toute la bibliotheque (le hasard, un resultat de recherche...).
async function keepFolder(on) {
  const here = queue[index];
  sameFolder = !!on;
  dress();
  if (!on) {
    // Les videos deja tirees dans l'autre dossier sont oubliees : on repart au hasard.
    if (shuffle) queue = queue.slice(0, index + 1);
    flash('Tous les dossiers');
    return;
  }
  if (!here || !here.fid) { sameFolder = false; dress(); flash('Dossier inconnu'); return; }
  flash('Dans « ' + here.folder + ' »');
  if (shuffle) { queue = queue.slice(0, index + 1); return; }
  const d = await getJSON('/api/folder?id=' + encodeURIComponent(here.fid));
  const all = (d && d.videos) || [];
  if (!all.length || queue[index] !== here) return;
  const at = all.findIndex((v) => v.id === here.id);
  if (at < 0) { queue = [here].concat(all); index = 0; } else { queue = all; index = at; }
  dress();
}

function seek(by) {
  if (kind === 'photo') { step(by > 0 ? 1 : -1); return; }
  const d = video.duration || 0;
  if (!d) return;
  video.currentTime = Math.max(0, Math.min(d - 0.5, video.currentTime + by));
  flash((by > 0 ? '+' : '−') + Math.abs(by) + ' s', by > 0 ? 'right' : 'left');
}

function toggle() {
  if (kind === 'photo') { slide = !slide; armSlide(); flash(slide ? '▶ Diaporama' : '❚❚'); return; }
  if (video.paused) { video.play().catch(() => {}); flash('▶'); }
  else { video.pause(); flash('❚❚'); }
}

async function goFull() {
  // Le plein ecran prend tout le lecteur, barre comprise : le meme bouton en
  // fait sortir. « navigationUI: hide » : ni barre d'adresse, ni barre du
  // systeme.
  const wide = !video.videoWidth || video.videoWidth >= video.videoHeight;
  try {
    // Certains navigateurs ne repondent jamais : on n'attend pas plus d'une
    // seconde, le quart de tour prend le relais.
    if (stage.requestFullscreen) await Promise.race([
      stage.requestFullscreen({navigationUI: 'hide'}),
      new Promise(done => setTimeout(done, 1000))]);
    else if (stage.webkitRequestFullscreen) stage.webkitRequestFullscreen();
  } catch (_) {}
  // Une video en largeur : on demande au telephone de passer en paysage.
  try {
    if (realFull() && screen.orientation && screen.orientation.lock) {
      await screen.orientation.lock(wide ? 'landscape' : 'portrait');
      dress();
      return;
    }
  } catch (_) {}
  // Il refuse (iPhone, certains navigateurs) : c'est l'image qui tourne d'un
  // quart de tour, barre comprise, tant que le telephone est tenu droit.
  if (wide && innerHeight > innerWidth) stage.classList.add('turned');
  dress();
}

function leaveFull() {
  try { if (screen.orientation && screen.orientation.unlock) screen.orientation.unlock(); } catch (_) {}
  stage.classList.remove('turned');
  if (realFull()) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
  dress();
}

// Le telephone tourne pour de bon : l'image n'a plus a tourner elle-meme.
addEventListener('resize', () => {
  if (stage.classList.contains('turned') && innerWidth > innerHeight) {
    stage.classList.remove('turned');
    dress();
  }
});
document.addEventListener('fullscreenchange', () => {
  if (!realFull()) stage.classList.remove('turned');
});

$('prev').onclick = () => step(-1);
$('next').onclick = () => step(1);
$('same').onclick = () => keepFolder(!sameFolder);
$('fav').onclick = async () => {
  if (!watching) return;
  const id = watching, on = !favs.has(id);
  if (on) favs.add(id); else favs.delete(id);
  dress();
  flash(on ? '★ En favori' : 'Retiré des favoris');
  try {
    await fetch('/api/favorite', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}),
      body: JSON.stringify({id, on})});
  } catch (_) {}
};
$('full').onclick = () => { if (isFull()) leaveFull(); else goFull(); };

// -- partager la video : un lien qui ouvre Prisme directement dessus --------
// L'adresse https, celle qui marche hors de la maison : demandee des que le
// lecteur s'ouvre, car le partage doit partir au toucher (l'iPhone refuse
// une feuille de partage qui arrive apres une attente).
async function readyShareBase() {
  if (shareBase) return;
  const d = await getJSON('/api/install');
  shareBase = (d && d.secure && d.secure.startsWith('https://')) ? d.secure : location.origin;
}
$('share').onclick = async () => {
  if (!watching || !key) return;
  const v = queue[index] || {};
  // Le code de parrainage suit : l'ami qui s'inscrit par la compte pour vous.
  const url = (shareBase || location.origin) + '/entrer/' + encodeURIComponent(key) +
              '?video=' + watching + (sponsor.code ? '&parrain=' + sponsor.code : '');
  if (navigator.share) {
    try {
      await navigator.share({title: v.name || 'Prisme',
        text: 'Regarde cette vidéo sur Prisme', url});
      return;
    } catch (e) {
      if (e && e.name === 'AbortError') return;
    }
  }
  try {
    await navigator.clipboard.writeText(url);
    flash('Lien copié');
  } catch (_) {
    prompt('Le lien de cette vidéo :', url);
  }
};
document.addEventListener('fullscreenchange', dress);
document.addEventListener('webkitfullscreenchange', dress);
video.addEventListener('volumechange', dress);
video.addEventListener('timeupdate', paintSeek);
video.addEventListener('loadedmetadata', paintSeek);

seekBar.addEventListener('input', () => { dragging = true; paintSeek(); });
seekBar.addEventListener('change', () => {
  const d = video.duration || 0;
  if (d) video.currentTime = d * seekBar.value / 1000;
  dragging = false;
  paintSeek();
});

// Un tap sur l'image : pause, ou lecture. Deux taps : a gauche on recule, a
// droite on avance de dix secondes.
let tapTimer = null, lastTap = 0, lastX = 0;
video.addEventListener('pointerup', (e) => {
  const now = Date.now();
  if (now - lastTap < 300 && Math.abs(e.clientX - lastX) < 80) {
    clearTimeout(tapTimer);
    lastTap = 0;
    const box = video.getBoundingClientRect();
    const x = (e.clientX - box.left) / box.width;
    if (x < 0.35) seek(-10);
    else if (x > 0.65) seek(10);
    return;
  }
  lastTap = now; lastX = e.clientX;
  clearTimeout(tapTimer);
  tapTimer = setTimeout(toggle, 300);
});

addEventListener('keydown', (e) => {
  if (player.style.display !== 'block' || e.target === $('q')) return;
  if (e.key === ' ') { e.preventDefault(); toggle(); }
  else if (e.key === 'ArrowRight') seek(10);
  else if (e.key === 'ArrowLeft') seek(-10);
  else if (e.key === 'n' || e.key === 'PageDown') step(1);
  else if (e.key === 'p' || e.key === 'PageUp') step(-1);
  else if (e.key === 'm') toggleMute(true);
  else if (e.key === 'ArrowUp') { e.preventDefault(); nudgeVolume(0.05, $('mute')); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); nudgeVolume(-0.05, $('mute')); }
  else if (e.key === 'Escape' && !isFull()) history.back();
});

function closePlayer() {
  if (player.style.display !== 'block') return;
  beat(false); watching = null;
  clearTimeout(slideTimer); photoEl.removeAttribute('src');
  video.pause(); video.removeAttribute('src'); video.load();
  if (isFull()) leaveFull();
  player.style.display = 'none';
  document.body.classList.remove('watching');
  document.title = 'Prisme';
  refreshGift();
  if (helloLater) {
    helloLater = false;
    setTimeout(() => openHello(0), 300);
  }
}

video.addEventListener('playing', () => { lastBeat = Date.now() / 1000; });
video.addEventListener('pause', () => beat(false));
// A la fin, la suivante : c'est ce qu'on attend d'une liste.
video.addEventListener('ended', () => { beat(false); step(1); });
// Toutes les dix secondes en lecture : Prisme, sur le PC, suit en direct.
setInterval(() => { if (!video.paused && watching) beat(false); }, 10000);
video.addEventListener('seeked', () => beat(true));
addEventListener('pagehide', () => beat(true));

// -- « Retour » : on revient a la vue d'avant, sans quitter le site ---------
function same(a, b) {
  return a.v === b.v && a.id === b.id && a.q === b.q && a.like === b.like;
}
addEventListener('popstate', (e) => {
  // « Retour » dans l'accueil : l'etape d'avant, sans quitter la page.
  if (!$('hello').hidden) {
    if (helloStep > 0) helloShow(helloStep - 1);
    history.pushState({v: 'hello'}, '');
    return;
  }
  // « Retour » dans un sondage : il se ferme, les reponses sont gardees.
  if (!$('poll').hidden) { closePoll(true); return; }
  // « Retour » dans les missions : la liste, puis Prisme.
  if (!$('jobs').hidden) {
    if (!$('jobDetail').hidden && !sending) {
      history.pushState({v: 'jobs'}, '');
      showJobs();
    } else {
      closeJobs(true);
    }
    return;
  }
  // « Retour » sur une feuille (demande, recompenses, icone) : elle se baisse.
  const sheet = SHEETS.find((id) => !$(id).hidden);
  if (sheet) { $(sheet).hidden = true; return; }
  const s = e.state || {v: 'folders'};
  closePlayer();
  if (s.v === 'player' || same(s, shown)) return;
  if (s.v === 'folder') openFolder(s.id, s.name, false);
  else if (s.v === 'search') { $('q').value = s.q; search(s.q, false); }
  else if (s.v === 'videos') showAllVideos(false);
  else if (s.v === 'shelf') openShelf(s.name, false);
  else if (s.v === 'favs') showFavorites(false);
  else if (s.v === 'tag') showTag(s.like, false);
  else showFolders(false);
});

$('home').onclick = () => showFolders(shown.v !== 'folders');
$('tabFolders').onclick = () => showFolders(shown.v !== 'folders');
$('tabVideos').onclick = () => showAllVideos(shown.v !== 'videos');

function mark(tab) {
  for (const id of ['tabFolders', 'tabVideos', 'tabFavs']) {
    $(id).classList.toggle('on', id === tab);
  }
}
$('tabFavs').onclick = () => showFavorites(shown.v !== 'favs');

// -- toutes les videos : par pages, au fil du defilement ---------------------
const every = {loaded: 0, total: -1, version: '', round: 0, list: [], sort: ''};
async function nextVideos() {
  const round = every.round, start = every.loaded;
  const d = await getJSON('/api/videos?start=' + start + '&count=' + PAGE
    + (every.sort ? '&tri=' + every.sort : ''));
  if (!d || round !== every.round) return false;
  every.total = d.total;
  const list = d.videos || [];
  every.loaded = start + list.length;
  // Une seule liste, qui s'allonge : « suivante » continue au-dela de la page.
  const base = every.list.length;
  every.list.push(...list);
  list.forEach((v, i) => views.videos.pending.push(videoCard(v, every.list, base + i)));
  if (!list.length || every.loaded >= every.total) views.videos.more = null;
  views.videos.where = noun(every.total);
  if (view === views.videos) crumb.textContent = views.videos.where;
  return true;
}

function showAllVideos(push) {
  ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'videos'});
  shown = {v: 'videos'};
  $('q').value = '';
  every.round += 1;
  Object.assign(every, {loaded: 0, total: -1, list: []});
  grid.replaceChildren(); hits.replaceChildren();
  views.videos.pending = [];
  views.videos.more = nextVideos;
  views.videos.where = '';
  reveal(views.videos);
  mark('tabVideos');
  scrollTo(0, 0);
  topUp();
}

$('home').querySelector('img').addEventListener('error', (e) => {
  e.target.src = '/lettrage.png';
  e.target.className = 'wordmark';
}, {once: true});
history.replaceState({v: 'folders'}, '');
loadFavs();
resetFolders();
showFolders(false);
if (givenVideo) {
  // La video du lien, par-dessus les dossiers : « Retour » y ramene.
  getJSON('/api/video?id=' + givenVideo[1]).then((d) => {
    if (d && d.video) play([d.video], 0, true);
  });
}

// -- l'icone sur l'ecran d'accueil ---------------------------------------
// La fiche de l'application porte la cle et l'appareil : l'icone s'ouvre avec
// l'acces et le profil, meme sur iPhone (ou elle ne partage pas la memoire
// de Safari).
if (key) {
  const card = document.querySelector('link[rel=manifest]');
  if (card) card.href = '/manifest.webmanifest?cle=' + encodeURIComponent(key) + '&moi=' + me;
}
const ua = navigator.userAgent;
const installed = matchMedia('(display-mode: standalone)').matches ||
                  matchMedia('(display-mode: fullscreen)').matches ||
                  navigator.standalone === true;
const apple = /iphone|ipad|ipod/i.test(ua) ||
              (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const android = /android/i.test(ua);
const samsung = /SamsungBrowser/i.test(ua);
// Chrome, Firefox… sur iPhone : l'icone se pose aussi, par leur « Partager ».
const appleOther = apple && /CriOS|FxiOS|EdgiOS|OPiOS/.test(ua);
// Les navigateurs integres aux applis (WhatsApp, Gmail, Instagram, le lecteur
// de QR code…) n'installent rien, et leur menu ⋮ n'a pas « Ajouter a l'ecran
// d'accueil » : il faut en sortir. On ne les reconnait pas tous ; ceux qu'on
// ne reconnait pas finissent sur le meme bouton « Ouvrir dans Chrome ».
const inApp = /; wv\\)|FBAN|FBAV|FB_IAB|Instagram|Snapchat|Line\\/|MicroMessenger|GSA\\/|WhatsApp|Telegram/i.test(ua) ||
              document.referrer.startsWith('android-app://') ||
              (apple && !/Safari\\//.test(ua));
let offer = null;
if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('/sw.js', {scope: '/'}).catch(() => {});
}
// L'icone du panneau, si le NAS n'en a pas encore : pas d'image cassee.
$('install').querySelector('img').addEventListener('error', e => { e.target.hidden = true; });
addEventListener('beforeinstallprompt', e => { e.preventDefault(); offer = e; });
addEventListener('appinstalled', () => {
  try { localStorage.setItem('prisme-icone', 'posee'); } catch (_) {}
  closeSheet('install');
  installDone();
});

// Sortir du navigateur integre : Chrome sur Android, par le lien d'invitation
// (« /entrer/ », qui rouvre la session la-bas, avec le meme profil) ; Safari
// sur iPhone, par « x-safari-https » (iOS 17 et suivants).
function escapeUrl() {
  if (!key) return '';
  if (android) {
    return 'intent://' + location.host + '/entrer/' + encodeURIComponent(key) +
      '?installer=1&moi=' + me + '#Intent;scheme=' + location.protocol.slice(0, -1) +
      ';package=com.android.chrome;end';
  }
  if (apple) return 'x-safari-' + location.origin + '/' + selfHash() + '&installer=1';
  return '';
}

// Ouvert dans Messenger, Facebook, Instagram… : la page y est plus petite, et
// rien ne s'y installe. On propose le vrai navigateur -- Chrome sur Android,
// Safari sur iPhone --, sans plus y aller tout seul : le saut automatique
// faisait surgir la question « continuer hors de l'application ? » a chaque
// visite. « Plus tard » le tait une semaine.
function offerEscape() {
  if (installed || !key || !inApp || !(android || apple)) return;
  const url = escapeUrl();
  if (!url) return;
  let later = 0;
  try { later = +(localStorage.getItem('prisme-sortie-tard') || 0); } catch (_) {}
  if (Date.now() - later < 7 * 864e5) return;
  const where = apple ? 'Safari' : 'Chrome';
  $('outAppTitle').textContent = 'Prisme s’affiche mieux dans ' + where;
  $('outAppGo').textContent = 'Ouvrir dans ' + where;
  $('outAppGo').onclick = () => { location.href = url; };
  $('outAppLater').onclick = () => {
    try { localStorage.setItem('prisme-sortie-tard', String(Date.now())); } catch (_) {}
    $('outApp').hidden = true;
  };
  $('outApp').hidden = false;
}
offerEscape();

const SHARE = '<svg class="share" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 7.5 6.5l1.4 1.4L11 5.8V15h2V5.8l2.1 2.1 1.4-1.4zM5 10v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V10h-3v2h1v8H7v-8h1v-2z"/></svg>';
// Le geste a la main, dit pour le navigateur ou l'on est.
function howTo() {
  if (apple && inApp) {
    return '<p>Cette page est ouverte dans une autre application, qui ne sait pas ' +
      'poser d’icône. Ouvrez-la dans <b>Safari</b> : la question reviendra là-bas.</p>';
  }
  if (apple) {
    return '<ol><li>Touchez <b>Partager</b> ' + SHARE +
      (appleOther ? ', dans la barre d’adresse.'
                  : ' en bas de l’écran (ou <b>⋯</b>, puis <b>Partager</b>).') +
      '</li><li>Faites défiler, puis touchez <b>« Sur l’écran d’accueil »</b>.</li>' +
      '<li>Touchez <b>Ajouter</b> : l’icône Prisme apparaît.</li></ol>' +
      (appleOther ? '<p>Pas cette option ? Ouvrez la page dans Safari :</p>' : '');
  }
  if (android && inApp) {
    return '<p>Cette page est ouverte dans une autre application (WhatsApp, Gmail, ' +
      'le lecteur de QR code…), dont le menu ne sait pas poser d’icône. Ouvrez-la ' +
      'dans <b>Chrome</b> : la question reviendra là-bas.</p>';
  }
  if (android && samsung) {
    return '<ol><li>Touchez <b>≡</b>, en bas à droite.</li><li>Puis <b>« Ajouter ' +
      'la page à »</b> › <b>« Écran d’accueil »</b>.</li></ol><p>Ou l’icône ' +
      '<b>⬇</b> de la barre d’adresse, si elle y est. Sinon, avec Chrome :</p>';
  }
  if (android) {
    return '<ol><li>Touchez le menu <b>⋮</b>, en haut à droite.</li><li>Puis ' +
      '<b>« Ajouter à l’écran d’accueil »</b> ou <b>« Installer l’application »</b>.' +
      '</li></ol><p>Pas cette option dans le menu ? La page est ouverte dans une ' +
      'autre application : ouvrez-la dans Chrome.</p>';
  }
  return '<p>Dans la barre d’adresse, touchez l’icône d’installation, ou le menu ' +
    'du navigateur › <b>« Installer Prisme »</b>.</p>';
}

// Poser l'icone : la fenetre du telephone s'il en a une, sinon le geste a la
// main et, au besoin, de quoi sortir du navigateur integre. Rend « done »,
// « again » (toucher encore : la fenetre est prete), « refused », « shown »
// (le geste est affiche) ou « away » (on part vers l'adresse https).
async function doInstall(ui) {
  // Aucun telephone n'installe une page « http » (le lien Wi-Fi du NAS) :
  // on pose l'icone depuis l'adresse https, qui marche aussi hors de chez soi.
  if (location.protocol !== 'https:' && (android || apple)) {
    const d = await getJSON('/api/install');
    if (d && d.secure && d.secure.startsWith('https://')) {
      location.href = d.secure + '/' + selfHash() + '&installer=1';
      return 'away';
    }
  }
  let waited = false;
  if (!offer && !apple && !inApp) {
    // Chrome ne propose d'installer qu'au bout d'un moment : on attend sa
    // fenetre quelques secondes avant de montrer le geste a la main.
    const label = ui.go.textContent;
    ui.go.textContent = 'Un instant…';
    ui.go.disabled = true;
    for (let i = 0; i < 25 && !offer; i++) await new Promise(r => setTimeout(r, 200));
    ui.go.textContent = label;
    ui.go.disabled = false;
    waited = !!offer;
  }
  if (offer && waited) {
    // Arrivee pendant l'attente : le toucher est trop ancien pour l'ouvrir,
    // le suivant l'ouvrira.
    return 'again';
  }
  if (offer) {
    const asked = offer;
    offer = null;
    try {
      await asked.prompt();
    } catch (_) {
      offer = asked;
      return 'again';
    }
    const choice = await asked.userChoice.catch(() => ({}));
    if (choice.outcome === 'accepted') {
      try { localStorage.setItem('prisme-icone', 'posee'); } catch (_) {}
      return 'done';
    }
    return 'refused';
  }
  ui.how.innerHTML = howTo();
  ui.how.hidden = false;
  // Safari lui-meme n'a rien a quitter ; partout ailleurs, la sortie.
  const out = apple && !inApp && !appleOther ? '' : escapeUrl();
  if (out) {
    ui.out.href = out;
    ui.out.textContent = android ? 'Ouvrir dans Chrome' : 'Ouvrir dans Safari';
    ui.out.hidden = false;
  }
  return 'shown';
}

function askInstall() {
  // Deja une application, pas encore de cle, ou « ne plus demander » : rien.
  if (installed || !key || tv) return;
  let said = '';
  try { said = localStorage.getItem('prisme-icone') || ''; } catch (_) {}
  if ((said === 'jamais' || said === 'posee') && !cameToInstall) return;
  // « Non » : on ne redemande pas avant une semaine (a chaque visite, c'etait
  // lassant).
  const later = /^tard:(\\d+)$/.exec(said);
  if (later && Date.now() - Number(later[1]) < 7 * 86400000 && !cameToInstall) return;
  openSheet('install');
}
$('installNo').onclick = () => {
  // « Non » : la question revient a la prochaine visite -- sauf si l'on a
  // coche « Ne plus me le demander ».
  try {
    localStorage.setItem('prisme-icone', $('installNever').checked ? 'jamais' : 'tard:' + Date.now());
  } catch (_) {}
  closeSheet('install');
};
$('installYes').onclick = async () => {
  if ($('installYes').dataset.state === 'ok') { closeSheet('install'); return; }
  const result = await doInstall({go: $('installYes'), how: $('installHow'),
                                  out: $('installOut')});
  if (result === 'done') {
    closeSheet('install');
  } else if (result === 'again') {
    $('installYes').textContent = 'Installer maintenant';
  } else if (result === 'shown') {
    $('installTitle').textContent = 'Pour ajouter l’icône';
    $('installNeverRow').hidden = true;
    $('installNo').hidden = true;
    $('installYes').textContent = 'Compris';
    $('installYes').dataset.state = 'ok';
  }
};

// -- envoyer une demande -----------------------------------------------------------
let askKind = 'demande';
const ASK_HINT = $('askText').placeholder;
const LINK_HINT = 'Collez ici le lien de la vidéo (https://…) : elle arrivera dans ' +
                  'vos favoris sous 24 heures.';
// Les feuilles du bas : chacune ouvre une entree d'historique, pour que
// « Retour » (Android) la baisse au lieu de quitter Prisme.
const SHEETS = ['ask', 'perks', 'install'];
function openSheet(id) {
  if (!$(id).hidden) return;
  $(id).hidden = false;
  if (history.state && history.state.v === 'sheet') history.replaceState({v: 'sheet'}, '');
  else history.pushState({v: 'sheet'}, '');
}
function closeSheet(id) {
  if ($(id).hidden) return;
  $(id).hidden = true;
  if (history.state && history.state.v === 'sheet') history.back();
}
function askOpen() {
  $('askTold').textContent = '';
  $('askTold').className = 'told';
  openSheet('ask');
  setTimeout(() => $('askText').focus(), 60);
}
function askClose() { closeSheet('ask'); }
$('askBtn').onclick = askOpen;
$('askNo').onclick = askClose;
$('ask').onclick = (e) => { if (e.target === $('ask')) askClose(); };
$('askKinds').querySelectorAll('.kind').forEach((b) => {
  // Le bouton ne prend pas le focus : le clavier reste ouvert.
  b.addEventListener('pointerdown', (e) => e.preventDefault());
  b.addEventListener('mousedown', (e) => e.preventDefault());
  b.onclick = () => {
    askKind = b.dataset.kind;
    $('askKinds').querySelectorAll('.kind').forEach((o) => o.classList.toggle('on', o === b));
    $('askText').placeholder = askKind === 'lien' ? LINK_HINT : ASK_HINT;
    $('askText').inputMode = askKind === 'lien' ? 'url' : 'text';
    $('askText').focus();
  };
});
if (!VISITORS) {
  // Le bouton du haut n'envoie plus qu'un lien a telecharger.
  askKind = 'lien';
  $('askTitle').textContent = 'Envoyer un lien';
  $('askText').placeholder = LINK_HINT;
  $('askText').inputMode = 'url';
  $('askBtn').title = 'Envoyer un lien';
  $('askBtn').setAttribute('aria-label', 'Envoyer un lien');
  $('askBtn').querySelector('span').textContent = 'Lien';
}
$('fewAsk').onclick = () => {
  askOpen();
  if (fewText && !$('askText').value) $('askText').value = 'J’aimerais voir : ' + fewText;
};
$('askGo').onclick = async () => {
  const text = $('askText').value.trim();
  const told = $('askTold');
  if (text.length < 2) {
    told.textContent = askKind === 'lien' ? 'Collez le lien de la vidéo.' : 'Écrivez votre demande.';
    told.className = 'told bad';
    return;
  }
  if (askKind === 'lien' && !/https?:\\/\\/\\S+/i.test(text)) {
    told.textContent = 'Collez un lien complet, qui commence par https://';
    told.className = 'told bad';
    return;
  }
  $('askGo').disabled = true;
  $('askGo').textContent = 'Envoi…';
  try {
    const r = await fetch('/api/demande', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}),
      body: JSON.stringify({kind: askKind, text: text})});
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.ok) {
      told.textContent = askKind !== 'lien' ? '✓ Demande envoyée : réponse sous 24 h'
        : d.auto ? '✓ Téléchargement lancé : la vidéo arrive dans vos Favoris'
        : '✓ Reçu : elle sera dans vos favoris sous 24 h';
      if (askKind === 'lien' && d.auto) watchLinks();
      told.className = 'told ok';
      $('askText').value = '';
      setTimeout(askClose, 1600);
    } else {
      told.textContent = d.error || 'L’envoi a échoué, réessayez.';
      told.className = 'told bad';
    }
  } catch (_) {
    told.textContent = 'Pas de connexion : réessayez dans un instant.';
    told.className = 'told bad';
  } finally {
    $('askGo').disabled = false;
    $('askGo').textContent = 'Envoyer';
  }
};

// -- le premier accueil : qui, quels gouts, comment participer, bravo --------
const LIKES = /*LIKES*/[];
const MAIL = /^[^\\s@]+@[^\\s@]+\\.[^\\s@]{2,}$/;
let profile = null, seen = 0, goal = 100, minimum = 30, kept = true;
let prize = 20, friendGoal = 50, friendPrize = 10, sponsor = {};
// Les regles du serveur (`profils.py`) : objectifs, montants, parrainage.
function takeRules(d) {
  seen = d.seen || 0;
  goal = d.goal || goal;
  minimum = d.minimum || minimum;
  prize = d.prize || prize;
  friendGoal = d.friendGoal || friendGoal;
  friendPrize = d.friendPrize || friendPrize;
  if (d.sponsor) sponsor = d.sponsor;
}
let helloStep = 0, editing = false;
const picked = new Set();

const GIFT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5C9.5 3 12 8 12 8s2.5-5 4.5-5a2.5 2.5 0 0 1 0 5"/></svg>';
// Les recompenses, en une ligne fine au-dessus des dossiers.
function paintGift() {
  const bar = $('gift');
  bar.replaceChildren();
  if (!profile) { bar.hidden = true; return; }
  const icon = document.createElement('span');
  icon.className = 'gi';
  icon.innerHTML = GIFT;
  const text = document.createElement('span');
  const thin = document.createElement('span');
  thin.className = 'thin';
  const fill = document.createElement('i');
  fill.style.width = (profile.email ? Math.min(100, 100 * seen / goal) : 0) + '%';
  thin.appendChild(fill);
  const go = document.createElement('span');
  go.className = 'go';
  go.textContent = 'Récompenses ›';
  text.textContent = !profile.email ? prize + ' € offerts'
    : seen >= goal ? 'Bon d’achat en route' : seen + ' / ' + goal + ' vidéos';
  bar.append(icon, text, thin, go);
  bar.hidden = false;
}
$('gift').onclick = () => openPerks();

let giftAt = 0;
async function refreshGift() {
  if (!profile || Date.now() - giftAt < 20000) return;
  giftAt = Date.now();
  const d = await getJSON('/api/profil');
  if (d) { takeRules(d); paintGift(); }
}

// -- les recompenses : le bon d'achat, et le parrainage ------------------------
let shareBase = '';
function paintPerks() {
  const mail = profile && profile.email;
  $('perkTitle').textContent = 'Bon d’achat Amazon de ' + prize + ' €';
  $('perkSub').textContent = !mail
    ? 'Ajoutez votre email : il vous sera envoyé après ' + goal + ' vidéos regardées.'
    : seen >= goal ? 'Objectif atteint : il arrive à ' + mail + '.'
    : seen + ' / ' + goal + ' vidéos regardées — il arrivera à ' + mail + '.';
  $('perkBar').style.width = (mail ? Math.min(100, 100 * seen / goal) : 0) + '%';
  $('perkMail').hidden = !!mail;
  $('friendSub').textContent = friendPrize + ' € en bon d’achat Amazon pour chaque ami ' +
    'qui s’inscrit par votre lien et regarde ' + friendGoal + ' vidéos.' +
    (mail ? '' : ' Ajoutez votre email pour les recevoir.');
  $('friendCount').textContent = String(sponsor.friends || 0);
  $('friendEarned').textContent = ((sponsor.earned || 0) * friendPrize) + ' €';
  $('friendShare').disabled = !sponsor.code;
  paintLockRow();
}
async function openPerks() {
  $('friendTold').textContent = '';
  paintPerks();
  openSheet('perks');
  refreshGift().then(paintPerks);
  loadJobs();
  // L'adresse https, celle qui marche partout : demandee d'avance, le partage
  // doit partir au toucher.
  if (!shareBase) {
    const d = await getJSON('/api/install');
    shareBase = (d && d.secure && d.secure.startsWith('https://')) ? d.secure : location.origin;
  }
}
$('perksClose').onclick = () => closeSheet('perks');
$('perks').onclick = (e) => { if (e.target === $('perks')) closeSheet('perks'); };
$('perksEdit').onclick = () => { $('perks').hidden = true; openHello(0, true); };
$('perkMail').onclick = () => {
  $('perks').hidden = true;
  openHello(0, true);
  setTimeout(() => $('helloMail').focus(), 300);
};
$('friendShare').onclick = async () => {
  if (!sponsor.code) return;
  const url = (shareBase || location.origin) + '/entrer/' + encodeURIComponent(key) +
              '?parrain=' + sponsor.code;
  const told = $('friendTold');
  if (navigator.share) {
    try {
      await navigator.share({title: 'Prisme',
        text: 'Je t’invite sur Prisme : des vidéos sans pub, entre nous.', url});
      told.textContent = '✓ Lien partagé';
      return;
    } catch (e) {
      if (e && e.name === 'AbortError') return;
    }
  }
  try {
    await navigator.clipboard.writeText(url);
    told.textContent = '✓ Lien copié : collez-le dans un message';
  } catch (_) {
    told.textContent = url;
  }
};

function paintPicked() {
  const n = picked.size;
  $('helloPicked').textContent = n ? n + ' choisi' + (n > 1 ? 's' : '') + ' ✓'
                                   : 'Rien de choisi pour l’instant.';
}
function paintChips() {
  const box = $('helloChips');
  box.replaceChildren();
  for (const like of LIKES) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip' + (picked.has(like) ? ' on' : '');
    b.textContent = like;
    b.setAttribute('aria-pressed', String(picked.has(like)));
    b.onclick = () => {
      if (picked.has(like)) picked.delete(like); else picked.add(like);
      b.classList.toggle('on', picked.has(like));
      b.setAttribute('aria-pressed', String(picked.has(like)));
      paintPicked();
    };
    box.appendChild(b);
  }
  paintPicked();
}

function paintBravo() {
  const name = (profile && profile.name) || $('helloName').value.trim();
  const mail = (profile && profile.email) || '';
  $('helloBravo').textContent = 'Bravo ' + name + ', vous y êtes !';
  if (mail) {
    $('helloDeal').textContent = 'Vous faites maintenant partie de la communauté. ' +
      'Regardez ' + goal + ' vidéos sur Prisme (au moins ' + minimum + ' secondes ' +
      'chacune) : votre bon d’achat Amazon de ' + prize + ' € sera envoyé à ' + mail + '.';
    $('helloPrize').textContent = prize + ' €';
    $('helloMeter').hidden = false;
    $('helloSeen').textContent = seen + ' / ' + goal + ' vidéos';
    $('helloBar').style.width = '0';
    setTimeout(() => { $('helloBar').style.width = Math.max(3, Math.min(100, 100 * seen / goal)) + '%'; }, 250);
  } else {
    $('helloDeal').textContent = 'Vous faites maintenant partie de la communauté. ' +
      'Envie du bon d’achat Amazon de ' + prize + ' € ? Ajoutez votre email quand ' +
      'vous voulez, dans « Récompenses », en haut de la page.';
    $('helloMeter').hidden = true;
  }
  $('helloFriends').innerHTML = 'Et parrainez vos amis : <b>' + friendPrize +
    ' € pour chaque ami</b> qui regarde ' + friendGoal + ' vidéos. Votre lien est ' +
    'dans « Récompenses ».';
  $('helloInstall').hidden = installed || !key || !(android || apple);
}

function installDone() {
  $('helloInstallLead').textContent = '✓ C’est fait : l’icône Prisme est sur votre écran d’accueil.';
  $('helloInstallLead').hidden = false;
  for (const id of ['helloInstallGo', 'helloHow', 'helloOut']) $(id).hidden = true;
}
$('helloInstallGo').onclick = async () => {
  const result = await doInstall({go: $('helloInstallGo'), how: $('helloHow'),
                                  out: $('helloOut')});
  if (result === 'done') installDone();
  else if (result === 'again') $('helloInstallGo').textContent = 'Installer maintenant';
  else if (result === 'shown') {
    $('helloInstallGo').hidden = true;
    $('helloInstallLead').hidden = true;
  }
};

function helloShow(step) {
  helloStep = step;
  document.querySelectorAll('#hello section').forEach((el) => {
    el.hidden = Number(el.dataset.step) !== step;
  });
  $('helloDots').querySelectorAll('i').forEach((dot, i) => {
    dot.className = i === step ? 'on' : i < step ? 'done' : '';
  });
  $('helloBack').hidden = step === 0;
  $('helloNext').textContent = step === 5 ? 'C’est parti'
    : editing && step === 1 ? 'Enregistrer' : 'Continuer';
  $('hello').scrollTop = 0;
  if (step === 4) paintPinStep();
  if (step === 5) paintBravo();
}

function openHello(step, edit) {
  editing = !!edit;
  if (profile) {
    $('helloName').value = profile.name || '';
    $('helloMail').value = profile.email || '';
    picked.clear();
    for (const like of profile.likes || []) picked.add(like);
  }
  paintChips();
  $('helloErr').textContent = '';
  $('hello').hidden = false;
  document.body.classList.add('watching');
  helloShow(step);
  // « Retour » : l'etape d'avant (voir popstate). Venu d'une feuille, on
  // prend sa place dans l'historique.
  if (history.state && history.state.v === 'sheet') history.replaceState({v: 'hello'}, '');
  else if (!(history.state && history.state.v === 'hello')) history.pushState({v: 'hello'}, '');
}

function closeHello() {
  $('hello').hidden = true;
  if (history.state && history.state.v === 'hello') history.back();
  document.body.classList.remove('watching');
  try { localStorage.setItem('prisme-accueil', 'fait'); } catch (_) {}
}

function checkWho() {
  const name = $('helloName').value.trim(), mail = $('helloMail').value.trim();
  let trouble = '';
  if (!name) trouble = 'Indiquez un prénom ou un pseudo.';
  else if (mail && !MAIL.test(mail)) trouble = 'Cette adresse email ne semble pas valide.';
  $('helloErr').textContent = trouble;
  if (trouble) (name ? $('helloMail') : $('helloName')).focus();
  return !trouble;
}

async function saveProfile() {
  let parrain = '';
  try { parrain = localStorage.getItem('prisme-parrain') || ''; } catch (_) {}
  const told = {name: $('helloName').value.trim(), email: $('helloMail').value.trim(),
                likes: Array.from(picked), parrain};
  if (!kept) {
    // Ce serveur ne garde pas les profils : la page s'en souvient seule.
    profile = told;
    paintGift();
    return '';
  }
  try {
    const r = await fetch('/api/profil', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}), body: JSON.stringify(told)});
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.ok) {
      profile = d.profile;
      takeRules(d);
      paintGift();
      loadForYou();
      return '';
    }
    return d.error || 'L’enregistrement a échoué, réessayez.';
  } catch (_) {
    return 'Pas de connexion : réessayez dans un instant.';
  }
}

$('helloNext').onclick = async () => {
  if (helloStep === 0) {
    if (checkWho()) helloShow(1);
    return;
  }
  if (helloStep === 1) {
    $('helloNext').disabled = true;
    const trouble = await saveProfile();
    $('helloNext').disabled = false;
    if (trouble) {
      helloShow(0);
      $('helloErr').textContent = trouble;
      return;
    }
    if (editing) { closeHello(); return; }
    helloShow(2);
    return;
  }
  if (helloStep < 5) { helloShow(helloStep + 1); return; }
  closeHello();
  setTimeout(coach, 350);
};
$('helloBack').onclick = () => helloShow(Math.max(0, helloStep - 1));
$('helloName').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); $('helloMail').focus(); }
});
$('helloMail').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); e.target.blur(); $('helloNext').click(); }
});

// -- les preferences : epinglees en haut, et leurs videos en premier ---------
const PIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>';
function markPins() {
  $('pins').querySelectorAll('.pin').forEach((b) => {
    b.classList.toggle('on', shown.v === 'tag' && b.dataset.like === shown.like);
  });
}
function paintPins() {
  const box = $('pins');
  box.replaceChildren();
  if (!pinned.length) { box.hidden = true; return; }
  for (const like of pinned) {
    const b = document.createElement('button');
    b.className = 'pin';
    b.dataset.like = like;
    b.innerHTML = PIN;
    b.append(like);
    b.onclick = () => showTag(like, true);
    box.appendChild(b);
  }
  const edit = document.createElement('button');
  edit.className = 'pin edit';
  edit.textContent = 'Modifier';
  edit.onclick = () => openHello(1, true);
  box.appendChild(edit);
  box.hidden = false;
  markPins();
}
async function loadForYou() {
  pinned = (profile && profile.likes) || [];
  paintPins();
  if (!pinned.length) {
    forYouList = [];
    $('forYou').hidden = true;
    return;
  }
  const d = await getJSON('/api/pourvous');
  forYouList = (d && d.videos) || [];
  const strip = $('forYouStrip');
  strip.replaceChildren();
  forYouList.forEach((v, i) => strip.appendChild(card(videoCard(v, forYouList, i))));
  $('forYou').hidden = !(forYouList.length && (shown.v === 'folders' || shown.v === 'videos'));
}
// Une preference epinglee : toutes ses videos.
async function showTag(like, push) {
  const ticket = ++nav;
  if (asking) { asking.abort(); asking = null; }
  if (push) remember({v: 'tag', like});
  shown = {v: 'tag', like};
  $('q').value = '';
  mark('');
  const d = await getJSON('/api/tag?like=' + encodeURIComponent(like));
  if (ticket !== nav) return;
  const list = (d && d.videos) || [];
  showVideos(list, like + ' — ' + list.length + ' vidéo(s)');
  if (list.length < 6) showFew(like);
}

// -- le doigt sur « Demande », une fois l'accueil fini ----------------------
function coach() {
  scrollTo(0, 0);
  const spot = $('askBtn').getBoundingClientRect();
  if (!spot.width) return;
  const ring = $('coachRing'), bubble = $('coachBubble'), pad = 5;
  ring.style.left = (spot.left - pad) + 'px';
  ring.style.top = (spot.top - pad) + 'px';
  ring.style.width = (spot.width + 2 * pad) + 'px';
  ring.style.height = (spot.height + 2 * pad) + 'px';
  $('coach').hidden = false;
  const wide = bubble.offsetWidth;
  const left = Math.max(16, Math.min(innerWidth - wide - 16, spot.right - wide + 10));
  bubble.style.left = left + 'px';
  bubble.style.top = (spot.bottom + pad + 14) + 'px';
  bubble.style.setProperty('--tail',
    Math.max(14, left + wide - (spot.left + spot.width / 2) - 7) + 'px');
}
$('coachOk').onclick = () => { $('coach').hidden = true; };
$('coachRing').onclick = () => { $('coach').hidden = true; askOpen(); };
$('coach').onclick = (e) => { if (e.target === $('coach')) $('coach').hidden = true; };

// La premiere visite : l'accueil (l'icone y est proposee a la fin). Sinon,
// la question de l'icone, comme avant.
// -- le code de verrouillage, choisi par le visiteur : la discretion ----------
let pinPurpose = '', pinStage = '', pinTyped = '', pinOld = '', pinFirst = '';
let hiddenAt = 0, pinFlag = false;
try { pinFlag = localStorage.getItem('prisme-verrou') === '1'; } catch (_) {}
function setPinFlag(on) {
  pinFlag = on;
  try { localStorage.setItem('prisme-verrou', on ? '1' : ''); } catch (_) {}
}
// Le voile cache la page tant qu'on ne sait pas s'il faut un code. Sans code
// connu sur cet appareil, il se leve vite, quoi qu'il arrive.
if (!pinFlag) setTimeout(() => { if ($('lock').classList.contains('veil')) lockHide(); }, 4000);
const PIN_TEXT = {
  check: ['Prisme est verrouillé', 'Entrez votre code'],
  old: ['Code actuel', 'Entrez d’abord votre code actuel'],
  new: ['Nouveau code', 'Choisissez quatre chiffres'],
  confirm: ['Confirmez', 'Entrez-le une seconde fois'],
};
function paintPinDots() {
  $('pinDots').querySelectorAll('i').forEach((dot, i) => dot.classList.toggle('on', i < pinTyped.length));
}
function pinStageShow(stage, trouble) {
  pinStage = stage;
  pinTyped = '';
  $('lock').classList.remove('veil');
  $('lock').hidden = false;
  $('lockTitle').textContent = PIN_TEXT[stage][0];
  $('lockLead').textContent = PIN_TEXT[stage][1];
  $('lockErr').textContent = trouble || '';
  $('lockCancel').hidden = pinPurpose === 'unlock';
  $('lockForgot').hidden = pinPurpose !== 'unlock';
  paintPinDots();
}
function lockHide() {
  $('lock').hidden = true;
  $('lock').classList.remove('veil');
}
function lockApp() {
  if (!$('lock').hidden && pinPurpose === 'unlock') return;
  if (!video.paused) video.pause();
  pausePoll();
  pinPurpose = 'unlock';
  pinStageShow('check');
}
function pinSetup(purpose) {
  pinPurpose = purpose;
  pinOld = '';
  pinFirst = '';
  pinStageShow(profile && profile.pin ? 'old' : 'new');
}
async function pinPost(told) {
  try {
    const r = await fetch('/api/pin', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}), body: JSON.stringify(told)});
    return await r.json().catch(() => ({ok: false, error: 'Réponse illisible.'}));
  } catch (_) {
    return {ok: false, error: 'Pas de connexion : réessayez.'};
  }
}
function pinWrong(stage, trouble) {
  const dots = $('pinDots');
  dots.classList.remove('shake');
  void dots.offsetWidth;
  dots.classList.add('shake');
  if (navigator.vibrate) navigator.vibrate(80);
  pinStageShow(stage, trouble);
}
function pinChanged() {
  paintPinStep();
  paintLockRow();
}
async function pinDone() {
  const pin = pinTyped;
  if (pinStage === 'check') {
    const d = await pinPost({action: 'check', pin});
    if (d.ok) lockHide(); else pinWrong('check', d.error || 'Code incorrect.');
    return;
  }
  if (pinStage === 'old') {
    pinOld = pin;
    if (pinPurpose !== 'clear') { pinStageShow('new'); return; }
    const d = await pinPost({action: 'clear', old: pin});
    if (!d.ok) { pinWrong('old', d.error || 'Code incorrect.'); return; }
    profile.pin = false;
    setPinFlag(false);
    lockHide();
    pinChanged();
    return;
  }
  if (pinStage === 'new') { pinFirst = pin; pinStageShow('confirm'); return; }
  if (pin !== pinFirst) { pinWrong('new', 'Les deux codes diffèrent : recommencez.'); return; }
  const d = await pinPost({action: 'set', pin, old: pinOld});
  if (!d.ok) {
    pinWrong(profile && profile.pin ? 'old' : 'new', d.error || 'L’enregistrement a échoué.');
    return;
  }
  profile.pin = true;
  setPinFlag(true);
  lockHide();
  pinChanged();
}
function pinKey(digit) {
  if (pinTyped.length >= 4) return;
  pinTyped += digit;
  paintPinDots();
  if (pinTyped.length === 4) setTimeout(pinDone, 150);
}
$('pad').querySelectorAll('button').forEach((b) => {
  b.onclick = () => {
    if (b.dataset.k !== 'del') { pinKey(b.dataset.k); return; }
    pinTyped = pinTyped.slice(0, -1);
    paintPinDots();
  };
});
addEventListener('keydown', (e) => {
  if ($('lock').hidden) return;
  if (e.key.length === 1 && e.key >= '0' && e.key <= '9') pinKey(e.key);
  else if (e.key === 'Backspace') { pinTyped = pinTyped.slice(0, -1); paintPinDots(); }
  e.stopPropagation();
}, true);
document.querySelector('.lockicon').addEventListener('error', (e) => { e.target.hidden = true; });
$('lockCancel').onclick = lockHide;
$('lockForgot').onclick = () => {
  $('lockErr').textContent = VISITORS
    ? 'Demandez à la personne qui vous a invité de retirer votre code.'
    : 'Sur le PC, dans Prisme : ⋯ › Téléphone › Partage à distance › Réglages › « Retirer ».';
};
// Revenu apres une minute ailleurs : le code, de nouveau.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (profile && profile.pin && hiddenAt && Date.now() - hiddenAt > 60000) lockApp();
});
function paintPinStep() {
  const on = !!(profile && profile.pin);
  $('helloPin').textContent = on ? 'Changer mon code' : 'Choisir mon code';
  $('helloPinState').textContent = on ? '✓ Code activé : Prisme le demandera à chaque ouverture.' : '';
  if (helloStep === 4 && !$('hello').hidden) $('helloNext').textContent = on ? 'Continuer' : 'Plus tard';
}
function paintLockRow() {
  const on = !!(profile && profile.pin);
  $('lockState').textContent = on ? 'Activé : demandé à chaque ouverture.'
                                  : 'Un code à 4 chiffres, pour la discrétion.';
  $('lockSet').textContent = on ? 'Changer le code' : 'Choisir un code';
  $('lockClear').hidden = !on;
}
$('helloPin').onclick = () => pinSetup('set');

// -- le son : couper d'un toucher, regler sans bouton de plus -----------------
// Le haut-parleur garde sa place. Un toucher coupe ou rend le son ; un appui
// long (ou glisser vers le haut, vers le bas), le survol a la souris et la
// molette font paraitre un curseur fin, qui s'efface tout seul. Sur iPhone,
// le volume d'une page ne se regle pas : ce sont les boutons du telephone.
const VOL_OK = (() => {
  try { const probe = document.createElement('video'); probe.volume = 0.5;
        return Math.abs(probe.volume - 0.5) < 0.01; } catch (_) { return false; }
})();
const sound = {v: 1, m: false};
try {
  const kept = JSON.parse(localStorage.getItem('prisme-son') || '{}');
  if (typeof kept.v === 'number') sound.v = Math.max(0, Math.min(1, kept.v));
  sound.m = !!kept.m;
} catch (_) {}
let heard = 'a';
const vol = $('vol');
let volOwner = null, volHide = null, volHover = false;
function duelVideo(side) { return $(side === 'a' ? 'duelA' : 'duelB'); }
function applySound() {
  for (const el of [video, $('rateVideo')]) {
    if (VOL_OK) el.volume = sound.v;
    el.muted = sound.m;
  }
  for (const side of ['a', 'b']) {
    const el = duelVideo(side);
    if (VOL_OK) el.volume = sound.v;
    el.muted = sound.m || side !== heard;
  }
  document.querySelectorAll('.snd').forEach((b) => b.classList.toggle('muted', sound.m));
  paintVol();
  dress();
}
function keepSound() {
  try { localStorage.setItem('prisme-son', JSON.stringify(sound)); } catch (_) {}
}
function sayVolume(button) {
  const text = sound.m ? '🔇 Son coupé' : (sound.v < 0.34 ? '🔈 ' : sound.v < 0.67 ? '🔉 ' : '🔊 ') +
    Math.round(sound.v * 100) + ' %';
  if (button && button.closest('#poll')) pollFlash(text); else flash(text);
}
function setVolume(value, button) {
  sound.v = Math.round(Math.max(0, Math.min(1, value)) * 100) / 100;
  // Monter le son le rend ; le descendre a zero, c'est le couper.
  sound.m = sound.v === 0;
  applySound();
  keepSound();
  sayVolume(button);
}
function nudgeVolume(by, button) {
  if (!VOL_OK) { sayPhoneButtons(button); return; }
  setVolume((sound.m ? 0 : sound.v) + by, button);
  if (button) showVol(button, 1400);
}
function toggleMute(say, button) {
  sound.m = !sound.m;
  if (!sound.m && sound.v === 0) sound.v = 0.5;
  applySound();
  keepSound();
  if (say) sayVolume(button);
}
function sayPhoneButtons(button) {
  const text = 'Volume : avec les boutons du téléphone';
  if (button && button.closest('#poll')) pollFlash(text); else flash(text);
}
function paintVol() {
  const level = sound.m ? 0 : sound.v;
  $('volFill').style.height = (level * 100) + '%';
  $('volKnob').style.bottom = (level * 100) + '%';
  $('volPct').textContent = sound.m ? 'coupé' : Math.round(sound.v * 100) + ' %';
  vol.classList.toggle('muted', sound.m);
}
function showVol(button, hideAfter) {
  if (!VOL_OK) return;
  clearTimeout(volHide);
  if (volOwner !== button) {
    // Pose sur la barre du bouton : le curseur suit le plein ecran et le
    // quart de tour de l'image, comme la barre elle-meme.
    button.parentElement.appendChild(vol);
    volOwner = button;
    vol.classList.toggle('below', !!button.closest('.pbar'));
  }
  // Centre sur le bouton, sans deborder de la barre.
  const room = button.parentElement.clientWidth - 50;
  vol.style.left = Math.max(6, Math.min(room, button.offsetLeft + button.offsetWidth / 2 - 22)) +
    'px';
  paintVol();
  vol.classList.add('on');
  if (hideAfter) volHide = setTimeout(hideVol, hideAfter);
}
function hideVol() {
  clearTimeout(volHide);
  if (volHover || volDragging) return;
  vol.classList.remove('on');
}
function volFrom(e) {
  const track = $('volTrack');
  const tall = track.offsetHeight || 1;
  // offsetY : dans le repere du curseur, meme tourne d'un quart de tour.
  const y = typeof e.offsetY === 'number' && e.target === track ? e.offsetY
    : e.clientY - track.getBoundingClientRect().top;
  return 1 - Math.max(0, Math.min(tall, y)) / tall;
}
let volDragging = false;
$('volTrack').addEventListener('pointerdown', (e) => {
  e.preventDefault();
  e.stopPropagation();
  volDragging = true;
  try { $('volTrack').setPointerCapture(e.pointerId); } catch (_) {}
  clearTimeout(volHide);
  setVolume(volFrom(e), volOwner);
});
$('volTrack').addEventListener('pointermove', (e) => {
  if (volDragging) setVolume(volFrom(e), volOwner);
});
function volRelease() {
  if (!volDragging) return;
  volDragging = false;
  volHide = setTimeout(hideVol, 1500);
}
$('volTrack').addEventListener('pointerup', volRelease);
$('volTrack').addEventListener('pointercancel', volRelease);
vol.addEventListener('pointerup', (e) => e.stopPropagation());
vol.addEventListener('click', (e) => e.stopPropagation());
vol.addEventListener('pointerenter', (e) => {
  if (e.pointerType === 'mouse') { volHover = true; clearTimeout(volHide); }
});
vol.addEventListener('pointerleave', (e) => {
  if (e.pointerType !== 'mouse') return;
  volHover = false;
  volHide = setTimeout(hideVol, 500);
});
vol.addEventListener('wheel', (e) => {
  e.preventDefault();
  nudgeVolume(e.deltaY < 0 ? 0.05 : -0.05, volOwner);
}, {passive: false});
// Toucher en dehors : le curseur se range.
document.addEventListener('pointerdown', (e) => {
  if (vol.classList.contains('on') && !vol.contains(e.target) &&
      !(volOwner && volOwner.contains(e.target))) {
    volHover = false;
    hideVol();
  }
}, true);

function soundButton(button) {
  let hold = null, held = false, pressed = false, startY = 0, startV = 0, hoverTimer = null;
  button.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    held = false;
    pressed = true;
    startY = e.clientY;
    startV = sound.m ? 0 : sound.v;
    clearTimeout(hold);
    hold = setTimeout(() => {
      held = true;
      if (!VOL_OK) { sayPhoneButtons(button); return; }
      if (navigator.vibrate) { try { navigator.vibrate(15); } catch (_) {} }
      showVol(button, 0);
    }, 380);
    try { button.setPointerCapture(e.pointerId); } catch (_) {}
  });
  button.addEventListener('pointermove', (e) => {
    if (!pressed) return;
    const moved = startY - e.clientY;
    // Glisser depuis le haut-parleur : le volume suit le doigt, sans attendre.
    if (!held && Math.abs(moved) > 10 && VOL_OK) {
      clearTimeout(hold);
      held = true;
      showVol(button, 0);
    }
    if (held && VOL_OK) setVolume(startV + moved / 130, button);
  });
  const release = () => {
    clearTimeout(hold);
    pressed = false;
    if (held && VOL_OK) volHide = setTimeout(hideVol, 1500);
  };
  button.addEventListener('pointerup', release);
  button.addEventListener('pointercancel', () => { release(); held = true; });
  button.addEventListener('click', (e) => {
    e.stopPropagation();
    // Un appui long a regle le volume : il ne coupe pas le son en plus.
    if (held) { held = false; return; }
    toggleMute(false, button);
  });
  button.addEventListener('contextmenu', (e) => e.preventDefault());
  // A la souris : le survol montre le curseur, la molette le regle.
  button.addEventListener('pointerenter', (e) => {
    if (e.pointerType !== 'mouse') return;
    clearTimeout(hoverTimer);
    hoverTimer = setTimeout(() => showVol(button, 0), 280);
  });
  button.addEventListener('pointerleave', (e) => {
    if (e.pointerType !== 'mouse') return;
    clearTimeout(hoverTimer);
    clearTimeout(volHide);
    volHide = setTimeout(hideVol, 500);
  });
  button.addEventListener('wheel', (e) => {
    e.preventDefault();
    nudgeVolume(e.deltaY < 0 ? 0.05 : -0.05, button);
  }, {passive: false});
}
soundButton($('mute'));
soundButton($('pollMute'));
$('mute').classList.add('snd');

// -- les sondages : noter des videos, ou choisir entre deux ---------------------
const POLL_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2.5"/><path d="m8.5 12 2.3 2.3 4.7-4.8"/></svg>';
const DUEL_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="7.5" height="16" rx="2"/><rect x="13.5" y="4" width="7.5" height="16" rx="2"/></svg>';
const TEXT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/></svg>';
const SCALE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20v-4M9 20v-8M14 20v-11M19 20V5"/></svg>';
function pollIcon(p) {
  return {duel: DUEL_ICON, choix: TEXT_ICON, echelle: SCALE_ICON}[p.kind] || POLL_ICON;
}
function isText(p) { return p.kind === 'choix' || p.kind === 'echelle'; }
let polls = [], poll = null, pollIndex = 0, pollShownAt = 0, pollSending = false;
let pollsLoaded = false, pollsLoading = false, toastTimer = null, toastWait = null;
// Les sondages deja annonces pendant cette visite : la notification revient
// a chaque ouverture de Prisme, et pour chaque sondage arrive entre-temps.
const announced = new Set();

// Les questions conditionnelles : une question « when » ne se pose que si la
// reponse a la question qu'elle cite est l'une de celles attendues.
function applyWhen(p) {
  if (!p.all) p.all = p.items;
  const shown = new Set();
  p.items = p.all.filter((it) => {
    const w = it.when;
    if (w && !(shown.has(w.item) && w.in.includes(p.answers[w.item]))) return false;
    shown.add(it.id);
    return true;
  });
}
function pollAnswered(p) { return p.items.filter((it) => it.id in p.answers).length; }
function pollWhat(p) {
  const n = p.items.length, many = n > 1 ? 's' : '';
  if (p.kind === 'duel') return n + ' duel' + many + ' A ou B';
  if (p.kind === 'choix') return n + ' question' + many;
  if (p.kind === 'echelle') return n + ' question' + many + ', de 0 à 5';
  return n + ' vidéo' + many + ' à noter';
}
async function loadPolls(announce) {
  if (pollsLoading) return;
  pollsLoading = true;
  const d = await getJSON('/api/sondages');
  pollsLoading = false;
  pollsLoaded = true;
  if (!d) return;
  polls = d.surveys || [];
  // Un sondage ouvert a l'ecran garde les reponses deja donnees ici.
  if (poll) {
    const same = polls.find((p) => p.id === poll.id);
    if (same) Object.assign(same.answers, poll.answers);
  }
  polls.forEach(applyWhen);
  paintPollLine();
  if (announce) announcePolls();
}
function checkPolls(ids) {
  if (!pollsLoaded) return;
  const known = new Set(polls.map((p) => p.id));
  if (ids.length !== known.size || ids.some((id) => !known.has(id))) loadPolls(true);
}
function paintPollLine() {
  const line = $('pollLine');
  line.replaceChildren();
  if (!polls.length) { line.hidden = true; return; }
  const p = polls[0];
  const icon = document.createElement('span');
  icon.className = 'pi';
  icon.innerHTML = pollIcon(p);
  const text = document.createElement('span');
  text.className = 'pt';
  const title = document.createElement('b');
  title.textContent = polls.length > 1 ? polls.length + ' sondages vous attendent'
                                       : 'Sondage : ' + p.title;
  const sub = document.createElement('small');
  const done = pollAnswered(p);
  sub.textContent = (polls.length > 1 ? p.title + ' — ' : '') + pollWhat(p) +
    (done ? ' · ' + done + ' / ' + p.items.length + ' faits' : '') +
    (p.reward ? ' · compte pour ' + p.reward + ' vidéos' : '');
  text.append(title, sub);
  const go = document.createElement('span');
  go.className = 'pg';
  go.textContent = done ? 'Reprendre ›' : 'Participer ›';
  line.append(icon, text, go);
  line.hidden = false;
}
$('pollLine').onclick = () => { if (polls.length) openPoll(polls[0].id); };

function announcePolls() {
  const fresh = polls.filter((p) => !announced.has(p.id));
  if (!fresh.length) return;
  clearTimeout(toastWait);
  // Ni sur l'accueil, ni sur le verrou, ni sur une feuille (l'icone, une
  // demande), ni pendant une video : apres.
  if (!$('hello').hidden || !$('lock').hidden || !$('poll').hidden ||
      SHEETS.some((id) => !$(id).hidden) ||
      player.style.display === 'block' || document.hidden) {
    toastWait = setTimeout(announcePolls, 2500);
    return;
  }
  for (const p of polls) announced.add(p.id);
  const p = fresh[0];
  $('toast').querySelector('.tico').innerHTML = pollIcon(p);
  $('toastTitle').textContent = fresh.length > 1 ? fresh.length + ' sondages vous attendent'
    : (pollAnswered(p) ? 'Votre sondage vous attend : ' : 'Nouveau sondage : ') + p.title;
  $('toastSub').textContent = pollWhat(p) + (p.reward ? ' · compte pour ' + p.reward +
    ' vidéos dans vos récompenses' : '');
  $('toastGo').dataset.id = p.id;
  const toast = $('toast');
  toast.hidden = false;
  requestAnimationFrame(() => requestAnimationFrame(() => toast.classList.add('on')));
  if (navigator.vibrate) { try { navigator.vibrate(30); } catch (_) {} }
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, 14000);
}
function hideToast() {
  clearTimeout(toastTimer);
  const toast = $('toast');
  toast.classList.remove('on');
  setTimeout(() => { if (!toast.classList.contains('on')) toast.hidden = true; }, 500);
}
$('toastGo').onclick = () => { hideToast(); openPoll($('toastGo').dataset.id); };
$('toastNo').onclick = hideToast;
// Glisser la notification vers le haut la range, comme celles du telephone.
let toastY = null;
$('toast').addEventListener('pointerdown', (e) => { toastY = e.clientY; });
$('toast').addEventListener('pointerup', (e) => {
  if (toastY !== null && e.clientY - toastY < -25) hideToast();
  toastY = null;
});

function pollSection(id) {
  for (const one of ['pollIntro', 'pollRate', 'pollDuel', 'pollText', 'pollEnd']) {
    $(one).hidden = one !== id;
  }
}
function openPoll(id) {
  const p = polls.find((one) => one.id === id) || polls[0];
  if (!p) return;
  hideToast();
  poll = p;
  $('poll').hidden = false;
  document.body.classList.add('watching');
  if (!(history.state && history.state.v === 'poll')) history.pushState({v: 'poll'}, '');
  showPollIntro();
  schedulePresence();
}
function showPollIntro() {
  const p = poll, duel = p.kind === 'duel', text = isText(p);
  pollSection('pollIntro');
  // Plusieurs sondages : on les voit tous, on choisit celui qu'on fait.
  const pick = $('pollPick');
  pick.replaceChildren();
  pick.hidden = polls.length < 2;
  if (polls.length > 1) {
    const head = document.createElement('small');
    head.textContent = polls.length + ' sondages disponibles';
    pick.appendChild(head);
    polls.forEach((one, i) => {
      const b = document.createElement('button');
      b.className = one.id === p.id ? 'on' : '';
      const t = document.createElement('b');
      t.textContent = (i + 1) + '. ' + (one.title || 'Sondage');
      const sub = document.createElement('small');
      const got = pollAnswered(one);
      sub.textContent = pollWhat(one) + (got ? ' · ' + got + ' / ' + one.items.length + ' faits' : '');
      b.append(t, sub);
      b.onclick = () => { poll = one; showPollIntro(); };
      pick.appendChild(b);
    });
  }
  // Sans video, pas de son a regler.
  $('pollMute').hidden = text;
  $('pollCount').textContent = duel ? 'Duels' : 'Sondage';
  $('pollProg').style.width = (100 * pollAnswered(p) / p.items.length) + '%';
  $('pollKind').innerHTML = pollIcon(p);
  $('pollKind').append({duel: 'Duels — A ou B', choix: 'Sondage — vos réponses',
                        echelle: 'Sondage — votre intérêt'}[p.kind] || 'Sondage — vos notes');
  $('pollTitle').textContent = p.title || (duel ? 'Laquelle préférez-vous ?' : 'Votre avis');
  $('pollMsg').textContent = p.message || '';
  $('pollMsg').hidden = !p.message;
  const facts = $('pollFacts');
  facts.replaceChildren();
  const minutes = Math.max(1, Math.round(p.items.length * (duel ? 25 : text ? 6 : 15) / 60));
  for (const [text, gold] of [[pollWhat(p), false], ['≈ ' + minutes + ' min', false],
      [p.reward ? '+' + p.reward + ' vidéos au compteur' : '', true]]) {
    if (!text) continue;
    const chip = document.createElement('span');
    if (gold) chip.className = 'gold';
    chip.textContent = text;
    facts.appendChild(chip);
  }
  const how = $('pollHow');
  how.replaceChildren();
  // Pour qui le sondage est realise (le magazine), quand Prisme le donne.
  const made = p.source ? 'Sondage réalisé pour ' + p.source + '. ' : '';
  const steps = p.kind === 'choix' ? [
    'Une question à la fois : une idée, une envie, une expérience…',
    p.items.some((x) => x.options) ? 'Touchez la réponse qui vous correspond : la ' +
      'suivante arrive aussitôt.' :
    'Touchez la réponse qui vous correspond (« ' + p.options.join(' », « ') +
      ' ») : la suivante arrive aussitôt.',
    made + 'Vos réponses restent gardées si vous vous arrêtez.',
  ] : p.kind === 'echelle' ? [
    'Une proposition à la fois : une idée, une envie, une pratique…',
    'Dites votre intérêt de 0 (' + p.ends[0].toLowerCase() + ') à 5 (' +
      p.ends[1].toLowerCase() + ') : la suivante arrive aussitôt.',
    made + 'Vos réponses restent gardées si vous vous arrêtez.',
  ] : duel ? [
    'Deux vidéos jouent en même temps, l’une au-dessus de l’autre.',
    'Touchez celle que vous voulez entendre ; avancez dans chacune avec sa barre.',
    'Choisissez « A » ou « B » : le duel suivant arrive aussitôt.',
  ].concat(made ? [made.trim()] : []) : [
    'Une vidéo s’affiche : regardez-en un peu, avancez si vous voulez.',
    'Notez-la de 1 (pas pour moi) à 5 (j’adore) : la suivante arrive aussitôt.',
    made + 'Vos réponses sont gardées : vous pouvez vous arrêter et reprendre plus tard.',
  ];
  steps.forEach((step, i) => {
    const row = document.createElement('div');
    const n = document.createElement('b');
    n.textContent = String(i + 1);
    const t = document.createElement('span');
    t.textContent = step;
    row.append(n, t);
    how.appendChild(row);
  });
  const done = pollAnswered(p);
  $('pollStart').textContent = done ? 'Reprendre (' + done + ' / ' + p.items.length + ')'
                                    : 'Commencer';
}
function firstOpen(p) {
  const i = p.items.findIndex((it) => !(it.id in p.answers));
  return i < 0 ? 0 : i;
}
function nextOpen(p, from) {
  for (let i = from + 1; i < p.items.length; i++) if (!(p.items[i].id in p.answers)) return i;
  for (let i = 0; i <= from; i++) if (!(p.items[i].id in p.answers)) return i;
  return Math.min(from + 1, p.items.length - 1);
}
$('pollStart').onclick = () => { if (poll) { pollIndex = firstOpen(poll); showItem(); } };
$('pollLater').onclick = () => closePoll(false);
$('pollClose').onclick = () => closePoll(false);

function stopPollMedia() {
  for (const el of [$('rateVideo'), $('duelA'), $('duelB')]) {
    el.pause();
    el.removeAttribute('src');
    el.load();
  }
}
function pausePoll() {
  for (const el of [$('rateVideo'), $('duelA'), $('duelB')]) if (!el.paused) el.pause();
}
function closePoll(fromHistory) {
  if ($('poll').hidden) return;
  stopPollMedia();
  $('poll').hidden = true;
  if (player.style.display !== 'block' && $('hello').hidden) {
    document.body.classList.remove('watching');
  }
  if (!fromHistory && history.state && history.state.v === 'poll') history.back();
  poll = null;
  paintPollLine();
  schedulePresence();
}

let pollFlashTimer = null;
function pollFlash(text, where) {
  const box = where || (!$('pollDuel').hidden ? $(heard === 'a' ? 'flashA' : 'flashB')
                                              : $('rateFlash'));
  box.textContent = text;
  box.classList.add('on');
  clearTimeout(pollFlashTimer);
  pollFlashTimer = setTimeout(() => box.classList.remove('on'), 700);
}
function wireSeek(el, bar, now, total) {
  let drag = false;
  const paint = () => {
    const d = el.duration || 0;
    if (!drag) bar.value = d ? Math.round(1000 * el.currentTime / d) : 0;
    now.textContent = clock(drag ? d * bar.value / 1000 : el.currentTime);
    total.textContent = d ? clock(d) : '0:00';
  };
  el.addEventListener('timeupdate', paint);
  el.addEventListener('loadedmetadata', paint);
  el.addEventListener('emptied', paint);
  bar.addEventListener('input', () => { drag = true; paint(); });
  bar.addEventListener('change', () => {
    const d = el.duration || 0;
    if (d) el.currentTime = d * bar.value / 1000;
    drag = false;
    paint();
  });
  // La barre ne compte pas comme un toucher sur l'image.
  bar.parentElement.addEventListener('click', (e) => e.stopPropagation());
}
wireSeek($('rateVideo'), $('rateSeek'), $('rateNow'), $('rateTotal'));
wireSeek($('duelA'), $('seekA'), $('nowA'), $('totA'));
wireSeek($('duelB'), $('seekB'), $('nowB'), $('totB'));
// Un toucher sur l'image : pause ou reprise, comme partout dans Prisme.
$('rateStage').addEventListener('click', () => {
  const el = $('rateVideo');
  if (el.paused) { el.play().catch(() => {}); pollFlash('▶', $('rateFlash')); }
  else { el.pause(); pollFlash('❚❚', $('rateFlash')); }
});
// Le duel : toucher une video la fait entendre ; la toucher encore, pause.
for (const side of ['a', 'b']) {
  const pane = $(side === 'a' ? 'paneA' : 'paneB');
  pane.addEventListener('click', () => {
    const el = duelVideo(side);
    const box = $(side === 'a' ? 'flashA' : 'flashB');
    if (heard !== side) {
      heard = side;
      applySound();
      paintHeard();
      if (el.paused) el.play().catch(() => {});
      pollFlash(sound.m ? 'Son coupé' : '🔊 ' + side.toUpperCase(), box);
      return;
    }
    if (el.paused) { el.play().catch(() => {}); pollFlash('▶', box); }
    else { el.pause(); pollFlash('❚❚', box); }
  });
}
function paintHeard() {
  $('paneA').classList.toggle('heard', heard === 'a');
  $('paneB').classList.toggle('heard', heard === 'b');
}

function paintPollHead() {
  const p = poll;
  $('pollCount').textContent = (p.kind === 'duel' ? 'Duel ' : isText(p) ? 'Question ' : '') +
    (pollIndex + 1) + ' / ' + p.items.length;
  $('pollProg').style.width = (100 * pollAnswered(p) / p.items.length) + '%';
}
function showItem() {
  const p = poll, it = p.items[pollIndex];
  if (!it) return;
  paintPollHead();
  pollShownAt = Date.now();
  $('rateErr').textContent = '';
  $('duelErr').textContent = '';
  const given = p.answers[it.id];
  $('textErr').textContent = '';
  $('textNote').hidden = true;
  noteFor = null;
  if (isText(p)) {
    pollSection('pollText');
    $('textNum').textContent = 'Question ' + (pollIndex + 1) + ' sur ' + p.items.length;
    $('textQ').textContent = it.text;
    $('textDetail').textContent = it.detail || '';
    $('textDetail').hidden = !it.detail;
    // La carte rejoue son entree a chaque question.
    const card = $('textCard');
    card.style.animation = 'none';
    void card.offsetWidth;
    card.style.animation = '';
    const choice = p.kind === 'choix';
    $('textOpts').hidden = !choice;
    $('textScaleBox').hidden = choice;
    if (choice) {
      const box = $('textOpts');
      box.replaceChildren();
      (it.options || p.options).forEach((label, i) => {
        const b = document.createElement('button');
        b.dataset.v = String(i);
        const n = document.createElement('i');
        n.textContent = String(i + 1);
        b.append(n, label);
        b.onclick = () => ((it.precise || []).includes(i) ? askNote(i) : answerPoll(i));
        box.appendChild(b);
      });
    } else {
      $('textLow').textContent = '0 = ' + p.ends[0];
      $('textHigh').textContent = '5 = ' + p.ends[1];
    }
    const box = choice ? $('textOpts') : $('textScale');
    box.classList.toggle('picked', given !== undefined);
    box.querySelectorAll('button').forEach((b) => {
      b.classList.toggle('on', Number(b.dataset.v) === given);
    });
    $('textBack').disabled = pollIndex === 0;
    return;
  }
  if (p.kind === 'notes') {
    pollSection('pollRate');
    const el = $('rateVideo');
    el.src = withKey('/video/' + it.v.id);
    $('rateName').textContent = it.v.name;
    applySound();
    el.play().catch(() => {});
    $('rateStars').classList.toggle('picked', !!given);
    $('rateStars').querySelectorAll('button').forEach((b) => {
      b.classList.toggle('on', Number(b.dataset.n) === given);
    });
    $('rateBack').disabled = pollIndex === 0;
  } else {
    pollSection('pollDuel');
    heard = 'a';
    for (const side of ['a', 'b']) {
      const el = duelVideo(side);
      el.src = withKey('/video/' + it[side].id);
      $(side === 'a' ? 'nameA' : 'nameB').textContent = it[side].name;
      $(side === 'a' ? 'paneA' : 'paneB').classList.remove('won');
    }
    applySound();
    paintHeard();
    for (const side of ['a', 'b']) duelVideo(side).play().catch(() => {});
    $('duelPicks').classList.toggle('picked', !!given);
    $('duelPicks').querySelectorAll('button').forEach((b) => {
      b.classList.toggle('on', b.dataset.side === given);
    });
    $('duelBack').disabled = pollIndex === 0;
  }
}
// Une reponse a preciser : la case de texte s'ouvre, l'envoi attend le texte.
let noteFor = null;
function askNote(i) {
  noteFor = i;
  const box = $('textOpts');
  box.classList.add('picked');
  box.querySelectorAll('button').forEach((b) => b.classList.toggle('on', Number(b.dataset.v) === i));
  $('textErr').textContent = '';
  $('textNoteIn').value = '';
  $('textNote').hidden = false;
  $('textNoteIn').focus();
}
$('textNoteGo').onclick = () => {
  const note = $('textNoteIn').value.trim();
  if (!note) { $('textErr').textContent = 'Précisez votre réponse pour la valider.'; return; }
  if (noteFor !== null) answerPoll(noteFor, note);
};
async function answerPoll(value, note) {
  if (pollSending || !poll) return;
  const p = poll, it = p.items[pollIndex], duel = p.kind === 'duel', text = isText(p);
  const err = duel ? $('duelErr') : text ? $('textErr') : $('rateErr');
  const box = duel ? $('duelPicks') : p.kind === 'choix' ? $('textOpts')
    : p.kind === 'echelle' ? $('textScale') : $('rateStars');
  // La valeur d'un bouton : son cote, son numero (notes), sa place (texte).
  const valueOf = (b) => duel ? b.dataset.side : text ? Number(b.dataset.v) : Number(b.dataset.n);
  pollSending = true;
  err.textContent = '';
  box.classList.add('picked');
  box.querySelectorAll('button').forEach((b) => {
    b.classList.toggle('on', valueOf(b) === value);
  });
  if (duel) $(value === 'a' ? 'paneA' : 'paneB').classList.add('won');
  let d;
  try {
    const r = await fetch('/api/sondage', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}),
      body: JSON.stringify({survey: p.id, item: it.id, value, note: note || '',
                            seconds: (Date.now() - pollShownAt) / 1000})});
    d = await r.json().catch(() => ({}));
    if (!r.ok) d.ok = false;
  } catch (_) {
    d = {ok: false, error: 'Pas de connexion : réessayez dans un instant.'};
  }
  pollSending = false;
  if (poll !== p) return;
  if (!d.ok) {
    err.textContent = d.error || 'L’envoi a échoué, réessayez.';
    const before = p.answers[it.id];
    box.classList.toggle('picked', before !== undefined);
    box.querySelectorAll('button').forEach((b) => {
      b.classList.toggle('on', valueOf(b) === before);
    });
    $('paneA').classList.remove('won');
    $('paneB').classList.remove('won');
    return;
  }
  p.answers[it.id] = value;
  applyWhen(p);
  paintPollHead();
  if (d.done) { setTimeout(() => { if (poll === p) finishPoll(d); }, 500); return; }
  setTimeout(() => {
    if (poll !== p) return;
    pollIndex = nextOpen(p, pollIndex);
    showItem();
  }, duel ? 600 : text ? 320 : 380);
}
$('rateStars').querySelectorAll('button').forEach((b) => {
  b.onclick = () => answerPoll(Number(b.dataset.n));
});
$('duelPicks').querySelectorAll('button').forEach((b) => {
  b.onclick = () => answerPoll(b.dataset.side);
});
$('rateBack').onclick = () => { if (pollIndex > 0) { pollIndex -= 1; showItem(); } };
$('duelBack').onclick = () => { if (pollIndex > 0) { pollIndex -= 1; showItem(); } };
$('textBack').onclick = () => { if (pollIndex > 0) { pollIndex -= 1; showItem(); } };
$('textScale').querySelectorAll('button').forEach((b) => {
  b.onclick = () => answerPoll(Number(b.dataset.v));
});

function finishPoll(d) {
  const p = poll;
  stopPollMedia();
  pollSection('pollEnd');
  $('pollCount').textContent = 'Terminé';
  $('pollProg').style.width = '100%';
  polls = polls.filter((one) => one.id !== p.id);
  $('pollThanks').textContent = p.kind === 'duel'
    ? 'Vos choix aident à décider quelles vidéos ajouter à Prisme.'
    : isText(p) ? 'Vos réponses aident à vous proposer ce qui vous plaît vraiment.'
    : 'Vos notes aident à choisir les prochaines vidéos de Prisme.';
  const reward = d.reward || 0;
  $('pollGain').hidden = !reward;
  $('pollGain').textContent = '+' + reward + ' vidéos comptées pour vos récompenses';
  if (typeof d.seen === 'number') {
    seen = d.seen;
    if (d.goal) goal = d.goal;
  }
  const mail = profile && profile.email;
  $('pollMeter').hidden = !mail || !reward;
  if (mail && reward) {
    $('pollSeen').textContent = Math.min(seen, goal) + ' / ' + goal + ' vidéos';
    $('pollPrize').textContent = prize + ' €';
    const before = Math.max(0, seen - reward);
    $('pollBar').style.transition = 'none';
    $('pollBar').style.width = Math.min(100, 100 * before / goal) + '%';
    setTimeout(() => {
      $('pollBar').style.transition = '';
      $('pollBar').style.width = Math.max(3, Math.min(100, 100 * seen / goal)) + '%';
    }, 350);
  }
  $('pollDone').textContent = polls.length ? 'Le sondage suivant' : 'Retour à Prisme';
  paintGift();
  paintPollLine();
}
$('pollDone').onclick = () => {
  if (polls.length) { openPoll(polls[0].id); return; }
  closePoll(false);
};
// Au clavier (un ordinateur) : 1 a 5 notent, A et B choisissent.
addEventListener('keydown', (e) => {
  if ($('poll').hidden || !poll || !$('lock').hidden) return;
  if (e.key === 'Escape') { e.preventDefault(); closePoll(false); return; }
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    e.preventDefault();
    nudgeVolume(e.key === 'ArrowUp' ? 0.05 : -0.05, $('pollMute'));
    return;
  }
  if (e.key === ' ') { e.preventDefault(); return; }
  if (!$('pollText').hidden && poll.kind === 'echelle' && e.key >= '0' && e.key <= '5') {
    answerPoll(Number(e.key));
  } else if (!$('pollText').hidden && poll.kind === 'choix' && e.key >= '1' &&
             Number(e.key) <= (poll.items[pollIndex].options || poll.options).length) {
    answerPoll(Number(e.key) - 1);
  } else if (!$('pollRate').hidden && e.key >= '1' && e.key <= '5') answerPoll(Number(e.key));
  else if (!$('pollDuel').hidden && (e.key === 'a' || e.key === 'b')) answerPoll(e.key);
  else if (e.key === 'm') toggleMute(true, $('pollMute'));
});
applySound();

// -- les missions : « Video a la demande » ------------------------------------
let jobs = [], job = null, jobChunk = 8 * 1024 * 1024, jobEmail = '', sending = null;
function euros(n) { return n + ' €'; }
function megas(bytes) {
  return bytes >= 1024 ** 3 ? (bytes / 1024 ** 3).toFixed(1).replace('.', ',') + ' Go'
                            : Math.max(1, Math.round(bytes / 1024 ** 2)) + ' Mo';
}
const JOB_STATES = {attente: 'En cours d’examen', validee: '✓ Validée — votre bon arrive',
                    payee: '✓ Validée — bon envoyé', refusee: 'Refusée'};
async function loadJobs() {
  const d = await getJSON('/api/missions');
  if (!d) return;
  jobs = d.missions || [];
  jobEmail = d.email || '';
  if (d.chunk) jobChunk = d.chunk;
  paintJobsCard();
  if (!$('jobs').hidden) {
    if (job) { job = jobs.find((one) => one.id === job.id) || null; }
    if (job && !$('jobDetail').hidden) paintJob(); else paintJobs();
  }
}
function paintJobsCard() {
  const open = jobs.filter((one) => !one.full);
  $('jobsCard').hidden = !jobs.length;
  const best = open.reduce((top, one) => Math.max(top, one.price), 0);
  $('jobsSub').textContent = open.length
    ? open.length + ' mission' + (open.length > 1 ? 's' : '') + ' en ce moment' +
      (best ? ', jusqu’à ' + euros(best) + ' en bon d’achat Amazon' : '') +
      ' : filmez, envoyez, recevez votre bon.'
    : 'Les missions en cours sont complètes : de nouvelles arrivent bientôt.';
}
function openJobs(id) {
  $('perks').hidden = true;
  $('jobs').hidden = false;
  document.body.classList.add('watching');
  if (history.state && history.state.v === 'sheet') history.replaceState({v: 'jobs'}, '');
  else if (!(history.state && history.state.v === 'jobs')) history.pushState({v: 'jobs'}, '');
  if (id) { job = jobs.find((one) => one.id === id) || null; }
  if (job) showJob(); else showJobs();
  loadJobs();
  schedulePresence();
}
function closeJobs(fromHistory) {
  if ($('jobs').hidden) return true;
  if (sending && !confirm('Une vidéo est en cours d’envoi : l’arrêter ?')) {
    if (fromHistory) history.pushState({v: 'jobs'}, '');
    return false;
  }
  stopSending();
  $('jobs').hidden = true;
  job = null;
  if (player.style.display !== 'block' && $('hello').hidden && $('poll').hidden) {
    document.body.classList.remove('watching');
  }
  if (!fromHistory && history.state && history.state.v === 'jobs') history.back();
  schedulePresence();
  return true;
}
$('jobsOpen').onclick = () => openJobs();
$('jobsClose').onclick = () => {
  if (!$('jobDetail').hidden) { if (!sending || confirm('Une vidéo est en cours d’envoi : l’arrêter ?')) { stopSending(); showJobs(); } return; }
  closeJobs(false);
};
function showJobs() {
  job = null;
  $('jobsList').hidden = false;
  $('jobDetail').hidden = true;
  $('jobsBar').textContent = 'Vidéo à la demande';
  paintJobs();
}
function paintJobs() {
  const mail = jobEmail || (profile && profile.email) || '';
  $('jobsLead').replaceChildren();
  $('jobsLead').append('Réalisez une mission et envoyez votre vidéo : une fois validée, ' +
    'vous recevez un bon d’achat Amazon' + (mail ? ' à ' : '.'));
  if (mail) {
    const b = document.createElement('b');
    b.textContent = mail;
    $('jobsLead').append(b, '.');
  }
  const box = $('jobsCards');
  box.replaceChildren();
  for (const one of jobs) {
    const card = document.createElement('button');
    card.className = 'jcard';
    const top = document.createElement('div');
    top.className = 'jtop';
    const title = document.createElement('b');
    title.textContent = one.title;
    const price = document.createElement('span');
    price.className = 'jprice';
    price.textContent = euros(one.price);
    top.append(title, price);
    const text = document.createElement('p');
    text.textContent = one.brief;
    card.append(top, text);
    const last = one.mine[0];
    if (last || one.full) {
      const chip = document.createElement('span');
      chip.className = 'jchip ' + (last ? last.state : 'full');
      chip.textContent = last ? JOB_STATES[last.state] : 'Complète';
      card.appendChild(chip);
    }
    card.onclick = () => { job = one; showJob(); };
    box.appendChild(card);
  }
  $('jobsEmpty').hidden = !!jobs.length;
}
function showJob() {
  $('jobsList').hidden = true;
  $('jobDetail').hidden = false;
  $('jobsBar').textContent = '‹ Toutes les offres';
  $('jobTold').textContent = '';
  $('jobTold').className = 'told';
  paintJob();
  $('jobDetail').scrollTop = 0;
}
$('jobsBar').onclick = () => {
  if (!$('jobDetail').hidden && (!sending || confirm('Une vidéo est en cours d’envoi : l’arrêter ?'))) {
    stopSending();
    showJobs();
  }
};
function paintJob() {
  if (!job) return showJobs();
  $('jobPrice').textContent = euros(job.price) + ' en bon d’achat';
  $('jobTitle').textContent = job.title;
  $('jobBrief').textContent = job.brief || 'Pas de consigne particulière.';
  const mail = jobEmail || (profile && profile.email) || '';
  $('jobNote').replaceChildren();
  $('jobNote').append((job.site ? 'Vidéo réalisée pour le site ' + job.site + '. ' : '') +
    'Une fois la mission validée, votre bon d’achat Amazon de ' + euros(job.price) +
    ' est envoyé à ');
  const b = document.createElement('b');
  b.textContent = mail || 'votre email (à ajouter dans votre profil)';
  $('jobNote').append(b, '.');
  const mine = $('jobMine');
  mine.replaceChildren();
  for (const one of job.mine) {
    const row = document.createElement('div');
    const chip = document.createElement('span');
    chip.className = 'jchip ' + one.state;
    chip.textContent = JOB_STATES[one.state] || one.state;
    const when = document.createElement('span');
    when.textContent = 'Envoyée le ' + new Date(one.at * 1000).toLocaleDateString('fr-FR') +
      ' · ' + megas(one.size);
    row.append(chip, when);
    if (one.note) {
      const note = document.createElement('small');
      note.textContent = one.note;
      row.appendChild(note);
    }
    mine.appendChild(row);
  }
  const pick = $('jobPick');
  pick.hidden = !!sending;
  pick.disabled = job.full;
  pick.textContent = job.full ? 'Mission complète' : job.mine.length ? 'Envoyer une autre vidéo'
                                                                    : 'Envoyer ma vidéo';
}
$('jobPick').onclick = () => {
  const mail = jobEmail || (profile && profile.email) || '';
  if (!mail) {
    $('jobTold').textContent = 'Ajoutez d’abord votre email : c’est là qu’arrivera votre bon.';
    $('jobTold').className = 'told bad';
    setTimeout(() => {
      if (closeJobs(false)) setTimeout(() => { openHello(0, true); $('helloMail').focus(); }, 350);
    }, 1400);
    return;
  }
  $('jobFile').value = '';
  $('jobFile').click();
};
$('jobFile').addEventListener('change', () => {
  const file = $('jobFile').files && $('jobFile').files[0];
  if (file) sendVideo(file);
});
function stopSending() {
  if (sending) { sending.stop = true; if (sending.ctrl) sending.ctrl.abort(); }
  sending = null;
  $('jobProg').hidden = true;
}
$('jobCancel').onclick = () => {
  if (!confirm('Arrêter l’envoi de cette vidéo ?')) return;
  stopSending();
  $('jobTold').textContent = 'Envoi arrêté.';
  $('jobTold').className = 'told';
  paintJob();
};
function paintSend(have, size) {
  const part = size ? have / size : 0;
  $('jobBar').style.width = Math.max(2, 100 * part) + '%';
  $('jobProgText').textContent = 'Envoi : ' + Math.floor(100 * part) + ' % — ' + megas(have) +
    ' / ' + megas(size) + ' · gardez Prisme ouvert';
}
async function postJSON(url, payload) {
  try {
    const r = await fetch(url, {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}), body: JSON.stringify(payload)});
    return await r.json().catch(() => ({ok: false, error: 'Réponse illisible.'}));
  } catch (_) {
    return {ok: false, error: 'Pas de connexion : réessayez dans un instant.'};
  }
}
async function sendVideo(file) {
  const target = job;
  if (!target || sending) return;
  const told = $('jobTold');
  told.textContent = '';
  told.className = 'told';
  const begun = await postJSON('/api/mission', {mission: target.id, size: file.size,
                                                name: file.name, type: file.type});
  if (!begun.ok) {
    told.textContent = begun.error || 'L’envoi n’a pas pu commencer.';
    told.className = 'told bad';
    return;
  }
  const mine = sending = {stop: false, ctrl: null};
  $('jobPick').hidden = true;
  $('jobProg').hidden = false;
  let have = begun.have || 0, misses = 0;
  const chunk = begun.chunk || jobChunk;
  paintSend(have, file.size);
  while (have < file.size && !mine.stop) {
    let d = null;
    mine.ctrl = new AbortController();
    try {
      const r = await fetch('/api/mission/morceau?id=' + encodeURIComponent(begun.id) +
        '&debut=' + have, {method: 'POST', signal: mine.ctrl.signal,
        headers: headers({'Content-Type': 'application/octet-stream'}),
        body: file.slice(have, Math.min(file.size, have + chunk))});
      d = await r.json().catch(() => null);
    } catch (_) {
      d = null;
    }
    if (mine.stop) return;
    if (d && typeof d.have === 'number' && (d.ok || d.retry)) {
      have = d.have;
      misses = 0;
      paintSend(have, file.size);
      if (d.done) break;
      continue;
    }
    if (d && d.error) {
      told.textContent = d.error;
      told.className = 'told bad';
      stopSending();
      paintJob();
      return;
    }
    // Le reseau a decroche : on reprend la ou l'on en etait, un peu plus tard.
    misses += 1;
    if (misses > 8) {
      told.textContent = 'La connexion ne tient pas : réessayez avec un meilleur réseau (Wi-Fi).';
      told.className = 'told bad';
      stopSending();
      paintJob();
      return;
    }
    $('jobProgText').textContent = 'Connexion perdue : nouvel essai…';
    await new Promise((done) => setTimeout(done, 1500 * misses));
  }
  if (mine.stop) return;
  sending = null;
  $('jobProg').hidden = true;
  told.textContent = '✓ Vidéo envoyée : elle va être examinée. Le suivi est juste au-dessus.';
  told.className = 'told ok';
  if (navigator.vibrate) { try { navigator.vibrate([30, 60, 30]); } catch (_) {} }
  await loadJobs();
}
addEventListener('beforeunload', (e) => {
  if (sending) { e.preventDefault(); e.returnValue = ''; }
});

// -- en ligne, et (si on l'accepte) ou l'on est -----------------------------
function describeView() {
  if (!$('poll').hidden && poll) return 'répond au sondage « ' + poll.title + ' »';
  if (!$('jobs').hidden) return job ? 'regarde la mission « ' + job.title + ' »'
                                    : 'regarde les missions';
  if (player.style.display === 'block') return 'regarde une vidéo';
  if (shown.v === 'folder') return 'dans « ' + (shown.name || 'un dossier') + ' »';
  if (shown.v === 'search') return 'cherche « ' + shown.q + ' »';
  if (shown.v === 'favs') return 'dans ses Favoris';
  if (shown.v === 'videos') return 'parcourt toutes les vidéos';
  if (shown.v === 'tag') return 'dans « ' + shown.like + ' » (épinglé)';
  if (shown.v === 'shelf') return 'dans le rayon « ' + shown.name + ' »';
  return 'parcourt les dossiers';
}
async function presence() {
  if (!VISITORS) return;
  clearTimeout(presenceTimer);
  if (document.hidden || !key) return;
  const view = describeView();
  try {
    const r = await fetch('/api/ici', {method: 'POST',
      headers: headers({'Content-Type': 'application/json'}), body: JSON.stringify({view})});
    const d = await r.json().catch(() => null);
    // Un sondage envoye pendant la visite : il s'annonce tout de suite.
    if (d && Array.isArray(d.sondages)) checkPolls(d.sondages);
  } catch (_) {}
  presenceTimer = setTimeout(presence, 20000);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) presence(); });
$('lockSet').onclick = () => pinSetup('set');
$('lockClear').onclick = () => pinSetup('clear');

async function welcome() {
  if (!VISITORS) {
    // Ni accueil ni recompenses : le code, s'il y en a un, puis l'icone.
    const d = await getJSON('/api/profil');
    profile = (d && d.profile) || {pin: false};
    if (profile.pin) {
      setPinFlag(true);
      lockApp();
    } else {
      if (pinFlag) setPinFlag(false);
      lockHide();
    }
    setTimeout(askInstall, cameToInstall ? 300 : 1200);
    return;
  }
  const d = await getJSON('/api/profil?ouverture=1');
  if (!d) { lockHide(); return; }
  profile = d.profile;
  seen = d.seen || 0;
  goal = d.goal || goal;
  takeRules(d);
  kept = d.kept !== false;
  let done = '';
  try { done = localStorage.getItem('prisme-accueil') || ''; } catch (_) {}
  if (profile) {
    try { localStorage.setItem('prisme-accueil', 'fait'); } catch (_) {}
  }
  if (profile && profile.pin) {
    setPinFlag(true);
    lockApp();
  } else {
    if (pinFlag) setPinFlag(false);
    lockHide();
  }
  paintGift();
  loadForYou();
  presence();
  // Les sondages en attente : rappeles a chaque ouverture (la notification
  // attend que l'accueil ou le verrou soient leves).
  loadPolls(true);
  loadJobs();
  if (!profile && !(done === 'fait' && !kept)) {
    if (givenVideo) { helloLater = true; return; }
    openHello(0);
    // Le clavier d'un telephone cacherait l'explication : seulement au PC.
    if (!android && !apple) setTimeout(() => $('helloName').focus(), 400);
    return;
  }
  // Arrive du lien Wi-Fi ou d'une autre appli pour poser l'icone : la
  // question tout de suite (l'installation, elle, attend toujours un toucher).
  setTimeout(askInstall, cameToInstall ? 300 : 1200);
}
welcome();

// -- la tele : une telecommande, pas de doigt ------------------------------
// Les fleches vont a la carte voisine dans leur direction ; OK ouvre ; dans
// le lecteur, OK met en pause, gauche et droite reculent ou avancent de dix
// secondes, haut montre la barre. « Retour » est pose par l'application
// Android, qui appelle prismeBack() : vrai si la page a su revenir en arriere.
if (tv) {
  video.tabIndex = -1;
  // Le nombre de vignettes par ligne (1 a 5) et le mur : gardes par la tele.
  const kept = (name, fallback) => {
    try { return localStorage.getItem(name) || fallback; } catch (_) { return fallback; }
  };
  const keep = (name, value) => { try { localStorage.setItem(name, value); } catch (_) {} };
  const MAX_COLS = 10;
  let cols = Math.min(MAX_COLS, Math.max(1, parseInt(kept('prisme-tv-colonnes', '3'), 10) || 3));
  // Une barre compacte : des icones plutot que des mots (le de rouge du PC
  // pour le hasard), et le logo seul a la place du lettrage PRISME.
  const ICON = (path) => '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" '
    + 'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
    + 'aria-hidden="true">' + path + '</svg>';
  const tvBar = document.createElement('div');
  tvBar.id = 'tvBar';
  tvBar.innerHTML = '<button id="tvLess" aria-label="Moins par ligne">−</button>'
    + '<span class="cols" id="tvCols"></span>'
    + '<button id="tvMore" aria-label="Plus par ligne">+</button>'
    + '<button id="tvRang" aria-label="Affichage en rangées">'
    + ICON('<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/>')
    + '</button>'
    + '<button id="tvMur" aria-label="Mur">'
    + ICON('<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/>'
           + '<rect x="3" y="13" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>')
    + '</button>'
    + '<button id="tvHasard" aria-label="Hasard" class="de"><svg viewBox="0 0 24 24" width="24" '
    + 'height="24" aria-hidden="true"><rect x="2" y="2" width="20" height="20" rx="5" fill="#e5484d"/>'
    + '<circle cx="8" cy="8" r="1.9" fill="#fff"/><circle cx="16" cy="8" r="1.9" fill="#fff"/>'
    + '<circle cx="12" cy="12" r="1.9" fill="#fff"/><circle cx="8" cy="16" r="1.9" fill="#fff"/>'
    + '<circle cx="16" cy="16" r="1.9" fill="#fff"/></svg></button>'
    + '<button id="tvTri"></button><span id="tvKind"></span>';
  document.querySelector('header').appendChild(tvBar);
  const logo = document.querySelector('#home img');
  if (logo) { logo.src = '/icon-192.png'; logo.className = 'tvlogo'; }
  // Le P de Prisme : photos <-> videos, comme sur le PC. On arrive sur les dossiers
  // de l'autre collection ; « Retour » et l'onglet Dossiers gardent leur sens.
  function paintKind() {
    $('tvKind').textContent = kind === 'photo' ? '🖼  Photos' : '🎬  Vidéos';
    $('tabVideos').textContent = kind === 'photo' ? 'Photos' : 'Vidéos';
    $('tvMur').hidden = kind === 'photo';
    $('tvTri').hidden = kind === 'photo';
    document.documentElement.dataset.kind = kind;
  }
  $('home').onclick = async () => {
    const d = await getJSON('/api/photos');
    if (!d || !d.photos) { crumb.textContent = 'Pas de photos sur ce serveur.'; return; }
    kind = kind === 'photo' ? 'video' : 'photo';
    try { localStorage.setItem('prisme-kind', kind); } catch (_) {}
    paintKind();
    resetFolders();
    every.round += 1;
    Object.assign(every, {loaded: 0, total: -1, list: []});
    rowsBox.replaceChildren();
    grid.replaceChildren();
    showFolders(true);
  };
  paintKind();
  // « Hasard » : des videos tirees dans toute la bibliotheque ; ⏩ en tire d'autres.
  $('tvHasard').onclick = async () => {
    const d = await getJSON('/api/random?n=20');
    const list = (d && d.videos) || [];
    if (list.length) play(list, 0, true);
  };
  // « Tri » : chaque appui passe a l'ordre suivant, dans l'onglet Vidéos.
  const SORTS = [['', 'par dossier'], ['taille', 'par taille'], ['duree', 'par durée'],
                 ['recent', 'récentes'], ['nom', 'par nom']];
  let sortAt = Math.max(0, SORTS.findIndex(([s]) => s === kept('prisme-tv-tri', '')));
  const paintSort = () => { $('tvTri').textContent = '⇅ ' + SORTS[sortAt][1]; };
  every.sort = SORTS[sortAt][0];
  paintSort();
  $('tvTri').onclick = () => {
    sortAt = (sortAt + 1) % SORTS.length;
    every.sort = SORTS[sortAt][0];
    keep('prisme-tv-tri', every.sort);
    paintSort();
    showAllVideos(true);
  };
  function paintLayout() {
    document.documentElement.dataset.cols = String(cols);
    $('tvCols').textContent = String(cols);
    document.documentElement.style.setProperty('--cols', String(cols));
    $('tvLess').disabled = cols <= 1;
    $('tvMore').disabled = cols >= MAX_COLS;
    const here = document.activeElement;
    if (here && here.matches('main .card')) here.scrollIntoView({block: 'nearest'});
    refreshPeeks();
  }
  function setCols(n) {
    cols = Math.min(MAX_COLS, Math.max(1, n));
    keep('prisme-tv-colonnes', String(cols));
    paintLayout();
  }
  $('tvLess').onclick = () => setCols(cols - 1);
  $('tvMore').onclick = () => setCols(cols + 1);
  // « tvMur », pas « tvWall » : c'est l'id du mur lui-même, et son style plein
  // écran s'appliquait au bouton, qui recouvrait toute la page de la télé.
  $('tvMur').onclick = () => openWall();

  // L'affichage en rangées, comme Netflix : un dossier par ligne, son nom puis
  // ses videos qu'on fait defiler vers la droite. Le bouton bascule.
  // Trois vues des dossiers, au bouton : la grille ; « Prime Video » (la video
  // choisie en grand en haut, les rangees dessous) ; « Lignes » (un dossier par
  // ligne, quatre lignes par ecran, sans titres sous les vignettes).
  // Au doigt, pas de « Prime Video » : sa grande image suit le focus, qu'un
  // toucher ne promene pas (il ouvre la video).
  const MODES = tactile ? ['', 'lignes'] : ['', 'prime', 'lignes'];
  let rowsMode = kept('prisme-tv-rangees', '');
  if (rowsMode === '1') rowsMode = 'prime';
  if (rowsMode === 'netflix') rowsMode = 'lignes';
  if (!MODES.includes(rowsMode)) rowsMode = '';
  const rowsOnNow = () => rowsMode !== '';
  const rowsBox = document.createElement('div');
  rowsBox.id = 'tvRows';
  rowsBox.hidden = true;
  shelf.after(rowsBox);
  const watcher = new IntersectionObserver((seen) => {
    for (const s of seen) {
      if (!s.isIntersecting) continue;
      watcher.unobserve(s.target);
      fillRow(s.target);
    }
  }, {rootMargin: '600px 0px'});
  async function fillRow(row) {
    const f = row._folder, strip = row.querySelector('.strip');
    if (f.rayon) {
      const d = await getJSON('/api/folders?rayon=' + encodeURIComponent(f.name) + '&start=0&count=40');
      for (const g of (d && d.folders) || []) strip.appendChild(card(folderCard(g)));
    } else {
      const d = await getJSON('/api/folder?id=' + encodeURIComponent(f.id));
      const all = (d && d.videos) || [];
      const list = all.slice(0, 40);
      list.forEach((v, i) => strip.appendChild(card(videoCard(v, list, i))));
      if (all.length > list.length) {
        strip.appendChild(card({shot: '', title: 'Tout voir', badge: '…',
          note: f.count + ' vidéo(s)', go: () => openFolder(f.id, f.name, true)}));
      }
    }
  }
  async function buildRows() {
    rowsBox.replaceChildren();
    const d = await getJSON('/api/folders?start=0&count=2000');
    for (const f of (d && d.folders) || []) {
      if (f.id === 'telecharges') continue;
      const row = document.createElement('section');
      row.className = 'row';
      row._folder = f;
      const h = document.createElement('h3');
      h.textContent = f.name + '  ·  ' + f.count;
      const strip = document.createElement('div');
      strip.className = 'strip';
      row.append(h, strip);
      rowsBox.appendChild(row);
      watcher.observe(row);
    }
  }
  // En haut, la video choisie en grand : son image, puis apres deux secondes
  // et demie son apercu qui joue (sans le son), comme une bande-annonce.
  const hero = document.createElement('div');
  hero.id = 'tvHero';
  hero.hidden = true;
  // Deux images : la nouvelle se pose en fondu sur l'ancienne, qui ne s'efface
  // qu'ensuite (pas de passage au noir d'une video a l'autre).
  hero.innerHTML = '<img alt="" decoding="async"><img alt="" decoding="async">'
    + '<video muted loop playsinline></video><div class="txt"><h2></h2><p></p></div>';
  document.body.appendChild(hero);
  const heroImgs = Array.from(hero.querySelectorAll('img')), heroVid = hero.querySelector('video');
  let heroPic = 0;
  function heroPicture(url) {
    heroPic += 1;
    const ticket = heroPic;
    const cur = hero.querySelector('img.on');
    const next = heroImgs.find((x) => x !== cur) || heroImgs[0];
    if (!url) { for (const x of heroImgs) x.classList.remove('on'); return; }
    const show = () => {
      if (ticket !== heroPic) return;
      // La derniere arrivee passe devant (avant la video, qui reste dessus).
      hero.insertBefore(next, heroVid);
      next.classList.add('on');
      for (const x of heroImgs) if (x !== next) x.classList.remove('on');
    };
    next.classList.remove('on');
    next.onerror = () => { if (ticket === heroPic) for (const x of heroImgs) x.classList.remove('on'); };
    next.onload = show;
    next.src = url;
    // Deja en memoire : le chargement est fini avant meme d'etre attendu.
    if (next.complete && next.naturalWidth) show();
  }
  const info = document.createElement('div');
  info.id = 'tvInfo';
  info.hidden = true;
  info.innerHTML = '<h2></h2><p></p>';
  document.body.appendChild(info);
  heroVid.disableRemotePlayback = true;
  let heroTimer = 0, heroId = '';
  // Les infos d'une carte, rangees : dossier · duree · definition.
  function details(el) {
    const row = el.closest('.row');
    const note = ((el.querySelector('.note') || {}).textContent || '').split(' · ');
    const quality = note.find((x) => /[0-9]+p$/.test(x)) || '';
    return [row ? row._folder.name : '', (el.querySelector('.badge') || {}).textContent || '',
            quality].filter(Boolean).join('   •   ');
  }
  function heroShow(el) {
    const id = el.dataset.preview;
    hero.querySelector('h2').textContent = (el.querySelector('.label') || {}).textContent || '';
    hero.querySelector('p').textContent = details(el);
    if (id === heroId) return;
    heroId = id;
    clearTimeout(heroTimer);
    // L'apercu en cours s'arrete sur son image et s'efface en fondu ; sa source
    // ne part qu'au lancement du suivant. Ses rappels sont coupes : une video
    // encore en chargement ne doit pas repartir par-dessus la nouvelle carte.
    heroVid.onloadedmetadata = null;
    heroVid.onplaying = null;
    heroVid.classList.remove('on');
    heroVid.pause();
    heroPicture(id ? withKey('/thumb/' + id + '?l=1') : '');
    if (!id) { heroVid.removeAttribute('src'); heroVid.load(); return; }
    heroTimer = setTimeout(() => {
      if (kind === 'photo') return;
      heroVid.onloadedmetadata = () => {
        // Un moment pris au hasard dans la video, pas son generique.
        if (heroVid.duration > 30) heroVid.currentTime = heroVid.duration * (0.15 + Math.random() * 0.6);
        heroVid.play().catch(() => {});
      };
      heroVid.onplaying = () => heroVid.classList.add('on');
      heroVid.src = withKey('/video/' + id);
    }, 250);
  }
  function heroStop() {
    clearTimeout(heroTimer);
    heroId = '';
    heroVid.pause(); heroVid.removeAttribute('src'); heroVid.load();
    heroVid.classList.remove('on');
  }
  addEventListener('focusin', () => {
    const here = document.activeElement;
    const inRows = rowsMode === 'prime' && view === views.folders && here && here.closest('#tvRows .card');
    const html = document.documentElement;
    html.classList.toggle('immerse', !!inRows);
    html.classList.toggle('nfx', !!inRows && rowsMode === 'netflix');
    hero.hidden = !inRows;
    if (!inRows) { heroStop(); info.hidden = true; rowsBox.style.transform = ''; return; }
    heroShow(here);
    const row = here.closest('.row');
    if (rowsMode === 'netflix') {
      // Netflix : la rangee choisie en haut, la video choisie en grande carte
      // a gauche (son apercu y joue), les suivantes en affiches ; dessous, son
      // titre ; en bas, le debut de la rangee suivante.
      hero.hidden = true; heroStop();
      for (const r of rowsBox.children) {
        r.classList.toggle('cur', r === row);
        r.classList.toggle('next', r === row.nextElementSibling);
      }
      for (const c of rowsBox.querySelectorAll('.card.big')) if (c !== here) c.classList.remove('big');
      here.classList.add('big');
      const strip = here.closest('.strip');
      requestAnimationFrame(() => {
        strip.scrollTo({left: here.offsetLeft - strip.offsetLeft - 6, behavior: 'smooth'});
        rowsBox.style.transform = 'translateY(' + Math.round(innerHeight * 0.1 - row.offsetTop) + 'px)';
      });
      info.querySelector('h2').textContent = (here.querySelector('.label') || {}).textContent || '';
      info.querySelector('p').textContent = details(here);
      info.hidden = false;
    } else {
      info.hidden = true;
      rowsBox.style.transform = '';
      // Prime Video : la rangee choisie se cale juste sous l'image du haut.
      setTimeout(() => scrollTo({top: Math.max(0, row.offsetTop - innerHeight * 0.7 - 4),
                                 behavior: 'smooth'}), 0);
    }
  });
  function applyRows() {
    const on = rowsOnNow() && view === views.folders;
    if (on) shelf.hidden = true;
    rowsBox.hidden = !on;
    document.documentElement.classList.toggle('lignes', on && rowsMode === 'lignes');
    if (!on) {
      hero.hidden = true; heroStop(); info.hidden = true; rowsBox.style.transform = '';
      document.documentElement.classList.remove('immerse', 'nfx');
    }
    $('tvRang').classList.toggle('on', rowsOnNow());
    $('tvRang').innerHTML = rowsMode === 'lignes'
      ? ICON('<line x1="3" y1="5" x2="21" y2="5"/><line x1="3" y1="10" x2="21" y2="10"/>'
             + '<line x1="3" y1="15" x2="21" y2="15"/><line x1="3" y1="20" x2="21" y2="20"/>')
      : rowsMode === 'prime'
        ? ICON('<rect x="3" y="3" width="18" height="8" rx="1.5"/><rect x="3" y="13" width="18" height="3" rx="1"/>'
               + '<rect x="3" y="18" width="18" height="3" rx="1"/>')
        : ICON('<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/>');
    $('tvRang').setAttribute('aria-label', rowsMode === 'lignes' ? 'Vue en lignes'
      : rowsMode === 'prime' ? 'Vue Prime Video' : 'Vue en grille');
    if (on && !rowsBox.childElementCount) buildRows();
  }
  const baseReveal = reveal;
  reveal = (target) => { baseReveal(target); applyRows(); };
  $('tvRang').onclick = () => {
    rowsMode = MODES[(MODES.indexOf(rowsMode) + 1) % MODES.length];
    keep('prisme-tv-rangees', rowsMode);
    if (rowsOnNow() && view !== views.folders) showFolders(true);
    else { shelf.hidden = rowsOnNow() ? true : view !== views.folders; applyRows(); }
  };
  applyRows();

  // Comme sur le PC : une fine barre de progression toujours en bas de
  // l'image, et le temps restant en bas a droite.
  const tvLine = document.createElement('div');
  tvLine.id = 'tvLine';
  tvLine.innerHTML = '<span></span>';
  const tvLeft = document.createElement('div');
  tvLeft.id = 'tvLeft';
  player.append(tvLine, tvLeft);
  const paintLine = () => {
    const d = video.duration || 0;
    tvLine.firstChild.style.width = (d ? 100 * video.currentTime / d : 0) + '%';
    tvLeft.textContent = d ? '−' + clock(Math.max(0, d - video.currentTime)) : '';
  };
  video.addEventListener('timeupdate', paintLine);
  video.addEventListener('loadedmetadata', paintLine);
  video.addEventListener('emptied', paintLine);
  // Au doigt : un bouton « Retour » en haut a gauche (le mur, ou la liste), et
  // chaque toucher montre la barre quelques secondes.
  if (tactile) {
    const back = document.createElement('button');
    back.className = 'tvBack';
    back.textContent = '← Retour';
    back.onclick = (e) => { e.stopPropagation(); history.back(); };
    player.appendChild(back);
    player.addEventListener('pointerdown', () => showBar(), true);
  }

  // -- le mur : N videos en tout, comme sur le PC ---------------------------
  // Chaque case est independante : sa video, ses precedentes, sa suivante.
  // Elles viennent du dossier ouvert, sinon de toute la bibliotheque, tirees
  // sans remise. La case choisie a le son et un cadre blanc.
  const SHAPES = [['vertical', 'Verticales'], ['horizontal', 'Horizontales'], ['', 'Toutes']];
  let wallN = Math.min(5, Math.max(2, parseInt(kept('prisme-tv-mur-n', '3'), 10) || 3));
  let wallShape = kept('prisme-tv-mur-forme', 'vertical');
  if (!SHAPES.some(([s]) => s === wallShape)) wallShape = 'vertical';
  let wallFolder = '', wallPanes = [], wallAt = 0, wallQueue = [], wallSeen = new Set();
  let wallAsking = null, wallPaused = false, wallRound = 0;
  const tvWall = document.createElement('div');
  tvWall.id = 'tvWall';
  tvWall.hidden = true;
  document.body.appendChild(tvWall);
  const wallBar = document.createElement('div');
  wallBar.className = 'bar';
  wallBar.hidden = true;
  wallBar.innerHTML = '<button data-a="less" aria-label="Moins de vidéos">−</button>'
    + '<span class="n"></span><button data-a="more" aria-label="Plus de vidéos">+</button>'
    + '<button data-a="shape"></button><button data-a="folder"></button><button data-a="close">Fermer</button>';
  wallBar.querySelector('[data-a=less]').onclick = () => setWallN(wallN - 1);
  wallBar.querySelector('[data-a=more]').onclick = () => setWallN(wallN + 1);
  wallBar.querySelector('[data-a=shape]').onclick = () => {
    const at = SHAPES.findIndex(([s]) => s === wallShape);
    wallShape = SHAPES[(at + 1) % SHAPES.length][0];
    keep('prisme-tv-mur-forme', wallShape);
    restartWall();
  };
  // « Dossier » : les prochaines videos du mur viennent du dossier de la case
  // choisie ; un second appui rend toute la bibliotheque.
  wallBar.querySelector('[data-a=folder]').onclick = () => {
    const pane = wallPanes[wallAt];
    if (wallFolder) wallFolder = '';
    else if (pane && pane.entry && pane.entry.fid) wallFolder = pane.entry.fid;
    else { flash('Dossier inconnu'); return; }
    wallRound += 1;
    wallQueue = [];
    wallAsking = null;
    wallSeen = new Set(pane && pane.entry ? [pane.entry.id] : []);
    paintWallBar();
    flash(wallFolder ? 'Dans ce dossier' : 'Tous les dossiers');
  };
  wallBar.querySelector('[data-a=close]').onclick = () => closeWall();
  const wallOpen = () => !tvWall.hidden;
  function paintWallBar() {
    wallBar.querySelector('.n').textContent = String(wallN);
    wallBar.querySelector('[data-a=less]').disabled = wallN <= 2;
    wallBar.querySelector('[data-a=more]').disabled = wallN >= 5;
    wallBar.querySelector('[data-a=folder]').setAttribute('aria-pressed', wallFolder ? 'true' : 'false');
    wallBar.querySelector('[data-a=shape]').textContent =
      SHAPES.find(([s]) => s === wallShape)[1];
    wallBar.querySelector('[data-a=folder]').textContent =
      wallFolder ? '📁 Même dossier ✓' : '📁 Même dossier';
  }
  function wallGrid() {
    // Des verticales, ou peu de videos : une seule rangee. Des horizontales a
    // quatre ou cinq : deux rangees, sinon elles seraient minuscules.
    const rows = wallShape === 'horizontal' && wallN >= 4 ? 2 : 1;
    const per = Math.ceil(wallN / rows);
    tvWall.style.gridTemplateColumns = 'repeat(' + per + ', 1fr)';
    tvWall.style.gridTemplateRows = 'repeat(' + rows + ', 1fr)';
  }
  async function wallNext() {
    // La reserve : vingt videos d'avance, jamais deux fois la meme.
    if (!wallQueue.length) {
      if (!wallAsking) {
        const round = wallRound;
        wallAsking = getJSON('/api/random?n=20&forme=' + encodeURIComponent(wallShape)
          + (wallFolder ? '&dossier=' + encodeURIComponent(wallFolder) : ''))
          .then((d) => {
            if (round !== wallRound) return;
            let fresh = ((d && d.videos) || []).filter((v) => !wallSeen.has(v.id));
            // Un petit dossier, tout vu : on recommence un tour.
            if (!fresh.length && d && d.videos && d.videos.length) {
              wallSeen = new Set();
              fresh = d.videos;
            }
            for (const v of fresh) { wallSeen.add(v.id); wallQueue.push(v); }
          })
          .finally(() => { wallAsking = null; });
      }
      await wallAsking;
    }
    return wallQueue.shift() || null;
  }
  function paneLoad(pane, entry) {
    const v = pane.video;
    pane.entry = entry;
    pane.name.textContent = entry ? entry.name : '';
    if (!entry) { v.removeAttribute('src'); v.load(); return; }
    v.src = withKey('/video/' + entry.id);
    v.muted = pane !== wallPanes[wallAt];
    v.addEventListener('loadedmetadata', () => {
      if (v.duration > 60) v.currentTime = v.duration * 0.1;
      // Une télé qui refuse le son sans geste : la case part en muet plutôt
      // que de rester figée.
      if (!wallPaused) v.play().catch(() => { v.muted = true; v.play().catch(() => {}); });
    }, {once: true});
  }
  async function paneForward(pane) {
    // Une case avance : la suivante de son historique, sinon une nouvelle.
    if (pane.at < pane.history.length - 1) {
      pane.at += 1;
      paneLoad(pane, pane.history[pane.at]);
      return;
    }
    const round = wallRound;
    const entry = await wallNext();
    if (round !== wallRound || !entry) return;
    pane.history.push(entry);
    pane.at = pane.history.length - 1;
    paneLoad(pane, entry);
  }
  function paneBack(pane) {
    if (pane.at <= 0) return;
    pane.at -= 1;
    paneLoad(pane, pane.history[pane.at]);
  }
  function makePane() {
    const el = document.createElement('div');
    el.className = 'pane';
    const v = document.createElement('video');
    v.playsInline = true; v.preload = 'metadata'; v.disableRemotePlayback = true;
    const name = document.createElement('div');
    name.className = 'name';
    el.append(v, name);
    const pane = {el, video: v, name, history: [], at: -1, entry: null, misses: 0};
    v.addEventListener('ended', () => paneForward(pane));
    v.addEventListener('playing', () => { pane.misses = 0; });
    // Une video illisible ici : la suivante, sans s'acharner.
    v.addEventListener('error', () => { if (++pane.misses < 4) paneForward(pane); });
    if (tactile) {
      el.addEventListener('click', () => paneBig(pane));
      const ctl = document.createElement('div');
      ctl.className = 'ctl';
      ctl.innerHTML = '<button data-a="sound" aria-label="Le son ici">🔊</button>'
        + '<button data-a="next" aria-label="Suivante dans cette case">⏭</button>';
      ctl.addEventListener('click', (e) => e.stopPropagation());
      ctl.querySelector('[data-a=sound]').onclick = () => selectPane(wallPanes.indexOf(pane));
      ctl.querySelector('[data-a=next]').onclick = () => { paneForward(pane); tellNames(); };
      el.appendChild(ctl);
    }
    return pane;
  }
  function selectPane(i) {
    wallAt = Math.max(0, Math.min(wallPanes.length - 1, i));
    wallPanes.forEach((p, k) => {
      p.el.classList.toggle('on', k === wallAt);
      p.video.muted = k !== wallAt;
    });
    tellNames();
  }
  let namesTimer = 0;
  function tellNames() {
    tvWall.classList.add('told');
    clearTimeout(namesTimer);
    namesTimer = setTimeout(() => tvWall.classList.remove('told'), 2500);
  }
  function stopPanes() {
    for (const p of wallPanes) {
      p.video.pause(); p.video.removeAttribute('src'); p.video.load();
    }
  }
  function restartWall() {
    // Nouveau nombre, nouvelle forme : on garde les cases qui restent.
    wallRound += 1;
    wallQueue = [];
    wallAsking = null;
    const keepN = wallShape === tvWall.dataset.shape ? Math.min(wallN, wallPanes.length) : 0;
    for (const p of wallPanes.slice(keepN)) {
      p.video.pause(); p.video.removeAttribute('src'); p.video.load(); p.el.remove();
    }
    wallPanes = wallPanes.slice(0, keepN);
    tvWall.dataset.shape = wallShape;
    const gone = tvWall.querySelector('.empty');
    if (gone) gone.remove();
    while (wallPanes.length < wallN) {
      const pane = makePane();
      tvWall.insertBefore(pane.el, wallBar);
      wallPanes.push(pane);
    }
    wallGrid();
    paintWallBar();
    selectPane(Math.min(wallAt, wallN - 1));
    const round = wallRound;
    // Les cases demarrent l'une apres l'autre : six ouvertures a la fois
    // figeaient le partage, sur le PC deja.
    (async () => {
      for (const p of wallPanes) {
        if (round !== wallRound) return;
        if (!p.entry) await paneForward(p);
        await new Promise((done) => setTimeout(done, 300));
      }
      if (round === wallRound && wallPanes.every((p) => !p.entry)) {
        const none = document.createElement('div');
        none.className = 'empty';
        none.textContent = 'Aucune vidéo de cette forme ici. ' + (tactile ? '☰' : '↑')
          + ' pour en choisir une autre.';
        tvWall.insertBefore(none, wallBar);
      }
    })();
  }
  function setWallN(n) {
    wallN = Math.min(5, Math.max(2, n));
    keep('prisme-tv-mur-n', String(wallN));
    restartWall();
  }
  function openWall() {
    if (wallOpen()) return;
    wallFolder = shown.v === 'folder' ? shown.id : '';
    wallSeen = new Set();
    wallPaused = false;
    for (const p of wallPanes) p.el.remove();
    wallPanes = [];
    wallAt = 0;
    delete tvWall.dataset.shape;
    tvWall.hidden = false;
    if (!wallBar.isConnected) tvWall.appendChild(wallBar);
    if (tactile) history.pushState(Object.assign({}, shown, {wall: 1}), '');
    restartWall();
    refreshPeeks();
  }
  function closeWall() {
    if (!wallOpen()) return;
    wallRound += 1;
    stopPanes();
    for (const p of wallPanes) p.el.remove();
    wallPanes = [];
    wallBar.hidden = true;
    tvWall.hidden = true;
    const first = firstCard();
    if (first) first.focus({preventScroll: true});
    refreshPeeks();
  }
  let wallBarTimer = 0;
  // Au doigt, le temps de lire et de toucher : la barre reste plus longtemps.
  const wallBarMs = tactile ? 15000 : 6000;
  function showWallBar() {
    wallBar.hidden = false;
    const here = document.activeElement;
    if (!tactile && !wallBar.contains(here)) {
      const b = Array.from(wallBar.querySelectorAll('button')).find((x) => !x.disabled);
      if (b) b.focus();
    }
    clearTimeout(wallBarTimer);
    wallBarTimer = setTimeout(hideWallBar, wallBarMs);
  }
  function hideWallBar() {
    clearTimeout(wallBarTimer);
    wallBar.hidden = true;
    if (wallBar.contains(document.activeElement)) document.activeElement.blur();
  }
  function wallKey(e) {
    // Rend vrai si la touche a servi au mur.
    const k = e.key, here = document.activeElement;
    if (!wallBar.hidden && wallBar.contains(here)) {
      clearTimeout(wallBarTimer);
      wallBarTimer = setTimeout(hideWallBar, wallBarMs);
      if (k === 'ArrowLeft' || k === 'ArrowRight') {
        const all = Array.from(wallBar.querySelectorAll('button')).filter((b) => !b.disabled);
        const next = nearest(here, all, k);
        if (next) next.focus();
        return true;
      }
      if (k === 'ArrowDown' || k === 'ArrowUp') { hideWallBar(); return true; }
      if (k === 'Enter') { here.click(); return true; }
      return false;
    }
    const pane = wallPanes[wallAt];
    if (k === 'ArrowLeft') selectPane(wallAt - 1);
    else if (k === 'ArrowRight') selectPane(wallAt + 1);
    else if (k === 'ArrowUp') showWallBar();
    else if (k === 'ArrowDown' || k === 'MediaFastForward' || k === 'MediaTrackNext') {
      if (pane) { paneForward(pane); tellNames(); }
    } else if (k === 'MediaRewind' || k === 'MediaTrackPrevious') {
      if (pane) { paneBack(pane); tellNames(); }
    } else if (k === 'MediaPlayPause') {
      wallPaused = !wallPaused;
      for (const p of wallPanes) {
        if (wallPaused) p.video.pause();
        else if (p.entry) p.video.play().catch(() => {});
      }
      flash(wallPaused ? '❚❚' : '▶');
    } else if (k === 'Enter') {
      paneBig(pane);
    } else return false;
    return true;
  }
  function paneBig(pane) {
    // Cette video en grand ; « Retour » rend le mur.
    if (!pane || !pane.entry) return;
    for (const p of wallPanes) p.video.pause();
    const at = pane.video.currentTime;
    tvWall.hidden = true;
    // Hasard : la suivante existe (⏭), et reste dans le dossier si le mur y est.
    play([pane.entry], 0, true);
    if (wallFolder) keepFolder(true);
    video.addEventListener('loadedmetadata', () => { video.currentTime = at; },
                           {once: true});
  }
  // Au doigt : toucher une case la met en grand ; sur chaque case, 🔊 (le son
  // ici) et ⏭ (la suivante dans cette case) ; en haut, « Retour » et ☰ (la
  // barre du mur). Le mur prend une place dans l'historique : le bouton
  // retour de la tablette le ferme, sans quitter Prisme.
  function leaveWall() {
    if (history.state && history.state.wall) history.back();
    else closeWall();
  }
  if (tactile) {
    const top = document.createElement('div');
    top.className = 'wtop';
    top.innerHTML = '<button data-a="back">← Retour</button><button data-a="menu" aria-label="Réglages du mur">☰</button>';
    top.querySelector('[data-a=back]').onclick = () => leaveWall();
    top.querySelector('[data-a=menu]').onclick = () => {
      if (wallBar.hidden) showWallBar(); else hideWallBar();
    };
    tvWall.appendChild(top);
    wallBar.querySelector('[data-a=close]').onclick = () => leaveWall();
    wallBar.addEventListener('pointerdown', () => {
      clearTimeout(wallBarTimer);
      wallBarTimer = setTimeout(hideWallBar, wallBarMs);
    });
    addEventListener('popstate', (e) => {
      if (e.state && e.state.wall) return;
      if (!wallOpen() && !wallPanes.length) return;
      tvWall.hidden = false;
      closeWall();
    });
  }
  // Le lecteur se ferme sur le mur : celui-ci reprend.
  new MutationObserver(() => {
    if (player.style.display === 'block' || !wallPanes.length || !tvWall.hidden) return;
    tvWall.hidden = false;
    if (!wallPaused) for (const p of wallPanes) if (p.entry) p.video.play().catch(() => {});
  }).observe(player, {attributes: true, attributeFilter: ['style']});

  // -- les apercus : la video sous la vignette, muette, en boucle -----------
  // Seule la vignette choisie s'anime, apres un instant : on ne lance rien en
  // defilant.
  const peeking = new Set();
  function peekOn(card) {
    if (kind === 'photo' || peeking.has(card) || !card.dataset.preview || !card.isConnected) return;
    const frame = card.querySelector('.frame');
    if (!frame) return;
    peeking.add(card);
    const v = document.createElement('video');
    v.className = 'peek';
    v.muted = true; v.loop = true; v.playsInline = true; v.preload = 'metadata';
    // Sans quoi la WebView pose son icone « caster » sur chaque apercu.
    v.disableRemotePlayback = true;
    v.addEventListener('loadedmetadata', () => {
      // Le debut est souvent un generique : on part du cinquieme.
      if (v.duration > 30) v.currentTime = v.duration * 0.2;
      v.play().catch(() => {});
    }, {once: true});
    v.addEventListener('playing', () => v.classList.add('on'), {once: true});
    v.addEventListener('error', () => peekOff(card), {once: true});
    v.src = withKey('/video/' + card.dataset.preview);
    frame.appendChild(v);
  }
  function peekOff(card) {
    if (!peeking.delete(card)) return;
    const v = card.querySelector('video.peek');
    if (!v) return;
    v.pause(); v.removeAttribute('src'); v.load(); v.remove();
  }
  let peekTimer = 0;
  function refreshPeeks() {
    clearTimeout(peekTimer);
    const quick = document.documentElement.classList.contains('nfx');
    peekTimer = setTimeout(() => {
      const here = document.activeElement;
      let want = [];
      // Au doigt, rien n'est « choisi » : pas d'apercu (toucher ouvre la video).
      if (!tactile && player.style.display !== 'block' && !layer() && !document.hidden && !wallOpen()
          && here && here.matches('main .card[data-preview]')
          && (!here.closest('#tvRows') || document.documentElement.classList.contains('nfx'))) {
        want = [here];
      }
      for (const c of Array.from(peeking)) if (!want.includes(c)) peekOff(c);
      for (const c of want) peekOn(c);
    }, quick ? 120 : 500);
  }
  addEventListener('focusin', refreshPeeks);
  addEventListener('scroll', refreshPeeks, {passive: true});
  document.addEventListener('visibilitychange', refreshPeeks);
  // Le lecteur s'ouvre ou se ferme : les apercus s'arretent, ou reprennent.
  new MutationObserver(refreshPeeks).observe(player, {attributes: true,
                                                      attributeFilter: ['style']});
  const visible = (el) => el.offsetParent !== null;
  // Ce qui est par-dessus tout prend la telecommande : le code, une feuille.
  const layer = () => (!$('lock').hidden ? $('lock')
    : SHEETS.map($).find((el) => !el.hidden) || null);
  const browsing = () => {
    const top = layer();
    return Array.from(top ? top.querySelectorAll('button, input, textarea')
      : document.querySelectorAll('header button, #q, main .card, main button'))
      .filter((el) => visible(el) && !el.disabled);
  };
  const barButtons = () => Array.from($('obot').querySelectorAll('button')).filter(visible);
  // La premiere carte a l'ecran : la grille des dossiers, cachee, garde les
  // siennes pour le retour.
  const firstCard = () => Array.from(document.querySelectorAll('main .card')).find(visible);
  function nearest(from, all, dir) {
    const a = from.getBoundingClientRect();
    const ax = a.left + a.width / 2, ay = a.top + a.height / 2;
    let best = null, bestScore = Infinity;
    for (const el of all) {
      if (el === from) continue;
      const b = el.getBoundingClientRect();
      const dx = b.left + b.width / 2 - ax, dy = b.top + b.height / 2 - ay;
      let ahead, aside;
      if (dir === 'ArrowRight') { if (b.left < a.right - 4) continue; ahead = dx; aside = dy; }
      else if (dir === 'ArrowLeft') { if (b.right > a.left + 4) continue; ahead = -dx; aside = dy; }
      else if (dir === 'ArrowDown') { if (b.top < a.bottom - 4) continue; ahead = dy; aside = dx; }
      else { if (b.bottom > a.top + 4) continue; ahead = -dy; aside = dx; }
      const score = ahead + Math.abs(aside) * 2;
      if (score < bestScore) { bestScore = score; best = el; }
    }
    return best;
  }
  // Un appui : la page glisse jusqu'a la carte. Touche maintenue : on suit sans
  // glisser (chaque glissade repartirait de zero et la page resterait en retard).
  function go(el, held) {
    if (!el) return;
    el.focus({preventScroll: true});
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollIntoView({block: 'nearest', inline: 'nearest',
                       behavior: held || calm ? 'auto' : 'smooth'});
    if (el.matches('main .card')) topUp();
  }
  let barTimer = 0;
  function showBar() {
    player.classList.add('tvbar');
    clearTimeout(barTimer);
    barTimer = setTimeout(() => {
      // Au doigt, le bouton touche garde le focus : la barre part quand meme.
      if (tactile || !$('obot').contains(document.activeElement)) player.classList.remove('tvbar');
    }, 4000);
  }
  const ARROWS = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
  let lastMediaKey = 0;
  addEventListener('keydown', (e) => {
    const k = e.key, here = document.activeElement;
    if (player.style.display === 'block' && $('lock').hidden) {
      showBar();
      const inBar = $('obot').contains(here);
      if (k.startsWith('Media')) {
        const now = Date.now();
        if (e.repeat || now - lastMediaKey < 400) {
          e.preventDefault(); e.stopImmediatePropagation(); return;
        }
        lastMediaKey = now;
      }
      let done = true;
      if (k === 'MediaPlayPause' || (k === 'Enter' && !inBar)) toggle();
      else if (k === 'MediaFastForward' || k === 'MediaTrackNext' || k === 'ChannelUp') step(1);
      else if (k === 'MediaRewind' || k === 'MediaTrackPrevious' || k === 'ChannelDown') step(-1);
      // La touche verte : en favori (ou plus), sans passer par la barre.
      else if (k === 'ColorF1Green') $('fav').click();
      else if (k === 'ColorF3Blue') $('same').click();
      else if (k === 'ArrowUp' && !inBar) go($('next'));
      else if (k === 'ArrowDown' && inBar) { here.blur(); video.focus(); }
      else if ((k === 'ArrowLeft' || k === 'ArrowRight') && inBar) go(nearest(here, barButtons(), k));
      else if (k === 'ArrowLeft') seek(-20);
      else if (k === 'ArrowRight') seek(20);
      else if (k !== 'ArrowDown') done = false;
      if (done) { e.preventDefault(); e.stopImmediatePropagation(); }
      return;
    }
    if (wallOpen() && $('lock').hidden) {
      if (k.startsWith('Media')) {
        const now = Date.now();
        if (e.repeat || now - lastMediaKey < 400) {
          e.preventDefault(); e.stopImmediatePropagation(); return;
        }
        lastMediaKey = now;
      }
      if (wallKey(e)) { e.preventDefault(); e.stopImmediatePropagation(); }
      return;
    }
    if (!layer() && (k === 'MediaRewind' || k === 'MediaFastForward' || k === 'MediaPlayPause')) {
      e.preventDefault();
      e.stopImmediatePropagation();
      // Le Fire TV livre la meme touche plusieurs fois par appui : un pas par
      // appui (un seul ⏪ passait de 5 a 1 par ligne).
      const now = Date.now();
      if (e.repeat || now - lastMediaKey < 400) return;
      lastMediaKey = now;
      if (k === 'MediaRewind') setCols(cols - 1);
      else if (k === 'MediaFastForward') setCols(cols + 1);
      else openWall();
      return;
    }
    if (here === $('q') && (k === 'ArrowLeft' || k === 'ArrowRight')) return;
    if (ARROWS.includes(k)) {
      e.preventDefault();
      e.stopImmediatePropagation();
      const all = browsing();
      if (!all.includes(here)) go(layer() ? all[0] : firstCard() || all[0]);
      else go(nearest(here, all, k), e.repeat);
    } else if (k === 'Enter' && here && here.matches('main .card')) {
      e.preventDefault();
      here.click();
    }
  }, true);
  // Une nouvelle grille, ou une feuille qui se ferme : le focus revient a la
  // premiere carte.
  new MutationObserver(() => {
    const here = document.activeElement;
    if (player.style.display === 'block' || layer()) return;
    if (!here || here === document.body || !here.isConnected || !visible(here)) {
      const first = firstCard();
      if (first) first.focus({preventScroll: true});
    }
  }).observe(document.body, {childList: true, subtree: true, attributes: true,
                             attributeFilter: ['hidden']});
  window.prismeBack = () => {
    if (!$('lock').hidden) return false;
    const deep = document.activeElement;
    if (player.style.display !== 'block' && !layer() && !wallOpen() && deep
        && deep.matches('main .card') && (scrollY > 40 || document.documentElement.classList.contains('immerse'))) {
      // Retour, depuis le milieu d'une liste : droit au menu du haut.
      document.documentElement.classList.remove('immerse', 'nfx');
      if ($('tvRows')) $('tvRows').style.transform = '';
      $('tvRows') && ($('tvRows').scrollTop = 0);
      scrollTo(0, 0);
      const tab = document.querySelector('header .tab.on') || $('tabFolders');
      tab.focus({preventScroll: true});
      return true;
    }
    if (player.style.display === 'block') { history.back(); return true; }
    if (wallOpen()) {
      if (!wallBar.hidden) hideWallBar(); else closeWall();
      return true;
    }
    if (document.activeElement === $('q') && $('q').value) {
      $('q').value = ''; $('q').blur(); return true;
    }
    const s = history.state;
    if (s && s.v && s.v !== 'folders') { history.back(); return true; }
    return false;
  };
  paintLayout();
}
"""


# Les preferences proposees au premier accueil (`profils.LIKES`).
APP_SCRIPT = APP_SCRIPT.replace(
    "/*LIKES*/[]", json.dumps(list(profils.LIKES), ensure_ascii=False))

# La version vendue : la page de son seul proprietaire. Ce qui ne sert qu'aux
# visiteurs reste cache, quoi qu'en dise le code : partager une video avec
# quelqu'un, l'accueil, les recompenses, les sondages, les missions, les
# demandes (le bouton du haut n'envoie plus qu'un lien). Le code de
# verrouillage, lui, reste : pose au PC, demande a l'ouverture.
SOLO_STYLE = """
html.solo #share, html.solo #gift, html.solo #pollLine, html.solo #pins,
html.solo #forYou, html.solo #few, html.solo #perks, html.solo #hello,
html.solo #coach, html.solo #poll, html.solo #jobs, html.solo #toast,
html.solo #askKinds { display: none !important; }
"""
# Prisme TV : lu de loin, conduit a la telecommande. Ce qui a le focus se
# voit du canape ; la barre du lecteur s'efface quand on ne s'en sert pas.
# Ni icone a poser, ni plein ecran (l'application l'est), ni demande a taper.
TV_STYLE = """
html.tv body { font-size: 17px; }
html.tv header { flex-direction: row; align-items: center; gap: 18px;
  padding: 14px 40px; }
html.tv .top { flex: 1; gap: 14px; }
html.tv .wordmark { height: 20px; }
html.tv .tab { font-size: 16px; }
html.tv .searchrow { display: none !important; }
html.tv main { padding: 20px 40px 40px; }
html.tv .grid { grid-template-columns: repeat(3, 1fr); gap: 18px; }
html.tv[data-cols="1"] .grid { grid-template-columns: 1fr; }
html.tv[data-cols="2"] .grid { grid-template-columns: repeat(2, 1fr); }
html.tv[data-cols="4"] .grid { grid-template-columns: repeat(4, 1fr); }
html.tv[data-cols="5"] .grid { grid-template-columns: repeat(5, 1fr); }
html.tv[data-cols="6"] .grid { grid-template-columns: repeat(6, 1fr); }
html.tv[data-cols="7"] .grid { grid-template-columns: repeat(7, 1fr); }
html.tv[data-cols="8"] .grid { grid-template-columns: repeat(8, 1fr); }
html.tv[data-cols="9"] .grid { grid-template-columns: repeat(9, 1fr); }
html.tv[data-cols="10"] .grid { grid-template-columns: repeat(10, 1fr); }
html.tv[data-cols="6"] .label, html.tv[data-cols="7"] .label, html.tv[data-cols="8"] .label,
html.tv[data-cols="9"] .label, html.tv[data-cols="10"] .label { font-size: 13px; }
html.tv[data-cols="9"] .note, html.tv[data-cols="10"] .note { display: none; }
/* Les rangees : un dossier par ligne, ses videos defilent vers la droite. */
#tvRows .row h3 { font-size: 19px; font-weight: 600; margin: 22px 4px 8px; color: var(--ink); }
#tvRows .strip { display: flex; gap: 16px; overflow-x: auto; padding: 8px 6px 16px;
  scrollbar-width: none; scroll-behavior: smooth; }
#tvRows .strip::-webkit-scrollbar { display: none; }
#tvRows .strip .card { flex: 0 0 calc((100% - (var(--cols, 5) - 1) * 16px) / var(--cols, 5)); }
html.tv .tvlogo { height: 34px; width: 34px; border-radius: 8px; display: block; }
html.tv #tvKind { color: #fff; font-size: 14px; font-weight: 600; padding: 4px 10px;
  border-radius: 999px; background: rgba(255,255,255,.14); white-space: nowrap; }
/* Lignes : un dossier par ligne, quatre lignes par ecran, l'image seule. */
html.tv.lignes main .crumb { display: none; }
html.tv.lignes #tvRows .row h3 { margin: 6px 4px 2px; font-size: 15px; font-weight: 600; }
html.tv.lignes #tvRows .strip { padding: 6px 6px 8px; gap: 12px; }
html.tv.lignes #tvRows .card .label, html.tv.lignes #tvRows .card .note { display: none; }
html.tv.lignes #tvRows .card { flex: 0 0 calc(((100vh - 120px) / 4 - 46px) * 1.778); }
html.tv.lignes #tvRows .card .frame { height: calc((100vh - 120px) / 4 - 46px); aspect-ratio: auto; }
html.tv.lignes #tvRows .card .shot { height: 100%; object-fit: cover; }
/* Le mode Netflix : le menu part, la video choisie en grand en haut. */
#tvHero { position: fixed; left: 0; right: 0; top: 0; height: 70vh; z-index: 5; background: #000;
  overflow: hidden; }
#tvHero[hidden] { display: none; }
#tvHero img, #tvHero video { position: absolute; inset: 0; width: 100%; height: 100%;
  object-fit: contain; }
/* Les images en fondu enchaine : la nouvelle apparait (.3s), l'ancienne ne
   s'efface qu'apres. L'apercu part en .22s : avant que le suivant le remplace. */
#tvHero img { opacity: 0; transition: opacity .3s ease-out .3s; }
#tvHero img.on { opacity: 1; transition: opacity .3s ease-out; }
#tvHero video { opacity: 0; transition: opacity .22s ease-out; }
#tvHero video.on { opacity: 1; transition: opacity .8s; }
#tvHero::after { content: ''; position: absolute; inset: 0;
  background: linear-gradient(90deg, rgba(0,0,0,.85) 0%, rgba(0,0,0,.35) 45%, transparent 70%),
              linear-gradient(0deg, #0b0d10 0%, transparent 35%); }
#tvHero .txt { position: absolute; left: 40px; top: 28px; z-index: 1; max-width: 42%; }
#tvHero h2 { margin: 0; font-size: 20px; font-weight: 600; color: #fff; text-shadow: 0 2px 8px #000;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
#tvHero p { margin: 6px 0 0; font-size: 14px; color: #cfd6df; text-shadow: 0 1px 6px #000; }
html.tv.immerse header { visibility: hidden; height: 0; padding: 0; overflow: hidden; }
html.tv.immerse #tvRows { padding-top: 70vh; }
/* Prime Video : les vignettes sans titre (il est en haut), donc plus basses. */
html.tv.immerse:not(.nfx) #tvRows .card .label, html.tv.immerse:not(.nfx) #tvRows .card .note {
  display: none; }
html.tv.immerse:not(.nfx) #tvRows .row h3 { margin: 10px 4px 4px; font-size: 16px; }
html.tv.immerse main .crumb { display: none; }
/* Netflix, comme le vrai : la rangee choisie en haut, sa video en grande carte
   a gauche, les autres en affiches ; le titre dessous ; la suivante en bas. */
html.tv.nfx header { visibility: visible; height: auto; padding: 10px 40px; }
html.tv.nfx #tvRows { position: fixed; left: 0; right: 0; top: 0; padding: 0 40px; z-index: 6;
  transition: transform .35s ease; }
html.tv.nfx #tvRows .row { opacity: 0; transition: opacity .3s; }
html.tv.nfx #tvRows .row.cur, html.tv.nfx #tvRows .row.next { opacity: 1; }
html.tv.nfx #tvRows .row.cur .strip { height: 46vh; align-items: stretch; }
/* La grande carte, puis juste trois affiches a droite. */
html.tv.nfx #tvRows .row.cur .card { flex: 0 0 calc((100vw - 80px - 46vh * 1.78 - 64px) / 3);
  transition: flex-basis .35s ease, transform .2s; }
html.tv.nfx #tvRows .row.cur .card.big { flex-basis: calc(46vh * 1.78); }
html.tv.nfx #tvRows .row.cur .card .frame { height: 100%; aspect-ratio: auto; }
html.tv.nfx #tvRows .row.cur .card .shot, html.tv.nfx #tvRows .row.cur .card video.peek {
  object-fit: cover; height: 100%; }
html.tv.nfx #tvRows .row.cur .card .label, html.tv.nfx #tvRows .row.cur .card .note { display: none; }
html.tv.nfx #tvRows .row.next { margin-top: 22vh; }
html.tv.nfx #tvRows .row.next .card .label, html.tv.nfx #tvRows .row.next .card .note { display: none; }
#tvInfo { position: fixed; left: 40px; top: 64vh; z-index: 7; max-width: 55%; }
#tvInfo[hidden] { display: none; }
#tvInfo h2 { margin: 0; font-size: 18px; font-weight: 600; color: #fff; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }
#tvInfo p { margin: 6px 0 0; font-size: 14px; color: #aeb7c2; }
html.tv[data-cols="1"] .card:focus, html.tv[data-cols="2"] .card:focus { transform: none; }
/* Les reglages de la tele, a la place de la recherche. */
#tvBar { display: flex; align-items: center; gap: 10px; }
#tvBar button { font-size: 16px; padding: 10px 16px; border-radius: 10px; border: 1px solid #263040;
  background: #141a22; color: var(--ink); }
#tvBar button.on { background: #1d2a40; border-color: var(--accent); }
#tvBar .cols { min-width: 28px; text-align: center; color: var(--dim); font-size: 16px; }
#tvBar button { padding: 8px 12px; line-height: 0; }
#tvBar #tvTri { line-height: normal; }
#tvBar button.de { padding: 6px 8px; }
/* L'apercu : la video de la vignette, par-dessus son image, une fois partie. */
.card .frame video.peek { position: absolute; inset: 0; width: 100%; height: 100%;
  object-fit: cover; background: #000; opacity: 0; transition: opacity .3s; }
.card .frame video.peek.on { opacity: 1; }
/* Le mur, comme sur le PC : N videos en tout, qui se partagent l'ecran. Des
   verticales a trois font trois bandes cote a cote. */
#tvWall { position: fixed; inset: 0; z-index: 30; background: #000; display: grid;
  gap: 4px; }
#tvWall[hidden] { display: none; }
#tvWall .pane { position: relative; overflow: hidden; background: #000; min-width: 0;
  min-height: 0; }
#tvWall .pane video { width: 100%; height: 100%; object-fit: contain; display: block; }
#tvWall .pane.on::after { content: ''; position: absolute; inset: 0;
  box-shadow: inset 0 0 0 4px #fff; pointer-events: none; }
#tvWall .pane .name { position: absolute; left: 0; right: 0; bottom: 0; padding: 18px 14px 10px;
  font-size: 15px; color: #fff; background: linear-gradient(transparent, rgba(0,0,0,.75));
  opacity: 0; transition: opacity .3s; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; }
#tvWall.told .pane .name { opacity: 1; }
#tvWall .bar { position: absolute; left: 50%; bottom: 28px; transform: translateX(-50%);
  display: flex; gap: 10px; align-items: center; padding: 12px 16px; border-radius: 14px;
  background: rgba(14,17,22,.92); border: 1px solid #263040; z-index: 2; }
#tvWall .bar[hidden] { display: none; }
#tvWall .bar button { font-size: 16px; padding: 10px 16px; border-radius: 10px;
  border: 1px solid #263040; background: #141a22; color: var(--ink); }
#tvWall .bar button:focus { background: #fff; color: #0b0d10; border-color: #fff; outline: none; }
#tvWall .bar .n { min-width: 96px; text-align: center; color: var(--dim); font-size: 15px; }
#tvWall .empty { grid-column: 1 / -1; align-self: center; text-align: center; color: var(--dim);
  font-size: 18px; }
/* Seul l'agrandissement s'anime (la carte graphique s'en charge) ; l'anneau
   et l'ombre se posent d'un coup : redessiner une ombre floue a chaque image
   faisait sauter des images a la tele. Pas de will-change : le texte agrandi
   serait flou au repos. position: relative des le repos, pas au focus : le
   focus ne recalcule plus la mise en page. */
html.tv .card { outline: none; position: relative; transition: transform .16s ease-out; }
/* Ce qui est choisi : en blanc plein, rien d'autre ne l'est. L'onglet ouvert
   et le mur allume, eux, n'ont qu'un texte bleu souligne : avec la meme
   bordure bleue, on ne savait plus ou l'on etait. */
html.tv .card:focus { transform: scale(1.06); border-color: #fff;
  z-index: 1; box-shadow: 0 0 0 4px #fff, 0 12px 30px rgba(0,0,0,.6); }
html.tv header button { border: 2px solid transparent; }
html.tv .tab.on, html.tv #tvBar button.on { border-color: transparent; background: transparent;
  color: var(--accent); box-shadow: inset 0 -3px 0 var(--accent); }
html.tv header button:focus, html.tv #tvBar button:focus { background: #fff; color: #0b0d10;
  border-color: #fff; box-shadow: none; outline: none; }
html.tv .label { font-size: 16px; }
html.tv .crumb { font-size: 15px; }
html.tv button:focus, html.tv #q:focus { outline: 3px solid #fff; outline-offset: 2px; }
html.tv #full, html.tv #install, html.tv #outApp, html.tv #askBtn,
html.tv #ask { display: none !important; }
html.tv #obot { font-size: 15px; gap: 8px; padding: 12px 28px 20px; opacity: 0;
  transition: opacity .3s; }
html.tv #player.tvbar #obot { opacity: 1; }
#tvLine, #tvLeft { display: none; }
html.tv #tvLine { display: block; position: absolute; left: 0; right: 0; bottom: 0; height: 5px;
  background: rgba(255,255,255,.22); z-index: 3; pointer-events: none; transition: opacity .2s; }
html.tv #tvLine span { display: block; height: 100%; width: 0; background: #fff; }
html.tv #tvLeft { display: block; position: absolute; right: 28px; bottom: 16px; z-index: 3;
  font-size: 20px; color: #fff; text-shadow: 0 1px 4px rgba(0,0,0,.8); pointer-events: none;
  font-variant-numeric: tabular-nums; transition: opacity .2s; }
html.tv #player.tvbar #tvLine, html.tv #player.tvbar #tvLeft { opacity: 0; }
html.tv .ic { width: 50px; height: 50px; }
html.tv .ic svg { width: 28px; height: 28px; }
html.tv .ic:focus { background: #fff; color: #0b0d10; outline: none; }
html.tv #video:focus { outline: none; }
html.tv #pad button:focus { background: #fff; color: #0b0d10; outline: none; }
/* La tablette : la page de la tele, au doigt. Rien ne garde le blanc du focus
   apres un toucher ; des boutons « Retour » et de quoi toucher le mur. */
html.tactile .card:focus { transform: none; box-shadow: none; border-color: var(--line); }
html.tactile header button:focus, html.tactile #tvBar button:focus, html.tactile .ic:focus,
html.tactile #tvWall .bar button:focus { background: #141a22; color: var(--ink);
  border-color: #263040; outline: none; }
html.tactile header button:focus { background: transparent; border-color: transparent; }
html.tactile .ic:focus { background: none; color: #fff; }
html.tactile button:focus { outline: none; }
html.tactile #tvBar button, html.tactile header .tab { min-height: 44px; }
html.tactile #player:not(.tvbar) #obot { pointer-events: none; }
html.tactile #obot { padding: 12px 20px 18px; }
html.tactile #obot input[type=range] { height: 32px; }
.tvBack, #tvWall .wtop button { position: absolute; z-index: 4; font-size: 17px; font-weight: 600;
  padding: 12px 18px; border-radius: 12px; border: 1px solid rgba(255,255,255,.25);
  background: rgba(14,17,22,.72); color: #fff; }
.tvBack { left: 16px; top: 16px; opacity: .55; transition: opacity .3s; }
html.tactile #player.tvbar .tvBack { opacity: 1; }
#tvWall .wtop { position: absolute; left: 0; right: 0; top: 0; height: 0; z-index: 3; }
#tvWall .wtop [data-a=back] { left: 16px; top: 16px; }
#tvWall .wtop [data-a=menu] { right: 16px; top: 16px; font-size: 20px; padding: 10px 16px; }
#tvWall .pane .ctl { position: absolute; right: 10px; bottom: 10px; z-index: 2; display: flex;
  gap: 8px; }
#tvWall .pane .ctl button { width: 48px; height: 48px; border-radius: 50%; font-size: 20px;
  border: 1px solid rgba(255,255,255,.25); background: rgba(14,17,22,.6); color: #fff;
  padding: 0; line-height: 1; }
#tvWall .pane.on .ctl [data-a=sound] { background: #fff; }
html.tactile #tvWall .pane .name { padding-right: 130px; }
html.tactile #tvWall .bar { bottom: 84px; }
/* Animations reduites demandees par l'appareil : les fondus et rebonds se
   posent tout de suite, le defilement saute au lieu de glisser. */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .01ms !important;
    animation-iteration-count: 1 !important; animation-delay: 0s !important;
    transition-duration: .01ms !important; transition-delay: 0s !important;
    scroll-behavior: auto !important; }
}
"""
# La tele prend la page du proprietaire (html.solo), meme dans la version perso.
STYLE += SOLO_STYLE + TV_STYLE
if not VISITORS:
    APP_SCRIPT = APP_SCRIPT.replace("/*VISITEURS*/true", "false")

# L'application sur l'ecran d'accueil : un nom, des icones, plein ecran.
MANIFEST = {
    "name": "Prisme", "short_name": "Prisme", "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#0b0d10", "theme_color": "#0e1116",
    "icons": [{"src": "/icon-192.png?v=2", "sizes": "192x192", "type": "image/png"},
              {"src": "/icon-512.png?v=2", "sizes": "512x512", "type": "image/png"}],
}
ICON_ROUTES = {"/icon-192.png": 192, "/icon-512.png": 512, "/apple-touch-icon.png": 180,
               "/favicon.ico": 192}
# Le lettrage PRISME (brand_data) ; et la version du logo, jointe aux adresses
# des icones : gardees une semaine par les telephones, elles ne changeaient
# pas quand le logo changeait.
BRAND_ROUTES = {"/lettrage.png": LETTRAGE_PNG}
LOGO_VERSION = "2"

# Il ne garde rien et ne touche pas aux videos (lecture par morceaux) : il est
# la parce que certains Chrome n'installent une page qu'avec lui.
SERVICE_WORKER = """
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || request.headers.has('range') ||
      request.destination === 'video' || request.destination === 'audio') return;
  event.respondWith(fetch(request));
});
"""


def _digest(text: str) -> str:
    return "'sha256-" + base64.b64encode(
        hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii") + "'"


# Rien d'autre que ces trois textes ne s'execute ni ne s'applique ; images,
# videos et requetes ne vont qu'au serveur lui-meme.
CSP = ("default-src 'none'; "
       f"script-src {_digest(APP_SCRIPT)} {_digest(LOGIN_SCRIPT)}; "
       f"style-src {_digest(STYLE)}; "
       "img-src 'self'; media-src 'self'; connect-src 'self'; manifest-src 'self'; "
       "worker-src 'self'; "
       "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")

LOGIN_PAGE = f"""<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v={LOGO_VERSION}">
<title>Prisme</title><style>{STYLE}</style>
<form class="login" method="post" action="/login">
  <h1><img src="/lettrage.png" alt="Prisme" class="wordmark big"></h1>
  <div class="dim">Cette bibliothèque est privée.</div>
  <input type="password" name="password" placeholder="Mot de passe"
         autocomplete="current-password" autofocus required>
  <button type="submit">Entrer</button>
  <div class="err" id="err"></div>
</form>
<script>{LOGIN_SCRIPT}</script></html>"""

APP_PAGE = f"""<!doctype html><html lang="fr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v={LOGO_VERSION}">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v={LOGO_VERSION}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Prisme">
<meta name="apple-mobile-web-app-status-bar-style" content="black">
<meta name="theme-color" content="#0e1116">
<title>Prisme</title><style>{STYLE}</style>
<header>
  <div class="top">
    <button id="home" class="brand" title="Tous les dossiers" aria-label="Prisme"><img
      src="/lettrage.png" alt="Prisme" class="wordmark"></button>
    <div class="acts">
      <button id="tabFolders" class="tab on">Dossiers</button>
      <button id="tabVideos" class="tab">Vidéos</button>
      <button id="tabFavs" class="tab">Favoris</button>
    </div>
  </div>
  <div class="searchrow">
    <div class="qbox">
      <input type="search" id="q" placeholder="Chercher un dossier, une vidéo…"
             enterkeyhint="search" autocomplete="off">
      <button id="qGo" class="qgo" title="Rechercher" aria-label="Rechercher"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/></svg></button>
    </div>
    <button id="askBtn" class="ask" title="Envoyer une demande"
            aria-label="Envoyer une demande"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 21 23 12 2 3v7l15 2-15 2z"/></svg><span>Demande</span></button>
  </div>
</header>
<main>
  <div class="few" id="outApp" hidden><span class="perk-ic sm alt line"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg></span><div>
    <b id="outAppTitle">Prisme s’affiche mieux dans Chrome</b>Cette page est ouverte
    dans le navigateur d’une autre application, en plus petit.
    <a id="outAppGo" role="button" tabindex="0">Ouvrir dans Chrome</a>
    &nbsp;·&nbsp; <a id="outAppLater" role="button" tabindex="0">Plus tard</a></div></div>
  <button class="perkline" id="gift" hidden></button>
  <button class="pollline" id="pollLine" hidden></button>
  <div class="pins" id="pins" hidden></div>
  <div id="forYou" hidden><div class="section">Pour vous</div>
    <div class="strip" id="forYouStrip"></div></div>
  <div class="crumb" id="crumb"></div>
  <div class="section" id="hitsHead" hidden>Dossiers</div>
  <div class="grid" id="hits" hidden></div>
  <div class="section" id="videosHead" hidden>Vidéos</div>
  <div class="grid" id="folders"></div>
  <div class="grid" id="grid" hidden></div>
  <div class="few" id="few" hidden><span class="perk-ic sm alt"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 21 23 12 2 3v7l15 2-15 2z"/></svg></span><div>
    <b>La collection s’enrichit de jour en jour</b>N’hésitez pas à
    <a id="fewAsk" role="button" tabindex="0">envoyer une demande</a> pour dire quel
    contenu vous aimeriez voir sur Prisme.</div></div>
  <div class="empty" id="empty" hidden></div>
  <div id="more"></div>
</main>
<div id="install" hidden>
  <div class="sheet" role="dialog" aria-labelledby="installTitle">
    <img src="/icon-192.png?v={LOGO_VERSION}" alt="" class="appicon">
    <h2 id="installTitle">Ajouter Prisme à votre écran d’accueil ?</h2>
    <p id="installHow">Une icône comme une vraie application : Prisme s’ouvre en
      plein écran, sans barre d’adresse, en un geste.</p>
    <a class="btn" id="installOut" hidden></a>
    <label class="never" id="installNeverRow"><input type="checkbox" id="installNever">
      Ne plus me le demander</label>
    <div class="row">
      <button id="installNo" class="quiet">Non</button>
      <button id="installYes" class="go">Oui</button>
    </div>
  </div>
</div>
<div id="ask" hidden>
  <div class="sheet" role="dialog" aria-labelledby="askTitle">
    <h2 id="askTitle">Envoyer une demande</h2>
    <div class="kinds" id="askKinds">
      <button data-kind="demande" class="kind on">Faire une demande</button>
      <button data-kind="lien" class="kind">Envoyer un lien</button>
    </div>
    <textarea id="askText" maxlength="500" rows="3"
      placeholder="Un titre, un style, une actrice, une envie… Réponse sous 24 h."></textarea>
    <div class="count"></div>
    <div class="row">
      <button id="askNo" class="quiet">Annuler</button>
      <button id="askGo" class="go">Envoyer</button>
    </div>
    <div class="told" id="askTold" aria-live="polite"></div>
  </div>
</div>
<div id="perks" hidden>
  <div class="sheet" role="dialog" aria-labelledby="perksTitle">
    <h2 id="perksTitle">Vos récompenses</h2>
    <div class="reward gold">
      <div class="reward-head"><span class="perk-ic sm"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5C9.5 3 12 8 12 8s2.5-5 4.5-5a2.5 2.5 0 0 1 0 5"/></svg></span><div>
        <b id="perkTitle">Bon d’achat Amazon de 20&nbsp;€</b><small id="perkSub"></small></div></div>
      <div class="meter"><i id="perkBar"></i></div>
      <button class="textlink" id="perkMail" hidden>Ajouter mon email</button>
    </div>
    <div class="reward">
      <div class="reward-head"><span class="perk-ic sm alt"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg></span><div>
        <b>Parrainez vos amis</b><small id="friendSub"></small></div></div>
      <div class="stats"><span><b id="friendCount">0</b>ami(s) inscrit(s)</span>
        <span><b id="friendEarned">0&nbsp;€</b>gagnés</span></div>
      <button class="wide go" id="friendShare">Partager mon lien</button>
      <div class="told" id="friendTold" aria-live="polite"></div>
    </div>
    <div class="reward">
      <div class="reward-head"><span class="perk-ic sm alt line"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></span><div>
        <b>Code de verrouillage</b><small id="lockState"></small></div></div>
      <div class="row2"><button class="wide go" id="lockSet">Choisir un code</button>
        <button class="wide soft" id="lockClear" hidden>Retirer</button></div>
    </div>
    <div class="reward gold" id="jobsCard" hidden>
      <div class="reward-head"><span class="perk-ic sm"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16 13 5.2 3.5a.5.5 0 0 0 .8-.4V7.9a.5.5 0 0 0-.8-.4L16 11"/><rect x="2" y="6" width="14" height="12" rx="2"/></svg></span><div>
        <b>Vidéo à la demande</b><small id="jobsSub"></small></div></div>
      <button class="wide go" id="jobsOpen">Voir les offres</button>
    </div>
    <div class="foot">
      <button class="textlink" id="perksEdit">Modifier mon profil</button>
      <button class="textlink" id="perksClose">Fermer</button>
    </div>
  </div>
</div>
<div id="hello" hidden>
  <div class="hello-in">
    <div class="dots" id="helloDots" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div>
    <section data-step="0">
      <img src="/lettrage.png" alt="Prisme" class="wordmark big">
      <h2>Bienvenue&nbsp;!</h2>
      <p class="lead">Faisons connaissance : trente secondes, et Prisme est à vous.</p>
      <label class="field"><span>Prénom ou pseudo</span>
        <input id="helloName" maxlength="40" autocomplete="nickname" autocapitalize="words"
               enterkeyhint="next" placeholder="Comment doit-on vous appeler ?"></label>
      <label class="field"><span>Adresse email <em>· facultatif</em></span>
        <input id="helloMail" type="email" inputmode="email" maxlength="120"
               autocomplete="email" enterkeyhint="next" placeholder="vous@exemple.fr"></label>
      <div class="perk"><span class="perk-ic"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13"/><path d="M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5C9.5 3 12 8 12 8s2.5-5 4.5-5a2.5 2.5 0 0 1 0 5"/></svg></span><span>
        <b>20&nbsp;€ offerts sur Amazon</b>
        <small>Votre bon d’achat arrivera à cette adresse — et rien d’autre.</small></span></div>
      <div class="err" id="helloErr" aria-live="polite"></div>
    </section>
    <section data-step="1" hidden>
      <h2>Vos préférences</h2>
      <p class="lead">Touchez tout ce qui vous plaît. Vos choix seront épinglés en haut
        de Prisme, et les vidéos qui leur correspondent vous seront proposées en
        premier.</p>
      <div class="picked" id="helloPicked">Rien de choisi pour l’instant.</div>
      <div class="chips" id="helloChips"></div>
    </section>
    <section data-step="2" hidden>
      <h2>Une envie précise&nbsp;?</h2>
      <p class="lead">Tout passe par ce bouton, en haut de la page :</p>
      <div class="demo"><span class="ask"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 21 23 12 2 3v7l15 2-15 2z"/></svg>Demande</span></div>
      <div class="tips">
        <div class="tip"><span class="em">🎯</span><div><b>Des vidéos en particulier</b>
          <p>Décrivez-les (un titre, un style, une actrice…) : elles s’ajoutent
          sous 24&nbsp;heures.</p></div></div>
        <div class="tip"><span class="em">🔗</span><div><b>Une vidéo trouvée sur le net</b>
          <p>Copiez son lien et collez-le dans « Demande » : elle s’ajoute à vos
          favoris sous 24&nbsp;heures.</p></div></div>
      </div>
    </section>
    <section data-step="3" hidden>
      <h2>Bienvenue dans la communauté Prisme</h2>
      <p class="lead">Prisme est un site collaboratif : chacun y apporte ses vidéos, et tout
        le monde en profite.</p>
      <div class="tips">
        <div class="tip"><span class="em">🚫</span><div><b>Sans pub, sans rien</b>
          <p>Pas de publicité, pas de traqueur publicitaire, pas de fenêtre qui s’ouvre
          toute seule.</p></div></div>
        <div class="tip"><span class="em">🔒</span><div><b>En toute sécurité</b>
          <p>Les vidéos restent sur un serveur privé, jointes par une connexion
          chiffrée.</p></div></div>
        <div class="tip"><span class="em">🤝</span><div><b>Vous aussi, participez</b>
          <p>Demandez des vidéos, ou envoyez vos préférées : elles s’ajoutent pour tous,
          et dans vos favoris.</p></div></div>
      </div>
    </section>
    <section data-step="4" hidden>
      <div class="center"><span class="perk-ic alt line lockbig"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg></span></div>
      <h2 class="center">Discrétion</h2>
      <p class="lead center">Protégez Prisme par un code à 4 chiffres, que vous
        choisissez : il sera demandé à chaque ouverture, et quand vous revenez après
        une minute d’absence.</p>
      <button class="wide go" id="helloPin">Choisir mon code</button>
      <p class="aside" id="helloPinState"></p>
    </section>
    <section data-step="5" hidden>
      <div class="party">🎉</div>
      <h2 class="center" id="helloBravo">Bravo, vous y êtes&nbsp;!</h2>
      <p class="lead center" id="helloDeal"></p>
      <div id="helloMeter" hidden>
        <div class="meter"><i id="helloBar"></i></div>
        <div class="meterline"><span id="helloSeen">0 vidéo</span><span class="gold"
          id="helloPrize">20&nbsp;€</span></div>
      </div>
      <p class="aside" id="helloFriends"></p>
      <div class="card2" id="helloInstall" hidden>
        <h3>📲 Prisme sur votre écran d’accueil</h3>
        <p id="helloInstallLead">Une icône comme une vraie application : Prisme s’ouvre
          en plein écran, sans barre d’adresse.</p>
        <div class="how" id="helloHow" hidden></div>
        <button class="wide go" id="helloInstallGo">Ajouter l’icône</button>
        <a class="btn" id="helloOut" hidden></a>
      </div>
    </section>
    <div class="hello-nav">
      <button id="helloBack" class="quiet" hidden>Retour</button>
      <button id="helloNext" class="go">Continuer</button>
    </div>
  </div>
</div>
<div id="coach" hidden>
  <div id="coachRing"></div>
  <div id="coachBubble" role="dialog"><b>C’est ici&nbsp;!</b>Une envie de vidéo, ou un lien
    trouvé sur le net : touchez « Demande ».<button id="coachOk">Compris</button></div>
</div>
<div id="lock" class="veil">
  <div class="lock-in" role="dialog" aria-labelledby="lockTitle">
    <img src="/icon-192.png?v={LOGO_VERSION}" alt="" class="lockicon">
    <h2 id="lockTitle">Prisme est verrouillé</h2>
    <p id="lockLead">Entrez votre code</p>
    <div class="pindots" id="pinDots"><i></i><i></i><i></i><i></i></div>
    <div class="err" id="lockErr" aria-live="polite"></div>
    <div class="pad" id="pad">
      <button data-k="1">1</button><button data-k="2">2</button><button data-k="3">3</button>
      <button data-k="4">4</button><button data-k="5">5</button><button data-k="6">6</button>
      <button data-k="7">7</button><button data-k="8">8</button><button data-k="9">9</button>
      <button data-k="0" class="k0">0</button><button data-k="del" class="del"
        aria-label="Effacer">⌫</button>
    </div>
    <button class="textlink" id="lockCancel" hidden>Annuler</button>
    <button class="textlink" id="lockForgot">Code oublié ?</button>
  </div>
</div>
<div id="toast" hidden role="status" aria-live="polite">
  <span class="tico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2.5"/><path d="m8.5 12 2.3 2.3 4.7-4.8"/></svg></span>
  <div class="tx"><b id="toastTitle"></b><small id="toastSub"></small></div>
  <button class="go" id="toastGo">Participer</button>
  <button class="x" id="toastNo" aria-label="Plus tard">✕</button>
</div>
<div id="poll" hidden>
  <div class="pbar">
    <button class="ic" id="pollClose" title="Fermer : vos réponses sont gardées"
      aria-label="Fermer"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg></button>
    <span class="pcount" id="pollCount"></span>
    <span class="pprog"><i id="pollProg"></i></span>
    <button class="ic snd" id="pollMute" title="Son : toucher pour couper, appui long pour le volume"><svg viewBox="0 0 24 24" class="on" aria-hidden="true"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/></svg><svg viewBox="0 0 24 24" class="off" aria-hidden="true"><path d="M16.5 12A4.5 4.5 0 0 0 14 8v2.2l2.4 2.4c.1-.2.1-.4.1-.6zM19 12c0 .9-.2 1.8-.5 2.6l1.5 1.5A9 9 0 0 0 14 3.2v2.1A7 7 0 0 1 19 12zM4.3 3 3 4.3 7.7 9H3v6h4l5 5v-6.7l4.3 4.3a7 7 0 0 1-2.3 1.2v2.1a9 9 0 0 0 3.7-1.8l2 2 1.3-1.3L4.3 3zM12 4 9.9 6.1 12 8.2V4z"/></svg></button>
  </div>
  <section id="pollIntro"><div class="pintro">
    <div class="ppick" id="pollPick" hidden></div>
    <span class="pkind" id="pollKind"></span>
    <h2 id="pollTitle"></h2>
    <p class="pmsg" id="pollMsg" hidden></p>
    <div class="pfacts" id="pollFacts"></div>
    <div class="phow" id="pollHow"></div>
    <div class="row">
      <button class="quiet" id="pollLater" hidden>Plus tard</button>
      <button class="go" id="pollStart">Commencer</button>
    </div>
  </div></section>
  <section id="pollRate" hidden>
    <div class="pstage" id="rateStage">
      <video id="rateVideo" playsinline loop preload="metadata" disablepictureinpicture
             controlslist="nodownload noplaybackrate"></video>
      <div class="pname" id="rateName"></div>
      <div class="pseek"><span id="rateNow">0:00</span><input type="range" id="rateSeek"
        min="0" max="1000" value="0" step="1" aria-label="Avancer dans la vidéo"><span
        id="rateTotal">0:00</span></div>
      <div class="pflash" id="rateFlash"></div>
    </div>
    <div class="pask">
      <div class="pq"><b>Votre note&nbsp;?</b><button class="back" id="rateBack">‹ Précédente</button></div>
      <div class="stars" id="rateStars"><button data-n="1">1</button><button
        data-n="2">2</button><button data-n="3">3</button><button data-n="4">4</button><button
        data-n="5">5</button></div>
      <div class="scale"><span>Pas pour moi</span><span>J’adore</span></div>
      <div class="perr" id="rateErr" aria-live="polite"></div>
    </div>
  </section>
  <section id="pollDuel" hidden>
    <div class="duel">
      <div class="pane" data-side="a" id="paneA">
        <video id="duelA" playsinline loop preload="metadata" disablepictureinpicture
               controlslist="nodownload noplaybackrate"></video>
        <span class="side">A</span><div class="pname" id="nameA"></div>
        <span class="ear"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4z"/></svg></span>
        <div class="pseek"><span id="nowA">0:00</span><input type="range" id="seekA" min="0"
          max="1000" value="0" step="1" aria-label="Avancer dans la vidéo A"><span
          id="totA">0:00</span></div>
        <div class="pflash" id="flashA"></div>
      </div>
      <div class="pane" data-side="b" id="paneB">
        <video id="duelB" playsinline loop preload="metadata" disablepictureinpicture
               controlslist="nodownload noplaybackrate"></video>
        <span class="side">B</span><div class="pname" id="nameB"></div>
        <span class="ear"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4z"/></svg></span>
        <div class="pseek"><span id="nowB">0:00</span><input type="range" id="seekB" min="0"
          max="1000" value="0" step="1" aria-label="Avancer dans la vidéo B"><span
          id="totB">0:00</span></div>
        <div class="pflash" id="flashB"></div>
      </div>
    </div>
    <div class="pask">
      <div class="pq"><b>Laquelle préférez-vous&nbsp;?</b><button class="back" id="duelBack">‹ Précédent</button></div>
      <div class="picks" id="duelPicks"><button data-side="a"><i>A</i>Je préfère A</button><button
        data-side="b"><i>B</i>Je préfère B</button></div>
      <div class="ptip">Touchez une vidéo pour l’entendre ; avancez dans chacune avec sa barre.</div>
      <div class="perr" id="duelErr" aria-live="polite"></div>
    </div>
  </section>
  <section id="pollText" hidden><div class="ptext">
    <div class="pcard" id="textCard"><span class="pnum" id="textNum"></span>
      <h2 id="textQ"></h2><p id="textDetail" hidden></p></div>
    <div class="popts" id="textOpts" hidden></div>
    <div class="pnote" id="textNote" hidden><b>Précisez :</b>
      <textarea id="textNoteIn" maxlength="300" rows="3"></textarea>
      <button id="textNoteGo">Valider</button></div>
    <div id="textScaleBox" hidden><div class="pscale" id="textScale"><button
      data-v="0">0</button><button data-v="1">1</button><button data-v="2">2</button><button
      data-v="3">3</button><button data-v="4">4</button><button data-v="5">5</button></div>
      <div class="pends"><span id="textLow"></span><span id="textHigh"></span></div></div>
    <div class="pq"><button class="back" id="textBack">‹ Précédente</button></div>
    <div class="perr" id="textErr" aria-live="polite"></div>
  </div></section>
  <section id="pollEnd" hidden><div class="pend">
    <div class="party">🎉</div>
    <h2>Merci d’avoir participé&nbsp;!</h2>
    <p id="pollThanks"></p>
    <span class="gain" id="pollGain" hidden></span>
    <div id="pollMeter" hidden><div class="meter"><i id="pollBar"></i></div>
      <div class="meterline"><span id="pollSeen"></span><span class="gold" id="pollPrize"></span></div></div>
    <button class="wide go" id="pollDone">Retour à Prisme</button>
  </div></section>
</div>
<div id="jobs" hidden>
  <div class="pbar">
    <button class="ic" id="jobsClose" title="Fermer" aria-label="Fermer"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg></button>
    <span class="pcount" id="jobsBar">Vidéo à la demande</span>
  </div>
  <section id="jobsList"><div class="jwrap">
    <div class="jhead"><h2>Vidéo à la demande</h2>
      <p id="jobsLead"></p></div>
    <div id="jobsCards"></div>
    <div class="empty" id="jobsEmpty" hidden>Aucune offre pour l’instant : revenez bientôt.</div>
  </div></section>
  <section id="jobDetail" hidden><div class="jwrap jdetail">
    <span class="jprice" id="jobPrice"></span>
    <h2 id="jobTitle"></h2>
    <div class="jbrief" id="jobBrief"></div>
    <div class="jnote"><span>🔒</span><span id="jobNote"></span></div>
    <div class="jmine" id="jobMine"></div>
    <input type="file" id="jobFile" accept="video/*" hidden>
    <button class="wide go" id="jobPick">Envoyer ma vidéo</button>
    <div class="jprog" id="jobProg" hidden>
      <div class="meter"><i id="jobBar"></i></div>
      <div class="meterline"><span id="jobProgText"></span><button class="textlink"
        id="jobCancel">Annuler</button></div>
    </div>
    <div class="told" id="jobTold" aria-live="polite"></div>
  </div></section>
</div>
<div id="vol" aria-hidden="true"><div class="track" id="volTrack"><div class="fill"
  id="volFill"></div><div class="knob" id="volKnob"></div></div><span class="pct"
  id="volPct">100 %</span></div>
<div id="player">
  <div id="stage">
    <img id="photo" alt="" hidden>
    <video id="video" playsinline preload="metadata" disablepictureinpicture
           controlslist="nodownload noplaybackrate"></video>
    <div id="obot">
      <button class="ic" id="mute" title="Son : toucher pour couper, appui long ou molette pour le volume"><svg viewBox="0 0 24 24" id="iSound" aria-hidden="true"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/></svg><svg viewBox="0 0 24 24" id="iMuted" aria-hidden="true"><path d="M16.5 12A4.5 4.5 0 0 0 14 8v2.2l2.4 2.4c.1-.2.1-.4.1-.6zM19 12c0 .9-.2 1.8-.5 2.6l1.5 1.5A9 9 0 0 0 14 3.2v2.1A7 7 0 0 1 19 12zM4.3 3 3 4.3 7.7 9H3v6h4l5 5v-6.7l4.3 4.3a7 7 0 0 1-2.3 1.2v2.1a9 9 0 0 0 3.7-1.8l2 2 1.3-1.3L4.3 3zM12 4 9.9 6.1 12 8.2V4z"/></svg></button>
      <button class="ic" id="prev" title="Précédente"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6h2v12H6zm3.5 6 8.5 6V6z"/></svg></button>
      <span id="now">0:00</span>
      <input type="range" id="seek" min="0" max="1000" value="0" step="1"
             aria-label="Avancer dans la vidéo">
      <span id="total">0:00</span>
      <button class="ic" id="next" title="Suivante"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16 6h2v12h-2zM6 18l8.5-6L6 6z"/></svg></button>
      <button class="ic" id="same" title="Rester dans le dossier de cette vidéo"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8l-2-2z"/></svg></button>
      <button class="ic" id="fav" title="Favori"><svg viewBox='0 0 24 24' id='iStar' aria-hidden='true'><path d="m22 9.2-7.2-.6L12 2 9.2 8.6 2 9.2 7.4 14l-1.6 7L12 17.3 18.2 21l-1.6-7L22 9.2zM12 15.4l-3.8 2.3 1-4.3-3.3-2.9 4.4-.4L12 6.1l1.7 4 4.4.4-3.3 2.9 1 4.3-3.8-2.3z"/></svg><svg viewBox='0 0 24 24' id='iStarOn' aria-hidden='true'><path d="M12 17.3 18.2 21l-1.6-7L22 9.2l-7.2-.6L12 2 9.2 8.6 2 9.2 7.4 14l-1.6 7z"/></svg></button>
      <button class="ic" id="share" title="Partager cette vidéo"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 16.1c-.8 0-1.4.3-2 .8l-7.1-4.2c.1-.2.1-.5.1-.7s0-.5-.1-.7L16 7.2c.5.5 1.2.8 2 .8 1.7 0 3-1.3 3-3s-1.3-3-3-3-3 1.3-3 3c0 .2 0 .5.1.7L8 9.8C7.5 9.3 6.8 9 6 9c-1.7 0-3 1.3-3 3s1.3 3 3 3c.8 0 1.5-.3 2-.8l7.1 4.2c-.1.2-.1.4-.1.6 0 1.6 1.3 2.9 2.9 2.9s2.9-1.3 2.9-2.9-1.2-2.9-2.8-2.9z"/></svg></button>
      <button class="ic" id="full" title="Plein écran"><svg viewBox="0 0 24 24" id="iFull" aria-hidden="true"><path d="M7 14H5v5h5v-2H7v-3zm-2-4h2V7h3V5H5v5zm12 7h-3v2h5v-5h-2v3zM14 5v2h3v3h2V5h-5z"/></svg><svg viewBox="0 0 24 24" id="iUnfull" aria-hidden="true"><path d="M5 16h3v3h2v-5H5v2zm3-8H5v2h5V5H8v3zm6 11h2v-3h3v-2h-5v5zm2-11V5h-2v5h5V8h-3z"/></svg></button>
    </div>
    <div id="flash"></div>
  </div>
</div>
<script>{APP_SCRIPT}</script></html>"""
