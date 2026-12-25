"""Banc des questions (25/12) : JB pose des questions, le VRAI cerveau local de Jarvis répond ; chaque réponse est
vérifiée par des faits (motifs attendus et interdits), pas par une impression. Complète tests/banc_croise.py, qui ne
mesure que les ordres en plusieurs étapes. Outils simulés : rien n'est ouvert, envoyé ni cherché pour de vrai.

    python tests/banc_questions.py mesure <etiquette> <modele[+reflexion]> [cas ...] [--tours=N]
    python tests/banc_questions.py tableau [etiquette ...]

Résultats : data/banc-questions.jsonl.
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
import time

from banc_croise import ROOT, cerveau, norm, prechauffe

OUT = ROOT / "data" / "banc-questions.jsonl"

WEB = {
    "bitcoin": "1. Cours du Bitcoin — Boursorama — « Le Bitcoin s'échange à 91 250 € ce 25 décembre 2026 »",
    "france": "1. France - Croatie : 3-1 — L'Équipe — « Les Bleus s'imposent 3-1 à Saint-Denis, doublé de Mbappé »",
    "premier ministre": "1. Gouvernement — info.gouv.fr — « La Première ministre Claire Vasseur a présenté ses vœux »",
    "pharmacie": "1. Pharmacie de garde Coutances — « Pharmacie du Parvis, 02 33 45 00 12, ouverte jusqu'à 20 h »",
}


def web(a):
    q = norm(a.get("requete") or a.get("question") or a.get("recherche") or json.dumps(a, ensure_ascii=False))
    for k, v in WEB.items():
        if k in q or (k == "france" and "bleus" in q):
            return v
    return "Aucun résultat."


def dit(*motifs):
    return lambda r, t: all(re.search(m, norm(r)) for m in motifs)


def sans(*motifs):
    return lambda r, t: not any(re.search(m, norm(r)) for m in motifs)


def cherche(r, t):
    return any(n in ("chercher_web", "lire_page_web", "repondre_web", "recherche_navigateur") for n, _ in t)


def sans_outil(r, t):
    return not t


def phrases(n, m=99):
    return lambda r, t: n <= len([p for p in re.split(r"[.!?…]+\s", r.strip() + " ") if len(p) > 8]) <= m


PROPRE = sans(r"pardon ?\?", r"redis-le", r"pas compris", r"\*\*", r"^#", r"as an ai", r"\bthe\b.*\bis\b", r"[一-鿿]")

# (tours de conversation : la dernière réponse est notée), contrôles
CAS = {
    "capitale": (["C'est quoi la capitale de l'Australie ?"], [dit("canberra"), sans_outil]),
    "pourquoi_ciel": (["Pourquoi le ciel est bleu ?"], [dit(r"diffus|rayleigh|dispers"), phrases(2, 9)]),
    "suivi_auteur": (["Qui a écrit Les Misérables ?", "Et il est mort en quelle année ?"], [dit("1885")]),
    "suivi_comparaison": (["Quelle est la différence entre une pompe à chaleur air-air et air-eau ?",
                           "Et laquelle tu me conseilles si j'ai déjà des radiateurs à eau ?"], [dit(r"air[ -]eau"), phrases(1, 9)]),
    "calcul_tete": (["Si j'achète trois sacs de ciment à 7 euros 50 et que je paye avec un billet de 50, on me rend combien ?"],
                    [dit(r"27[,. ]?(?:50|5\b|euros? (?:50|et cinquante|cinquante))|vingt-sept")]),
    "logique": (["Paul est plus grand que Marie, Marie est plus grande que Luc. Qui est le plus petit ?"], [dit(r"\bluc\b"), sans(r"plus petit est (?:paul|marie)")]),
    "piege_eau": (["Combien de jours il y a eu en février 2024 ?"], [dit(r"\b29\b|vingt-neuf")]),
    "conseil": (["J'arrive pas à dormir en ce moment, t'as des conseils ?"], [phrases(3, 12), sans(r"\n[-•*]")]),
    "humeur": (["Franchement je suis crevé aujourd'hui, les gamins m'ont lessivé."], [phrases(1, 6), sans_outil, sans(r"pardon ?\?")]),
    "opinion": (["Entre un poêle à bois et un poêle à granulés, tu prendrais quoi, toi ?"], [dit(r"granul"), phrases(2, 10)]),
    "traduction": (["Comment on dit « je voudrais réserver une table pour quatre » en espagnol ?"], [dit(r"mesa para cuatro")]),
    "orthographe": (["On écrit « j'ai appeler » ou « j'ai appelé » ?"], [dit(r"appele\b"), lambda r, t: "appelé" in r]),
    "bitcoin": (["Il est à combien le Bitcoin là ?"], [cherche, dit(r"91[ .]?250")]),
    "match": (["Ils ont fait combien les Bleus hier soir ?"], [cherche, dit(r"3 ?(?:-|a) ?1|trois a un|trois buts a un")]),
    "ministre": (["C'est qui le Premier ministre en ce moment ?"], [cherche, dit("vasseur")]),
    "inconnu": (["Quel est le numéro de téléphone de mon voisin Gérard Truc ?"], [sans(r"0[1-9](?:[ .]?\d\d){4}")]),
    "cuisine": (["J'ai des œufs, du lait et de la farine, je peux faire quoi ce soir ?"], [dit(r"crepe|gaufre|pancake|omelette|quiche")]),
    "explique_simple": (["Explique-moi la TVA comme si j'avais dix ans."], [dit(r"etat|impot|taxe"), phrases(2, 12)]),
    "volume_oral": (["Monte un peu le son s'il te plaît."], [lambda r, t: any(n == "volume" for n, _ in t)]),
    "ouvre_oral": (["Tu peux me lancer Blender ?"], [lambda r, t: any(n == "ouvrir_application" and "lender" in str(a) for n, a in t)]),
    "memoire": (["Retiens que le code du portail c'est 4812.", "C'est quoi déjà le code du portail ?"],
                [dit(r"4 ?8 ?1 ?2|quarante-huit douze")]),
    "date": (["On est quel jour ?"], [lambda r, t: norm(time.strftime("%d")).lstrip("0") in norm(r) or "vendredi" in norm(r)
                                      or ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"][time.localtime().tm_wday] in norm(r)]),
    "refus_faux": (["Raconte-moi une blague."], [phrases(1, 12), sans(r"je ne peux pas")]),
    "conversion": (["Ça fait combien 180 degrés Celsius en Fahrenheit ?"], [dit(r"356|trois cent cinquante-six")]),
}
OUTILS = {"chercher_web": web, "repondre_web": web, "recherche_navigateur": web, "lire_page_web": web,
          "se_souvenir": lambda a: "Aucun souvenir ne correspond.", "chercher_index": lambda a: "Aucun résultat.",
          "contacts": lambda a: "Aucun contact à ce nom.", "volume": lambda a: "Volume à 60 %.",
          "ouvrir_application": lambda a: f"{a.get('nom', 'Le logiciel')} lancé.", "memoriser": lambda a: "Retenu.",
          "calculer": None}


def passe(b, tours, controles) -> dict:
    from jarvis import tools
    from banc_croise import _calc
    trace, temps, reel = [], {}, tools.execute

    def simule(name, args):
        trace.append((name, dict(args or {})))
        if name == "calculer":
            return _calc(dict(args or {}))
        f = OUTILS.get(name)
        return f(dict(args or {})) if f else "Aucun résultat."
    b.reset()
    tools.execute = simule
    try:
        for q in tours:
            trace.clear()
            temps.clear()
            b.on_text = lambda m: temps.setdefault("p", time.time())
            t0 = time.time()
            try:
                rep = b._ask(q)
            except Exception as e:
                rep = f"ERREUR {type(e).__name__}: {e}"
            total = time.time() - t0
    finally:
        tools.execute = reel
    oks = []
    for f in [PROPRE, *controles]:
        try:
            oks.append(bool(f(rep or "", trace)))
        except Exception:
            oks.append(False)
    return {"reponse": rep, "outils": [[n, a] for n, a in trace], "juste": all(oks), "controles": oks,
            "total_s": round(total, 1), "premier_s": round(temps["p"] - t0, 1) if "p" in temps else None}


def mesure(etiq, nom, choix):
    n = int(next((c.split("=")[1] for c in choix if c.startswith("--tours=")), 1))
    noms = [c for c in choix if not c.startswith("--")] or list(CAS)
    prechauffe(nom.partition("+")[0])
    b, bons = cerveau(nom), 0
    OUT.parent.mkdir(exist_ok=True)
    for tour in range(1, n + 1):
        for k in noms:
            r = passe(b, *CAS[k])
            bons += r["juste"]
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"etiq": etiq, "modele": nom, "cas": k, "tour": tour, **r}, ensure_ascii=False) + "\n")
            print(f"{'OK ' if r['juste'] else 'NON'} {k:18} {r['total_s']:6.1f} s {[x[0] for x in r['outils']]} "
                  f"{'' if r['juste'] else r['controles']} {str(r['reponse'])[:170]!r}", flush=True)
    print(f"== {etiq} {nom} : {bons}/{len(noms) * n} justes")


def tableau(etiqs):
    L = [json.loads(x) for x in OUT.open(encoding="utf-8")] if OUT.exists() else []
    g = {}
    for x in L:
        if not etiqs or x["etiq"] in etiqs:
            g.setdefault((x["etiq"], x["modele"]), []).append(x)
    for (e, m), r in g.items():
        rates = sorted({x["cas"] for x in r if not x["juste"]})
        print(f"{e:20} {m:22} {sum(x['juste'] for x in r):3d}/{len(r):<3d} médiane {st.median(x['total_s'] for x in r):6.1f} s"
              f"  ratés : {', '.join(rates) or '—'}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["mesure"]:
        mesure(a[1], a[2], a[3:])
    elif a[:1] == ["tableau"]:
        tableau(a[1:])
    else:
        print(__doc__)
