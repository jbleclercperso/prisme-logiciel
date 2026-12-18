"""Installe et mesure le moteur local de Jarvis sur ce PC.

Relève la carte graphique, la mémoire et la version d'Ollama ; installe Ollama s'il manque (installateur
officiel) ; télécharge les modèles candidats (outils/modeles-candidats.yaml) ; crée pour chacun la variante à
64 000 jetons de contexte exigée par Hermes ; mesure le délai du premier mot, le débit, l'appel d'outil et
l'occupation de la carte ; écrit data/local-rapport.txt.

  python outils/installer_local.py            tout (une cinquantaine de Go à télécharger)
  python outils/installer_local.py --court    un seul petit modèle, pour un essai rapide
  options : --modeles a,b   --profils generaliste,rapide   --sans-telechargement   --oui   --contexte 64000
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
import yaml  # noqa: E402

from jarvis import local  # noqa: E402
from jarvis.config import DATA, load_config  # noqa: E402

LINES: list[str] = []
QUESTION = "Explique en trois phrases, simplement, pourquoi le ciel est bleu."
TOOL = [{"type": "function", "function": {
    "name": "meteo", "description": "Donne la météo d'une ville.",
    "parameters": {"type": "object", "properties": {"ville": {"type": "string"}}, "required": ["ville"]}}}]


def say(text: str = "") -> None:
    print(text, flush=True)
    LINES.append(text)


def run(cmd: list[str], timeout: float = 30) -> str:
    try:
        flags = 0x08000000 if sys.platform == "win32" else 0
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags,
                             encoding="utf-8", errors="replace")
        return (out.stdout or out.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"(échec : {type(e).__name__})"


def gpu() -> list[dict]:
    """Cartes NVIDIA : nom, mémoire totale et occupée (Mo), pilote. Vide s'il n'y en a pas."""
    if not shutil.which("nvidia-smi"):
        return []
    out = run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version",
               "--format=csv,noheader,nounits"])
    cards = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 4 and parts[1].isdigit():
            cards.append({"nom": parts[0], "total": int(parts[1]), "occupe": int(parts[2]), "pilote": parts[3]})
    return cards


def machine(config: dict) -> None:
    import psutil
    say("== Machine ==")
    say(f"Système : {platform.platform()}")
    say(f"Processeur : {platform.processor() or platform.machine()} ({psutil.cpu_count(logical=False)} cœurs, "
        f"{psutil.cpu_count()} fils)")
    mem = psutil.virtual_memory()
    say(f"Mémoire : {mem.total / 2**30:.1f} Go, dont {mem.available / 2**30:.1f} Go libres")
    try:
        free = shutil.disk_usage(Path.home()).free / 2**30
        say(f"Disque (dossier personnel) : {free:.0f} Go libres")
    except OSError:
        pass
    cards = gpu()
    if not cards:
        say("Carte graphique NVIDIA : aucune vue par nvidia-smi (les modèles tourneront sur le processeur)")
    for c in cards:
        say(f"Carte graphique : {c['nom']}, {c['total']} Mo, {c['occupe']} Mo occupés avant les essais, "
            f"pilote {c['pilote']}")
    say()


def wait_program(seconds: float) -> str | None:
    end = time.time() + seconds
    while time.time() < end:
        exe = local.program()
        if exe:
            return exe
        time.sleep(3)
    return local.program()


def install_ollama() -> str | None:
    """Installe Ollama sous Windows : script officiel, puis, s'il n'a rien posé, l'installateur lancé en direct."""
    import os
    import tempfile
    say("Ollama absent : installation par le script officiel (ollama.com/install.ps1)…")
    out = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
               "irm https://ollama.com/install.ps1 | iex"], timeout=1800)
    for line in [ln for ln in out.splitlines() if ln.strip() and "#" not in ln][-6:]:
        say("  | " + line.strip()[:160])
    exe = wait_program(90)
    if exe:
        return exe
    say("Le script officiel n'a rien installé : téléchargement direct de OllamaSetup.exe…")
    setup = Path(tempfile.gettempdir()) / "OllamaSetup.exe"
    try:
        with requests.get("https://ollama.com/download/OllamaSetup.exe", stream=True, timeout=(15, 600)) as r:
            r.raise_for_status()
            with open(setup, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        say(f"  téléchargé : {setup.stat().st_size / 2**20:.0f} Mo")
        done = subprocess.run([str(setup), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"], timeout=1800)
        say(f"  installateur terminé (code {done.returncode})")
    except (OSError, requests.RequestException, subprocess.SubprocessError) as e:
        say(f"  échec : {type(e).__name__}: {e}")
    exe = wait_program(60)
    if not exe:
        for root in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
            for sub in ("Programs", ""):
                d = Path(root) / sub / "Ollama" if root else None
                if d:
                    say(f"  {d} : {'présent, ' + str(len(list(d.iterdir()))) + ' fichiers' if d.exists() else 'absent'}")
    return exe


def ensure_ollama(config: dict, install: bool) -> bool:
    say("== Ollama ==")
    exe = local.program()
    if not exe and install and sys.platform == "win32":
        exe = install_ollama()
    if not exe:
        say("Ollama n'est pas installé" + ("." if sys.platform == "win32" else
                                             " (installation automatique prévue sous Windows seulement)."))
        say("À faire : installer Ollama depuis https://ollama.com/download puis relancer ce script.")
        return False
    say(f"Programme : {exe}")
    say(f"Version du programme : {run([exe, '--version'])}")
    if not local.start(config, wait=40):
        say(f"Le service Ollama ne répond pas à {local.base(config)} : lancer Ollama depuis le menu Démarrer.")
        return False
    say(f"Service : répond à {local.base(config)}, version {local.version(config)}")
    names = local.models(config)
    say(f"Modèles déjà présents : {', '.join(names) or 'aucun'}")
    say()
    return True


def pull(config: dict, model: str) -> str:
    """Télécharge un modèle. Renvoie '' si tout va bien, sinon l'erreur."""
    t0, last = time.time(), 0.0
    try:
        with requests.post(local.base(config) + "/api/pull", json={"model": model, "stream": True}, stream=True,
                           timeout=(10, 600)) as r:
            if r.status_code >= 400:
                return f"refus {r.status_code} : {r.text[:150]}"
            for raw in r.iter_lines():
                if not raw:
                    continue
                ev = json.loads(raw)
                if ev.get("error"):
                    return str(ev["error"])[:200]
                if ev.get("total") and time.time() - last > 15:
                    last = time.time()
                    print(f"    {model} : {100 * ev.get('completed', 0) / ev['total']:.0f} % "
                          f"de {ev['total'] / 2**30:.1f} Go", flush=True)
    except (requests.RequestException, ValueError) as e:
        return f"{type(e).__name__}: {e}"
    print(f"    {model} : téléchargé en {time.time() - t0:.0f} s", flush=True)
    return ""


def chat(config: dict, model: str, messages: list, ctx: int | None, tools: list | None = None) -> dict:
    """Un échange en flux. Renvoie délai du premier mot, texte, appels d'outils et les mesures d'Ollama."""
    body = {"model": model, "messages": messages, "stream": True, "think": False, "keep_alive": "10m"}
    if ctx:
        body["options"] = {"num_ctx": ctx}
    if tools:
        body["tools"] = tools
    for attempt in range(2):
        t0 = time.time()
        first, text, calls, stats = None, "", [], {}
        with requests.post(local.base(config) + "/api/chat", json=body, stream=True, timeout=(10, 900)) as r:
            if r.status_code >= 400:
                err = r.text[:200]
                if "think" in err and "think" in body:      # modèle sans « réflexion » réglable
                    del body["think"]
                    continue
                return {"erreur": f"{r.status_code} : {err}"}
            for raw in r.iter_lines():
                if not raw:
                    continue
                ev = json.loads(raw)
                if ev.get("error"):
                    return {"erreur": str(ev["error"])[:200]}
                msg = ev.get("message") or {}
                if first is None and (msg.get("content") or msg.get("tool_calls")):
                    first = time.time() - t0
                text += msg.get("content") or ""
                calls += msg.get("tool_calls") or []
                if ev.get("done"):
                    stats = ev
        rate = stats.get("eval_count", 0) / (stats.get("eval_duration", 0) / 1e9) if stats.get("eval_duration") else 0
        return {"premier": first, "total": time.time() - t0, "texte": text.strip(), "appels": calls, "debit": rate,
                "chargement": stats.get("load_duration", 0) / 1e9, "jetons": stats.get("eval_count", 0),
                "consigne": stats.get("prompt_eval_count", 0)}
    return {"erreur": "réglage « think » refusé"}


def occupation(config: dict, model: str) -> str:
    """Où le modèle est chargé : part sur la carte, taille, fenêtre réellement chargée, mémoire de la carte."""
    for m in local.loaded(config):
        if local.same(m["nom"], model):
            part = 100 * m["carte"] / m["taille"] if m["taille"] else 0
            cards = gpu()
            card = f" ; carte : {cards[0]['occupe']} Mo occupés sur {cards[0]['total']}" if cards else ""
            where = "tout sur la carte" if part >= 99.5 else (f"{part:.0f} % sur la carte, le reste sur le processeur"
                                                              if part > 0 else "tout sur le processeur")
            return f"{m['taille'] / 2**30:.1f} Go chargés, {where}, fenêtre {m['contexte'] or '?'}{card}"
    return "modèle non chargé (occupation inconnue)"


def max_context(config: dict, model: str) -> int:
    try:
        info = requests.post(local.base(config) + "/api/show", json={"model": model}, timeout=30).json()
        return max([int(v) for k, v in (info.get("model_info") or {}).items() if k.endswith(".context_length")] or [0])
    except Exception:
        return 0


def variant_name(model: str, ctx: int) -> str:
    name = model.rsplit("/", 1)[-1]
    name = name if ":" in name else name + ":latest"
    return f"{name}-{ctx // 1000}k"


def measure(config: dict, profil: str, model: str, ctx_jarvis: int, ctx_hermes: int) -> dict:
    res = {"profil": profil, "modele": model, "ok": False}
    say(f"-- {model} (profil {profil}) --")
    local.unload_others(config)
    cold = chat(config, model, [{"role": "user", "content": QUESTION}], ctx_jarvis)
    if cold.get("erreur"):
        say(f"  ÉCHEC : {cold['erreur']}")
        return res
    warm = chat(config, model, [{"role": "user", "content": "Et pourquoi le coucher de soleil est-il rouge ? Deux phrases."}],
                ctx_jarvis)
    say(f"  Fenêtre de Jarvis ({ctx_jarvis}) : chargement {cold['chargement']:.1f} s ; premier mot à froid "
        f"{cold['premier'] or 0:.1f} s, à chaud {warm.get('premier') or 0:.2f} s ; débit {warm.get('debit') or cold['debit']:.0f} jetons/s")
    say(f"  Occupation : {occupation(config, model)}")
    say(f"  Français : {cold['texte'][:300]!r}")
    t = chat(config, model, [{"role": "user", "content": "Quel temps fait-il à Lyon ? Sers-toi de l'outil."}],
             ctx_jarvis, TOOL)
    calls = t.get("appels") or []
    good = any((c.get("function") or {}).get("name") == "meteo"
               and "lyon" in json.dumps((c.get("function") or {}).get("arguments") or {}).lower() for c in calls)
    say(f"  Appel d'outil : {'OUI' if good else 'NON'}"
        + ("" if good else f" ({t.get('erreur') or (t.get('texte') or '')[:100]!r})"))
    res.update(ok=True, premier=warm.get("premier") or 0, debit=warm.get("debit") or cold["debit"], outil=good)
    biggest = max_context(config, model)
    if biggest and biggest < ctx_hermes:
        say(f"  Variante {ctx_hermes} : IMPOSSIBLE, la fenêtre maximale de ce modèle est {biggest} (trop peu pour Hermes)")
        res["hermes"] = "impossible"
        say()
        return res
    name = variant_name(model, ctx_hermes)
    try:
        r = requests.post(local.base(config) + "/api/create", timeout=600, json={
            "model": name, "from": model, "parameters": {"num_ctx": ctx_hermes}, "stream": False})
        created = r.status_code < 400 and local.present(name, local.models(config))
        err = "" if created else r.text[:150]
    except requests.RequestException as e:
        created, err = False, f"{type(e).__name__}: {e}"
    if not created:
        say(f"  Variante {name} : ÉCHEC de création ({err})")
        say()
        return res
    local.unload_others(config)
    big = chat(config, name, [{"role": "user", "content": QUESTION}], None)
    if big.get("erreur"):
        say(f"  Variante {name} : créée, mais ne se charge pas ({big['erreur']})")
        res["hermes"] = "ne se charge pas"
    else:
        where = occupation(config, name)
        say(f"  Variante {name} : chargement {big['chargement']:.1f} s, premier mot {big['premier'] or 0:.1f} s, "
            f"débit {big['debit']:.0f} jetons/s")
        say(f"  Occupation à {ctx_hermes} : {where}")
        res.update(hermes="tout sur la carte" if "tout sur la carte" in where else
                   ("processeur seul" if "tout sur le processeur" in where else "DÉBORDE sur le processeur"),
                   variante=name, debit_hermes=big["debit"])
    local.unload(config, name)
    say()
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Installe et mesure le moteur local de Jarvis.")
    ap.add_argument("--court", action="store_true", help="un seul petit modèle (essai rapide)")
    ap.add_argument("--modeles", default="", help="liste de modèles séparés par des virgules")
    ap.add_argument("--profils", default="", help="ne traiter que ces profils")
    ap.add_argument("--sans-telechargement", action="store_true")
    ap.add_argument("--sans-installation", action="store_true", help="ne pas installer Ollama s'il manque")
    ap.add_argument("--oui", action="store_true", help="ne rien demander")
    ap.add_argument("--contexte", type=int, default=0, help="fenêtre des variantes (défaut : celle du fichier, 64000)")
    args = ap.parse_args()
    config = load_config()
    plan = yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))
    ctx_hermes = args.contexte or int(plan.get("contexte_hermes", 64000))
    ctx_jarvis = int(plan.get("contexte_jarvis", 16384))
    if args.modeles:
        todo = [("choisi", m.strip(), 0.0) for m in args.modeles.split(",") if m.strip()]
    elif args.court:
        todo = [("essai court", m, 0.0) for m in plan.get("court", [])]
    else:
        keep = [p.strip() for p in args.profils.split(",") if p.strip()]
        todo = [(profil, c["modele"], float(c.get("taille_go", 0))) for profil, items in plan["candidats"].items()
                if not keep or profil in keep for c in items]
    say(f"Rapport du moteur local de Jarvis — {time.strftime('%d/%m/%Y %H:%M')}"
        + (" — ESSAI COURT" if args.court else ""))
    say()
    machine(config)
    results: list[dict] = []
    code = 0
    try:
        if not ensure_ollama(config, install=not args.sans_installation):
            code = 2
        else:
            names = local.models(config)
            missing = [(p, m, g) for p, m, g in todo if not local.present(m, names)]
            if missing and not args.sans_telechargement:
                total = sum(g for _, _, g in missing)
                say(f"== Téléchargements : {len(missing)} modèles" + (f", environ {total:.0f} Go" if total else "") + " ==")
                if not args.oui and not args.court and sys.stdin and sys.stdin.isatty():
                    if input("Continuer ? (o/n) ").strip().lower() not in ("o", "oui", "y", ""):
                        say("Téléchargements refusés : seuls les modèles déjà présents sont mesurés.")
                        missing = []
                for _, m, _ in missing:
                    err = pull(config, m)
                    say(f"  {m} : {'téléchargé' if not err else 'ÉCHEC — ' + err}")
                say()
            names = local.models(config)
            say("== Mesures ==")
            for profil, m, _ in todo:
                if not local.present(m, names):
                    say(f"-- {m} (profil {profil}) : absent, non mesuré --")
                    say()
                    results.append({"profil": profil, "modele": m, "ok": False})
                    continue
                try:
                    results.append(measure(config, profil, m, ctx_jarvis, ctx_hermes))
                except Exception as e:
                    say(f"  ÉCHEC pendant la mesure : {type(e).__name__}: {e}")
                    say()
                    results.append({"profil": profil, "modele": m, "ok": False})
            local.unload_others(config)
            say("== Résumé ==")
            say("profil | modèle | premier mot | débit | outil | à " + str(ctx_hermes))
            for r in results:
                if r["ok"]:
                    say(f"{r['profil']} | {r['modele']} | {r['premier']:.2f} s | {r['debit']:.0f} jetons/s | "
                        f"{'oui' if r['outil'] else 'NON'} | {r.get('hermes', 'non mesuré')}")
                else:
                    say(f"{r['profil']} | {r['modele']} | non mesuré")
            say()
            say("Le choix des modèles se fait d'après ce rapport (qualité du français à lire dans les réponses "
                "ci-dessus) ; rien n'a été changé dans config.yaml.")
            if not any(r["ok"] for r in results):
                code = 3
    finally:
        DATA.mkdir(exist_ok=True)
        (DATA / "local-rapport.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
        print(f"\nRapport écrit : {DATA / 'local-rapport.txt'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
