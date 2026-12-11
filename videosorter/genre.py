"""Des videos « du meme genre », trouvees sur le web : des nouveautes.

On part d'une video qu'on a sur le disque. Prisme en tire quelques images
(celles que le Labo IA connait deja, sinon prises a la volee), puis :

1. il en deduit des mots a chercher (le titre s'il dit quelque chose, sinon ce
   que les images evoquent -- `suggest_terms`) ;
2. il interroge la recherche de chaque site de la liste (`websearch`) ;
3. il compare la vignette de chaque resultat aux images de la video : les plus
   proches passent ;
4. pour celles-ci, il ouvre la page, retrouve la video, y prend plusieurs
   images a des instants differents et les compare a leur tour : c'est le
   « il avance dans la video pour verifier » ;
5. il ecarte tout ce que la bibliotheque possede deja (images quasi
   identiques, ou meme titre) -- on veut du neuf --, et la video de depart
   elle-meme.

Meme genre ne veut pas dire meme video : la ressemblance se mesure sur
l'ensemble (chaque image de l'une proche de quelque image de l'autre), jamais
sur une seule image. Les copies, elles, sont reperees par des images presque
identiques.

Sans Qt : testable avec `ia.FakeEngine`.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Deux images « presque les memes » : une copie, a une recompression pres.
FRAME_DUP = 0.955
# Une vignette seule : plus exigeant, puisqu'une seule image decide.
THUMB_DUP = 0.975
# Part des images d'un resultat qui doivent retrouver leur double dans la
# bibliotheque pour que le resultat compte comme possede.
DUP_SHARE = 0.4
# Combien de resultats passent de la vignette a la verification en profondeur.
STAGE1_KEEP = 40
# Images prises dans chaque video verifiee.
SAMPLES = 6
# Sous ce score, une vignette n'est pas retenue (CLIP : deux images sans
# rapport tournent autour de 0,5 ; le meme genre depasse nettement 0,65).
THUMB_FLOOR = 0.60
FRAME_TIMEOUT_S = 30
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


def _np():
    import numpy as np
    return np


def title_key(text: str) -> str:
    """Un titre reduit a ses lettres et chiffres, sans accents ni extension :
    « Ma  Video_(2).mp4 » et « ma video 2 » se rejoignent."""
    text = os.path.splitext(os.path.basename(str(text)))[0] if re.search(
        r"\.\w{2,4}$", str(text)) else str(text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def normalized(vectors):
    np = _np()
    array = np.asarray(vectors, dtype="float32")
    if array.ndim == 1:
        array = array[None, :]
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    return array / np.maximum(norms, 1e-9)


# -- ce que la bibliotheque possede deja ---------------------------------------------
class Library:
    """Les images (empreintes) et les titres de la bibliotheque : de quoi dire
    « ceci, on l'a deja »."""

    def __init__(self, matrix=None, names=()):
        np = _np()
        self.matrix = matrix if matrix is not None else np.zeros((0, 0), dtype="float32")
        self.names = {title_key(n) for n in names if title_key(n)}

    @classmethod
    def from_index(cls, index, names=()):
        """Depuis l'index du Labo IA (`ia.SceneIndex`)."""
        return cls(index.vectors if index is not None and index.size else None, names)

    def frame_hits(self, vectors, floor: float) -> int:
        """Combien de ces images ont, dans la bibliotheque, une jumelle."""
        np = _np()
        vectors = normalized(vectors)
        if not self.matrix.size or not len(vectors):
            return 0
        best = np.full(len(vectors), -1.0, dtype="float32")
        for start in range(0, len(self.matrix), 65536):
            chunk = self.matrix[start:start + 65536].astype("float32")
            best = np.maximum(best, (chunk @ vectors.T).max(axis=0))
        return int((best >= floor).sum())

    def knows_title(self, title: str) -> bool:
        key = title_key(title)
        return len(key) >= 8 and key in self.names

    def has(self, vectors, floor: float = FRAME_DUP, share: float = DUP_SHARE) -> bool:
        vectors = normalized(vectors)
        need = max(1, math.ceil(share * len(vectors)))
        return self.frame_hits(vectors, floor) >= need


# -- mesurer la ressemblance ---------------------------------------------------------
def genre_score(source, other) -> float:
    """Ressemblance d'ensemble (de -1 a 1) : chaque image de l'une proche de
    quelque image de l'autre, dans les deux sens."""
    np = _np()
    a, b = normalized(source), normalized(other)
    if not len(a) or not len(b):
        return 0.0
    sims = b @ a.T
    return float((sims.max(axis=1).mean() + sims.max(axis=0).mean()) / 2)


def same_video(source, other) -> bool:
    """La video de depart elle-meme (ou une copie) : a ecarter."""
    return Library(normalized(source)).has(other)


def _word_vectors(engine, words: list, cache=None):
    """L'empreinte de chaque mot. Calculees une fois, puis gardees sur le
    disque : mille mots a faire comprendre au modele, c'etait deux minutes a
    chaque demande."""
    np = _np()
    import hashlib
    key = hashlib.sha1(chr(10).join(words).encode("utf-8")).hexdigest()
    if cache is not None:
        try:
            with np.load(str(cache), allow_pickle=False) as saved:
                if str(saved["key"]) == key + getattr(engine, "name", ""):
                    return saved["vectors"].astype("float32")
        except (OSError, ValueError, KeyError):
            pass
    from .ia import _templates_for
    templates = _templates_for(engine)
    phrases = [t.format(w) for w in words for t in templates]
    # Par petits paquets : mille phrases d'un coup saturent la memoire d'une
    # carte de 4 Go (« CUDA out of memory »).
    parts = []
    for start in range(0, len(phrases), 48):
        parts += list(engine.embed_texts(phrases[start:start + 48]))
    raw = normalized(parts)
    vectors = normalized(raw.reshape(len(words), len(templates), -1).mean(axis=1))
    if cache is not None:
        try:
            Path(cache).parent.mkdir(parents=True, exist_ok=True)
            np.savez(str(cache), key=key + getattr(engine, "name", ""),
                     vectors=vectors.astype("float16"))
        except OSError:
            pass
    return vectors


def suggest_terms(engine, source, vocabulary: list, top: int = 6, floor: float = 1.0,
                  cache=None) -> list:
    """Les mots du vocabulaire que les images evoquent le plus (en ecarts a la
    moyenne de tous les mots : un mot ne compte que s'il se detache)."""
    np = _np()
    words = [w for w in dict.fromkeys(v.strip() for v in vocabulary) if w]
    if not words or source is None or not len(source):
        return []
    vectors = _word_vectors(engine, words, cache)
    centroid = normalized(normalized(source).mean(axis=0))[0]
    scores = vectors @ centroid
    spread = float(scores.std()) or 1.0
    z = (scores - float(scores.mean())) / spread
    order = np.argsort(-z)
    return [words[int(i)] for i in order[:top] if z[int(i)] >= floor]


# -- les images d'une video ----------------------------------------------------------
def sample_moments(duration: float, count: int = SAMPLES) -> list:
    """Des instants repartis, ni au tout debut (logos) ni a la fin (generique)."""
    if duration <= 2:
        return [0.0]
    low, high = duration * 0.06, duration * 0.94
    if count == 1:
        return [round((low + high) / 2, 2)]
    step = (high - low) / (count - 1)
    return [round(low + i * step, 2) for i in range(count)]


def extract_frame(ffmpeg: str, source: str, at: float, out: Path, headers: dict | None = None,
                  width: int = 384, timeout: float = FRAME_TIMEOUT_S) -> bool:
    """Une image de `source` (fichier ou adresse) a l'instant `at`."""
    if not ffmpeg:
        return False
    argv = [ffmpeg, "-nostdin", "-v", "error", "-y"]
    if str(source).lower().startswith(("http://", "https://")):
        merged = {"User-Agent": USER_AGENT}
        merged.update(headers or {})
        argv += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in merged.items())]
    argv += ["-ss", f"{max(0.0, at):.2f}", "-i", str(source), "-frames:v", "1",
             "-vf", f"scale={width}:-2", "-q:v", "4", str(out)]
    try:
        subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=timeout, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    try:
        return out.stat().st_size > 500
    except OSError:
        return False


def frames_of(engine, ffmpeg: str, source: str, duration: float, folder: Path,
              headers: dict | None = None, count: int = SAMPLES, workers: int = 3):
    """([chemins d'images], empreintes) d'une video : prises a des instants
    repartis, comptees seulement si elles ont pu etre lues."""
    folder.mkdir(parents=True, exist_ok=True)
    moments = sample_moments(duration, count)
    paths = [folder / f"f{i}.jpg" for i in range(len(moments))]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        done = list(pool.map(lambda pair: extract_frame(ffmpeg, source, pair[0], pair[1],
                                                        headers),
                             zip(moments, paths)))
    good = [path for path, ok in zip(paths, done) if ok]
    if not good:
        return [], None
    return good, normalized(engine.embed_images([str(p) for p in good]))


def local_vectors(engine, ffmpeg: str, path: str, duration: float, folder: Path,
                  index=None):
    """Les empreintes de la video de depart : celles du Labo IA si elle y est
    (aucune image a refaire), sinon des images prises maintenant."""
    if index is not None and index.size:
        rows = [i for i, (video, _t) in enumerate(index.rows)
                if os.path.normcase(str(video)) == os.path.normcase(str(path))]
        if len(rows) >= 2:
            return normalized(index.vectors[rows].astype("float32")), []
    paths, vectors = frames_of(engine, ffmpeg, str(path), duration, folder)
    return vectors, paths


# -- la vignette d'un resultat -------------------------------------------------------
def fetch_thumbnail(session, url: str, referer: str, out: Path, timeout: float = 12.0) -> bool:
    if not url:
        return False
    try:
        reply = session.get(url, headers={"Referer": referer or url, "User-Agent": USER_AGENT},
                            timeout=timeout)
        if reply.status_code != 200 or len(reply.content) < 500:
            return False
        out.write_bytes(reply.content)
        return True
    except Exception:                                   # noqa: BLE001
        return False


def read_vectors(engine, paths: list):
    """Empreintes d'images qui peuvent ne pas se lire : None pour celles-la."""
    out = [None] * len(paths)
    good = []
    for i, path in enumerate(paths):
        try:
            from PIL import Image
            with Image.open(path) as picture:
                picture.verify()
            good.append(i)
        except Exception:                               # noqa: BLE001
            continue
    if good:
        for i, vector in zip(good, normalized(engine.embed_images([str(paths[i]) for i in good]))):
            out[i] = vector
    return out


# -- la recherche entiere ------------------------------------------------------------
class Entry(dict):
    """Un resultat : video (websearch.VideoResult), score (de 0 a 1),
    stage (1 : vignette seule, 2 : video parcourue), frames (images vues),
    note (pourquoi pas verifiee), duration."""


def run(source: str, *, engine, ffmpeg: str, ffprobe: str, sites: list, queries: list,
        duration: float, library: Library | None = None, index=None,
        templates: dict | None = None, browser: str = "", renderer=None,
        min_duration_s: int = 0, max_per_site: int = 30, pages: int = 3,
        should_stop=lambda: False, on_status=lambda text: None,
        on_entry=lambda entry: None, folder: Path | None = None) -> dict:
    """Cherche, trie, verifie. `on_entry(entry)` recoit chaque resultat retenu
    des qu'il est pret (la vignette d'abord, puis la verification qui peut
    le remonter, le baisser ou l'ecarter : `entry["dropped"]`).

    Rend un compte rendu {found, thumbs, kept, verified, owned, same, templates}."""
    from . import websearch
    folder = Path(folder or tempfile.mkdtemp(prefix="prisme-genre-"))
    folder.mkdir(parents=True, exist_ok=True)
    report = {"found": 0, "thumbs": 0, "kept": 0, "verified": 0, "owned": 0, "same": 0,
              "templates": dict(templates or {})}
    own = library or Library()

    on_status("Lecture des images de la vidéo de départ…")
    src, _paths = local_vectors(engine, ffmpeg, source, duration, folder / "source", index)
    if src is None or not len(src):
        on_status("Impossible de lire des images de cette vidéo.")
        return report

    # 1. chaque site, sa recherche
    found: list = []
    lock = threading.Lock()

    def collect(video) -> None:
        with lock:
            found.append(video)
        report["found"] = len(found)
        if len(found) % 10 == 0:
            on_status(f"{len(found)} résultats trouvés…")

    filters = websearch.SearchFilters(queries=list(queries), sites=list(sites),
                                      min_duration_s=min_duration_s,
                                      max_pages_per_site=pages, max_per_site=max_per_site)
    report["templates"] = websearch.run_search(
        filters, templates=report["templates"], should_stop=should_stop,
        on_status=on_status, on_result=collect, browser=browser, renderer=renderer,
        ffprobe="") or report["templates"]
    if should_stop():
        return report

    # 2. la vignette : un premier tri, vite fait
    on_status(f"{len(found)} résultats : comparaison des vignettes…")
    session = websearch.safe_session()
    pool_dir = folder / "vignettes"
    pool_dir.mkdir(exist_ok=True)
    jobs = []
    for number, video in enumerate(found):
        if own.knows_title(video.title):
            report["owned"] += 1
            continue
        jobs.append((number, video))

    def download(job):
        number, video = job
        out = pool_dir / f"{number}.jpg"
        ok = (not should_stop()) and fetch_thumbnail(session, video.thumbnail_url,
                                                     video.found_on or video.page_url, out)
        return number, video, out if ok else None

    with ThreadPoolExecutor(max_workers=6) as workers:
        fetched = list(workers.map(download, jobs))
    kept = []
    for start in range(0, len(fetched), 24):
        if should_stop():
            return report
        batch = [item for item in fetched[start:start + 24] if item[2] is not None]
        vectors = read_vectors(engine, [item[2] for item in batch])
        for (number, video, path), vector in zip(batch, vectors):
            if vector is None:
                continue
            report["thumbs"] += 1
            if same_video(src, vector) or own.has(vector, THUMB_DUP, 1.0):
                report["owned" if not same_video(src, vector) else "same"] += 1
                continue
            score = genre_score(src, vector)
            if score < THUMB_FLOOR:
                continue
            kept.append((score, number, video, path))
    kept.sort(key=lambda item: -item[0])
    kept = kept[:STAGE1_KEEP]
    report["kept"] = len(kept)
    entries = {}
    for score, number, video, path in kept:
        entry = Entry(video=video, score=score, stage=1, frames=[str(path)], note="",
                      dropped=False, duration=video.duration_s or 0)
        entries[number] = entry
        on_entry(entry)

    # 3. la video elle-meme : on avance dedans a plusieurs endroits
    if not ffmpeg or not ffprobe:
        on_status("Terminé (sans vérification : ffmpeg manque).")
        return report
    from .mediafind import resolve as resolve_media
    fetcher = websearch.Fetcher(should_stop, browser=browser, renderer=renderer)
    for done, (score, number, video, _path) in enumerate(kept, 1):
        if should_stop():
            break
        entry = entries[number]
        on_status(f"Vérification {done} / {len(kept)} : {video.title[:50]}…")
        try:
            media, why = resolve_media(fetcher.get, video.page_url, ffprobe,
                                       websearch.USER_AGENT, video.duration_s,
                                       origin=video.found_on)
        except Exception as exc:                        # noqa: BLE001
            media, why = None, str(exc)
        if media is None:
            entry["note"] = "vidéo non trouvée sur la page : jugée sur sa vignette"
            on_entry(entry)
            continue
        entry["duration"] = int(media.duration or 0)
        if min_duration_s and media.duration and media.duration < min_duration_s:
            entry["dropped"], entry["note"] = True, "trop courte"
            on_entry(entry)
            continue
        got, vectors = frames_of(engine, ffmpeg, media.url, media.duration or 0,
                                 folder / f"v{number}", {"Referer": media.referer or ""})
        if vectors is None or not len(vectors):
            entry["note"] = "images illisibles : jugée sur sa vignette"
            on_entry(entry)
            continue
        report["verified"] += 1
        if same_video(src, vectors):
            entry["dropped"], entry["note"] = True, "c'est la vidéo de départ"
            report["same"] += 1
        elif own.has(vectors):
            entry["dropped"], entry["note"] = True, "déjà dans la bibliothèque"
            report["owned"] += 1
        else:
            entry.update(score=genre_score(src, vectors), stage=2,
                         frames=[str(p) for p in got], note="")
        on_entry(entry)
    on_status("Terminé.")
    return report


def cleanup(folder) -> None:
    shutil.rmtree(folder, ignore_errors=True)


# -- le processus de travail ---------------------------------------------------------
def _run_job(kind: str, params: dict, answers, stop) -> dict | None:
    """Une demande de la fenetre : `suggest` (des mots d'apres les images) ou
    `run` (la recherche entiere)."""
    from . import ia
    engine = None
    folder = Path(tempfile.mkdtemp(prefix="prisme-genre-"))
    try:
        name = params.get("engine") or ia.DEFAULT_ENGINE
        engine = ia.RemoteClip(name)
        index = ia.SceneIndex(name)
        if kind == "suggest":
            vectors, _paths = local_vectors(engine, params["ffmpeg"], params["source"],
                                            params["duration"], folder / "source", index)
            found = suggest_terms(engine, vectors, params["vocabulary"], top=6,
                                  cache=ia.LAB_DIR / f"genre-mots-{name}.npz") \
                if vectors is not None else []
            answers.put(("terms", found))
            return None
        library = Library.from_index(index, params.get("names") or [])
        return run(params["source"], engine=engine, ffmpeg=params["ffmpeg"],
                   ffprobe=params["ffprobe"], sites=params["sites"], queries=params["queries"],
                   duration=params["duration"], library=library, index=index,
                   templates=params.get("templates"), browser=params.get("browser", ""),
                   min_duration_s=params.get("min_duration_s", 0), pages=params.get("pages", 3),
                   should_stop=stop.is_set, on_status=lambda text: answers.put(("status", text)),
                   on_entry=lambda entry: answers.put(("entry", entry)), folder=folder)
    finally:
        if engine is not None:
            try:
                engine.close()
            except Exception:                           # noqa: BLE001
                pass
        shutil.rmtree(folder, ignore_errors=True)


def genre_child(requests, answers) -> None:
    """Le processus de la fenetre « Du meme genre » : Python pur et reseau, qui
    ne doit pas voler le fil de l'interface (voir `engine.py`). Il reste en vie
    d'une recherche a l'autre ; `stop` arrete la recherche en cours."""
    import multiprocessing
    import queue as _queue
    from .engine import _lower_priority, ensure_streams
    from .ia import _die_with
    ensure_streams()
    _lower_priority()
    parent = multiprocessing.parent_process()
    _die_with(parent)
    stop = threading.Event()
    jobs: _queue.Queue = _queue.Queue()

    def listen() -> None:
        while True:
            try:
                kind, payload = requests.get(timeout=2)
            except _queue.Empty:
                if parent is not None and not parent.is_alive():
                    stop.set()
                    jobs.put(("quit", None))
                    return
                continue
            except (EOFError, OSError):
                stop.set()
                jobs.put(("quit", None))
                return
            if kind == "stop":
                stop.set()
            else:
                jobs.put((kind, payload))
    threading.Thread(target=listen, daemon=True, name="genre-ecoute").start()
    while True:
        kind, payload = jobs.get()
        if kind == "quit":
            return
        stop.clear()
        try:
            report = _run_job(kind, payload, answers, stop)
        except Exception as exc:                        # noqa: BLE001
            answers.put(("status", f"La recherche s'est arrêtée : {type(exc).__name__} : {exc}"))
            report = {}
        answers.put(("done", {"kind": kind, "report": report}))
