"""Banc d'étalonnage vocal de Jarvis (20/12) : mêmes phrases, mêmes mesures, dans deux états du PC.

  banc_etalon.py mesure <étiquette> [tours]   dit les phrases par les haut-parleurs (voix Henri), lit data/console.log
  banc_etalon.py compare <étiq. A> <étiq. B>  tableau côte à côte (médianes)

Chaque mesure note l'état du PC : RAM, VRAM, ComfyUI qui génère ou non, modèles chargés dans Ollama.
Résultats : data/banc-etalon.jsonl (une ligne par phrase et par tour).
Le temps « réponse » est mesuré par le banc lui-même : de la fin de la phrase jouée à la première ligne « Jarvis > ».
"""
import asyncio, json, os, re, statistics, subprocess, sys, time, urllib.request

ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ICI, "data", "console.log")
OUT = os.path.join(ICI, "data", "banc-etalon.jsonl")
VOIX = os.path.join(ICI, "data", "banc-voix")
SORTIE = "Haut-parleurs (Realtek Speaker)"

PHRASES = [  # (catégorie, phrase, réponse juste si elle contient…)
    ("ordre", "Jarvis, ouvre mes téléchargements.", r"[Tt]éléchargement"),
    ("ordre", "Jarvis, affiche la RAM.", r"[Mm]émoire|RAM"),
    ("ordre", "Jarvis, affiche les cinq dossiers les plus volumineux.", r"models"),
    ("ordre", "Jarvis, combien font dix-sept fois vingt-trois ?", r"391"),
    ("ordre", "Jarvis, quelle heure est-il ?", r"\d+ ?h|heure"),
    ("appli", "Jarvis, ouvre le bloc-notes.", r"[Bb]loc|[Nn]otepad|ouvert"),
    ("appli", "Jarvis, ferme le bloc-notes.", r"[Bb]loc|[Nn]otepad|ferm"),
    ("question", "Jarvis, quelle est la capitale de l'Australie ?", r"Canberra"),
    ("question", "Jarvis, donne-moi une idée de repas rapide pour ce soir.", r"\w{4,}.*\w{4,}"),
    ("question", "Jarvis, explique-moi en une phrase ce qu'est la VRAM.", r"[Mm]émoire.*(carte|graphique|GPU)"),
    ("outil", "Jarvis, cherche les fichiers PDF dans mes documents.", r"PDF|pdf|fichier"),
    ("outil", "Jarvis, quel temps fait-il demain ?", r"°|degr|pluie|soleil|nuage|temps"),
]


def etat():
    e = {}
    try:
        import psutil
        vm = psutil.virtual_memory()
        e["ram"] = round(vm.percent)
        e["ram_libre_go"] = round(vm.available / 2**30, 1)
    except Exception:
        pass
    try:
        q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        u, t, g = [int(x) for x in q.split(",")[:3]]
        e["vram_go"], e["vram_tot"], e["gpu"] = round(u / 1024, 1), round(t / 1024, 1), g
    except Exception:
        pass
    comfy = []
    for port in (8188, 8189):
        try:
            d = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/queue", timeout=2))
            comfy.append(f"{port}:{'génère' if d.get('queue_running') else 'repos'}")
        except Exception:
            pass
    e["comfy"] = " ".join(comfy) or "éteint"
    try:
        d = json.load(urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=2))
        e["ollama"] = [m["name"].split("/")[-1] for m in d.get("models", [])]
    except Exception:
        e["ollama"] = "?"
    return e


def lire_depuis(pos):
    with open(LOG, "rb") as f:
        f.seek(pos)
        return f.read().decode("utf-8", "replace")


def nombre(motif, texte):
    m = re.search(motif, texte)
    return float(m.group(1)) if m else None


def mesure(etiq, tours=1):
    import edge_tts, pygame
    os.makedirs(VOIX, exist_ok=True)
    pygame.mixer.init(devicename=SORTIE)
    for tour in range(1, tours + 1):
        for cat, p, attendu in PHRASES:
            f = os.path.join(VOIX, re.sub(r"\W+", "_", p)[:60] + ".mp3")
            if not os.path.exists(f):
                asyncio.run(edge_tts.Communicate(p, "fr-FR-HenriNeural").save(f))
            avant = etat()
            pos = os.path.getsize(LOG)
            pygame.mixer.music.load(f)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.02)
            t0 = time.time()
            rep, txt = None, ""
            while time.time() - t0 < 90:
                txt = lire_depuis(pos)
                if re.search(r"^Jarvis > ", txt, re.M):
                    rep = round(time.time() - t0, 2)
                    break
                time.sleep(0.05)
            time.sleep(2.5)
            txt = lire_depuis(pos)
            chrono = (re.search(r"\[chrono\][^\n]*", txt) or [""])[0]
            dit = (re.search(r"^Vous > ([^\n]*)", txt, re.M) or [None, ""])[1]
            reponse = (re.search(r"^Jarvis > ([^\n]*)", txt, re.M) or [None, ""])[1]
            rec = {
                "etiq": etiq, "tour": tour, "cat": cat, "phrase": p, "heure": time.strftime("%Y-%m-%d %H:%M:%S"),
                "reponse_s": rep, "juste": bool(re.search(attendu, reponse)), "entendu": dit, "jarvis": reponse[:200],
                "fin_phrase": nombre(r"fin de phrase ([\d.]+)", chrono),
                "transcription": nombre(r"transcription ([\d.]+)", chrono),
                "direct": nombre(r"ordre direct ([\d.]+)", chrono),
                "cerveau": nombre(r"cerveau ([\d.]+)", chrono),
                "premiers_mots": nombre(r"premiers mots à ([\d.]+)", chrono),
                "modele": (re.search(r"qwen3-abliterated:\w+", txt) or [""])[0] or ("claude" if "[claude" in txt.lower() else ""),
                "froid": "FROID" in txt, "chrono": chrono[:300], "etat": avant,
            }
            with open(OUT, "a", encoding="utf-8") as o:
                o.write(json.dumps(rec, ensure_ascii=False) + "\n")
            e = avant
            print(f"{tour} {p[8:50]:42} | {str(rep):>5} s | {'juste' if rec['juste'] else 'FAUX ':5} | {rec['modele'] or 'direct':22} | RAM {e.get('ram')} % "
                  f"VRAM {e.get('vram_go')} Go | {e.get('comfy')} | {reponse[:60]}", flush=True)
            time.sleep(5)


def compare(a, b):
    lignes = [json.loads(l) for l in open(OUT, encoding="utf-8")]
    def med(etiq, p, cle):
        v = [r[cle] for r in lignes if r["etiq"] == etiq and r["phrase"] == p and r.get(cle) is not None]
        return round(statistics.median(v), 2) if v else None
    for etiq in (a, b):
        es = [r["etat"] for r in lignes if r["etiq"] == etiq]
        if es:
            print(f"{etiq} : RAM {statistics.median([e.get('ram', 0) for e in es])} %, "
                  f"VRAM {statistics.median([e.get('vram_go', 0) for e in es])} Go, {es[0].get('comfy')}")
    def just(etiq, p):
        v = [r["juste"] for r in lignes if r["etiq"] == etiq and r["phrase"] == p and "juste" in r]
        return f"{sum(v)}/{len(v)}" if v else "-"
    print(f"{'phrase':44} | {a[:14]:>14} | {b[:14]:>14} | transcr. A/B | juste A/B")
    for _, p, _ in PHRASES:
        print(f"{p[8:52]:44} | {str(med(a, p, 'reponse_s')):>14} | {str(med(b, p, 'reponse_s')):>14} | "
              f"{med(a, p, 'transcription')}/{med(b, p, 'transcription')} | {just(a, p)}/{just(b, p)}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "mesure":
        mesure(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    elif len(sys.argv) >= 4 and sys.argv[1] == "compare":
        compare(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
