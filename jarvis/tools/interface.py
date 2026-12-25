"""Pilotage d'un logiciel par les NOMS de ses boutons, champs et listes, grâce à l'accessibilité de Windows
(UI Automation). Peu importe où est la fenêtre, sa taille, ou qu'elle soit réduite : on ne clique pas à une
position, on agit sur « le bouton Nouveau projet ». C'est aussi ce qui fournit la carte d'un logiciel."""
from __future__ import annotations

import sys
import time

from .. import bureau
from .files import _norm
from .registry import runtime, tool

KINDS = {"Button": "bouton", "SplitButton": "bouton", "Edit": "champ", "Document": "zone de texte",
         "ComboBox": "liste", "CheckBox": "case", "RadioButton": "option", "MenuItem": "menu",
         "TabItem": "onglet", "ListItem": "élément", "TreeItem": "élément", "Hyperlink": "lien",
         "Slider": "curseur", "Spinner": "compteur"}
UNNAMED_OK = {"Edit", "ComboBox", "Document"}


SHELL = ("shell_traywnd", "shell_secondarytraywnd", "progman", "workerw", "tooltips_class32",
         "taskswitcherwnd", "multitaskingviewframe", "windows.ui.core.corewindow", "notifyiconoverflowwindow",
         "xamlexplorerhostislandwindow", "topleveltransparentwindow")


def _candidates(title: str) -> list:
    """Fenêtres dont le titre correspond, les vraies fenêtres de logiciels d'abord : la barre des tâches et
    les infobulles peuvent porter le même texte et ne doivent jamais être prises à leur place.
    Titre vide : la fenêtre active et ses menus ouverts."""
    from pywinauto import Desktop
    if not str(title or "").strip():
        f = bureau.cible()
        if f is None:
            raise LookupError("aucune fenêtre n'est ouverte")
        return [Desktop(backend="uia").window(handle=h).wrapper_object()
                for h in [f.hwnd, *bureau.ecran.popups(f.hwnd)]]
    wanted = _norm(title)
    scored = []
    for w in Desktop(backend="uia").windows():
        text = (w.window_text() or "").strip()
        if not text or wanted not in _norm(text):
            continue
        try:
            cls = (w.element_info.class_name or "").lower()
        except Exception:
            cls = ""
        shell = cls in SHELL or cls.startswith("tooltips")
        scored.append((shell, _norm(text) != wanted, len(text), w))
    if not scored:
        names = ", ".join(sorted({(w.window_text() or "").strip() for w in Desktop(backend="uia").windows()
                                  if (w.window_text() or "").strip()})[:15])
        raise LookupError(f"aucune fenêtre contenant « {title} ». Fenêtres ouvertes : {names}")
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored]


def _prepare(w):
    try:
        if w.is_minimized():
            w.restore()
            time.sleep(0.4)
        w.set_focus()
    except Exception:
        pass
    return w


def _window(title: str):
    return _prepare(_candidates(title)[0])


def _describe(w) -> str:
    try:
        return f"« {w.window_text()} » (type {w.element_info.class_name})"
    except Exception:
        return "(fenêtre inconnue)"


def _find_anywhere(title: str, name: str, kind: str = ""):
    """Cherche l'élément dans chaque fenêtre candidate, la meilleure d'abord."""
    last = None
    for w in _candidates(title):
        try:
            return _find(_prepare(w), name, kind)
        except LookupError as err:
            last = err
    raise last


def _label(e) -> str:
    info = e.element_info
    return (info.name or "").strip() or (getattr(info, "automation_id", "") or "").strip()


def _elements(w) -> list:
    out = []
    for e in w.descendants():
        kind = e.element_info.control_type
        if kind in KINDS and (_label(e) or kind in UNNAMED_OK):
            out.append(e)
    return out


def _find(w, name: str, kind: str = ""):
    wanted = _norm(name)
    want_kind = _norm(kind)
    scored = []
    for e in _elements(w):
        label = _norm(_label(e))
        if not label:
            continue
        score = 3 if label == wanted else 2 if label.startswith(wanted) else 1 if wanted in label else 0
        if score and (not want_kind or want_kind == _norm(KINDS[e.element_info.control_type])):
            scored.append((score, -len(label), e))
    if not scored:
        seen = sorted({f"{KINDS[e.element_info.control_type]} « {_label(e)} »" for e in _elements(w) if _label(e)})
        raise LookupError(f"aucun élément nommé « {name} » dans la fenêtre {_describe(w)}. Éléments présents : "
                          + "; ".join(seen[:40]))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return scored[0][2]


def _press(e) -> None:
    kind = e.element_info.control_type
    for method in ({"RadioButton": ["select"], "CheckBox": ["toggle"], "ListItem": ["select"],
                    "TabItem": ["select"], "TreeItem": ["select"]}.get(kind, []) + ["invoke", "click_input"]):
        try:
            getattr(e, method)()
            return
        except Exception:
            continue
    raise RuntimeError("l'élément ne répond ni à l'activation ni au clic")


@tool("interface",
      "Pilote un logiciel Windows par les NOMS de ses éléments (boutons, champs, listes, options, menus), "
      "quelle que soit la position ou la taille de sa fenêtre, même réduite. C'est la méthode à préférer à "
      "la souris. Actions : carte (liste tous les éléments de la fenêtre : à faire en premier pour découvrir "
      "un logiciel), cliquer (bouton, option, case, menu, onglet), ecrire (dans un champ), choisir (une "
      "valeur dans une liste déroulante), lire (le contenu d'un élément). Si 'carte' ne renvoie presque rien, "
      "le logiciel n'expose pas son interface : seulement alors, utiliser l'outil numeros (grille). Sans 'fenetre', "
      "l'action vise la fenêtre active.",
      {"action": {"type": "string", "enum": ["carte", "cliquer", "ecrire", "choisir", "lire"]},
       "fenetre": {"type": "string", "description": "Partie du titre de la fenêtre ; vide = la fenêtre active."},
       "element": {"type": "string", "description": "Nom de l'élément, tel qu'affiché dans la carte."},
       "valeur": {"type": "string", "description": "Texte à écrire, ou valeur à choisir dans la liste."},
       "type": {"type": "string", "description": "Optionnel, pour départager deux éléments de même nom : "
                                                   "bouton, champ, liste, case, option, menu, onglet, élément, lien."}},
      ["action"],
      court="Pilote un logiciel par les noms de ses éléments : carte, cliquer, ecrire, choisir, lire. fenetre vide = "
            "fenêtre active.")
def interface(action: str, fenetre: str = "", element: str = "", valeur: str = "", type: str = "") -> str:
    if sys.platform != "win32":
        return "ERREUR : disponible uniquement sous Windows."
    try:
        w = _window(fenetre)
        titre = fenetre or w.window_text()
        if action == "carte":
            lines, seen = [], set()
            for e in _elements(w):
                kind = KINDS[e.element_info.control_type]
                line = f"- {kind} : {_label(e) or '(sans nom)'}"
                if line not in seen:
                    seen.add(line)
                    lines.append(line)
            head = f"Fenêtre « {w.window_text()} », {len(lines)} éléments :"
            if len(lines) < 3:
                head += " (ce logiciel expose très peu son interface : utilise l'outil numeros, action grille)"
            return head + "\n" + "\n".join(lines[:200])
        if not element:
            return "ERREUR : il faut le nom de l'élément."
        try:
            e = _find_anywhere(fenetre, element, type)
        except LookupError:                     # absent : le chemin appris (menu à ouvrir, fenêtre à faire venir)
            from .. import cartes_applis
            e, _ = cartes_applis.trouver_avec_chemin(
                titre, element, type, wins_fn=lambda: cartes_applis._fenetres_appli(titre) or _candidates(fenetre))
        kind = KINDS[e.element_info.control_type]
        if action == "cliquer":
            from .numeros import risque
            if risque(_label(e), e.element_info.control_type) and not runtime.confirm(
                    f"Je clique sur « {_label(e)[:60]} » dans « {titre[:40]} » ?"):
                return "Action annulée : il a refusé le clic."
            _press(e)
            time.sleep(0.25)
            return f"{kind} « {_label(e)} » activé."
        if action == "ecrire":
            try:
                e.set_edit_text(valeur)
            except Exception:
                e.click_input()
                e.type_keys("^a{BACKSPACE}", set_foreground=True)
                e.type_keys(valeur, with_spaces=True, set_foreground=True)
            return f"Texte écrit dans {kind} « {_label(e)} »."
        if action == "choisir":
            try:
                e.select(valeur)
            except Exception:
                try:
                    e.expand()
                except Exception:
                    e.click_input()
                time.sleep(0.3)
                _press(_find_anywhere(fenetre, valeur, "élément"))
            return f"« {valeur} » choisi dans {kind} « {_label(e)} »."
        if action == "lire":
            for getter in ("selected_text", "get_value", "window_text"):
                try:
                    text = getattr(e, getter)()
                    if text:
                        return str(text)[:4000]
                except Exception:
                    continue
            return "(vide)"
        return f"ERREUR : action inconnue '{action}'."
    except LookupError as err:
        return f"ERREUR : {err}"
    except ImportError:
        return "ERREUR : module pywinauto manquant (relancer install.bat)."
