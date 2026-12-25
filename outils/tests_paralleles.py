"""Lance des fichiers de tests chacun dans son programme, trois à la fois : python outils/tests_paralleles.py "tests/test_045_*.py"
Un fichier en échec est rejoué seul : les mesures de vitesse souffrent du voisinage, un vrai défaut échoue deux fois."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DELAI = 420


def _env() -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "JARVIS_FIGE_S": str(DELAI // 4)}
    if os.name == "nt":
        env["PYTHONPATH"] = os.pathsep.join(x for x in (str(RACINE / "outils" / "essais"), os.environ.get("PYTHONPATH", "")) if x)
    return env


def lancer(f: Path) -> tuple[int, str, float]:
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, "-u", str(f)], cwd=str(RACINE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                           timeout=DELAI, env=_env(), stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, time.time() - t0
    except subprocess.TimeoutExpired as e:
        sortie = e.stdout or b""
        return -1, (sortie.decode("utf-8", "replace") if isinstance(sortie, bytes) else sortie) + f"\nfigé : arrêté après {DELAI} s", time.time() - t0


def main(motifs: list[str]) -> int:
    fichiers = sorted({f for m in motifs for f in RACINE.glob(m)})
    if not fichiers:
        print(f"aucun test pour {motifs}")
        return 1
    rates, figes = [], {}
    with ThreadPoolExecutor(3) as groupe:
        for f, (code, sortie, duree) in zip(fichiers, groupe.map(lancer, fichiers)):
            print(f"[{'OK' if code == 0 else 'à revoir'}] {f.name} ({duree:.0f} s)", flush=True)
            if code:
                rates.append(f)
                if code == -1:
                    figes[f] = (code, sortie, duree)
    echecs = 0
    for f in rates:
        code, sortie, duree = figes.get(f) or lancer(f)     # figé : le rejouer coûterait sept minutes pour rien
        echecs += code != 0
        print(f"\n=== {f.name}, rejoué seul : {'OK' if code == 0 else f'ÉCHEC (code {code})'} ({duree:.0f} s)", flush=True)
        if code:
            print("\n".join(sortie.splitlines()[-80:]), flush=True)
    print(f"\n{len(fichiers) - echecs} / {len(fichiers)} fichiers de tests passent.")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:] or ["tests/test_045_*.py"]))
