"""Artefacts visuels : UNE petite fenêtre « Jarvis · Aperçu », posée en haut à droite, où Jarvis montre ses
résultats en cartes soignées (gros fichiers, place prise, liens d'une recherche, fiche libre) pendant que JB
continue à naviguer. La fenêtre s'ouvre au premier artefact, puis se met à jour toute seule : plus de nouvelle
fenêtre à chaque fiche. Le rendu est fait ici, d'après des données : le modèle n'écrit pas de HTML (lent, brut).

Serveur local (127.0.0.1, jeton) : GET / (la page), GET /etat?apres=N (attente longue des nouveautés),
POST /ouvrir {chemin} (montre le fichier dans l'Explorateur, au clic de JB), POST /action {nom, donnees}.

0.45 : documents en direct (document.py, genre « document »), petites cartes de réponse (genre « reponse »), fenêtre
que JB déplace et redimensionne (place, taille et réglages retenus dans data/artefacts/fenetre.json), ordres à la voix
(commande()), et mémoire des artefacts sur le disque (data/artefacts, bornée)."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config as _config

PAGE = Path(__file__).with_name("artefacts.html")
PLUS = Path(__file__).with_name("artefacts_plus.js")     # rendus et actions ajoutés par d'autres modules (facultatif)
RENDU = Path(__file__).with_name("artefacts_rendu.js")   # rendus « premium » : recette, mémoire, dossiers, listes
STUDIO_JS = Path(__file__).with_name("artefacts_studio.js")   # panneau « Nouvelle création » du Studio
DOCUMENT = Path(__file__).with_name("artefacts_document.js")    # 0.45 : documents, petites cartes, mise en page
GARDER = 20                                 # artefacts gardés (flèches ‹ › dans la fenêtre)
GARDER_DISQUE = 200                         # artefacts gardés dans data/artefacts
RETENUS = ("document", "reponse", "recette", "liste", "html", "liens")     # ceux qu'on peut redemander plus tard
RICHES = ("recette", "meteo", "agenda", "taches", "memoire", "machine", "dossiers", "fichiers", "classement", "choix", "appli",
          "mails_suivis", "html", "studio_demande", "studio_complet")           # fiches d'outils : une réponse du cerveau ne les remplace pas

# Actions déclenchées depuis l'encadré (POST /action {nom, donnees}) : nom → fonction(donnees) → réponse JSON.
# Les modules s'y inscrivent (ex. carte_pc : « ouvrir_choix »). Seul l'encadré, avec le jeton, peut les appeler.
actions: dict = {}
studio = None               # suivi du Studio (studio_suivi.etat) : bandeau des générations en haut de l'encadré

_lock = threading.Condition()
_etat = {"items": [], "seq": 0, "server": None, "port": 0, "token": "", "vu": 0.0, "ouverte_a": 0.0, "pl": 0,
         "montre_a": 0.0, "cmds": [], "ncmd": 0, "page": {}, "page_a": 0.0, "touche_a": 0.0}


# --------------------------------------------------------------------------- formats
def taille(octets: float) -> str:
    """1 234 567 890 → « 1,15 Go » (à la française)."""
    n = float(octets or 0)
    for unit in ("octets", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            if unit == "octets":
                return f"{int(n)} octets"
            return (f"{n:.1f}" if n < 100 else f"{n:.0f}").replace(".", ",") + f" {unit}"
        n /= 1024
    return ""


def pct(x: float) -> str:
    return (f"{x:.1f}" if x < 10 else f"{x:.0f}").replace(".", ",") + " %"


# --------------------------------------------------------------------------- publication
def montrer(genre: str, titre: str, donnees: dict, sous_titre: str = "", ident: str = "") -> str:
    """Affiche (ou remplace, même `ident`) un artefact. genre : fichiers | classement | liens | html | attente.
    Renvoie « affichée » / « non ouverte (mode test) »."""
    item = {"genre": genre, "titre": titre, "sous_titre": sous_titre, "donnees": donnees,
            "heure": time.strftime("%H:%M"), "ident": ident or f"a{time.time():.3f}", "t": time.time()}
    with _lock:
        items = _etat["items"]
        for i, old in enumerate(items):
            if old["ident"] == item["ident"]:
                items[i] = item
                break
        else:
            items.append(item)
            del items[:-GARDER]
        _etat["seq"] += 1
        _etat["montre_a"] = time.time()
        item["seq"] = _etat["seq"]
        _lock.notify_all()
    _sauver(item)
    if not donnees.get("vivant"):
        retenir(item)
    return _fenetre()


def maj(ident: str, donnees: dict, titre: str = "", sous_titre: str | None = None, garder: bool = False) -> bool:
    """Met à jour un artefact affiché sans le remontrer (document qui s'écrit, case cochée). garder : sur le disque."""
    with _lock:
        item = next((x for x in _etat["items"] if x["ident"] == ident), None)
        if item is None:
            return False
        item["donnees"] = {**item["donnees"], **donnees}
        item["titre"] = titre or item["titre"]
        if sous_titre is not None:
            item["sous_titre"] = sous_titre
        _etat["seq"] += 1
        item["seq"] = _etat["seq"]
        _lock.notify_all()
    if garder:
        retenir(item)
    return True


def retirer(ident: str, cacher: bool = False) -> None:
    """Enlève un artefact qui n'a rien donné. cacher : la fenêtre ne s'était ouverte que pour lui, elle se referme."""
    with _lock:
        _etat["items"] = [x for x in _etat["items"] if x["ident"] != ident]
        _etat["seq"] += 1
        _lock.notify_all()
    if cacher:
        commande("fermer")


def trouver(ident: str) -> dict | None:
    with _lock:
        return next((x for x in _etat["items"] if x["ident"] == ident), None)


# --------------------------------------------------------------------------- ordres vers la fenêtre
def commande(nom: str, **donnees) -> None:
    """Un ordre pour la page et sa fenêtre (« agrandir », « gauche », « descendre »…), à la voix ou par un outil."""
    with _lock:
        _etat["ncmd"] += 1
        _etat["cmds"] = (_etat["cmds"] + [{"n": _etat["ncmd"], "nom": nom, "donnees": donnees}])[-10:]
        _etat["touche_a"] = time.time()
        _lock.notify_all()


def _ecouter_page(d) -> dict:
    """La page dit ce qu'elle montre : {visible, survol, ident, deborde, agrandi}."""
    with _lock:
        avant = dict(_etat["page"])
        _etat["page"] = {**avant, **(d if isinstance(d, dict) else {})}
        _etat["page_a"] = time.time()
        if (d or {}).get("geste"):
            _etat["touche_a"] = time.time()
    return {}


def visible() -> bool:
    """L'encadré est-il à l'écran ? (sa page l'a dit, et sa fenêtre vit encore)"""
    p = _proc["p"]
    if p is not None and p.poll() is not None:
        return False
    return bool(_etat["page"].get("visible")) and time.time() - _etat["vu"] < 45


def au_premier_plan(delai: float = 180.0) -> bool:
    """JB parle-t-il sans doute de l'encadré ? Visible, et sous la souris ou montré, touché, commandé il y a peu."""
    if not visible():
        return False
    if _etat["page"].get("survol"):
        return True
    return time.time() - max(_etat["montre_a"], _etat["touche_a"]) < delai


def courant() -> dict | None:
    """L'artefact affiché (ou le dernier)."""
    ident = _etat["page"].get("ident")
    return (trouver(ident) if ident else None) or (_etat["items"][-1] if _etat["items"] else None)


def document_courant(frais: float = 1800.0) -> dict | None:
    """Le document dont JB parle avec « raccourcis-le » : celui qui est affiché, sinon le dernier s'il est récent."""
    it = courant()
    if it is None or it["genre"] not in ("document", "liste", "reponse"):
        it = next((x for x in reversed(_etat["items"][-6:]) if x["genre"] == "document"), None)
    if it is None or it["donnees"].get("vivant"):
        return None
    if time.time() - max(it.get("t", 0), _etat["touche_a"]) > frais and not visible():
        return None
    if it["genre"] == "document":
        return it
    md = en_markdown(it)
    return {**it, "donnees": {**it["donnees"], "md": md}} if md else None


# --------------------------------------------------------------------------- mémoire sur le disque
def _dossier() -> Path:
    return _config.DATA / "artefacts"


def retenir(item: dict) -> None:
    """Garde l'artefact dans data/artefacts (borné : les petites cartes partent d'abord)."""
    if item["genre"] not in RETENUS or os.environ.get("JARVIS_SANS_MEMOIRE"):
        return
    try:
        d = _dossier()
        nom = re.sub(r"[^A-Za-z0-9_-]+", "-", str(item["ident"]))[:80]
        f = d / f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(item.get('t') or time.time()))}_{item['genre']}_{nom}.json"
        for vieux in d.glob(f"*_{item['genre']}_{nom}.json"):
            if vieux != f:
                vieux.unlink(missing_ok=True)
        _config.ecrire_texte(f, json.dumps({k: v for k, v in item.items() if k != "seq"}, ensure_ascii=False))
        tous = sorted(d.glob("*_*_*.json"))
        for vieux in [x for x in tous if "_reponse_" in x.name][:-60]:
            vieux.unlink(missing_ok=True)
        for vieux in [x for x in tous if "_reponse_" not in x.name][:-(GARDER_DISQUE - 60)]:
            vieux.unlink(missing_ok=True)
    except (OSError, TypeError, ValueError) as e:
        print(f"[artefacts] non gardé : {type(e).__name__}: {e}")


def historique(limite: int = 60, complet: bool = False) -> list[dict]:
    """Les artefacts gardés, du plus récent au plus ancien : {cle, titre, genre, t, question}, et leur texte si `complet`."""
    out = []
    try:
        fichiers = sorted(_dossier().glob("*_*_*.json"), reverse=True)
    except OSError:
        return []
    for f in fichiers:
        if len(out) >= limite:
            break
        try:
            it = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        d = it.get("donnees") or {}
        out.append({"cle": f.name, "titre": it.get("titre", ""), "genre": it.get("genre", ""), "t": it.get("t", 0),
                    "texte": str(d.get("md") or d.get("texte") or "")[:6000] if complet else "",
                    "ident": it.get("ident", ""), "sous_titre": it.get("sous_titre", ""),
                    "question": str((it.get("donnees") or {}).get("question") or "")})
    return out


def remontrer(cle: str = "") -> dict | None:
    """Rouvre un artefact gardé (cle : nom donné par historique()) ; sans clé, le dernier affiché."""
    if not cle:
        if _etat["items"]:
            it = courant()
            _etat["montre_a"] = time.time()
            commande("montrer", ident=it["ident"])
            _fenetre()
            return it
        h = historique(1)
        if not h:
            return None
        cle = h[0]["cle"]
    if "/" in cle or "\\" in cle or not cle.endswith(".json"):
        return None
    try:
        it = json.loads((_dossier() / cle).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    with _lock:
        _etat["items"] = [x for x in _etat["items"] if x["ident"] != it["ident"]]
        _etat["items"].append(it)
        del _etat["items"][:-GARDER]
        _etat["seq"] += 1
        it["seq"] = _etat["seq"]
        _etat["montre_a"] = time.time()
        _lock.notify_all()
    commande("montrer", ident=it["ident"])
    _fenetre()
    return it


# --------------------------------------------------------------------------- place, taille et réglages retenus
_memo_cache: dict = {"f": None, "d": None}


def _ancienne_place() -> dict:
    """La place choisie par JB avec l'encadré d'avant (data/apercu_place.json, pixels logiques) : elle est reprise."""
    try:
        from . import fenetre
        p, sc = json.loads((_config.DATA / "apercu_place.json").read_text(encoding="utf-8")), fenetre.scale() or 1.0
        return {"petit": [max(260, int(p["w"]))], "pos": [int(p["x"] * sc), int(p["y"] * sc)]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def memo() -> dict:
    """{"pos": [x, y] (pixels de l'écran) si JB a déplacé la fenêtre, "doc": [l, h], "petit": [l] (pixels logiques) s'il
    l'a redimensionnée, "theme": sombre | clair, "zoom": 1.0}."""
    f = _dossier() / "fenetre.json"
    if _memo_cache["f"] != f:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = _ancienne_place()
        _memo_cache.update(f=f, d=d if isinstance(d, dict) else {})
    return _memo_cache["d"]


def noter(**valeurs) -> dict:
    d = memo()
    for k, v in valeurs.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    try:
        _config.ecrire_texte(_dossier() / "fenetre.json", json.dumps(d))
    except OSError as e:
        print(f"[artefacts] réglages non gardés : {e}")
    return d


def preferences() -> dict:
    a = {}
    try:
        from .tools.registry import runtime
        a = (runtime.config or {}).get("artefacts") or {}
    except Exception:
        pass
    d = memo()
    return {"theme": d.get("theme") or a.get("theme") or "sombre", "zoom": float(d.get("zoom") or 1.0),
            "duree": int(a.get("duree_carte", 40) or 0)}


def _nombre(v, defaut=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def _noter_fenetre(d) -> dict:
    """La fenêtre dit où JB l'a posée (pos) et la taille qu'il lui a donnée (l, h, en pixels logiques)."""
    d = d if isinstance(d, dict) else {}
    out = {}
    if isinstance(d.get("pos"), (list, tuple)) and len(d["pos"]) == 2:
        out["pos"] = [int(_nombre(d["pos"][0])), int(_nombre(d["pos"][1]))]
    if d.get("libre"):                                  # « remets-le à sa place » : de nouveau près de la forme
        out["pos"] = None
    if d.get("l"):
        l, h = int(max(300, _nombre(d["l"]))), int(max(160, _nombre(d.get("h"), 400)))
        profil = d.get("profil") if d.get("profil") in ("doc", "studio") else "petit"
        out[profil] = [l] if profil == "petit" else [l, h]
    noter(**out)
    return {"memo": True}


def _noter_prefs(d) -> dict:
    d = d if isinstance(d, dict) else {}
    if d.get("theme") in ("sombre", "clair"):
        noter(theme=d["theme"])
    if d.get("zoom"):
        noter(zoom=round(min(1.8, max(0.8, _nombre(d["zoom"], 1.0))), 2))
    return preferences()


def _cocher(d) -> dict:
    """Une case ou une étape cochée dans un document ou une recette : retenue avec lui."""
    it = trouver(str((d or {}).get("ident") or ""))
    if it is None:
        return {}
    c = set(it["donnees"].get("coches") or [])
    (c.add if d.get("oui") else c.discard)(str(d.get("cle"))[:40])
    with _lock:
        it["donnees"]["coches"] = sorted(c)[:400]
    retenir(it)
    return {}


def en_markdown(item: dict) -> str:
    """L'artefact en markdown (copier, enregistrer, retoucher). « » s'il ne s'y prête pas (météo, mémoire…)."""
    d, g, t = item.get("donnees") or {}, item.get("genre"), item.get("titre", "")
    if g == "document":
        return str(d.get("md") or "")
    if g == "reponse":
        return f"# {t}\n\n{d.get('texte', '')}"
    if g == "liste":
        out = [f"# {t}", str(d.get("intro") or "")]
        if d.get("style") == "tableau":
            out += ["| " + " | ".join(map(str, d.get("colonnes") or [])) + " |\n|" + "---|" * len(d.get("colonnes") or []) + "\n"
                    + "\n".join("| " + " | ".join(map(str, l)) + " |" for l in d.get("lignes") or [])]
        else:
            out += ["\n".join(f"{i + 1}. {x}" if d.get("style") == "etapes" else f"- {x}" for i, x in enumerate(d.get("items") or []))]
        return "\n\n".join(x for x in out + [str(d.get("conclusion") or "")] if x)
    if g == "recette":
        ingr = [x if isinstance(x, dict) else {"nom": x} for x in d.get("ingredients") or []]
        infos = [f"{n} : {d[k]}" for k, n in (("preparation", "Préparation"), ("cuisson", "Cuisson"), ("portions", "Personnes")) if d.get(k)]
        return "\n\n".join(x for x in (
            f"# {t}", f"*{' · '.join(infos)}*" if infos else "", "## Ingrédients",
            "\n".join(f"- [ ] {x.get('nom', '')}{' : ' + str(x['quantite']) if x.get('quantite') else ''}" for x in ingr),
            "## Étapes", "\n".join(f"{i + 1}. {x}" for i, x in enumerate(d.get("etapes") or [])),
            f"> Astuce : {d['astuce']}" if d.get("astuce") else "") if x)
    if g == "liens":
        return f"# {t}\n\n" + "\n".join(f"- [{x.get('titre', '')}]({x.get('url', '')})" for x in d.get("items") or [])
    if g == "html":
        import html as _h
        x = re.sub(r"(?i)</t[dh]>\s*<t[dh][^>]*>", " | ", str(d.get("html") or ""))
        x = re.sub(r"(?i)<h\d[^>]*>", "\n## ", x)
        x = re.sub(r"(?i)<li[^>]*>", "\n- ", x)
        x = re.sub(r"(?i)</?(?:tr|p|div|br|ul|ol|table|h\d)[^>]*>", "\n", x)
        x = _h.unescape(re.sub(r"<[^>]+>", "", x))
        return f"# {t}\n\n" + re.sub(r"\n\s*\n+", "\n\n", x).strip()
    return ""


def _mot(vieux: str):
    """Le mot tel qu'il est écrit dans le document, où qu'il soit, majuscule ou non (« paul » trouve « Paul », pas « Pauline »)."""
    v = r"\s+".join(re.escape(x) for x in str(vieux).replace("’", "'").split()).replace("'", "['’]")
    return re.compile(rf"(?<!\w){v}(?!\w)", re.I)


def compter(vieux: str) -> int:
    it = courant()
    md = str(it["donnees"].get("md") or "") if it and it["genre"] == "document" and not it["donnees"].get("vivant") else ""
    return len(_mot(vieux).findall(md)) if md and str(vieux).strip() else 0


def nouvelle_version(it: dict, md: str, modif: str = "", titre: str = "") -> dict:
    """Le document retouché, en version suivante : celle d'avant reste juste avant, dans la flèche ‹."""
    d = {**it["donnees"], "md": md, "vivant": False, "note": "", "modif": modif, "parent": it["ident"],
         "version": int(it["donnees"].get("version") or 1) + 1}
    ident = f"doc-{int(time.time() * 1000)}"
    montrer("document", titre or it["titre"], d, ident=ident)
    return trouver(ident)


def remplacer(vieux: str, neuf: str) -> int:
    """Remplace un mot partout dans le document affiché. Combien de fois."""
    it, n = courant(), compter(vieux)
    if not n:
        return 0
    mot = _mot(vieux)

    def met(m) -> str:                                  # « Le désert » → « La plage » en tête de phrase garde sa majuscule
        return neuf[:1].upper() + neuf[1:] if m.group(0)[:1].isupper() and not m.group(0).isupper() else neuf
    nouvelle_version(it, mot.sub(met, it["donnees"]["md"]), "remplacer", mot.sub(met, it["titre"]))
    return n


def enlever(phrase: str) -> str:
    """« Enlève la partie sur les personnages » : le nom de ce qui est parti, ou « » (introuvable)."""
    from . import document
    it = courant()
    if it is None or it["genre"] != "document" or it["donnees"].get("vivant"):
        return ""
    md = str(it["donnees"].get("md") or "")
    c = document.cible(phrase, md)
    if c is None or c["sorte"] == "titre":
        return ""
    nouvelle_version(it, document.enlever(md, c), "retirer")
    return c["nom"]


def renommer(titre: str) -> str:
    """Donne un nouveau titre au document affiché. Le titre mis, ou « »."""
    it = courant()
    titre = " ".join(str(titre).split()).strip(" .«»\"")
    if it is None or it["genre"] != "document" or not titre:
        return ""
    titre, md = titre[:1].upper() + titre[1:], str(it["donnees"].get("md") or "")
    md = re.sub(r"\A\s*#[ \t]+[^\n]*", lambda m: f"# {titre}", md, count=1) if re.match(r"\s*#[ \t]+\S", md) else f"# {titre}\n\n{md}"
    maj(it["ident"], {"md": md}, titre=titre, garder=True)
    return titre


def _item_de(d) -> dict | None:
    return trouver(str((d or {}).get("ident") or "")) or courant()


def copier(d=None) -> dict:
    """Met l'artefact dans le presse-papiers : texte propre, et version mise en forme pour Word ou Outlook."""
    it = _item_de(d)
    md = en_markdown(it) if it else ""
    from . import document_export as E
    brut = str((d or {}).get("texte") or "")                # un bloc de code : tel quel
    if not brut and not md:
        return {"ok": False, "message": "Rien à copier."}
    ok = E.presse_papiers(brut or E.texte_simple(md), "" if brut else E.html_simple(md))
    return {"ok": ok, "message": "Copié." if ok else "Le presse-papiers est occupé par un autre logiciel."}


def enregistrer(d=None) -> dict:
    """Enregistre l'artefact dans Documents\\Jarvis, ou {"lieu": bureau | telechargements} : {"format": pdf | docx | md} → {"ok", "chemin", "message"}."""
    from . import document_export
    it = _item_de(d)
    if it is None:
        return {"ok": False, "message": "Rien n'est affiché."}
    return document_export.enregistrer(it, str((d or {}).get("format") or "pdf"), str((d or {}).get("lieu") or ""))


def bouger() -> None:
    """L'encadré doit se reposer (l'encadré de lecture de la voix coupée vient d'apparaître ou de partir)."""
    with _lock:
        _etat["pl"] += 1
        _lock.notify_all()


def montre_depuis(t: float) -> bool:
    """Un artefact a-t-il été montré depuis l'instant t (time.time()) ?"""
    return _etat["montre_a"] >= t


def _sauver(item: dict) -> None:
    """Le dernier artefact, en page autonome dans data/fiches (consultable plus tard, et pour les essais)."""
    if item["genre"] in ("attente", "html", "document", "reponse"):     # gardés ailleurs (retenir) ; une fiche « html » est déjà enregistrée par l'outil afficher
        return
    try:
        folder = _config.DATA / "fiches"
        folder.mkdir(parents=True, exist_ok=True)
        for old in sorted(folder.glob("*.html"))[:-30]:
            old.unlink(missing_ok=True)
        page = page_autonome([item])
        slug = "".join(c if c.isalnum() else "-" for c in item["titre"].lower())[:40].strip("-") or "fiche"
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.html").write_text(page, encoding="utf-8")
    except OSError as e:
        print(f"[artefacts] fiche non enregistrée : {e}")


def _plus() -> str:
    out = []
    for f in (PLUS, RENDU, STUDIO_JS, DOCUMENT):
        try:
            out.append(f.read_text(encoding="utf-8"))
        except OSError:
            pass
    return "\n;\n".join(out)


def page_autonome(items: list) -> str:
    """La page avec ces artefacts dedans (sans serveur) : essais et aperçus. plus.js y est incorporé."""
    page = PAGE.read_text(encoding="utf-8").replace(
        '<script src="/plus.js"></script>', "<script>\n" + _plus().replace("</script", "<\\/script") + "\n</script>")
    return page.replace(
        "/*__DONNEES__*/", "window.ARTEFACTS = " + json.dumps(items, ensure_ascii=False).replace("</", "<\\/") + ";")


# --------------------------------------------------------------------------- serveur
def _serveur() -> str:
    if _etat["server"] is not None:
        return f"http://127.0.0.1:{_etat['port']}/?t={_etat['token']}"
    _etat["token"] = secrets.token_urlsafe(16)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _ok(self) -> bool:
            return parse_qs(urlparse(self.path).query).get("t", [""])[0] == _etat["token"]

        def _send(self, code: int, body, ctype: str = "application/json; charset=utf-8") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if urlparse(self.path).path == "/plus.js":          # du code, sans données : servi sans jeton
                return self._send(200, _plus().encode("utf-8"), "text/javascript; charset=utf-8")
            if not self._ok():
                return self._send(403, {"erreur": "jeton"})
            url = urlparse(self.path)
            if url.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/etat":
                q = parse_qs(url.query)
                try:
                    after = int(q.get("apres", ["0"])[0])
                    pl = int(q.get("pl", ["-1"])[0])
                    nc = int(q.get("c", ["-1"])[0])
                except ValueError:
                    after, pl, nc = 0, -1, -1
                peu = q.get("d", ["0"])[0] == "1" and after > 0      # seulement ce qui a changé (document qui s'écrit)
                with _lock:
                    _etat["vu"] = time.time()
                    if _etat["seq"] == after and (pl < 0 or pl == _etat["pl"]) and (nc < 0 or nc == _etat["ncmd"]):
                        _lock.wait(20)
                    _etat["vu"] = time.time()
                    items = [x if not peu or x.get("seq", 0) > after else {"ident": x["ident"], "seq": x.get("seq", 0)}
                             for x in _etat["items"]]
                    out = json.dumps({"seq": _etat["seq"], "items": items, "pl": _etat["pl"], "c": _etat["ncmd"],
                                      "cmds": [x for x in _etat["cmds"] if x["n"] > nc] if nc >= 0 else [],
                                      "prefs": preferences()}, ensure_ascii=False).encode("utf-8")
                return self._send(200, out)              # hors du verrou : une page lente ne bloque pas l'écriture
            if url.path == "/studio":                         # générations du Studio (état en cache)
                return self._send(200, studio() if callable(studio) else {"seq": 0, "lignes": []})
            if url.path == "/place":
                try:
                    h = float(parse_qs(url.query).get("h", ["300"])[0])
                except ValueError:
                    h = 300.0
                return self._send(200, place(h, parse_qs(url.query).get("profil", ["petit"])[0]))
            if url.path == "/historique":
                return self._send(200, {"items": historique()})
            return self._send(404, {"erreur": "inconnu"})

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))     # lu d'abord : réponse propre
            if not self._ok():
                return self._send(403, {"erreur": "jeton"})
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = {}
            path = urlparse(self.path).path
            if path == "/ouvrir":
                return self._send(200, {"ok": montrer_dans_explorateur(str(body.get("chemin") or ""))})
            if path == "/action":
                return self._send(200, action(str(body.get("nom") or ""), body.get("donnees")))

            return self._send(404, {"erreur": "inconnu"})

    class Serveur(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client) -> None:
            if not isinstance(sys.exc_info()[1], ConnectionError):      # la fenêtre fermée pendant qu'elle attendait : rien à dire
                super().handle_error(request, client)

    server = Serveur(("127.0.0.1", 0), Handler)
    _etat["server"], _etat["port"] = server, server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True, name="artefacts").start()
    return f"http://127.0.0.1:{_etat['port']}/?t={_etat['token']}"


def action(nom: str, donnees) -> dict:
    """Une action demandée par l'encadré : {"ok": bool, "resultat": ...} ou {"ok": False, "erreur": ...}."""
    fn = actions.get(nom)
    if fn is None:
        return {"ok": False, "erreur": f"action inconnue : {nom}"}
    try:
        return {"ok": True, "resultat": fn(donnees if donnees is not None else {})}
    except Exception as e:
        return {"ok": False, "erreur": f"{type(e).__name__}: {e}"[:300]}


def montrer_dans_explorateur(chemin: str) -> bool:
    """Clic de JB sur une ligne : l'Explorateur s'ouvre sur le fichier, sélectionné. Rien n'est lancé ni effacé."""
    p = Path(chemin)
    if not chemin or not p.exists() or sys.platform != "win32":
        return False
    try:
        subprocess.Popen(["explorer", "/select,", str(p)] if p.is_file() else ["explorer", str(p)])
        return True
    except OSError:
        return False


LARGEUR = 400                # largeur de l'encadré, pixels logiques (l'écran à 100 %)
ancre = None                 # bulle de Jarvis : fonction () -> (x, y, largeur, hauteur) en pixels écran (widget.py)
_proc = {"p": None, "sans": False, "fin": False}      # sans : l'encadré ne peut pas s'ouvrir ici (repli : Edge)


def _part_max() -> float:
    """Part de l'écran que prend au plus une petite carte ; réglable (« fais l'artefact plus petit »)."""
    try:
        from .tools.registry import runtime
        return max(0.2, min(0.9, float(((runtime.config or {}).get("artefacts") or {}).get("hauteur_max") or 0.66)))
    except (TypeError, ValueError):
        return 0.66


def place(hauteur_css: float, profil: str = "petit") -> dict:
    """Où poser l'encadré, en pixels logiques : juste au-dessus de la bulle, aligné sur son bord droit, à la
    hauteur du contenu (au plus les deux tiers de l'écran). Sans bulle (fenêtre de conversation seule) : en bas à
    droite. profil « doc » : une vraie page à lire, plus large et de hauteur fixe. Si JB l'a déplacé (memo), « pos »
    donne sa place à lui, en pixels de l'écran ; s'il l'a redimensionné, sa taille à lui."""
    from . import fenetre
    sc = fenetre.scale() or 1.0
    left, top, right, bottom = (v / sc for v in fenetre.work_area())
    m, doc = memo(), profil in ("doc", "studio")
    if profil == "studio":                              # le Studio entier : ses colonnes ont besoin de largeur
        w, h = m.get("studio") or (max(900, (right - left) * 0.66), (bottom - top) * 0.88)
    elif doc:
        w = max(520, min(720, (right - left) * 0.40))
        h = (bottom - top) * 0.80
        if m.get("doc"):
            w, h = m["doc"]
    else:
        w = (m.get("petit") or [LARGEUR])[0]
        h = max(120, min(float(hauteur_css or 300), (bottom - top) * _part_max()))
    w, h = min(w, right - left), min(h, bottom - top)
    a = None
    try:
        a = ancre() if callable(ancre) else None
    except Exception:
        a = None
    if a:
        ax, ay, aw, ah = (v / sc for v in a)
        x, y = ax + aw - w - 12, ay - h - 8
        if y < top and ay - 8 - top >= (420 if doc else 260):   # contenu haut : l'encadré défile, il reste au-dessus
            h, y = ay - 8 - top, top
        elif y < top:                                       # pas la place au-dessus : à gauche de la bulle
            x, y = ax - w - 8, max(top, ay + ah - h)
    else:
        x, y = right - w - 16, bottom - h - 16
    x, y = max(left, min(x, right - w)), max(top, y)
    if os.environ.get("JARVIS_APERCU_HORS_ECRAN"):           # essais : la vraie fenêtre, mais hors de l'écran
        x -= 5000
    out = {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}
    if m.get("pos"):
        out["pos"] = m["pos"]
    return out


def _sans_fenetre() -> bool:
    return bool(os.environ.get("JARVIS_SANS_FENETRE")) or Path(sys.argv[0] or "").name.startswith(("test_", "autotest"))


def preparer() -> None:
    """Une question vient d'être posée : sa petite carte arrivera avec la réponse. La fenêtre se lance dès maintenant, en
    fond et cachée, pendant que le modèle réfléchit (une à deux secondes gagnées, la première fois). Rien si elle est déjà
    là, ou si pywebview manque."""
    p = _proc["p"]
    if _sans_fenetre() or _proc["sans"] or (p is not None and p.poll() is None):
        return
    threading.Thread(target=_fenetre, kwargs={"cachee": True}, daemon=True, name="apercu-avance").start()


_lancement = threading.Lock()                         # une seule fenêtre, même demandée deux fois au même instant


def _fenetre(cachee: bool = False, essai: bool = False) -> str:
    """Montre l'encadré. Lancé une fois (processus jarvis.apercu, fenêtre sans bord) ; ensuite la page reçoit
    chaque nouveau résultat, se remontre et s'ajuste toute seule."""
    if _sans_fenetre() and not essai:
        return "non ouverte (mode test)"           # jamais de fenêtre sur l'écran de JB pendant les essais
    with _lancement:
        return _lancer(cachee)


def _lancer(cachee: bool) -> str:
    url = _serveur()
    p = _proc["p"]
    if p is not None and p.poll() is None:
        return "affichée"
    now = time.time()
    if now - _etat["ouverte_a"] < 8 and now - _etat["vu"] < 30:
        return "affichée"
    if not _proc["sans"]:
        _etat["ouverte_a"], _proc["fin"] = now, False
        try:
            import webview  # noqa: F401
            flags = 0x08000000 if sys.platform == "win32" else 0      # CREATE_NO_WINDOW : pas de console
            exe = sys.executable
            if exe.lower().endswith("python.exe") and Path(exe[:-10] + "pythonw.exe").exists():
                exe = exe[:-10] + "pythonw.exe"
            avant = 0
            try:
                import ctypes
                avant = int(ctypes.windll.user32.GetForegroundWindow() or 0)
            except Exception:
                pass
            p = _proc["p"] = subprocess.Popen([exe, "-m", "jarvis.apercu", url, str(avant)] + ([f"cachee={int(now * 1000)}"] if cachee else []),
                                              cwd=str(Path(__file__).resolve().parent.parent), creationflags=flags)
            threading.Thread(target=_veiller, args=(p, url, now), daemon=True, name="apercu-veille").start()
            return "affichée"
        except ImportError:
            _proc["sans"] = True
            print("[artefacts] pywebview absent : aperçu dans une fenêtre d'application (avec barre de titre)")
        except OSError as e:
            print(f"[artefacts] encadré non lancé : {e}")
    return "non ouverte" if cachee else _navigateur(url)


def _veiller(p, url: str, lance: float) -> None:
    """L'encadré s'est arrêté tout de suite, sans que sa page se soit chargée (WebView2 absent ou abîmé) : la même page
    s'ouvre dans une fenêtre d'Edge, et les suivantes aussi. JB ne reste pas devant rien."""
    try:
        p.wait(20)
    except subprocess.TimeoutExpired:
        return
    if _proc["fin"] or _etat["vu"] > lance:                 # arrêté normalement
        return
    _proc["sans"] = True
    print("[artefacts] l'encadré ne démarre pas (WebView2 ?) : fenêtre d'application à la place")
    if _etat["montre_a"] >= lance - 5:
        _navigateur(url)


def _navigateur(url: str) -> str:
    """La page dans une fenêtre d'application d'Edge ou de Chrome. Déjà ouverte, elle se met à jour seule : elle est
    seulement ramenée devant, sans prendre le clavier."""
    if time.time() - _etat["vu"] < 30:
        from . import fenetre
        h = fenetre.find("Jarvis · Aperçu")
        if h:
            import ctypes
            if ctypes.windll.user32.IsIconic(h):
                ctypes.windll.user32.ShowWindow(h, 4)       # SW_SHOWNOACTIVATE
            fenetre.topmost(h, True)
            fenetre.topmost(h, False)
        return "affichée"
    from .hud import find_browser
    exe = find_browser()
    dernier = _etat["items"][-1] if _etat["items"] else {}
    g = place(420, "doc" if dernier.get("genre") == "document" else "petit")
    if exe:
        profile = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Jarvis" / "apercu"
        try:
            subprocess.Popen([exe, f"--app={url}", f"--window-size={g['w']},{g['h']}", f"--window-position={g['x']},{g['y']}",
                              f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check"])
            return "affichée"
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)
    return "affichée dans le navigateur"


def ouvrir_cadre() -> str:
    """L'encadré sans nouvel artefact (bandeau du Studio) : lancé s'il ne l'est pas ; sinon la page se remontre
    d'elle-même."""
    return _fenetre()


def fermer() -> None:
    """À l'arrêt de Jarvis : l'encadré (processus lancé par Jarvis) s'en va aussi."""
    p, _proc["fin"] = _proc["p"], True
    if p is not None and p.poll() is None:
        p.terminate()


actions.update({"page": _ecouter_page, "fenetre": _noter_fenetre, "prefs": _noter_prefs, "cocher": _cocher, "copier": copier,
                "enregistrer": enregistrer, "remontrer": lambda d: bool(remontrer(str((d or {}).get("cle") or "")))})


import atexit  # noqa: E402
atexit.register(fermer)
