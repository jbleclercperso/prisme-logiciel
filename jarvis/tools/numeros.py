"""Cliquer sans souris (0.45) : des numéros sur ce qui se clique, une grille quand Windows ne voit rien, et
« clique sur <nom> ».

« montre les numéros » → pastilles sur la fenêtre active ; « 12 », « double-clique 12 », « clic droit 12 » ; elles
s'effacent au clic, à « cache les numéros » ou après 20 s. Le relevé vient d'UI Automation (cartes_applis), le calque
de pastilles.py. Un élément qui envoie, paie, supprime ou publie demande toujours l'accord.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

from .. import bureau
from .registry import runtime, tool

DUREE = 20.0
MAX = 180                       # au-delà, l'écran devient illisible : les plus petits doublons sont déjà retirés
RISQUE_FR = re.compile(r"\bachat|\bvirement|\b(?:valide\w*|confirm\w*|proced\w*|final\w*|passe\w*) .*(?:paiement|commande|reservation)|"
                       r"\breserver\b|ne pas enregistrer|sans enregistrer|\bresilier|\bjeter\b")
RISQUE_EN = re.compile(r"\b(?:send|delete|remove|buy|pay|purchase|checkout|submit|order|transfer|post|tweet|publish|erase|"
                       r"uninstall|discard)\b|don'?t save|place order|without saving")
PAS_RISQUE = re.compile(r"\b(?:envoyes?|supprimes?|publies?|supprimees?|envoyees?|publiees?|publications?|publicites?|"
                        r"commandes|publicitaire|papiers?|sent|deleted|posts)\b")
TYPES_DITS = {"bouton": ("Button", "SplitButton"), "lien": ("Hyperlink",), "onglet": ("TabItem",), "menu": ("MenuItem",),
              "case": ("CheckBox",), "champ": ("Edit", "ComboBox"), "option": ("RadioButton",), "liste": ("ComboBox",)}


@dataclass
class Element:
    nom: str
    type: str
    rect: tuple                 # gauche, haut, droite, bas, en pixels de l'écran
    uia: object = None
    visible: bool = True

    @property
    def centre(self) -> tuple[int, int]:
        r = self.rect
        return (r[0] + r[2]) // 2, (r[1] + r[3]) // 2


@dataclass
class _Etat:
    mode: str = ""              # '' | 'numeros' | 'grille'
    items: dict = field(default_factory=dict)
    fenetre: object = None
    region: tuple = ()
    pile: list = field(default_factory=list)
    t: float = 0.0


etat = _Etat()
_verrou = threading.RLock()


def _calque():
    global calque
    if calque is None:
        from ..pastilles import Calque
        calque = Calque()
    return calque


calque = None                   # remplacé par un faux dans les essais


def _immobile() -> None:
    """Une page qui défile toute seule : on l'arrête avant de viser quelque chose dedans."""
    from . import gestes
    gestes.defilement.stop()


def actif() -> str:
    """'numeros' ou 'grille' si c'est affiché en ce moment, sinon ''."""
    if etat.mode and time.monotonic() - etat.t > DUREE:
        etat.mode = ""
    return etat.mode


def risque(nom: str, type_: str = "") -> bool:
    """Ce bouton envoie-t-il, paie-t-il, supprime-t-il, publie-t-il ? (Un dossier « Éléments envoyés » : non.)"""
    from .. import cartes_applis
    n = cartes_applis.fold(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(nom or "")))     # « btnDelete » aussi
    if type_ in ("TabItem", "TreeItem"):
        return False
    if len(n) > 60:                                         # titre d'article : non ; « Supprimer l'article … du panier » : oui
        if type_ not in ("Button", "SplitButton", "MenuItem"):
            return False
        n = n[:60]
    n = PAS_RISQUE.sub(" ", n)
    return bool(cartes_applis.RISQUE.search(n) or RISQUE_FR.search(n) or RISQUE_EN.search(n))


# --------------------------------------------------------------------------- relevé
def trier(bruts: list[Element], cadres: list[tuple]) -> list[Element]:
    """Garde ce qui se voit et se clique, une fois chacun, dans l'ordre de lecture."""
    vus: list[Element] = []
    for e in bruts:
        g, t, d, b = e.rect
        if not e.visible or d - g < 5 or b - t < 5:
            continue
        x, y = e.centre
        if not any(c[0] <= x < c[2] and c[1] <= y < c[3] for c in cadres):
            continue
        double = next((v for v in vus if _meme(v.rect, e.rect)), None)
        if double is not None:                              # une ligne et le lien qu'elle contient : un seul numéro
            if not double.nom and e.nom:
                double.nom, double.type, double.uia = e.nom, e.type, e.uia
            continue
        vus.append(e)
    vus.sort(key=lambda e: (e.centre[1] // 24, e.rect[0]))
    return vus


def _meme(a: tuple, b: tuple) -> bool:
    l = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    aire = lambda r: max(1, (r[2] - r[0]) * (r[3] - r[1]))
    return l * h / max(aire(a), aire(b)) > 0.75


def _relever_uia(hwnds: list[int]) -> list[Element]:
    """Tout ce qui se clique dans ces fenêtres, en un seul appel groupé par fenêtre (relevé de cartes_applis)."""
    from .. import cartes_applis
    ui = cartes_applis._ui_fil()
    U = ui.UIA
    cache, detail = ui.cache, False
    try:
        cache = ui.cache.Clone()
        for p in (U.UIA_IsOffscreenPropertyId, U.UIA_IsEnabledPropertyId):
            cache.AddProperty(p)
        detail = True
    except Exception as e:                                  # sans ces deux précisions : le cadre de la fenêtre suffit
        print(f"[numéros] relevé simple ({type(e).__name__})")
    cond = ui.cond
    try:                                                    # et tout ce qui dit savoir être cliqué, même sans type connu
        cond = ui.uia.CreateOrCondition(cond, ui.uia.CreatePropertyCondition(U.UIA_IsInvokePatternAvailablePropertyId, True))
    except Exception:
        pass
    out: list[Element] = []
    for h in hwnds:
        found = ui.uia.ElementFromHandle(h).FindAllBuildCache(U.TreeScope_Descendants, cond, cache)
        for i in range(min(found.Length, 4000)):
            e = found.GetElement(i)
            t = ui.type_de(e)
            if t == "Document":
                continue
            try:
                r = e.CachedBoundingRectangle
                if detail and not e.GetCachedPropertyValue(U.UIA_IsEnabledPropertyId):
                    continue
                hors = detail and bool(e.GetCachedPropertyValue(U.UIA_IsOffscreenPropertyId))
            except Exception:
                continue
            nom = cartes_applis.propre(e.CachedName) or ("" if t in ("Edit", "ComboBox") else
                                                         cartes_applis.propre(e.CachedAutomationId))
            out.append(Element(" ".join(nom.split())[:120], t, (r.left, r.top, r.right, r.bottom), e, not hors))
    return out


relever_brut = _relever_uia     # remplacé par un faux dans les essais


_reveillees: set = set()        # navigateurs à qui on a déjà laissé le temps de décrire leur page


def relever(f, tout: bool = False) -> list[Element]:
    """Les éléments cliquables de la fenêtre et de ses menus ouverts. tout=True : ceux qui sont hors de vue aussi."""
    e = bureau.ecran
    hwnds = [f.hwnd] + list(e.popups(f.hwnd))
    cadres = [e.rect(h) for h in hwnds]
    bruts = relever_brut(hwnds)
    visibles = trier(bruts, cadres)
    if f.exe in bureau.NAVIGATEURS and len(visibles) < 25 and f.hwnd not in _reveillees:
        _reveillees.add(f.hwnd)                             # Chrome ne décrit la page qu'une fois qu'on le lui a demandé
        time.sleep(0.6)
        encore = relever_brut(hwnds)
        if len(encore) > len(bruts):
            bruts, visibles = encore, trier(encore, cadres)
    if not tout:
        return visibles
    ids = {id(x) for x in visibles}
    return visibles + [x for x in bruts if id(x) not in ids and x.nom and not any(_meme(x.rect, v.rect) for v in visibles)]


# --------------------------------------------------------------------------- affichage
def _afficher(f, items: dict, cadre: tuple, grille: bool = False) -> None:
    raison = _calque().montrer(cadre, [(n, x.rect if isinstance(x, Element) else x) for n, x in items.items()], DUREE,
                               bureau.ecran.echelle(f.hwnd) if f else 1.0, grille)
    if raison:
        etat.mode, etat.items = "", {}
        _calque().cacher()                                  # un affichage en retard ne doit pas laisser des numéros morts
        raise RuntimeError(f"je n'arrive pas à afficher les numéros ({raison})")
    etat.mode, etat.items, etat.fenetre, etat.t = "grille" if grille else "numeros", items, f, time.monotonic()
    try:
        from .. import carte_pc
        carte_pc.vider_choix()                              # « 2 » vise maintenant le numéro, plus un ancien « lequel ? »
    except Exception:
        pass


def _cacher() -> bool:
    etait = bool(actif())
    etat.mode, etat.items, etat.pile = "", {}, []
    if calque is not None:
        calque.cacher()
    return etait


def effacer() -> bool:
    with _verrou:
        return _cacher()


def _union(cadres: list[tuple]) -> tuple:
    return (min(c[0] for c in cadres), min(c[1] for c in cadres), max(c[2] for c in cadres), max(c[3] for c in cadres))


def _numeroter(f, els: list[Element]) -> None:
    e = bureau.ecran
    # le calque ne prend jamais plus que les écrans, même si une fenêtre dépasse
    ecrans = _union([m["ecran"] for m in e.moniteurs()])
    c = _union([e.rect(f.hwnd)] + [x.rect for x in els])
    cadre = (max(c[0], ecrans[0]), max(c[1], ecrans[1]), min(c[2], ecrans[2]), min(c[3], ecrans[3]))
    _afficher(f, dict(enumerate(els, 1)), cadre)


def cases(region: tuple) -> dict:
    """Les neuf cases d'une région, comme le pavé d'un téléphone (1 en haut à gauche)."""
    g, t, d, b = region
    xs = [g + (d - g) * i // 3 for i in range(4)]
    ys = [t + (b - t) * i // 3 for i in range(4)]
    return {r * 3 + c + 1: (xs[c], ys[r], xs[c + 1], ys[r + 1]) for r in range(3) for c in range(3)}


def _grille(f, region: tuple | None = None, empiler: bool = True) -> None:
    e = bureau.ecran
    if region is None:
        region = e.rect(f.hwnd) if f else e.moniteurs()[0]["utile"]
        etat.pile = []
    elif empiler:
        etat.pile.append(etat.region)
    etat.region = region
    _afficher(f, cases(region), region, True)


# --------------------------------------------------------------------------- clic
def _clic(f, x: int, y: int, comment: str) -> str:
    """Vrai clic au point donné ; '' si c'est parti, sinon la raison."""
    e = bureau.ecran
    if f is not None:
        dessus = e.fenetre_au_point(x, y)
        permis = {f.hwnd, *e.popups(f.hwnd)}
        a = e.avant()
        if dessus not in permis or (a and a.hwnd not in permis):
            souci = bureau.viser(f)
            if souci:
                return souci
            if not bureau.attendre(lambda: e.fenetre_au_point(x, y) in {f.hwnd, *e.popups(f.hwnd)}, 0.4):
                return "une autre fenêtre est devant cet endroit."
        elif e.protegee(f.pid):
            return f"{bureau.nom(f)} tourne en administrateur, Windows m'empêche d'y cliquer."
    if not e.clic(x, y, "droit" if comment == "clic_droit" else "gauche", comment == "double_cliquer"):
        return "Windows a bloqué le clic."
    return ""


def _place_actuelle(x: Element) -> tuple | None:
    """Où est l'élément maintenant (la page a pu défiler) ; None s'il a disparu. Sans UIA : sa place d'origine."""
    if x.uia is None:
        return x.rect
    try:
        r = x.uia.CurrentBoundingRectangle
        r = (r.left, r.top, r.right, r.bottom)
    except Exception as e:                                  # « élément disparu » ; toute autre panne : sa place d'origine
        return None if getattr(e, "hresult", 0) & 0xFFFFFFFF == 0x80040201 else x.rect
    return r if r[2] - r[0] > 2 and r[3] - r[1] > 2 else None


DITS = {"cliquer": "J'ai cliqué sur", "double_cliquer": "Double-clic sur", "clic_droit": "Clic droit sur"}


def _agir(f, x: Element, comment: str = "cliquer", etiquette: str = "") -> str:
    """Clique sur l'élément (accord d'abord s'il est risqué) et dit ce qui a changé."""
    e = bureau.ecran
    quoi = f"« {x.nom[:60]} »" if x.nom else etiquette or "cet élément"
    if comment != "clic_droit" and risque(x.nom, x.type) and not runtime.confirm(f"Je clique sur {quoi} dans {bureau.nom(f)} ?"):
        return "Action annulée : il a refusé le clic."
    r = _place_actuelle(x)
    if r is None:
        return f"ERREUR : {quoi} n'est plus là, la fenêtre a changé. Redis « montre les numéros »."
    x.rect = r
    avant = (bureau.cible(), set(e.popups(f.hwnd)))
    cadres = [e.rect(h) for h in (f.hwnd, *avant[1])]
    dedans = any(c[0] <= x.centre[0] < c[2] and c[1] <= x.centre[1] < c[3] for c in cadres)
    if x.visible and dedans:
        souci = _clic(f, *x.centre, comment)
        if souci:
            return f"ERREUR : {souci}"
    elif comment == "cliquer" and x.uia is not None:            # hors de vue : on l'active par son nom, sans la souris
        try:
            from pywinauto.controls.uiawrapper import UIAWrapper
            from pywinauto.uia_element_info import UIAElementInfo

            from . import interface
            interface._press(UIAWrapper(UIAElementInfo(x.uia)))
        except Exception as err:
            return f"ERREUR : {quoi} est hors de vue et ne répond pas ({type(err).__name__})."
    else:
        return f"ERREUR : {quoi} est hors de vue, fais défiler d'abord."
    return f"{DITS[comment]} {quoi}." + _suite(f, avant)


def _suite(f, avant: tuple) -> str:
    """Ce que le clic a changé, pour le modèle (jamais inventé : seulement ce qui se relit)."""
    e = bureau.ecran
    vu = lambda: [t for t in (
        "la fenêtre s'est fermée" if not e.existe(f.hwnd) else "",
        f"titre maintenant : « {e.info(f.hwnd).titre[:80]} »" if e.existe(f.hwnd) and avant[0] and
        avant[0].hwnd == f.hwnd and e.info(f.hwnd).titre != avant[0].titre else "",
        "un menu ou une boîte s'est ouvert" if set(e.popups(f.hwnd)) - avant[1] else "") if t]
    bureau.attendre(vu, 0.35)
    return "\n[détail] " + (" ; ".join(vu()) or "clic envoyé, aucun changement visible pour l'instant")


# --------------------------------------------------------------------------- « clique sur <nom> »
def _nettoyer(dit: str) -> tuple[str, str]:
    """« le bouton Enregistrer sous » → (« enregistrer sous », « bouton »)."""
    q = re.sub(r"\s+", " ", re.sub(r"[«»\"“”.!?]", " ", bureau.fold(dit))).strip()
    q = re.sub(r"^(?:sur )?(?:le |la |les |l'|un |une |cette |ce |cet )?", "", q)
    m = re.match(r"(bouton|lien|onglet|menu|case|champ|option|liste|icone|rubrique|texte)s?\b\s*(?:a cocher |de texte |deroulante? )?"
                 r"(?:(?:qui s'appelle|nomme|intitule|marque|ou il y a (?:ecrit|marque)|avec|de|du|des|d') ?)?(.*)$", q)
    if m and m.group(2):
        return m.group(2).strip(), m.group(1)
    return q, ""


def ressemblance(q: str, nom: str) -> float:
    """De 0 à 1 : exact, début, mots contenus, puis à l'oreille (la transcription écorche les noms)."""
    n = re.sub(r"[^a-z0-9+#%]+", " ", bureau.fold(re.sub(r"\((?:&?\w)\)|&", "", nom))).strip()
    q = re.sub(r"[^a-z0-9+#%]+", " ", q).strip()
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    if len(n) > 100:                                        # un paragraphe entier : seulement s'il commence ainsi
        return 0.8 if n.startswith(q + " ") else 0.0
    if q.replace(" ", "") == n.replace(" ", ""):
        return 0.99
    part = len(q) / len(n)
    if n.startswith(q + " "):
        return 0.86 + 0.1 * part
    if f" {q} " in f" {n} ":
        if re.search(r"\b(?:ne pas|sans|refuser|don t|not|without)\b", n) and not re.search(r"\b(?:pas|sans|refuser)\b", q):
            return 0.0                                      # « accepter » n'est pas « Continuer sans accepter »
        return 0.80 + 0.1 * part
    if len(q) < 4 or len(n) < 4 or not 0.4 <= part <= 2.5:
        return 0.0
    if any(a != b and re.fullmatch(rf"(?:des?|dis|in|un|mal){re.escape(b[:5])}.*", a) for a in n.split() for b in q.split() if len(b) > 4):
        return 0.0                                          # « connexion » n'est pas « Déconnexion », ni l'inverse d'un bouton
    from .. import carte_pc
    import difflib
    a, b = carte_pc.variante(q), carte_pc.variante(n)
    if not a[2] or not b[2]:
        return 0.0
    s = carte_pc._score(a, b, difflib.SequenceMatcher(None, "", a[2]))
    return min(s, 0.95) if s >= 0.78 else 0.0


def candidats(dit: str, els: list[Element]) -> list[tuple[float, Element]]:
    """Les éléments qui répondent à ce nom, meilleurs d'abord ; un seul si l'un se détache."""
    q, type_ = _nettoyer(dit)
    notes = []
    for x in els:
        s = ressemblance(q, x.nom)
        if s and type_ in TYPES_DITS:
            s += 0.04 if x.type in TYPES_DITS[type_] else -0.06
        if s:
            notes.append((s + (0.0 if x.visible else -0.08), x))
    notes.sort(key=lambda t: -t[0])
    if not notes or notes[0][0] < 0.76:
        return []
    return [(s, x) for s, x in notes if s >= notes[0][0] - 0.04]


@tool("cliquer",
      "Clique sur un bouton, un lien, un onglet ou un menu de la fenêtre active par son nom affiché, même approché. Si "
      "plusieurs portent ce nom, l'outil affiche des numéros et le dit : demande lequel. Envoyer, payer, supprimer ou "
      "publier demande son accord.",
      {"nom": {"type": "string", "description": "Le nom de l'élément, tel que dit."}}, ["nom"],
      court="Clique sur un bouton, lien, onglet ou menu de la fenêtre active par son nom affiché.")
def cliquer(nom: str) -> str:
    if bureau.ecran is None:
        return "ERREUR : disponible uniquement sous Windows."
    nom = str(nom or "").strip()[:80]
    if not nom:
        return "ERREUR : dis-moi sur quoi cliquer."
    getattr(bureau.ecran, "dpi_fil", lambda: None)()
    _immobile()
    with _verrou:
        _cacher()
        f = bureau.cible()
        if f is None:
            return "ERREUR : aucune fenêtre n'est ouverte."
        try:
            els = relever(f, tout=True)
        except Exception as e:
            return f"ERREUR : je n'arrive pas à lire les boutons de {bureau.nom(f)} ({type(e).__name__}). Dis « grille »."
        if not els:
            return f"ERREUR : {bureau.nom(f)} ne me montre pas ses boutons. Dis « grille » pour cliquer quand même."
        trouves = candidats(nom, els)
        if not trouves:
            return _par_chemin(f, nom) or (f"ERREUR : je ne vois pas « {nom} » dans {bureau.nom(f)}. "
                                           "Dis « montre les numéros ».")
        vus = [t for t in trouves if t[1].visible] or trouves       # ce qu'il voit d'abord
        if len(vus) == 1 or len({x.rect for _, x in vus}) == 1:
            return _agir(f, vus[0][1])
        if not vus[0][1].visible:
            return f"ERREUR : il y en a {len(vus)} de ce nom, hors de vue. Fais défiler jusqu'au bon et redis-le."
        choix = trier([x for _, x in vus], [x.rect for _, x in vus])[:9]
        if len(choix) == 1:
            return _agir(f, choix[0])
        try:
            _numeroter(f, choix)
        except RuntimeError as e:
            return f"ERREUR : il y en a {len(choix)}, et {e}."
        return f"Il y en a {len(choix)}, dis le numéro.\n[détail] " + " ; ".join(f"{i} = {x.nom[:50]}" for i, x in etat.items.items())


def _par_chemin(f, nom: str) -> str:
    """L'élément est dans un menu fermé, mais l'apprenti a déjà vu comment y aller."""
    from .. import cartes_applis
    q, type_ = _nettoyer(nom)
    try:
        if not cartes_applis.chemin_vers(f.titre, q, type_):
            return ""
        if risque(q) and not runtime.confirm(f"Je clique sur « {q} » dans {bureau.nom(f)} ?"):
            return "Action annulée : il a refusé le clic."
        from . import interface
        el, suivi = cartes_applis.trouver_avec_chemin(f.titre, q, type_)
        vrai = interface._label(el)                         # l'élément trouvé peut porter un autre nom que celui dit
        if not risque(q) and risque(vrai) and not runtime.confirm(f"Je clique sur « {vrai[:60]} » dans {bureau.nom(f)} ?"):
            return "Action annulée : il a refusé le clic."
        interface._press(el)
        return f"J'ai cliqué sur « {interface._label(el)[:60]} »" + (f", par {' puis '.join(suivi)}." if suivi else ".")
    except Exception as e:
        print(f"[cliquer] {type(e).__name__}: {e}")
        return ""


@tool("numeros",
      "Affiche un numéro sur chaque élément cliquable de la fenêtre active, puis clique sur celui qu'il dit. Actions : "
      "montrer, cacher, cliquer / double_cliquer / clic_droit (numero), grille (neuf cases pour viser n'importe où : "
      "choisir une case l'agrandit, cliquer sans numéro clique au centre), choisir (numero), retour (grille précédente).",
      {"action": {"type": "string", "enum": ["montrer", "cacher", "cliquer", "double_cliquer", "clic_droit", "choisir",
                                             "grille", "retour"]},
       "numero": {"type": "integer"}}, ["action"],
      court="Numéros sur ce qui se clique : montrer, cacher, puis cliquer, double_cliquer ou clic_droit avec numero ; grille.")
def numeros(action: str, numero: int = 0) -> str:
    e = bureau.ecran
    if e is None:
        return "ERREUR : disponible uniquement sous Windows."
    getattr(e, "dpi_fil", lambda: None)()
    if action != "cacher":
        _immobile()
    with _verrou:
        try:
            return _numeros(str(action or "").strip().lower(), int(numero or 0))
        except RuntimeError as err:
            return f"ERREUR : {err}."


def _numeros(action: str, n: int) -> str:
    if action == "cacher":
        return "C'est caché." if _cacher() else "Rien n'était affiché."
    if action == "montrer":
        _cacher()
        f = bureau.cible()
        if f is None:
            _grille(None)
            return "Aucune fenêtre ouverte : voici une grille, dis un chiffre puis « clique »."
        bureau.viser(f)
        try:
            els = relever(f)
        except Exception as err:
            print(f"[numéros] {type(err).__name__}: {err}")
            els = []
        if not els:
            _grille(f)
            return f"{bureau.nom(f)} ne me montre pas ses boutons : voici une grille, dis un chiffre puis « clique »."
        _numeroter(f, els[:MAX])
        if len(els) > MAX:
            return f"{MAX} numéros, il y a trop d'éléments pour tout montrer.\n[détail] {len(els)} éléments ; fais défiler ou dis « grille »"
        return f"{len(etat.items)} numéros." if len(etat.items) > 1 else "Un seul numéro."
    if action == "grille":
        _cacher()
        _grille(bureau.cible())
        return "Dis un chiffre, puis « clique »."
    mode = actif()
    if not mode:
        return "ERREUR : aucun numéro n'est affiché. Dis « montre les numéros »."
    if action == "retour":
        if mode != "grille" or not etat.pile:
            return "ERREUR : pas de grille précédente."
        _grille(etat.fenetre, etat.pile.pop(), empiler=False)
        return "Grille précédente."
    if action not in ("choisir", *DITS):
        return f"ERREUR : action inconnue « {action} »."
    if n and n not in etat.items:
        return f"ERREUR : il n'y a pas de {n}, ça va de 1 à {len(etat.items)}."
    if mode == "grille":
        if n and action == "choisir":
            _grille(etat.fenetre, etat.items[n])
            return f"{n}."
        if not n and action == "choisir":
            return "ERREUR : dis un chiffre de 1 à 9."
        f, r = etat.fenetre, etat.items[n] if n else etat.region
        return _clic_grille(f, r, action)
    if not n:
        return "ERREUR : dis le numéro."
    f, x = etat.fenetre, etat.items[n]
    _cacher()
    return _agir(f, x, "cliquer" if action == "choisir" else action, f"le {n}")


def _clic_grille(f, r: tuple, action: str) -> str:
    x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    _cacher()
    nom = _nom_au_point(x, y)
    if nom and action != "clic_droit" and risque(nom) and not runtime.confirm(f"Je clique sur « {nom[:60]} » ?"):
        return "Action annulée : il a refusé le clic."
    avant = (bureau.cible(), set(bureau.ecran.popups(f.hwnd)) if f else set())
    souci = _clic(f, x, y, action)
    if souci:
        return f"ERREUR : {souci}"
    return {"cliquer": "Cliqué.", "double_cliquer": "Double-clic fait.", "clic_droit": "Clic droit fait."}[action] + (
        _suite(f, avant) if f else "")


def _nom_au_point(x: int, y: int) -> str:
    try:
        from .. import cartes_applis
        return (cartes_applis._ui_fil().au_point(x, y) or {}).get("nom", "")
    except Exception:
        return ""
