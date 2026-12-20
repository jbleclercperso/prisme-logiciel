"""Fiche recette (rendu premium, 20/12) : « une idée de repas rapide » → une vraie fiche dans l'encadré au-dessus de
Jarvis : photo, temps de préparation et de cuisson, portions, ingrédients, étapes, astuce. Le modèle remplit les
champs ; le rendu est fait par l'encadré (artefacts_rendu.js, genre « recette »).

La photo arrive une ou deux secondes après la fiche : générée par le ComfyUI de Jarvis (port 8189) seulement s'il
tourne et n'a rien à faire (jamais celui de JB sur 8188, jamais lancé exprès), sinon une image trouvée sur le web
(DuckDuckGo Images, puis Wikimedia Commons ; sans clé, sans API payante). Les photos sont gardées dans
data/recettes pour la fois suivante."""
from __future__ import annotations

import base64
import io
import json
import random
import re
import threading
import time
import unicodedata
from pathlib import Path

from .. import artefacts
from .. import config as _config
from .registry import runtime, tool

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
UA_API = "JarvisAssistantLocal/0.44 (assistant personnel sur un PC ; python-requests)"   # demandé par Wikimedia
QUANTITE = re.compile(
    r"^\s*((?:\d+(?:[.,/]\d+)?|[½¼¾]|une?|deux|trois|quatre|cinq|six|quelques)\s*"
    r"(?:kg|g|mg|ml|cl|dl|l|c\.\s*à\s*[sc]\.?|cs|cc|cuill(?:è|e)res?\s+à\s+(?:soupe|café)|pincées?|tranches?|gousses?|"
    r"brins?|bo(?:î|i)tes?|sachets?|verres?|tasses?|filets?|poignées?|feuilles?|morceaux?|bottes?|noix|noisettes?)?\.?)"
    r"\s+(?:de\s+|d['’]\s*)?(.+)$", re.I)


def _slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:50] or "plat"


def _liste(v) -> list[str]:
    """Le modèle local donne parfois un seul texte (« 200 g de pâtes, 1 oignon… » ou « 1. … 2. … »)."""
    if isinstance(v, (list, tuple)):
        out = [str(x.get("nom") if isinstance(x, dict) else x).strip() for x in v]
    else:
        t = str(v or "").strip()
        if re.search(r"(?:^|\s)\d+[.)]\s", t):
            out = re.split(r"(?:^|\s)\d+[.)]\s+", t)
        elif "\n" in t:
            out = t.splitlines()
        else:
            out = re.split(r"\s*[;•]\s*|,\s+(?=\d|une?\s|du\s|de la\s|des\s)", t)
    return [re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", x).strip(" .") for x in out if x and x.strip(" .-•*")]


def ingredient(t: str) -> dict:
    """« 200 g de spaghettis » → {"nom": "Spaghettis", "quantite": "200 g"}."""
    m = QUANTITE.match(t)
    if m and m.group(2).strip():
        nom = m.group(2).strip()
        return {"nom": nom[:1].upper() + nom[1:], "quantite": m.group(1).strip()}
    return {"nom": t[:1].upper() + t[1:], "quantite": ""}


def _minutes(v) -> str:
    try:
        n = int(float(str(v).strip().split()[0].replace(",", ".")))
    except (ValueError, IndexError):
        return str(v or "").strip()
    if n <= 0:
        return "—" if n < 0 else "0 min"
    return f"{n} min" if n < 60 else f"{n // 60} h {n % 60:02d}" if n % 60 else f"{n // 60} h"


# --------------------------------------------------------------------------- photo
def _data_uri(raw: bytes) -> str:
    """Image réduite (720 px de large au plus, JPEG) en data URI : la fiche reste autonome (data/fiches)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        if im.width < 200 or im.height < 120:
            return ""
        im.thumbnail((720, 720))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=84, optimize=True)
        raw = out.getvalue()
    except Exception:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


def comfy_jarvis_libre(port: int = 8189) -> str | None:
    """L'adresse du ComfyUI de Jarvis s'il tourne et n'a rien en cours ni en file ; sinon None."""
    import requests
    url = f"http://127.0.0.1:{port}"
    try:
        q = requests.get(url + "/queue", timeout=1.5).json()
    except Exception:
        return None
    return None if (q.get("queue_running") or q.get("queue_pending")) else url


def photo_comfy(prompt: str, url: str, delai: float = 90.0) -> bytes:
    """Photo générée par la recette « creer_image » (Z-Image Turbo, quelques secondes) sur ce ComfyUI-là."""
    import requests
    from . import creation
    rec = creation.recipes().get("creer_image")
    if not rec:
        raise RuntimeError("recette creer_image absente")
    graph = creation.fill(json.loads(Path(rec["fichier"]).read_text(encoding="utf-8")),
                          {"texte": prompt, "largeur": 1024, "hauteur": 640, "graine": random.randint(1, 2**31)})
    r = requests.post(url + "/prompt", json={"prompt": graph, "client_id": "jarvis-recette"}, timeout=20)
    r.raise_for_status()
    job = r.json()["prompt_id"]
    fin = time.time() + delai
    while time.time() < fin:
        h = requests.get(f"{url}/history/{job}", timeout=10).json().get(job)
        if h:
            if (h.get("status") or {}).get("status_str") == "error":
                raise RuntimeError("génération en erreur")
            for out in (h.get("outputs") or {}).values():
                for f in out.get("images", []):
                    v = requests.get(url + "/view", params={"filename": f["filename"], "type": f.get("type", "output"),
                                                            "subfolder": f.get("subfolder", "")}, timeout=30)
                    v.raise_for_status()
                    return v.content
        time.sleep(0.8)
    raise TimeoutError("photo trop longue")


def _get(url: str, **kw):
    import requests
    h = {"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"}
    h.update(kw.pop("headers", {}))
    r = requests.get(url, headers=h, timeout=kw.pop("timeout", 8), **kw)
    r.raise_for_status()
    return r


def photos_web(plat: str, anglais: str = "") -> list[tuple[str, str]]:
    """Adresses de photos du plat trouvées sur le web, meilleures d'abord : [(url, source)]. Openverse (photos sous
    licence libre, Flickr surtout ; sans clé), puis Wikimedia Commons. Pas de moteur qui demande de prouver qu'on
    n'est pas un robot (DuckDuckGo Images le fait désormais) : on n'essaie pas de passer outre."""
    out: list[tuple[str, str]] = []
    q = " ".join((anglais or plat).split()[:7])
    mots = {m for m in re.findall(r"[a-zà-ÿ]{4,}", q.lower())} - {"with", "bowl", "white", "plate", "dish", "served"}
    try:
        js = _get("https://api.openverse.org/v1/images/", headers={"User-Agent": UA_API},
                  params={"q": q, "page_size": "12", "category": "photograph", "mature": "false"}).json()
        rangs = []
        for i, x in enumerate(js.get("results") or []):
            w, h = int(x.get("width") or 0), int(x.get("height") or 0)
            if w and h and not (1.0 <= w / h <= 2.2):
                continue                            # la photo est posée en bandeau : pas de portrait
            titre = str(x.get("title") or "").lower()
            rangs.append((-sum(m in titre for m in mots), i, str(x.get("url") or ""),
                          f"Photo · {x.get('source') or 'web'} ({str(x.get('license') or 'cc').upper()})"))
        out += [(u, src) for _, _, u, src in sorted(rangs) if u]
    except Exception as e:
        print(f"[recette] images Openverse : {type(e).__name__}: {e}")
    try:
        js = _get("https://commons.wikimedia.org/w/api.php", headers={"User-Agent": UA_API}, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": "6", "gsrlimit": "6",
            "gsrsearch": f"filetype:bitmap {q}", "prop": "imageinfo", "iiprop": "url", "iiurlwidth": "720"}).json()
        for pg in sorted((js.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
            ii = (pg.get("imageinfo") or [{}])[0]
            if ii.get("thumburl"):
                out.append((ii["thumburl"], "Photo · Wikimedia Commons"))
    except Exception as e:
        print(f"[recette] images Wikimedia : {type(e).__name__}: {e}")
    return out


def trouver_photo(plat: str, prompt_en: str = "") -> tuple[str, str]:
    """(data URI, source) ou ("", "")."""
    dossier = _config.DATA / "recettes"
    cache = dossier / f"{_slug(plat)}.jpg"
    if cache.exists():
        uri = _data_uri(cache.read_bytes())
        if uri:
            src = cache.with_suffix(".txt").read_text(encoding="utf-8") if cache.with_suffix(".txt").exists() else ""
            return uri, src
    raw, src = b"", ""
    port = int(((runtime.config or {}).get("creation") or {}).get("port_jarvis") or 8189)
    url = comfy_jarvis_libre(port)
    if url:
        try:
            p = (prompt_en or plat) + (", professional food photography, plated dish, natural window light, shallow "
                                       "depth of field, appetizing, high detail")
            raw, src = photo_comfy(p, url), "Photo générée sur ton PC"
        except Exception as e:
            print(f"[recette] ComfyUI de Jarvis : {type(e).__name__}: {e}")
            raw = b""
    if not raw:
        for img, source in photos_web(plat, prompt_en)[:6]:
            try:
                r = _get(img, timeout=6, headers={"User-Agent": UA_API})
                if len(r.content) > 8000 and _data_uri(r.content):
                    raw, src = r.content, source
                    break
            except Exception:
                continue
    if not raw:
        return "", ""
    uri = _data_uri(raw)
    if uri:
        try:
            dossier.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(base64.b64decode(uri.split(",", 1)[1]))
            cache.with_suffix(".txt").write_text(src, encoding="utf-8")
        except OSError:
            pass
    return uri, src


def donnees(plat: str, ingredients, etapes, portions=2, preparation_min=0, cuisson_min=0, astuce: str = "") -> dict:
    try:
        n = int(float(str(portions or 2).split()[0]))
    except (ValueError, IndexError):
        n = 2
    return {"plat": plat, "portions": str(max(1, n)), "preparation": _minutes(preparation_min),
            "cuisson": _minutes(cuisson_min) if str(cuisson_min).strip() not in ("", "0", "None") else "Sans",
            "ingredients": [ingredient(x) for x in _liste(ingredients)][:24], "etapes": _liste(etapes)[:14],
            "astuce": str(astuce or "").strip(), "photo": "", "photo_etat": "attente", "source_photo": ""}


@tool("fiche_recette",
      "Montre une FICHE RECETTE dans l'encadré au-dessus de Jarvis : photo du plat, temps de préparation et de "
      "cuisson, portions, ingrédients avec quantités, étapes numérotées. À utiliser pour TOUTE recette ou idée de "
      "repas, de plat ou de dessert (« une idée de repas rapide », « qu'est-ce que je mange ce soir », « comment "
      "faire une quiche »). ORDRE IMPÉRATIF : écris D'ABORD ta phrase pour lui (le plat et le temps total, ex. « Pâtes "
      "au citron, prêtes en 15 minutes, la fiche arrive. »), PUIS appelle cet outil ; après, dis seulement « Bon appétit ! ». Fiche "
      "courte : 8 ingrédients et 6 étapes au plus, quelques mots chacune. Ne récite jamais la recette.",
      {"plat": {"type": "string", "description": "Nom du plat, en français (« Pâtes au citron et parmesan »)."},
       "portions": {"type": "integer", "description": "Nombre de personnes (défaut 2)."},
       "preparation_min": {"type": "integer", "description": "Temps de préparation, en minutes."},
       "cuisson_min": {"type": "integer", "description": "Temps de cuisson, en minutes (0 si aucune)."},
       "ingredients": {"type": "array", "items": {"type": "string"},
                       "description": "Un ingrédient par élément, quantité d'abord : « 200 g de spaghettis »."},
       "etapes": {"type": "array", "items": {"type": "string"}, "description": "6 étapes au plus, quelques mots chacune."},
       "astuce": {"type": "string", "description": "Une astuce ou variante (facultatif)."},
       "photo_en": {"type": "string", "description": "Le plat décrit en anglais pour sa photo (« lemon parmesan "
                                                     "spaghetti in a white bowl »)."}},
      ["plat", "ingredients", "etapes"])
def fiche_recette(plat: str, ingredients=None, etapes=None, portions: int = 2, preparation_min: int = 0, cuisson_min: int = 0,
            astuce: str = "", photo_en: str = "") -> str:
    plat = " ".join(str(plat or "").split()).strip(" .") or "Recette"
    d = donnees(plat, ingredients or [], etapes or [], portions, preparation_min, cuisson_min, astuce)
    if not d["ingredients"] or not d["etapes"]:
        return "ERREUR : il faut les ingrédients et les étapes."
    ident = f"recette-{_slug(plat)}"
    sous = " · ".join(x for x in (f"{d['portions']} pers.", f"prêt en {_total(preparation_min, cuisson_min)}") if x)
    shown = artefacts.montrer("recette", plat, d, sous_titre=sous, ident=ident)

    def photo() -> None:
        try:
            uri, src = trouver_photo(plat, photo_en)
        except Exception as e:
            print(f"[recette] photo : {type(e).__name__}: {e}")
            uri, src = "", ""
        d.update(photo=uri, source_photo=src, photo_etat="ok" if uri else "aucune")
        artefacts.montrer("recette", plat, d, sous_titre=sous, ident=ident)
    threading.Thread(target=photo, daemon=True, name="recette-photo").start()
    return (f"Fiche « {plat} » {shown} : {len(d['ingredients'])} ingrédients, {len(d['etapes'])} étapes, "
            f"prête en {_total(preparation_min, cuisson_min)}. Réponds seulement : Bon appétit !")


def _total(prep, cuis) -> str:
    t = 0
    for v in (prep, cuis):
        try:
            t += max(0, int(float(str(v).split()[0].replace(",", "."))))
        except (ValueError, IndexError):
            pass
    return _minutes(t) if t else "quelques minutes"
