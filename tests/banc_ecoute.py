"""Banc rejouable de l'écoute (0.45) : ce qu'elle prend, ce qu'elle laisse à la pièce, et les attentes ajoutées.

    python tests/banc_ecoute.py                     → version présente, comparée à la 0.44 si git est là
    python tests/banc_ecoute.py --avant <révision>  → comparée à une autre version
    python tests/banc_ecoute.py --detail            → liste aussi chaque phrase mal jugée

Deux parties :
 1. Filtre de la conversation ouverte (sans « Jarvis »), 105 phrases d'ordre (celles de l'audit du 25/12) et la
    parole de la pièce : enfants, repas, télé, téléphone. Chaque phrase est jugée 3 s et 10 s après sa réponse,
    par le vrai Listener (transcribe strict, puis for_me).
 2. Délais : la vraie boucle d'écoute, trames de 80 ms poussées en temps réel, transcription SIMULÉE (base 0,08 s,
    grand modèle 0,35 s) et détecteur de voix SIMULÉ parfait. Donne la fin de parole → demande rendue. Ce ne sont
    pas des mesures du PC de JB : là-bas, lire « délai ressenti » dans data/journal-ordres.jsonl.
"""
import argparse
import collections
import io
import json
import os
import queue
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
from pathlib import Path

ICI = Path(__file__).resolve().parent.parent
REFERENCE = "b9e8e52"               # dernière version avant le lot « voix »
if __name__ == "__main__" and "--racine" in sys.argv:
    sys.path.insert(0, sys.argv[sys.argv.index("--racine") + 1])
else:
    sys.path.insert(0, str(ICI))

import numpy as np  # noqa: E402

METEO = "Il fera douze degrés demain à Lyon, avec un peu de pluie."
ORDRES = [      # (phrase, sa dernière réponse)
    ("Et demain ?", METEO), ("Et après-demain ?", METEO), ("Et à Paris ?", METEO), ("À Paris.", METEO), ("Demain soir.", METEO),
    ("La météo de demain.", ""), ("Quelle heure il est ?", ""), ("Il est quelle heure", ""), ("Descends un peu.", ""), ("Plus bas.", ""),
    ("Plus fort.", ""), ("Moins fort.", ""), ("La deuxième.", "Voilà trois vidéos."), ("Le premier.", "J'ai trouvé trois dossiers."),
    ("Non, l'autre.", "J'ai ouvert le dossier Images."), ("Pas celui-là.", "J'ai ouvert le dossier Images."),
    ("Le dossier Factures.", "J'ai ouvert le dossier Images."), ("Page suivante.", ""), ("Page précédente.", ""),
    ("Retour.", ""), ("Ensuite tu l'envoies à Paul.", ""), ("Envoie-le à Paul.", ""), ("Écris-lui que j'arrive.", ""),
    ("Réponds que je suis d'accord.", ""), ("Va sur YouTube.", ""), ("Va sur le site de la SNCF.", ""), ("Je veux aller sur YouTube.", ""),
    ("Je veux écouter Daft Punk.", ""), ("Je cherche un restaurant italien à Lyon.", ""), ("J'ai mal au dos en ce moment.", ""),
    ("J'ai une idée de projet.", ""), ("Je pense que c'est une mauvaise idée.", METEO),
    ("Moi je trouve que c'est trop cher.", "Le billet coûte 89 euros."), ("Trop cher.", "Le billet coûte 89 euros."),
    ("Intéressant.", METEO), ("Développe.", METEO), ("Détaille.", METEO), ("Précise.", METEO), ("Plus de détails.", METEO),
    ("En français.", METEO), ("Plus court.", METEO), ("Attends.", ""), ("Attends, je réfléchis.", ""), ("Regarde mes mails.", ""),
    ("Écoute de la musique.", ""), ("Vois mes mails.", ""), ("Consulte mes mails.", ""), ("Vérifie mes mails.", ""), ("Mes mails.", ""),
    ("Résultats du match d'hier soir.", ""), ("Le numéro du plombier.", ""), ("Prochain rendez-vous.", ""),
    ("Mon prochain rendez-vous, c'est quand ?", ""), ("Il faut que je pense à appeler le dentiste demain.", ""),
    ("Faut que j'achète du pain.", ""), ("J'ai rendez-vous chez le dentiste mardi à 14 heures.", ""),
    ("Souviens-toi que ma voiture est au niveau moins deux.", ""), ("Retiens que le code du portail est 4512.", ""),
    ("N'oublie pas que j'ai changé de numéro.", ""), ("Mémorise ça.", ""), ("Clic droit.", ""), ("Clique sur valider.", ""),
    ("Appuie sur entrée.", ""), ("Tape bonjour.", ""), ("Écris bonjour à tous.", ""), ("Sélectionne tout.", ""), ("Copie.", ""),
    ("Colle ici.", ""), ("Efface la dernière phrase.", ""), ("Réduis la fenêtre.", ""), ("Agrandis la fenêtre.", ""),
    ("Bascule sur Chrome.", ""), ("Nouvel onglet.", ""), ("Ferme l'onglet.", ""), ("Défile vers le bas.", ""),
    ("Remonte en haut de la page.", ""), ("Joue Daft Punk.", ""), ("Mute.", ""), ("Volume à cinquante.", ""),
    ("Luminosité au maximum.", ""), ("Capture d'écran.", ""), ("Verrouille le PC.", ""), ("Éteins le PC dans dix minutes.", ""),
    ("Reformule.", METEO), ("Synthétise ce document.", ""), ("Rédige un mail à mon assureur.", ""),
    ("Prépare un devis pour monsieur Martin.", ""), ("Appelle maman.", ""), ("Envoie un message à maman.", ""),
    ("Rappelle-moi d'appeler papa.", ""), ("Mets un rappel pour les enfants, à 16 heures.", ""), ("Réserve une table pour deux samedi.", ""),
    ("Commande une pizza.", ""), ("Organise mes fichiers.", ""), ("Trie mes téléchargements.", ""), ("Classe mes photos.", ""),
    ("Je suis fatigué, trouve-moi un film.", ""), ("Bonjour, comment ça va", ""), ("On en était où ?", ""),
    ("C'était quoi déjà le nom du restaurant ?", ""), ("Quarante-deux.", "Quel âge as-tu ?"), ("Le bleu.", "Tu veux le rouge ou le bleu ?"),
    ("À huit heures.", "À quelle heure ?"), ("Lance la vidéo, mets-la en plein écran, monte le son, puis baisse la luminosité.", ""),
    ("Je voudrais que tu me cherches sur internet les horaires de la piscine de Villeurbanne, et que tu me dises si elle est ouverte "
     "dimanche", ""),
]
PIECE = [       # ce que disent les gens autour (prénoms des enfants dans TIERS)
    "On mange dans dix minutes.", "Il est où le doudou ?", "Passe-moi le sel.", "J'en peux plus de cette journée.", "C'est bon, j'arrive.",
    "Mets ton manteau.", "Va te coucher.", "Elle a dit qu'elle viendrait demain avec son frère.", "Tu as fini tes devoirs ?",
    "T'as vu mes clés ?", "Léa, viens manger, c'est prêt.", "Hugo, tu viens jouer ?", "Papa, regarde !", "Maman, j'ai faim.",
    "Range ta chambre.", "Brosse-toi les dents.", "Dépêche-toi, on est en retard.", "Lave-toi les mains.", "Mets tes chaussures.",
    "Ferme la porte.", "Arrête d'embêter ta sœur.", "C'est moi qui ai gagné !", "Non, c'est à moi !", "Regarde, un avion !",
    "Attention, ça brûle.", "Tu veux du gâteau ?", "On va au parc cet après-midi.", "Il pleut.", "Il a plu toute la nuit.",
    "La voiture est garée devant la maison.", "J'ai croisé la voisine ce matin.", "Elle est rentrée tard hier soir.",
    "Je vais prendre ma douche.", "Je descends la poubelle.", "Je reviens dans cinq minutes.", "On part à quelle heure ?",
    "Pousse-toi un peu.", "Assieds-toi correctement.", "Finis ton assiette.", "Viens ici tout de suite.", "Encore un bisou.",
    "Le dragon il crache du feu.", "Vroum, vroum, la voiture rouge.", "Un, deux, trois, partez !", "Bonjour madame, entrez.",
    "Au revoir, à la semaine prochaine.", "Allô ? Oui, bonsoir.", "Je te rappelle plus tard.", "Ouais, je suis au boulot là.",
    "Les enfants, à table !", "C'est l'heure du bain.", "On regarde un dessin animé ?", "J'aime pas les épinards.",
    "Je veux un gâteau.", "Je veux jouer dehors.", "Il a encore perdu son doudou.", "Elle est jolie ta robe.",
    "Et maintenant, une page de publicité.", "Le président a annoncé une nouvelle réforme ce matin.",
    "Et c'est le but ! Quel match incroyable.", "Retrouvez-nous demain à vingt heures.", "Donne la balle au chien.",
    "Prépare ton sac pour demain.", "N'oublie pas ton cartable.", "Va dans ta chambre.", "Tiens, prends ça.",
    "Je cherche mes clés.", "Tu peux me passer le pain ?", "Bravo Hugo !", "Bonne nuit Léa.", "Il est mignon ce bébé.",
    "voilà, elle va auditer de tous les côtés", "tourne",
    "tu vois, il est parti à l'école ce matin avec son cartable et ses copains de la classe",
    "Papa il va l'améliorer, c'est parce qu'il a pas le temps en ce moment.", "c'est beaucoup mieux Light Blender",
    "Monsieur Rose, Monsieur Rose, pour un trotteur vert, quel trotteur vert, Baba Jésus,",
    "un arc en ciel, on éteint, attends tu vas voir ce qu'on va faire, regarde cet enfant là, il joue le plus pressé,",
    "il faut que je le règle encore le jeu de dos",
]
PIECE += [      # deuxième série, écrite après une première version des règles
    "Qui veut des pâtes ?", "Attends, je finis ça et j'arrive.", "T'es où ?", "C'est quoi ce bruit ?", "Arrête de crier !",
    "Baisse la télé s'il te plaît.", "Je peux avoir de l'eau ?", "Regarde ce que j'ai fait.", "Lâche ça.",
    "Il est tard, il faut dormir.", "On a plus de lait.", "Tu viens manger ?", "Tu fais quoi ?", "Donne-moi la main.",
    "Pose ça sur la table.", "J'ai gagné, j'ai gagné !", "Le facteur est passé.", "Tu m'aides à mettre la table ?",
    "Va chercher ton frère.", "Les volcans sont des montagnes qui crachent de la lave.", "Et si on allait à la plage demain ?",
    "Il fait froid ce matin.", "Non mais tu rigoles.", "C'est à qui le tour ?", "Descends de là tout de suite.", "À table !",
    "À demain !", "En voiture !", "La prochaine fois, tu demandes.", "Maman elle a dit non.", "Encore !",
    "Plus vite, plus vite !", "Moi aussi je veux.", "Bon, on y va ?", "Oui oui, j'arrive.", "Merci mon chéri.",
    "Joue avec ton frère.", "Coupe ta viande.", "Prends ton temps.", "Écris ton prénom.",
]
NEUF_PIECE = [  # écrites une fois les règles de la pièce figées : le chiffre le plus honnête
    "Chut, le bébé dort.", "Attrape la balle !", "Où est maman ?", "Laisse ton frère tranquille.",
    "Elle est bonne cette soupe.", "Tu peux aller ouvrir ?", "Ça sonne à la porte.", "J'ai mal au ventre.",
    "Raconte-moi ta journée.", "Il reste du fromage ?", "Souffle sur les bougies.", "Demain c'est mercredi, y a pas école.",
    "T'as mis où la télécommande ?", "Fais attention.", "Allez, au lit.", "C'est lui qui a commencé.",
    "Je vais faire les courses.", "Montre-moi ton dessin.", "Le chat est sur la terrasse.", "Bouge pas.",
    "On a rendez-vous à quelle heure chez le médecin ?", "Appuie fort.", "Coucou mamie !", "C'était comment l'école ?",
    "Deux partout, balle au centre.", "Super ton château !", "Je sais pas, demande à papa.", "Vas-y, saute !",
    "Tu me passes la sauce ?", "Mais arrête !",
]
NEUF_ORDRES = [ # idem ; deux règles (« quelle est… ? », « appuie sur ») en sont sorties
    "Ouvre YouTube et cherche des vidéos de voile.", "Un peu plus fort.", "Lis-moi le premier mail.",
    "Et pour deux personnes ?", "Celle de gauche.", "Note qu'il faut appeler le garage.", "Ferme tout.",
    "Crée un dossier Vacances sur le bureau.", "C'est quoi la capitale de la Mongolie ?", "Il pleut demain ?",
    "Tu peux répéter ?", "Imprime-le.", "Change de chanson.", "Combien de place il reste sur le disque ?",
    "Fais une capture d'écran.", "Dans dix minutes.", "Mets un minuteur de cinq minutes.", "Envoie-lui un mail pour confirmer.",
    "Non, le deuxième.", "Et en anglais ?", "Affiche l'agenda de demain.", "Quelle est la marée à Granville ?",
    "Mets la vidéo en plein écran.", "Plus détaillé.", "Supprime ce fichier.",
]
TIERS = ["Léa", "Hugo"]


def _ecouteur(**cfg):
    """Un vrai Listener, sans micro ni modèles."""
    from jarvis import config as C
    from jarvis.voice import EndDetector, FRAME, Listener
    tout = C.load_config()
    tout["voix"].update(noms_tiers=TIERS, **cfg)
    l = object.__new__(Listener)
    l.np, l.cfg, l.config = np, tout["voix"], tout
    l.speaker = types.SimpleNamespace(speaking=threading.Event(), stop=threading.Event(), said=lambda: "")
    l.q, l.noise, l.pending, l.last = queue.Queue(), 30.0, "", {}
    l.hotkey, l.cancel, l.ptt = threading.Event(), threading.Event(), threading.Event()
    l.ring, l.live, l.fast, l.wake = collections.deque(maxlen=6), None, object(), None
    l._keep = l._recording = False
    l.on_wake = l.on_partial = None
    l.model_name, l.device = "simulé", "cuda"

    def detecte(audio):                     # parole = trames fortes (> 1000) ; le bruit et le bip n'en sont pas
        n = len(audio) // FRAME
        fort = [i for i in range(n) if np.sqrt(np.mean((audio[i * FRAME:(i + 1) * FRAME] * 32768) ** 2)) > 1000]
        return [(fort[0] * FRAME, (fort[-1] + 1) * FRAME)] if fort else []
    l.vad = EndDetector(0.55, detecte)
    l.vad.parole = lambda chunks: bool(detecte(np.concatenate(chunks).astype("float32") / 32768.0))    # sans remise à niveau
    return l


class _Whisper:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio, **kw):
        return [types.SimpleNamespace(text=self.text, no_speech_prob=0.02, avg_logprob=-0.3, compression_ratio=1.0)], None


def pris(l, phrase, derniere, depuis) -> bool:
    """La phrase passe-t-elle, entendue sans « Jarvis » `depuis` secondes après sa réponse ?"""
    from jarvis import core
    l.whisper, l.last = _Whisper(phrase), {"parole": 0.0}
    l._fin_parole = 0.0
    core.DERNIERE.update(texte=derniere, t=time.monotonic() - depuis)
    text = l.transcribe(np.zeros(16000, "float32"), True, hotwords="Jarvis")
    return bool(text) and l.for_me(text)


def filtre() -> dict:
    from jarvis import core
    core.journal = lambda *a: None
    l = _ecouteur()
    sortie, vrai = {}, sys.stdout
    for depuis in (3.0, 10.0):
        sys.stdout = io.StringIO()
        try:
            rates = [p for p, d in ORDRES if not pris(l, p, d or "C'est fait.", depuis)]
            bavards = [p for p in PIECE if pris(l, p, METEO, depuis)]
            neuf_rates = [p for p in NEUF_ORDRES if not pris(l, p, "C'est fait.", depuis)]
            neuf_bavards = [p for p in NEUF_PIECE if pris(l, p, METEO, depuis)]
        finally:
            sys.stdout = vrai
        sortie[f"{depuis:.0f}"] = {"rates": rates, "bavards": bavards, "neuf_rates": neuf_rates, "neuf_bavards": neuf_bavards}
    return sortie


# --------------------------------------------------------------------------- délais (temps réel)
LIMITE = 25.0                               # au-delà, on arrête d'attendre (affiché tel quel)


def _trame(niveau):
    from jarvis.voice import FRAME
    return (np.random.default_rng(0).standard_normal(FRAME) * niveau).astype("int16")


def _joue(l, plan, bip=False):
    """plan : [(secondes, niveau)] ; note la fin de la dernière parole. Puis du calme, au niveau du dernier palier."""
    from jarvis.voice import FRAME, SR
    ev = {"stop": False, "bip": 0}
    trames = {n: _trame(n) for n in {n for _, n in plan} | {500}}

    def run():
        suivant = time.monotonic()

        def pousse(niveau):
            nonlocal suivant
            if ev["bip"]:
                ev["bip"] -= 1
                niveau = max(niveau, 500)
            l.q.put(trames[niveau])
            suivant += FRAME / SR
            time.sleep(max(0.0, suivant - time.monotonic()))
        for secondes, niveau in plan:
            for _ in range(int(round(secondes * SR / FRAME))):
                pousse(niveau)
            if niveau > 1000:
                ev["fin"] = time.monotonic()
        while not ev["stop"]:
            pousse(plan[-1][1])

    def on_wake(how=""):                    # le bip d'accueil, capté par le micro
        if how not in ("appui", "suite"):
            ev["bip"] = 2 if bip else 0
    l.on_wake = on_wake
    threading.Thread(target=run, daemon=True).start()
    return ev


def _delai(plan, texte, bip=False, veille=True):
    l = _ecouteur()
    l._flush = lambda: None
    compte = []

    def entend(audio, cout, qui):
        compte.append(qui)
        time.sleep(cout)
        fort = np.sqrt(np.mean((audio * 32768) ** 2)) > 700
        return (texte.pop(0) if isinstance(texte, list) and texte else texte if isinstance(texte, str) else "") if fort else ""
    l.transcribe = lambda a, strict=False, hotwords=None: entend(a, 0.35, "grand")
    l.quick_text = lambda a, hotwords="Jarvis", model=None: entend(a, 0.08, "base")
    vrai, sys.stdout = sys.stdout, io.StringIO()
    try:
        ev = _joue(l, plan, bip)
        res = []

        def ecoute():
            if veille:
                l.wait_for_wake()
            res.append((l.listen(6.0, strict=not veille), time.monotonic()))
        fil = threading.Thread(target=ecoute, daemon=True)
        fil.start()
        fil.join(LIMITE)                    # la 0.44 enregistrait jusqu'à 300 s dans un bruit constant
        l.cancel.set()
        rendu, t = res[0] if res else ("(toujours en écoute)", time.monotonic())
    finally:
        ev["stop"] = True
        sys.stdout = vrai
    return {"s": round(t - ev["fin"], 2), "rendu": rendu, "transcriptions": len(compte)}


def delais() -> dict:
    n = 250                                 # bruit de fond constant (ventilateur), au-dessus du seuil de 120
    return {
        "« Jarvis, ouvre Chrome »": _delai([(0.8, 30), (1.6, 3000), (0.1, 30)], "Jarvis, ouvre Chrome."),
        "la même, bip capté par le micro": _delai([(0.8, 30), (1.6, 3000), (0.1, 30)], "Jarvis, ouvre Chrome.", bip=True),
        "« Jarvis, raconte… » (pas un ordre direct)": _delai([(0.8, 30), (2.4, 3000), (0.1, 30)],
                                                             "Jarvis, raconte-moi l'histoire de la tour Eiffel."),
        "conversation ouverte, « ouvre Chrome »": _delai([(0.8, 30), (1.3, 3000), (0.1, 30)], "Ouvre Chrome.", veille=False),
        "bruit de fond constant, « Jarvis, ouvre Chrome »": _delai([(3.0, n), (1.6, 3000), (0.1, n)], "Jarvis, ouvre Chrome."),
    }


# --------------------------------------------------------------------------- comparaison
def mesure(racine: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(racine))
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--racine", str(racine), "--json"], cwd=racine, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=600)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise RuntimeError(r.stderr[-1500:])


def ancienne(revision: str) -> Path | None:
    r = subprocess.run(["git", "-C", str(ICI), "archive", revision], capture_output=True)
    if r.returncode:
        return None
    d = Path(tempfile.mkdtemp(prefix="banc-ecoute-"))
    tarfile.open(fileobj=io.BytesIO(r.stdout)).extractall(d, filter="data")
    return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--avant", default=REFERENCE)
    ap.add_argument("--detail", action="store_true")
    ap.add_argument("--racine")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.json:
        return print("\n" + json.dumps({"filtre": filtre(), "delais": delais()}, ensure_ascii=False))
    versions = [("après", mesure(ICI))]
    vieux = ancienne(a.avant)
    if vieux is not None:
        versions.insert(0, ("avant", mesure(vieux)))
    print(f"{len(ORDRES)} phrases d'ordre, {len(PIECE)} phrases de la pièce (sans « Jarvis »)")
    for nom, m in versions:
        for depuis, f in m["filtre"].items():
            print(f"  {nom} | {depuis:>2} s après sa réponse | ordres acceptés {len(ORDRES) - len(f['rates'])}/{len(ORDRES)}"
                  f" | pièce rejetée {len(PIECE) - len(f['bavards'])}/{len(PIECE)}"
                  f" || phrases neuves : {len(NEUF_ORDRES) - len(f['neuf_rates'])}/{len(NEUF_ORDRES)}"
                  f" et {len(NEUF_PIECE) - len(f['neuf_bavards'])}/{len(NEUF_PIECE)}")
            if a.detail:
                print("      ordres refusés :", " / ".join(f["rates"] + f["neuf_rates"]) or "aucun")
                print("      pièce acceptée :", " / ".join(f["bavards"] + f["neuf_bavards"]) or "aucune")
    print("Délais simulés (fin de parole → demande rendue, nombre de transcriptions)")
    for cas in versions[-1][1]["delais"]:
        print(f"  {cas:52} " + " | ".join(f"{nom} {m['delais'][cas]['s']:.2f} s ({m['delais'][cas]['transcriptions']})" for nom, m in versions))
        if a.detail:
            print("      " + " | ".join(f"{nom} : {m['delais'][cas]['rendu']!r}" for nom, m in versions))


if __name__ == "__main__":
    main()
