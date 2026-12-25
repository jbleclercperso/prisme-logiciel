"""Mini-applications sur mesure : « crée-moi un outil pour… » (0.40).

Jarvis fait écrire par Claude (forfait, Agent SDK — repli sur le gros modèle local) une application autonome en UN
fichier HTML/CSS/JS, dans le style sombre de Jarvis. Le code est vérifié (HTML complet, aucune requête réseau, aucun
accès disque), puis montré dans l'encadré d'aperçu (genre « appli ») avec « Installer sur le PC », « Modifier » et
« Jeter ». Installée, l'appli a son dossier, son icône (.ico dessinée avec Pillow), un raccourci sur le Bureau et dans
le menu Démarrer, et s'ouvre dans une vraie fenêtre (jarvis.applis_lanceur) avec sa propre icône dans la barre des
tâches.

Où sont les applis : %LOCALAPPDATA%\\Jarvis\\applis\\<nom>. Choisi plutôt que Documents parce que Documents est
souvent synchronisé par OneDrive (fichiers verrouillés ou « à la demande » pendant que l'appli écrit ses données,
copies en conflit) et qu'il se remplit vite ; AppData\\Local est propre à l'utilisateur, jamais synchronisé, sans
droits d'administrateur, et c'est là que Windows range les programmes installés pour un seul utilisateur.

Données d'une appli : elle utilise simplement localStorage ; dans sa fenêtre, Jarvis remplace localStorage par un
stockage qui écrit dans <dossier>\\stockage.json (et nulle part ailleurs). Dans l'aperçu, rien n'est gardé."""
from __future__ import annotations

import difflib
import html as _html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

from .config import ROOT

# --------------------------------------------------------------------------- réglages (remplaçables par les essais)
RACINE: Path | None = None          # None : %LOCALAPPDATA%\Jarvis\applis (ou JARVIS_APPLIS_DIR)
BUREAU: Path | None = None          # None : le vrai Bureau ; les essais donnent un dossier factice
MENU: Path | None = None            # None : menu Démarrer\Programmes\Jarvis
cerveau = None                      # essais : fonction(consigne, systeme) -> (texte, qui)
TAILLE_MAX = 400_000                # caractères d'HTML acceptés
STOCKAGE_MAX = 5_000_000            # octets de données par appli
_etat = {"modif": ("", 0.0)}        # appli dont JB a demandé la modification (bouton « Modifier »), et quand
_verrou = threading.Lock()


def racine() -> Path:
    if RACINE is not None:
        return Path(RACINE)
    if os.environ.get("JARVIS_APPLIS_DIR"):
        return Path(os.environ["JARVIS_APPLIS_DIR"])
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Jarvis" / "applis"


def _brouillons() -> Path:
    return racine() / "_brouillons"


def _bureau() -> Path:
    if BUREAU is not None:
        return Path(BUREAU)
    try:
        from win32com.shell import shell, shellcon
        return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, None, 0))
    except Exception:
        return Path.home() / "Desktop"


def _menu() -> Path:
    if MENU is not None:
        return Path(MENU)
    try:
        from win32com.shell import shell, shellcon
        return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, None, 0)) / "Jarvis"
    except Exception:
        return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Jarvis"


# --------------------------------------------------------------------------- noms
def plier(texte: str) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def slug(texte: str) -> str:
    mots = [m for m in plier(texte).split() if m not in ("le", "la", "les", "un", "une", "de", "des", "du", "d", "l",
                                                         "mon", "ma", "mes", "pour", "outil", "appli")]
    return "-".join(mots)[:40].strip("-") or "outil"


def dossier(nom: str) -> Path:
    return racine() / slug(nom) if nom not in ("", None) else racine()


def _lire_meta(d: Path) -> dict:
    try:
        return json.loads((d / "appli.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire(path: Path, texte: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(texte, encoding="utf-8")
    os.replace(tmp, path)


def _ecrire_meta(d: Path, meta: dict) -> None:
    _ecrire(d / "appli.json", json.dumps(meta, ensure_ascii=False, indent=1))


def aumid(nom: str) -> str:
    return "Jarvis.Appli." + re.sub(r"[^A-Za-z0-9]", "", slug(nom).title())[:60]


# --------------------------------------------------------------------------- génération
SYSTEME = """Tu es un excellent développeur front-end. Tu écris des mini-applications de bureau autonomes pour \
Jarvis, l'assistant de JB (Windows 11, français).

RÈGLES ABSOLUES
- Réponds par UN SEUL bloc ```html contenant un document complet : <!DOCTYPE html>, <html lang="fr">, <head>, <body>.
- Tout est dans ce fichier : CSS dans <style>, JS dans <script> (sans attribut src). Aucune ressource externe : pas \
de CDN, pas de police web, pas d'image distante (dessine en CSS ou en SVG inline, ou emojis).
- AUCUN accès réseau : n'utilise jamais fetch, XMLHttpRequest, WebSocket, EventSource, sendBeacon, import(), Worker, \
eval, new Function, iframe, window.open, ni de lien http(s).
- Aucun accès disque : pour garder les données, utilise localStorage (JSON.stringify / JSON.parse), avec une clé \
propre à l'appli. Charge les données au démarrage, sauve à chaque changement.
- Dans <head> : <title>Nom court de l'outil</title>, <meta name="jarvis-emoji" content="UN emoji qui le représente">, \
<meta name="description" content="Une phrase qui dit ce que fait l'outil">.

STYLE (premium sombre, celui de Jarvis)
- Fond #0d0f16, cartes en verre rgba(255,255,255,.045) bordées rgba(255,255,255,.08), coins 14–16 px, texte #eef0f7, \
texte secondaire #9097ab ; accents en dégradé #8b7cff → #ff6e8a, cyan #4cc9f0, vert #3ddc97.
- Police : "Segoe UI Variable Text", "Segoe UI", system-ui. Titres en "Segoe UI Variable Display", 600.
- Halos radiaux discrets en fond, transitions douces (150–250 ms), états :hover et :focus-visible soignés, \
boutons arrondis, chiffres en font-variant-numeric: tabular-nums.
- Mise en page souple (flex/grid) qui reste belle de 380 px à plein écran ; pas de barre de défilement horizontale.

QUALITÉ
- Interface entièrement en français, claire et immédiatement utilisable, avec des valeurs d'exemple utiles.
- Raccourcis clavier évidents (Entrée pour valider, Échap pour annuler), aucun bouton mort, aucune erreur en console.
- Code soigné et complet : pas de « TODO », pas de partie laissée de côté."""


def _consigne(demande: str, base: str = "", erreurs: list | None = None) -> str:
    if base:
        texte = (f"Voici le code actuel de l'outil :\n```html\n{base}\n```\n\nModifie-le selon cette demande de JB : "
                 f"« {demande} ».\nGarde tout ce qui marche, le même style et les mêmes clés de localStorage "
                 "(les données de JB doivent survivre). Rends le document complet modifié.")
    else:
        texte = f"Crée l'outil demandé par JB : « {demande} »."
    if erreurs:
        texte += ("\n\nTa réponse précédente a été refusée par la vérification automatique pour ces raisons :\n- "
                  + "\n- ".join(erreurs) + "\nCorrige-les.")
    return texte


def _appeler(consigne: str) -> tuple[str, str]:
    """Claude par le forfait (si le mode le permet), sinon le gros modèle local."""
    if cerveau is not None:
        return cerveau(consigne, SYSTEME)
    from . import brain
    from .tools.registry import runtime
    config = runtime.config or {}
    if not config.get("cerveau"):
        from . import config as _config
        config = _config.load_config()
    c = config.get("cerveau") or {}
    texte = brain.deleguer_claude(config, consigne, SYSTEME, modele=c.get("modele_forfait", "sonnet"), web=False,
                                  max_tours=3, delai=420)
    if not texte.startswith("ERREUR"):
        return texte, "claude"
    print(f"[applis] Claude indisponible ({texte[:120]}) : gros modèle local")
    local = brain.deleguer_local(config, consigne, SYSTEME, profil="gros", delai=900)
    return local, "local"


def extraire(texte: str) -> str:
    """Le document HTML contenu dans la réponse du modèle ('' s'il n'y en a pas)."""
    texte = str(texte or "")
    blocs = re.findall(r"```(?:html|HTML)?\s*\n(.*?)```", texte, re.S)
    for b in sorted(blocs, key=len, reverse=True):
        if re.search(r"<html|<!doctype", b, re.I):
            return b.strip()
    m = re.search(r"<!DOCTYPE html.*</html>", texte, re.S | re.I) or re.search(r"<html.*</html>", texte, re.S | re.I)
    return m.group(0).strip() if m else ""


INTERDITS = [
    (r"\bfetch\s*\(", "requête réseau (fetch)"),
    (r"XMLHttpRequest", "requête réseau (XMLHttpRequest)"),
    (r"\bWebSocket\b", "connexion réseau (WebSocket)"),
    (r"\bEventSource\b", "connexion réseau (EventSource)"),
    (r"sendBeacon", "requête réseau (sendBeacon)"),
    (r"RTCPeerConnection", "connexion réseau (WebRTC)"),
    (r"\bimportScripts\b|\bimport\s*\(|^\s*import\s.+from\s", "chargement de code externe (import)"),
    (r"new\s+(?:Shared)?Worker\b|serviceWorker", "processus de fond (Worker)"),
    (r"\beval\s*\(|new\s+Function\s*\(|setTimeout\s*\(\s*['\"`]|setInterval\s*\(\s*['\"`]", "code dynamique (eval)"),
    (r"window\.open\s*\(|\.location\s*=|location\.(?:href|assign|replace)\b", "navigation hors de l'appli"),
    (r"@import", "feuille de style externe (@import)"),
    (r"url\(\s*['\"]?\s*(?:https?:|//|file:)", "ressource distante dans le CSS"),
    (r"\bfile:/", "accès à un fichier du disque (file:)"),
    (r"pywebview|chrome\.webview|\brequire\s*\(|ActiveXObject|\bprocess\.env\b", "accès au système"),
    (r"(?:indexedDB|caches)\s*\.\s*open", "stockage hors localStorage"),
]
BALISES_INTERDITES = {"iframe", "frame", "object", "embed", "base", "applet", "portal"}
ATTR_URL = {"src", "href", "action", "formaction", "data", "poster", "background", "srcset", "xlink:href", "ping",
            "manifest", "codebase"}


class _Analyse(HTMLParser):
    VIDES = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track",
             "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.doctype = False
        self.vues: set[str] = set()
        self.pile: list[str] = []
        self.erreurs: list[str] = []
        self.meta: dict = {}
        self._titre = False
        self.titre = ""

    def handle_decl(self, decl: str) -> None:
        if decl.lower().startswith("doctype html"):
            self.doctype = True

    def handle_starttag(self, tag, attrs) -> None:
        self._balise(tag, attrs)
        if tag not in self.VIDES:
            self.pile.append(tag)
        if tag == "title":
            self._titre = True

    def handle_startendtag(self, tag, attrs) -> None:
        self._balise(tag, attrs)

    def _balise(self, tag: str, attrs) -> None:
        self.vues.add(tag)
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag in BALISES_INTERDITES:
            self.erreurs.append(f"balise <{tag}> interdite")
        if tag == "script" and "src" in a:
            self.erreurs.append("script externe (attribut src) interdit")
        if tag == "link" and "stylesheet" in a.get("rel", "").lower() or tag == "link" and "preload" in a.get("rel", ""):
            self.erreurs.append("feuille de style ou ressource liée interdite (<link>)")
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            self.erreurs.append("redirection automatique interdite")
        if tag == "meta" and a.get("name"):
            self.meta[a["name"].lower()] = a.get("content", "")
        for k, v in a.items():
            if k.startswith("on") and re.search(r"\bfetch\s*\(|XMLHttpRequest|eval\s*\(", v):
                self.erreurs.append(f"code réseau dans l'attribut {k}")
            if k in ATTR_URL:
                val = v.strip().lower()
                if re.match(r"(?:https?:|//|file:|ftp:|ws:|wss:|\\\\)", val) or re.search(r"(?:^|,\s*)(?:https?:|//)", val):
                    self.erreurs.append(f"adresse externe interdite ({tag} {k}=\"{v[:60]}\")")
                if val.startswith("javascript:") and re.search(r"fetch|xmlhttp|open\(", val):
                    self.erreurs.append("lien javascript réseau interdit")

    def handle_endtag(self, tag) -> None:
        if tag == "title":
            self._titre = False
        if tag in self.VIDES:
            return
        if tag in self.pile:
            while self.pile and self.pile.pop() != tag:
                pass

    def handle_data(self, data) -> None:
        if self._titre:
            self.titre += data


def valider(code: str) -> list[str]:
    """Liste des problèmes (vide : le code est accepté)."""
    erreurs: list[str] = []
    code = str(code or "")
    if not code.strip():
        return ["aucun document HTML dans la réponse"]
    if len(code) > TAILLE_MAX:
        erreurs.append(f"document trop gros ({len(code)} caractères, au plus {TAILLE_MAX})")
    a = _Analyse()
    try:
        a.feed(code)
        a.close()
    except Exception as e:                      # HTMLParser est très tolérant : ceci n'arrive presque jamais
        return [f"HTML illisible : {e}"]
    if not a.doctype:
        erreurs.append("il manque <!DOCTYPE html> au début")
    for t in ("html", "head", "body"):
        if t not in a.vues:
            erreurs.append(f"il manque la balise <{t}>")
    if not re.search(r"</html>\s*$", code.strip(), re.I):
        erreurs.append("document incomplet (pas de </html> à la fin)")
    if "script" in a.vues and len(re.findall(r"<script\b", code, re.I)) != len(re.findall(r"</script>", code, re.I)):
        erreurs.append("balise <script> non refermée")
    if "style" in a.vues and len(re.findall(r"<style\b", code, re.I)) != len(re.findall(r"</style>", code, re.I)):
        erreurs.append("balise <style> non refermée")
    erreurs += a.erreurs
    for motif, raison in INTERDITS:
        if re.search(motif, code, re.M):
            erreurs.append(raison + " interdit")
    vus, uniques = set(), []
    for e in erreurs:
        if e not in vus:
            vus.add(e)
            uniques.append(e)
    return uniques


def infos(code: str) -> dict:
    """Titre, emoji et description déclarés dans le document."""
    a = _Analyse()
    try:
        a.feed(code)
    except Exception:
        pass
    titre = " ".join(_html.unescape(a.titre).split())[:60] or "Mon outil"
    emoji = (a.meta.get("jarvis-emoji") or "").strip()[:8]
    return {"titre": titre, "emoji": emoji, "description": (a.meta.get("description") or "").strip()[:200]}


def generer(demande: str, base: str = "", essais: int = 2) -> dict:
    """Fait écrire l'appli et la vérifie (un second essai avec les erreurs si besoin).
    Renvoie {ok, html, titre, emoji, description, qui, erreurs}."""
    erreurs: list[str] = []
    qui = ""
    for _ in range(max(1, essais)):
        texte, qui = _appeler(_consigne(demande, base, erreurs))
        if str(texte).startswith("ERREUR"):
            return {"ok": False, "erreurs": [str(texte)[9:].strip() or "le modèle n'a pas répondu"], "qui": qui}
        code = extraire(texte)
        erreurs = valider(code)
        if not erreurs:
            return {"ok": True, "html": code, "qui": qui, "erreurs": [], **infos(code)}
    return {"ok": False, "erreurs": erreurs, "qui": qui}


# --------------------------------------------------------------------------- page préparée (aperçu ou fenêtre)
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
       "font-src data:; media-src data: blob:; connect-src 'none'; form-action 'none'; frame-src 'none'; "
       "base-uri 'none'; worker-src 'none'; object-src 'none'")

SOCLE_JS = r"""(function(){
  var donnees = __INIT__ || {}, attente = false, numero = 0;
  function envoyer(){              // tout de suite (rien de perdu si la fenêtre se ferme) ; numéroté contre le désordre
    var api = window.pywebview && window.pywebview.api;
    if (api && api.sauver) { try { api.sauver(JSON.stringify(donnees), ++numero); attente = false; } catch (e) {} }
    else attente = true;
  }
  var plus_tard = envoyer;
  window.addEventListener('pywebviewready', function(){ if (attente) envoyer(); });
  window.__jarvisDonnees = function(){ return JSON.stringify(donnees); };
  var outils = {
    getItem: function(k){ k = String(k); return Object.prototype.hasOwnProperty.call(donnees, k) ? donnees[k] : null; },
    setItem: function(k, v){ donnees[String(k)] = String(v); plus_tard(); },
    removeItem: function(k){ delete donnees[String(k)]; plus_tard(); },
    clear: function(){ donnees = {}; plus_tard(); },
    key: function(i){ var c = Object.keys(donnees); return i < c.length ? c[i] : null; }
  };
  var stock = new Proxy({}, {
    get: function(t, p){ if (p === 'length') return Object.keys(donnees).length;
      if (Object.prototype.hasOwnProperty.call(outils, p)) return outils[p];
      if (typeof p === 'symbol') return undefined; return outils.getItem(p) === null ? undefined : donnees[p]; },
    set: function(t, p, v){ outils.setItem(p, v); return true; },
    deleteProperty: function(t, p){ outils.removeItem(p); return true; },
    has: function(t, p){ return Object.prototype.hasOwnProperty.call(donnees, p) || p in outils; },
    ownKeys: function(){ return Object.keys(donnees); },
    getOwnPropertyDescriptor: function(t, p){ return Object.prototype.hasOwnProperty.call(donnees, p)
      ? { value: donnees[p], enumerable: true, configurable: true, writable: true } : undefined; }
  });
  try { Object.defineProperty(window, 'localStorage', { value: stock, configurable: true }); } catch (e) {}
})();"""


def preparer(code: str, stockage: dict | None = None) -> str:
    """Le document, avec la politique de sécurité (aucun réseau) et le stockage de Jarvis, placés en tête."""
    init = json.dumps(stockage or {}, ensure_ascii=False).replace("</", "<\\/")
    tete = (f'<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
            f"<script>/*jarvis*/{SOCLE_JS.replace('__INIT__', init)}</script>\n")
    m = re.search(r"<head[^>]*>", code, re.I)
    if m:
        return code[:m.end()] + "\n" + tete + code[m.end():]
    return tete + code


# --------------------------------------------------------------------------- brouillons et aperçu
def _brouillon(nom: str) -> Path:
    return _brouillons() / slug(nom)


def enregistrer_brouillon(res: dict, demande: str, nom: str = "", precedent: dict | None = None) -> dict:
    nom = slug(nom or res.get("titre") or demande)
    d = _brouillon(nom)
    d.mkdir(parents=True, exist_ok=True)
    _ecrire(d / "index.html", res["html"])
    meta = dict(precedent or {})
    meta.update({"nom": nom, "titre": res.get("titre") or meta.get("titre") or nom,
                 "emoji": res.get("emoji") or meta.get("emoji") or "",
                 "description": res.get("description") or meta.get("description") or "",
                 "qui": res.get("qui", ""), "modifie": time.strftime("%Y-%m-%d %H:%M")})
    meta.setdefault("cree", meta["modifie"])
    meta["demandes"] = list(meta.get("demandes") or []) + [demande]
    meta["version"] = int(meta.get("version") or 0) + 1
    _ecrire_meta(d, meta)
    return meta


def lire_brouillon(nom: str = "") -> tuple[dict, str] | None:
    """Le brouillon nommé, ou le plus récent."""
    if nom:
        d = _brouillon(nom)
        if not (d / "index.html").exists():
            cible = trouver(nom, brouillons=True)
            d = _brouillon(cible) if cible else d
    else:
        tous = sorted(_brouillons().glob("*/index.html"), key=lambda p: p.stat().st_mtime) if _brouillons().exists() else []
        if not tous:
            return None
        d = tous[-1].parent
    if not (d / "index.html").exists():
        return None
    return _lire_meta(d), (d / "index.html").read_text(encoding="utf-8")


def apercu(meta: dict, code: str, etat: str = "brouillon", message: str = "") -> str:
    """Montre l'appli dans l'encadré (genre « appli »)."""
    from . import artefacts
    installee = (dossier(meta["nom"]) / "index.html").exists()
    donnees = {"nom": meta["nom"], "titre": meta.get("titre", meta["nom"]), "emoji": meta.get("emoji", ""),
               "description": meta.get("description", ""), "html": preparer(code) if code else "",
               "etat": etat, "installee": installee, "version": meta.get("version", 1), "qui": meta.get("qui", ""),
               "message": message}
    sous = {"brouillon": "Aperçu · à valider", "installee": "Installée sur le PC", "travail": "Je travaille dessus…",
            "erreur": "Problème"}.get(etat, "")
    return artefacts.montrer("appli", (meta.get("emoji", "") + " " + meta.get("titre", meta["nom"])).strip(), donnees,
                             sous_titre=sous, ident="appli-" + meta["nom"])


def _dire(texte: str) -> None:
    try:
        from .tools.registry import runtime
        runtime.notify(texte)
    except Exception:
        print(texte)


def _travail(meta: dict, demande: str, base: str, nom_force: str = "") -> dict:
    with _verrou:
        apercu(meta, "", "travail", "Je dessine l'outil…" if not base else f"Je modifie : {demande}")
        res = generer(demande, base)
        if not res["ok"]:
            apercu(meta, "", "erreur", "Je n'ai pas réussi : " + "; ".join(res["erreurs"])[:300])
            return res
        precedent = meta if base else None
        nouveau = enregistrer_brouillon(res, demande, nom_force or (meta["nom"] if base else ""), precedent)
        apercu(nouveau, res["html"])
        return {**res, "meta": nouveau}


def creer(demande: str, nom: str = "", attendre: bool = False) -> str:
    """Lance la création (en fond par défaut : Claude met une à deux minutes)."""
    demande = " ".join(str(demande or "").split())
    if len(demande) < 4:
        return "ERREUR : dis-moi à quoi doit servir l'outil."
    meta = {"nom": slug(nom or demande), "titre": nom or "Nouvel outil", "emoji": "✨"}

    def fond() -> str:
        res = _travail(meta, demande, "", nom)
        if res["ok"]:
            m = res["meta"]
            _dire(f"L'outil « {m['titre']} » est prêt dans l'aperçu. Dis « installe-le » ou demande-moi une modification.")
            return f"Outil « {m['titre']} » prêt (brouillon {m['nom']}), affiché dans l'aperçu."
        _dire("Je n'ai pas réussi à créer l'outil : " + "; ".join(res["erreurs"])[:200])
        return "ERREUR : création ratée : " + "; ".join(res["erreurs"])[:300]

    if attendre:
        return fond()
    threading.Thread(target=fond, daemon=True, name="applis-creer").start()
    return ("Je prépare l'outil : il apparaîtra dans l'aperçu d'ici une à deux minutes, avec les boutons Installer, "
            "Modifier et Jeter.")


def modifier(demande: str, nom: str = "", attendre: bool = False) -> str:
    """Nouvelle version d'un brouillon (ou d'une appli installée), montrée en aperçu."""
    demande = " ".join(str(demande or "").split())
    if not demande:
        return "ERREUR : dis-moi ce qu'il faut changer."
    nom = nom or _etat["modif"][0]
    lu = lire_brouillon(nom)
    if nom and (lu is None or slug(lu[0].get("nom", "")) != slug(nom)) and trouver(nom):
        lu = None                                       # une appli installée de ce nom : on part d'elle
    if lu is None and nom:
        cible = trouver(nom)
        if cible:
            d = dossier(cible)
            lu = (_lire_meta(d), (d / "index.html").read_text(encoding="utf-8"))
    if lu is None:
        return "ERREUR : aucun outil à modifier (crée-en un d'abord)."
    meta, base = lu
    _etat["modif"] = ("", 0.0)

    def fond() -> str:
        res = _travail(meta, demande, base)
        if res["ok"]:
            _dire(f"Nouvelle version de « {res['meta']['titre']} » dans l'aperçu.")
            return f"Nouvelle version de « {res['meta']['titre']} » affichée dans l'aperçu (pas encore installée)."
        return "ERREUR : modification ratée : " + "; ".join(res["erreurs"])[:300]

    if attendre:
        return fond()
    threading.Thread(target=fond, daemon=True, name="applis-modifier").start()
    return f"Je modifie « {meta.get('titre', meta['nom'])} » : la nouvelle version arrive dans l'aperçu."


def jeter(nom: str = "") -> str:
    lu = lire_brouillon(nom)
    if lu is None:
        return "ERREUR : aucun brouillon à jeter."
    meta = lu[0]
    shutil.rmtree(_brouillon(meta["nom"]), ignore_errors=True)
    try:
        from . import artefacts
        artefacts.montrer("appli", meta.get("titre", meta["nom"]), {"nom": meta["nom"], "etat": "jete",
                          "titre": meta.get("titre", "")}, sous_titre="Jeté", ident="appli-" + meta["nom"])
    except Exception:
        pass
    return f"Brouillon « {meta.get('titre', meta['nom'])} » jeté."


# --------------------------------------------------------------------------- icône et raccourcis
COULEURS = [("#8b7cff", "#ff6e8a"), ("#4cc9f0", "#8b7cff"), ("#3ddc97", "#4cc9f0"), ("#f5b14c", "#ff6e8a"),
            ("#ff6e8a", "#8b7cff"), ("#7aa2ff", "#3ddc97")]


def _rgb(h: str) -> tuple[int, int, int]:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def icone(cible: Path, titre: str, emoji: str = "", graine: str = "") -> Path | None:
    """Dessine l'icône (.ico, de 16 à 256 px) : l'emoji, ou l'initiale, sur un carré arrondi en dégradé."""
    try:
        from PIL import Image, ImageChops, ImageDraw, ImageFont
    except ImportError:
        return None
    n = 256
    c1, c2 = (_rgb(c) for c in COULEURS[sum(map(ord, graine or titre)) % len(COULEURS)])
    grad = Image.new("RGBA", (n, n))
    px = grad.load()
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * (n - 1))
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)) + (255,)
    reflet = Image.new("L", (n, n), 0)
    ImageDraw.Draw(reflet).ellipse((-n * .3, -n * .55, n * 1.1, n * .45), fill=46)
    grad = Image.composite(Image.new("RGBA", (n, n), (255, 255, 255, 255)), grad, reflet)
    masque = Image.new("L", (n, n), 0)
    ImageDraw.Draw(masque).rounded_rectangle((8, 8, n - 9, n - 9), radius=58, fill=255)
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    img.paste(grad, (0, 0), masque)
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    dessine = False
    if emoji:
        try:
            f = ImageFont.truetype(str(fonts / "seguiemj.ttf"), 136)
            calque = Image.new("RGBA", (n, n), (0, 0, 0, 0))
            ImageDraw.Draw(calque).text((n / 2, n / 2 + 6), emoji, font=f, anchor="mm", embedded_color=True)
            if calque.getbbox():
                ombre = Image.new("RGBA", (n, n), (0, 0, 0, 0))
                ombre.putalpha(ImageChops.multiply(calque.getchannel("A"), Image.new("L", (n, n), 90)))
                img.alpha_composite(ombre, (0, 5))
                img.alpha_composite(calque)
                dessine = True
        except (OSError, ValueError):
            pass
    if not dessine:
        lettre = (plier(titre)[:1] or "J").upper()
        try:
            f = ImageFont.truetype(str(fonts / "segoeuib.ttf"), 150)
        except OSError:
            f = ImageFont.load_default()
        ImageDraw.Draw(img).text((n / 2, n / 2 + 4), lettre, font=f, anchor="mm", fill=(255, 255, 255, 255))
    cible.parent.mkdir(parents=True, exist_ok=True)
    img.save(cible, format="ICO", sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64),
                                         (128, 128), (256, 256)])
    img.save(cible.with_suffix(".png"))
    return cible


def pythonw() -> str:
    exe = sys.executable
    if exe.lower().endswith("python.exe") and Path(exe[:-10] + "pythonw.exe").exists():
        return exe[:-10] + "pythonw.exe"
    return exe


def commande(nom: str) -> tuple[str, str]:
    """(programme, arguments) qui ouvrent l'appli."""
    args = f"-m jarvis.applis_lanceur {slug(nom)}"
    if RACINE is not None or os.environ.get("JARVIS_APPLIS_DIR"):
        args += f' --racine "{racine()}"'
    return pythonw(), args


def raccourci(lnk: Path, cible: str, args: str, cwd: str, ico: str, appid: str, description: str = "") -> Path:
    """Écrit un raccourci .lnk (avec l'AppUserModelID : la fenêtre se range sous ce raccourci dans la barre)."""
    lnk.parent.mkdir(parents=True, exist_ok=True)
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        from win32com.shell import shell
        pythoncom.CoInitialize()
        try:
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                              shell.IID_IShellLink)
            link.SetPath(cible)
            link.SetArguments(args)
            link.SetWorkingDirectory(cwd)
            if ico:
                link.SetIconLocation(ico, 0)
            link.SetDescription(description[:250])
            store = link.QueryInterface(propsys.IID_IPropertyStore)
            store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(appid, pythoncom.VT_LPWSTR))
            store.Commit()
            link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(lnk), 0)
        finally:
            pythoncom.CoUninitialize()
    except ImportError:                                 # sans pywin32 : PowerShell (sans AppUserModelID)
        q = lambda s: str(s).replace("'", "''")
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(lnk)}');$s.TargetPath='{q(cible)}';"
              f"$s.Arguments='{q(args)}';$s.WorkingDirectory='{q(cwd)}';$s.IconLocation='{q(ico)},0';"
              f"$s.Description='{q(description[:250])}';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30,
                       creationflags=0x08000000 if sys.platform == "win32" else 0)
    if not lnk.exists():
        raise OSError(f"raccourci non créé : {lnk}")
    return lnk


def _nom_fichier(titre: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", titre).strip(" .")[:60] or "Outil Jarvis"


# --------------------------------------------------------------------------- installation et gestion
def installer(nom: str = "", ouvrir_apres: bool = False) -> str:
    """Installe le brouillon : dossier, icône, raccourcis Bureau et menu Démarrer."""
    lu = lire_brouillon(nom)
    if lu is None:
        return "ERREUR : aucun brouillon à installer (demande-moi d'abord de créer l'outil)."
    meta, code = lu
    d = dossier(meta["nom"])
    d.mkdir(parents=True, exist_ok=True)
    if (d / "index.html").exists():                        # mise à jour : l'ancienne version est gardée
        shutil.copy2(d / "index.html", d / "index.precedent.html")
    _ecrire(d / "index.html", code)
    ico = icone(d / "icone.ico", meta.get("titre", meta["nom"]), meta.get("emoji", ""), meta["nom"])
    meta["aumid"] = aumid(meta["nom"])
    meta["installee"] = time.strftime("%Y-%m-%d %H:%M")
    cible, args = commande(meta["nom"])
    titre = _nom_fichier(meta.get("titre", meta["nom"]))
    for vieux in meta.get("raccourcis") or []:              # le titre a pu changer : pas de doublon
        if Path(vieux).name != f"{titre}.lnk":
            Path(vieux).unlink(missing_ok=True)
    faits = []
    for lieu in (_bureau(), _menu()):
        try:
            faits.append(str(raccourci(lieu / f"{titre}.lnk", cible, args, str(ROOT), str(ico or ""), meta["aumid"],
                                       meta.get("description", ""))))
        except Exception as e:
            print(f"[applis] raccourci non créé dans {lieu} : {type(e).__name__}: {e}")
    meta["raccourcis"] = faits
    _ecrire_meta(d, meta)
    shutil.rmtree(_brouillon(meta["nom"]), ignore_errors=True)
    try:
        apercu(meta, code, "installee", "Icône posée sur le Bureau.")
    except Exception:
        pass
    if ouvrir_apres:
        ouvrir(meta["nom"])
    if not faits:
        return f"ERREUR : « {meta.get('titre')} » est installé dans {d}, mais aucun raccourci n'a pu être créé."
    return (f"« {meta.get('titre')} » est installé : icône sur le Bureau et dans le menu Démarrer"
            + (" ; je l'ouvre." if ouvrir_apres else "."))


def lister() -> list[dict]:
    r = racine()
    if not r.exists():
        return []
    out = []
    for d in sorted(r.iterdir()):
        if d.is_dir() and not d.name.startswith("_") and (d / "index.html").exists():
            m = _lire_meta(d)
            m.setdefault("nom", d.name)
            m.setdefault("titre", d.name)
            out.append(m)
    return out


def trouver(texte: str, brouillons: bool = False) -> str | None:
    """Le nom de l'appli (installée, ou brouillon) la plus proche de ce qui a été dit, fautes de dictée comprises."""
    if brouillons:
        b = _brouillons()
        noms = {p.parent.name: _lire_meta(p.parent).get("titre", p.parent.name)
                for p in b.glob("*/index.html")} if b.exists() else {}
    else:
        noms = {m["nom"]: m.get("titre", m["nom"]) for m in lister()}
    if not noms:
        return None
    voulu = plier(re.sub(r"(?i)^(?:mon |ma |le |la |l'|mes )?(?:outil|appli(?:cation)?|application)s?\s*(?:de |d'|du |des |pour )?",
                         "", str(texte or "")))
    if not voulu:
        return None
    cles = {}
    for nom, titre in noms.items():
        for c in (plier(nom.replace("-", " ")), plier(titre)):
            cles[c] = nom
            cles[c.replace(" ", "")] = nom
    if voulu in cles or voulu.replace(" ", "") in cles:
        return cles.get(voulu) or cles[voulu.replace(" ", "")]
    for c, nom in cles.items():                           # « convertisseur » → « convertisseur cuisine »
        if len(voulu) >= 4 and (voulu in c or (len(c) >= 4 and c in voulu)):
            return nom
    hit = difflib.get_close_matches(voulu, list(cles), n=1, cutoff=0.72)
    return cles[hit[0]] if hit else None


def ouvrir(nom: str) -> str:
    cible = trouver(nom) if not (dossier(nom) / "index.html").exists() else slug(nom)
    if not cible:
        return f"ERREUR : je ne connais pas d'outil « {nom} »."
    exe, args = commande(cible)
    if os.environ.get("JARVIS_SANS_FENETRE"):
        return f"Ouverture de « {cible} » (non lancée : mode test)."
    import shlex
    subprocess.Popen([exe] + shlex.split(args, posix=False), cwd=str(ROOT),
                     creationflags=0x08000000 if sys.platform == "win32" else 0)
    titre = _lire_meta(dossier(cible)).get("titre", cible)
    return f"J'ouvre {titre}."


def supprimer(nom: str) -> str:
    """Retire les raccourcis et met le dossier de l'appli à la corbeille (récupérable)."""
    cible = trouver(nom) if not (dossier(nom) / "index.html").exists() else slug(nom)
    if not cible:
        return f"ERREUR : je ne connais pas d'outil « {nom} »."
    d = dossier(cible)
    meta = _lire_meta(d)
    titre = _nom_fichier(meta.get("titre", cible))
    liens = set(meta.get("raccourcis") or []) | {str(_bureau() / f"{titre}.lnk"), str(_menu() / f"{titre}.lnk")}
    for lnk in liens:
        Path(lnk).unlink(missing_ok=True)
    try:
        if _menu().exists() and not any(_menu().iterdir()):
            _menu().rmdir()
    except OSError:
        pass
    try:
        from send2trash import send2trash
        send2trash(str(d))
    except Exception as e:
        return f"ERREUR : raccourcis retirés, mais le dossier {d} n'a pas pu aller à la corbeille : {e}"
    return f"« {meta.get('titre', cible)} » supprimé : raccourcis retirés, dossier envoyé à la corbeille."


def demander_modif(nom: str) -> str:
    """Bouton « Modifier » : la prochaine phrase de JB qui ressemble à un changement s'applique à cette appli."""
    _etat["modif"] = (slug(nom), time.time())
    return "ok"


def modif_en_attente(delai: float = 240) -> str:
    nom, quand = _etat["modif"]
    return nom if nom and time.time() - quand < delai else ""


# --------------------------------------------------------------------------- actions de l'encadré
def _action_installer(d: dict) -> dict:
    texte = installer(str(d.get("nom") or ""))
    return {"texte": texte, "ok": not texte.startswith("ERREUR")}


def _action_modifier(d: dict) -> dict:
    if d.get("demande"):
        return {"texte": modifier(str(d["demande"]), str(d.get("nom") or ""))}
    demander_modif(str(d.get("nom") or ""))
    _dire("Dis-moi ce que je change, par exemple : ajoute un bouton pour tout effacer.")
    return {"texte": "Dis à Jarvis ce qu'il faut changer (à la voix ou par écrit)."}


def _action_jeter(d: dict) -> dict:
    return {"texte": jeter(str(d.get("nom") or ""))}


def _action_ouvrir(d: dict) -> dict:
    return {"texte": ouvrir(str(d.get("nom") or ""))}


def brancher() -> None:
    try:
        from . import artefacts
        artefacts.actions.update({"appli_installer": _action_installer, "appli_modifier": _action_modifier,
                                  "appli_jeter": _action_jeter, "appli_ouvrir": _action_ouvrir})
    except Exception as e:
        print(f"[applis] actions de l'encadré non branchées : {e}")


brancher()


# --------------------------------------------------------------------------- ordres directs (direct.py)
def ordre_direct(kind: str, g: dict, orig: str):
    """« liste mes outils », « ouvre mon outil X », « crée-moi un outil pour… », et la modification demandée par
    le bouton « Modifier ». None : la phrase va au cerveau."""
    from .direct import Order
    if kind == "applis_liste":
        return Order(kind, "outil_perso", {"action": "lister"}, "", verbatim=True)
    if kind == "applis_ouvrir":
        cible = trouver(g.get("x", ""))
        if not cible:
            return None
        return Order(kind, "outil_perso", {"action": "ouvrir", "nom": cible}, "", verbatim=True)
    if kind == "applis_creer":
        demande = (g.get("x") or g.get("x2") or "").strip()
        if len(demande.split()) < 2:
            return None
        from .direct import fold                        # 0.45 : « je veux un outil pour percer du béton » n'est pas une appli
        fd, fo = fold(demande), fold(orig)
        if re.search(r"\b(?:percer|visser|couper|scier|poncer|clouer|serrer|desserrer|souder|decouper|carreler|peindre|bricoler|"
                     r"jardiner|tondre|tailler|demonter|deboucher|beton|carrelage|parquet|placo)\b", fd):
            return None
        if not re.match(r"\W*(?:jarvis\W*)?(?:cree|fais|genere|construis|developpe|programme|code)", fo) and not re.match(
                r"(?:pour|qui|de (?:calcul|suivi|conversion|gestion)|\w+ (?:pour|qui))\b", fd):
            return None
        return Order(kind, "outil_perso", {"action": "creer", "demande": orig}, "", verbatim=True)
    if kind == "applis_installer":
        if lire_brouillon() is None:
            return None
        return Order(kind, "outil_perso", {"action": "installer"}, "", verbatim=True)
    if kind == "applis_modif":
        nom = modif_en_attente()
        if not nom:
            return None
        return Order(kind, "outil_perso", {"action": "modifier", "nom": nom, "demande": orig}, "", verbatim=True)
    return None
