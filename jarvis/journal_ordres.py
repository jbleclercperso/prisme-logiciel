"""Journal de CHAQUE ordre (20/12, demande de JB) : de quoi décider dans deux mois quel modèle garder.

Une ligne JSON par ordre dans data/journal-ordres.jsonl : l'ordre, la voie (ordre direct ou modèle), le modèle,
les temps (transcription, premier outil lancé, premiers mots, fin), les outils appelés (nom, instant, réussi ou
non), le début de la réponse, et l'état du PC à ce moment-là (RAM, VRAM, ComfyUI qui génère ou non, modèles
chargés et leur part sur la carte). Tout reste sur le PC. L'écriture se fait en fond : l'ordre n'attend jamais.

    python -m jarvis.journal_ordres            → bilan par modèle (justesse non jugée : temps et mémoire)
"""
from __future__ import annotations

import json
import threading
import time

FICHIER = "journal-ordres.jsonl"
CONFIG: dict | None = None          # donnée au démarrage (Core) : permet une mesure fraîche à chaque ordre


def _etat() -> dict:
    """État du PC : la dernière mesure du fil de surveillance (gratuite), complétée en direct si elle manque."""
    out: dict = {}
    try:
        from . import ressources
        d = dict(ressources.dernier or {})
        if CONFIG is not None:                  # mesure fraîche (en fond : l'ordre n'attend pas)
            try:
                d = ressources.snapshot(CONFIG, comfyui=True)
            except Exception:
                pass
        r = d.get("ram") or {}
        if r:
            out["ram_pct"] = round(r.get("pct", 0))
            out["ram_libre_go"] = round((r.get("total", 0) - r.get("utilise", 0)) / 1024, 1)
        for c in d.get("cartes") or []:
            out["vram_go"] = round(c.get("utilise", 0) / 1024, 1)
            out["vram_libre_go"] = round((c.get("total", 0) - c.get("utilise", 0)) / 1024, 1)
            out["gpu_pct"] = c.get("charge")
            break
        c = d.get("comfyui") or {}
        if c:
            out["comfyui"] = "génère" if c.get("en_cours") or c.get("en_attente") else "au repos"
        out["modeles"] = [f"{m['nom'].split('/')[-1]} {round(100 * m['carte'] / m['taille']) if m.get('taille') else 0}% carte"
                          for m in d.get("modeles") or []]
        out["mesure_il_y_a_s"] = round(time.time() - d["heure"], 1) if d.get("heure") else None
    except Exception:
        pass
    if "ram_pct" not in out:
        try:
            import psutil
            v = psutil.virtual_memory()
            out["ram_pct"], out["ram_libre_go"] = round(v.percent), round(v.available / 2**30, 1)
        except Exception:
            pass
    return out


def noter(c) -> None:
    """Écrit la ligne de l'ordre mesuré par le chronomètre `c` (en fond)."""
    if not getattr(c, "texte", ""):
        return
    fin = time.monotonic()

    def run():
        try:
            from .accords import masquer
            from .config import DATA
            e = c.ecoute or {}
            ligne = {
                "heure": time.strftime("%Y-%m-%d %H:%M:%S"),
                "ordre": masquer(c.texte)[:300],
                "voie": c.voie,
                "modele": getattr(c, "modele", ""),
                "transcription_s": round(e["transcription"], 2) if e.get("transcription") is not None else None,
                "ressenti_s": round(c.ressenti(), 2) if c.ressenti() is not None else None,   # fin de parole → 1er son
                "premier_outil_s": round(c.outils_detail[0][1], 2) if c.outils_detail else None,
                "premiers_mots_s": round(c.voix_debut - c.t0, 2) if c.voix_debut is not None else None,
                "reponse_s": round(getattr(c, "fin_reponse", fin) - c.t0, 2),
                "total_s": round(fin - c.t0, 2),
                "outils": [{"nom": n, "a_s": round(t, 2), "duree_s": round(d, 2), "ok": ok} for n, t, d, ok in c.outils_detail],
                "reponse": masquer(getattr(c, "reponse", "") or "")[:300],
                "etat": _etat(),
            }
            DATA.mkdir(exist_ok=True)
            with open(DATA / FICHIER, "a", encoding="utf-8") as f:
                f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        except Exception as ex:
            print(f"[journal des ordres] {type(ex).__name__}: {ex}")
    threading.Thread(target=run, daemon=True, name="journal-ordres").start()


def bilan(chemin=None) -> str:
    """Par modèle : nombre d'ordres, temps médians (premier outil, réponse), RAM / VRAM moyennes au moment de l'ordre."""
    import statistics as st
    from .config import DATA
    p = chemin or DATA / FICHIER
    try:
        L = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    except FileNotFoundError:
        return "Aucun ordre noté pour l'instant."
    g: dict = {}
    for x in L:
        g.setdefault(x.get("modele") or x.get("voie") or "?", []).append(x)

    def med(xs, k):
        v = [x[k] for x in xs if isinstance(x.get(k), (int, float))]
        return f"{st.median(v):.1f} s" if v else "—"
    out = [f"{len(L)} ordres notés."]
    for m, xs in sorted(g.items(), key=lambda kv: -len(kv[1])):
        ram = [x["etat"].get("ram_pct") for x in xs if x.get("etat", {}).get("ram_pct") is not None]
        vram = [x["etat"].get("vram_go") for x in xs if x.get("etat", {}).get("vram_go") is not None]
        out.append(f"- {m} : {len(xs)} ordres, premier outil {med(xs, 'premier_outil_s')}, réponse {med(xs, 'reponse_s')}, "
                   f"délai ressenti {med(xs, 'ressenti_s')}"
                   + (f", RAM {round(st.mean(ram))} %" if ram else "") + (f", VRAM {st.mean(vram):.1f} Go" if vram else ""))
    return "\n".join(out)


if __name__ == "__main__":
    print(bilan())
