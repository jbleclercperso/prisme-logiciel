"""« Annule ce que tu viens de faire » : chaque action réversible laisse de quoi la défaire. Les actions
sont regroupées par demande, pour qu'une seule phrase défasse tout ce qu'une demande a produit."""
from __future__ import annotations

import itertools
import shutil
import time
from pathlib import Path

from .. import config as _config
from .registry import runtime, tool

_rang = itertools.count(1)
_records: list[dict] = []           # {"demande", "quand", "quoi", "defaire" (fonction ou None)}
MAX_BACKUP = 200 * 2**20            # au-delà, on ne garde pas de copie de secours


def request_id() -> int:
    return int(getattr(runtime, "demande", 0) or 0)


def record(quoi: str, defaire=None) -> None:
    """Note une action faite. defaire = fonction sans argument qui la défait (None : irréversible)."""
    _records.append({"demande": request_id(), "quand": time.time(), "quoi": quoi, "defaire": defaire})
    del _records[:-300]


def juste_fait(age: float = 600.0) -> bool:
    """La demande d'avant (ou celle-ci) a-t-elle fait quelque chose de noté, et rien d'autre n'a été demandé depuis ?"""
    r = next((r for r in reversed(_records) if not r.get("annule")), None)
    return r is not None and request_id() - r["demande"] <= 1 and time.time() - r["quand"] < age


def backup(path: Path) -> Path | None:
    """Copie de secours d'un fichier ou dossier avant de le modifier ou de le jeter."""
    try:
        size = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        if size > MAX_BACKUP:
            return None
        dest = _config.DATA / "annulation" / f"{time.time_ns() // 10**6}-{next(_rang)}" / path.name      # deux « a.txt »
        dest.parent.mkdir(parents=True, exist_ok=True)      # jetés dans la même milliseconde : deux copies
        shutil.copytree(path, dest) if path.is_dir() else shutil.copy2(path, dest)
        return dest
    except OSError:
        return None


def restore(saved: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if saved.is_dir():
        shutil.copytree(saved, target, dirs_exist_ok=True)
    else:
        shutil.copy2(saved, target)


def remettre(saved: Path, target: Path) -> None:
    """Rend un fichier jeté ou déplacé, sans écraser ce qui a pris sa place entre-temps."""
    if target.exists():
        raise FileExistsError(f"un autre {target.name} est à sa place, je n'écrase rien")
    restore(saved, target)


def ramener(src: Path, dst: Path) -> None:
    """Défait un déplacement : même garde, et le dossier d'origine est refait s'il a disparu."""
    if src.exists():
        raise FileExistsError(f"un autre {src.name} est à sa place, je n'écrase rien")
    src.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(dst), str(src))


def discard(path: Path) -> None:
    """Retire ce que Jarvis a créé (à la corbeille si possible, sinon suppression simple)."""
    if not path.exists():
        return
    try:
        from send2trash import send2trash
        send2trash(str(path))
    except Exception:
        shutil.rmtree(path) if path.is_dir() else path.unlink()


def purge(days: int = 15) -> None:
    root = _config.DATA / "annulation"
    if root.is_dir():
        limit = time.time() - days * 86400
        for d in root.iterdir():
            try:
                if d.stat().st_mtime < limit:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


# ouvrir, montrer ou défiler ne compte pas : « range mes téléchargements », « ouvre-les », « annule ça » vise le rangement
_REGARDER = {"ouvrir_application", "ouvrir_fichier", "ouvrir_url", "recherche_navigateur", "fichier_recent", "geste", "numeros", "cliquer",
             "annuler", "carte_pc", "encadre_meteo", "encadre_agenda", "encadre_taches", "encadre_machine", "afficher"}
_faite: dict = {"demande": -9, "outil": ""}             # la dernière action réussie, même celles qui ne se défont pas (volume)


def noter_action(outil: str, args: dict | None) -> None:
    from ..gardes import a_agi
    if outil not in _REGARDER and a_agi(outil, args or {}, str(runtime.phrase or "")):
        _faite.update(demande=request_id(), outil=outil)


@tool("annuler",
      "Défait ce que Jarvis vient de faire : fichiers créés, modifiés, déplacés ou jetés, rendez-vous, tâches, "
      "contacts, informations mémorisées, règles et procédures ajoutés. Sans précision, annule tout ce qu'a "
      "produit la dernière demande. Ne peut pas annuler un e-mail envoyé, une commande PowerShell, ni la "
      "fermeture d'un logiciel : dans ce cas, le résultat le dit.",
      {"nombre": {"type": "integer", "description": "Optionnel : nombre d'actions à défaire, en partant de la "
                                                    "plus récente (au lieu de toute la dernière demande)."}})
def annuler(nombre: int = 0) -> str:
    current = request_id()
    past = [r for r in _records if r["demande"] != current and not r.get("annule")]
    if not past:
        return "Rien à annuler."
    if int(nombre) > 0:
        targets = past[-int(nombre):]
    else:
        last = past[-1]["demande"]
        if last < _faite["demande"] != current and current - _faite["demande"] <= 1:      # « annule ça » après « monte le son »
            return (f"ERREUR : ce qui vient d'être fait ({_faite['outil']}) ne s'annule pas ici : refais l'inverse avec le même outil. "
                    f"L'action notée d'avant est « {past[-1]['quoi']} » : ne la défais (nombre = 1) que s'il la nomme.")
        targets = [r for r in past if r["demande"] == last]
    done, kept = [], []
    for r in reversed(targets):
        if r["defaire"] is None:
            kept.append(r["quoi"])
            continue
        try:
            r["defaire"]()
            r["annule"] = True
            done.append(r["quoi"])
        except Exception as e:
            kept.append(f"{r['quoi']} ({type(e).__name__} : {e})")
    out = []
    if done:
        out.append("Annulé : " + " ; ".join(done) + ".")
    if kept:
        out.append("Impossible à annuler : " + " ; ".join(kept) + ".")
    return " ".join(out)


@tool("dernieres_actions", "Liste les dernières actions de Jarvis, en indiquant lesquelles peuvent être annulées.",
      {"nombre": {"type": "integer", "description": "Défaut 10."}})
def dernieres_actions(nombre: int = 10) -> str:
    items = _records[-max(1, int(nombre)):]
    if not items:
        return "Aucune action enregistrée depuis le lancement."
    return "\n".join(f"- {time.strftime('%H:%M', time.localtime(r['quand']))} {r['quoi']}"
                     + (" (annulée)" if r.get("annule") else "" if r["defaire"] else " (non annulable)")
                     for r in items)
