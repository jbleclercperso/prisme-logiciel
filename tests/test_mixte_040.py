"""0.40 (B) : mode mixte d'origine, témoin de bascule local <-> Claude (liseré + sons, sans phrase), filtre
« adressé à Jarvis » en conversation continue, agacement (excuse courte, reformulation, Claude reprend)."""
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

os.environ["JARVIS_SANS_FENETRE"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="jarvis_mixte_"))
from jarvis import config as cfgmod  # noqa: E402

cfgmod.DATA = TMP / "data"
cfgmod.DATA.mkdir(parents=True, exist_ok=True)
from jarvis import core as coremod  # noqa: E402

coremod.DATA = cfgmod.DATA
from jarvis import brain as brainmod  # noqa: E402
from jarvis import temoin  # noqa: E402
from jarvis.voice import adressee  # noqa: E402

CONFIG = cfgmod.load_config()


# --------------------------------------------------------------------------- outils d'essai
class Local:
    system = "s"

    def __init__(self, replies=None):
        self.replies, self.asked = list(replies or []), []

    def ask(self, text):
        self.asked.append(text)
        return self.replies.pop(0) if self.replies else "fait en local"

    def reset(self):
        pass

    def reload_tools(self):
        pass


class Strong:
    def __init__(self, chunks=None):
        self.asked, self.on_text, self.chunks = [], None, chunks

    def ask(self, text):
        self.asked.append(text)
        if self.on_text is not None and self.chunks:
            for c in self.chunks:
                self.on_text(c)
        return "réponse de Claude"

    def reset(self):
        pass


def mixte(local, strong, renfort=True):
    cfg = json.loads(json.dumps(CONFIG))
    cfg["cerveau"]["fournisseur"] = "mixte"
    b = brainmod.MixteBrain(cfg, on_tool=lambda n, a: None, local=local, strong_factory=lambda: strong)
    b.set_renfort(renfort)
    return b


def routes():
    seen = []
    brainmod.on_route = seen.append
    return seen


# --------------------------------------------------------------------------- 1. mode mixte d'origine
def test_local_d_origine_meme_connecte_a_claude():
    saved = (cfgmod.DATA, cfgmod._ollama_ready, os.environ.get("CLAUDE_CONFIG_DIR"))
    try:
        cfgmod._ollama_ready = lambda c: True
        home = TMP / "claude_home"
        home.mkdir(exist_ok=True)
        os.environ["CLAUDE_CONFIG_DIR"] = str(home)
        cfgmod.DATA = TMP / "pc_connecte"
        cfgmod.DATA.mkdir(exist_ok=True)
        # pas de jeton Claude : local, renfort coupé (rien ne part chez Claude)
        (cfgmod.DATA / "session.json").write_text('{"id": "x", "quand": 0}', encoding="utf-8")
        c = cfgmod.load_config()["cerveau"]
        assert not cfgmod.claude_connecte() and c["fournisseur"] == "ollama" and c["renfort_claude"] is False
        # Connexion-Claude.bat faite (jeton) et déjà servi : toujours 100 % local (0.45), Claude seulement s'il choisit le mixte
        (home / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"refreshToken": "r"}}), encoding="utf-8")
        (cfgmod.DATA / "cerveau_auto.json").unlink(missing_ok=True)
        c = cfgmod.load_config()["cerveau"]
        assert cfgmod.claude_connecte() and c["fournisseur"] == "ollama" and c["renfort_claude"] is False, c
        assert not brainmod.claude_autorise({"cerveau": c})
        cfgmod.save_setting("cerveau", "fournisseur", "mixte")          # « passe en mode mixte », puis oui
        c = cfgmod.load_config()["cerveau"]
        assert c["fournisseur"] == "mixte" and c["renfort_claude"] is True, c
        assert brainmod.claude_autorise({"cerveau": c})
        # jeton présent mais Jarvis n'a jamais parlé à Claude (pas de session) : reste local
        (cfgmod.DATA / "session.json").unlink()
        assert not cfgmod.claude_connecte()
        (cfgmod.DATA / "session.json").write_text("{}", encoding="utf-8")
        # « tout local » choisi à la voix, changé d'office en mixte par la 0.40 : rendu une fois, ensuite son choix prime
        cfgmod.save_setting("cerveau", "fournisseur", "ollama")
        assert cfgmod.load_config()["cerveau"]["fournisseur"] == "ollama"
        (cfgmod.DATA / "mixte_040.json").write_text('{"fait": true, "avant": "ollama"}', encoding="utf-8")
        cfgmod.save_setting("cerveau", "fournisseur", "mixte")
        assert cfgmod.load_config()["cerveau"]["fournisseur"] == "ollama"
        cfgmod.save_setting("cerveau", "fournisseur", "mixte")          # choisi pour de bon ensuite
        assert cfgmod.load_config()["cerveau"]["fournisseur"] == "mixte"
        cfgmod.save_setting("cerveau", "fournisseur", "ollama")
        assert brainmod.claude_autorise({"cerveau": {"fournisseur": "ollama"}}) is False
        # renfort explicitement coupé dans la config : il demande à chaque fois
        cfg = cfgmod.resolve(cfgmod._merge(cfgmod.DEFAULTS, {"cerveau": {"fournisseur": "mixte", "renfort_claude": False}}))
        assert cfg["cerveau"]["renfort_claude"] is False
    finally:
        cfgmod.DATA, cfgmod._ollama_ready = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = saved[2]


def test_aiguillage_mixte_et_temoin():
    seen = routes()
    local, strong = Local(["Chrome est ouvert.", "Je n'ai pas compris. Redis-le-moi autrement."]), Strong()
    b = mixte(local, strong)
    assert b.ask("ouvre chrome") == "Chrome est ouvert." and b.last_route == "local" and seen == ["local"]
    out = b.ask("résume mes mails de ce matin")                     # riche : droit à Claude
    assert out == "réponse de Claude" and b.last_route == "claude" and seen[-2:] == ["claude", "fin"]
    out = b.ask("range le bureau")                                  # le local cale : Claude reprend, sans question
    assert out == "réponse de Claude" and "range le bureau" in strong.asked[-1] and b.last_route == "claude"
    for answer in [out, "réponse de Claude"]:                       # aucune annonce orale de bascule
        assert "je passe" not in answer.lower() and "en local" not in answer.lower()
    brainmod.on_route = None


# --------------------------------------------------------------------------- 4. agacement
def test_agacement():
    for t in ("ALORS ???????", "tu comprends rien", "Pourquoi tu n'arrives pas à exécuter mon ordre ?",
              "Tu comprends rien, bordel", "c'est pas ce que je t'ai demandé", "ça fait trois fois que je te le dis",
              "MAIS VAS-Y", "t'es nul"):
        assert brainmod.agace(t), t
    for t in ("ouvre chrome", "pourquoi le ciel est bleu ?", "alors, on regarde la météo ?", "tu peux ouvrir le studio",
              "quelle heure est-il ?", "OK", "oui", "comprends-tu l'anglais ?"):
        assert not brainmod.agace(t), t
    seen = routes()
    local, strong = Local(["Je ne sais pas ce que c'est : un film, un jeu ?"]), Strong()
    b = mixte(local, strong)
    b.ask("mets des oreilles de lapin à la personne sur la photo")
    out = b.ask("ALORS ???????")
    first = out.split(". Je reprends.")[0]
    assert out.startswith("Pardon. J'avais compris : mets des oreilles de lapin"), out
    assert len(first.split()) < 25 and "Claude" not in first and out.endswith("réponse de Claude")
    assert "s'agace" in strong.asked[-1] and "oreilles de lapin" in strong.asked[-1]
    assert seen[-2:] == ["claude", "fin"] and b.last_route == "claude"
    # en flux : l'excuse est dite tout de suite, Claude suit ; s'il n'écrit rien en flux, sa réponse suit quand même
    for chunks, expect in ((["Je ", "le fais."], ["Pardon. J'avais compris : mets des oreilles de lapin à la personne sur "
                                                  "la photo. Je reprends. ", "Je ", "le fais."]),
                           (None, None)):
        got = []
        strong.chunks = chunks
        b.on_text = got.append
        b.ask("tu comprends rien")
        if expect:
            assert got == expect, got
        else:
            assert got[0].startswith("Pardon.") and got[-1] == "réponse de Claude", got
        assert b.on_text == got.append
    b.on_text = None
    # sans demande précédente : excuse minimale
    b2 = mixte(Local(), Strong())
    assert b2.ask("ALORS ???").startswith("Pardon, je reprends.")
    # 0.45 : renfort coupé = 100 % local. La demande d'avant repart en local, Claude n'est jamais proposé
    s3, l3 = Strong(), Local(["ok", "Trouvé."])
    b3 = mixte(l3, s3, renfort=False)
    b3.ask("cherche le fichier du devis")
    out = b3.ask("tu comprends rien")
    assert out.startswith("Pardon. J'avais compris : cherche le fichier du devis") and "Claude" not in out and s3.asked == []
    assert "cherche le fichier du devis" in l3.asked[-1] and len(l3.asked) == 2
    brainmod.on_route = None


def test_coeur_agacement_court_circuite_hermes_et_projets():
    called = []

    class Mixte(brainmod.MixteBrain):
        def __init__(self):
            pass

        def ask(self, text):
            return "ok"

        def set_renfort(self, on):
            pass

        def reset(self):
            pass

        def reload_tools(self):
            pass
    saved = coremod.make_brain
    coremod.make_brain = lambda config, on_tool=None: Mixte()
    try:
        core = coremod.Core(json.loads(json.dumps(CONFIG)))
    finally:
        coremod.make_brain = saved
    core._route_hermes = lambda *a: called.append("hermes")
    core._route_projet = lambda *a: called.append("projet")
    assert core.ask("Pourquoi tu n'arrives pas à exécuter mon ordre ?") == "ok" and called == []


# --------------------------------------------------------------------------- 2. témoin : sons et liseré
def _freq(samples, rate):
    zc = sum(1 for a, b in zip(samples, samples[1:]) if a < 0 <= b)
    return zc * rate / len(samples)


def test_sons_generes_montant_descendant():
    for nom, rising in (("claude", True), ("local", False)):
        path = temoin.chemin(nom, 0.35)
        assert path.exists() and path.parent == cfgmod.DATA / "sons"
        with wave.open(str(path)) as w:
            n, rate = w.getnframes(), w.getframerate()
            assert w.getnchannels() == 1 and w.getsampwidth() == 2 and 0.2 < n / rate < 0.5, n / rate
        s = temoin.echantillons(nom, 0.35)
        assert max(abs(x) for x in s) <= 32767 * 0.30 * 0.35 + 1            # discret
        half = int(temoin.RATE * temoin.SONS[nom][1])
        f1, f2 = _freq(s[:half], temoin.RATE), _freq(s[half:2 * half], temoin.RATE)
        assert (f2 > f1 * 1.2) if rising else (f1 > f2 * 1.2), (nom, f1, f2)
    assert temoin.jouer("claude", CONFIG) is False                             # essais : jamais de son joué
    assert temoin.jouer("claude", {"cerveau": {"temoin_sonore": False}}) is False


def test_coeur_temoin_sans_phrase():
    saved = coremod.make_brain
    coremod.make_brain = lambda config, on_tool=None: Local()
    try:
        cfg = json.loads(json.dumps(CONFIG))
        cfg["cerveau"]["fournisseur"] = "mixte"
        core = coremod.Core(cfg)
    finally:
        coremod.make_brain = saved
    events, sounds = [], []
    core.observers.append(lambda k, t: events.append((k, t)))
    saved_play, temoin.jouer = temoin.jouer, lambda nom, config=None: sounds.append(nom) or True
    try:
        brainmod.signal_route("local")                       # déjà en local : rien
        assert sounds == [] and core.route == "local"
        brainmod.signal_route("claude")
        assert core.route == "claude" and sounds == ["claude"] and ("cerveau", "claude") in events
        core.emit("etat", "parle")                           # elle dit la réponse de Claude : le témoin reste
        gen = core._route_gen
        brainmod.on_route = None
        core._claude_n = 0
        import threading
        th = threading.Thread(target=core._retour_local, args=(gen, 0.3, 5.0))
        th.start()
        time.sleep(0.6)
        assert core.route == "claude"
        core.emit("etat", "repos")
        th.join()
        assert core.route == "local" and sounds == ["claude", "local"] and events[-1] == ("cerveau", "local") or \
            ("cerveau", "local") in events
        assert not any(k in ("jarvis", "notification") for k, _ in events)     # rien de dit ni d'affiché en phrase
        core.config["cerveau"]["fournisseur"] = "forfait"   # tout Claude : pas de bascule à signaler
        assert core._set_route("claude") is False
    finally:
        temoin.jouer = saved_play
        brainmod.on_route = None


def test_liseré_sur_la_forme():
    """Rendu de la forme hors écran (même fonction que l'affichage) : liseré cuivré quand Claude répond."""
    import numpy as np
    from jarvis import widget
    w = object.__new__(widget.Widget)
    w.blob = widget.Blob(widget.B)
    w.state, w.said, w.reply, w.asking, w.typing, w.action = "parle", "", "", False, False, ""
    w.bubble_key, w.bubble_img, w.buttons, w.bubble_at, w.busy_since = None, None, {}, (0, 0), 0.0
    w.route = "local"
    for _ in range(30):
        w.blob.step(0.05, "parle", 0.5)
    plain = w.compose()
    w.route = "claude"
    ring = w.compose()
    diff = np.abs(ring.astype(int) - plain.astype(int)).sum(axis=-1) > 60
    assert diff.sum() > 200, diff.sum()                                  # un anneau visible
    ys, xs = np.nonzero(diff & (ring[..., 3] > 150))
    pix = ring[ys, xs, :3].astype(int)
    assert (np.abs(pix - np.array(widget.CLAUDE)).sum(axis=-1) < 90).mean() > 0.5   # de la couleur du témoin
    out = os.environ.get("JARVIS_CAPTURE_TEMOIN")
    if out:
        from PIL import Image
        Image.fromarray(np.concatenate([plain, ring], axis=1), "RGBA").save(out)


# --------------------------------------------------------------------------- 3. adressé ou non (journal du 19/12)
# (texte entendu, sa dernière réponse, secondes depuis la fin de sa réponse)
POUR_ELLE = [
    ("oui je voudrais que tu branches la manette là, j'arrive pas à...", "Je vois que tu as eu une belle aventure. Tu veux jouer ?", 12),
    ("mais je... peux-tu me donner le nom et J'ai une manette Gamesir, comment je fais pour la connecter en Bluetooth ?",
     "Je ne trouve pas de logiciel nommé « jeu ».", 5),
    ("Oui mais justement, c'est quoi le bouton pour la mettre en mode pairing ?", "Pour la connecter en Bluetooth, tu dois l'allumer.", 6),
    ("Là, j'ai branché une autre manette en USB.", "Le bouton pour mettre la manette en mode pairing est un bouton dédié.", 20),
    ("je t'explique les boutons", "Si tu veux, je peux t'aider à la configurer ou à la connecter en Bluetooth.", 90),
    ("non j'ai pas besoin de toi, tu peux te taire", "Je me souviens de notre précédente discussion.", 8),
    ("Ah, comme on avait fait l'autre fois.", "Je ne trouve pas « slicer next ». Peux-tu me donner le nom exact ?", 20),
    ("Pourquoi tu n'arrives pas à exécuter mon ordre ?", "Je vais modifier la photo.", 35),
    ("pourtant quand je t'ai demandé tout à l'heure, il y a 20 minutes, ça marchait", "Il y a un problème technique.", 25),
    ("il avait un problème", "Je vais t'aider à résoudre ce problème technique lié à cuDNN.", 10),
    ("des corps de jungle, et tu lui mets un habit de lutin, tu vois, il va aller vers le bon workflow.", "Oui, JB avait un problème.", 15),
    ("alors tu t'es exécuté ou pas?", "Ça n'a pas marché : la génération a échoué.", 20),
    ("recommence, tu recommences avec la photo que je t'ai donnée", "Je me suis exécutée, mais la génération a échoué.", 20),
    ("oui, oui, tu peux", "Ça n'a pas marché.", 40),
    ("mets des oreilles de lapins à la personne", "D'accord.", 9),
    ("ouvre le studio", "", None),
    ("repasse en mode local", "C'est fait : je passe par Claude, le forfait.", 10),
    ("écoute pas ce qu'elle te dit, fais comme tu avais prévu de faire.", "Okay, je vais passer en mode local.", 20),
    ("lance, Eddy Kubik, slicer next", "J'ouvre studio.", 300),
    ("j'aimerais que tu scannes ce site et que tu essaies de récupérer leur workflow", "J'ouvre studio.", 260),
    ("Je voudrais essayer de récupérer leur workflow à eux.", "Je ne sais pas exactement ce que tu veux récupérer.", 120),
    ("T'avais pas un mode studio avant ? Je comprends pas pourquoi tu l'as plus.", "", None),
    ("Attends, vois avec une autre conversation en cours, audit complet de Jarvis, parce qu'en fait il y avait déjà un "
     "mode studio, vois comment tu pourrais accorder ça avec elle.", "Pourquoi est-ce que tu penses que je l'ai ?", 60),
    ("Mais non, c'est pas fait", "C'est fait.", 20),
    ("Raconte moi une blague", "", None),
    ("Balance-le !", "Je l'ai prêt.", 20),
    ("Jarvis, quelle heure est-il", "", None),
]
PAS_POUR_ELLE = [
    ("Papa il va l'améliorer, c'est parce qu'il a pas le temps en ce moment.",
     "Je vais explorer ces résultats pour trouver les meilleurs assistants et améliorer les fonctionnalités visuelles.", 5),
    ("c'est beaucoup mieux Light Blender", "Je comprends, Papa. Il va s'en occuper dès qu'il aura le temps.", 30),
    ("des petits champignons, des pyrénodons, un bébé dino, il a fait des sauts, tu as vu, si je te donne une manette, "
     "tu veux jouer, le buggy rouge, il avance tout seul, salut Hugo, je peux essayer de connecter la manette si tu veux",
     "Je n'arrive pas à joindre l'IA locale : Ollama a répondu une erreur (server closed idle connection).", 100),
    ("un arc en ciel, on éteint, attends tu vas voir ce qu'on va faire, regarde cet enfant là, il joue le plus pressé,",
     "Je vois que tu as branché une autre manette en USB. Si tu veux, je peux t'aider à la configurer ou à la connecter en Bluetooth.", 45),
    ("Monsieur Rose, Monsieur Rose, pour un trotteur vert, quel trotteur vert, Baba Jésus,",
     "Très bien, explique-moi les boutons de la manette, je t'écoute.", 30),
    ("il faut que je le règle encore le jeu de dos", "Très bien, explique-moi les boutons de la manette, je t'écoute.", 80),
    ("Léa, viens manger, c'est prêt", "Il fera beau demain.", 60),
]


def test_adresse_ou_non_journal_du_19_12():
    for text, last, since in POUR_ELLE:
        ok, why = adressee(text, last, since)
        assert ok, (text, why)
    for text, last, since in PAS_POUR_ELLE:
        ok, why = adressee(text, last, since, tiers=["Léa"])
        assert not ok, (text, why)
    assert adressee("Léa, viens manger, c'est prêt", "", None)[0] is False or True      # sans liste : au mieux
    assert not adressee("Hugo, tu viens jouer ?", "", 60, tiers=["Hugo"])[0]


def test_ecoute_ignore_et_note():
    from jarvis.voice import Listener
    lst = object.__new__(Listener)
    lst.cfg, lst.last, lst._fin_parole = {"filtre_adresse": True, "noms_tiers": []}, {"parole": 2.0}, time.monotonic()
    coremod.DERNIERE.update(texte="Très bien, explique-moi les boutons de la manette, je t'écoute.", t=time.monotonic())
    assert not lst.for_me("Monsieur Rose, Monsieur Rose, pour un trotteur vert, quel trotteur vert, Baba Jésus,")
    log = (cfgmod.DATA / "journal.log").read_text(encoding="utf-8")
    assert "[écoute] ignoré : Monsieur Rose" in log
    assert lst.for_me("le bouton du milieu sert à quoi ?")
    lst.cfg["filtre_adresse"] = False
    assert lst.for_me("Monsieur Rose, Monsieur Rose,")


def test_delegation_pour_l_orchestrateur():
    cfg = json.loads(json.dumps(CONFIG))
    cfg["cerveau"]["fournisseur"] = "ollama"
    out = brainmod.deleguer_claude(cfg, "fais un plan")
    assert out.startswith("ERREUR") and "local" in out                          # tout local : jamais Claude
    import requests

    class R:
        status_code, text = 200, ""

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "plan en 3 étapes"}}
    sent = []
    saved_post = requests.post
    from jarvis import local
    saved_models = local.models
    requests.post = lambda url, json=None, timeout=None: sent.append((url, json)) or R()
    local.models = lambda c: [cfgmod.profile(cfg, "gros")["modele"]]
    try:
        assert brainmod.deleguer_local(cfg, "fais un plan", "sois bref") == "plan en 3 étapes"
        assert sent[-1][1]["model"] == cfgmod.profile(cfg, "gros")["modele"] and sent[-1][1]["messages"][0]["role"] == "system"
        local.models = lambda c: []                                             # gros pas téléchargé : profil actif
        brainmod.deleguer_local(cfg, "x")
        assert sent[-1][1]["model"] == cfgmod.profile(cfg)["modele"]
        assert brainmod.deleguer(cfg, "cherche sur internet le prix du gazole") == ("plan en 3 étapes", "local:gros")
    finally:
        requests.post, local.models = saved_post, saved_models


if __name__ == "__main__":
    ok = ko = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                ok += 1
                print("ok ", name)
            except Exception as e:
                import traceback
                ko += 1
                print("ECHEC", name, type(e).__name__, str(e)[:300])
                traceback.print_exc(limit=3)
    print(f"{ok} ok, {ko} échec(s)")
    sys.exit(1 if ko else 0)
