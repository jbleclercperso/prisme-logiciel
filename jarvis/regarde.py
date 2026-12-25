"""« Ce que je regarde » (0.45) : le vrai fichier derrière la fenêtre de devant. « Cette photo-là, mets-lui un costume de
clown » → la photo ouverte dans Photos, sélectionnée dans l'Explorateur ou affichée dans le navigateur part au Studio ;
« résume ce PDF » → le PDF est lu en entier, pas seulement la page visible. Rien n'est cliqué, copié ni modifié.

Où est le fichier, du plus sûr au moins sûr : la sélection de l'Explorateur, l'adresse du navigateur, les fichiers que tient
le logiciel, puis le nom écrit dans le titre, cherché dans les dossiers ouverts, les fichiers récents et les dossiers
habituels. Une photo sans fichier (page web) : l'image affichée est copiée telle qu'on la voit."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import config as _config
from .tools import studio

PHOTOS = studio.IMAGE_EXT
DOCS = (".pdf", ".docx", ".xlsx", ".xlsm")            # ceux que Jarvis sait lire en entier
NAVIGATEURS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")
VISIONNEUSES = re.compile(r"photo|irfan|xnview|imageglass|honeyview|faststone|nomacs|picasa|mspaint|paint|gimp|photoshop|affinity", re.I)
CHERCHE_S = 2.5                     # au plus, pour retrouver un nom dans les dossiers
_IGNORES = {"appdata", "node_modules", ".git", "__pycache__", "windows", "program files", "program files (x86)", "programdata", "$recycle.bin", ".cache"}

_NOM = r"(?:photo|image|cliche|portrait|dessin|illustration|selfie)"
_DESIGNE = re.compile(
    rf"\b(?:cette|cet|ce) {_NOM}\b|\b(?:la|l'|le) ?{_NOM} (?:la\b|(?:qui est |qu'on voit |affichee? |ouverte? )?(?:a l'ecran|sur (?:l'|mon )ecran|devant moi|"
    rf"sous (?:mes|les) yeux|affichee?|ouverte?|selectionnee?)\b|que (?:je (?:regarde|vois)|j'ai (?:devant|sous|ouverte?|a l'ecran|selectionnee?)))|"
    rf"\b(?:celle|celui|ce) que je (?:regarde|vois)\b|\b{_NOM} que je (?:suis en train de )?regarde(?:r)?\b")
_PRONOM = re.compile(r"\b(?:mets?|met|ajoute|rajoute|enleve|retire|change|donne|fais|rends|transforme|habille|deguise|colorie|colore|retouche|anime|modifie)"
                     r"[- ](?:lui|la|le|les)\b")
_AUTRE_OBJET = re.compile(r"\b(?:volume|son|musique|fenetre|ecran|lumiere|rappel|minuteur|alarme|agenda|fichier|dossier|mail|message|video youtube|"
                          r"luminosite|onglet|page|texte|document)\b")
_PHOTO_NOMMEE = re.compile(r"\.(?:png|jpe?g|webp|bmp)\b", re.I)


def _plat(phrase: str) -> str:
    return studio._fold(str(phrase).replace("’", "'"))


def designe(phrase: str) -> bool:
    """La phrase parle-t-elle de la photo qu'il a devant lui ? (« cette photo », « l'image que je regarde »)"""
    return bool(_DESIGNE.search(_plat(phrase)))


def _pronom(phrase: str) -> bool:
    """« mets-lui des lunettes », « rends-la plus claire » : seulement si une visionneuse de photos est devant."""
    f = _plat(phrase)
    return bool(_PRONOM.search(f)) and len(f.split()) >= 3 and not _AUTRE_OBJET.search(f)


_RETOUCHE = re.compile(r"\b(?:mets?|met|ajoute|rajoute|change|remplace|enleve|retire|transforme|habille|deguise|retouche|modifie|rends|colorie|colore|"
                       r"ameliore|agrandis|recadre|efface|gomme|floute|vieillis|rajeunis|coiffe|maquille|anime|animer|fais (?:lui|la|le|en|bouger)|donne lui)\b")
_RANGER = re.compile(r"\b(?:fond d'ecran|dossiers?|corbeille|bureau|de cote|favoris|plein ecran|album|mail|cle usb|telephone|imprim\w*|en pdf|whatsapp|instagram|"
                     rf"facebook)\b|\b(?:enleve|retire|change|remplace|efface|mets?|agrandis)(?: moi)? (?:cette|la|cet|l') ?{_NOM}(?: la)?\W*$")


def retouche(phrase: str) -> bool:
    """Un ordre de retouche (« mets-lui… », « rends-la… »), pas une question ni un rangement (« mets cette photo en fond d'écran »)."""
    f = _plat(phrase)
    return ("?" not in phrase and len(f.split()) >= 3 and bool(_RETOUCHE.search(f)) and not _RANGER.search(f)
            and not re.search(r"\b(?:comment|pourquoi|resume|decris|explique|analyse|traduis|qui est|c'est quoi)\b", f))


# --------------------------------------------------------------------------- le nom écrit dans le titre
def nom_du_titre(titre: str) -> str:
    """« IMG_2031.jpg - Photos », « Contrat.pdf et 3 pages de plus - Microsoft Edge » → le nom du fichier, '' sinon."""
    t = re.sub(r"[\u200e\u200f\u202a-\u202e]", "", str(titre or "")).strip()
    t = re.sub(r"^[*●•]\s*|^\(\d+\)\s*", "", t)
    ext = "|".join(re.escape(e[1:]) for e in PHOTOS + DOCS)
    m = re.search(rf"^(.*?\.(?:{ext}))(?![\w])", t, re.I)
    nom = m.group(1) if m else re.split(r"\s+[-–—|]\s+(?=[^-–—|]*$)", t)[0]
    nom = re.sub(r'^.*[\\/]', "", nom)               # certains logiciels écrivent le chemin entier
    return nom.strip().strip('"')


def _chemin_du_titre(titre: str) -> Path | None:
    m = re.search(r"([A-Za-z]:\\[^<>\"|?*]+?\.\w{2,5})(?!\w)", str(titre or ""))
    return Path(m.group(1)) if m and Path(m.group(1)).is_file() else None


def _bon(p: Path, nom: str, exts: tuple) -> bool:
    """Ce fichier est-il celui du titre ? Avec ou sans son extension (Windows la cache souvent)."""
    if p.suffix.lower() not in exts:
        return False
    n = nom.lower()
    return p.name.lower() == n or p.stem.lower() == n


# --------------------------------------------------------------------------- Windows : ce que disent les logiciels
def _explorateurs() -> list[tuple[int, str, list[str]]]:
    """[(poignée, dossier, fichiers sélectionnés)] des fenêtres de l'Explorateur ouvertes."""
    from .bureau import com_fil
    com_fil()
    import win32com.client
    out = []
    for w in win32com.client.Dispatch("Shell.Application").Windows():
        try:
            if "explorer" not in str(w.FullName).lower():
                continue
            doc = w.Document
            sel = doc.SelectedItems()
            out.append((int(w.HWND), str(doc.Folder.Self.Path), [str(sel.Item(i).Path) for i in range(min(sel.Count, 5))]))
        except Exception:
            continue
    return out


def _tenus(hwnd: int) -> list[str]:
    """Les fichiers nommés au lancement du logiciel de cette fenêtre, et ceux qu'il garde ouverts."""
    import ctypes

    import psutil
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    out = []
    try:
        p = psutil.Process(pid.value)
        out += [a.strip('"') for a in p.cmdline()[1:]]
    except Exception:
        pass
    return out


def _adresse(hwnd: int) -> str:
    """L'adresse affichée par le navigateur (« file:///C:/… »), '' si illisible."""
    from .tools import voir_ecran
    ui = voir_ecran._uia()
    U = ui.UIA
    el = ui.uia.ElementFromHandle(hwnd)
    e = el.FindFirst(U.TreeScope_Descendants, ui.uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, ui.ids["Edit"]))
    if not e:
        return ""
    return str(e.GetCurrentPropertyValue(U.UIA_ValueValuePropertyId) or "")


def _recents(nom: str) -> list[str]:
    """Les fichiers ouverts récemment qui portent ce nom (raccourcis que Windows garde lui-même)."""
    d = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Recent"
    liens = [f for f in d.glob("*.lnk") if f.stem.lower() == nom.lower() or Path(f.stem).stem.lower() == nom.lower()]
    if not liens:
        return []
    from .bureau import com_fil
    com_fil()
    import win32com.client
    sh = win32com.client.Dispatch("WScript.Shell")
    liens.sort(key=lambda f: -f.stat().st_mtime)
    return [str(sh.CreateShortcut(str(f)).TargetPath or "") for f in liens[:5]]


def _depuis_adresse(url: str) -> Path | None:
    u = str(url or "").strip()
    if re.match(r"file:///?[a-z]", u, re.I):
        u = unquote(urlsplit(u).path)
        u = u.lstrip("/") if re.match(r"/+[A-Za-z]:", u) else u
    p = Path(unquote(u)) if re.match(r"[A-Za-z]:[\\/]|/", u) else None
    return p if p is not None and p.is_file() else None


def _dossiers() -> list[Path]:
    from . import carte_pc
    out = []
    try:
        out = [Path(str(d.get("chemin"))) for d in carte_pc.dossiers_connus() if d.get("chemin")]
    except Exception:
        pass
    maison = Path.home()
    return list(dict.fromkeys(out + [maison / n for n in ("Downloads", "Pictures", "Desktop", "Documents", "OneDrive")]))


def chercher(nom: str, exts: tuple, dossiers: list[Path], delai: float = CHERCHE_S) -> Path | None:
    """Le fichier de ce nom le plus récent dans ces dossiers et leurs sous-dossiers, en un temps borné."""
    fin, trouves = time.monotonic() + delai, []
    for d in dossiers:
        for racine, sous, fichiers in os.walk(d):
            sous[:] = [s for s in sous if s.lower() not in _IGNORES and not s.startswith(".")]
            trouves += [Path(racine) / f for f in fichiers if _bon(Path(f), nom, exts)]
            if time.monotonic() > fin:
                break
        if trouves or time.monotonic() > fin:
            break
    return max(trouves, key=lambda p: p.stat().st_mtime, default=None)


def fichier(fenetre: tuple[int, str, str], exts: tuple = PHOTOS + DOCS) -> Path | None:
    """Le fichier affiché ou sélectionné dans cette fenêtre (poignée, titre, programme), ou None. Jamais au hasard : le nom
    trouvé doit être celui du titre, sauf quand le logiciel donne le chemin lui-même."""
    hwnd, titre, appli = fenetre

    def essai(f, defaut):
        try:
            return f()
        except Exception as e:
            if sys.platform == "win32":
                print(f"[regarde] {f.__name__} : {type(e).__name__}: {str(e)[:100]}")
            return defaut
    fenetres = essai(_explorateurs, [])
    if "explor" in appli.lower():
        choisis = [Path(x) for h, _, sel in fenetres if h == hwnd for x in sel]
        choisis = [p for p in choisis if p.is_file() and p.suffix.lower() in exts]
        return choisis[0] if len(choisis) == 1 else None
    if any(n in appli.lower() for n in NAVIGATEURS):
        def adresse(): return _adresse(hwnd)
        p = _depuis_adresse(essai(adresse, ""))
        if p is not None:
            return p if p.suffix.lower() in exts else None
        return None                                     # une page d'Internet n'est pas un fichier du PC, même si le nom s'y trouve
    direct = _chemin_du_titre(titre)
    if direct is not None:
        return direct if direct.suffix.lower() in exts else None
    nom = nom_du_titre(titre)
    if len(nom) < 2:
        return None

    def tenus(): return _tenus(hwnd)
    def recents(): return _recents(nom)
    for source in (tenus, recents):
        for x in essai(source, []):
            p = Path(x)
            if _bon(p, nom, exts) and p.is_file():
                return p
    ouverts = [Path(d) for _, d, _ in fenetres if d and Path(d).is_dir()]
    for d in ouverts:                                   # le dossier d'où il l'a ouverte, sans ses sous-dossiers
        hit = next((p for p in d.iterdir() if _bon(p, nom, exts)), None)
        if hit is not None:
            return hit
    return chercher(nom, exts, _dossiers())


def _image_affichee(hwnd: int) -> Path | None:
    """Une photo sans fichier (page web) : la plus grande image de la fenêtre, copiée telle qu'on la voit."""
    from PIL import ImageGrab

    from .tools import voir_ecran
    ui = voir_ecran._uia()
    U = ui.UIA
    el = ui.uia.ElementFromHandle(hwnd)
    f = el.CurrentBoundingRectangle
    trouves = el.FindAllBuildCache(U.TreeScope_Descendants, ui.uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, ui.ids["Image"]), ui.cache)
    zones = []
    for i in range(min(trouves.Length, 400)):
        r = trouves.GetElement(i).CachedBoundingRectangle
        g, h, d, b = max(r.left, f.left), max(r.top, f.top), min(r.right, f.right), min(r.bottom, f.bottom)
        if d - g >= 200 and b - h >= 200:
            zones.append(((d - g) * (b - h), (g, h, d, b)))
    if not zones:
        return None
    dossier = _config.DATA / "photos-ecran"
    dossier.mkdir(parents=True, exist_ok=True)
    p = dossier / time.strftime("photo-%Y%m%d-%H%M%S.png")
    ImageGrab.grab(bbox=max(zones)[1], all_screens=True).convert("RGB").save(p)
    return p


# --------------------------------------------------------------------------- pour le cœur
def _fenetre() -> tuple[int, str, str] | None:
    if sys.platform != "win32":
        return None
    from .tools import voir_ecran
    return voir_ecran._fenetre()


def photo(phrase: str) -> tuple[list[str], str]:
    """(la photo qu'il regarde, pourquoi il n'y en a pas). ([], '') : la phrase ne parle pas d'une photo à l'écran."""
    nomme = designe(phrase)
    if not nomme and not _pronom(phrase):
        return [], ""
    fen = _fenetre()
    if fen is None:
        return [], "Je ne vois aucune fenêtre ouverte devant toi." if nomme and sys.platform == "win32" else ""
    if not nomme and not (VISIONNEUSES.search(fen[2]) or VISIONNEUSES.search(fen[1].rsplit(" - ", 1)[-1]) and " - " in fen[1]):
        return [], ""
    p = fichier(fen, PHOTOS)
    if p is None and nomme and "explor" not in fen[2].lower():
        try:
            p = _image_affichee(fen[0])
        except Exception as e:
            print(f"[regarde] image affichée : {type(e).__name__}: {str(e)[:100]}")
    if p is None:
        return [], ("Je ne trouve pas la photo dont tu parles : ouvre-la en grand, ou clique dessus une fois dans son dossier, "
                    "et redis-le-moi.") if nomme else ""
    print(f"[regarde] photo : {p.name}")
    return [str(p)], ""


def texte_entier(fenetre: tuple[int, str, str]) -> tuple[str, str]:
    """(nom, texte complet) du document affiché dans cette fenêtre, ('', '') s'il n'y en a pas."""
    if not re.search(r"\.(?:pdf|docx|xlsx|xlsm)\b", fenetre[1], re.I) and not re.search(
            r"acro|pdf|sumatra|foxit|word|excel|office|explor", fenetre[2], re.I):
        return "", ""
    p = fichier(fenetre, DOCS)
    if p is None or p.stat().st_size > 200_000_000:
        return "", ""
    from .tools import files
    return p.name, str(files.lire_texte(p) or "").strip()
