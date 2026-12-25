"""« Teste mes modèles » (0.45) : lequel des modèles DÉJÀ installés répond le mieux, sur ce PC, en français ?

Chaque modèle de conversation d'Ollama reçoit les mêmes questions (tests/banc_questions.py) et quelques ordres en
plusieurs étapes (tests/banc_croise.py). Les OUTILS SONT SIMULÉS : rien n'est ouvert, envoyé, déplacé ni cherché.
On note la justesse, le premier mot, les jetons par seconde, la place sur la carte, les réponses vides ou chinoises.
Rien n'est téléchargé, rien n'est réglé sans un oui. Durée bornée (cerveau.essai_minutes, 25 min). Refusé pendant une
génération de ComfyUI ; s'il se met à générer, l'essai s'arrête. À la fin, quoi qu'il arrive, les modèles qui
étaient chargés le sont de nouveau.

  Essai-modeles.bat                                  tout, puis « Appliquer ? (o/n) »
  python outils/essai_modeles.py --modeles a,b       seulement ceux-là      --minutes 10     --court (4 questions)
  python outils/essai_modeles.py --voix              lancé par Jarvis : pas de question à l'écran

Résultats : data/essai-modeles.txt (tableau) et data/essai-modeles.json.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import os
import re
import statistics as st
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT / "tests"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis import config as _config  # noqa: E402
from jarvis import local, ressources  # noqa: E402

ORDRES = ["ambiance", "capture_paint", "tva_fichier", "mail_reponse", "web_calcul"]    # extrait du banc croisé
COURT = ["capitale", "calcul_tete", "volume_oral", "bitcoin"]
A_LIRE = ["conseil", "explique_simple", "opinion"]        # réponses gardées en entier : le français se juge en lisant, pas en pour cent
LIMITE_QUESTION, LIMITE_ORDRE = 45, 90          # secondes au plus par question, par ordre
CHINOIS = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
VIDE = re.compile(r"^\W*$|^je n'ai pas compris\. redis", re.I)


def _f(nom: str) -> Path:
    return _config.DATA / nom


def etat(**infos) -> None:
    """Le fichier que Jarvis lit pendant l'essai (ressources.essai_en_cours, modeles_voix)."""
    with contextlib.suppress(OSError):
        _config.DATA.mkdir(exist_ok=True)
        _f("essai-modeles-etat.json").write_text(json.dumps({"pid": os.getpid(), **infos}, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- quels modèles
def installes(config: dict) -> list[dict]:
    """[{nom, mo}] : modèles de conversation d'Ollama, sans les index, les modèles en ligne, les copies « -64k », les
    modèles de code ou de lecture d'images, ni deux fois le même sous deux noms."""
    vus, out = set(), []
    for m in local._get(local.base(config) + "/api/tags", timeout=12).get("models", []):
        nom, cle = str(m.get("name") or ""), m.get("digest") or m.get("name")
        if not local.conversation(nom) or local.variante(nom) or cle in vus \
                or any(k in nom.lower() for k in local.AUTRES if k != "qwen4"):
            continue
        vus.add(cle)
        out.append({"nom": nom, "mo": round(int(m.get("size") or 0) / ressources.MO)})
    return out


def ranger(config: dict, trouves: list[dict]) -> list[dict]:
    """Ceux qui servent aujourd'hui d'abord (la référence), puis les plus prometteurs : si le temps manque, ce sont
    les moins utiles qui sautent."""
    actuels = [_config.profile(config, "generaliste")["modele"], ressources.resident(config)]

    def cle(m: dict) -> tuple:
        n = m["nom"]
        servi = next((i for i, a in enumerate(actuels) if a and local.same(a, n)), 9)
        return servi, min(local._rang(n, local.GENERALISTES), local._rang(n, ressources.RESIDENTS)), m["mo"]
    return sorted(trouves, key=cle)


def refus(config: dict, voix: bool = False) -> str:
    """Pourquoi l'essai ne peut pas se faire maintenant (« » = il peut). voix : lancé par Jarvis, qui a déjà vérifié
    et noté l'essai comme commencé."""
    if not local.version(config) and not local.start(config):
        return "Ollama ne répond pas : je ne peux pas tester les modèles."
    if ressources.comfy_genere(config):
        return "ComfyUI génère en ce moment : je ne teste pas les modèles pendant ce temps. Redemande quand il aura fini."
    if not voix and ressources.essai_en_cours():
        return "Un essai des modèles est déjà en cours."
    return ""


# --------------------------------------------------------------------------- charger, remettre en place
def liberer_comfy(config: dict) -> None:
    """ComfyUI au repos garde ses modèles : il rend la carte le temps de l'essai."""
    import requests
    port = int((config.get("creation") or {}).get("port_jarvis") or 8189)
    for url in {ressources.comfy_url(config), f"http://127.0.0.1:{port}"}:
        with contextlib.suppress(requests.RequestException):
            requests.post(url + "/free", json={"unload_models": True, "free_memory": True}, timeout=5)


def charger(config: dict, nom: str, contexte: int, garde="10m") -> str:
    """Charge ce modèle seul (l'index reste). « » si c'est bon, sinon l'erreur."""
    import requests
    for m in local.loaded(config):
        if m["nom"] and not local.same(m["nom"], nom) and not local.est_index(m["nom"]):
            local.unload(config, m["nom"])
    try:
        r = requests.post(local.base(config) + "/api/generate", timeout=240, json={
            "model": nom, "keep_alive": garde, "stream": False, "options": {"num_ctx": contexte}})
        return "" if r.status_code < 400 else str(getattr(r, "text", ""))[:160]
    except requests.RequestException as e:
        return type(e).__name__


def remettre(config: dict, avant: list[dict]) -> None:
    """Les modèles d'avant l'essai, et seulement eux. Si ComfyUI génère : le petit résident seulement."""
    import requests
    gen, res = ressources.comfy_genere(config), ressources.resident(config)
    garde = config["cerveau"].get("ollama_garde", -1)
    voulus = [m for m in avant if not local.est_index(m["nom"]) and (not gen or (res and local.same(m["nom"], res)))]
    for m in local.loaded(config):
        if m["nom"] and not local.est_index(m["nom"]) and not any(local.same(m["nom"], v["nom"]) for v in voulus):
            local.unload(config, m["nom"])
    la = [m["nom"] for m in local.loaded(config)]
    for m in voulus:
        if not local.present(m["nom"], la):
            with contextlib.suppress(requests.RequestException):
                requests.post(local.base(config) + "/api/generate", timeout=240, json={
                    "model": m["nom"], "keep_alive": garde, "stream": False,
                    "options": {"num_ctx": m.get("contexte") or config["cerveau"].get("ollama_contexte", 8192)}})


def manque_ram(config: dict, m: dict, contexte: int) -> int:
    """Mémoire vive qui manquerait (Mo) pour la part qui déborde de la carte ; 0 = ça passe."""
    cards = ressources.cartes(cache=0)
    if not cards or not m["mo"]:
        return 0
    chez_nous = sum(x["carte"] for x in local.loaded(config) if not local.est_index(x["nom"])) / ressources.MO
    deborde = ressources.besoin_mo(m["mo"], contexte) - (cards[0]["total"] - cards[0]["utilise"] + chez_nous - 500)
    return max(0, round(deborde + 1500 - ressources.ram_libre_mo())) if deborde > 0 else 0


# --------------------------------------------------------------------------- mesurer un modèle
def cerveau(config: dict, nom: str):
    """Le vrai cerveau local de Jarvis, sur ce modèle et lui seul."""
    from jarvis import brain
    cfg = copy.deepcopy({k: v for k, v in config.items()})
    cfg["cerveau"].update(claude_pendant_comfy=False, renfort_claude=False, fournisseur="ollama", delai_max=LIMITE_ORDRE)
    b = brain.OllamaBrain(cfg, lambda *a: None)
    b.model = nom
    b.profile = dict(b.profile, modele=nom, reflexion=False)
    b._choose = lambda *a, **k: ""                  # jamais un autre modèle que celui qu'on mesure
    b.relais_comfy = False
    return b


def mesurer(config: dict, m: dict, budget: float, stop, avance=lambda *a: None, court: bool = False) -> dict:
    """Une ligne du tableau : {nom, mo, juste, prevus, faits, premier, debit, part, vram_mo, vides, chinois, note, …}."""
    import banc_croise as BC
    import banc_questions as BQ
    nom = m["nom"]                                  # un gros modèle a sa propre fenêtre, celle dont il se servira
    contexte = _config.fenetre_de(config, nom) or int(config["cerveau"].get("ollama_contexte", 8192))
    cas = [("q", k) for k in (COURT if court else BQ.CAS) if k in BQ.CAS]
    ordres = [] if court else [("o", k) for k in ORDRES if k in BC.SCENARIOS]
    for i, o in enumerate(ordres):                  # un ordre toutes les 4 questions : un essai coupé reste parlant
        cas.insert(min(len(cas), 3 + 5 * i), o)
    r = {"nom": nom, "mo": m["mo"], "juste": 0.0, "prevus": len(cas), "faits": 0, "questions": [0, 0], "ordres": [0.0, 0],
         "premier": None, "debit": None, "part": None, "vram_mo": None, "vides": 0, "chinois": 0, "rates": [], "textes": {}, "note": ""}
    manque = manque_ram(config, m, contexte)
    if manque:
        r["note"] = f"pas testé : il manque {ressources._go(manque)} de mémoire vive libre"
        return r
    t0 = debut = time.time()
    erreur = charger(config, nom, contexte)
    r["chargement"] = round(time.time() - t0, 1)
    if erreur:
        r["note"] = f"ne se charge pas ({erreur})"
        return r
    b, compte = cerveau(config, nom), []
    b._fenetre = contexte
    vrai = b._measure

    def note_mesure(data: dict, chars: int) -> None:
        with contextlib.suppress(TypeError, ValueError, AttributeError):
            compte.append((int(data.get("eval_count") or 0), float(data.get("eval_duration") or 0) / 1e9))
        vrai(data, chars)
    b._measure = note_mesure
    premiers, durees, t0 = [], [], time.time()
    for i, (genre, k) in enumerate(cas):
        raison = stop()
        if raison or time.time() - debut > budget:  # le chargement compte : la durée annoncée est tenue
            r["note"] = raison or "coupé : temps écoulé"
            break
        avance(i, len(cas))
        garde = threading.Timer(LIMITE_QUESTION if genre == "q" else LIMITE_ORDRE, b.cancel)
        garde.daemon = True
        garde.start()
        try:
            x = BQ.passe(b, *BQ.CAS[k]) if genre == "q" else BC.passe(nom, BC.SCENARIOS[k], b)
        except Exception as e:
            x = {"reponse": f"ERREUR {type(e).__name__}", "juste": False, "note": 0, "total_s": 0, "outils": []}
        finally:
            garde.cancel()
        rep = str(x.get("reponse") or "")
        ok = float(bool(x.get("juste"))) if genre == "q" else float(x.get("note") or 0) / 100
        r["faits"] += 1
        r["juste"] += ok
        r["questions" if genre == "q" else "ordres"][0] += int(ok) if genre == "q" else ok
        r["questions" if genre == "q" else "ordres"][1] += 1
        r["vides"] += bool(VIDE.match(rep))
        r["chinois"] += bool(CHINOIS.search(rep))
        if ok < 0.99:
            r["rates"].append({"cas": k, "reponse": rep[:200]})
        if k in A_LIRE:
            r["textes"][k] = rep[:900]
        durees.append(x.get("total_s") or 0)
        if x.get("premier_s") is not None and not x.get("outils"):
            premiers.append(x["premier_s"])
        if i == 5 and st.median(durees) > 25:
            r["note"] = "coupé : beaucoup trop lent pour la voix"
            break
    la = next((x for x in local.loaded(config) if local.same(x["nom"], nom) and x["taille"]), None)
    if la:
        r["part"], r["vram_mo"] = round(la["carte"] / la["taille"], 2), round(la["carte"] / ressources.MO)
    n, s = sum(a for a, _ in compte), sum(d for _, d in compte)
    r["debit"] = round(n / s, 1) if s > 0 else None
    r["premier"] = round(st.median(premiers), 1) if premiers else None
    r["duree"] = round(time.time() - t0)
    r["juste"] = round(r["juste"], 1)
    if r["debit"] and r["part"]:
        ressources.retenir_debit(nom, r["debit"], r["part"], round(la["taille"] / ressources.MO), la.get("contexte") or 0)
    return r


# --------------------------------------------------------------------------- conseiller
def note(r: dict) -> float:
    """Part juste de tout ce qui était prévu : ce qui n'a pas eu le temps de se faire compte faux."""
    return r["juste"] / r["prevus"] if r["prevus"] else 0.0


def _apte(r: dict, mini: float) -> bool:
    return (r["faits"] >= 0.8 * r["prevus"] > 0 and not r["chinois"] and r["vides"] <= 0.1 * r["faits"]
            and (r["debit"] is None or r["debit"] >= mini) and (r["premier"] is None or r["premier"] <= 5) and note(r) >= 0.4)


def _meilleur(rs: list[dict], actuel: str) -> dict | None:
    """Le plus juste ; à une question près (4 %), celui en service reste, sinon le plus vif."""
    if not rs:
        return None
    haut = [r for r in rs if note(r) >= max(note(x) for x in rs) - 0.04]
    return next((r for r in haut if actuel and local.same(r["nom"], actuel)), None) or max(haut, key=lambda r: (r["debit"] or 0, note(r)))


def conseiller(config: dict, resultats: list[dict]) -> dict:
    """{principal, resident, actuel_principal, actuel_resident, change} d'après les mesures ; « » = rien à conseiller."""
    ap, ar = _config.profile(config, "generaliste")["modele"], ressources.resident(config)
    aptes = [r for r in resultats if _apte(r, float(config["cerveau"].get("debit_min", 12) or 0))]
    p = _meilleur(aptes, ap)
    q = _meilleur([r for r in aptes if r["mo"] <= ressources.RESIDENT_MAX_MO], ar)
    out = {"principal": p["nom"] if p else "", "resident": q["nom"] if q else "", "actuel_principal": ap, "actuel_resident": ar}
    out["change"] = bool((p and not local.same(p["nom"], ap)) or (q and not (ar and local.same(q["nom"], ar))))
    return out


def nom_parle(nom: str) -> str:
    """« gemma4:12b-it-qat » → « Gemma 4 12b » : ce qui se dit."""
    from jarvis import grand
    return grand.nom_dit(nom)


def phrase(conseil: dict, resultats: list[dict], arret: str = "") -> str:
    """Ce que Jarvis dit à la fin."""
    par = {r["nom"]: r for r in resultats}
    faits = [r for r in resultats if r["faits"]]
    tete = f"Essai des modèles {'arrêté : ' + arret + '. ' if arret else 'fini, '}{len(faits)} testé{'s' if len(faits) > 1 else ''}."
    if not conseil["principal"]:
        return tete + " Aucun n'est assez bon ni assez rapide pour que je te conseille un changement. Le tableau est dans essai-modeles.txt."

    def dire(r: dict) -> str:
        vite = f", premier mot en {str(r['premier']).replace('.', ',')} seconde{'s' if r['premier'] >= 2 else ''}" if r["premier"] is not None else ""
        return f"{nom_parle(r['nom'])}, {round(100 * note(r))} % de juste{vite}"
    p, q = par[conseil["principal"]], par.get(conseil["resident"])
    out = f"{tete} Le meilleur : {dire(p)}."
    if q and q is not p:
        out += f" Le meilleur petit, pour quand ComfyUI travaille : {dire(q)}."
    if not conseil["change"]:
        return out + " Ce sont déjà ceux que j'utilise, je ne change rien."
    vieux = next((r for r in resultats if local.same(r["nom"], conseil["actuel_principal"])), None)
    if vieux and vieux is not p and vieux["faits"]:
        out += f" Ton principal actuel, {nom_parle(vieux['nom'])}, fait {round(100 * note(vieux))} %."
    elif not vieux or not vieux["faits"]:
        out += f" Ton principal actuel, {nom_parle(conseil['actuel_principal'])}, n'a pas pu être comparé."
    return out + " Je les mets en place ? Dis « oui » ou « applique les modèles »."


def tableau(resultats: list[dict], conseil: dict, arret: str = "", minutes: float = 0) -> str:
    def v(x, unite="", vide="—"):
        return vide if x is None else f"{x:g}{unite}".replace(".", ",")
    lignes = [["Modèle", "Juste", "Questions", "Ordres", "1er mot", "Jetons/s", "Sur la carte", "Vides", "Chinois", "Remarque"]]
    for r in sorted(resultats, key=lambda r: -note(r)):
        q, o = r["questions"], r["ordres"]
        lignes.append([r["nom"], f"{round(100 * note(r))} %" if r["faits"] else "—", f"{q[0]}/{q[1]}" if q[1] else "—",
                       f"{round(100 * o[0] / o[1])} %" if o[1] else "—", v(r["premier"], " s"), v(r["debit"]),
                       "—" if r["part"] is None else f"{round(100 * r['part'])} % ({ressources._go(r['vram_mo'])})",
                       str(r["vides"]) if r["faits"] else "—", str(r["chinois"]) if r["faits"] else "—", r["note"]])
    larg = [max(len(x[i]) for x in lignes) for i in range(len(lignes[0]))]
    out = [f"Essai des modèles de Jarvis — {time.strftime('%d/%m/%Y %H:%M')} — {minutes:.0f} min"
           + (f" — ARRÊTÉ : {arret}" if arret else ""),
           "Outils simulés : rien n'a été ouvert, envoyé ni cherché. « Juste » compte faux ce qui n'a pas eu le temps de "
           "passer ; un écart de 4 % (une question) ne veut rien dire.", ""]
    for i, x in enumerate(lignes):
        out.append(" | ".join(c.ljust(w) for c, w in zip(x, larg)).rstrip())
        if not i:
            out.append("-+-".join("-" * w for w in larg))
    out += ["", f"Principal : aujourd'hui {conseil['actuel_principal']} ; conseillé : {conseil['principal'] or 'aucun changement'}",
            f"Résident (petit modèle toujours prêt) : aujourd'hui {conseil['actuel_resident'] or 'aucun'} ; "
            f"conseillé : {conseil['resident'] or 'aucun changement'}", "", "Ce qui a raté, modèle par modèle :"]
    for r in resultats:
        out += [f"  {r['nom']}"] + [f"    {x['cas']} : {' '.join(x['reponse'].split())[:160] or '(réponse vide)'}" for x in r["rates"]] \
            if r["rates"] else []
    if any(r.get("textes") for r in resultats):
        import banc_questions as BQ
        out += ["", "Pour juger le français toi-même, la même question à chacun :"]
        for k in A_LIRE:
            dits = [(r["nom"], r["textes"][k]) for r in resultats if (r.get("textes") or {}).get(k)]
            out += ["", f"« {BQ.CAS[k][0][-1]} »"] + [f"  {nom} : {' '.join(t.split())}" for nom, t in dits] if dits else []
    return "\n".join(out) + "\n"


def appliquer(config: dict, conseil: dict) -> str:
    """Après un oui : le principal (profil généraliste) et le résident sont retenus dans data/reglages_voix.json."""
    fait = []
    names = local.models(config)
    if conseil.get("principal") and local.present(conseil["principal"], names):
        _config.save_model("generaliste", conseil["principal"])
        config["cerveau"]["profils"].setdefault("generaliste", {})["modele"] = conseil["principal"]
        config["cerveau"]["modeles_repris"] = [x for x in config["cerveau"].get("modeles_repris") or []
                                               if not str(x).startswith("generaliste : ")]
        fait.append(f"principal {nom_parle(conseil['principal'])}")
    if conseil.get("resident") and local.present(conseil["resident"], names):
        _config.save_setting("cerveau", "resident", conseil["resident"])
        config["cerveau"]["resident"] = conseil["resident"]
        fait.append(f"petit modèle toujours prêt {nom_parle(conseil['resident'])}")
    return "C'est réglé : " + ", ".join(fait) + "." if fait else "ERREUR : ces modèles ne sont plus dans Ollama."


# --------------------------------------------------------------------------- l'essai entier
def essayer(config: dict, minutes: float, choix: list[str] = (), court: bool = False, dire=print) -> dict:
    """Mesure, écrit le rapport, remet les modèles d'avant (toujours). Renvoie {resultats, conseil, arret, phrase}."""
    modeles = ranger(config, installes(config))
    if choix:
        modeles = [m for m in modeles if any(local.same(m["nom"], c) for c in choix)]
    if not modeles:
        return {"resultats": [], "conseil": {}, "arret": "", "phrase": "Je n'ai trouvé aucun modèle de conversation à tester dans Ollama."}
    avant, debut = local.loaded(config), time.time()
    fin = debut + 60 * minutes
    _f("essai-modeles.stop").unlink(missing_ok=True)
    dire(f"{len(modeles)} modèle(s) à tester, {minutes:.0f} minutes au plus : " + ", ".join(m["nom"] for m in modeles))
    resultats, arret = [], ""

    def stop() -> str:
        if _f("essai-modeles.stop").exists():
            return "tu me l'as demandé"
        ressources._vu_comfy["t"] = 0.0
        return "ComfyUI s'est mis à générer" if ressources.comfy_genere(config) else ""
    journal = None
    try:
        _config.DATA.mkdir(exist_ok=True)
        journal = _f("essai-modeles.log").open("w", encoding="utf-8")
        liberer_comfy(config)
        for i, m in enumerate(modeles):
            arret = stop()
            reste = fin - time.time()
            if arret or reste < 30:
                break
            dire(f"[{i + 1}/{len(modeles)}] {m['nom']}…")

            def avance(k=0, n=1, i=i, m=m) -> None:
                etat(en_cours=True, modele=m["nom"], rang=i + 1, sur=len(modeles), question=k + 1, questions=n,
                     minutes_max=max(1, round((fin - time.time()) / 60)))
            avance()
            with contextlib.redirect_stdout(journal):
                r = mesurer(config, m, reste / (len(modeles) - i), stop, avance, court)
            resultats.append(r)
            dire(f"      {round(100 * note(r))} % juste, premier mot {r['premier']} s, {r['debit']} jetons/s {r['note']}")
        arret = arret or stop()
        for m in modeles[len(resultats):]:
            resultats.append({"nom": m["nom"], "mo": m["mo"], "juste": 0, "prevus": 0, "faits": 0, "questions": [0, 0],
                              "ordres": [0, 0], "premier": None, "debit": None, "part": None, "vram_mo": None, "vides": 0,
                              "chinois": 0, "rates": [], "note": "pas testé : " + (arret or "plus le temps")})
    finally:
        if journal:
            journal.close()
        try:
            remettre(config, avant)
        finally:
            etat(en_cours=False)
            _f("essai-modeles.stop").unlink(missing_ok=True)
    conseil = conseiller(config, resultats)
    out = {"date": round(time.time()), "resultats": resultats, "conseil": conseil, "arret": arret,
           "phrase": phrase(conseil, resultats, arret)}
    texte = tableau(resultats, conseil, arret, (time.time() - debut) / 60)
    _f("essai-modeles.txt").write_text(texte, encoding="utf-8")
    _f("essai-modeles.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compare les modèles d'Ollama déjà installés, avec le vrai cerveau de Jarvis.")
    ap.add_argument("--modeles", default="", help="seulement ceux-là, séparés par des virgules")
    ap.add_argument("--minutes", type=float, default=0, help="durée maximale (défaut : cerveau.essai_minutes)")
    ap.add_argument("--court", action="store_true", help="quatre questions par modèle")
    ap.add_argument("--voix", action="store_true", help="lancé par Jarvis : aucune question à l'écran")
    args = ap.parse_args(argv)
    os.environ.pop("JARVIS_OLLAMA_MODELE", None)
    config = _config.load_config()
    non = refus(config, args.voix)
    if non:
        if args.voix:
            etat(en_cours=False)
        print(non)
        _config.DATA.mkdir(exist_ok=True)
        _f("essai-modeles.json").write_text(json.dumps({"date": round(time.time()), "resultats": [], "conseil": {}, "arret": non,
                                                        "phrase": non}, ensure_ascii=False), encoding="utf-8")
        return 2
    try:
        out = essayer(config, args.minutes or float(config["cerveau"].get("essai_minutes", 25) or 25),
                      [c.strip() for c in args.modeles.split(",") if c.strip()], args.court)
    except KeyboardInterrupt:
        print("\nArrêté. Les modèles d'avant sont remis, rien n'est changé.")
        return 130
    print()
    if out["resultats"]:
        print(_f("essai-modeles.txt").read_text(encoding="utf-8").split("\nCe qui a raté")[0])
        print(f"Rapport : {_f('essai-modeles.txt')}")
    else:
        print(out["phrase"])
    if not args.voix and out["conseil"].get("change") and sys.stdin and sys.stdin.isatty():
        if input("Mettre en place les modèles conseillés ? (o/n) ").strip().lower() in ("o", "oui", "y"):
            print(appliquer(config, out["conseil"]) + " Relance Jarvis s'il est ouvert.")
        else:
            print("Rien n'est changé.")
    return 0 if out["resultats"] else 3


if __name__ == "__main__":
    sys.exit(main())
