"""Les gestes de la souris et du clavier, à la voix (0.45) : fenêtre active, défilement, onglets, touches.

Un seul outil, `geste(action, valeur)`, sur la fenêtre où JB travaille (jamais celles de Jarvis). La première ligne
rendue est faite pour être dite ; elle ne dit « fait » que de ce qui a été relu (place de la fenêtre, titre de
l'onglet, presse-papiers…). Le reste est annoncé comme envoyé, avec le détail pour le modèle.
"""
from __future__ import annotations

import re
import threading
import time

from .. import bureau
from .registry import runtime, tool

A_ONGLETS = bureau.NAVIGATEURS | {"explorer", "notepad", "code", "cursor", "windowsterminal", "notepad++", "sublime_text",
                                  "acrobat", "foxitpdfreader", "sumatrapdf"}
A_PAGES = bureau.NAVIGATEURS | {"explorer", "code", "cursor"}
PLEIN_F11 = bureau.NAVIGATEURS | {"explorer", "code", "cursor", "windowsterminal", "notepad++", "sublime_text"}
VIDEOS = re.compile(r"youtube|netflix|twitch|dailymotion|vimeo|prime video|disney|arte|france ?tv|tf1|m6|molotov|mycanal", re.I)
MESSAGERIES = {"whatsapp", "discord", "slack", "teams", "ms-teams", "telegram", "signal", "messenger", "outlook", "olk"}
MESSAGERIES_WEB = re.compile(r"whatsapp|messenger|gmail|discord|slack|telegram|outlook|teams|instagram", re.I)
CRAN = 120                      # un cran de molette
QUANTITE = {"": 6, "peu": 2, "beaucoup": 20}
CONTINU = {"delta": 40, "pause": 0.25, "max": 90.0}            # défilement continu : vitesse de lecture, 90 s au plus

FENETRE = {"gauche": "à gauche", "droite": "à droite", "agrandir": "", "reduire": "", "restaurer": "", "fermer_fenetre": "",
           "autre_ecran": "", "plein_ecran": "", "quitter_plein_ecran": ""}
TOUCHES = {"entree": ("entree", "Entrée."), "echap": ("echap", "Échap."), "tabulation": ("tab", "Tabulation."),
           "tabulation_arriere": ("maj+tab", "Tabulation arrière."), "espace": ("espace", "Espace."),
           "effacer": ("retour", "Effacé d'un cran."), "effacer_mot": ("ctrl+retour", "Mot effacé."),
           "supprimer": ("suppr", "Touche Supprimer."), "fleche_haut": ("haut", "Flèche haut."),
           "fleche_bas": ("bas", "Flèche bas."), "fleche_gauche": ("gauche", "Flèche gauche."),
           "fleche_droite": ("droite", "Flèche droite."), "tout_selectionner": ("ctrl+a", "Tout est sélectionné."),
           "annuler": ("ctrl+z", "J'annule."), "retablir": ("ctrl+y", "Je rétablis."),
           "actualiser": ("f5", "J'actualise."), "zoom_plus": ("ctrl+plus", "Je zoome."),
           "zoom_moins": ("ctrl+moins", "Je dézoome."), "zoom_normal": ("ctrl+0", "Zoom normal.")}
REPETABLES = {"descendre", "monter", "zoom_plus", "zoom_moins", "onglet_suivant", "onglet_precedent", "page_precedente",
              "page_suivante", "tabulation", "tabulation_arriere", "effacer", "effacer_mot", "fleche_haut", "fleche_bas",
              "fleche_gauche", "fleche_droite", "annuler", "retablir", "fenetre_suivante", "coller", "espace"}
SYNONYMES = {"fermer": "fermer_fenetre", "maximiser": "agrandir", "minimiser": "reduire", "tout_reduire": "bureau",
             "afficher_bureau": "bureau", "descendre_un_peu": "descendre", "bas": "descendre", "haut": "monter",
             "remonter": "monter", "nouvel_onglet": "onglet_nouveau", "fermer_onglet": "onglet_fermer",
             "enter": "entree", "valider": "entree", "escape": "echap", "tab": "tabulation", "retour": "page_precedente",
             "selectionner_tout": "tout_selectionner", "rafraichir": "actualiser", "suppr": "supprimer",
             "basculer": "fenetre_suivante", "arreter": "stop", "chercher": "rechercher", "zoomer": "zoom_plus",
             "dezoomer": "zoom_moins", "deplacer_ecran": "autre_ecran", "sauvegarder": "enregistrer"}
ACTIONS = ["gauche", "droite", "agrandir", "reduire", "restaurer", "plein_ecran", "quitter_plein_ecran", "autre_ecran",
           "fermer_fenetre", "fenetre_suivante", "aller_a", "cote_a_cote", "bureau", "remettre_fenetres", "bureau_suivant",
           "bureau_precedent", "bureau_nouveau", "bureau_fermer", "descendre", "monter", "debut", "fin", "defiler", "stop",
           "onglet_nouveau", "onglet_fermer", "onglet_suivant", "onglet_precedent", "onglet_rouvrir", "onglet_numero",
           "page_precedente", "page_suivante", "actualiser", "zoom_plus", "zoom_moins", "zoom_normal", "entree", "echap",
           "tabulation", "tabulation_arriere", "espace", "effacer", "effacer_mot", "supprimer", "fleche_haut", "fleche_bas",
           "fleche_gauche", "fleche_droite", "copier", "couper", "coller", "tout_selectionner", "annuler", "retablir",
           "enregistrer", "imprimer", "rechercher"]

dernier: dict = {"action": "", "valeur": "", "t": 0.0, "demande": 0}       # pour « encore » et « annule ça »
_reduites: list = []                                            # fenêtres rangées par « affiche le bureau »


class Refus(Exception):
    """Ce qui empêche le geste, en une phrase à dire."""


# --------------------------------------------------------------------------- défilement continu
class _Defilement:
    def __init__(self) -> None:
        self.fil: threading.Thread | None = None
        self.arret = threading.Event()
        self.vitesse = 1.0
        self.sens = -1
        self.verrou = threading.RLock()

    def actif(self) -> bool:
        return self.fil is not None and self.fil.is_alive() and not self.arret.is_set()

    def lancer(self, f, sens: int) -> None:
        with self.verrou:
            self.stop()
            self.arret, self.sens, self.vitesse = threading.Event(), sens, 1.0
            self.fil = threading.Thread(target=self._boucle, args=(f, self.arret), daemon=True)
            self.fil.start()

    def stop(self) -> bool:
        with self.verrou:
            etait = self.actif()
            self.arret.set()
            if self.fil is not None and self.fil is not threading.current_thread():
                self.fil.join(1.0)
            return etait

    def _boucle(self, f, arret: threading.Event) -> None:
        e = bureau.ecran
        getattr(e, "dpi_fil", lambda: None)()
        fin = time.monotonic() + CONTINU["max"]
        avant = _pointer(f)
        pose = e.pointeur()
        try:
            while time.monotonic() < fin and not arret.wait(CONTINU["pause"] / self.vitesse):
                devant = e.avant()
                if not e.existe(f.hwnd) or (devant and devant.hwnd != f.hwnd and not bureau.est_jarvis(devant)):
                    break                                       # il est passé à autre chose
                if not _dedans(e.pointeur(), e.rect(f.hwnd)):
                    break                                       # la souris a bougé : quelqu'un a repris la main
                e.molette(self.sens * CONTINU["delta"])
        finally:
            arret.set()
            if avant and _pres(e.pointeur(), pose):             # sinon JB a repris sa souris : on n'y touche plus
                e.pointeur(avant)


defilement = _Defilement()


def _dedans(p, r) -> bool:
    return r[0] <= p[0] < r[2] and r[1] <= p[1] < r[3]


def _pres(p, q) -> bool:
    return abs(p[0] - q[0]) <= 4 and abs(p[1] - q[1]) <= 4


def _pointer(f):
    """La molette agit sous le pointeur : on l'amène au milieu de la fenêtre s'il n'y est pas. Renvoie où il était."""
    e = bureau.ecran
    r, p = e.rect(f.hwnd), e.pointeur()
    if _dedans(p, r) and e.fenetre_au_point(*p) == f.hwnd:
        return None
    e.pointeur(((r[0] + r[2]) // 2, (r[1] + r[3]) // 2))
    return p


# --------------------------------------------------------------------------- outils communs
def _fenetre(valeur: str = "", touche: bool = False):
    f = bureau.chercher(valeur) if valeur else bureau.cible(touche)
    if f is None:
        raise Refus(f"« {valeur} » n'est pas ouvert." if valeur else "aucune fenêtre n'est ouverte.")
    return f


def _devant(f) -> None:
    if f.classe in bureau.SHELL:                                # menu Démarrer déjà devant
        return
    souci = bureau.viser(f)
    if souci:
        raise Refus(souci)


def _taper(f, combo: str, fois: int = 1) -> None:
    _devant(f)
    if not bureau.ecran.appuyer(combo, fois):
        raise Refus(f"Windows a bloqué la touche dans {bureau.nom(f)}.")


def _titre(hwnd: int) -> str:
    return bureau.ecran.info(hwnd).titre


def _nombre(valeur: str, defaut: int = 1) -> int:
    from ..direct import number
    v = bureau.fold(valeur)
    n = number(re.sub(r"\s*(?:fois|pages?|crans?)$", "", v)) if v else None
    return defaut if n is None else max(1, min(n, 50))


def _changement(avant, delai: float = 0.8) -> bool:
    """Le titre de la fenêtre a-t-il changé (nouvel onglet, autre page) ?"""
    return bureau.attendre(lambda: not bureau.ecran.existe(avant.hwnd) or _titre(avant.hwnd) != avant.titre, delai)


# --------------------------------------------------------------------------- fenêtres
def _ancrer(cote: str, f) -> str:
    e = bureau.ecran
    g, t, d, b = e.moniteur_de(f.hwnd)["utile"]
    milieu = (g + d) // 2
    voulu = (g, t, milieu, b) if cote == "gauche" else (milieu, t, d, b)
    _normale(f)
    depart = e.rect(f.hwnd)
    en_place = lambda: all(abs(e.rect(f.hwnd)[i] - voulu[i]) <= 8 for i in (0, 2))
    e.placer(f.hwnd, voulu)
    bureau.attendre(en_place, 0.4)
    r = e.rect(f.hwnd)
    if not en_place() and (r == depart or (abs(r[0] - voulu[0]) > 40 and abs(r[2] - voulu[2]) > 40)):
        raise Refus(f"{bureau.nom(f)} n'a pas voulu se déplacer.")
    if cote == "droite" and r[2] - d > 8:                       # largeur minimale : calé au bord droit, pas hors de l'écran
        e.placer(f.hwnd, (max(g, d - (r[2] - r[0])), t, d, b))
        r = e.rect(f.hwnd)
    e.activer(f.hwnd)
    serre = abs((r[2] - r[0]) - (voulu[2] - voulu[0])) > 40
    return f"{_maj(bureau.nom(f))} est à {cote}" + (", mais il refuse d'être aussi étroit." if serre else ".")


def _normale(f) -> None:
    """Ni réduite ni agrandie (une fenêtre réduite revient parfois agrandie : deux passages)."""
    e = bureau.ecran
    for _ in range(2):
        avant = e.etat(f.hwnd)
        if avant == "normale":
            return
        e.montrer(f.hwnd, "restaurer")
        bureau.attendre(lambda: e.etat(f.hwnd) != avant)


def _maj(s: str) -> str:
    return s[:1].upper() + s[1:]


def _etat(f, comment: str, voulu: str | tuple, dit: str) -> str:
    e = bureau.ecran
    voulus = (voulu,) if isinstance(voulu, str) else voulu
    e.montrer(f.hwnd, comment)
    if not bureau.attendre(lambda: e.etat(f.hwnd) in voulus):
        raise Refus(f"{bureau.nom(f)} n'a pas bougé" + (" (lancé en administrateur)." if e.protegee(f.pid) else "."))
    if comment != "reduire":
        e.activer(f.hwnd)
    return dit


def _autre_ecran(f) -> str:
    e = bureau.ecran
    ecrans = e.moniteurs()
    if len(ecrans) < 2:
        raise Refus("il n'y a qu'un seul écran.")
    ici = e.moniteur_de(f.hwnd)
    i = next((k for k, m in enumerate(ecrans) if m["id"] == ici["id"]), 0)
    la = ecrans[(i + 1) % len(ecrans)]
    etat = e.etat(f.hwnd)
    _normale(f)
    a, b, r = ici["utile"], la["utile"], e.rect(f.hwnd)
    l, h = min(r[2] - r[0], b[2] - b[0]), min(r[3] - r[1], b[3] - b[1])
    x = b[0] + max(0, min(int((r[0] - a[0]) / max(1, a[2] - a[0]) * (b[2] - b[0])), b[2] - b[0] - l))
    y = b[1] + max(0, min(int((r[1] - a[1]) / max(1, a[3] - a[1]) * (b[3] - b[1])), b[3] - b[1] - h))
    e.placer(f.hwnd, (x, y, x + l, y + h))
    if etat == "agrandie":
        e.montrer(f.hwnd, "agrandir")
        bureau.attendre(lambda: e.etat(f.hwnd) == "agrandie")
    if not bureau.attendre(lambda: e.moniteur_de(f.hwnd)["id"] == la["id"]):
        raise Refus(f"{bureau.nom(f)} n'a pas voulu changer d'écran.")
    e.activer(f.hwnd)
    return f"{_maj(bureau.nom(f))} est sur l'autre écran."


def _couvre(f) -> bool:
    e = bureau.ecran
    r, m = e.rect(f.hwnd), e.moniteur_de(f.hwnd)["ecran"]
    if e.etat(f.hwnd) == "agrandie" and getattr(e, "encadree", lambda h: False)(f.hwnd):
        return False                                            # agrandie sur un écran sans barre des tâches
    return r[0] <= m[0] + 2 and r[1] <= m[1] + 2 and r[2] >= m[2] - 2 and r[3] >= m[3] - 2


def _plein_ecran(f, quitter: bool = False) -> str:
    e = bureau.ecran
    if _couvre(f) != quitter:
        return "C'est déjà en plein écran." if not quitter else "Ce n'est pas en plein écran."
    video = f.exe == "vlc" or (f.exe in bureau.NAVIGATEURS and VIDEOS.search(f.titre))
    essais = ["echap", "f11", "f"] if quitter else ["f"] if video else ["f11"] if f.exe in PLEIN_F11 else []
    if quitter and not video:
        essais = essais[:2] if f.exe in PLEIN_F11 else essais[:1]
    for touche in essais:
        _taper(f, touche)
        if bureau.attendre(lambda: _couvre(f) != quitter, 1.2):
            return "Fini le plein écran." if quitter else "Plein écran."
    if quitter:
        raise Refus(f"{bureau.nom(f)} reste en plein écran.")
    if video and f.exe in bureau.NAVIGATEURS:
        raise Refus("la vidéo n'a pas pris le plein écran. Lance-la d'abord, ou dis « montre les numéros ».")
    return _etat(f, "agrandir", "agrandie", f"{_maj(bureau.nom(f))} n'a pas de plein écran, je l'ai agrandi.")


def _bureau() -> str:
    e = bureau.ecran
    fens = [f for f in bureau.ouvertes() if not f.reduite]
    if not fens:
        return "Le bureau est déjà affiché."
    for f in fens:
        e.montrer(f.hwnd, "reduire")
    bureau.attendre(lambda: all(e.etat(f.hwnd) == "reduite" for f in fens), 1.5)
    reste = [f for f in fens if e.etat(f.hwnd) != "reduite"]
    _reduites[:] = [f.hwnd for f in fens if f not in reste]
    if reste:
        return f"Tout est réduit, sauf {', '.join(bureau.nom(f) for f in reste[:3])}."
    return "Voilà le bureau."


def _remettre() -> str:
    e = bureau.ecran
    la = [h for h in _reduites if e.existe(h) and e.etat(h) == "reduite"]
    if not la:
        raise Refus("je n'ai rien réduit.")
    for h in reversed(la):                                      # celle du dessus en dernier
        e.montrer(h, "restaurer")
    bureau.attendre(lambda: all(e.etat(h) != "reduite" for h in la), 1.5)
    _reduites.clear()
    time.sleep(0.1)                                             # chacune passe devant en revenant : celle du dessus ensuite
    e.activer(la[0])
    return "Tes fenêtres sont revenues."


def _bureau_virtuel(action: str) -> str:
    e = bureau.ecran
    avant = e.bureau_virtuel()
    combo = {"bureau_suivant": "win+ctrl+droite", "bureau_precedent": "win+ctrl+gauche", "bureau_nouveau": "win+ctrl+d",
             "bureau_fermer": "win+ctrl+f4"}[action]
    if avant and action == "bureau_suivant" and avant[0] >= avant[1]:
        raise Refus("c'est déjà le dernier bureau. Dis « nouveau bureau » pour en ouvrir un.")
    if avant and action == "bureau_precedent" and avant[0] <= 1:
        raise Refus("c'est déjà le premier bureau.")
    if avant and action == "bureau_fermer" and avant[1] <= 1:
        raise Refus("il n'y a qu'un bureau.")
    if not e.appuyer(combo):
        raise Refus("Windows a bloqué le changement de bureau.")
    if avant is None:
        return "Changement de bureau demandé.\n[détail] Windows ne permet pas de le vérifier."
    if not bureau.attendre(lambda: e.bureau_virtuel() not in (avant, None), 1.5):
        raise Refus("le bureau n'a pas changé.")
    n, total = e.bureau_virtuel()
    return f"Bureau {n} sur {total}."


def _aller(valeur: str) -> str:
    if not valeur:
        raise Refus("dis-moi quelle fenêtre.")
    f = _fenetre(valeur)
    _devant(f)
    return f"{_maj(bureau.nom(f))}.\n[détail] fenêtre devant : « {f.titre[:80]} »"


def _suivante() -> str:
    ici = bureau.cible()
    autres = [f for f in bureau.ouvertes() if ici is None or f.hwnd != ici.hwnd]
    if not autres:
        raise Refus("il n'y a pas d'autre fenêtre.")
    f = next((w for w in autres if not w.reduite), autres[0])
    _devant(f)
    return f"{_maj(bureau.nom(f))}.\n[détail] fenêtre devant : « {f.titre[:80]} »"


def _cote_a_cote(valeur: str) -> str:
    noms = [n.strip() for n in re.split(r"\s*\|\s*|\s*,\s*|\s+et\s+", valeur) if n.strip()]
    if len(noms) == 2:
        a, b = _fenetre(noms[0]), _fenetre(noms[1])
    else:
        fens = [f for f in bureau.ouvertes() if not f.reduite][:2]
        if len(fens) < 2:
            raise Refus("il faut deux fenêtres ouvertes.")
        a, b = fens
    if a.hwnd == b.hwnd:
        raise Refus("c'est la même fenêtre.")
    ecran = bureau.ecran.moniteur_de(a.hwnd)
    if bureau.ecran.moniteur_de(b.hwnd)["id"] != ecran["id"]:
        _autre_ecran(b)
    _ancrer("droite", b)
    _ancrer("gauche", a)
    return f"{_maj(bureau.nom(a))} à gauche, {bureau.nom(b)} à droite."


# --------------------------------------------------------------------------- défiler, onglets, pages
def _defiler(action: str, valeur: str) -> str:
    e = bureau.ecran
    v = bureau.fold(valeur)
    f = _fenetre()
    _devant(f)
    if action in ("debut", "fin"):
        _taper(f, "ctrl+debut" if action == "debut" else "ctrl+fin")
        return "Tout en haut." if action == "debut" else "Tout en bas."
    crans = QUANTITE["peu" if "peu" in v else "beaucoup" if "beaucoup" in v else ""]
    if re.search(r"\d", v):
        crans = min(120, _nombre(v) * 8)                        # « descends de 3 pages »
    avant = _pointer(f)
    sens = -1 if action == "descendre" else 1
    ok = True
    for _ in range(crans):
        ok = e.molette(sens * CRAN) and ok
        time.sleep(0.012)
    if avant:
        time.sleep(0.08)
        e.pointeur(avant)
    if not ok:
        raise Refus("Windows a bloqué la molette.")
    return ("Je descends." if sens < 0 else "Je remonte.") + f"\n[détail] {crans} crans de molette dans « {f.titre[:60]} »"


def _defiler_continu(valeur: str) -> str:
    v = bureau.fold(valeur)
    if "vite" in v and defilement.actif():
        defilement.vitesse = max(0.3, min(6.0, defilement.vitesse * (0.55 if "moins" in v else 1.8)))
        return "Moins vite." if "moins" in v else "Plus vite."
    f = _fenetre()
    _devant(f)
    sens = 1 if "haut" in v or "mont" in v else -1
    defilement.lancer(f, sens)
    return ("Je remonte" if sens > 0 else "Je descends") + ", dis stop."


def _onglet(action: str, valeur: str) -> str:
    e = bureau.ecran
    f = _fenetre()
    if f.exe not in A_ONGLETS:
        raise Refus(f"{bureau.nom(f)} n'a pas d'onglets que je connais.")
    terminal, code = f.exe == "windowsterminal", f.exe in ("code", "cursor")
    if action == "onglet_numero":
        n = 9 if "dernier" in bureau.fold(valeur) else _nombre(valeur, 0)
        if n < 1 or (n > 8 and "dernier" not in bureau.fold(valeur)):
            raise Refus("je sais aller aux onglets 1 à 8, ou au dernier.")
        combo = ("ctrl+alt+" if terminal else "alt+" if code or f.exe == "sublime_text" else "ctrl+") + str(n)
    else:
        combo = {"onglet_nouveau": "ctrl+maj+t" if terminal else "ctrl+n" if code or f.exe == "notepad++" else "ctrl+t",
                 "onglet_fermer": "ctrl+maj+w" if terminal else "ctrl+w", "onglet_suivant": "ctrl+tab",
                 "onglet_precedent": "ctrl+maj+tab", "onglet_rouvrir": "ctrl+maj+t"}[action]
    if action == "onglet_rouvrir" and (terminal or f.exe == "notepad"):
        raise Refus(f"{bureau.nom(f)} ne sait pas rouvrir un onglet fermé.")
    _taper(f, combo)
    change = _changement(f)
    la = e.info(f.hwnd) if e.existe(f.hwnd) else None
    if action == "onglet_fermer":
        if la and (e.bloquee(f.hwnd) or e.popups(f.hwnd)):
            return "Il te pose une question avant de fermer l'onglet, sans doute pour enregistrer."
        return "Onglet fermé." if change else "Fermeture demandée, mais je ne vois pas de changement."
    if not change:
        return "Onglet demandé, mais je ne vois pas de changement."
    nouveau = bureau.titre_court(la) if la else ""
    return {"onglet_nouveau": "Nouvel onglet.", "onglet_rouvrir": f"Onglet rouvert : {nouveau}."}.get(action, f"{nouveau}.")


def _page(action: str) -> str:
    f = _fenetre()
    if f.exe not in A_PAGES:
        raise Refus(f"{bureau.nom(f)} n'a pas de page précédente.")
    _taper(f, "alt+gauche" if action == "page_precedente" else "alt+droite")
    dit = "Page précédente." if action == "page_precedente" else "Page suivante."
    return dit if _changement(f, 1.5) else dit[:-1] + " demandée, mais le titre n'a pas changé."


# --------------------------------------------------------------------------- clavier
def _copier(action: str) -> str:
    e = bureau.ecran
    f = _fenetre()
    _devant(f)
    avant = e.presse_papiers()[0]
    terminal = f.exe in bureau.TERMINAUX                        # Ctrl+C y arrêterait le programme en cours
    if terminal and action == "couper":
        raise Refus("on ne peut pas couper dans un terminal, dis « copie ».")
    _taper(f, "ctrl+inser" if terminal else "ctrl+c" if action == "copier" else "ctrl+x")
    if not bureau.attendre(lambda: e.presse_papiers()[0] != avant, 0.8):
        raise Refus("rien n'est sélectionné, je n'ai rien copié." if action == "copier" else
                    "rien n'est sélectionné, je n'ai rien coupé.")
    return "Copié." if action == "copier" else "Coupé."


def _coller() -> str:
    if not bureau.ecran.presse_papiers()[1]:
        raise Refus("le presse-papiers est vide.")
    f = _fenetre(touche=True)
    _taper(f, "maj+inser" if f.exe in bureau.TERMINAUX else "ctrl+v")
    return f"Collé dans {bureau.nom(f)}.\n[détail] collage envoyé, résultat non relu."


def _enregistrer() -> str:
    e = bureau.ecran
    f = _fenetre()
    avant = set(e.popups(f.hwnd))
    marque = lambda t: bool(re.match(r"\s*[*●]", t)) or t.rstrip().endswith("*")
    a_faire = marque(f.titre)
    _taper(f, "ctrl+s")
    boite = lambda: bool(set(e.popups(f.hwnd)) - avant) or e.bloquee(f.hwnd)
    bureau.attendre(lambda: boite() or (a_faire and not marque(_titre(f.hwnd))), 1.0)
    if boite():
        return "Il demande où enregistrer : dis « tape » suivi du nom, puis « appuie sur entrée »."
    if a_faire and not marque(_titre(f.hwnd)):
        return "Enregistré."
    return f"Enregistrement demandé dans {bureau.nom(f)}.\n[détail] Ctrl+S envoyé, résultat non relu."


def _imprimer() -> str:
    e = bureau.ecran
    f = _fenetre()
    avant = set(e.popups(f.hwnd))
    _taper(f, "ctrl+p")
    if bureau.attendre(lambda: set(e.popups(f.hwnd)) - avant or e.bloquee(f.hwnd), 1.5):
        return "La fenêtre d'impression est ouverte. Dis « appuie sur entrée » pour imprimer."
    return "Impression demandée : regarde le réglage, puis dis « appuie sur entrée »."


def _rechercher(valeur: str) -> str:
    if not valeur.strip():
        raise Refus("dis-moi le mot à chercher.")
    f = _fenetre()
    if f.exe in bureau.TERMINAUX - {"windowsterminal"}:         # sans barre de recherche, le texte partirait dans l'invite
        raise Refus(f"je ne sais pas chercher dans {bureau.nom(f)}.")
    _taper(f, "ctrl+maj+f" if f.exe == "windowsterminal" else "ctrl+e" if f.exe in ("outlook", "olk") else "ctrl+f")    # dans Outlook, Ctrl+F transfère le mail
    time.sleep(0.3)
    if not bureau.ecran.ecrire(valeur.strip()):
        raise Refus("Windows a bloqué la frappe.")
    time.sleep(0.05)
    if f.exe not in MESSAGERIES - {"outlook", "olk"}:           # là, la recherche part toute seule et Entrée peut envoyer
        bureau.ecran.appuyer("entree")
    return f"Je cherche « {valeur.strip()[:40]} » dans {bureau.nom(f)}."


def _touche(action: str, valeur: str) -> str:
    combo, dit = TOUCHES[action]
    f = _fenetre(touche=True)
    if action == "actualiser" and f.exe not in A_PAGES:
        raise Refus(f"je n'actualise que les pages web et l'Explorateur, pas {bureau.nom(f)}.")
    fois = _nombre(valeur)
    _taper(f, combo, fois)
    return (dit if fois == 1 else f"{dit[:-1]}, {fois} fois.") + f"\n[détail] envoyé à « {f.titre[:60]} »"


# --------------------------------------------------------------------------- l'outil
def _question(a: dict) -> str:
    """Accord demandé seulement si la touche peut jeter des fichiers ou envoyer un message sans qu'il l'ait dit."""
    if bureau.ecran is None:
        return ""
    action = _canon(a.get("action"))
    f = bureau.cible(touche=True)
    if f is None:
        return ""
    if action == "supprimer" and not bureau.ecran.dans_un_texte():
        return f"J'appuie sur Supprimer dans {bureau.nom(f)} ?"
    return question_envoi(f) if action == "entree" else ""


def question_envoi(f) -> str:
    """Entrée dans une messagerie envoie, dans un terminal (ou la boîte « Exécuter ») lance une commande : accord demandé,
    sauf s'il vient de dire lui-même d'appuyer ou d'envoyer."""
    from ..accords import dite
    dit = bureau.fold(dite())
    if f.exe in bureau.TERMINAUX or (f.classe == "#32770" and re.match(r"(?:executer|run)\b", bureau.fold(f.titre))):
        return "" if re.search(r"\b(?:entree|valide[rs]?|execute[rs]?|lance[rs]? (?:la|cette) commande)\b", dit) else \
            f"J'appuie sur Entrée dans {bureau.nom(f)} ? Ça lance la commande."
    if not (f.exe in MESSAGERIES or (f.exe in bureau.NAVIGATEURS and MESSAGERIES_WEB.search(f.titre))):
        return ""
    if re.search(r"\b(?:entree|valide[rs]?|envoie[rs]?|envoyer)\b", dit) and not re.search(
            r"\b(?:n'?|ne l'|ne )envoie|\b(?:sans|pas|avant (?:de|d')) ?(?:l'|les? )?(?:envoyer|envoie|valide)", dit):
        return ""
    return f"J'appuie sur Entrée dans {bureau.nom(f)} ? Ça peut envoyer le message."


def question_touches(combo: str) -> str:
    """Le même accord pour un raccourci choisi par le modèle : Entrée dans une messagerie, Suppr sur des fichiers."""
    try:
        codes = bureau.touches(combo)
    except ValueError:
        return ""
    f = bureau.cible(touche=True) if bureau.ecran is not None else None
    if f is None or not codes:
        return ""
    if codes[-1] == bureau.VK["entree"]:
        return question_envoi(f)
    if codes[-1] == bureau.VK["suppr"] and not bureau.ecran.dans_un_texte():
        return f"J'appuie sur {combo} dans {bureau.nom(f)} ?"
    return ""


def _canon(action) -> str:
    a = re.sub(r"[^a-z]+", "_", bureau.fold(action)).strip("_")
    return SYNONYMES.get(a, a)


@tool("geste",
      "Remplace la souris et le clavier sur la fenêtre où il travaille : place ou ferme la fenêtre, défile, change d'onglet "
      "ou de page, touches et raccourcis. valeur (facultatif) : nom d'une autre fenêtre (gauche, droite, agrandir, reduire, "
      "fermer_fenetre, aller_a), « A | B » (cote_a_cote), peu / beaucoup (descendre, monter), bas / haut (defiler = en "
      "continu jusqu'à stop), numéro (onglet_numero), nombre de fois (touches), texte (rechercher). Répète ce que l'outil "
      "répond : il dit ce qui s'est vraiment passé.",
      {"action": {"type": "string", "enum": ACTIONS}, "valeur": {"type": "string"}}, ["action"],
      confirm=_question, always=True,
      court="Fenêtre active : placer, fermer, défiler, onglets, zoom, touches, copier/coller. valeur : autre fenêtre, texte, "
            "nombre.")
def geste(action: str, valeur: str = "") -> str:
    e = bureau.ecran
    if e is None:
        return "ERREUR : disponible uniquement sous Windows."
    a, valeur = _canon(action), str(valeur or "").strip()
    if a not in ACTIONS:
        return f"ERREUR : geste inconnu « {action} ». Gestes : {', '.join(ACTIONS)}."
    getattr(e, "dpi_fil", lambda: None)()
    if a == "stop":
        return "J'arrête." if defilement.stop() else "Rien ne défilait."
    if not (a == "defiler" and "vite" in bureau.fold(valeur)):
        defilement.stop()                                       # tout autre geste met fin au défilement continu
    from . import numeros
    if numeros.actif():
        numeros.effacer()                                       # la fenêtre va bouger : « 5 » ne viserait plus ce qu'il voit
    try:
        dit = _faire(a, valeur)
    except Refus as r:
        return f"ERREUR : {r}"
    dernier.update(action=a, valeur=valeur, t=time.time(), demande=runtime.demande)
    return dit


def _faire(a: str, valeur: str) -> str:
    if a in FENETRE:
        f = _fenetre(valeur)
        if a in ("gauche", "droite"):
            return _ancrer(a, f)
        if a == "agrandir":
            return _etat(f, "agrandir", "agrandie", f"{_maj(bureau.nom(f))} prend tout l'écran.")
        if a == "reduire":
            return _etat(f, "reduire", "reduite", f"{_maj(bureau.nom(f))} est réduit.")
        if a == "restaurer":
            if bureau.ecran.etat(f.hwnd) != "reduite":
                return _etat(f, "restaurer", "normale", "Taille normale.")
            return _etat(f, "restaurer", ("normale", "agrandie"), f"{_maj(bureau.nom(f))} est revenu.")      # agrandie avant : elle le redevient
        if a == "autre_ecran":
            return _autre_ecran(f)
        if a in ("plein_ecran", "quitter_plein_ecran"):
            return _plein_ecran(f, a != "plein_ecran")
        fin = bureau.fermer_propre(f)
        if fin == "fermee":
            return f"{_maj(bureau.nom(f))} est fermé.\n[détail] fenêtre « {f.titre[:80]} »"
        from . import system
        system._refus.update(nom=f.exe or bureau.nom(f), t=time.time())
        raise Refus(f"{bureau.nom(f)} n'est pas encore fermé : " + (
            "il te pose une question, sans doute pour enregistrer." if fin == "question" else
            "il attend peut-être une réponse, regarde sa fenêtre."))
    if a in TOUCHES:
        return _touche(a, valeur)
    if a.startswith("onglet_"):
        return _onglet(a, valeur)
    if a.startswith("bureau_"):
        return _bureau_virtuel(a)
    if a.startswith("page_"):
        return _page(a)
    return {"descendre": lambda: _defiler(a, valeur), "monter": lambda: _defiler(a, valeur),
            "debut": lambda: _defiler(a, ""), "fin": lambda: _defiler(a, ""), "defiler": lambda: _defiler_continu(valeur),
            "bureau": _bureau, "remettre_fenetres": _remettre, "fenetre_suivante": _suivante,
            "aller_a": lambda: _aller(valeur), "cote_a_cote": lambda: _cote_a_cote(valeur),
            "copier": lambda: _copier(a), "couper": lambda: _copier(a), "coller": _coller, "enregistrer": _enregistrer,
            "imprimer": _imprimer, "rechercher": lambda: _rechercher(valeur)}[a]()
