"""Installe Hermes Agent sur ce PC et le relie à Jarvis.

1. Ollama en marche, modèle du profil choisi, variante à 64 000 jetons de contexte (exigée par Hermes) ;
2. Hermes Agent par son installateur officiel (hermesagent.com/install.ps1), s'il manque ;
3. sa configuration : modèle local d'Ollama (fournisseur « custom »), accords manuels, serveur API local avec
   une clé, serveur d'outils de Jarvis (MCP) ;
4. sa passerelle lancée, et relancée à chaque ouverture de session ;
5. un essai réel : une réponse, puis un outil de Jarvis appelé par Hermes ; rapport dans data/hermes-rapport.txt.

  python outils/installer_hermes.py
  options : --modele NOM   --secours a,b   --contexte 64000   --oui   --sans-installation   --leger (sans navigateur ni pilotage
            d'écran)   --outils-min (ne garder que terminal, fichiers et outils de Jarvis)
            --sans-demarrage-auto   --sans-essai   --delai 900
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
import yaml  # noqa: E402

from jarvis import hermes, local, mcp_serveur  # noqa: E402
from jarvis.config import DATA, load_config, profile  # noqa: E402

LINES: list[str] = []
INSTALL = "https://hermesagent.com/install.ps1"
GARDER = ("terminal", "file", "files", "code", "todo", "memory", "skills")     # --outils-min : ce qui reste


def say(text: str = "") -> None:
    print(text, flush=True)
    LINES.append(text)


def hx(args: list[str], timeout: float = 120) -> tuple[int, str]:
    """Une commande hermes, sans question posée. Renvoie (code, sortie)."""
    exe = hermes.program()
    if not exe:
        return 1, "commande hermes introuvable"
    env = dict(os.environ, HERMES_NONINTERACTIVE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NO_COLOR="1")
    try:
        out = subprocess.run([exe] + args, capture_output=True, text=True, timeout=timeout, env=env,
                             encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        return out.returncode, ((out.stdout or "") + (out.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return 1, f"(pas de réponse en {timeout:.0f} s)"
    except OSError as e:
        return 1, f"(échec : {type(e).__name__}: {e})"


def tail(text: str, n: int = 6) -> str:
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    return "\n".join("    " + ln[:200] for ln in lines[-n:])


# --------------------------------------------------------------------------- 1. modèle
def variant_name(model: str, ctx: int) -> str:
    name = model.rsplit("/", 1)[-1]
    name = name if ":" in name else name + ":latest"
    return f"{name}-{ctx // 1000}k"


def model_window(config: dict, model: str) -> tuple[int, int]:
    """(fenêtre maximale du modèle, fenêtre réglée dans ses paramètres) ; 0 = inconnue."""
    try:
        info = requests.post(local.base(config) + "/api/show", json={"model": model}, timeout=30).json()
    except Exception:
        return 0, 0
    biggest = max([int(v) for k, v in (info.get("model_info") or {}).items() if k.endswith(".context_length")] or [0])
    import re
    m = re.search(r"num_ctx\s+(\d+)", str(info.get("parameters") or ""))
    return biggest, int(m.group(1)) if m else 0


def ensure_model(config: dict, asked: str, ctx: int, spares: list[str] | None = None) -> str | None:
    """Le modèle que Hermes utilisera : la variante à grand contexte du modèle demandé. None = impossible.
    spares : modèles de secours, téléchargés et essayés dans l'ordre si la fenêtre du premier est trop petite."""
    say("== 1. Modèle local pour Hermes ==")
    if not local.start(config, wait=40):
        say(f"Ollama ne répond pas à {local.base(config)}. Lance d'abord Installer-local.bat.")
        return None
    name = (config.get("hermes") or {}).get("profil") or "generaliste"
    first = asked or profile(config, name)["modele"]
    say(f"Ollama {local.version(config)} ; modèle demandé : {first}"
        + ("" if asked else f" (profil « {name} » de config.yaml)"))
    for model in [first] + list(spares or []):
        names = local.models(config)
        if not local.present(model, names):
            if model == first:
                say(f"Ce modèle n'est pas téléchargé. Modèles présents : {', '.join(names) or 'aucun'}.")
                say("À faire : lancer Installer-local.bat, choisir les modèles d'après son rapport (config.yaml, "
                    "cerveau.profils), puis relancer ce script ; ou : Installer-hermes.bat --modele <nom d'un modèle présent>.")
                if not spares:
                    return None
                continue
            say(f"Modèle de secours {model} : téléchargement…")
            try:
                with requests.post(local.base(config) + "/api/pull", json={"model": model, "stream": True},
                                   stream=True, timeout=(15, 1800)) as r:
                    for _ in r.iter_lines():
                        pass
            except requests.RequestException as e:
                say(f"  échec : {type(e).__name__}: {e}")
            if not local.present(model, local.models(config)):
                say(f"  {model} : non téléchargé.")
                continue
        found = fit(config, model, ctx)
        if found:
            return found
    return None


def fit(config: dict, model: str, ctx: int) -> str | None:
    """La variante de ce modèle à la fenêtre exigée (créée au besoin), ou None si sa fenêtre maximale est trop petite."""
    biggest, current = model_window(config, model)
    if current >= ctx:
        say(f"{model} : fenêtre déjà de {current} jetons, utilisé tel quel.")
        return model
    if biggest and biggest < ctx:
        say(f"{model} : IMPOSSIBLE, sa fenêtre maximale est {biggest} jetons, Hermes en exige {ctx}.")
        return None
    variant = variant_name(model, ctx)
    if local.present(variant, local.models(config)):
        say(f"Variante {variant} déjà créée.")
        return variant
    try:
        r = requests.post(local.base(config) + "/api/create", timeout=600, json={
            "model": variant, "from": model, "parameters": {"num_ctx": ctx}, "stream": False})
        ok = r.status_code < 400 and local.present(variant, local.models(config))
        err = "" if ok else r.text[:150]
    except requests.RequestException as e:
        ok, err = False, f"{type(e).__name__}: {e}"
    if not ok:
        say(f"Variante {variant} : ÉCHEC de création ({err})")
        return None
    say(f"Variante {variant} créée ({ctx} jetons de contexte ; fenêtre maximale du modèle : {biggest or 'inconnue'}).")
    return variant


# --------------------------------------------------------------------------- 2. programme
def install_hermes(light: bool) -> bool:
    say(f"Hermes absent : installateur officiel ({INSTALL}), sans question. Plusieurs minutes…")
    if sys.platform != "win32":
        say("Installation automatique prévue sous Windows seulement. Ailleurs : voir hermesagent.com/docs.")
        return False
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not shell:
        say("PowerShell introuvable.")
        return False
    flags = "-NonInteractive" + (" -SkipBrowser -SkipComputerUse" if light else "")
    cmd = f"& ([scriptblock]::Create((irm {INSTALL}))) {flags}"
    t0 = time.time()
    # PSModulePath hérité d'un PowerShell 7 prive Windows PowerShell de ses commandes (Get-FileHash introuvable)
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    try:
        p = subprocess.Popen([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace")
        last = []
        for line in p.stdout:
            line = line.rstrip()
            if line.strip():
                print("    " + line[:200], flush=True)
                last = (last + [line])[-12:]
        code = p.wait(timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        say(f"  échec : {type(e).__name__}: {e}")
        return False
    say(f"  installateur terminé en {time.time() - t0:.0f} s (code {code})")
    if code != 0:
        LINES.extend("    " + ln[:200] for ln in last)
    return bool(hermes.program())


def ensure_program(install: bool, light: bool) -> bool:
    say()
    say("== 2. Hermes Agent ==")
    exe = hermes.program()
    if not exe and install:
        install_hermes(light)
        exe = hermes.program()
    if not exe:
        h = hermes.home()
        say(f"La commande hermes est introuvable (dossier attendu : {h}).")
        for d in (h, h / "bin"):
            say(f"  {d} : " + (", ".join(sorted(x.name for x in d.iterdir())[:30]) if d.exists() else "absent"))
        say("À faire : ouvrir PowerShell et coller la ligne d'installation de hermesagent.com/docs, puis relancer.")
        return False
    code, out = hx(["--version"], 60)
    say(f"Programme : {exe}")
    say(f"Version : {out.splitlines()[0][:120] if out else 'inconnue'}")
    say(f"Dossier de Hermes : {hermes.home()}")
    return True


# --------------------------------------------------------------------------- 3. configuration
def merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def wanted_config(config: dict, model: str, ctx: int) -> dict:
    """Ce que Jarvis écrit dans le config.yaml de Hermes (le reste n'est pas touché)."""
    return {
        "model": {"default": model, "provider": "custom", "base_url": local.base(config) + "/v1",
                  "context_length": ctx},
        "approvals": {"mode": "manual"},        # commande dangereuse : accord demandé à l'utilisateur, par Jarvis
        "mcp_servers": {"jarvis": {
            "url": mcp_serveur.url(config), "headers": {"Authorization": "Bearer ${API_SERVER_KEY}"},
            "timeout": 300, "connect_timeout": 20, "lazy": True, "enabled": True}},
    }


def upsert_env(path: Path, values: dict, keep: tuple = ()) -> dict:
    """Écrit CLE=valeur dans le .env de Hermes ; les clés de « keep » déjà remplies ne sont pas changées."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    current = hermes.read_env(path)
    final = {}
    for k, v in values.items():
        final[k] = current[k] if k in keep and current.get(k) else v
    seen = set()
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip().lstrip("# ").strip() if "=" in line else ""
        if k in final and not line.lstrip().startswith("#") and k not in seen:
            lines[i] = f"{k}={final[k]}"
            seen.add(k)
    lines += [f"{k}={v}" for k, v in final.items() if k not in seen]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return final


def configure(config: dict, model: str, ctx: int) -> str:
    """Écrit la configuration de Hermes. Renvoie la clé locale du serveur API."""
    say()
    say("== 3. Configuration de Hermes ==")
    h = hermes.home()
    path = h / "config.yaml"
    before = hermes.read_config(path)
    if path.exists():
        backup = h / "config.yaml.avant-jarvis"
        if not backup.exists():
            shutil.copy2(path, backup)
            say(f"Configuration d'origine gardée : {backup.name}")
    old = hermes.model_route(before)
    if before.get("model") and not old["local"]:
        say(f"Modèle d'avant : {old['fournisseur']} {old['modele']} (en ligne) → remplacé par le modèle local.")
    after = merge(before, wanted_config(config, model, ctx))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(after, allow_unicode=True, sort_keys=False), encoding="utf-8")
    env = upsert_env(h / ".env", {"API_SERVER_ENABLED": "true", "API_SERVER_KEY": secrets.token_hex(24),
                                  "HERMES_API_TIMEOUT": "1800"}, keep=("API_SERVER_KEY", "HERMES_API_TIMEOUT"))
    if len(env["API_SERVER_KEY"]) < 16:
        env = upsert_env(h / ".env", {"API_SERVER_KEY": secrets.token_hex(24)})
    route = hermes.model_route(after)
    say(f"Modèle : {route['modele']} par {route['adresse']} (fenêtre {ctx})")
    say("Accords : manuels (une commande dangereuse te sera demandée par Jarvis)")
    say(f"Serveur API : activé, clé locale de {len(env['API_SERVER_KEY'])} caractères dans {h / '.env'}")
    say(f"Outils de Jarvis : {mcp_serveur.url(config)} ({len(mcp_serveur.offered(config))} outils offerts)")
    if not route["local"]:
        say("ATTENTION, il reste dans la configuration de Hermes des réglages qui sortent du PC : "
            + ", ".join(route["en_ligne"]) + ". Jarvis demandera ton accord avant chaque envoi.")
    return env["API_SERVER_KEY"]


# --------------------------------------------------------------------------- 4. passerelle
def gateway(config: dict, at_login: bool) -> bool:
    say()
    say("== 4. Passerelle ==")
    if hermes.health(config):
        code, out = hx(["gateway", "restart"], 180)
        say(f"Passerelle déjà en marche : relancée pour prendre la configuration (code {code}).")
        if at_login:
            code, out = hx(["gateway", "install", "--no-start-now", "--start-on-login"], 180)
            say(f"Lancement à l'ouverture de session : {'installé' if code == 0 else 'ÉCHEC'}")
            if code != 0:
                say(tail(out))
    else:
        args = ["gateway", "install", "--start-now", "--start-on-login" if at_login else "--no-start-on-login"]
        code, out = hx(args, 240)
        say(f"hermes {' '.join(args)} : code {code}")
        if code != 0 or not out:
            say(tail(out))
    if not hermes._wait_health(config, 90):
        say("La passerelle ne répond pas encore : lancement direct…")
        hermes.start(config, wait=90)
    up = hermes.health(config)
    say(f"Passerelle : {'répond à ' + hermes.base(config) if up else 'NE RÉPOND PAS à ' + hermes.base(config)}")
    if not up:
        code, out = hx(["gateway", "status"], 60)
        say(tail(out, 12))
        log = hermes.home() / "logs" / "gateway.log"
        if log.exists():
            say(f"Fin de {log} :")
            say(tail(log.read_text(encoding="utf-8", errors="replace"), 25))
    return up


def api_get(config: dict, path: str):
    try:
        r = requests.get(hermes.base(config) + path, headers=hermes._headers(), timeout=20)
        return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else None)
    except (requests.RequestException, ValueError) as e:
        return 0, f"{type(e).__name__}: {e}"


def toolsets(config: dict, minimal: bool) -> None:
    code, data = api_get(config, "/v1/capabilities")
    feats = (data or {}).get("features") if isinstance(data, dict) else None
    say(f"Clé acceptée par le serveur API : {'oui' if code == 200 else f'NON (réponse {code})'}"
        + (f" ; accords par l'API : {'oui' if (feats or {}).get('run_approval') else 'non annoncé'}"
           if isinstance(feats, dict) else ""))
    code, data = api_get(config, "/v1/toolsets")
    sets = data if isinstance(data, list) else (data or {}).get("toolsets") or (data or {}).get("data") or [] \
        if isinstance(data, (dict, list)) else []
    on = [s for s in sets if isinstance(s, dict) and s.get("enabled")]
    count = sum(len(s.get("tools") or []) for s in on)
    say(f"Groupes d'outils de Hermes actifs : {len(on)} ({count} outils) : " + ", ".join(str(s.get('name')) for s in on))
    mine = [s for s in on if "jarvis" in str(s.get("name"))]
    say("Outils de Jarvis vus par Hermes : " + (f"{sum(len(s.get('tools') or []) for s in mine)}" if mine else
                                               "pas dans cette liste (vérifié par l'essai plus bas)"))
    if not minimal or not on:
        return
    drop = [str(s["name"]) for s in on if str(s.get("name")) not in GARDER and not str(s.get("name")).startswith("mcp")]
    path = hermes.home() / "config.yaml"
    cfg = hermes.read_config(path)
    cfg = merge(cfg, {"agent": {"disabled_toolsets": sorted(set((cfg.get("agent") or {}).get("disabled_toolsets") or []) | set(drop))}})
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    code, out = hx(["gateway", "restart"], 180)
    up = hermes._wait_health(config, 90) or hermes.start(config, wait=90)
    say(f"Outils réduits (--outils-min) : {len(drop)} groupes coupés, restent "
        + ", ".join(str(s['name']) for s in on if str(s['name']) not in drop)
        + f" ; passerelle relancée : {'oui' if up else 'NON'}")


# --------------------------------------------------------------------------- 5. essai réel
def trial(config: dict, model: str, limit: float) -> tuple[bool, bool]:
    """Un tour complet : une réponse, puis un outil de Jarvis appelé par Hermes. (réponse, outil)."""
    say()
    say("== 5. Essai réel ==")
    try:
        freed = local.unload_others(config, keep=model)
        if freed:
            say(f"Modèles retirés de la mémoire pour laisser la place : {', '.join(freed)}")
    except Exception:
        pass
    seen: list[str] = []

    def follow(event: dict) -> None:
        if event.get("event") in ("tool.started", "approval.request", "run.failed"):
            seen.append(f"{event.get('event')}:{event.get('tool') or event.get('error') or ''}")
            print(f"    … {seen[-1][:120]}", flush=True)

    stamp = time.strftime("%H%M%S")
    res = hermes.run(config, "Réponds par le seul mot : prêt.", on_event=follow, session=f"jarvis-essai-{stamp}",
                     instructions=hermes.instructions(config), timeout=limit)
    first = res["ok"]
    say(f"Réponse simple : {'OK' if first else 'ÉCHEC'} en {res['duree']:.0f} s ({res['etat']}) : "
        f"{(res['texte'] or res['erreur'])[:160]!r} ; modèle servi : {res['modele'] or 'non indiqué'}")
    if not first:
        return False, False
    del mcp_serveur.calls[:]
    res = hermes.run(config, "Appelle l'outil infos_systeme de Jarvis (serveur MCP jarvis, sans argument), puis dis en une phrase "
                             "combien de mémoire vive est utilisée sur ce PC.",
                     on_event=follow, session=f"jarvis-essai-{stamp}-b", instructions=hermes.instructions(config),
                     timeout=limit)
    used = any(c["outil"] == "infos_systeme" for c in mcp_serveur.calls)
    say(f"Outil de Jarvis appelé par Hermes : {'OUI' if used else 'NON'} en {res['duree']:.0f} s ({res['etat']}) ; "
        f"outils utilisés : {', '.join(res['outils']) or 'aucun'} ; réponse : {(res['texte'] or res['erreur'])[:160]!r}")
    try:
        where = [f"{m['nom']} : {m['carte'] / 2**30:.1f} Go sur la carte sur {m['taille'] / 2**30:.1f} Go, "
                 f"fenêtre {m['contexte']}" for m in local.loaded(config)]
        say("Occupation pendant l'essai : " + (" ; ".join(where) or "aucun modèle en mémoire"))
    except Exception:
        pass
    return first, used


def main() -> int:
    ap = argparse.ArgumentParser(description="Installe Hermes Agent et le relie à Jarvis.")
    ap.add_argument("--modele", default="", help="modèle Ollama à donner à Hermes (défaut : profil hermes.profil)")
    ap.add_argument("--secours", default="", help="modèles de secours si la fenêtre du premier est trop petite (a,b)")
    ap.add_argument("--contexte", type=int, default=0, help="fenêtre exigée (défaut : hermes.contexte, 64000)")
    ap.add_argument("--oui", action="store_true", help="ne rien demander")
    ap.add_argument("--sans-installation", action="store_true", help="ne pas installer Hermes s'il manque")
    ap.add_argument("--leger", action="store_true", help="installer sans navigateur ni pilotage d'écran")
    ap.add_argument("--outils-min", action="store_true", help="ne garder que terminal, fichiers et outils de Jarvis")
    ap.add_argument("--sans-demarrage-auto", action="store_true", help="ne pas relancer la passerelle à l'ouverture de session")
    ap.add_argument("--sans-essai", action="store_true")
    ap.add_argument("--delai", type=float, default=900, help="secondes au plus par essai")
    args = ap.parse_args()
    config = load_config()
    ctx = args.contexte or int((config.get("hermes") or {}).get("contexte") or 64000)
    code = 1
    try:
        say(f"Installation de Hermes Agent pour Jarvis — {time.strftime('%d/%m/%Y %H:%M')}")
        say()
        model = ensure_model(config, args.modele.strip(), ctx, [m.strip() for m in args.secours.split(",") if m.strip()])
        if not model:
            return 1
        if not hermes.program() and not args.sans_installation and not args.oui:
            if input("\nHermes Agent va être téléchargé et installé (installateur officiel). Continuer ? (o/n) > "
                     ).strip().lower() not in ("o", "oui", "y"):
                say("Arrêt à ta demande : rien n'a été installé.")
                return 1
        if not ensure_program(not args.sans_installation, args.leger):
            return 1
        secret = configure(config, model, ctx)
        served = mcp_serveur.start(config, secret=secret)       # ouvert pendant l'installation : Hermes y lit les outils
        if not served:
            say(f"Le serveur d'outils de Jarvis n'a pas pu s'ouvrir sur le port {mcp_serveur.port(config)} "
                "(Jarvis est peut-être lancé : c'est alors lui qui répond à Hermes).")
        if not gateway(config, not args.sans_demarrage_auto):
            return 1
        toolsets(config, args.outils_min)
        code = 0
        if not args.sans_essai:
            first, used = trial(config, model, args.delai)
            code = 0 if first else 1
            say()
            say("RÉSULTAT : " + ("Hermes répond et se sert des outils de Jarvis." if first and used else
                                 "Hermes répond, mais n'a pas appelé l'outil de Jarvis demandé (à revoir : modèle "
                                 "trop petit, ou outils non vus)." if first else
                                 "Hermes est installé mais n'a pas répondu à l'essai."))
        return code
    finally:
        DATA.mkdir(exist_ok=True)
        (DATA / "hermes-rapport.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8")
        print(f"\nRapport écrit : {DATA / 'hermes-rapport.txt'}")


if __name__ == "__main__":
    sys.exit(main())
