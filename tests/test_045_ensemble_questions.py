"""Jarvis 0.45, tous les lots ensemble : ce qui est vraiment envoyé au modèle pour des questions (vrai Core, vrai cerveau
local, faux Ollama) : outils, extraits joints, cache d'Ollama, délai avant l'appel, réponses mal formées.
Lancer : python tests/test_045_ensemble_questions.py"""
import contextlib
import copy
import io
import json
import re
import socket
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402
import test_045_cerveau as T  # noqa: E402  (réglages, faux Ollama)
from test_045_cerveau import appel, dit  # noqa: E402

from jarvis import brain, config as C, core as K, gardes, ressources, tools, web_voix  # noqa: E402
from jarvis.tools import registry, voir_ecran  # noqa: E402

C.DATA = K.DATA = Path(tempfile.mkdtemp(prefix="jarvis-045-q-"))
CANBERRA = "Canberra est la capitale de l'Australie."
Q, ORDRE = "Quelle est la capitale de l'Australie ?", "mets le volume à trente"
PAGE = "\n".join(f"Paragraphe {i} : la pompe à chaleur consomme trois fois moins d'électricité qu'un radiateur ordinaire." for i in range(40))


@contextlib.contextmanager
def ensemble(script, sorties=None, directs=False):
    """Vrai Core + vrai OllamaBrain. sorties : outil -> texte rendu (les autres rendent « OK ») ; arguments vérifiés
    par le vrai registre. Donne (core, faux Ollama, appels exécutés, morceaux dits)."""
    b, garde, lire = T.neuf(), K.make_brain, voir_ecran.lire_fenetre
    b.warm = lambda: None
    cfg = copy.deepcopy(T.CFG)
    cfg.update(ordres_directs=directs)
    cfg["artefacts"] = {**(cfg.get("artefacts") or {}), "reponses": "jamais"}      # ici, la réponse brute ; les documents : test_045_artefacts.py
    cfg["hermes"]["actif"] = False
    faits, sorties = [], sorties or {}
    funcs = {n: (t.func, t.confirm) for n, t in registry.TOOLS.items()}

    def faux(n):
        def f(**a):
            faits.append((n, a))
            return sorties.get(n, "OK")
        return f
    K.make_brain = lambda c, on_tool=None: b
    voir_ecran.lire_fenetre = lambda: {"titre": "Chauffage - Chrome", "appli": "chrome", "texte": PAGE, "selection": "", "visible": ""}
    try:
        for n, t in registry.TOOLS.items():
            t.func, t.confirm = faux(n), None
        with contextlib.redirect_stdout(io.StringIO()), T.Faux(script) as f:
            K.tools.execute = registry.execute
            c = K.Core(cfg)
            c.confirm = tools.runtime.confirm = lambda *a, **k: False
            yield c, f, faits
    finally:
        K.make_brain, voir_ecran.lire_fenetre = garde, lire
        for n, (fn, conf) in funcs.items():
            registry.TOOLS[n].func, registry.TOOLS[n].confirm = fn, conf


def pose(question, script, sorties=None):
    """Rend (réponse, dit au fil de l'écriture, affiché, outils exécutés, nombre d'appels du modèle)."""
    with ensemble(script, sorties) as (c, f, faits):
        flux, dits = [], []
        c.observers.append(lambda k, t: dits.append(t) if k == "jarvis" else None)
        rep = c.ask(question, stream=flux.append)
        return rep, "".join(flux), dits, faits, len(f.corps)


def noms(corps):
    return [t["function"]["name"] for t in corps["tools"]]


# --------------------------------------------------------------------------- outils
def test_question_generale_socle_seul():
    socle = set(registry.socle_local())
    for q in ("Pourquoi les volets se ferment tout seuls ?|Comment ouvrir un compte bancaire ?|Quelle est la taille de la tour Eiffel ?|"
              "Explique la différence entre la relativité restreinte et la relativité générale|Écris-moi un poème sur la mer|"
              "Comment enlever une tache de vin ?|Explique-moi la TVA comme si j'avais dix ans.|Quel est le prix du bitcoin ?|"
              "Quel film je pourrais regarder ce soir ?|C'est quoi le meilleur téléphone en ce moment ?|C'est quoi la photosynthèse ?|C'est quoi un rappel de vaccin ?|C'est quoi un fichier zip ?").split("|"):
        assert set(registry.familles(q)) <= socle, (q, set(registry.familles(q)) - socle)


def test_question_sur_ses_affaires_garde_ses_outils():
    for q, n in {"Quels sont mes derniers mails ?": "lire_emails", "Pourquoi mon PC rame ?": "encadre_machine", "J'ai combien de mémoire vive ?": "infos_systeme",
                 "Combien de place il reste sur le disque ?": "plus_gros_dossiers", "Les volets sont fermés ?": "maison",
                 "Est-ce que les volets sont fermés ?": "maison", "C'est quoi le dernier fichier que j'ai téléchargé ?": "fichier_recent",
                 "Qu'est-ce que tu as fait hier ?": "historique", "Quelle est la température de la carte graphique ?": "infos_systeme",
                 "Est-ce qu'il va pleuvoir demain ?": "encadre_meteo", "Comment annuler ce que tu viens de faire ?": "annuler",
                 "C'est quand la marée haute à Granville ?": "marees", "C'est quoi la chanson qui passe ?": "media",
                 "Quelles missions sont en cours ?": "missions", "Compare les deux fichiers": "lire_fichier",
                 "Quel est le numéro de page de ce document ?": "lire_fichier", "Quoi de neuf dans l'actualité ?": "titres_du_jour"}.items():
        assert n in registry.familles(q), (q, registry.familles(q))
    assert "oublier" not in registry.familles("J'ai combien de mémoire vive ?")
    for ordre, n in {"clique sur le bouton du site": "cliquer", "ferme les volets": "maison", "ouvre la page de la Fnac": "ouvrir_url"}.items():
        assert n in registry.familles(ordre), ordre


# --------------------------------------------------------------------------- cache d'Ollama
def _commun(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def test_cache_relu_d_une_question_a_l_autre():
    """Rendu à la façon de Qwen 3.5 (outils, consigne, conversation) : la part de texte nouvelle doit rester petite."""
    qs = ("Quelle est la capitale de l'Australie ?|Pourquoi le ciel est bleu ?|Qui a écrit Les Misérables ?|Comment marche un moteur ?|"
          "Comment ouvrir un compte bancaire ?|Combien pèse un éléphant ?|Pourquoi les volets claquent ?|Raconte-moi une blague|"
          "Quelle est la taille de la tour Eiffel ?|Comment enlever une tache de vin ?|Tu préfères la mer ou la montagne ?|C'est quoi un prisme ?").split("|") * 4
    longue = "Voici une réponse assez longue pour remplir la conversation, avec des mots ordinaires. " * 6
    with ensemble([longue + f"Fin {i}." for i in range(len(qs))]) as (c, f, _):
        prec, neuf, total, coupes = "", 0, 0, 0
        for i, q in enumerate(qs):
            assert c.ask(q) == longue + f"Fin {i}."
            corps = f.corps[-1]
            rendu = json.dumps(corps["tools"], ensure_ascii=False) + "".join(f"<{m['role']}>{m['content']}" for m in corps["messages"])
            nouveau = len(rendu) - _commun(prec, rendu)
            coupes += i > 0 and nouveau > 3000
            neuf, total, prec = neuf + nouveau * (i > 0), total + len(rendu) * (i > 0), rendu
        assert len(f.corps) == len(qs)
        assert neuf / total < 0.12 and coupes <= 5, (neuf / total, coupes)                  # avant : une demande sur trois relue en entier


def test_prechauffage_relit_la_conversation():
    """Après une relecture de fond de la mémoire, la question suivante retrouve consigne, outils ET conversation."""
    with ensemble(["Canberra.", "ok", "Environ 470 000."]) as (c, f, _):
        c.ask(Q)
        c.brain._prewarm(c.brain.model, wait=True)
        c.ask("Et combien d'habitants il y a ?")
        chaud, suite = f.corps[1], f.corps[2]
        assert chaud["tools"] == suite["tools"] and chaud["messages"][:-1] == suite["messages"][:-1] and len(suite["messages"]) == 4
        assert chaud["options"]["num_predict"] == 1 and chaud["options"]["num_ctx"] == suite["options"]["num_ctx"]
        assert [m["content"] for m in c.brain.messages if m["role"] == "assistant"] == ["Canberra.", "Environ 470 000."]


def test_place_d_une_longue_explication():
    with ensemble(["Réponse. " * 60] * 80) as (c, f, _):
        for i in range(39):
            c.ask(f"Pourquoi le ciel est bleu, essai {i} ?")
        for q in ("Explique-moi en détail la pompe à chaleur", "Raconte-moi l'histoire de Napoléon"):
            c.ask(q)
            assert f.corps[-1]["options"]["num_predict"] >= 1300, f.corps[-1]["options"]


# --------------------------------------------------------------------------- écran, web
def test_reponds_a_ce_message_ne_pousse_pas_a_envoyer():
    brouillon = "Bonjour Paul, c'est noté pour jeudi, je t'envoie le devis demain. À bientôt."
    for q in ("Réponds à ce message", "Réponds à ce mail s'il te plaît"):
        with ensemble([brouillon, "NON"]) as (c, f, faits):
            assert c.ask(q) == brouillon and len(f.corps) == 1 and not faits, q
            recu = f.corps[0]["messages"][-1]["content"]
            assert "Écran, lu à l'instant" in recu and "N'envoie rien" in recu.replace("n'envoie", "N'envoie")
            assert not {"cliquer", "taper_texte", "geste"} & set(noms(f.corps[0]))
    with ensemble([brouillon, appel(("ecrire_mail", {"a_qui": "Paul", "message": "ok"})), "Mail envoyé à Paul."]) as (c, f, faits):
        c.ask("Réponds à ce message et envoie un mail à Paul")                      # là, l'envoi est demandé
        assert [n for n, _ in faits] == ["ecrire_mail"]


def test_ecran_joint_sans_outils_de_souris():
    for q in ("C'est quoi ce truc affiché à l'écran ?", "Ça veut dire quoi ce message d'erreur à l'écran ?", "Résume cette page", "Tu vois quoi sur mon écran ?"):
        with ensemble(["C'est un article sur le chauffage."]) as (c, f, _):
            c.ask(q)
            assert "Écran, lu à l'instant" in f.corps[0]["messages"][-1]["content"], q
            assert set(noms(f.corps[0])) == set(registry.socle_local()), (q, noms(f.corps[0]))
    for q in ("affiche à l'écran mes tâches", "Ça veut dire quoi ce mot : procrastiner ?", "ça veut dire quoi procrastiner ?"):
        assert not voir_ecran.concerne(q), q


def test_web_pas_pour_un_palmares_passe():
    for q in ("Qui a gagné la coupe du monde 2018 ?", "qui a remporté la finale 2010 ?"):
        assert web_voix.web_doffice(q) is None, q
    for q in ("Quel est le prix du bitcoin ?", "quel est le prix de la RTX 5090", "ils ont fait combien les Bleus hier soir ?"):
        assert web_voix.web_doffice(q), q


# --------------------------------------------------------------------------- délai avant l'appel
def test_comfyui_ferme_ne_coute_rien():
    """Sous Windows, un port fermé fait attendre tout le délai : 0,6 s perdue à chaque question (deux adresses)."""
    garde, prises = [], []
    for _ in range(2):                              # file d'attente pleine : la connexion n'aboutit pas, comme sous Windows
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(0)
        prises.append(s.getsockname()[1])
        garde.append(s)
        for _ in range(3):
            x = socket.socket()
            x.setblocking(False)
            x.connect_ex(("127.0.0.1", prises[-1]))
            garde.append(x)
    cfg = {"creation": {"comfyui_url": f"http://127.0.0.1:{prises[0]}", "port_jarvis": prises[1]}}
    actif, dernier = ressources.ACTIF, dict(ressources.dernier)
    ressources.ACTIF = ""
    ressources.dernier.clear()
    try:
        ressources._vu_comfy.update(t=0.0, gen=False, ferme={})
        t0 = time.perf_counter()
        assert ressources.comfy_genere(cfg) is False and time.perf_counter() - t0 < 0.3
        ressources._vu_comfy["t"] = 0.0
        t0 = time.perf_counter()
        assert ressources.comfy_genere(cfg) is False and time.perf_counter() - t0 < 0.03
    finally:
        ressources.ACTIF = actif
        ressources.dernier.update(dernier)
        ressources._vu_comfy.update(t=0.0, gen=False, ferme={})
        [x.close() for x in garde]


def test_delai_avant_le_modele():
    with ensemble(["Voilà."] * 40) as (c, f, _):
        time.sleep(0.8)                             # ordres vocaux chargés en fond au démarrage
        from jarvis import direct
        assert direct._voix_charges is not None
        for q in ("Pourquoi le ciel est bleu ?", "C'est quoi le numéro de Paul ?", "Tu te souviens du couvreur ?", "Pourquoi mon PC rame ?"):
            t0 = time.perf_counter()
            c.ask(q)
            assert time.perf_counter() - t0 < 0.15, q


# --------------------------------------------------------------------------- modèle qui se comporte mal
def test_appel_ecrit_sous_toutes_ses_formes():
    for texte in ('{"name": "volume", "arguments": {"action": "niveau", "niveau": 30}}',
                  '```json\n{"name": "volume", "parameters": {"niveau": 30}}\n```',
                  '<tool_call>\n{"name": "volume", "arguments": {"niveau": 30}}\n</tool_call>',
                  'Je règle ça.\n<tool_call>\n{"name": "volume", "arguments": {"niveau": 30}}\n</tool_call>',
                  '<tool_call>\n<function=volume>\n<parameter=niveau>\n30\n</parameter>\n</function>\n</tool_call>',
                  '[TOOL_CALLS][{"name": "volume", "arguments": {"niveau": 30}}]',
                  'volume(niveau=30)', '```tool_code\nvolume(action="niveau", niveau=30)\n```'):
        rep, flux, dits, faits, n = pose(ORDRE, [texte, "Volume à trente."], {"volume": "Volume à 30 %."})
        assert faits == [("volume", {"action": "niveau", "niveau": 30})] and rep == flux == dits[0] == "Volume à trente." and n == 2, (texte, faits, rep, flux)
    deux = '<tool_call>{"name": "volume", "arguments": {"niveau": 30}}</tool_call><tool_call>{"name": "ouvrir_application", "arguments": {"nom": "Spotify"}}</tool_call>'
    assert [n for n, _ in pose("mets le volume à trente et lance Spotify", [deux, "C'est réglé et Spotify est lancé."])[3]] == ["volume", "ouvrir_application"]


def test_noms_et_arguments_approches():
    def fait(q, nom, args, rendu="Volume à trente."):
        rep, flux, _, faits, n = pose(q, [appel((nom, args)), rendu])
        assert rep == flux == rendu and n == 2, (nom, args, rep, faits)
        return faits
    attendu = [("volume", {"action": "niveau", "niveau": 30})]
    for nom, args in (("Volume", {"niveau": "30"}), ("functions.volume", {"niveau": 30}), ("volume", {"niveaux": 30}),
                      ("volume", '{"niveau": 30}'), ("volume", {"action": "niveau", "level": 30})):
        assert fait(ORDRE, nom, args) == attendu, (nom, args)
    assert fait(Q, "repondre_web", {"query": "capitale Australie", "language": "fr"}, CANBERRA) == [("repondre_web", {"question": "capitale Australie"})]
    # sans risque seulement : rien de deviné quand le sens n'est pas sûr
    garde, vu = registry.TOOLS["supprimer"].func, []
    registry.TOOLS["supprimer"].func = lambda **a: vu.append(a) or "OK"
    try:
        for args in ({"sauf": "C:/a.txt"}, {"tout": True}, {"chemin": "C:/a.txt", "sauf": "C:/b.txt"}):
            assert registry.execute("supprimer", args).startswith("ERREUR") and not vu, args
    finally:
        registry.TOOLS["supprimer"].func = garde
    assert registry.nom_proche("supprimer_tout") == "supprimer_tout" and "Outils proches : volume" in registry.execute("regler_volume", {})


def test_reponses_mal_habillees():
    for brut in (f'{{"reponse": "{CANBERRA}"}}', f'```json\n{{"answer": "{CANBERRA}"}}\n```', "[vendredi 25/12/2026 03:16] " + CANBERRA, "Vendredi 25/12/2026 03:27\n\n" + CANBERRA,
                 "Jarvis : " + CANBERRA, CANBERRA + "<|im_end|>", CANBERRA + "\n\n" + CANBERRA, "(Contrôle de Jarvis : réponds.) " + CANBERRA,
                 "<think>Hmm.</think>\n" + CANBERRA):
        rep, flux, dits, _, n = pose(Q, [brut, "NON"])
        assert rep == CANBERRA and flux.strip() == CANBERRA and dits == [CANBERRA] and n == 1, (brut, rep, flux, n)
        morceaux = re.findall(r"\s*\S+", brut)                      # et mot à mot
        rep, flux, _, _, n = pose(Q, [dit("", morceaux=morceaux), "NON"])
        assert rep == CANBERRA and flux.strip() == CANBERRA and n == 1, (brut, rep, flux, n)


def test_bonnes_reponses_intactes():
    refrain = "La mer, la mer, toujours recommencée, et le vent du matin.\nLe vent se lève.\nLa mer, la mer, toujours recommencée, et le vent du matin.\nJe rêve."
    for q, r in (("Écris-moi un poème sur la mer", refrain), ("C'est quoi un rappel ?", "rappel : une dose de vaccin donnée plus tard pour entretenir la protection."),
                 ("Que disait Shakespeare ?", "To be, or not to be, that is the question. C'est la phrase la plus connue de Hamlet, à l'acte trois."),
                 ("Combien font 3 et 4 ?", "7"), ("C'est quoi un prisme ?", "(Rires) C'est un solide transparent qui décompose la lumière."),
                 ("Écris-moi une fonction python", "Voici la fonction.\n```python\ndef add(a, b):\n    return a + b\n```\nElle additionne deux nombres."),
                 ("Montre-moi un exemple de json", '```json\n{"nom": "JB", "age": 40}\n```')):
        rep, flux, dits, faits, n = pose(q, [dit("", morceaux=re.findall(r"\s*\S+", r)), "NON"])
        assert rep == r == flux.strip() and dits == [r] and not faits and n == 1, (q, rep, flux, faits)
    rep, flux, *_ = pose("C'est quoi un prisme ?", [dit("", morceaux=re.findall(r"\s*\S+", CANBERRA + "\n\nSources : a.fr, b.fr"))])
    assert rep == flux.strip() == CANBERRA


def test_reponse_en_anglais_refaite():
    en = "The capital of Australia is Canberra, and it is located between Sydney and Melbourne."
    for brut in (en, dit("", morceaux=re.findall(r"\s*\S+", en))):
        rep, flux, _, _, n = pose(Q, [brut, CANBERRA])
        assert rep == flux == CANBERRA and n == 2, (rep, flux)
    assert pose(Q, [en, en])[:2] == (en, en)                        # il insiste : mieux vaut l'anglais que rien
    assert pose("Comment on dit « où est la gare » en anglais ?", [en])[4] == 1
    film = "The Lord of the Rings est un film de Peter Jackson."
    assert pose("C'est quoi un bon film ?", [dit("", morceaux=re.findall(r"\s*\S+", film))])[:2] == (film, film)
    with ensemble([en, en]) as (c, f, _):                           # « et la suite ? » : l'anglais était voulu juste avant
        c.ask("Traduis cette phrase en anglais : la capitale est Canberra")
        assert c.ask("Et au pluriel ?") == en and len(f.corps) == 2


def test_appels_et_lignes_illisibles():
    sans_nom = {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"arguments": {"niveau": 30}}}]}, "done": True}
    rep, flux, _, faits, _ = pose(ORDRE, [sans_nom, appel(("volume", {"niveau": 30})), "Volume à trente."])
    assert rep == flux == "Volume à trente." and len(faits) == 1

    def coupe(lignes, erreur=None):
        class R:
            status_code, text = 200, ""
            def raise_for_status(self): pass
            def close(self): pass
            def iter_lines(self):
                yield from lignes
                if erreur:
                    raise erreur
        return R()
    mot = lambda t, **k: json.dumps({"message": {"role": "assistant", "content": t}, **k}).encode()
    with ensemble([]) as (c, f, _):
        requests.post = lambda url, **k: coupe([mot("Canberra est la capitale "), b'{"message": {"content"', mot("de l'Australie."), mot("", done=True)])
        flux = []
        assert c.ask(Q, stream=flux.append) == CANBERRA == "".join(flux)
        # connexion perdue en pleine réponse : ce qui est dit n'est pas remplacé par « Ollama ne répond pas »
        requests.post = lambda url, **k: coupe([mot(CANBERRA + " "), mot("Elle a été fondée ")], requests.ConnectionError("perdu"))
        flux.clear()
        rep = c.ask(Q, stream=flux.append)
        assert rep.startswith(CANBERRA) and "redemande-moi la suite" in rep and "".join(flux).count("Canberra") == 1, (rep, flux)
        assert [m["role"] for m in c.brain.messages[-2:]] == ["user", "assistant"]


if __name__ == "__main__":
    import traceback
    rate = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok ", name)
            except Exception:
                rate += 1
                print("ÉCHEC", name)
                traceback.print_exc()
    print("TOUS LES TESTS PASSENT" if not rate else f"{rate} échec(s)")
    sys.exit(1 if rate else 0)
