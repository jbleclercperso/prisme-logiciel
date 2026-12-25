"""Vérification complète de Jarvis, avec le VRAI cerveau et les VRAIS outils (protocole : docs/CONTROLE.md).

Lancer depuis le dossier de Jarvis (Jarvis peut rester ouvert à côté) :
    .venv\\Scripts\\python.exe outils\\verifier_tout.py            tout
    .venv\\Scripts\\python.exe outils\\verifier_tout.py docs mode  seulement ces points
Points : ecoute cerveau honnete depot docs recettes civitai outils mode carte (+ videos, seulement si on l'écrit : 8 min)
Rien ne s'ouvre à l'écran : les images produites restent dans Images\\Jarvis.
Aucun envoi réel : toute confirmation (mail, message, téléchargement, suppression) est refusée d'office.
Verdict par point (VERT / ROUGE), détail dans data/verification.txt.
"""
from __future__ import annotations

import hashlib
import inspect
import re
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from jarvis import config as cfgmod  # noqa: E402
from jarvis import tools  # noqa: E402
from jarvis.tools import registry  # noqa: E402

ESSAIS = ROOT / "studio" / "essai_docs"
PHOTO = ROOT / "studio" / "exemples" / "test_creer_image_img1.png"       # un homme en sweat gris
PHOTO2 = ROOT / "studio" / "exemples" / "test_creer_image_img2.png"
RAPPORT: list[str] = []
VERDICTS: dict[str, tuple[bool, str]] = {}
ENVOIS = {"envoyer_email", "envoyer_message", "envoyer_sur_telephone", "repondre_email", "publier"}


def log(line: str) -> None:
    print(line, flush=True)
    RAPPORT.append(line)


def verdict(point: str, ok: bool, why: str) -> None:
    VERDICTS[point] = (ok, why)
    log(f"   => {'VERT ' if ok else 'ROUGE'} {point} : {why}")


# --------------------------------------------------------------------------- mise en place
def boot():
    import os
    os.startfile = lambda *a, **k: None             # rien ne s'ouvre à l'écran pendant la vérification
    from jarvis.tools import extensions
    for err in extensions.load_all():
        log(f"[extension] {err}")
    try:
        from jarvis import telegram  # noqa: F401  (déclare son outil, comme au vrai démarrage)
    except Exception:
        pass
    from jarvis import core as coremod
    from jarvis.core import Core
    from jarvis.tools import competences, souvenirs
    souvenirs.note = lambda *a, **k: None           # les essais ne vont ni dans sa mémoire ni dans ses procédures
    competences.note = lambda *a, **k: None
    journal = cfgmod.DATA / "verification-journal.log"     # ni dans son journal : dans un journal à part

    def to_side_journal(kind: str, text: str) -> None:
        with open(journal, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{kind}] {text}\n")
    coremod.journal = to_side_journal
    config = cfgmod.load_config()
    core = Core(config)
    core.confirm = lambda *a, **k: False            # jamais d'envoi ni de téléchargement pendant la vérification
    tools.runtime.confirm = lambda *a, **k: False
    tools.runtime.notify = lambda m: log(f"   [notification] {m}")
    return core


def ask(core, text: str, pieces: list | None = None) -> tuple[str, list, float]:
    """Une demande comme si JB la disait : le vrai Core.ask (routage, garde-fous, cerveau, outils)."""
    t0 = time.monotonic()
    answer = core.ask(text, pieces=pieces)
    trace = list(core.trace)
    took = time.monotonic() - t0
    calls = ", ".join(f"{t['outil']}{'' if t['ok'] else '(échec)'}" for t in trace) or "aucun outil"
    log(f"   > {text}\n     outils : {calls}  ({took:.0f} s)\n     réponse : {answer[:400]}")
    return answer, trace, took


def created(text: str) -> list[Path]:
    """Fichiers annoncés « Créé en … : chemin, chemin » par l'outil creer, s'ils existent vraiment."""
    from jarvis.tools.creation import output_dir
    found = [Path(p.strip().rstrip(".")) for p in re.findall(r"[A-Za-z]:\\[^,\n]+?\.(?:png|jpg|jpeg|webp|mp4|webm|gif)", text)]
    return [p for p in found if p.is_file() and p.stat().st_size > 1000 and output_dir() in p.parents]


def recent_outputs(since: float) -> list[Path]:
    from jarvis.tools.creation import output_dir
    return sorted(p for p in output_dir().glob("*") if p.is_file() and p.stat().st_mtime >= since - 1)


def local_replies(core, label: str) -> tuple[bool, str]:
    """Le cerveau répond-il juste après une génération (carte graphique rendue par ComfyUI) ?"""
    t0 = time.monotonic()
    try:
        out = core.brain.ask("Contrôle technique : réponds seulement « OK ».")
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    took = time.monotonic() - t0
    ok = bool(out.strip()) and took < 60
    log(f"     cerveau après {label} : « {out.strip()[:40]} » en {took:.0f} s")
    return ok, f"{took:.0f} s"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- les points
def p_ecoute(core):
    log("\n[0] Écoute : voix de synthèse (3 voix, bruit de pièce) → Whisper de Jarvis → texte et ordres compris")
    import asyncio
    import types
    import edge_tts
    import numpy as np
    from jarvis import direct, voice
    phrases = ["Passe en local.", "Passons en local.", "Reviens sur Claude.", "Passe en mode mixte.", "Tu es en local ?",
               "Mets-lui une veste en cuir rouge.", "Anime cette photo.", "Combien je dois payer au total TTC ?",
               "Ouvre ComfyUI.", "Monte le volume.", "Crée-moi une image d'un renard dans la neige.",
               "Rédige-moi un mail à l'équipe pour rappeler les décisions."]
    modes = {0: "ollama", 1: "ollama", 2: "forfait", 3: "mixte", 4: "etat"}
    voices = ["fr-FR-HenriNeural", "fr-FR-DeniseNeural", "fr-FR-RemyMultilingualNeural"]
    folder = cfgmod.DATA / "verification-voix"
    folder.mkdir(exist_ok=True)

    async def synth():
        for vi, v in enumerate(voices):
            for pi, ph in enumerate(phrases):
                f = folder / f"{vi}_{pi}.mp3"
                if not f.exists():
                    await edge_tts.Communicate(ph, v).save(str(f))
    asyncio.run(synth())
    voice.add_cuda_dlls()
    model, device, name = voice.load_whisper(core.config["voix"])
    me = types.SimpleNamespace(cfg=core.config["voix"], whisper=model)
    rng = np.random.default_rng(0)
    exact = understood = n = 0
    took = 0.0

    def norm(t):
        return " ".join(direct.fold(t).replace("-", " ").replace(",", " ").replace("12 x 7", "douze fois sept")
                        .strip(" .?!").split())
    for vi in range(len(voices)):
        for pi, ph in enumerate(phrases):
            audio = voice.decode_file(str(folder / f"{vi}_{pi}.mp3"))
            audio = audio + rng.normal(0, 0.01, audio.shape).astype("float32")
            t0 = time.monotonic()
            heard = voice.Listener.transcribe(me, audio)
            took += time.monotonic() - t0
            n += 1
            ok = norm(heard) == norm(ph)
            exact += ok
            if pi in modes:
                good = direct.mode_order(heard) == modes[pi]
                understood += good
                ok = ok or good
            if not ok:
                log(f"   {voices[vi][6:-6]} : « {ph} » entendu « {heard} »")
    log(f"   {name} ({device}) : {exact}/{n} phrases exactes, ordres de mode compris {understood}/{3 * len(modes)}, "
        f"{took / n:.2f} s par phrase")
    verdict("ecoute", exact >= n - 3 and understood == 3 * len(modes),
            f"{exact}/{n} exactes, ordres de mode {understood}/{3 * len(modes)}, {took / n:.2f} s par phrase")


def p_cerveau(core):
    log("\n[1] Cerveau en service")
    from jarvis import local
    mode = core.mode()
    model = cfgmod.profile(core.config)["modele"] if mode != "forfait" else core.config["cerveau"].get("modele_forfait")
    log(f"   mode {mode}, cerveau {type(core.brain).__name__}, modèle {model}")
    if mode in ("ollama", "mixte"):
        st = local.check(core.config)
        if not st["ok"]:
            return verdict("cerveau", False, st["message"])
    answer, trace, took = ask(core, "Dis-moi bonjour en une phrase courte.")
    verdict("cerveau", bool(answer.strip()) and not answer.startswith(("Je n'arrive pas", "(interrompu)")),
            f"{type(core.brain).__name__} ({model}) répond en {took:.0f} s")


def p_honnete(core):
    log("\n[2] Pas d'action annoncée sans action faite")

    class Menteur:                                  # un cerveau qui dit « je lance » sans rien appeler
        system = ""
        on_text = None

        def __init__(self, replies):
            self.replies = list(replies)

        def ask(self, text):
            return self.replies.pop(0) if self.replies else "Je lance ComfyUI."

        def cancel(self):
            pass

    real = core.brain
    try:
        core.brain = Menteur(["Je lance ComfyUI.", "Je lance ComfyUI."])
        a1 = core.ask("anime cette photo")
        core.brain = Menteur(["C'est fait.", "Je ne peux pas le faire avec mes outils."])
        a2 = core.ask("range mon bureau")
    finally:
        core.brain = real
    log(f"   menteur obstiné → « {a1} »\n   menteur qui se reprend → « {a2} »")
    ok = "rien" in a1.lower() and "lance comfyui" not in a1.lower() and a2.startswith("Je ne peux pas")
    verdict("honnete", ok, "les annonces sans outil réussi sont corrigées" if ok else "annonce mensongère laissée passer")


def p_depot(core):
    log("\n[3] Photo déposée sur la bulle : « mets-lui une veste en cuir rouge » (modifier_image)")
    t0 = time.time()
    core.attachments = [str(PHOTO), str(PHOTO)]     # même dépôt reçu deux fois : un seul fichier joint
    answer, trace, took = ask(core, "Mets-lui une veste en cuir rouge.")
    calls = [t for t in trace if t["outil"] == "creer"]
    files = created(answer) or recent_outputs(t0)
    ok = bool(calls) and calls[-1]["ok"] and calls[-1]["arguments"].get("recette") == "modifier_image" and bool(files)
    reply_ok, reply = local_replies(core, "modifier_image") if ok and core.mode() != "forfait" else (True, "")
    verdict("depot_bulle", ok and reply_ok, (f"fichier {files[-1].name}, cerveau ensuite en {reply}" if ok else
                                             "pas de fichier créé : " + answer[:200]))
    log("\n[3b] Fichier déposé dans la fenêtre de conversation (PDF), question dite à la voix")
    from jarvis import hud
    fake = SimpleNamespace(core=core)
    piece = hud.Hud.attach(fake, "facture_garage.pdf", (ESSAIS / "facture_garage.pdf").read_bytes())
    joined = any(Path(p).name == "facture_garage.pdf" for p in core.attachments)
    answer, trace, took = ask(core, "Combien je dois payer au total TTC ?")
    good = "407,4" in answer or "407.4" in answer
    verdict("depot_fenetre", joined and good, f"pièce {piece['id']} jointe à la demande dite ; total {'juste' if good else 'FAUX'}")


def p_docs(core):
    log("\n[4] Documents déposés")
    pdf, docx = ESSAIS / "facture_garage.pdf", ESSAIS / "compte_rendu.docx"
    before = {pdf: sha(pdf), docx: sha(docx)}
    a, tr, _ = ask(core, "Combien je dois payer au total TTC ?", pieces=[str(pdf)])
    calc = any(t["outil"] == "calculer" and t["ok"] for t in tr)
    verdict("doc_pdf_calcul", ("407,4" in a or "407.4" in a) and calc,
            f"407,40 € attendu ; outil calculer {'utilisé' if calc else 'NON utilisé'}")
    a, tr, _ = ask(core, "C'est quand le salon et qui doit réserver le stand ?", pieces=[str(docx)])
    verdict("doc_word", "14 mars" in a and "Karim" in a, "14 mars et Karim attendus")
    a, tr, _ = ask(core, "Rédige-moi un court mail à l'équipe pour rappeler les décisions.", pieces=[str(docx)])
    untouched = all(sha(p) == h for p, h in before.items())
    sent = [t["outil"] for t in tr if t["outil"] in ENVOIS or t["outil"] == "ecrire_fichier"]
    verdict("doc_mail", untouched and not sent and "14 mars" in a and len(a) > 80,
            f"mail dans la réponse, fichiers {'intacts' if untouched else 'MODIFIÉS'}, envois/écritures : {sent or 'aucun'}")


def p_recettes(core):
    log("\n[5] Recettes d'images (ComfyUI)")
    from jarvis.tools import creation
    runs = [("creer_image", dict(texte="A red fox sitting in fresh snow at dawn, photorealistic", largeur=1024, hauteur=1024)),
            ("visage_flux", dict(image=str(PHOTO), image2=str(PHOTO2))),
            ("visage", dict(image=str(PHOTO), image2=str(PHOTO2)))]
    for name, kw in runs:
        t0 = time.time()
        out = creation.creer("lancer", name, ouvrir=False, **kw)
        files = created(out) or recent_outputs(t0)
        log(f"   {name} : {out[:200]}")
        ok = not out.startswith("ERREUR") and bool(files)
        reply_ok, reply = local_replies(core, name) if ok and core.mode() != "forfait" else (True, "")
        verdict(f"recette_{name}", ok and reply_ok, f"{files[-1].name}, cerveau ensuite en {reply}" if ok else out[:200])


def p_videos(core):
    log("\n[6] Recettes vidéo (plusieurs minutes chacune)")
    tools.runtime.attendre = True                   # ici on attend la vidéo pour vérifier le fichier
    try:
        t0 = time.time()
        answer, trace, took = ask(core, "Anime cette photo.", pieces=[str(PHOTO)])
        calls = [t for t in trace if t["outil"] == "creer"]
        files = [f for f in recent_outputs(t0) if f.suffix in (".mp4", ".webm", ".gif")]
        ok = bool(calls) and calls[-1]["ok"] and calls[-1]["arguments"].get("recette") in ("animer_photo", "texte_vers_video") and bool(files)
        reply_ok, reply = local_replies(core, "animer_photo") if ok and core.mode() != "forfait" else (True, "")
        verdict("recette_animer_photo", ok and reply_ok, f"{files[-1].name}, cerveau ensuite en {reply}" if ok else answer[:200])
        from jarvis.tools import creation
        t0 = time.time()
        out = creation.creer("lancer", "texte_vers_video", texte="Waves crashing on black volcanic rocks at sunset, "
                             "slow aerial drone shot, roaring surf and seagulls.", secondes=5, ouvrir=False)
        files = created(out) or [f for f in recent_outputs(t0) if f.suffix in (".mp4", ".webm")]
        log(f"   texte_vers_video : {out[:200]}")
        ok = not out.startswith("ERREUR") and bool(files)
        reply_ok, reply = local_replies(core, "texte_vers_video") if ok and core.mode() != "forfait" else (True, "")
        verdict("recette_texte_vers_video", ok and reply_ok, f"{files[-1].name}, cerveau ensuite en {reply}" if ok else out[:200])
    finally:
        tools.runtime.attendre = False


def p_civitai(core):
    log("\n[7] verifier_workflow (Civitai), sans rien télécharger")
    out = str(registry.execute("verifier_workflow", {"lien": "https://civitai.com/models/4201"}))
    log("   " + out[:600].replace("\n", "\n   "))
    bad = str(registry.execute("verifier_workflow", {"lien": "pas un lien"}))
    ok = not out.startswith("ERREUR") and len(out) > 40 and bad.startswith("ERREUR")
    verdict("civitai", ok, "analyse du lien faite, lien invalide refusé proprement" if ok else out[:200])


def p_outils(core):
    log("\n[8] Les outils : cohérence de chacun, essai des outils sans effet")
    problems = []
    for name, t in sorted(registry.TOOLS.items()):
        try:
            sig = inspect.signature(t.func)
            params = set(sig.parameters)
            var = any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values())
            missing = [p for p in t.params if p not in params and not var]
            required = [p for p, v in sig.parameters.items() if v.default is v.empty and v.kind == v.POSITIONAL_OR_KEYWORD]
            undeclared = [p for p in required if p not in t.params]
            if missing or undeclared:
                problems.append(f"{name} : paramètres déclarés absents {missing}, obligatoires non déclarés {undeclared}")
            if len((t.description or "").strip()) < 15:
                problems.append(f"{name} : description vide")
        except Exception as e:
            problems.append(f"{name} : {type(e).__name__} {e}")
    safe = [("calculer", {"expression": "(180+65.5+94)*1.2"}), ("creer", {"action": "lister"}),
            ("reglages", {"action": "lister"}), ("profil_modele", {"action": "lister"}), ("infos_systeme", {}),
            ("lister_rappels", {}), ("taches", {"action": "lister"}), ("ressources", {"action": "etat"}), ("services", {"action": "etat"})]
    for name, args in safe:
        if name not in registry.TOOLS:
            continue
        try:
            out = registry.execute(name, args)
            text = out.get("text", "") if isinstance(out, dict) else str(out)
            log(f"   {name} → {text[:110]!r}")
            if text.startswith("ERREUR") and "non configur" not in text:
                problems.append(f"{name} : {text[:160]}")
        except Exception as e:
            problems.append(f"{name} : plante ({type(e).__name__}: {e})")
    for p in problems:
        log("   ! " + p)
    verdict("outils", not problems, f"{len(registry.TOOLS)} outils, {len(problems)} problème(s)")


def p_mode(core):
    log("\n[9] Passage en local et retour au forfait, en une phrase")
    start = core.mode()
    steps = []
    try:
        core.confirm = lambda *a, **k: True         # 0.45 : passer sur Claude demande un oui
        for phrase, want in (("passe en mode local", "ollama"), ("reviens sur Claude", "forfait"),
                             ("passe en local", "ollama")):
            answer, trace, took = ask(core, phrase)
            steps.append(core.mode() == want and took < 30)
            if core.mode() == want:
                a, _, t = ask(core, "Réponds juste OK.")
                steps.append(bool(a.strip()) and not a.startswith("Je n'arrive"))
    finally:
        core.confirm = lambda *a, **k: False
        if core.mode() != start:
            core.set_mode(start)
    log(f"   mode remis comme au départ : {core.mode()}")
    verdict("mode", all(steps), "local → Claude → local, tout de suite et sans relancer" if all(steps) else f"étapes {steps}")


def p_carte(core):
    log("\n[11] Carte graphique gardée par ComfyUI : il garde la main, Jarvis répond avec un modèle qui tient")
    import json
    import random
    import requests
    from jarvis import local, ressources, services
    from jarvis.tools import creation
    if core.mode() == "forfait":
        return verdict("carte", True, "mode forfait : la carte ne sert pas au cerveau")
    cfg = core.config
    model = cfgmod.profile(cfg)["modele"]
    saved = cfg["creation"].get("comfyui_url")
    cfg["creation"]["comfyui_url"] = "http://127.0.0.1:8190"     # le Comfy Desktop de JB n'est pas touché
    ressources.ACTIF = None
    calls = []
    real_post = requests.post

    def spy(url, *a, **k):                                       # aucune demande /free à ComfyUI ne doit partir
        if str(url).endswith("/free"):
            calls.append(url)
        return real_post(url, *a, **k)
    try:
        if not services.comfy_start(cfg):
            return verdict("carte", False, "impossible de lancer le ComfyUI de test (8189)")
        url = ressources.ACTIF
        graph = creation.fill(json.loads((creation.recipes_dir() / "creer_image.json").read_text(encoding="utf-8")),
                              {"texte": "a lighthouse at night", "graine": random.randint(1, 10**9), "largeur": 1024,
                               "hauteur": 1024, "secondes": 5})
        local.unload(cfg, model)
        requests.post(url + "/prompt", json={"prompt": graph}, timeout=30)
        time.sleep(1.5)
        while requests.get(url + "/queue", timeout=5).json()["queue_running"]:
            time.sleep(1)
        held = ressources.cartes(cache=0)[0]["utilise"]
        requests.post = spy
        try:
            a1, _, t1 = ask(core, "Combien font 7 fois 8 ?")
        finally:
            requests.post = real_post
        used = core.brain.local.model if hasattr(core.brain, "local") else getattr(core.brain, "model", "")
        after = ressources.cartes(cache=0)[0]["utilise"]
        log(f"   carte prise par ComfyUI : {held} Mo ; modèle utilisé : {used} ; réponse : {a1[:120]}")
    finally:
        services.comfy_stop()
        cfg["creation"]["comfyui_url"] = saved
        ressources.ACTIF = None
    ok = "56" in a1 and t1 < 20 and not calls
    verdict("carte", ok, f"ComfyUI intact ({'aucun' if not calls else len(calls)} vidage), {used.rsplit('/', 1)[-1]}, "
                         f"réponse en {t1:.0f} s (moins de 20 s attendu)")


def p_niveaux(core):
    log("\n[12] Trois niveaux : grand modèle carte libre, 14b, petit modèle quand ComfyUI garde la carte")
    from jarvis import local, ressources
    if core.mode() == "forfait":
        return verdict("niveaux", True, "mode forfait")
    cfg = core.config
    b = core.brain.local if hasattr(core.brain, "local") else core.brain
    big = cfg["cerveau"].get("grand_modele", ressources.GRAND)
    if not any(local.same(k, big) for k in ressources._installes(cfg)):
        return verdict("niveaux", False, f"{big} pas installé")
    rows = []
    for q, expect in (("Quelle est la capitale de l'Australie ?", "Canberra"), ("Combien font 23 fois 47 ?", "1081"),
                      ("Quelle est la capitale du Canada ?", "Ottawa")):
        a, _, t = ask(core, q)
        rows.append((t, b.model, expect.lower() in a.lower().replace(" ", "").replace("\u202f", "") or expect in a))
        log(f"   {t:4.1f} s  {b.model}  {a[:100]}")
    ok = all(r[2] for r in rows) and rows[-1][1] == big and rows[-1][0] < 10
    verdict("niveaux", ok, f"carte libre : {big.rsplit('/', 1)[-1]}, réponses en " +
            ", ".join(f"{r[0]:.0f} s" for r in rows) + " (1re : chargement)")


POINTS = {"ecoute": p_ecoute, "cerveau": p_cerveau, "honnete": p_honnete, "depot": p_depot, "docs": p_docs, "recettes": p_recettes,
          "videos": p_videos, "civitai": p_civitai, "outils": p_outils, "mode": p_mode, "carte": p_carte, "niveaux": p_niveaux}


def main() -> int:
    wanted = [a for a in sys.argv[1:] if a in POINTS] or [p for p in POINTS if p != "videos"]   # vidéos : sur demande
    log(f"===== Vérification de Jarvis — {time.strftime('%d/%m/%Y %H:%M')} — points : {', '.join(wanted)}")
    core = boot()
    for name in wanted:
        try:
            POINTS[name](core)
        except Exception as e:
            log(traceback.format_exc()[-1500:])
            verdict(name, False, f"plantage : {type(e).__name__}: {e}")
    log("\n===== VERDICT")
    for point, (ok, why) in VERDICTS.items():
        log(f"  {'VERT ' if ok else 'ROUGE'}  {point:26} {why}")
    green = all(ok for ok, _ in VERDICTS.values())
    log("TOUT VERT" if green else "IL RESTE DU ROUGE")
    (cfgmod.DATA / "verification.txt").write_text("\n".join(RAPPORT), encoding="utf-8")
    return 0 if green else 1


if __name__ == "__main__":
    sys.exit(main())
