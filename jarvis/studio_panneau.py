"""Panneau « Nouvelle création » : piloter le Studio (http://127.0.0.1:8190) en une phrase, sans l'ouvrir.

« fais-moi une vidéo de 10 s en qualité normale : mon fils, dont je te donne la photo, sur cette vidéo de chevalier
qui rugit » → l'encadré de Jarvis (au-dessus de la bulle) montre un petit panneau prérempli :
- zones glisser-déposer pour la photo et/ou la vidéo, selon ce que la phrase réclame ;
- durée, qualité (Éclair / Rapide / Normal / Soigné), format, « voir la photo transformée avant la vidéo »,
  « améliorer la photo d'abord », « passer devant la file ».
JB valide (bouton Créer, ou « vas-y » à la voix). Jarvis envoie au Studio en mode automatique (« ✨ Le Studio
choisit tout » : le petit modèle local découpe la demande, chaîne les étapes), suit l'avancement dans le même
panneau, prévient quand une étape attend son accord (▶ Lancer, ou « lance la vidéo ») et montre le résultat.

Le mode automatique du Studio ne sait pas encore mettre un visage sur une vidéo FOURNIE : Jarvis appelle alors
directement les modes spéciaux du Studio, comme son mode « Changer un visage » (BFS vidéo, recette 26 ; ReActor
vidéo, recette 18 ; sur une photo : BFS 25, ReActor 17).

RÈGLE FERME (studio_guard) : rien d'intime ni de sexuel à partir de la photo ou de la vidéo d'une vraie personne. Vérifié à
l'ouverture, au lancement et au choix d'un LoRA, sur la phrase, le texte du panneau et le nom des fichiers.

État tenu ici (côté Jarvis) : la page de l'encadré n'est qu'un affichage, elle relit l'état toutes les 1,5 s
(action `studio_p_etat`) et envoie chaque changement (`studio_p_maj`). Ainsi « vas-y » à la voix lance exactement
ce que le panneau montre, et un nouvel artefact par-dessus ne perd rien."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import studio_guard

A = "/studio-api"
QUALITES = {"flash": "Éclair", "normal": "Normal", "hd": "HD", "soigne": "Soigné"}   # comme la page du Studio
FORMATS = {"port": "Portrait", "land": "Paysage", "square": "Carré"}
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".mkv")
MAX_OCTETS = 400 * 1024 * 1024            # fichier glissé dans le panneau : au-delà, refusé (lu en mémoire)
GARDER = 6                                 # panneaux gardés en mémoire

_lock = threading.RLock()
_panneaux: dict[str, dict] = {}
_ordre: list[str] = []
_fil = {"t": None}
_cache = {"catalogue": None, "t": 0.0, "personnes": None, "tp": 0.0}


# --------------------------------------------------------------------------- outils de texte
def fold(text: str) -> str:
    from .direct import fold as _f
    return _f(str(text or "").replace("’", "'"))


# Une demande de création : verbe + (une) vidéo/image/photo…, ou « anime cette photo », ou « mets le visage … sur … »
CREER = re.compile(
    r"\b(?:fais|fait|faire|cree|creer|genere|generer|realise|realiser|prepare|preparer|fabrique|sors|monte)"
    r"(?:[ -](?:moi|nous|lui|leur))?\s+(?:vite\s+)?(?:une|un|des|ma|la|le)\s+(?:petite?s?\s+|courte?s?\s+|longue?s?\s+|"
    r"belle?s?\s+|nouvelle?s?\s+|jolie?s?\s+)?(?P<w>videos?|images?|photos?|clips?|films?|animations?|dessins?)\b|"
    r"\b(?:je veux|j'aimerais|je voudrais|on fait|on va faire|tu me fais|tu peux me faire|peux tu me faire)\s+"
    r"(?:une|un)\s+(?:petite?\s+|courte?\s+|belle?\s+)?(?P<w2>video|image|photo|clip|film|animation)\b|"
    r"\b(?P<anim>anime|animer|fais bouger|faire bouger)\b\s+(?:moi\s+)?(?:cette|la|ma|sa|une|ce|le|mon)\s+"
    r"(?:photo|image|dessin|portrait)|"
    r"\b(?P<swap>mets|met|mettre|colle|coller|place|placer|remplace|change|echange)\b(?:[ -]moi)?\s+(?:le|la|les|un|son|sa|ma|mon)\s+"
    r"(?:visage|tete|figure|face)\b")
SRC_VIDEO = re.compile(
    r"\b(?:sur|dans|a partir de|a partir d'|depuis|avec|de|d')\s*(?:cette|la|ma|une|ta|sa|ces|mes)\s+videos?\b|"
    r"\bcette video\b|\b(?:je te|je vais te|que je te)\s+(?:donne|donner|envoie|envoyer|passe|passer|file|glisse)\s+"
    r"(?:la|une|ma|cette|sa)\s+video|\bvideo\s*,?\s*(?:que|dont)\s+je\s+te\s+(?:donne|envoie|passe|glisse)")
SRC_PHOTO = re.compile(
    r"\bdont je (?:te|vais te) (?:donne|donner|envoie|envoyer|passe|passer|file|glisse)\b|"
    r"\b(?:je te|je vais te|que je te)\s+(?:donne|donner|envoie|envoyer|passe|passer|file|glisse)\s+(?:la|une|ma|sa|cette|ta|les|des|ses|mes)\s+photos?|"
    r"\b(?:a partir|depuis|avec|de|d'|sur)\s*(?:de |d')?\s*(?:cette|ma|sa|ta|la|ces|mes|ses|une|son)\s+(?:photo|image|selfie|portrait)s?\b|"
    r"\b(?:cette|ma|sa|ces|mes|ses) (?:photo|image|selfie)s?\b|\banime\w*\s+(?:cette|la|ma|sa|une)\s+(?:photo|image)")
PERSONNE = re.compile(
    r"\b(?:mon fils|ma fille|mon garcon|mon gamin|mon petit|ma petite|ma femme|mon mari|ma copine|mon copain|"
    r"mon neveu|ma niece|ma mere|mon pere|ma maman|mon papa|ma soeur|mon frere|mes enfants|(?:de|avec|sur|et|c'est) moi\b|"
    r"(?<![-\w])moi (?:en|qui|avec|habille|deguise)\b)")
APERCU = re.compile(
    r"(?:montre|montrer|fais voir|faire voir|voir|valide|valider|verifie|verifier|regarde|regarder)[^.;:]{0,30}"
    r"(?:photo|image)[^.;]{0,30}(?:avant|d'abord|en premier)|(?<!amelior)(?<!ameliore )(?:photo|image) avant la video|"
    r"(?:avant de lancer|avant la video)[^.;]{0,30}(?:montre|voir|valide)")
AMELIORER = re.compile(
    r"amelior\w*\s+(?:d'abord\s+)?(?:la|ma|sa|cette)\s+photo|(?:photo|image)\s+(?:plus nette|amelioree|en meilleure qualite)|"
    r"rend\w*\s+(?:la|ma|sa)\s+photo\s+(?:plus )?nette|seedvr|nettoie\w*\s+(?:la|ma|sa)\s+photo")
# « ouvre l'éditeur » : le petit panneau vide au-dessus de Jarvis (« ouvre le studio » reste la page web du Studio)
OUVRIR = re.compile(
    r"^\W*(?:(?:dis |hey |ok )?jarvis\W*)?(?:(?:tu peux |peux tu |stp )?(?:m'|me )?)?"
    r"(?:(?:ouvre|ouvrir|affiche|afficher|montre|montrer|donne|donner|sors|sortir)(?:[ -]moi)?\s+"
    r"(?:l'editeur|l editeur|le panneau|la boite|la box|le petit panneau|l'encadre|le cadre|l'edition rapide|l'atelier)"
    r"(?:\s+(?:de creation|du studio|studio|rapide|de montage|video|d'images?))?|"
    r"(?:ouvre|ouvrir|affiche|afficher|montre|montrer|donne|donner|sors|sortir|lance|lancer)(?:[ -]moi)?\s+"   # « l'éditeur vidéo », « le studio vidéo », « l'outil de montage »
    r"(?:l'|l |le |la |ton |ta |mon |ma )?(?:editeur|studio|atelier|panneau|fenetre|outil|module)\s+(?:de |du |d'|des )?(?:videos?|montage|creation|edition)|"
    r"(?:une |la )?nouvelle creation|edition rapide|(?:ouvre|lance)(?:[ -]moi)? (?:une |l')?edition rapide)"
    r"(?:\W+(?:jarvis|stp|s'il te plait|merci))*\W*$")



# proches dits « mon fils »… : la personne du même nom dans « Mes personnes » du Studio (photo prise d'office). Aucun prénom
# ici : ils viennent du réglage studio_app.proches (« mon fils: Tom ») ou de ce que Jarvis a retenu (« mon fils s'appelle Tom »)
MEMES = {"mon garcon": "mon fils", "mon gamin": "mon fils", "mon petit": "mon fils", "ma petite": "ma fille", "ma copine": "ma femme",
         "mon copain": "mon mari", "ma maman": "ma mere", "mon papa": "mon pere"}

# le décor change seulement si la phrase le demande (sinon « garder le décor » reste coché)
DECOR = re.compile(
    r"(?:change|changer|nouveau|nouvel|autre|remplace|remplacer|enleve|efface)\w*\s+(?:le |de |un |d'|l')?(?:decor|fond|arriere plan|paysage)|"
    r"\b(?:dans|sur|a|en|au|vers)\s+(?:la |le |l'|une |un |les |des )?(?:lune|espace|plage|foret|jungle|ville|montagne|mer|ocean|desert|"
    r"chateau|ciel|neige|stade|savane|volcan|grotte|ile|banquise|mars|cosmos|nuages|pyramides?|campagne|studio photo)\b|"
    r"\bsans (?:garder|conserver) le decor\b")
NON_VISAGE = re.compile(r"\bsans (?:garder|conserver) (?:le |son |mon |ton )?visage\b|\bpas besoin (?:de garder|du) visage\b")
NON_AMELIORER = re.compile(r"\bsans (?:amelior\w*|upscale|seedvr|rendre (?:la photo )?(?:plus )?nette)\b|\bpas (?:la peine )?d'amelior")

DEVANT = re.compile(r"(?:en priorite|prioritaire|passe(?:r)? devant|en premier dans la file|tout de suite|en urgence|vite fait)")

QUAL_MOTS = [
    (r"eclair|flash|ultra rapide|tres rapide|express|brouillon", "flash"),
    (r"rapide|vite", "flash"),
    (r"normale?|standard|moyenne?|classique", "normal"),
    (r"soignee?|maximale?|max|meilleure|top|premium|belle|superbe|parfaite?|la plus belle", "soigne"),
    (r"haute|hd|full hd|1080p?", "hd"),
]


def _qualite(f: str) -> tuple[str, str]:
    """(code, fragment reconnu) ; code vide si rien n'est dit."""
    for mots, code in QUAL_MOTS:
        m = re.search(rf"\b(?:videos?|images?|photos?|clips?)\s+(?:{mots})e?s?\b(?! (?:qui|que))", f)
        if m and code != "soigne":
            return code, m.group(0)[m.group(0).index(" ") + 1:]
        m = re.search(rf"\b(?:en |de |d'une |avec une |une )?(?:qualite|mode|version|rendu)\s+(?:{mots})\b|"
                      rf"\b(?:en |de |d'une |avec une |une )?(?:{mots})\s+qualite\b|\ben (?:mode )?(?:{mots})\b(?! (?:qui|que))", f)
        if m and not (mots.startswith("rapide") and re.search(r"\b(?:qui|que)\b", f[m.end():m.end() + 6])):
            return code, m.group(0)
    return "", ""


def _format(f: str) -> tuple[str, str]:
    for pat, code in ((r"portrait|vertical|verticale|telephone|story|tiktok|9 ?/ ?16", "port"),
                      (r"paysage|horizontal|horizontale|cinema|youtube|16 ?/ ?9|ecran large", "land"),
                      (r"carre|carree|instagram|1 ?/ ?1", "square")):
        m = re.search(rf"\b(?:videos?|images?|photos?)\s+((?:{pat})s?)\b", f)
        if m and m.group(1) not in ("portrait", "telephone", "cinema", "youtube", "story", "tiktok", "instagram"):
            return code, m.group(1)
        m = re.search(rf"\b(?:en |au |format |au format |en format )+(?:{pat})\b|\b(?:{pat.split('|')[1] if code != 'square' else 'carree?'})\b(?=,|$| et| en| de)", f)
        if m:
            return code, m.group(0)
    return "", ""


DUREE = re.compile(
    r"\b(?:(?:de |d'|d'une duree de |duree |pendant |sur |qui dure |longue de )\s*)?"
    r"(?P<n>\d+(?:[.,]\d+)?|une|un|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|quinze|vingt|"
    r"vingt cinq|trente|quarante|quarante cinq|cinquante|soixante|une demi)\s*"
    r"(?P<u>secondes?|sec|s|minutes?|min|mn)\b(?:\s+et\s+(?:demie?|\d+\s*(?:secondes?|s)))?")


def _duree(f: str) -> tuple[int, str]:
    from .direct import seconds
    for m in DUREE.finditer(f):
        frag = m.group(0)
        core_ = f"{m.group('n')} {m.group('u')}".replace(",", ".")
        if m.group("n") == "une demi" and m.group("u").startswith("min"):
            return 30, frag
        try:
            n = float(m.group("n").replace(",", "."))
            s = int(round(n * (60 if m.group("u").startswith("m") else 1)))
        except ValueError:
            s = seconds(core_) or 0
        if 1 <= s <= 1800:
            return s, frag
    return 0, ""


def analyser(texte: str, fichiers: list[str] | None = None) -> dict | None:
    """Ce que la phrase demande, ou None si ce n'est pas une demande de création.
    → {want, mode, prompt, duree, qualite, format, apercu, ameliorer, devant, besoin_photo, besoin_video,
       besoin_cible, personne}. mode : auto | visage_video | visage_photo."""
    orig = " ".join(str(texte or "").replace("’", "'").split())
    f = fold(orig)
    fichiers = [str(x) for x in (fichiers or [])]
    a_photo = any(x.lower().endswith(IMAGE_EXT) for x in fichiers)
    a_video = any(x.lower().endswith(VIDEO_EXT) for x in fichiers)
    m = CREER.search(f)
    if not m and not fichiers:
        return None
    if re.search(r"\b(?:comment|pourquoi|c'est quoi|qu'est ce que|est ce que tu sais|tu sais faire)\b", f[:30]):
        return None                                        # une question sur la création, pas une demande
    w = (m.group("w") or m.group("w2") or "") if m else ""
    swap = bool(m and m.group("swap"))
    anim = bool(m and m.group("anim"))
    video_mots = re.search(r"\b(?:video|clip|film|animation|anime|animer|bouger|bouge)\b", f)
    want = "video" if (w.startswith(("video", "clip", "film", "animation")) or anim
                       or (not w and video_mots)) else "image"
    # la vidéo SOURCE : une « vidéo » citée en dehors de la vidéo à créer (« sur cette vidéo de chevalier »)
    reste = f[:m.start()] + " " * (m.end() - m.start()) + f[m.end():] if m else f
    src_video = bool(SRC_VIDEO.search(reste)) or a_video
    src_photo = bool(SRC_PHOTO.search(reste)) or a_photo or anim
    pers = PERSONNE.search(f)
    nom = _personne_nommee(orig) or (_proche(pers.group(0)) if pers else "")
    visage = swap or bool(re.search(r"\b(?:visage|tete|figure)\s+(?:de|d')\b", f))
    if src_video and (src_photo or pers or nom or visage or swap):
        mode = "visage_video"                             # une vraie personne posée sur une vidéo fournie
        want = "video"
    elif visage and re.search(r"\bsur\s+(?:cette|la|une|ma|sa)\s+(?:photo|image)\b", f):
        mode = "visage_photo"
        want = "image"
    else:
        mode = "auto"
    duree, fd = _duree(f)
    qual, fq = _qualite(f)
    fmt, ff = _format(f)
    return {
        "want": want, "mode": mode, "prompt": nettoyer(orig, [fd, fq, ff]), "duree": duree, "qualite": qual,
        "format": fmt, "apercu": bool(APERCU.search(f)), "ameliorer": not NON_AMELIORER.search(f),
        "visage": not NON_VISAGE.search(f), "decor": not DECOR.search(f),
        "devant": bool(DEVANT.search(f)),
        "besoin_photo": mode != "auto" or src_photo or bool(pers) or bool(nom),
        "besoin_video": mode == "visage_video", "besoin_cible": mode == "visage_photo",
        "personne": nom or (pers.group(0) if pers else ""),
    }


def nettoyer(orig: str, fragments: list[str]) -> str:
    """La consigne pour le Studio, en français : la phrase sans « fais-moi une vidéo », ni durée, qualité, format,
    ni « dont je te donne la photo » (le panneau les montre à part)."""
    t = " " + orig + " "
    f = fold(t)

    def couper(a: int, b: int) -> None:
        nonlocal t, f
        t, f = t[:a] + " " + t[b:], f[:a] + " " + f[b:]
    for frag in [x for x in fragments if x]:
        i = f.find(frag)
        if i >= 0:
            couper(i, i + len(frag))
    pats = [
        r"^\W*(?:(?:dis |hey |ok )?jarvis\W*)?(?:(?:est ce que |stp |s'il te plait )?(?:tu peux |tu pourrais |peux tu |pourrais tu |tu veux bien )?(?:me |m')?)?"
        r"(?:fais|fait|faire|cree|creer|genere|generer|realise|realiser|prepare|preparer|fabrique|sors|monte|je veux|j'aimerais|je voudrais|on fait|on va faire|tu me fais)"
        r"(?:[ -](?:moi|nous|lui|leur))?\s+(?:vite\s+)?(?:une|un|des|ma|la|le)\s+(?:(?:petite?|courte?|longue?|belle?|nouvelle?|jolie?)s?\s+)?"
        r"(?:videos?|images?|photos?|clips?|films?|animations?|dessins?)\b\s*(?:de |d'|avec |ou |qui |:)?",
        r",?\s*\bdont je (?:te|vais te) (?:donne|donner|envoie|envoyer|passe|passer|file|glisse)\s+(?:la |les |une )?(?:photo|video)s?\b\s*,?",
        r",?\s*\b(?:je te|je vais te) (?:donne|donner|envoie|envoyer|passe|passer|glisse)\s+(?:la|une|sa|ma|cette)\s+(?:photo|video)\b\s*,?",
        r",?\s*\b(?:et )?(?:montre|fais voir|faire voir)(?:[ -]moi)?\s+(?:la|l')\s*(?:photo|image)[^,.;]{0,30}(?:avant|d'abord)[^,.;]{0,20}",
        r",?\s*\b(?:et )?amelior\w*\s+(?:d'abord\s+)?(?:la|ma|sa|cette)\s+photo(?:\s+d'abord|\s+avant)?",
        r",?\s*\b(?:en priorite|prioritaire|passe(?:r)? devant(?: la file)?)\b",
        r"\s*\b(?:s'il te plait|stp|svp|merci|jarvis)\b\s*",
    ]
    for p in pats:
        while True:
            m = re.search(p, f)
            if not m or m.end() == m.start():
                break
            couper(m.start(), m.end())
    t = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(t.split()))
    t = re.sub(r"^(?:[,.;:!?\-]\s*|(?:de|d'|en|et|avec|ou)\s+)+", "", t, flags=re.I)
    t = re.sub(r"(?:[,;:]\s*)+$", "", t).strip(" ,;:")
    t = re.sub(r",\s*,", ",", t)
    return (t[:1].upper() + t[1:]) if t else ""


# --------------------------------------------------------------------------- Studio
def _cfg() -> dict:
    from .tools.registry import runtime
    return (runtime.config or {}).get("studio_app") or {}


def base() -> str:
    return str(_cfg().get("url") or "http://127.0.0.1:8190").rstrip("/")


def _req(method: str, path: str, body: dict | None = None, timeout: float = 15.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(base() + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
        except Exception:
            msg = None
        raise RuntimeError(msg or f"le Studio répond {e.code}") from None


def catalogue() -> dict:
    """Recettes du Studio et modèles manquants (gardé 5 min)."""
    if _cache["catalogue"] is None or time.time() - _cache["t"] > 300:
        try:
            _cache["catalogue"] = _req("GET", A + "/catalog", timeout=10).get("recipes") or {}
            _cache["t"] = time.time()
        except Exception:
            return _cache["catalogue"] or {}
    return _cache["catalogue"]


def recette_prete(rid: str) -> bool:
    r = catalogue().get(rid)
    return bool(r) and not (r.get("missing") or [])


def personnes() -> list[dict]:
    if _cache["personnes"] is None or time.time() - _cache["tp"] > 300:
        try:
            _cache["personnes"] = _req("GET", A + "/people", timeout=6).get("items") or []
            _cache["tp"] = time.time()
        except Exception:
            return _cache["personnes"] or []
    return _cache["personnes"]


def _personne_nommee(orig: str) -> str:
    """Une personne de « Mes personnes » du Studio nommée dans la phrase (« Tom »), sinon ""."""
    try:
        f = " " + fold(orig) + " "
        for p in personnes():
            n = fold(p.get("name") or "").strip()
            if len(n) >= 3 and re.search(rf"\b{re.escape(n)}\b", f):
                return str(p.get("name"))
    except Exception:
        pass
    return ""


def _proche(dit: str) -> str:
    """« mon fils » → son prénom s'il est dans « Mes personnes » du Studio (réglage studio_app.proches, sinon la mémoire)."""
    try:
        dit = fold(dit).strip()
        table = {fold(k): str(v) for k, v in (_cfg().get("proches") or {}).items()}
        connus = {fold(p.get("name") or "").strip(): str(p.get("name")) for p in personnes() if p.get("name")}
        for lien in dict.fromkeys((dit, MEMES.get(dit, dit))):
            nom = table.get(lien, "") or _retenu(lien, connus)
            if nom and fold(nom).strip() in connus:
                return connus[fold(nom).strip()]
    except Exception:
        pass
    return ""


def _retenu(lien: str, connus: dict) -> str:
    """Le prénom d'un proche d'après ce que Jarvis a retenu : un seul prénom connu du Studio dans un fait qui parle de lui."""
    mot = lien.split()[-1]
    if not connus or mot == "moi":
        return ""
    from .tools import extras
    trouves = {nom for fait in extras.load_facts() for nom in connus
               if re.search(rf"\b{re.escape(mot)}\b", fold(fait.get("texte") if isinstance(fait, dict) else fait))
               and re.search(rf"\b{re.escape(nom)}\b", fold(fait.get("texte") if isinstance(fait, dict) else fait))}
    return connus[trouves.pop()] if len(trouves) == 1 else ""


def _photo_personne(nom: str) -> str:
    """La première photo connue de cette personne dans le Studio (déjà dans ses envois), ou ""."""
    for p in personnes():
        if fold(p.get("name") or "") == fold(nom) and p.get("photos"):
            return str(p["photos"][0])
    return ""


def televerser(nom: str, data: bytes) -> str:
    """Envoie un fichier au Studio (POST /upload, multipart) → son identifiant."""
    limite = "----jarvis" + os.urandom(8).hex()
    sur = re.sub(r"[^\w.\- ]", "_", Path(nom or "fichier").name)[:80] or "fichier"
    corps = (f"--{limite}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{sur}\"\r\n"
             f"Content-Type: application/octet-stream\r\n\r\n").encode("utf-8") + data + f"\r\n--{limite}--\r\n".encode()
    r = urllib.request.Request(base() + A + "/upload", data=corps, method="POST",
                               headers={"Content-Type": f"multipart/form-data; boundary={limite}"})
    try:
        with urllib.request.urlopen(r, timeout=180) as resp:
            d = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
        except Exception:
            msg = None
        raise RuntimeError(msg or f"envoi refusé ({e.code})") from None
    if not d.get("id"):
        raise RuntimeError(d.get("error") or "envoi refusé")
    return str(d["id"])


def _fiche(uid: str, nom: str) -> dict:
    video = uid.lower().endswith(VIDEO_EXT)
    q = urllib.parse.quote(uid)
    return {"id": uid, "nom": Path(nom or uid).name[:60], "video": video,
            "vignette": f"{base()}/uplthumb/{q}", "url": f"{base()}/upl/{q}"}


# --------------------------------------------------------------------------- panneaux
def _neuf(info: dict, texte: str) -> dict:
    ident = "studio-" + os.urandom(4).hex()
    p = {"ident": ident, "cree": time.time(), "etat": "prep", "texte": texte, "want": info.get("want") or "video",
         "mode": info.get("mode") or "auto", "prompt": info.get("prompt") or "", "duree": int(info.get("duree") or 0) or 10,
         "qualite": info.get("qualite") or "normal", "format": info.get("format") or "land",
         "apercu": bool(info.get("apercu")), "ameliorer": bool(info.get("ameliorer", True)), "devant": bool(info.get("devant")),
         "visage": bool(info.get("visage", True)), "decor": bool(info.get("decor", True)),
         "fichiers": {}, "besoin_photo": bool(info.get("besoin_photo")), "personne": info.get("personne") or "",
         "jobs": [], "plan": [], "lignes": [], "message": "", "erreur": "", "notes": {}, "vu": time.time(), "rev": 1}
    with _lock:
        _panneaux[ident] = p
        _ordre.append(ident)
        for old in _ordre[:-GARDER]:
            _panneaux.pop(old, None)
        del _ordre[:-GARDER]
    return p


def courant() -> dict | None:
    """Le dernier panneau encore à valider (ouvert depuis moins de 30 min)."""
    with _lock:
        for ident in reversed(_ordre):
            p = _panneaux.get(ident)
            if p and p["etat"] in ("prep", "lora") and time.time() - p["cree"] < 1800:
                return p
    return None


def en_attente_accord() -> dict | None:
    """Le dernier panneau dont une étape attend l'accord de JB (▶ Lancer)."""
    with _lock:
        for ident in reversed(_ordre):
            p = _panneaux.get(ident)
            if p and p["etat"] == "lance" and any(li.get("attend_accord") for li in p["lignes"]):
                return p
    return None


def interdit(p: dict, *autres) -> str:
    """Le refus du garde-fou pour ce panneau (« Je ne fais pas… »), ou "". autres : le LoRA proposé et ses mots."""
    noms = [f.get("nom") for f in p["fichiers"].values()]
    r = studio_guard.refus(p.get("texte"), p.get("prompt"), *noms, *autres,
                           reel=bool(p["fichiers"] or p.get("personne") or p["mode"] != "auto"))
    return r[:1].upper() + r[1:]


def manque(p: dict) -> list[str]:
    """Ce qu'il faut encore donner pour pouvoir lancer (en mots simples)."""
    fs, out = p["fichiers"], []
    if p["mode"] == "visage_video":
        if "photo" not in fs:
            out.append("la photo du visage")
        if "video" not in fs:
            out.append("la vidéo à modifier")
    elif p["mode"] == "visage_photo":
        if "photo" not in fs:
            out.append("la photo du visage")
        if "cible" not in fs:
            out.append("la photo à modifier")
    else:
        if p["besoin_photo"] and "photo" not in fs:
            out.append("la photo" + (f" de {p['personne']}" if p["personne"] and p["personne"][0].isupper() else ""))
        if len((p["prompt"] or "").strip()) < 3:
            out.append("ce que tu veux (le texte)")
    return out


def public(p: dict) -> dict:
    """Ce que le panneau affiche (sans rien d'interne)."""
    up = recette_prete("22")
    notes = []
    if p["mode"] == "visage_video":
        rid = _recette_visage(p)
        notes.append("La vidéo garde sa durée et son son." + (" BFS refait la tête (le plus naturel)." if rid == "26"
                     else " ReActor pose le visage (rapide)."))
    keys = ("ident", "etat", "want", "mode", "prompt", "duree", "qualite", "format", "apercu", "ameliorer", "devant", "visage", "decor",
            "fichiers", "besoin_photo", "personne", "plan", "lignes", "message", "erreur", "rev", "loras", "dl", "lora_nom")
    d = {k: p.get(k) for k in keys}
    d.update(manque=manque(p), notes=notes, ameliorer_dispo=up, studio=base() + "/")
    return d


def _recette_visage(p: dict) -> str:
    """Visage sur une vidéo : BFS (26, le plus naturel) en Normal / Soigné s'il est installé, sinon ReActor (18,
    rapide). Sur une photo : BFS 25, sinon ReActor 17."""
    rapide = p["qualite"] == "flash"
    if p["mode"] == "visage_photo":
        return "25" if (not rapide and recette_prete("25")) else "17"
    return "26" if (not rapide and recette_prete("26")) else "18"


def ouvrir(texte: str, fichiers: list[str] | None = None, info: dict | None = None) -> str:
    """Montre le panneau prérempli d'après la phrase (et les fichiers déjà glissés sur Jarvis). Renvoie la phrase
    à dire."""
    from . import artefacts
    info = info or analyser(texte, fichiers) or {"want": "video", "mode": "auto", "prompt": texte}
    refuse = studio_guard.refus(texte, info.get("prompt"), *(Path(str(f)).name for f in fichiers or []),
                                reel=bool(fichiers or info.get("personne") or info.get("besoin_photo") or info.get("mode", "auto") != "auto"))
    if refuse:
        return "ERREUR : " + refuse
    p = _neuf(info, texte)
    erreurs = []
    for chemin in fichiers or []:                          # fichiers glissés sur la bulle avant la phrase
        try:
            pth = Path(chemin)
            ext = pth.suffix.lower()
            if ext not in IMAGE_EXT + VIDEO_EXT or not pth.is_file():
                continue
            role = _role_libre(p, ext in VIDEO_EXT)
            if role:
                uid = televerser(pth.name, pth.read_bytes())
                p["fichiers"][role] = _fiche(uid, pth.name)
        except Exception as e:
            erreurs.append(str(e)[:120])
    if p["personne"] and "photo" not in p["fichiers"] and p["besoin_photo"]:
        uid = _photo_personne(p["personne"])               # « Tom » connu du Studio : sa photo d'office
        if uid:
            p["fichiers"]["photo"] = _fiche(uid, f"{p['personne']} (Mes personnes)")
    if p["fichiers"].get("video") and p["mode"] == "auto":
        p["mode"], p["want"] = "visage_video", "video"
    if erreurs:
        p["message"] = "Un fichier n'a pas pu être envoyé : " + erreurs[0]
    artefacts.montrer("studio_demande", "Nouvelle création", public(p), "Studio", ident=p["ident"])
    _demarrer_fil()
    return phrase_ouverture(p)


def phrase_ouverture(p: dict) -> str:
    quoi = "la vidéo" if p["want"] == "video" else "l'image"
    if not p["fichiers"] and len((p["prompt"] or "").strip()) < 3:
        return "Voilà le panneau de création. Glisse tes photos ou ta vidéo, écris ou dis ce que tu veux, puis Créer."
    m = manque(p)
    if not m:
        return f"Tout est prêt pour {quoi} dans le panneau. Dis « vas-y » ou clique Créer."
    dire = " et ".join([", ".join(m[:-1]), m[-1]] if len(m) > 1 else m)
    return f"Voilà le panneau. Glisse {dire} dedans, puis dis « vas-y » ou clique Créer."


def _role_libre(p: dict, video: bool) -> str:
    fs = p["fichiers"]
    if video:
        return "video" if "video" not in fs else ""
    if "photo" not in fs:
        return "photo"
    if p["mode"] == "visage_photo" and "cible" not in fs:
        return "cible"
    return ""


# --------------------------------------------------------------------------- actions de l'encadré
def _p(d: dict) -> dict:
    p = _panneaux.get(str((d or {}).get("ident") or ""))
    if p is None:
        raise RuntimeError("Ce panneau n'existe plus. Redemande-moi la création.")
    p["vu"] = time.time()
    return p


def act_etat(d: dict) -> dict:
    return public(_p(d))


def act_maj(d: dict) -> dict:
    """Un réglage changé dans le panneau."""
    p = _p(d)
    c = (d or {}).get("champs") or {}
    with _lock:
        if p["etat"] != "prep":
            return public(p)
        if c.get("want") in ("video", "image"):
            p["want"] = c["want"]
        if c.get("mode") in ("auto", "visage_video", "visage_photo"):
            p["mode"] = c["mode"]
        if isinstance(c.get("prompt"), str):
            p["prompt"] = c["prompt"][:600]
        if c.get("duree") is not None:
            try:
                p["duree"] = max(1, min(1800, int(float(c["duree"]))))
            except (TypeError, ValueError):
                pass
        if c.get("qualite") in QUALITES:
            p["qualite"] = c["qualite"]
        if c.get("format") in FORMATS:
            p["format"] = c["format"]
        for k in ("apercu", "ameliorer", "devant", "visage", "decor"):
            if k in c:
                p[k] = bool(c[k])
        if c.get("retirer") in ("photo", "video", "cible"):
            p["fichiers"].pop(c["retirer"], None)
            if c["retirer"] == "video" and p["mode"] == "visage_video" and not p.get("mode_dit"):
                p["mode"] = "auto"
        p["rev"] += 1
    return public(p)


def act_fichier(d: dict) -> dict:
    """Un fichier glissé dans une zone du panneau (contenu en base64, lu par la page)."""
    p = _p(d)
    role = str(d.get("role") or "")
    nom = str(d.get("nom") or "fichier")
    raw = str(d.get("data") or "")
    if "," in raw[:200]:
        raw = raw.split(",", 1)[1]
    data = base64.b64decode(raw)
    if len(data) > MAX_OCTETS:
        raise RuntimeError("Fichier trop gros (400 Mo au plus).")
    ext = Path(nom).suffix.lower()
    video = ext in VIDEO_EXT
    if ext not in IMAGE_EXT + VIDEO_EXT:
        raise RuntimeError("Il faut une photo (jpg, png, webp) ou une vidéo (mp4, mov, webm).")
    if role not in ("photo", "video", "cible"):
        role = _role_libre(p, video) or ("video" if video else "photo")
    if video and role != "video":
        role = "video"
    if not video and role == "video":
        role = "photo" if "photo" not in p["fichiers"] else "cible" if p["mode"] == "visage_photo" else "photo"
    uid = televerser(nom, data)
    with _lock:
        p["fichiers"][role] = _fiche(uid, nom)
        if role == "video":                                # une vidéo fournie : le visage va dessus
            p["mode"], p["want"] = "visage_video", "video"
        p["message"] = ""
        p["rev"] += 1
    return public(p)


def act_lancer(d: dict) -> dict:
    p = _p(d)
    if d.get("champs"):
        act_maj(d)
    return public(lancer(p))


def act_go(d: dict) -> dict:
    p = _p(d)
    jid = str(d.get("id") or "")
    accorder(p, jid)
    return public(p)


def act_lora(d: dict) -> dict:
    p = _p(d)
    try:
        i = int((d or {}).get("index", -1))
    except (TypeError, ValueError):
        i = -1
    return public(choisir_lora(p, i))


def act_media(d: dict) -> str:
    """Plein écran (navigateur) ou le Studio. L'adresse est refaite ici à partir du nom de fichier."""
    import webbrowser
    quoi = str((d or {}).get("quoi") or "studio")
    if quoi == "media":
        f = str(d.get("fichier") or "")
        if not f or ".." in f or f.startswith(("/", "\\")) or ":" in f:
            return "ERREUR : fichier inconnu"
        webbrowser.open(f"{base()}/out/{urllib.parse.quote(f)}")
        return "ouvert"
    webbrowser.open(base() + "/")
    return "ouvert"


def act_complet(d: dict) -> dict:
    """« Studio complet » : la page du Studio en entier, dans la même fenêtre, avec ce qu'il avait écrit."""
    from .tools import comfystudio
    p = courant() if not (d or {}).get("ident") else public(_p(d))
    prompt = str((p or {}).get("prompt") or "").strip()     # rien d'écrit : la page du Studio reste où il l'avait laissée
    return {"dit": comfystudio.ouvrir(prompt, "", str((p or {}).get("want") or "") if prompt else "")}


def act_rapide(d: dict) -> dict:
    """« Rapide » : le petit panneau, celui en cours s'il y en a un."""
    from . import artefacts
    p = courant()
    if p is None:
        return {"dit": ouvrir("", None, {"want": "image", "mode": "auto", "prompt": ""})}
    artefacts.montrer("studio_demande", "Nouvelle création", public(p), "Studio", ident=p["ident"])
    artefacts.commande("montrer", ident=p["ident"])
    return {"dit": ""}


def act_annuler(d: dict) -> dict:
    p = _p(d)
    with _lock:
        if p["etat"] in ("prep", "lora", "telechargement"):
            p["etat"] = "abandon"
        elif p["etat"] == "lance":
            for jid in p["jobs"]:
                try:
                    _req("POST", f"{A}/jobs/{urllib.parse.quote(jid)}/cancel", {}, timeout=8)
                except Exception:
                    pass
            p["etat"] = "abandon"
            p["message"] = "Création annulée dans le Studio."
        p["rev"] += 1
    return public(p)


def inscrire() -> None:
    """Les actions de l'encadré (appelé au chargement de l'outil studio_app)."""
    from . import artefacts
    artefacts.actions.update({
        "studio_p_etat": act_etat, "studio_p_maj": act_maj, "studio_p_fichier": act_fichier,
        "studio_p_lancer": act_lancer, "studio_p_go": act_go, "studio_p_media": act_media,
        "studio_p_complet": act_complet, "studio_p_rapide": act_rapide, "studio_p_annuler": act_annuler, "studio_p_lora": act_lora,
    })


# --------------------------------------------------------------------------- lancement
def lancer(p: dict) -> dict:
    """Envoie la demande du panneau au Studio. Le panneau passe en suivi (ou garde son message d'erreur)."""
    with _lock:
        if p["etat"] != "prep":
            return p
        m = manque(p)
        if m:
            p["message"] = "Il manque " + " et ".join(m) + "."
            p["rev"] += 1
            return p
        refuse = interdit(p, p.get("lora_nom"))
        if refuse:
            p["message"] = refuse
            p["rev"] += 1
            return p
        p["etat"], p["message"] = "envoi", "Envoi au Studio…"
        p["rev"] += 1
    try:
        if p["mode"] == "auto" and not p.get("lora_vu") and not p.get("lora_id"):
            items = suggestions(p)
            if items:                                      # un LoRA de la banque pourrait aider : JB choisit
                with _lock:
                    p.update(etat="lora", loras=items, message="")
                    p["rev"] += 1
                return p
        if p["mode"] == "auto":
            body = {"auto": True, "want": p["want"], "prompt": p["prompt"].strip(),
                    "images": [p["fichiers"]["photo"]["id"]] if "photo" in p["fichiers"] else [],
                    "quality": p["qualite"], "fmt": p["format"], "keepFace": bool(p["visage"]), "keepHead": False,
                    "keepScene": bool(p["decor"]),
                    "autoPreview": bool(p["apercu"]) and p["want"] == "video" and "photo" in p["fichiers"],
                    "autoUpscale": bool(p["ameliorer"]) and "photo" in p["fichiers"] and recette_prete("22"), "source": "jarvis"}
            if p["want"] == "video":
                body["duration"] = p["duree"]
            if p.get("lora_id"):
                body["lora"] = p["lora_id"]
        else:
            rid = _recette_visage(p)
            face = p["fichiers"]["photo"]["id"]
            if p["mode"] == "visage_video":
                body = {"recipe": rid, "images": [face], "sourceVideo": p["fichiers"]["video"]["id"], "want": "video",
                        "prompt": "", "count": 1, "ignoreImages": False, "source": "jarvis",
                        "quality": "hd" if (rid == "26" and p["qualite"] in ("hd", "soigne")) else "normal",
                        "label": "Visage sur la vidéo" + (" (BFS)" if rid == "26" else " (ReActor)")}
            else:
                body = {"recipe": rid, "images": [face, p["fichiers"]["cible"]["id"]], "want": "image", "prompt": "",
                        "count": 1, "ignoreImages": False, "source": "jarvis",
                        "quality": "soigne" if (rid == "25" and p["qualite"] in ("hd", "soigne")) else "normal",
                        "label": "Visage sur la photo" + (" (BFS)" if rid == "25" else " (ReActor)")}
        rep = _req("POST", A + "/jobs", body, timeout=240)        # le petit modèle local prépare le plan (≈ 10-60 s)
        jobs = rep.get("jobs") or []
        if not jobs:
            raise RuntimeError("le Studio n'a pas pris la demande.")
        ids = [str(j.get("id")) for j in jobs if j.get("id")]
        if p["devant"]:
            for jid in reversed(ids):                          # le premier passe en premier, la suite suit
                try:
                    _req("POST", f"{A}/jobs/{urllib.parse.quote(jid)}/move", {"to": "first"}, timeout=8)
                except Exception:
                    pass
        plan = [str(x) for x in (rep.get("planSteps") or []) if str(x).strip()]
        if not plan:
            plan = [str(j.get("label") or "Création") for j in jobs]
        est = sum(int(j.get("estimate") or 0) for j in jobs)
        with _lock:
            p.update(etat="lance", jobs=ids, plan=plan, estimation=est, lance_a=time.time(),
                     message="", erreur="", notes={"accord": set(), "fini": False})
            p["rev"] += 1
        _maj_lignes(p, lire_jobs())
        _demarrer_fil()
    except Exception as e:
        with _lock:
            p["etat"], p["message"] = "prep", f"Le Studio n'a pas pris la demande : {e}"[:300]
            p["rev"] += 1
    return p


# --------------------------------------------------------------------------- LoRA de la banque « À découvrir »
def suggestions(p: dict) -> list[dict]:
    """POST /auto/lorahint : au plus 3 LoRA de la banque pour ce que la phrase demande (mouvements rares…), quand
    aucun LoRA installé ne le couvre. [] si rien, ou si le Studio ne connaît pas encore cette route."""
    try:
        d = _req("POST", A + "/auto/lorahint", {"text": p["prompt"], "want": p["want"], "photo": "photo" in p["fichiers"]},
                 timeout=90)
    except Exception as e:
        print(f"[studio_panneau] suggestions de LoRA : {e}")
        return []
    out = []
    for it in (d.get("items") or [])[:3]:
        if not it.get("url") or interdit(p, it.get("name"), *(it.get("words") or []) if isinstance(it.get("words"), list) else [it.get("words")]):
            continue
        out.append({k: it.get(k) for k in ("name", "family", "url", "image", "video", "sizeMB", "words", "downloads")}
                   | {"why": [str(w) for w in (it.get("why") or [])][:6]})
    return out


def choisir_lora(p: dict, i: int) -> dict:
    """-1 : lancer sans LoRA ; sinon télécharger le LoRA i (en fond), puis lancer avec lui."""
    with _lock:
        if p["etat"] != "lora":
            return p
        if i < 0 or i >= len(p.get("loras") or []):
            p.update(etat="prep", lora_vu=True)
        else:
            it = p["loras"][i]
            p.update(etat="telechargement", lora_nom=str(it.get("name") or "LoRA"), dl={"pct": 0, "txt": "Préparation…"})
        p["rev"] += 1
    if p["etat"] == "prep":
        return lancer(p)
    threading.Thread(target=_telecharger, args=(p, p["loras"][i]), daemon=True, name="studio-lora").start()
    return p


def _telecharger(p: dict, it: dict) -> None:
    def etat(**kw):
        with _lock:
            p.update(**kw)
            p["rev"] += 1
    try:
        r = _req("POST", A + "/auto/lorafetch", {"url": it["url"], "family": it.get("family"), "name": it.get("name")}, timeout=60)
        dl, lid = r.get("download"), r.get("loraId")
        fin = time.time() + 1800
        while dl and time.time() < fin:
            time.sleep(2.0)
            d = next((x for x in (_req("GET", A + "/downloads", timeout=10).get("items") or []) if str(x.get("id")) == str(dl)), None)
            if d is None:
                continue
            st = str(d.get("status") or "")
            if st == "error":
                raise RuntimeError(d.get("error") or "téléchargement en échec")
            if st == "done":
                break
            tot, fait = float(d.get("total") or 0), float(d.get("done") or 0)
            etat(dl={"pct": round(fait / tot * 100, 1) if tot else 0,
                     "txt": "Lecture de la fiche du LoRA…" if st == "summary" else "Téléchargement du LoRA…"})
        else:
            if dl:
                raise RuntimeError("téléchargement trop long")
        if not lid:
            raise RuntimeError("le Studio n'a pas donné le LoRA")
        etat(etat="prep", lora_id=lid, lora_vu=True, dl={"pct": 100, "txt": "LoRA prêt"})
        lancer(p)
        _annoncer(p)
    except Exception as e:
        etat(etat="lora", message=f"Le LoRA n'a pas pu être téléchargé : {e}"[:240])


def _annoncer(p: dict) -> None:
    from . import artefacts
    from .tools.registry import runtime
    try:
        artefacts.montrer("studio_demande", "Nouvelle création", public(p), "Studio", ident=p["ident"])
        if callable(getattr(runtime, "notify", None)):
            runtime.notify(phrase_lancement(p) if p["etat"] == "lance" else (p["message"] or "Je n'ai pas pu lancer."))
    except Exception as e:
        print(f"[studio_panneau] annonce : {type(e).__name__}: {e}")


def phrase_lora(p: dict) -> str:
    ls = p.get("loras") or []
    noms = " ; ".join(f"{i + 1}, {x.get('name')}" for i, x in enumerate(ls))
    return (f"Un LoRA de la banque pourrait aider : {noms}. Dis « vas-y » pour télécharger le premier et lancer, "
            "« le 2 » pour un autre, ou « sans LoRA ».")


def phrase_lancement(p: dict) -> str:
    if p["etat"] != "lance":
        return p["message"] or "Je n'ai pas pu lancer."
    from .studio_suivi import duree
    est = int(p.get("estimation") or 0)
    plan = p["plan"][:3]
    etapes = (" Étapes : " + " ; ".join(plan) + ".") if len(plan) > 1 else ""
    attente = " Je te montrerai la photo avant de lancer la vidéo." if any(li.get("hold") for li in p["lignes"]) else ""
    return (f"C'est lancé dans le Studio{f', environ {duree(est)}' if est else ''}.{etapes}{attente} "
            "Je te préviens quand c'est prêt.")


def accorder(p: dict, jid: str = "") -> bool:
    """▶ Lancer : la vidéo qui attendait l'accord sur la photo transformée peut partir."""
    cibles = [li["id"] for li in p["lignes"] if li.get("hold") and (not jid or li["id"] == jid)]
    if not cibles:
        return False
    for c in cibles:
        _req("POST", f"{A}/jobs/{urllib.parse.quote(c)}/go", {}, timeout=10)
        if p.get("devant"):
            try:
                _req("POST", f"{A}/jobs/{urllib.parse.quote(c)}/move", {"to": "first"}, timeout=8)
            except Exception:
                pass
    _maj_lignes(p, lire_jobs())
    return True


# --------------------------------------------------------------------------- suivi
def lire_jobs() -> dict | None:
    try:
        return _req("GET", A + "/jobs", timeout=6)
    except Exception:
        return None


def _maj_lignes(p: dict, data: dict | None) -> None:
    if data is None:
        return
    from .studio_suivi import STATUTS, duree, pourcent, restant
    tous = {str(j.get("id")): j for j in (data.get("active") or []) + (data.get("recent") or [])}
    now, ls = time.time(), []
    for jid in p["jobs"]:
        j = tous.get(jid)
        if j is None:
            ls.append({"id": jid, "label": "Étape", "statut": "inconnu", "pct": 0,
                       "statut_txt": "En pause ou retirée de la file du Studio"})
            continue
        st = str(j.get("status") or "")
        pct = pourcent(j, now)
        reste = restant(j, pct, now)
        res = j.get("result") or {}
        f, th = str(res.get("file") or ""), str(res.get("thumb") or "")
        avant = tous.get(str(j.get("afterJob") or ""))
        hold = bool(j.get("hold")) and st == "waiting"
        ls.append({
            "id": jid, "label": str(j.get("label") or "Étape")[:80], "statut": st, "statut_txt": STATUTS.get(st, st),
            "pct": round(pct, 1), "reste_txt": f"≈ {duree(reste)}" if reste and st in ("waiting", "queued", "running") else "",
            "phase": str((j.get("progress") or {}).get("phase") or "")[:80], "erreur": str(j.get("error") or "")[:200],
            "out": str(res.get("kind") or j.get("out") or "image"), "fichier": f,
            "media": f"{base()}/out/{urllib.parse.quote(f)}" if f else "",
            "vignette": f"{base()}/thumb/{urllib.parse.quote(th)}" if th else "",
            "hold": hold, "attend_accord": hold and (avant is None or avant.get("status") == "done"),
        })
    with _lock:
        if ls != p["lignes"]:
            p["lignes"] = ls
            p["rev"] += 1


def _evenements(p: dict) -> list[str]:
    """Ce qu'il faut dire à JB après une lecture : accord attendu, fini, erreur (une fois chacun)."""
    out, n = [], p["notes"]
    for li in p["lignes"]:
        if li.get("attend_accord") and li["id"] not in n["accord"]:
            n["accord"].add(li["id"])
            out.append("accord")
    ls = p["lignes"]
    if ls and not n["fini"]:
        if any(li["statut"] == "error" for li in ls):
            n["fini"] = True
            p["etat"] = "erreur"
            p["erreur"] = next(li["erreur"] for li in ls if li["statut"] == "error") or "erreur dans le Studio"
            out.append("erreur")
        elif any(li["statut"] == "cancelled" for li in ls):
            n["fini"] = True
            p["etat"] = "abandon"
            out.append("annule")
        elif ls[-1]["statut"] == "done":
            n["fini"] = True
            p["etat"] = "fini"
            out.append("fini")
    return out


def _dire(p: dict, ev: str) -> None:
    from . import artefacts
    from .tools.registry import runtime
    quoi = "ta vidéo" if p["want"] == "video" else "ton image"
    msg = {
        "accord": "La photo transformée est prête. Regarde-la dans le panneau, puis dis « lance la vidéo » ou "
                  "clique ▶ Lancer.",
        "fini": f"C'est prêt : {quoi} est dans le panneau.",
        "erreur": f"La création a échoué dans le Studio : {p.get('erreur') or 'erreur'}.",
        "annule": "La création a été annulée dans le Studio.",
    }[ev]
    with _lock:
        p["rev"] += 1
    try:                                                  # l'encadré revient devant, sur ce panneau
        artefacts.montrer("studio_demande", "Nouvelle création" if ev != "fini" else "Création prête", public(p),
                          "Studio", ident=p["ident"])
    except Exception as e:
        print(f"[studio_panneau] encadré : {type(e).__name__}: {e}")
    try:
        if callable(getattr(runtime, "notify", None)):
            runtime.notify(msg)
    except Exception as e:
        print(f"[studio_panneau] notification : {type(e).__name__}: {e}")


def _boucle() -> None:
    while True:
        with _lock:
            suivis = [p for p in _panneaux.values() if p["etat"] == "lance"]
        if not suivis:
            _fil["t"] = None
            return
        data = lire_jobs()
        for p in suivis:
            _maj_lignes(p, data)
            with _lock:
                evs = _evenements(p) if data is not None else []
            for ev in evs:
                _dire(p, ev)
        time.sleep(3.0)


def _demarrer_fil() -> None:
    with _lock:
        if _fil["t"] is not None and _fil["t"].is_alive():
            return
        if not any(p["etat"] == "lance" for p in _panneaux.values()):
            return
        _fil["t"] = threading.Thread(target=_boucle, daemon=True, name="studio-panneau")
        _fil["t"].start()


# --------------------------------------------------------------------------- voix : « vas-y », « lance la vidéo »
VALIDER = re.compile(
    r"^\W*(?:(?:ok|oui|bon|allez|parfait|super|d'accord|c'est bon|nickel)\W+)*(?:jarvis\W+)?"
    r"(?:vas[ -]y|go|c'est parti|valide|valider|je valide|lance|lance la|lance le|lance(?:[ -]la|[ -]le)? (?:creation|generation|video|image|photo)|"
    r"cree(?:[ -]la|[ -]le)?|envoie(?:[ -]la|[ -]le)?|c'est bon(?:,? lance)?|tu peux (?:y aller|lancer)|on y va|fonce)"
    r"(?:\W+(?:jarvis|stp|s'il te plait|merci))*\W*$")
ACCORD = re.compile(
    r"^\W*(?:(?:ok|oui|parfait|super|d'accord|c'est bon|nickel|elle est bien|la photo est bien)\W+)*(?:jarvis\W+)?"
    r"(?:lance(?:[ -]la| la)? (?:video|suite|animation)|(?:vas[ -]y|go|valide|c'est bon|tu peux)(?:,? (?:lance|pour) la (?:video|suite))?|"
    r"anime(?:[ -]la)?|continue|on continue|fais la video)(?:\W+(?:jarvis|stp|s'il te plait|merci))*\W*$")


SANS_LORA = re.compile(r"^\W*(?:(?:non|ok|bon)\W+)*(?:lance\W+)?(?:sans (?:le |les |de |aucun )?loras?|pas de loras?|lance sans)\W*$")
LORA_N = re.compile(r"^\W*(?:(?:ok|oui)\W+)*(?:prends |telecharge |choisis )?(?:le |la )?(?:lora )?(?:numero )?(?P<n>1|2|3|un|deux|trois|premier|deuxieme|second|troisieme)\W*$")


def ordre_vocal(texte: str) -> str | None:
    """« vas-y » (panneau à valider) → "valider" ; « lance la vidéo » (photo à approuver) → "accord" ; « sans LoRA »,
    « le 2 » (LoRA proposés) → "sans_lora" / "lora_2" ; sinon None."""
    f = fold(" ".join(str(texte or "").split()))
    hold = en_attente_accord()
    prep = courant()
    if prep is not None and prep["etat"] == "lora":
        if SANS_LORA.match(f):
            return "sans_lora"
        m = LORA_N.match(f)
        if m:
            n = {"un": 1, "premier": 1, "deux": 2, "deuxieme": 2, "second": 2, "trois": 3, "troisieme": 3}.get(m.group("n"))
            return f"lora_{n or int(m.group('n'))}"
    if hold is not None and ACCORD.match(f) and (prep is None or hold["cree"] >= prep["cree"] or "video" in f):
        return "accord"
    if prep is not None and VALIDER.match(f) and time.time() - prep["vu"] < 1800:
        return "valider"
    if hold is not None and ACCORD.match(f):
        return "accord"
    return None


def lora_vocal(choix: str) -> str:
    """« sans LoRA » / « le 2 » quand des LoRA sont proposés."""
    p = courant()
    if p is None or p["etat"] != "lora":
        return "ERREUR : aucun LoRA proposé en ce moment."
    i = -1 if choix == "sans_lora" else int(choix.split("_")[1]) - 1
    if i >= len(p["loras"]):
        return f"ERREUR : il n'y a que {len(p['loras'])} LoRA proposés."
    choisir_lora(p, i)
    if p["etat"] == "telechargement":
        return f"Je télécharge le LoRA « {p['lora_nom']} », puis je lance. Je te préviens."
    return phrase_lancement(p) if p["etat"] == "lance" else "ERREUR : " + (p["message"] or "je n'ai pas pu lancer.")


def valider_vocal() -> str:
    p = courant()
    if p is None:
        return "ERREUR : aucun panneau de création à valider."
    if p["etat"] == "lora":                                # « vas-y » sur la proposition : le premier LoRA
        return lora_vocal("lora_1")
    lancer(p)
    try:
        from . import artefacts
        artefacts.montrer("studio_demande", "Nouvelle création", public(p), "Studio", ident=p["ident"])
    except Exception:
        pass
    if p["etat"] == "lora":
        return phrase_lora(p)
    if p["etat"] != "lance":
        return "ERREUR : " + (p["message"] or "je n'ai pas pu lancer.")
    return phrase_lancement(p)


def accord_vocal() -> str:
    p = en_attente_accord()
    if p is None:
        return "ERREUR : aucune vidéo n'attend ton accord."
    try:
        accorder(p)
    except Exception as e:
        return f"ERREUR : le Studio n'a pas pris l'accord : {e}"
    return "C'est parti pour la vidéo. Je te préviens quand elle est prête."
