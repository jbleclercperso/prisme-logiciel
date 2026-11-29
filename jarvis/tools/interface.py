"""Pilotage d'un logiciel par les NOMS de ses boutons, champs et listes, grâce à l'accessibilité de Windows
(UI Automation). Peu importe où est la fenêtre, sa taille, ou qu'elle soit réduite : on ne clique pas à une
position, on agit sur « le bouton Nouveau projet ». C'est aussi ce qui fournit la carte d'un logiciel."""
from __future__ import annotations

import sys
import time

from .files import _norm
from .registry import tool

KINDS = {"Button": "bouton", "SplitButton": "bouton", "Edit": "champ", "Document": "zone de texte",
         "ComboBox": "liste", "CheckBox": "case", "RadioButton": "option", "MenuItem": "menu",
         "TabItem": "onglet", "ListItem": "élément", "TreeItem": "élément", "Hyperlink": "lien",
         "Slider": "curseur", "Spinner": "compteur"}
UNNAMED_OK = {"Edit", "ComboBox", "Document"}


def _window(title: str):
    from pywinauto import Desktop
    wanted = _norm(title)
    wins = [w for w in Desktop(backend="uia").windows() if (w.window_text() or "").strip()]
    exact = [w for w in wins if _norm(w.window_text()) == wanted]
    partial = [w for w in wins if wanted in _norm(w.window_text())]
    found = exact or partial
    if not found:
        names = ", ".join(sorted({w.window_text() for w in wins})[:15])
        raise LookupError(f"aucune fenêtre contenant « {title} ». Fenêtres ouvertes : {names}")
    w = min(found, key=lambda x: len(x.window_text()))
    try:
        if w.is_minimized():
            w.restore()
            time.sleep(0.4)
        w.set_focus()
    except Exception:
        pass
    return w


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
        raise LookupError(f"aucun élément nommé « {name} » dans cette fenêtre. Éléments présents : "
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
      "le logiciel n'expose pas son interface : seulement alors, utiliser capture_ecran et souris.",
      {"action": {"type": "string", "enum": ["carte", "cliquer", "ecrire", "choisir", "lire"]},
       "fenetre": {"type": "string", "description": "Partie du titre de la fenêtre du logiciel."},
       "element": {"type": "string", "description": "Nom de l'élément, tel qu'affiché dans la carte."},
       "valeur": {"type": "string", "description": "Texte à écrire, ou valeur à choisir dans la liste."},
       "type": {"type": "string", "description": "Optionnel, pour départager deux éléments de même nom : "
                                                   "bouton, champ, liste, case, option, menu, onglet, élément, lien."}},
      ["action", "fenetre"])
def interface(action: str, fenetre: str, element: str = "", valeur: str = "", type: str = "") -> str:
    if sys.platform != "win32":
        return "ERREUR : disponible uniquement sous Windows."
    try:
        w = _window(fenetre)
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
                head += " (ce logiciel expose très peu son interface : la souris sera sans doute nécessaire)"
            return head + "\n" + "\n".join(lines[:200])
        if not element:
            return "ERREUR : il faut le nom de l'élément."
        e = _find(w, element, type)
        kind = KINDS[e.element_info.control_type]
        if action == "cliquer":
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
                _press(_find(_window(fenetre), valeur, "élément"))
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
