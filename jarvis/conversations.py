"""Les conversations de Jarvis : historique gardé sur le disque, plusieurs conversations, reprise.

Un fichier par conversation dans data/conversations/. Tout ce qui se dit (voix, clavier, fenêtre) va dans la
conversation ouverte. Changer de conversation remet le cerveau à zéro et lui glisse, à la demande suivante,
les derniers échanges de celle qu'on reprend : cela marche avec tous les cerveaux (forfait, local, mixte).
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time

from . import config as _config

GARDES = ("vous", "jarvis", "notification")
REPRISE_APRES = 12 * 3600       # au lancement : au-delà de ce silence, une conversation neuve
REPRISE_ECHANGES = 8            # messages rappelés au cerveau quand on reprend une conversation
MAX_MESSAGES = 2000


def _dir():
    return _config.DATA / "conversations"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _title(text: str) -> str:
    text = " ".join(str(text).split())
    text = re.sub(r"\s*📎.*$", "", text)
    return (text[:48].rstrip() + "…") if len(text) > 49 else text


class Store:
    def __init__(self, core=None):
        self.core = core
        self.lock = threading.RLock()
        self.current = ""
        self._conv: dict | None = None
        _dir().mkdir(parents=True, exist_ok=True)
        last = self._state().get("courante", "")
        conv = self._load(last) if last else None
        if conv and time.time() - self._path(last).stat().st_mtime < REPRISE_APRES:
            self.current, self._conv = last, conv
            if core is not None:                        # 22/12 : le cerveau reprend le fil après un redémarrage
                try:
                    core.preface = self.resume_block(conv)
                except Exception as e:
                    print(f"[conversations] reprise : {type(e).__name__}: {e}")
        else:
            self.new(reset=False)
        if core is not None:
            core.observers.append(self.record)

    # --- fichiers ------------------------------------------------------------
    def _path(self, cid: str):
        return _dir() / f"{cid}.json"

    def _state(self) -> dict:
        try:
            return json.loads((_dir() / "etat.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _load(self, cid: str) -> dict | None:
        if not re.fullmatch(r"[0-9a-z-]{6,40}", cid or ""):
            return None
        try:
            conv = json.loads(self._path(cid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return conv if isinstance(conv, dict) and isinstance(conv.get("messages"), list) else None

    def _save(self, conv: dict) -> None:
        conv["maj"], conv["ts"] = _now(), time.time()
        _config.ecrire_texte(self._path(conv["id"]), json.dumps(conv, ensure_ascii=False))

    def _set_current(self, conv: dict) -> None:
        self.current, self._conv = conv["id"], conv
        (_dir() / "etat.json").write_text(json.dumps({"courante": conv["id"]}), encoding="utf-8")

    # --- ce qui se dit ---------------------------------------------------------
    def record(self, kind: str, text: str) -> None:
        if kind not in GARDES or not str(text).strip():
            return
        from .accords import masquer
        text = masquer(text)
        with self.lock:
            conv = self._conv
            if conv is None:
                return
            conv["messages"].append({"r": kind, "t": str(text), "h": _now()})
            del conv["messages"][:-MAX_MESSAGES]
            if not conv.get("titre") and kind == "vous":
                conv["titre"] = _title(text)
            try:
                self._save(conv)
            except OSError as e:
                print(f"[conversations] {type(e).__name__}: {e}")

    # --- gestion -----------------------------------------------------------------
    def listing(self, query: str = "") -> list[dict]:
        q = query.strip().lower()
        out = []
        for path in _dir().glob("*.json"):
            if path.name == "etat.json":
                continue
            conv = self._load(path.stem)
            if conv is None:
                continue
            msgs = conv["messages"]
            if q and q not in str(conv.get("titre", "")).lower() \
                    and not any(q in str(m.get("t", "")).lower() for m in msgs):
                continue
            if not msgs and conv["id"] != self.current:
                continue                                    # conversation ouverte puis laissée vide
            last = next((m["t"] for m in reversed(msgs) if m.get("r") == "jarvis"), "")
            out.append({"id": conv["id"], "titre": conv.get("titre") or "Nouvelle conversation",
                        "maj": conv.get("maj", ""), "ts": conv.get("ts", 0), "n": len(msgs), "apercu": " ".join(last.split())[:90],
                        "courante": conv["id"] == self.current})
        return sorted(out, key=lambda c: (c["ts"], c["maj"]), reverse=True)

    def get(self, cid: str = "") -> dict | None:
        with self.lock:
            if not cid or cid == self.current:
                return self._conv
            return self._load(cid)

    def new(self, titre: str = "", reset: bool = True) -> dict:
        with self.lock:
            if self._conv is not None and not self._conv["messages"] and not titre:
                return self._conv                           # déjà une conversation vide : on la garde
            conv = {"id": time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2), "titre": _title(titre),
                    "cree": _now(), "maj": _now(), "messages": []}
            self._save(conv)
            self._set_current(conv)
        if reset:
            self._brain(conv, resume=False)
        return conv

    def open(self, cid: str) -> dict | None:
        with self.lock:
            if cid == self.current:
                return self._conv
            conv = self._load(cid)
            if conv is None:
                return None
            self._set_current(conv)
        self._brain(conv, resume=True)
        return conv

    def rename(self, cid: str, titre: str) -> bool:
        with self.lock:
            conv = self.get(cid)
            if conv is None or not titre.strip():
                return False
            conv["titre"] = " ".join(titre.split())[:80]
            self._save(conv)
            return True

    def delete(self, cid: str) -> bool:
        with self.lock:
            if self._load(cid) is None:
                return False
            self._path(cid).unlink(missing_ok=True)
            current = cid == self.current
            if current:
                self._conv = None
        if current:
            rest = self.listing()
            if rest and self.open(rest[0]["id"]) is not None:
                return True
            self.new()
        return True

    # --- le cerveau suit ---------------------------------------------------------
    def resume_block(self, conv: dict) -> str:
        """Les derniers échanges d'une conversation reprise, pour remettre le cerveau dans le fil."""
        msgs = [m for m in conv["messages"] if m.get("r") in ("vous", "jarvis")
                and not str(m.get("t", "")).startswith("[")][-REPRISE_ECHANGES:]
        if not msgs:
            return ""
        lines = [("Lui : " if m["r"] == "vous" else "Toi : ") + " ".join(str(m["t"]).split())[:500] for m in msgs]
        return ("[Il reprend la conversation « " + (conv.get("titre") or "sans titre") + " ». Derniers échanges :\n"
                + "\n".join(lines) + "\nContinue dans ce fil.]\n")

    def _brain(self, conv: dict, resume: bool) -> None:
        core = self.core
        if core is None:
            return
        block = self.resume_block(conv) if resume else ""

        def switch() -> None:
            try:
                core.reset()                                # attend la fin de la demande en cours
                core.preface = block
            except Exception as e:
                print(f"[conversations] {type(e).__name__}: {e}")
        threading.Thread(target=switch, daemon=True).start()
