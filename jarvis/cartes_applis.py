"""Jarvis apprend les applis (chantier « applis », 20/12) : pendant que JB se sert lui-même d'un logiciel, à la
souris ou au clavier, un fil discret relève sa carte par l'accessibilité de Windows (UI Automation) : fenêtres,
boutons, menus, champs, onglets, par leurs NOMS, et le chemin pour y arriver (« Nouveau projet » s'obtient par
le menu « Fichier »). Cartes gardées dans data/cartes_applis/<appli>.json. Ensuite, un ordre en plusieurs étapes
(« crée un nouveau projet dans X avec telle option ») est exécuté par les noms, sans regarder l'écran.

Discrétion : un fil lit l'état du bouton gauche de la souris 20 fois par seconde (aucun crochet système, donc
jamais de souris ralentie) ; à chaque clic, l'élément sous le pointeur est demandé à Windows (quelques ms).
Le relevé complet d'une fenêtre (un seul appel mis en cache, 0,1-0,7 s mesurés) se fait sur un second fil de
priorité minimale, au plus une fois toutes les 20 s, jamais quand la mémoire vive libre est sous le seuil
(ComfyUI la remplit souvent) ni quand le processeur est chargé : on garde alors seulement les clics.
Rien n'est lu de ce que JB tape ni du contenu des documents : seulement les noms des éléments d'interface."""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from .config import DATA

DOSSIER = DATA / "cartes_applis"
KINDS = {"Button": "bouton", "SplitButton": "bouton", "Edit": "champ", "Document": "zone de texte",
         "ComboBox": "liste", "CheckBox": "case", "RadioButton": "option", "MenuItem": "menu",
         "TabItem": "onglet", "ListItem": "élément", "TreeItem": "élément", "Hyperlink": "lien",
         "Slider": "curseur", "Spinner": "compteur"}
CONTENU = {"ListItem", "TreeItem", "Hyperlink"}      # gardés seulement s'ils sont peu nombreux (navigation)
MAX_CONTENU = 30
MAX_NOM = 60                                         # au-delà : du contenu (sujet de mail, texte), pas un bouton
MAX_ELEMENTS = 1500
NAVIGATEURS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi"}
IGNORES = {"pythonw", "python", "searchhost", "startmenuexperiencehost", "shellexperiencehost", "lockapp",
           "textinputhost", "dwm", "systemsettingsbroker", "inconnue"}
SHELL_CLASSES = {"shell_traywnd", "shell_secondarytraywnd", "progman", "workerw", "notifyiconoverflowwindow",
                 "xamlexplorerhostislandwindow", "topleveltransparentwindow", "multitaskingviewframe",
                 "taskswitcherwnd", "windows.ui.core.corewindow", "tooltips_class32"}
SEP = re.compile(r"\s+[-–—|]\s+|\s:\s")
RISQUE = re.compile(r"publi|envoy|supprim|effac|achet|pa(y|i)er|command|valider la commande|vider la corbeille|"
                    r"desinstall|formater|reinitialis|transf[eé]r|soumett|poster|partager", re.I)

_lock = threading.RLock()
_cartes: dict[str, dict] = {}
_sales: set[str] = set()
_etat = {"actif": False, "clics": 0, "releves": 0, "sautes_ram": 0, "derniere_erreur": "", "demarre": 0.0,
         "dernier_releve": ""}


# --------------------------------------------------------------------------- outils communs
def propre(s: str) -> str:
    """Noms d'Edge et consorts : caractères invisibles retirés, espaces insécables remis en espaces."""
    s = str(s or "")
    for c in ("\u200b", "\u200e", "\u200f", "\ufeff"):
        s = s.replace(c, "")
    return s.replace("\xa0", " ").strip()


def fold(s: str) -> str:
    import unicodedata
    s = str(s or "").replace("œ", "oe").replace("’", "'")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def _cfg() -> dict:
    try:
        from .tools.registry import runtime
        return dict((runtime.config or {}).get("apprentissage_applis") or {})
    except Exception:
        return {}


def ram_libre_mo() -> int:
    try:
        import psutil
        return int(psutil.virtual_memory().available / 1e6)
    except Exception:
        return 99999


def cle_appli(exe: str, titre: str = "") -> str:
    """Nom stable d'un logiciel : le nom de son programme (notepad, chrome, napbuild) ; pour les applis du
    Store logées dans ApplicationFrameHost, le dernier morceau du titre (« parametres »)."""
    stem = Path(exe or "").stem.lower()
    if stem in ("applicationframehost", "") and titre:
        return re.sub(r"[^a-z0-9]+", "-", fold(SEP.split(titre.strip())[-1])).strip("-")[:40] or "inconnue"
    return re.sub(r"[^a-z0-9._-]+", "-", stem)[:40] or "inconnue"


def cle_fenetre(titre: str) -> str:
    """« Sans titre – Bloc-notes » → « Bloc-notes » (la fenêtre principale, quel que soit le document) ;
    « Police » (boîte de dialogue) → « Police »."""
    titre = propre(titre)
    if not titre:
        return "(sans titre)"
    parts = [p for p in SEP.split(titre) if p.strip()]
    return (parts[-1] if parts else titre).strip()[:60]


def _ref(t: str, n: str, f: str = "") -> dict:
    return {"t": t, "n": n, "f": f}


def _cle_el(t: str, n: str, f: str) -> str:
    return f"{t}|{fold(n)}|{fold(f)}"


# --------------------------------------------------------------------------- stockage
def _chemin(appli: str) -> Path:
    return DOSSIER / f"{appli}.json"


def charger(appli: str) -> dict | None:
    with _lock:
        if appli in _cartes:
            return _cartes[appli]
        p = _chemin(appli)
        if p.exists():
            try:
                _cartes[appli] = json.loads(p.read_text(encoding="utf-8"))
                return _cartes[appli]
            except Exception:
                return None
        return None


def _carte(appli: str, exe: str = "", nom: str = "") -> dict:
    with _lock:
        c = charger(appli)
        if c is None:
            c = {"appli": appli, "nom": nom or appli, "exe": exe, "cree": time.time(), "vu": time.time(),
                 "usage": 0, "releves": 0, "fenetres": {}, "elements": {}, "suites": []}
            _cartes[appli] = c
        if exe and not c.get("exe"):
            c["exe"] = exe
        if nom and (c.get("nom") in ("", appli)):
            c["nom"] = nom
        return c


def enregistrer(force: bool = False) -> None:
    with _lock:
        sales = list(_sales)
        _sales.clear()
        if not sales:
            return
        DOSSIER.mkdir(parents=True, exist_ok=True)
        for appli in sales:
            c = _cartes.get(appli)
            if not c:
                continue
            els = c["elements"]
            if len(els) > MAX_ELEMENTS:              # les jamais cliqués et les plus vieux partent d'abord
                garde = sorted(els.items(), key=lambda kv: (kv[1].get("clics", 0), kv[1].get("vu", 0)),
                               reverse=True)[:MAX_ELEMENTS]
                c["elements"] = dict(garde)
            tmp = _chemin(appli).with_suffix(".tmp")
            tmp.write_text(json.dumps(c, ensure_ascii=False, indent=0), encoding="utf-8")
            os.replace(tmp, _chemin(appli))


def toutes() -> list[dict]:
    DOSSIER.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(DOSSIER.glob("*.json")):
        c = charger(p.stem)
        if c:
            out.append(c)
    return out


# --------------------------------------------------------------------------- ce que l'on apprend
def noter_releve(appli: str, exe: str, titre: str, elements: list, principale: bool = False) -> int:
    """Un relevé complet d'une fenêtre : ses éléments, sans chemin (déjà visibles quand la fenêtre est là)."""
    f = cle_fenetre(titre)
    now = time.time()
    with _lock:
        c = _carte(appli, exe, f if principale else "")
        fen = c["fenetres"].setdefault(f, {"titre": titre, "vu": now, "ouverte_par": [], "releve": 0})
        fen.update(titre=titre, vu=now, releve=now, n=len(elements))
        if principale:
            fen["principale"] = True
        nouveaux = 0
        for t, n, acc in elements:
            k = _cle_el(t, n, f)
            e = c["elements"].get(k)
            if e is None:
                e = c["elements"][k] = {"t": t, "n": n, "f": f, "via": list(fen.get("ouverte_par") or []),
                                        "clics": 0, "source": "releve"}
                nouveaux += 1
            e["vu"] = now
            if acc:
                e["raccourci"] = acc
        c["releves"] = c.get("releves", 0) + 1
        c["vu"] = now
        _sales.add(appli)
        return nouveaux


def noter_clic(appli: str, exe: str, info: dict, precedent: dict | None) -> dict:
    """Un clic de JB sur un élément nommé. S'il est dans un menu déroulant ou une fenêtre apparue juste après
    le clic d'avant, ce clic d'avant est le chemin pour y arriver."""
    now = time.time()
    f = cle_fenetre(info.get("fenetre") or "")
    via: list = []
    if precedent and precedent.get("appli") == appli and now - precedent.get("t", 0) < 15:
        ref_prec = _ref(precedent["type"], precedent["nom"], precedent.get("f", ""))
        if info.get("menu_deroulant"):
            via = list(precedent.get("via") or []) + [ref_prec]
    with _lock:
        c = _carte(appli, exe)
        fen = c["fenetres"].get(f)
        if not via and fen and fen.get("ouverte_par"):
            via = list(fen["ouverte_par"])
        k = _cle_el(info["type"], info["nom"], f)
        e = c["elements"].setdefault(k, {"t": info["type"], "n": info["nom"], "f": f, "via": [], "clics": 0,
                                         "source": "clic"})
        e["clics"] = e.get("clics", 0) + 1
        e["vu"] = now
        if info.get("menu_deroulant"):
            e["menu_deroulant"] = True
        if via and (not e.get("via") or len(via) <= len(e["via"]) or e.get("source") == "releve"):
            e["via"] = via[-4:]
        if info.get("raccourci"):
            e["raccourci"] = info["raccourci"]
        c["usage"] = c.get("usage", 0) + 1
        c["vu"] = now
        # suite de clics (le chemin que JB suit d'habitude) : un nouveau morceau après 20 s sans clic
        pas = f"{KINDS.get(info['type'], info['type'])} « {info['nom']} »" + (f" [{f}]" if f else "")
        suites = c.setdefault("suites", [])
        if suites and precedent and precedent.get("appli") == appli and now - precedent.get("t", 0) < 20:
            if not suites[-1] or suites[-1][-1] != pas:
                suites[-1].append(pas)
                del suites[-1][:-12]
        else:
            suites.append([pas])
        del suites[:-40]
        _sales.add(appli)
        return {"appli": appli, "type": info["type"], "nom": info["nom"], "f": f, "via": e["via"], "t": now}


def noter_ouverture(appli: str, titre: str, par: dict | None) -> None:
    """Une nouvelle fenêtre du logiciel est apparue juste après un clic : ce clic (et son chemin) l'ouvre."""
    if not par:
        return
    f = cle_fenetre(titre)
    if f == par.get("f"):
        return
    with _lock:
        c = _carte(appli)
        fen = c["fenetres"].setdefault(f, {"titre": titre, "vu": time.time(), "ouverte_par": [], "releve": 0})
        chemin = list(par.get("via") or []) + [_ref(par["type"], par["nom"], par.get("f", ""))]
        if not fen.get("ouverte_par") or len(chemin) <= len(fen["ouverte_par"]):
            fen["ouverte_par"] = chemin[-4:]
        _sales.add(appli)


# --------------------------------------------------------------------------- accès à UI Automation
class _UIA:
    """Une instance d'UI Automation par fil (COM)."""
    def __init__(self) -> None:
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            pass
        from pywinauto.uia_defines import IUIA
        iu = IUIA()
        self.UIA = iu.UIA_dll
        self.ids = dict(iu.known_control_types)
        self.noms = {v: k for k, v in self.ids.items()}
        self.uia = comtypes.client.CreateObject(self.UIA.CUIAutomation, interface=self.UIA.IUIAutomation)
        U = self.UIA
        self.cache = self.uia.CreateCacheRequest()
        for p in (U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_AcceleratorKeyPropertyId,
                  U.UIA_BoundingRectanglePropertyId, U.UIA_ProcessIdPropertyId, U.UIA_ClassNamePropertyId,
                  U.UIA_NativeWindowHandlePropertyId, U.UIA_AutomationIdPropertyId):
            self.cache.AddProperty(p)
        import ctypes
        conds = [self.uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, self.ids[k])
                 for k in list(KINDS) + ["Document"] if k in self.ids]
        arr = (ctypes.POINTER(U.IUIAutomationCondition) * len(conds))(*conds)
        self.cond = self.uia.CreateOrConditionFromNativeArray(arr, len(conds))
        dcond = self.uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, self.ids["Document"])
        self.cond_doc = dcond
        self.racine = self.uia.GetRootElement()

    def type_de(self, e) -> str:
        return self.noms.get(e.CachedControlType, "")

    def releve(self, hwnd: int, navigateur: bool = False) -> list:
        """Les éléments nommés d'une fenêtre : [type, nom, raccourci], filtrés (pas de contenu)."""
        el = self.uia.ElementFromHandle(hwnd)
        found = el.FindAllBuildCache(self.UIA.TreeScope_Descendants, self.cond, self.cache)
        docs, items = [], []
        try:
            titre = propre(el.CurrentName)
            page = fold(SEP.split(titre)[0]) if SEP.search(titre) else ""
        except Exception:
            page = ""
        if len(page) < 4:
            page = ""
        for i in range(min(found.Length, 3000)):
            e = found.GetElement(i)
            t = self.type_de(e)
            if t == "Document":
                r = e.CachedBoundingRectangle
                docs.append((r.left, r.top, r.right, r.bottom))
                continue
            n = propre(e.CachedName) or propre(e.CachedAutomationId)
            if not n or len(n) > MAX_NOM or "\n" in n:
                continue
            if navigateur and page and (fold(n) in page or page in fold(n)):
                continue                                 # titre de la page affichée : du contenu
            r = e.CachedBoundingRectangle
            items.append((t, n, (e.CachedAcceleratorKey or "").strip(), (r.left, r.top, r.right, r.bottom)))
        if navigateur and docs:              # navigateur : seulement ses propres boutons, pas la page affichée
            def dans_doc(b):
                return any(d[0] <= b[0] and d[1] <= b[1] and b[2] <= d[2] and b[3] <= d[3] for d in docs)
            items = [it for it in items if not dans_doc(it[3])]
            items = [it for it in items if it[0] != "TabItem"]       # titres des pages ouvertes : du contenu
        contenu = sum(1 for it in items if it[0] in CONTENU)
        out, vus = [], set()
        for t, n, acc, _ in items:
            if t in CONTENU and contenu > MAX_CONTENU:
                continue
            k = (t, n)
            if k in vus:
                continue
            vus.add(k)
            out.append([t, n, acc])
        return out

    def au_point(self, x: int, y: int) -> dict | None:
        """L'élément sous le pointeur et sa fenêtre de tête (quelques ms)."""
        pt = self.UIA.tagPOINT(x, y)
        e = self.uia.ElementFromPointBuildCache(pt, self.cache)
        if e is None:
            return None
        t = self.type_de(e)
        n = (e.CachedName or "").strip()
        walker = self.uia.ControlViewWalker
        cur, chaine, top = e, [], None
        # un élément sans nom (texte d'un bouton, icône) : on remonte au premier parent actionnable nommé
        for _ in range(30):
            try:
                p = walker.GetParentElementBuildCache(cur, self.cache)
            except Exception:
                break
            if p is None or self.uia.CompareElements(p, self.racine):
                top = cur
                break
            pt_, pn = self.type_de(p), (p.CachedName or "").strip()
            chaine.append((pt_, pn))
            if (t not in KINDS or not n) and pt_ in KINDS and pn:
                e, t, n = p, pt_, pn
            cur = p
        if t not in KINDS or not n or len(n) > MAX_NOM:
            return None
        top = top or cur
        top_cls = (top.CachedClassName or "")
        menu = any(ct == "Menu" for ct, _ in chaine) and not any(ct == "MenuBar" for ct, _ in chaine)
        menu = menu or top_cls in ("#32768", "Popup", "ContextMenu") or (t == "MenuItem" and not (top.CachedName or ""))
        return {"type": t, "nom": n, "raccourci": (e.CachedAcceleratorKey or "").strip(), "pid": e.CachedProcessId,
                "fenetre": (top.CachedName or "").strip(), "top_hwnd": top.CachedNativeWindowHandle,
                "top_classe": top_cls, "menu_deroulant": bool(menu)}


def _exe_de(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(pid).exe()
    except Exception:
        return ""


def _fenetre_avant() -> tuple[int, str, int, str]:
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    if not h:
        return 0, "", 0, ""
    buf = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(h, buf, 512)
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(h, cls, 256)
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return h, buf.value, pid.value, cls.value


def _ignorer(appli: str, cls: str, pid: int) -> bool:
    return pid == os.getpid() or cls.lower() in SHELL_CLASSES or appli in IGNORES


def _baisser_priorite(niveau: int) -> None:
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetThreadPriority(k.GetCurrentThread(), niveau)     # -1 sous la normale, -2 la plus basse
    except Exception:
        pass


# --------------------------------------------------------------------------- l'apprenti, en fond
class Apprenti:
    def __init__(self, ram_min_mo: int = 1200, ecart: float = 20.0, rafraichir_h: float = 6.0) -> None:
        self.ram_min = ram_min_mo
        self.ecart = ecart
        self.rafraichir = rafraichir_h * 3600
        self.travail: queue.Queue = queue.Queue(maxsize=20)
        self.stop = threading.Event()
        self.dernier_clic: dict | None = None
        self.dernier_releve = 0.0
        self.attente: dict[int, tuple] = {}        # fenêtres à relever quand la mémoire se libère

    def lancer(self) -> None:
        threading.Thread(target=self._guetteur, daemon=True, name="applis-guet").start()
        threading.Thread(target=self._releveur, daemon=True, name="applis-releve").start()

    # -- fil 1 : clics et fenêtre de premier plan (léger)
    def _guetteur(self) -> None:
        import ctypes
        _baisser_priorite(-1)
        try:
            ui = _UIA()
        except Exception as e:
            _etat["derniere_erreur"] = f"UIA : {type(e).__name__}: {e}"
            return
        from ctypes import wintypes
        u = ctypes.windll.user32
        pt = wintypes.POINT()
        appuye = False
        fen_h, fen_depuis, fen_vue = 0, 0.0, 0
        derniere_sauvegarde = time.time()
        while not self.stop.is_set():
            time.sleep(0.05)
            try:
                st = u.GetAsyncKeyState(0x01)
                bas = bool(st & 0x8000)
                if (bas and not appuye) or (st & 1 and not bas and not appuye):   # clic bref entre deux lectures
                    u.GetCursorPos(ctypes.byref(pt))
                    self._clic(ui, pt.x, pt.y)
                appuye = bas
                now = time.time()
                h, titre, pid, cls = _fenetre_avant()
                if h != fen_h:
                    fen_h, fen_depuis, fen_vue = h, now, 0
                    self._nouvelle_fenetre(h, titre, pid, cls)
                elif h and not fen_vue and now - fen_depuis > 1.5:      # fenêtre restée devant : la relever
                    fen_vue = 1
                    self._proposer_releve(h, titre, pid, cls)
                if now - derniere_sauvegarde > 15:
                    derniere_sauvegarde = now
                    enregistrer()
            except Exception as e:
                _etat["derniere_erreur"] = f"{type(e).__name__}: {str(e)[:160]}"
                time.sleep(1)

    def _clic(self, ui: _UIA, x: int, y: int) -> None:
        try:
            info = ui.au_point(x, y)
        except Exception:
            return
        if not info:
            return
        exe = _exe_de(info["pid"])
        appli = cle_appli(exe, info.get("fenetre", ""))
        if _ignorer(appli, info.get("top_classe", ""), info["pid"]):
            return
        if not info.get("fenetre"):                    # menu déroulant sans titre : la fenêtre du clic d'avant
            prec = self.dernier_clic
            info["fenetre"] = prec["f"] if prec and prec.get("appli") == appli else ""
        self.dernier_clic = noter_clic(appli, exe, info, self.dernier_clic)
        _etat["clics"] += 1

    def _nouvelle_fenetre(self, h: int, titre: str, pid: int, cls: str) -> None:
        if not h or not titre:
            return
        exe = _exe_de(pid)
        appli = cle_appli(exe, titre)
        if _ignorer(appli, cls, pid):
            return
        prec = self.dernier_clic
        if prec and prec.get("appli") == appli and time.time() - prec["t"] < 4:
            noter_ouverture(appli, titre, prec)

    def _proposer_releve(self, h: int, titre: str, pid: int, cls: str) -> None:
        if not titre:
            return
        exe = _exe_de(pid)
        appli = cle_appli(exe, titre)
        if _ignorer(appli, cls, pid):
            return
        c = charger(appli)
        fen = (c or {}).get("fenetres", {}).get(cle_fenetre(titre)) or {}
        if time.time() - fen.get("releve", 0) < self.rafraichir:
            return
        try:
            self.travail.put_nowait((h, titre, pid, exe, appli))
        except queue.Full:
            pass

    # -- fil 2 : relevés complets (priorité minimale, mémoire et processeur surveillés)
    def _releveur(self) -> None:
        _baisser_priorite(-2)
        try:
            ui = _UIA()
        except Exception as e:
            _etat["derniere_erreur"] = f"UIA : {type(e).__name__}: {e}"
            return
        try:
            import psutil
            psutil.cpu_percent(None)
        except Exception:
            psutil = None
        while not self.stop.is_set():
            try:
                h, titre, pid, exe, appli = self.travail.get(timeout=5)
            except queue.Empty:
                if self.attente and ram_libre_mo() >= self.ram_min:      # la mémoire s'est libérée
                    h, (titre, pid, exe, appli) = self.attente.popitem()
                else:
                    continue
            attendre = self.ecart - (time.time() - self.dernier_releve)
            if attendre > 0:
                time.sleep(attendre)
            if ram_libre_mo() < self.ram_min or (psutil and psutil.cpu_percent(None) > 85):
                _etat["sautes_ram"] += 1
                self.attente[h] = (titre, pid, exe, appli)
                while len(self.attente) > 10:
                    self.attente.pop(next(iter(self.attente)))
                continue
            try:
                import ctypes
                if not ctypes.windll.user32.IsWindow(h):
                    continue
                t0 = time.time()
                els = ui.releve(h, navigateur=appli in NAVIGATEURS)
                principale = not ctypes.windll.user32.GetWindow(h, 4)     # GW_OWNER : sans propriétaire
                nouveaux = noter_releve(appli, exe, titre, els, principale=bool(principale))
                self.dernier_releve = time.time()
                _etat["releves"] += 1
                _etat["dernier_releve"] = f"{appli} / {cle_fenetre(titre)} : {len(els)} éléments " \
                                          f"({nouveaux} nouveaux) en {time.time() - t0:.2f} s"
            except Exception as e:
                _etat["derniere_erreur"] = f"relevé {appli} : {type(e).__name__}: {str(e)[:120]}"


_apprenti: Apprenti | None = None


def demarrer(config: dict | None = None) -> bool:
    """Au lancement de Jarvis (Windows seulement). Coupure : apprentissage_applis.actif: false."""
    global _apprenti
    cfg = dict((config or {}).get("apprentissage_applis") or {}) if config else _cfg()
    if sys.platform != "win32" or cfg.get("actif", True) is False or _apprenti is not None:
        return False
    _apprenti = Apprenti(int(cfg.get("ram_min_mo", 1200)), float(cfg.get("ecart_s", 20)),
                         float(cfg.get("rafraichir_h", 6)))
    _apprenti.lancer()
    _etat.update(actif=True, demarre=time.time())
    return True


def etat() -> dict:
    return dict(_etat, attente=len(_apprenti.attente) if _apprenti else 0,
                ram_libre_mo=ram_libre_mo())


# --------------------------------------------------------------------------- retrouver une appli, un élément
def trouver(nom: str) -> dict | None:
    """L'appli apprise que désigne « bloc-notes », « napbuild », « l'explorateur »… (approximatif)."""
    from .carte_pc import dice, trigrammes
    q = fold(nom)
    q = re.sub(r"^(l'|le |la |les |mon |ma |dans )", "", q).strip()
    if not q:
        return None
    best, score = None, 0.0
    for c in toutes():
        noms = {fold(c.get("nom", "")), fold(c["appli"])} | {fold(a) for a in c.get("alias", [])}
        noms |= {fold(f) for f, v in c.get("fenetres", {}).items() if v.get("principale")}
        for n in noms:
            if not n:
                continue
            s = 1.0 if n == q else 0.9 if (q in n or n in q) and min(len(q), len(n)) >= 4 else \
                dice(trigrammes(q), trigrammes(n))
            if s > score:
                best, score = c, s
    return best if score >= 0.55 else None


def chemin_vers(appli_ou_titre: str, element: str, type_: str = "") -> list:
    """Les clics qui font apparaître un élément appris (menu à ouvrir, fenêtre à faire venir)."""
    c = charger(cle_appli(appli_ou_titre)) or trouver(appli_ou_titre)
    if not c:
        return []
    q = fold(element)
    cands = []
    for e in c["elements"].values():
        n = fold(e["n"])
        if type_ and fold(KINDS.get(e["t"], "")) != fold(type_):
            continue
        s = 3 if n == q else 2 if n.startswith(q) else 1 if q and q in n else 0
        if s:
            via = e.get("via") or (c["fenetres"].get(e.get("f", ""), {}).get("ouverte_par") or [])
            cands.append((s, e.get("clics", 0), -len(via), via))
    if not cands:
        return []
    cands.sort(key=lambda x: x[:3], reverse=True)
    return list(cands[0][3])


def resume(c: dict, limite: int = 6000) -> str:
    """La carte lisible par le cerveau : fenêtres, éléments par fenêtre, chemins, habitudes de JB."""
    lignes = [f"Logiciel « {c.get('nom')} » ({c['appli']}), {len(c['elements'])} éléments connus."]
    par_f: dict[str, list] = {}
    for e in c["elements"].values():
        par_f.setdefault(e.get("f", ""), []).append(e)
    fen = c.get("fenetres", {})
    ordre = sorted(par_f, key=lambda f: (not fen.get(f, {}).get("principale"), -sum(x.get("clics", 0) for x in par_f[f])))
    for f in ordre:
        info = fen.get(f, {})
        op = info.get("ouverte_par") or []
        tete = f"\nFenêtre « {f} »" + (" (principale)" if info.get("principale") else "")
        if op:
            tete += " — s'ouvre par : " + " > ".join(f"{KINDS.get(r['t'], r['t'])} « {r['n']} »" for r in op)
        lignes.append(tete)
        els = sorted(par_f[f], key=lambda e: (-e.get("clics", 0), e["t"] != "MenuItem", e["n"]))
        for e in els[:80]:
            s = f"- {KINDS.get(e['t'], e['t'])} « {e['n']} »"
            via = e.get("via") or []
            if via and via != op:
                s += "  (par " + " > ".join(f"« {r['n']} »" for r in via) + ")"
            if e.get("raccourci"):
                s += f"  [{e['raccourci']}]"
            if e.get("clics"):
                s += f"  ({e['clics']} clics de JB)"
            lignes.append(s)
    suites = [s for s in c.get("suites", []) if len(s) >= 2][-6:]
    if suites:
        lignes.append("\nChemins suivis récemment par JB :")
        lignes += ["- " + " > ".join(s) for s in suites]
    texte = "\n".join(lignes)
    return texte if len(texte) <= limite else texte[:limite] + "\n…"


# --------------------------------------------------------------------------- exploration à la demande
def explorer(nom: str) -> str:
    """« Apprends le Bloc-notes » : relevé de la fenêtre principale + chaque menu de la barre ouvert puis
    refermé (Échap), sans rien activer. Le logiciel doit être ouvert ; sa fenêtre passe devant."""
    if sys.platform != "win32":
        return "ERREUR : disponible uniquement sous Windows."
    from pywinauto import Desktop, keyboard
    wins = _fenetres_appli(nom)
    if not wins:
        return f"ERREUR : je ne trouve aucune fenêtre ouverte de « {nom} ». Ouvre-le d'abord."
    w = wins[0]
    titre = w.window_text()
    exe = _exe_de(w.element_info.process_id)
    appli = cle_appli(exe, titre)
    ui = _UIA()
    barre = [e for e in w.descendants(control_type="MenuItem")
             if e.element_info.name and _dans_barre(e) and fold(e.element_info.name) not in ("systeme", "system")]
    if barre or w.is_minimized():               # sans barre de menus : relevé sans faire passer la fenêtre devant
        try:
            if w.is_minimized():
                w.restore()
            if barre:
                w.set_focus()
        except Exception:
            pass
        time.sleep(0.4)
    els = ui.releve(w.handle, navigateur=appli in NAVIGATEURS)
    noter_releve(appli, exe, titre, els, principale=True)
    f = cle_fenetre(titre)
    menus, appris = 0, 0
    pid = w.element_info.process_id

    def menus_ouverts() -> set:
        """Les éléments de menu visibles dans toutes les fenêtres du processus (fenêtre, nom)."""
        vus = set()
        for pw in Desktop(backend="uia").windows(process=pid):
            for i in pw.descendants(control_type="MenuItem"):
                if i.element_info.name:
                    vus.add((pw.handle, i.element_info.name))
        return vus

    for m in barre[:12]:
        nom_m = m.element_info.name
        try:
            avant = menus_ouverts()
            try:
                m.expand()
            except Exception:
                m.invoke()
            time.sleep(0.6)
            items = [("MenuItem", n) for h, n in menus_ouverts() - avant if n != nom_m]
            with _lock:
                c = _carte(appli, exe)
                for t, n in items:
                    if len(n) > MAX_NOM:
                        continue
                    k = _cle_el(t, n, f)
                    e = c["elements"].setdefault(k, {"t": t, "n": n, "f": f, "clics": 0, "source": "exploration"})
                    e["via"] = [_ref("MenuItem", nom_m, f)]
                    e["vu"] = time.time()
                    appris += 1
                _sales.add(appli)
            menus += 1
        except Exception:
            pass
        finally:
            keyboard.send_keys("{ESC}")
            time.sleep(0.25)
            keyboard.send_keys("{ESC}")
            time.sleep(0.2)
    enregistrer()
    c = charger(appli) or {}
    return (f"Carte de « {c.get('nom', appli)} » apprise : {len(c.get('elements', {}))} éléments connus "
            f"({len(els)} dans la fenêtre, {appris} dans {menus} menus).")


def _dans_barre(e) -> bool:
    try:
        p = e.parent()
        return p is not None and p.element_info.control_type == "MenuBar"
    except Exception:
        return False


def _fenetres_appli(nom: str) -> list:
    """Les fenêtres ouvertes d'un logiciel (par son nom appris, son programme ou son titre), celle de devant
    et les boîtes de dialogue d'abord."""
    from pywinauto import Desktop
    c = trouver(nom)
    q = fold(nom)
    h_avant = _fenetre_avant()[0]
    out = []
    for w in Desktop(backend="uia").windows():
        t = (w.window_text() or "").strip()
        try:
            cls = (w.element_info.class_name or "").lower()
        except Exception:
            cls = ""
        if cls in SHELL_CLASSES:
            continue
        exe = _exe_de(w.element_info.process_id)
        appli = cle_appli(exe, t)
        if appli in ("pythonw", "python") and w.element_info.process_id == os.getpid():
            continue
        ok = (c and appli == c["appli"]) or (q and (q in fold(t) or q == appli))
        if not ok:
            continue
        try:
            reduite = w.is_minimized()
        except Exception:
            reduite = False
        out.append((w.handle != h_avant, reduite, not t, w))
    out.sort(key=lambda x: x[:3])
    return [x[3] for x in out]


# --------------------------------------------------------------------------- ordres en plusieurs étapes
SYSTEME_PLAN = ("Tu pilotes un logiciel Windows par les NOMS de ses éléments, pour un assistant vocal. Tu réponds "
                "uniquement par un objet JSON valide, sans texte autour.")
PROMPT_PLAN = """Ordre de JB pour le logiciel « {nom} » : « {ordre} »

Carte du logiciel (apprise en le regardant s'en servir) :
{carte}
{vivant}{deja}
Réponds par cet objet JSON :
{{"etapes": [{{"action": "cliquer|ecrire|choisir|touches|attendre", "element": "nom exact d'un élément", \
"type": "bouton|champ|liste|case|option|menu|onglet|élément|lien (facultatif)", "valeur": "texte à écrire, valeur \
à choisir, touches (ex. ^s, {{ENTER}}) ou secondes"}}], "manque": ""}}

- "element" = le NOM SEUL, sans le type ni guillemets (ex. "Fichier", pas "menu « Fichier »").
- Utilise les noms EXACTS de la carte ou des éléments visibles. Le texte s'écrit dans le champ ou la zone de \
texte (ex. « Éditeur de texte ») ; inutile de cliquer un onglet déjà ouvert. Mettre en forme un texte (gras, \
italique…) : le sélectionner d'abord (touches ^a) puis cliquer le bouton. Un élément « (par « X »)» : clique d'abord « X », \
ou laisse faire (le chemin connu est suivi tout seul).
- Une fenêtre « s'ouvre par » des clics : mets ces clics avant ses éléments.
- N'invente pas d'élément absent. Si l'ordre est impossible avec ce que tu vois, etapes vide et « manque » dit \
en une phrase courte ce qui manque.
- Ne clique jamais « Publier », « Envoyer », « Supprimer » ou un achat si JB ne l'a pas demandé mot pour mot."""


def _elements_vivants(wins: list, limite: int = 120) -> str:
    try:
        ui = _UIA()
    except Exception:
        return ""
    lignes = []
    for w in wins[:3]:
        try:
            els = ui.releve(w.handle)
        except Exception:
            continue
        lignes.append(f"Fenêtre ouverte « {w.window_text()} » :")
        lignes += [f"- {KINDS.get(t, t)} « {n} »" + (f" [{a}]" if a else "") for t, n, a in els[:limite]]
    return "\n".join(lignes)


def _plan(brain, nom: str, ordre: str, carte: str, vivant: str, deja: str) -> dict:
    prompt = PROMPT_PLAN.format(nom=nom, ordre=ordre, carte=carte,
                                vivant=("\nÉléments visibles en ce moment :\n" + vivant + "\n") if vivant else "",
                                deja=deja)
    texte = brain.side(prompt, SYSTEME_PLAN) if brain is not None else ""
    m = re.search(r"\{.*\}", texte or "", re.S)
    if not m:
        return {"etapes": [], "manque": "le cerveau n'a pas proposé d'étapes"}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {"etapes": [], "manque": "plan illisible"}


_local = threading.local()
GENERIQUES = {"champ", "champ de texte", "zone de texte", "texte", "editeur", "zone d'ecriture", "document"}
_TYPES_MOTS = sorted({v for v in KINDS.values()} | {"champ de texte", "bouton radio", "case a cocher"}, key=len,
                     reverse=True)


def nettoyer(element: str, type_: str = "") -> tuple[str, str]:
    """Le modèle écrit parfois « bouton "Gras" » ou « menu « Fichier » » : on garde le nom seul (et le type)."""
    e = str(element or "").strip()
    m = re.match(r"^\s*(\w[\w' ]*?)\s*[«\"“']\s*(.+?)\s*[»\"”']\s*$", e)
    if m and fold(m.group(1)) in {fold(t) for t in _TYPES_MOTS}:
        return m.group(2).strip(), type_ or m.group(1)
    e = e.strip("«»\"“”' ").strip()
    return e, type_


def _ui_fil() -> _UIA:
    if getattr(_local, "ui", None) is None:
        _local.ui = _UIA()
    return _local.ui


def _trouver_vivant(wins: list, element: str, type_: str = ""):
    """Recherche par nom en un seul appel mis en cache par fenêtre (10 fois plus rapide que le parcours
    élément par élément de pywinauto), puis l'élément choisi est rendu sous forme pywinauto pour agir."""
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo
    ui = _ui_fil()
    element, type_ = nettoyer(element, type_)
    q, qk = fold(element), fold(type_)
    generique = q in GENERIQUES
    vus = []
    for w in wins:
        try:
            el = ui.uia.ElementFromHandle(w.handle)
            found = el.FindAllBuildCache(ui.UIA.TreeScope_Descendants, ui.cond, ui.cache)
        except Exception:
            continue
        scored = []
        for i in range(min(found.Length, 3000)):
            e = found.GetElement(i)
            t = ui.type_de(e)
            if t not in KINDS:
                continue
            label = (e.CachedName or "").strip() or (e.CachedAutomationId or "").strip()
            n = fold(label)
            if not n:
                continue
            vus.append(f"{KINDS[t]} « {label} »")
            if generique:                           # « le champ de texte », « la zone de texte » : la zone d'écriture
                s = 2 if t in ("Edit", "Document") else 0
            else:
                s = 3 if n == q else 2 if n.startswith(q) else 1 if q and (q in n or (len(n) >= 4 and n in q)) else 0
            if s and qk and qk != fold(KINDS[t]):
                s -= 0.5                            # mauvais type annoncé : gardé, mais après les autres
            if s > 0:
                scored.append((s, -len(n), i, e))
        if scored:
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            return UIAWrapper(UIAElementInfo(scored[0][3]))
    raise LookupError(f"aucun élément nommé « {element} ». Éléments présents : "
                      + "; ".join(sorted(set(vus))[:40]))


def trouver_avec_chemin(nom: str, element: str, type_: str = "", wins_fn=None):
    """Trouve l'élément dans les fenêtres du logiciel ; absent, suit le chemin appris (ouvrir le menu « Fichier »,
    faire venir la fenêtre) puis cherche encore. Renvoie (élément, chemin suivi)."""
    from .tools import interface
    wins_fn = wins_fn or (lambda: _fenetres_appli(nom))
    element, type_ = nettoyer(element, type_)
    try:
        return _trouver_vivant(wins_fn(), element, type_), []
    except LookupError as err:
        premier = err
    chemin = chemin_vers(nom, element, type_)
    suivi = []
    for r in chemin:
        try:
            e = _trouver_vivant(wins_fn(), r["n"], KINDS.get(r["t"], ""))
        except LookupError:
            try:
                e = _trouver_vivant(wins_fn(), r["n"])
            except LookupError:
                continue                         # déjà ouvert, ou étape devenue inutile
        try:
            if r["t"] == "MenuItem":
                try:
                    e.expand()
                except Exception:
                    interface._press(e)
            else:
                interface._press(e)
        except Exception:
            pass
        suivi.append(r["n"])
        time.sleep(0.5)
    if not suivi:
        raise premier
    return _trouver_vivant(wins_fn(), element, type_), suivi


def _agir(nom: str, pas: dict, confirmer) -> str:
    from pywinauto import keyboard
    from .tools import interface
    action = fold(pas.get("action") or "cliquer")
    element = str(pas.get("element") or "").strip()
    valeur = str(pas.get("valeur") or "")
    type_ = str(pas.get("type") or "")
    if action == "attendre":
        time.sleep(min(10.0, float(re.sub(r"[^0-9.]", "", valeur) or 1)))
        return f"attendu {valeur or 1} s"
    if action == "touches":
        wins = _fenetres_appli(nom)
        if wins:
            interface._prepare(wins[0])
        keyboard.send_keys(valeur, with_spaces=True)
        time.sleep(0.4)
        return f"touches {valeur}"
    if not element:
        raise LookupError("étape sans élément")
    e, suivi = trouver_avec_chemin(nom, element, type_)
    kind = interface.KINDS.get(e.element_info.control_type, "élément")
    label = interface._label(e)
    pre = (" > ".join(suivi) + " > ") if suivi else ""
    if action == "cliquer":
        if RISQUE.search(fold(label)) and confirmer and not confirmer(
                f"Dans {nom}, je clique « {label} » : c'est une action qui ne s'annule pas. J'y vais ?"):
            raise PermissionError(f"« {label} » non cliqué (pas d'accord)")
        interface._press(e)
        time.sleep(0.6)
        return f"{pre}{kind} « {label} »"
    if action == "ecrire":
        try:
            e.set_edit_text(valeur)
        except Exception:
            e.click_input()
            e.type_keys("^a{BACKSPACE}", set_foreground=True)
            e.type_keys(valeur, with_spaces=True, set_foreground=True)
        time.sleep(0.2)
        return f"{pre}« {valeur} » dans {kind} « {label} »"
    if action == "choisir":
        try:
            e.select(valeur)
        except Exception:
            try:
                e.expand()
            except Exception:
                e.click_input()
            time.sleep(0.4)
            interface._press(_trouver_vivant(_fenetres_appli(nom) or [], valeur))
        time.sleep(0.3)
        return f"{pre}« {valeur} » choisi dans {kind} « {label} »"
    raise LookupError(f"action inconnue « {action} »")


def executer(nom: str, ordre: str, brain=None, confirmer=None, plan: dict | None = None) -> str:
    """Un ordre en plusieurs étapes dans un logiciel ouvert : plan fait par le cerveau à partir de la carte
    apprise et des éléments visibles, exécuté par les noms, deux reprises au plus si une étape échoue."""
    if sys.platform != "win32":
        return "ERREUR : disponible uniquement sous Windows."
    c = trouver(nom)
    wins = _fenetres_appli(nom)
    if not wins:
        return f"ERREUR : « {nom} » n'est pas ouvert (ouvre-le d'abord, avec ouvrir_application)."
    if c is None:
        exe = _exe_de(wins[0].element_info.process_id)
        c = _carte(cle_appli(exe, wins[0].window_text()), exe, cle_fenetre(wins[0].window_text()))
    nom_aff = c.get("nom") or nom
    faits: list[str] = []
    reprises = 0
    while True:
        if plan is None:
            deja = ""
            if faits:
                deja = "\nDéjà fait : " + " ; ".join(faits) + "\nDonne seulement les étapes RESTANTES.\n"
            plan = _plan(brain, nom_aff, ordre, resume(c, 5000), _elements_vivants(_fenetres_appli(nom)), deja)
        etapes = [p for p in (plan.get("etapes") or []) if isinstance(p, dict)][:20]
        if not etapes:
            if faits:
                break
            return f"Je ne peux pas le faire dans {nom_aff} : {plan.get('manque') or 'aucune étape trouvée'}."
        echec = ""
        for pas in etapes:
            try:
                faits.append(_agir(nom, pas, confirmer))
            except PermissionError as e:
                return f"Arrêté dans {nom_aff} après {len(faits)} étapes : {e}."
            except Exception as e:
                echec = f"« {pas.get('element') or pas.get('action')} » : {str(e)[:300]}"
                break
        if not echec:
            break
        reprises += 1
        if reprises > 2:
            return (f"Fait en partie dans {nom_aff} ({len(faits)} étapes : {' ; '.join(faits)}), puis bloqué sur "
                    f"{echec[:200]}")
        faits.append(f"(échec {echec[:120]})")
        plan = None
    enregistrer()
    utiles = [f for f in faits if not f.startswith("(échec")]
    return f"C'est fait dans {nom_aff}, en {len(utiles)} étapes : " + " ; ".join(utiles) + "."
