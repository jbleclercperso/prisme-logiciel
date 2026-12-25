"""Tests hors-ligne : registre, outils fichiers/mémoire, boucle d'agent avec un faux client Claude."""
import json
import os
import re
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
tmp = Path(tempfile.mkdtemp())
os.environ["HOME"] = os.environ["USERPROFILE"] = str(tmp)

from jarvis import config as cfgmod  # noqa: E402
cfgmod.DATA = tmp / "data"
from jarvis import core as _coremod  # noqa: E402
_coremod.DATA = tmp / "data"
from jarvis import tools  # noqa: E402
from jarvis.tools import extras, files, system  # noqa: E402
extras.MEMORY_FILE = tmp / "data" / "memoire.json"
extras.REMINDERS_FILE = tmp / "data" / "rappels.json"
from jarvis.tools import pc  # noqa: E402
pc.DATA = tmp / "data"
from jarvis.brain import ClaudeBrain, OllamaBrain  # noqa: E402

CONFIG = cfgmod.load_config()
CONFIG["cerveau"]["choix_auto"] = False      # pas de choix de modèle d'après la vraie carte du PC pendant les tests
assert CONFIG["cerveau"]["fournisseur"] == "ollama"     # installation neuve : locale d'office (0.32)
CONFIG["cerveau"]["fournisseur"] = "forfait"            # la suite des tests couvre l'installation de JB (forfait)
CONFIG["securite"]["confirmations"] = True      # les tests couvrent le mode avec confirmations
CONFIG["competences_automatiques"] = True         # coupées par défaut depuis la 0.30, toujours couvertes ici
CONFIG["travaux"]["actif"] = True
tools.runtime.config = CONFIG


def B(**kw):
    return types.SimpleNamespace(**kw)


class FakeClient:
    """Rejoue une liste de réponses et mémorise les requêtes reçues."""
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.beta = B(messages=B(create=self.create))

    def create(self, **kw):
        self.calls.append({**kw, "messages": list(kw["messages"])})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_schemas():
    defs = tools.anthropic_tools()
    assert len(defs) >= 40
    for d in defs:
        assert d["input_schema"]["type"] == "object" and d["description"]
        for r in d["input_schema"]["required"]:
            assert r in d["input_schema"]["properties"], (d["name"], r)
    assert all(t["type"] == "function" for t in tools.ollama_tools())


def test_files_roundtrip():
    (tmp / "Desktop").mkdir(exist_ok=True)
    assert files.resolve("Bureau/notes.txt") == tmp / "Desktop" / "notes.txt"
    assert "écrit" in tools.execute("ecrire_fichier", {"chemin": "bureau/notes.txt", "contenu": "héllo"})
    assert tools.execute("lire_fichier", {"chemin": "bureau/notes.txt"}) == "héllo"
    assert "notes.txt" in tools.execute("lister_dossier", {"chemin": "bureau"})
    assert "notes.txt" in tools.execute("chercher_fichiers", {"motif": "note"})
    tools.execute("creer_dossier", {"chemin": "documents/archive"})
    assert "Copié" in tools.execute("copier", {"source": "bureau/notes.txt", "destination": "documents/archive"})
    assert "Déplacé" in tools.execute("deplacer", {"source": "bureau/notes.txt", "destination": "documents/n2.txt"})
    assert (tmp / "Documents" / "n2.txt").exists() and not (tmp / "Desktop" / "notes.txt").exists()
    assert tools.execute("lire_fichier", {"chemin": "bureau/absent.txt"}).startswith("ERREUR")


def test_confirmation_and_errors():
    asked = []
    tools.runtime.confirm = lambda q: asked.append(q) or False
    out = tools.execute("supprimer", {"chemin": "documents/n2.txt"})
    assert "annulée" in out and asked and (tmp / "Documents" / "n2.txt").exists()
    assert tools.execute("inconnu", {}).startswith("ERREUR")
    assert "manquants" in tools.execute("copier", {"source": "x"})
    tools.runtime.confirm = lambda q: True


def test_argument_coercion():
    from jarvis.tools.registry import _coerce
    assert _coerce("False", {"type": "boolean"}) is False and _coerce("true", {"type": "boolean"}) is True
    assert _coerce("3", {"type": "integer"}) == 3 and _coerce(4.0, {"type": "integer"}) == 4
    assert _coerce("a.pdf, b.pdf", {"type": "array"}) == ["a.pdf", "b.pdf"]
    assert _coerce("30", {"type": "string"}) == "30"
    assert "inconnus" in tools.execute("lire_memoire", {"truc": 1})
    from jarvis.voice import clean_for_speech
    spoken = clean_for_speech("La version est 3.15, selon python.org.\nSources : [a](https://a.fr), [b](https://b.fr)")
    assert spoken == "La version est 3.15, selon python.org."
    assert clean_for_speech("Voir [le site](https://x.fr) **ici**") == "Voir le site ici"


def test_agenda_contacts_history():
    import datetime as dt
    from jarvis.tools import perso
    cfgmod.DATA = tmp / "data"
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    out = tools.execute("agenda", {"action": "ajouter", "titre": "Dentiste", "date": tomorrow.isoformat(),
                                   "heure": "14h30", "lieu": "Lyon", "rappel_minutes": "20"})
    assert "14:30" in out and "Lyon" in out, out
    assert "Dentiste" in tools.execute("agenda", {"action": "lister", "date": "demain"})
    assert "Aucun" in tools.execute("agenda", {"action": "lister", "date": "aujourd'hui"})
    assert "Dentiste" in tools.execute("agenda", {"action": "lister", "date": "semaine"})
    at = dt.datetime.combine(tomorrow, dt.time(14, 15))
    assert perso.agenda_due(at.replace(hour=13)) == []          # rappel demandé à 20 minutes : trop tôt
    due = perso.agenda_due(at)
    assert len(due) == 1 and "dans 15 minutes" in due[0] and perso.agenda_due(at) == []
    tools.execute("agenda", {"action": "ajouter", "titre": "Garage", "date": tomorrow.isoformat(), "heure": "17:00"})
    assert perso.agenda_due(dt.datetime.combine(tomorrow, dt.time(15, 30))) == []
    hour = perso.agenda_due(dt.datetime.combine(tomorrow, dt.time(16, 0)))     # par défaut : une heure avant
    assert len(hour) == 1 and "dans une heure" in hour[0] and "Garage" in hour[0]
    assert "1 rendez-vous" in tools.execute("agenda", {"action": "supprimer", "titre": "dentiste"})
    tools.execute("contacts", {"action": "ajouter", "nom": "Paul Martin", "email": "paul@exemple.fr"})
    tools.execute("contacts", {"action": "ajouter", "nom": "paul martin", "telephone": "0601020304"})
    found = tools.execute("contacts", {"action": "chercher", "nom": "paul"})
    assert "paul@exemple.fr" in found and "0601020304" in found and found.count("\n") == 0
    from jarvis.core import journal
    journal("vous", "range la facture EDF dans Documents")
    assert "facture EDF" in tools.execute("historique", {"recherche": "facture"})
    assert "Rien" in tools.execute("historique", {"recherche": "xyzzy"})


def test_direct_mode_and_short_question():
    asked = []
    tools.runtime.confirm = lambda q, detail="": asked.append((q, detail)) or False
    out = tools.execute("executer_powershell", {"commande": "Get-ChildItem -Recurse C:\\Users | Sort Length"})
    assert "annulée" in out and asked[0][0] == "J'exécute cette commande PowerShell ?"
    assert "Get-ChildItem" in asked[0][1] and "Get-ChildItem" not in asked[0][0]     # jamais lue à voix haute
    CONFIG["securite"]["confirmations"] = False
    try:
        asked.clear()
        (tmp / "Documents").mkdir(exist_ok=True)
        (tmp / "Documents" / "direct.txt").write_text("x")
        out = tools.execute("lister_dossier", {"chemin": "documents"})
        assert asked == [] and not out.startswith("Action annulée")              # agit sans demander
        out = tools.execute("executer_powershell", {"commande": "Get-Date"})
        assert asked == [] and not out.startswith("Action annulée")              # commande sans risque : pas de question
        # 22/12 : supprimer, éteindre et les commandes PowerShell qui effacent ou arrêtent demandent TOUJOURS
        out = tools.execute("supprimer", {"chemin": "documents/direct.txt"})
        assert len(asked) == 1 and out.startswith("Action annulée") and (tmp / "Documents" / "direct.txt").exists()
        out = tools.execute("executer_powershell", {"commande": "Remove-Item C:\\Users\\x\\notes.txt"})
        assert len(asked) == 2 and out.startswith("Action annulée")
        from jarvis.tools import registry as _reg                               # (l'extinction n'est pas essayée ici)
        assert {"supprimer", "alimentation", "executer_powershell"} <= _reg.TOUJOURS_DEMANDER
        assert tools.execute("executer_powershell", {"commande": "format c:"}).startswith("ERREUR")  # garde-fou
    finally:
        CONFIG["securite"]["confirmations"] = True
        tools.runtime.confirm = lambda q: True
    from jarvis.brain import system_prompt
    p = system_prompt(CONFIG)
    assert "JB" in p and "féminin" in p and "Monsieur" not in p


def test_folder_sizes_and_cards():
    big = tmp / "Documents" / "Gros"
    (big / "sous").mkdir(parents=True, exist_ok=True)
    (big / "sous" / "a.bin").write_bytes(b"x" * 300_000)
    (tmp / "Documents" / "Petit").mkdir(exist_ok=True)
    (tmp / "Documents" / "Petit" / "b.bin").write_bytes(b"x" * 1_000)
    os.environ["JARVIS_SANS_FENETRE"] = "1"                 # 0.39 : le classement s'affiche dans l'aperçu
    out = tools.execute("taille_dossiers", {"chemin": "documents", "nombre": "2"})
    lines = out.splitlines()
    assert "Gros (dossier)" in lines[1] and "293 Ko" in lines[1] and "% du disque" in lines[1], out
    os.environ["JARVIS_SANS_FENETRE"] = "1"
    cfgmod.DATA = tmp / "data"
    res = tools.execute("afficher", {"titre": "Dossiers <test>", "html":
                        "<table><tr><td>Gros</td></tr></table><script>alert(1)</script><p onclick='x()'>ok</p>"})
    page = next((tmp / "data" / "fiches").glob("*-dossiers-test.html")).read_text(encoding="utf-8")
    assert "Dossiers &lt;test&gt;" in page and "<table>" in page and "alert(1)" not in page and "onclick" not in page
    assert "mode test" in res


def test_powershell_blocklist():
    for bad in ["Format-Volume -DriveLetter C", "format c:", "Remove-Item -Recurse -Force C:\\",
                "diskpart", "iex (New-Object Net.WebClient).DownloadString('http://x')"]:
        assert system.BLOCKED.search(bad), bad
    for ok in ["Get-Process", "winget install vlc", "Remove-Item C:\\Users\\moi\\tmp\\a.txt", "ipconfig /all"]:
        assert not system.BLOCKED.search(ok), ok


def test_memory_and_timers():
    tools.execute("memoriser", {"information": "L'e-mail de Paul est paul@example.com"})
    assert "paul@example.com" in tools.execute("lire_memoire", {})
    assert "1 information" in tools.execute("oublier", {"texte": "paul"})
    got = []
    tools.runtime.notify = got.append
    tools.execute("minuteur", {"secondes": 1, "message": "ding"})
    assert "ding" in tools.execute("lister_rappels", {})
    import time
    time.sleep(1.4)
    assert got == ["ding"]
    assert "programmé" in tools.execute("rappel", {"heure": "07h30", "message": "réveil"})


def test_reminders_survive_restart():
    import datetime as dt
    import json
    past = (dt.datetime.now() - dt.timedelta(hours=1)).isoformat()
    future = (dt.datetime.now() + dt.timedelta(hours=1)).isoformat()
    extras.REMINDERS_FILE.write_text(json.dumps([[past, "vieux"], [future, "bientôt"]]))
    missed = extras.restore_reminders()
    assert len(missed) == 1 and "vieux" in missed[0]
    assert "bientôt" in tools.execute("lister_rappels", {})
    saved = extras.REMINDERS_FILE.read_text(encoding="utf-8")
    assert "bientôt" in saved and "vieux" not in saved


def test_tasks_archive_and_scale():
    assert "1 tâche" in tools.execute("taches", {"action": "ajouter", "texte": "appeler le garage"})
    assert "Aucune" in tools.execute("taches", {"action": "terminer", "texte": "garage"})
    (tmp / "Documents" / "a.txt").write_text("x")
    assert "Archive créée" in tools.execute("archive", {"action": "compresser", "source": "documents/a.txt"})
    out = tools.execute("archive", {"action": "decompresser", "source": "documents/a.zip", "destination": "documents/out"})
    assert (tmp / "Documents" / "out" / "a.txt").exists(), out
    asked = []
    tools.runtime.confirm = lambda q: asked.append(q) or False
    assert "annulée" in tools.execute("reglage_windows", {"reglage": "vider_corbeille"})
    assert "annulée" in tools.execute("logiciels", {"action": "installer", "nom": "vlc"}) and len(asked) == 2
    tools.runtime.confirm = lambda q: True


def test_claude_loop_tool_then_answer():
    use = B(type="tool_use", id="tu_1", name="ecrire_fichier",
            input={"chemin": "bureau/liste.txt", "contenu": "pain"})
    client = FakeClient([
        B(stop_reason="tool_use", content=[B(type="thinking"), use]),
        B(stop_reason="end_turn", content=[B(type="text", text="C'est noté, Monsieur.")]),
    ])
    seen = []
    brain = ClaudeBrain(CONFIG, on_tool=lambda n, a: seen.append(n), client=client)
    assert brain.ask("note pain sur le bureau") == "C'est noté, Monsieur."
    assert seen == ["ecrire_fichier"] and (tmp / "Desktop" / "liste.txt").read_text() == "pain"
    first, second = client.calls
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    assert first["output_config"] == {"effort": "medium"}
    assert any(t.get("name") == "web_search" for t in first["tools"])
    result = second["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu_1"
    assert [m["role"] for m in brain.messages] == ["user", "assistant", "user", "assistant"]


def test_claude_errors_keep_history_valid():
    import anthropic
    import httpx2 as httpx
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(request=req)
    client = FakeClient([err, B(stop_reason="refusal", content=[]),
                         B(stop_reason="end_turn", content=[B(type="text", text="Bonjour.")])])
    brain = ClaudeBrain(CONFIG, client=client)
    assert "joindre" in brain.ask("salut") and brain.messages == []
    assert "ne peux pas" in brain.ask("truc") and brain.messages == []
    assert brain.ask("bonjour") == "Bonjour." and len(brain.messages) == 2


def test_claude_image_result_and_compaction():
    block = ClaudeBrain._result_block("tu_9", {"text": "capture", "image_b64": "AAAA", "media_type": "image/jpeg"})
    assert block["content"][1]["source"]["data"] == "AAAA"
    assert ClaudeBrain._result_block("x", "ERREUR : non")["is_error"] is True
    brain = ClaudeBrain(CONFIG, client=FakeClient([B(stop_reason="end_turn", content=[B(type="text", text="ok")])]))
    for i in range(45):
        brain.messages += [{"role": "user", "content": f"q{i}"},
                           {"role": "assistant", "content": [B(type="text", text=f"r{i}")]}]
    assert brain.ask("suite") == "ok"
    assert len(brain.messages) == 4 and "r44" in brain.messages[0]["content"]


def test_ollama_loop(monkeypatch=None):
    import requests
    replies = [
        {"message": {"role": "assistant", "content": "",
                     "tool_calls": [{"function": {"name": "lire_memoire", "arguments": {}}}]}},
        {"message": {"role": "assistant", "content": "Mémoire vide, Monsieur."}},
    ]
    sent = []

    class R:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    orig = requests.post
    requests.post = lambda url, **kw: (sent.append(kw["json"]), R(replies.pop(0)))[1]
    try:
        brain = OllamaBrain(CONFIG)
        assert brain.ask("que sais-tu ?") == "Mémoire vide, Monsieur."
        assert brain.messages[-2]["role"] == "tool" and len(sent) == 2
    finally:
        requests.post = orig


def test_forfait_wraps_all_tools():
    from jarvis.brain import ForfaitBrain, make_brain
    os.environ["ANTHROPIC_API_KEY"] = "sk-test"
    brain = make_brain(CONFIG)
    assert isinstance(brain, ForfaitBrain)
    assert "ANTHROPIC_API_KEY" not in os.environ          # jamais de facturation API en mode forfait
    o = brain.options
    assert o.model == "sonnet" and o.tools == ["WebSearch", "WebFetch"] and o.setting_sources == []
    assert "mcp__jarvis__ouvrir_application" in o.allowed_tools and "Bash" not in o.allowed_tools
    assert "connecté" in brain._error("authentication_failed") and "forfait" in brain._error("rate_limit")


def test_extensions_hot_load():
    from jarvis.tools import extensions, registry
    extensions.EXT_DIR = tmp / "extensions"
    assert extensions.load_all() == []
    code = ('from jarvis.tools.registry import tool\n'
            '@tool("triple", "Triple.", {"n": {"type": "integer"}}, ["n"])\n'
            'def triple(n):\n    return str(n * 3)\n')
    assert "installée" in tools.execute("creer_extension", {"nom": "Calcul", "code": code})
    assert registry.dirty and tools.execute("triple", {"n": 4}) == "12"
    assert tools.execute("creer_extension", {"nom": "x", "code": "def ("}).startswith("ERREUR")
    assert tools.execute("creer_extension", {"nom": "y", "code": "raise ValueError('boum')"}).startswith("ERREUR")
    assert not (tmp / "extensions" / "y.py").exists()
    full = ('from jarvis.tools.registry import tool\n'
            '@tool("carre", "Carré.", {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]})\n'
            'def carre(n):\n    return str(n * n)\n')
    assert "installée" in tools.execute("creer_extension", {"nom": "carre", "code": full})   # schéma complet déplié
    assert tools.TOOLS["carre"].params == {"n": {"type": "integer"}} and tools.TOOLS["carre"].required == ["n"]
    bad = 'from jarvis.tools.registry import tool\n@tool("k o", "x", {"n": "entier"})\ndef k(n):\n    return ""\n'
    assert tools.execute("creer_extension", {"nom": "bad", "code": bad}).startswith("ERREUR")
    tools.execute("extensions", {"action": "supprimer", "nom": "carre"})
    assert "triple" in tools.execute("extensions", {"action": "lister"})
    tools.execute("extensions", {"action": "supprimer", "nom": "calcul"})
    assert "triple" not in tools.TOOLS
    registry.dirty = False


def test_planning_due():
    import datetime as dt
    from jarvis.tools import planning
    cfgmod.DATA = tmp / "data"
    out = tools.execute("planifier", {"nom": "Briefing", "heure": "8h05", "jours": "en semaine",
                                      "instruction": "Donne la météo."})
    assert "08:05" in out and "lundi" in out and "samedi" not in out
    monday = dt.datetime(2026, 11, 23, 8, 6)
    assert planning.due(monday.replace(minute=4)) == []
    assert [i["nom"] for i in planning.due(monday)] == ["Briefing"]
    assert planning.due(monday) == []                                   # une seule fois par jour
    assert planning.due(dt.datetime(2026, 11, 28, 8, 6)) == []          # samedi
    assert planning.due(dt.datetime(2026, 11, 24, 9, 30)) == []         # trop tard : on ne rattrape pas
    assert "1 planification" in tools.execute("planning", {"action": "supprimer", "nom": "brief"})


class FakeBrain:
    def __init__(self): self.asked, self.reloaded = [], 0
    def ask(self, text): self.asked.append(text); return "réponse à " + text
    def reset(self): pass
    def reload_tools(self): self.reloaded += 1


def make_core():
    from jarvis import core as coremod
    from jarvis.tools import registry
    saved = coremod.make_brain
    coremod.make_brain = lambda config, on_tool=None: FakeBrain()
    try:
        return coremod.Core(CONFIG)
    finally:
        coremod.make_brain = saved


def test_core_channels_and_reload():
    from jarvis.core import Channel
    from jarvis.tools import registry
    core = make_core()
    seen = []
    core.observers.append(lambda k, t: seen.append((k, t)))

    class Chan(Channel):
        def __init__(self): self.q, self.n = [], []
        def confirm(self, question): self.q.append(question); return True
        def notify(self, message): self.n.append(message)
    main, other = Chan(), Chan()
    core.default = main
    registry.dirty = True
    assert core.ask("bonjour") == "réponse à bonjour" and core.brain.reloaded == 1 and not registry.dirty
    assert ("vous", "bonjour") in seen and ("jarvis", "réponse à bonjour") in seen
    core.channel = other                         # pendant une demande venue d'un autre canal
    assert tools.runtime.confirm("ok ?") and other.q == ["ok ?"] and main.q == []
    core.channel = None
    core.extra_notifiers.append(other)
    tools.runtime.notify("ding")
    assert main.n == ["ding"] and other.n == ["ding"]


def test_telegram_bot():
    from jarvis import telegram
    core = make_core()
    bot = telegram.TelegramBot(core, "TOKEN", "")
    sent = []
    bot.call = lambda method, **kw: sent.append((method, kw)) or {}
    bot.handle({"chat": {"id": 42}, "text": "salut"})
    assert "42" in sent[-1][1]["text"] and core.brain.asked == []        # pas encore appairé
    bot.chat_id = "42"
    bot.handle({"chat": {"id": 999}, "text": "intrus"})                   # inconnu : ignoré
    assert core.brain.asked == []
    bot._answer("cherche la météo de demain")
    assert core.brain.asked == ["cherche la météo de demain"] and sent[-1][1]["text"] == "réponse à cherche la météo de demain"
    import threading
    res = []
    t = threading.Thread(target=lambda: res.append(bot.confirm("Supprimer ?")))
    t.start()
    bot.waiting.wait(2)
    bot.handle({"chat": {"id": 42}, "text": "Oui vas-y"})
    t.join(3)
    assert res == [True]
    telegram._bot = None
    assert tools.execute("envoyer_sur_telephone", {"message": "x"}).startswith("ERREUR")


def test_mixed_brain_and_release():
    from jarvis.brain import MixteBrain

    class Local:
        system = "s"
        def __init__(self): self.replies, self.asked, self.released = [], [], 0
        def ask(self, text): self.asked.append(text); return self.replies.pop(0)
        def reset(self): pass
        def reload_tools(self): pass
        def release(self): self.released += 1; return True

    cfgmod.DATA = tmp / "data"
    local, strong = Local(), FakeBrain()
    seen = []
    brain = MixteBrain(CONFIG, on_tool=lambda n, a: seen.append(n), local=local, strong_factory=lambda: strong)
    # 0.45 : renfort coupé = 100 % local : pas de règle « DELEGUER », un second essai sur place, jamais « veux-tu Claude »
    assert "DELEGUER" not in local.system
    local.replies = ["Chrome est ouvert.", "DELEGUER", "Trois clauses à revoir.", "DELEGUER", "DELEGUER."]
    assert brain.ask("ouvre chrome") == "Chrome est ouvert." and brain.last_route == "local" and strong.asked == []
    assert brain.ask("analyse ce contrat") == "Trois clauses à revoir." and brain.last_route == "local"
    out = brain.ask("autre chose")
    assert "Claude" not in out and "DELEGUER" not in out and strong.asked == [] and seen == []
    core = make_core()
    core.brain = brain
    assert brain.renfort() is False                           # coupé d'origine
    tools.runtime.phrase = "ouvre chrome"                     # le modèle ne peut pas s'autoriser Claude tout seul
    assert tools.execute("renfort_claude", {"actif": True}).startswith("ERREUR") and brain.renfort() is False
    tools.runtime.phrase = "tu peux repasser par Claude"
    assert "autorisé" in tools.execute("renfort_claude", {"actif": True}) and brain.renfort() is True
    assert "DELEGUER" in local.system                         # la règle revient avec le renfort
    local.replies = ["DELEGUER"]
    brain.ask("range ça")                                     # autorisé une fois pour toutes : relais sans question
    assert brain.last_route == "claude" and len(strong.asked) == 1 and seen == ["renfort_claude"]
    assert "coupé" in tools.execute("renfort_claude", {"actif": "false"}) and brain.renfort() is False
    brain.set_renfort(True)
    assert "libérée" in tools.execute("liberer_carte_graphique", {}) and local.released == 1
    core.brain = FakeBrain()
    assert "déjà disponible" in tools.execute("liberer_carte_graphique", {})


def test_web_search_parsing():
    import requests
    page = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexemple.fr%2Fa&amp;rut=x">'
            'Titre <b>un</b></a><a class="result__snippet" href="#">Extrait &eacute;t&eacute;</a>'
            '<a class="result__a" href="https://b.fr/">Deux</a>')

    class R:
        text = page
        def raise_for_status(self): pass
    R.status_code = 200
    orig_post, orig_get = requests.post, requests.get
    requests.post = lambda *a, **k: R()
    from jarvis.tools import extras as _extras
    orig_ddgs = _extras._search_ddgs                                       # 22/12 : pas de vrai réseau dans l'essai
    _extras._search_ddgs = lambda q, n, moteur="": ([], "ddgs : coupé pour l'essai")
    try:
        out = tools.execute("chercher_web", {"requete": "essai"})
        assert "Titre un" in out and "https://exemple.fr/a" in out and "Extrait été" in out and "https://b.fr/" in out, out

        class Vide:
            text, status_code = "<html>robot ?</html>", 202
        class Bing:
            status_code = 200
            text = ('<li class="b_algo"><h2><a href="https://c.fr/x" h="1">Trois <strong>c</strong></a></h2>'
                    '<div><p class="b_lineclamp2">Extrait bing</p></div></li>')
        requests.post = lambda *a, **k: Vide()
        requests.get = lambda *a, **k: Bing()
        out = tools.execute("chercher_web", {"requete": "essai 2"})          # premier moteur vide : le second prend le relais (0.45 : réponses gardées dix minutes)
        assert "Trois c" in out and "https://c.fr/x" in out and "Extrait bing" in out, out
        requests.get = lambda *a, **k: Vide()
        out = tools.execute("chercher_web", {"requete": "essai 3"})
        assert out.startswith("ERREUR") and "code 202" in out and "navigateur" in out, out

        vus = {}
        class Brave:
            status_code = 200
            def json(self):
                return {"web": {"results": [{"title": "Quatre <strong>d</strong>", "url": "https://d.fr/", "description": "Extrait &amp; brave"}]}}
        def get(url, **k):
            vus.update(url=url, cle=k["headers"]["X-Subscription-Token"])
            return Brave()
        requests.get = get
        os.environ["JARVIS_BRAVE_CLE"] = "cle-essai"                       # avec une clé : Brave passe en premier
        out = tools.execute("chercher_web", {"requete": "essai 4"})
        assert "Quatre d" in out and "https://d.fr/" in out and "Extrait & brave" in out, out
        assert "brave.com" in vus["url"] and vus["cle"] == "cle-essai"
    finally:
        os.environ.pop("JARVIS_BRAVE_CLE", None)
        requests.post, requests.get = orig_post, orig_get
        _extras._search_ddgs = orig_ddgs


def test_learned_procedures():
    from jarvis.tools import registry, savoir
    cfgmod.DATA = tmp / "data"
    registry.dirty = False
    steps = [{"outil": "creer_dossier", "arguments": {"chemin": "documents/Projets/{nom}"}},
             {"outil": "mcp__jarvis__ecrire_fichier",
              "arguments": {"chemin": "documents/Projets/{nom}/notes.txt", "contenu": "Projet {nom}, {type}"}, "attente": 0}]
    out = tools.execute("apprendre_procedure", {"nom": "Nouveau Projet", "description": "Crée un dossier de projet.",
                                                "parametres": {"nom": "nom du projet", "type": "genre"}, "etapes": steps})
    assert "apprise (2 étapes)" in out and registry.dirty, out
    assert "nouveau_projet : Crée un dossier de projet. (paramètres : nom, type)" in tools.TOOLS["refaire"].description
    assert any("nouveau_projet" in t["description"] for t in tools.ollama_tools() and
               [x["function"] for x in tools.ollama_tools()] if t["name"] == "refaire")
    out = tools.execute("refaire", {"nom": "nouveau_projet", "valeurs": {"nom": "Alpha", "type": "application"}})
    assert "exécutée (2 étapes)" in out, out
    assert (tmp / "Documents" / "Projets" / "Alpha" / "notes.txt").read_text() == "Projet Alpha, application"
    assert "manquantes" in tools.execute("refaire", {"nom": "nouveau_projet", "valeurs": {"nom": "B"}})
    bad = [{"outil": "lire_fichier", "arguments": {"chemin": "documents/absent-{x}.txt"}},
           {"outil": "creer_dossier", "arguments": {"chemin": "documents/jamais"}}]
    tools.execute("apprendre_procedure", {"nom": "casse", "description": "d", "parametres": {"x": "x"}, "etapes": bad})
    out = tools.execute("refaire", {"nom": "casse", "valeurs": {"x": "1"}})
    assert out.startswith("ERREUR") and "étape 1 sur 2" in out and not (tmp / "Documents" / "jamais").exists()
    assert "échouée 1 fois" in tools.execute("procedures", {"action": "lister"})
    for wrong in ([{"outil": "refaire", "arguments": {}}], [{"outil": "inconnu"}], [{"outil": "capture_ecran"}],
                  [{"outil": "creer_dossier", "arguments": {"chemin": "{oubli}"}}]):
        assert tools.execute("apprendre_procedure", {"nom": "x", "description": "d", "etapes": wrong}).startswith("ERREUR")
    tools.execute("procedures", {"action": "supprimer", "nom": "casse"})
    assert "casse" not in tools.TOOLS["refaire"].description
    registry.dirty = False


def test_self_review():
    from jarvis.core import journal
    from jarvis.tools import bilan
    cfgmod.DATA = tmp / "data"
    _coremod.DATA = tmp / "data"
    (tmp / "data" / "journal.log").write_text("", encoding="utf-8")
    (tmp / "data" / "bilan.json").unlink(missing_ok=True)
    core = make_core()
    assert not bilan.due() and bilan.run(core).startswith("Rien de nouveau")
    tools.execute("lire_fichier", {"chemin": "documents/inexistant-bilan.txt"})      # une erreur d'outil
    for i in range(12):
        journal("vous", f"demande {i}")
    lines = bilan.new_lines()
    assert any("[erreur] lire_fichier" in ln for ln in lines) and len(lines) >= 13
    assert bilan.due()
    out = bilan.run(core)
    asked = core.brain.asked[-1]
    assert "[Bilan automatique]" in asked and "demande 11" in asked and "[erreur] lire_fichier" in asked
    assert out.startswith("réponse à") and list((tmp / "data" / "bilans").glob("*.md"))
    assert bilan.new_lines() == [] and not bilan.due()                  # rien à relire deux fois
    CONFIG["bilan_automatique"] = False
    for i in range(20):
        journal("vous", f"suite {i}")
    assert not bilan.due()
    CONFIG["bilan_automatique"] = True
    assert not bilan.due()                                              # pas deux bilans automatiques le même jour


def test_mail_flow_with_fake_mailbox():
    import imaplib
    import smtplib
    from email.message import EmailMessage
    from jarvis.tools import mail
    os.environ["JARVIS_SANS_FENETRE"] = "1"
    cfgmod.DATA = tmp / "data"

    def raw(frm, subject, body, mid):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"], m["Message-ID"] = frm, "jb@exemple.fr", subject, mid
        m["Date"] = "Mon, 16 Nov 2026 10:00:00 +0100"
        m.set_content(body)
        return m.as_bytes()

    store = {b"1": raw("Paul Martin <paul@exemple.fr>", "Devis toiture", "Bonjour, avez-vous pu regarder le devis ?", "<a1@x>"),
             b"2": raw("Sophie <sophie@compta.fr>", "Pièces manquantes", "Il me manque deux factures.", "<a2@x>")}
    log = {"searches": [], "flags": [], "sent": []}

    class FakeIMAP:
        def __init__(self, host): pass
        def login(self, a, p): return "OK", []
        def list(self): return "OK", [b'(\\HasNoChildren \\Flagged) "/" "[Gmail]/Suivis"', b'(\\HasNoChildren) "/" "INBOX"']
        def select(self, folder, readonly=False): log["folder"] = folder; return "OK", []
        def search(self, charset, *criteria): log["searches"].append(criteria); return "OK", [b"1 2"]
        def fetch(self, n, what): return "OK", [(b"x", store[n if isinstance(n, bytes) else n.encode()])]
        def store(self, n, op, flag): log["flags"].append((n, op, flag)); return "OK", []
        def logout(self): pass

    class FakeSMTP:
        def __init__(self, host, port, timeout=0): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, a, p): pass
        def send_message(self, m): log["sent"].append(m)

    saved = imaplib.IMAP4_SSL, smtplib.SMTP
    imaplib.IMAP4_SSL, smtplib.SMTP = FakeIMAP, FakeSMTP
    asked = []
    try:
        assert tools.execute("emails_a_traiter", {}).startswith("ERREUR")            # pas configuré : on le dit
        os.environ["JARVIS_EMAIL_ADDRESS"], os.environ["JARVIS_EMAIL_PASSWORD"] = "jb@exemple.fr", "x"
        out = tools.execute("emails_a_traiter", {"jours": 7})
        assert "2 e-mail(s) suivi(s)" in out and "Devis toiture" in out and "[m" in out, out
        crit = log["searches"][-1]
        assert crit[:3] == ("FLAGGED", "UNANSWERED", "BEFORE") and log["folder"] == '"[Gmail]/Suivis"', (crit, log)
        ident = re.search(r"\[(m\d+)\] De : Paul", out).group(1)

        # accord demandé même si les confirmations générales sont coupées ; refus = rien ne part
        CONFIG["securite"]["confirmations"] = False
        tools.runtime.confirm = lambda q, detail="": asked.append((q, detail)) or False
        out = tools.execute("repondre_email", {"identifiant": ident, "corps": "Bonjour Paul,\n\nOui, je valide le devis."})
        assert "pas d'accord" in out and log["sent"] == [] and asked[0][0] == "Ça te va, je l'envoie ?"
        assert "paul@exemple.fr" in asked[0][1] and "Re: Devis toiture" in asked[0][1]
        fiche = sorted((tmp / "data" / "fiches").glob("*.html"))[-1].read_text(encoding="utf-8")
        assert "je valide le devis" in fiche and "Brouillon pour" in fiche

        tools.runtime.confirm = lambda q, detail="": True
        out = tools.execute("repondre_email", {"identifiant": ident, "corps": "Bonjour Paul,\n\nOui, je valide."})
        sent = log["sent"][-1]
        assert "envoyée à paul@exemple.fr" in out and sent["To"] == "paul@exemple.fr"
        assert sent["Subject"] == "Re: Devis toiture" and sent["In-Reply-To"] == "<a1@x>"
        assert log["flags"][-1][1:] == ("+FLAGS", "\\Answered")

        out = tools.execute("envoyer_email", {"destinataire": "sophie@compta.fr", "sujet": "Factures", "corps": "Voici."})
        assert "envoyé à sophie@compta.fr" in out and log["sent"][-1]["Subject"] == "Factures"
        assert tools.execute("envoyer_email", {"destinataire": "Sophie", "sujet": "x", "corps": "y"}).startswith("ERREUR")
        assert len(log["sent"]) == 2
    finally:
        imaplib.IMAP4_SSL, smtplib.SMTP = saved
        CONFIG["securite"]["confirmations"] = True
        tools.runtime.confirm = lambda q: True
        os.environ.pop("JARVIS_EMAIL_ADDRESS", None); os.environ.pop("JARVIS_EMAIL_PASSWORD", None)


def test_morning_report_schedule():
    import datetime as dt
    from jarvis.tools import planning
    cfgmod.DATA = tmp / "data"
    (tmp / "data" / "rapport_matin.json").unlink(missing_ok=True)
    CONFIG["rapport_matin"], CONFIG["ville"] = "08:30", "Lyon"
    day = dt.datetime(2026, 12, 1, 8, 0)
    assert not planning.brief_due(day)                                   # trop tôt
    assert planning.brief_due(day.replace(hour=8, minute=31))
    assert planning.brief_due(day.replace(hour=11))                      # PC allumé plus tard : au lancement
    assert not planning.brief_due(day.replace(hour=15))                  # plus l'après-midi
    planning.brief_done(day)
    assert not planning.brief_due(day.replace(hour=9))                   # une fois par jour
    assert planning.brief_due(day.replace(day=2, hour=9))
    assert "à Lyon" in planning.brief_prompt() and "emails_a_traiter" in planning.brief_prompt()
    CONFIG["rapport_matin"] = ""
    assert not planning.brief_due(day.replace(day=2, hour=9))
    CONFIG["rapport_matin"] = "08:30"


def test_undo_by_request():
    from jarvis.tools import annulation
    cfgmod.DATA = tmp / "data"
    extras.MEMORY_FILE = tmp / "data" / "memoire.json"
    docs = tmp / "Documents"
    (docs / "exist.txt").write_text("ancien")
    (docs / "aj.txt").write_text("à jeter")
    tools.runtime.confirm = lambda q: True
    annulation._records.clear()                      # on part d'un historique vide
    tools.runtime.demande = 100
    tools.execute("ecrire_fichier", {"chemin": "documents/exist.txt", "contenu": "nouveau"})
    tools.execute("ecrire_fichier", {"chemin": "documents/neuf.txt", "contenu": "x"})
    tools.execute("deplacer", {"source": "documents/neuf.txt", "destination": "documents/range.txt"})
    tools.execute("supprimer", {"chemin": "documents/aj.txt"})
    tools.execute("memoriser", {"information": "aime le thé"})
    tools.execute("taches", {"action": "ajouter", "texte": "tâche annulable"})
    assert not (docs / "aj.txt").exists() and (docs / "range.txt").exists()
    tools.runtime.demande = 101                      # la demande suivante : « annule ce que tu viens de faire »
    out = tools.execute("annuler", {})
    assert out.startswith("Annulé :") and "Impossible" not in out, out
    assert (docs / "exist.txt").read_text() == "ancien" and (docs / "aj.txt").read_text() == "à jeter"
    assert not (docs / "range.txt").exists() and not (docs / "neuf.txt").exists()
    assert "aime le thé" not in tools.execute("lire_memoire", {})
    assert "annulable" not in tools.execute("taches", {"action": "lister"})
    assert tools.execute("annuler", {}) == "Rien à annuler."
    tools.runtime.demande = 102
    annulation.record("e-mail envoyé à x", None)
    tools.execute("creer_dossier", {"chemin": "documents/vide_annul"})
    tools.runtime.demande = 103
    out = tools.execute("annuler", {})
    assert "création du dossier" in out and "Impossible à annuler : e-mail envoyé" in out, out
    assert not (docs / "vide_annul").exists()
    assert "(annulée)" in tools.execute("dernieres_actions", {}) and "(non annulable)" in tools.execute("dernieres_actions", {})


def test_rules_engine():
    from jarvis.tools import regles
    cfgmod.DATA = tmp / "data"
    (tmp / "data" / "regles.json").unlink(missing_ok=True)
    regles._state.clear()
    inbox = tmp / "Downloads"
    inbox.mkdir(exist_ok=True)
    (inbox / "vieux.pdf").write_text("déjà là")
    out = tools.execute("regle", {"action": "ajouter", "nom": "Factures", "declencheur": "nouveau_fichier",
                                  "valeur": str(inbox), "filtre": "*.pdf", "instruction": "Range-le dans Documents/Factures."})
    assert "en place" in out, out
    assert tools.execute("regle", {"action": "ajouter", "nom": "x", "declencheur": "batterie_sous", "valeur": "bas",
                                   "instruction": "y"}).startswith("ERREUR")
    assert regles.check() == []                              # premier passage : ce qui existait ne compte pas
    (inbox / "facture.pdf").write_text("contenu")
    (inbox / "photo.jpg").write_text("x")
    (inbox / "en_cours.pdf.crdownload").write_text("x")
    assert regles.check() == []                              # vu une fois : on attend que la taille soit stable
    fired = regles.check()
    assert len(fired) == 1 and "facture.pdf" in fired[0][1] and fired[0][0]["nom"] == "Factures"
    assert "[Règle « Factures »]" in regles.prompt(*fired[0]) and "Range-le" in regles.prompt(*fired[0])
    assert regles.check() == []                              # pas deux fois pour le même fichier

    running = {"explorer"}
    saved = regles._processes
    regles._processes = lambda: set(running)
    try:
        tools.execute("regle", {"action": "ajouter", "nom": "Montage", "declencheur": "application_ouverte",
                                "valeur": "Premiere", "instruction": "Coupe les notifications."})
        assert regles.check() == []
        running.add("premiere")
        fired = regles.check()
        assert [f[0]["nom"] for f in fired] == ["Montage"] and regles.check() == []
        running.discard("premiere"); regles.check(); 
        for _ in range(10):                                  # garde-fou : pas plus de 6 déclenchements par heure
            running.add("premiere"); regles.check(); running.discard("premiere"); regles.check()
        assert len(regles._state["Montage"]["tirs"]) == regles.MAX_PER_HOUR
    finally:
        regles._processes = saved
    assert "Factures" in tools.execute("regle", {"action": "lister"})
    assert "1 règle" in tools.execute("regle", {"action": "supprimer", "nom": "montage"})


def test_wake_model_repairs_bad_download():
    from jarvis.voice import load_wake_model
    folder = tmp / "modeles_reveil"
    folder.mkdir(exist_ok=True)
    (folder / "melspectrogram.onnx").write_bytes(b"tronque")
    calls = {"dl": 0, "load": 0}

    def downloader():
        calls["dl"] += 1
        if not (folder / "melspectrogram.onnx").exists():
            (folder / "melspectrogram.onnx").write_bytes(b"fichier complet")

    def loader():
        calls["load"] += 1
        if (folder / "melspectrogram.onnx").read_bytes() != b"fichier complet":
            raise RuntimeError("INVALID_PROTOBUF")
        return "modele"

    assert load_wake_model("hey_jarvis", loader, downloader, str(folder)) == "modele"
    assert calls == {"dl": 2, "load": 2}                    # effacé, retéléchargé, rechargé
    assert load_wake_model("hey_jarvis", loader, downloader, str(folder)) == "modele" and calls["load"] == 3


def test_tides_and_smart_home():
    import requests
    from jarvis.tools import connecteurs, planning

    class R:
        def __init__(self, data, code=200): self.data, self.status_code, self.text = data, code, "x"
        headers = {"content-type": "application/json"}
        def json(self): return self.data

    def fake_get(url, params=None, timeout=0, headers=None):
        assert headers["Authorization"].startswith("Bearer ")
        if url.endswith("/sites"):
            return R({"sites": [{"site_id": "cancale", "site_name": "Cancale"}, {"site_id": "la-rochelle", "site_name": "La Rochelle"}]})
        if params["site"] == "la-rochelle":
            return R({"error": "invalid_site"}, 400)
        return R({"site_name": "Cancale", "data": [{"date": params["from"], "extrema": [
            {"type": "BM", "time": "08:12", "height": 1.434}, {"type": "PM", "time": "13:29", "height": 12.1, "coef": 95}]}]})

    connecteurs._sites.clear()
    saved_get, saved_req = requests.get, requests.request
    requests.get = fake_get
    try:
        out = tools.execute("marees", {"port": "cancale"})
        assert "basse mer à 08 h 12 : 1.43 m" in out and "pleine mer à 13 h 29 : 12.10 m, coefficient 95" in out, out
        assert "clé personnelle" in tools.execute("marees", {"port": "La Rochelle"})
        assert tools.execute("marees", {}).startswith("ERREUR")
        CONFIG["port"] = "Cancale"
        assert "Marées à Cancale" in tools.execute("marees", {"jour": "demain"})
        assert "marée du jour à Cancale" in planning.brief_prompt() and "basses mers" in planning.brief_prompt()
        CONFIG["port"] = ""
        assert "marees" not in planning.brief_prompt()

        assert tools.execute("maison", {"action": "lister"}).startswith("ERREUR")            # pas configurée
        os.environ["JARVIS_HA_URL"], os.environ["JARVIS_HA_TOKEN"] = "http://ha.local:8123/", "jeton"
        states = [{"entity_id": "light.salon", "state": "off", "attributes": {"friendly_name": "Lampe du salon"}},
                  {"entity_id": "media_player.tele", "state": "on", "attributes": {"friendly_name": "Télé du salon", "source_list": ["HDMI 1", "Netflix"]}},
                  {"entity_id": "cover.volet", "state": "closed", "attributes": {"friendly_name": "Volet chambre"}},
                  {"entity_id": "sensor.temp", "state": "19.5", "attributes": {"friendly_name": "Température salon"}}]
        calls = []

        def fake_request(method, url, json=None, timeout=0, headers=None):
            assert headers["Authorization"] == "Bearer jeton" and url.startswith("http://ha.local:8123/api/")
            if method == "GET":
                return R(states)
            calls.append((url.split("/api/services/")[1], json))
            return R([])
        requests.request = fake_request
        listing = tools.execute("maison", {"action": "lister"})
        assert "Lampe du salon (lumière) : off" in listing and "Température" not in listing
        assert "envoyé" in tools.execute("maison", {"action": "allumer", "appareil": "lampe du salon"})
        tools.execute("maison", {"action": "regler", "appareil": "lampe salon".replace("lampe salon", "Lampe du salon"), "valeur": "40%"})
        tools.execute("maison", {"action": "chaine", "appareil": "télé", "valeur": "3"})
        tools.execute("maison", {"action": "source", "appareil": "tele", "valeur": "netflix"})
        tools.execute("maison", {"action": "regler", "appareil": "télé", "valeur": "25"})
        tools.execute("maison", {"action": "ouvrir", "appareil": "volet"})
        assert calls == [
            ("light/turn_on", {"entity_id": "light.salon"}),
            ("light/turn_on", {"entity_id": "light.salon", "brightness_pct": 40.0}),
            ("media_player/play_media", {"entity_id": "media_player.tele", "media_content_type": "channel", "media_content_id": "3"}),
            ("media_player/select_source", {"entity_id": "media_player.tele", "source": "Netflix"}),
            ("media_player/volume_set", {"entity_id": "media_player.tele", "volume_level": 0.25}),
            ("cover/open_cover", {"entity_id": "cover.volet"})], calls
        assert "19.5" in tools.execute("maison", {"action": "etat", "appareil": "température"})
        assert tools.execute("maison", {"action": "allumer", "appareil": "frigo"}).startswith("ERREUR")
    finally:
        requests.get, requests.request = saved_get, saved_req
        os.environ.pop("JARVIS_HA_URL", None); os.environ.pop("JARVIS_HA_TOKEN", None)
        connecteurs._sites.clear()


def test_tv_over_adb():
    from jarvis.tools import tele
    cfgmod.DATA = tmp / "data"
    (tmp / "data" / "tele.json").unlink(missing_ok=True)
    sent = []
    state = {"awake": False}

    def fake_run(args, timeout=15):
        if args[1] == "connect":
            return f"connected to {args[2]}"
        cmd = args[-1]
        sent.append(cmd)
        if "getprop" in cmd:
            return "MiTV-AESP0"
        if "WAKEUP" in cmd:
            state["awake"] = True
        if "KEYCODE_SLEEP" in cmd:
            state["awake"] = False
        if "mWakefulness" in cmd:
            return "mWakefulness=Awake" if state["awake"] else "mWakefulness=Asleep"
        if "pm list packages" in cmd:
            return "package:com.netflix.ninja\npackage:fr.exemple.meteotv"
        if "--get" in cmd:
            return "volume is 5 in range [0..30]"
        if "monkey" in cmd:
            return "Events injected: 1"
        return ""

    saved = tele._adb, tele._run, tele.discover
    tele._adb, tele._run = (lambda: "adb"), fake_run
    try:
        tele.discover = lambda: []
        assert tools.execute("tele", {"action": "allumer"}).startswith("ERREUR")          # adresse inconnue
        assert tools.execute("tele", {"action": "chercher"}).startswith("ERREUR")
        tele.discover = lambda: ["192.168.1.42"]
        assert "MiTV-AESP0" in tools.execute("tele", {"action": "chercher"})
        assert tools.execute("tele", {"action": "allumer"}) == "Télé allumée."
        tools.execute("tele", {"action": "chaine", "valeur": "la 27"})
        assert sent[-1] == "input keyevent KEYCODE_2 KEYCODE_7 KEYCODE_DPAD_CENTER"
        tools.execute("tele", {"action": "volume", "valeur": "50"})
        assert sent[-1].endswith("--set 15")                                              # 50 % de 30
        tools.execute("tele", {"action": "volume_plus", "repetitions": "3"})
        assert sent[-1] == "input keyevent KEYCODE_VOLUME_UP KEYCODE_VOLUME_UP KEYCODE_VOLUME_UP"
        assert "lancé" in tools.execute("tele", {"action": "application", "valeur": "Netflix"})
        assert "com.netflix.ninja" in sent[-1]
        assert "lancé" in tools.execute("tele", {"action": "application", "valeur": "meteotv"})   # trouvée parmi les installées
        assert tools.execute("tele", {"action": "application", "valeur": "Disney"}).startswith("ERREUR")
        tools.execute("tele", {"action": "source", "valeur": "HDMI 2"})
        assert sent[-1] == "input keyevent KEYCODE_TV_INPUT_HDMI_2"
        assert tools.execute("tele", {"action": "eteindre"}) == "Télé éteinte."
        assert "en veille" in tools.execute("tele", {"action": "etat"})
        tele._adb = lambda: None
        assert "winget install" in tools.execute("tele", {"action": "allumer"})
    finally:
        tele._adb, tele._run, tele.discover = saved


def test_online_calendar_documents_and_report_extras():
    import datetime as dt
    import requests
    from jarvis.tools import perso, planning
    cfgmod.DATA = tmp / "data"
    tomorrow = dt.date.today() + dt.timedelta(days=1)
    first_monday = dt.date(2026, 1, 5)
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//essai//FR\r\n"
           f"BEGIN:VEVENT\r\nUID:1\r\nDTSTART:{tomorrow:%Y%m%d}T093000\r\nDTEND:{tomorrow:%Y%m%d}T103000\r\n"
           "SUMMARY:Banque\r\nLOCATION:Agence centre\r\nEND:VEVENT\r\n"
           f"BEGIN:VEVENT\r\nUID:2\r\nDTSTART:{first_monday:%Y%m%d}T180000\r\nDTEND:{first_monday:%Y%m%d}T190000\r\n"
           "RRULE:FREQ=DAILY\r\nSUMMARY:Sport\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")

    class R:
        text = ics
        def raise_for_status(self): pass
    saved = requests.get
    requests.get = lambda url, timeout=0: R()
    os.environ["JARVIS_AGENDA_ICS"] = "https://calendar.exemple/secret.ics"
    perso._ics_cache.update(quand=0.0, texte=[])
    try:
        out = tools.execute("agenda", {"action": "lister", "date": "demain"})
        assert "09:30 : Banque — Agence centre" in out and "18:00 : Sport" in out, out     # répété : déplié
        at = dt.datetime.combine(tomorrow, dt.time(8, 30))
        due = perso.agenda_due(at)
        assert any("Banque" in d and "dans une heure" in d for d in due), due
        assert not any("Banque" in d for d in perso.agenda_due(at))
    finally:
        requests.get = saved
        os.environ.pop("JARVIS_AGENDA_ICS", None)
        perso._ics_cache.update(quand=0.0, texte=[])

    long_text = "".join(f"ligne {i:05d}\n" for i in range(4000))                     # 48 000 caractères
    (tmp / "Documents" / "long.txt").write_text(long_text)
    part1 = tools.execute("lire_fichier", {"chemin": "documents/long.txt"})
    assert "ligne 00000" in part1 and "debut=20000" in part1
    part3 = tools.execute("lire_fichier", {"chemin": "documents/long.txt", "debut": "40000"})
    assert "ligne 03999" in part3 and "Pour la suite" not in part3
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Devis"; ws.append(["Poste", "Prix"]); ws.append(["Toiture", 4800])
    wb.save(tmp / "Documents" / "devis.xlsx")
    sheet = tools.execute("lire_fichier", {"chemin": "documents/devis.xlsx"})
    assert "## Feuille : Devis" in sheet and "Toiture | 4800" in sheet

    CONFIG["veille"] = ["prix du gazole", "météo marine"]
    p = planning.brief_prompt()
    assert "colis en cours de livraison" in p and "factures" in p and "prix du gazole, météo marine" in p
    CONFIG["veille"] = []
    assert "vingt-quatre heures" not in planning.brief_prompt() and "{veille}" not in planning.brief_prompt()


def test_dictation_helpers():
    from jarvis.dictee import depart
    from jarvis.core import plain
    from jarvis.voice import DICT_END, dictation_prompt
    d = depart("Prends en dictée, un mail pour Sophie")
    assert d.genre == "note" and d.consigne == "un mail pour Sophie"
    assert depart("Dictée").genre == "curseur" and depart("ouvre la dictée vocale de word") is None    # 0.45 : au curseur
    assert DICT_END.search(plain("et voilà, fin de la dictée")) and not DICT_END.search(plain("la fin du mois"))
    p = dictation_prompt("bonjour sophie voici les factures", "envoie-le par mail à Sophie")
    assert "bonjour sophie voici les factures" in p and "envoie-le par mail à Sophie" in p
    assert "presse-papiers" in dictation_prompt("texte", "")


def test_wake_by_name_and_two_ports():
    from jarvis.tools import connecteurs, planning
    from jarvis.voice import find_wake
    assert find_wake("Jarvis.") == (True, "")
    assert find_wake("J'avise ou volet bloc note") == (True, "ou volet bloc note")
    assert find_wake("J'avais dit non")[0] is False
    assert find_wake("Jarvis, ouvre Chrome et mets le son à trente") == (True, "ouvre Chrome et mets le son à trente")
    assert find_wake("Et Jarvis !")[0] and find_wake("Hé Jarvis, quelle heure est-il ?")[1] == "quelle heure est-il ?"
    assert find_wake("Dis Jarvis")[0] and find_wake("Djarvis")[0] and find_wake("Jarvice")[0] and find_wake("jervis")[0]
    assert find_wake("Jarvis merci") == (True, "merci")                 # 0.45 : un seul mot après est une demande
    assert not find_wake("J'arrive dans cinq minutes")[0]
    assert not find_wake("Il a parlé de Jarvis hier soir")[0]            # « Jarvis » au milieu d'une phrase
    assert not find_wake("")[0] and not find_wake("Bonjour tout le monde")[0]

    CONFIG["port"] = ["Saint-Malo", "Pointe d'Agon"]
    assert connecteurs.habitual_ports() == ["Saint-Malo", "Pointe d'Agon"]
    assert "à Saint-Malo et à Pointe d'Agon" in planning.brief_prompt()
    asked = []
    saved_site, saved_get = connecteurs._site, connecteurs._tide_get
    connecteurs._site = lambda port: asked.append(port) or {"site_id": port.lower(), "site_name": port}
    connecteurs._tide_get = lambda path, **p: {"site_name": p["site"], "data": [{"date": p["from"], "extrema": [
        {"type": "BM", "time": "07:35", "height": 4.08}]}]}
    try:
        out = tools.execute("marees", {})
        assert asked == ["Saint-Malo", "Pointe d'Agon"] and out.count("basse mer à 07 h 35") == 2, out
        CONFIG["port"] = "Granville"
        asked.clear(); tools.execute("marees", {})
        assert asked == ["Granville"]
    finally:
        connecteurs._site, connecteurs._tide_get = saved_site, saved_get
        CONFIG["port"] = ""


def test_fixes_from_first_real_session():
    """Défauts relevés dans le journal du premier essai réel (01/12/2026)."""
    from jarvis.tools import pc, system
    from jarvis.voice import find_wake
    # « Jarvis » transcrit de travers par Whisper
    assert find_wake("J'ai un vis.") == (True, "")
    assert find_wake("J'ai revis, créé un nouveau projet dans NAPBULT.") == (True, "créé un nouveau projet dans NAPBULT.")
    assert find_wake("Et j'en revisse.")[0] and find_wake("J'ai revis ce...")[0]
    for other in ("J'arrive dans cinq minutes", "J'ai vu ce film hier soir", "Je vis ici depuis dix ans",
                  "J'ai reçu ton message", "J'ai un avis sur la question", "sur le thème de la pêche à la mouche."):
        assert not find_wake(other)[0], other
    # une vraie pause, et plus de minuteur détourné dans les procédures
    assert tools.execute("attendre", {"secondes": "0.05"}) == "Pause terminée."
    bad = tools.execute("apprendre_procedure", {"nom": "p", "description": "d", "etapes": [
        {"outil": "souris", "arguments": {"action": "clic", "x": 10, "y": 10}}]})
    assert bad.startswith("ERREUR") and "fenetre" in bad
    assert "attendre" in tools.execute("apprendre_procedure", {"nom": "p", "description": "d", "etapes": [
        {"outil": "minuteur", "arguments": {"secondes": 2}}]})
    ok = tools.execute("apprendre_procedure", {"nom": "napbuild_essai", "description": "d", "etapes": [
        {"outil": "souris", "arguments": {"action": "clic", "x": 57, "y": 141, "fenetre": "NapBuild"}},
        {"outil": "attendre", "arguments": {"secondes": 2}}]})
    assert "apprise" in ok, ok
    tools.execute("procedures", {"action": "supprimer", "nom": "napbuild_essai"})
    assert system.window_scale(1920, 1040) == 1920 / 1568 and system.window_scale(1280, 700) == 1.0
    # réglages à la voix : effet immédiat, gardés au prochain lancement
    cfgmod.DATA = tmp / "data"
    pc._config.DATA = tmp / "data"
    assert "voix" in tools.execute("reglages", {"action": "lister"})
    out = tools.execute("reglages", {"action": "changer", "reglage": "voix", "valeur": "Eloise"})
    assert "EloiseNeural" in out and CONFIG["voix"]["tts_voix"] == "fr-FR-EloiseNeural"
    assert tools.execute("reglages", {"action": "changer", "reglage": "voix", "valeur": "Zorglub"}).startswith("ERREUR")
    tools.execute("reglages", {"action": "changer", "reglage": "vitesse_voix", "valeur": "+15%"})
    assert CONFIG["voix"]["tts_vitesse"] == "+15%"
    saved_core, tools.runtime.core = tools.runtime.core, None       # sans coeur en marche : gardé pour le prochain lancement
    try:
        with FakeOllama(models=[cfgmod.profile(CONFIG)["modele"]]):  # Ollama prêt : le passage au local est accepté
            out = tools.execute("reglages", {"action": "changer", "reglage": "cerveau", "valeur": "local"})
    finally:
        tools.runtime.core = saved_core
    assert "prochain lancement" in out and CONFIG["cerveau"]["fournisseur"] == "forfait"   # rien ne change à chaud
    reloaded = cfgmod.load_config()
    assert reloaded["voix"]["tts_voix"] == "fr-FR-EloiseNeural" and reloaded["cerveau"]["fournisseur"] == "ollama"
    (tmp / "data" / "reglages_voix.json").unlink()
    CONFIG["voix"]["tts_voix"], CONFIG["voix"]["tts_vitesse"], CONFIG["cerveau"]["fournisseur"] = "fr-FR-DeniseNeural", "+8%", "forfait"
    core = make_core()
    core.brain = FakeBrain()
    assert "pas de modèle local" in tools.execute("renfort_claude", {"actif": False})


def test_local_creation_and_tone():
    """Recettes ComfyUI (faux serveur) et réglage du ton."""
    import json
    import requests
    from jarvis import brain
    from jarvis.tools import creation, pc
    from jarvis.tools.registry import runtime
    rec = tmp / "recettes"
    rec.mkdir(exist_ok=True)
    out = tmp / "creations"
    runtime.config["creation"] = {"comfyui_url": "http://comfy", "recettes": str(rec), "dossier": str(out)}
    assert "Aucune recette" in creation.creer("lister")
    (rec / "retoucher.json").write_text(json.dumps({
        "1": {"class_type": "LoadImage", "inputs": {"image": "{{image}}"}},
        "2": {"class_type": "Texte", "inputs": {"text": "photo, {{texte}}", "seed": "{{graine}}", "width": "{{largeur}}"}},
        "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}}}), encoding="utf-8")
    (rec / "retoucher.txt").write_text("Retouche une photo d'après une consigne.", encoding="utf-8")
    listing = creation.creer("lister")
    assert "retoucher" in listing and "image, largeur, texte" in listing
    assert "a besoin de : image" in creation.creer("lancer", "retoucher", texte="ciel bleu")
    photo = tmp / "photo.png"
    photo.write_bytes(b"png")
    sent = {}

    class R:
        def __init__(self, data=None, code=200, content=b""):
            self._d, self.status_code, self.content, self.text = data or {}, code, content, ""
        def json(self): return self._d
        def raise_for_status(self):
            if self.status_code != 200: raise requests.HTTPError(str(self.status_code))

    def get(url, **kw):
        if url.endswith("/system_stats"): return R()
        if "/history/" in url:
            return R({"job1": {"status": {"completed": True, "status_str": "success"},
                               "outputs": {"3": {"images": [{"filename": "r.png", "subfolder": "", "type": "output"}]}}}})
        if url.endswith("/view"): return R(content=b"resultat")
        raise AssertionError(url)

    def post(url, **kw):
        if url.endswith("/upload/image"): return R({"name": "photo.png", "subfolder": ""})
        if url.endswith("/prompt"):
            sent.update(kw["json"]["prompt"])
            return R({"prompt_id": "job1"})
        raise AssertionError(url)

    old = requests.get, requests.post
    requests.get, requests.post = get, post
    try:
        answer = creation.creer("lancer", "retoucher", texte="ciel bleu", image=str(photo), ouvrir=False)
        assert answer.startswith("Créé en"), answer
        assert sent["1"]["inputs"]["image"] == "photo.png"
        assert sent["2"]["inputs"]["text"] == "photo, ciel bleu"
        assert isinstance(sent["2"]["inputs"]["seed"], int) and sent["2"]["inputs"]["width"] == 1024
        assert [p.read_bytes() for p in out.iterdir()] == [b"resultat"]
        requests.post = lambda url, **kw: R({"node_errors": {"2": {"class_type": "Texte", "errors": [
            {"message": "modèle absent", "details": ""}]}}}, 400) if url.endswith("/prompt") else post(url, **kw)
        assert "Texte : modèle absent" in creation.creer("lancer", "retoucher", texte="x", image=str(photo))
        def down(url, **kw): raise requests.ConnectionError()
        requests.get = down
        from jarvis import services as _services
        real_cmd, _services.comfy_command = _services.comfy_command, lambda config: None   # pas de vrai ComfyUI lancé
        try:
            assert "ne répond pas" in creation.creer("lancer", "retoucher", texte="x", image=str(photo))
        finally:
            _services.comfy_command = real_cmd
    finally:
        requests.get, requests.post = old
    cfg = cfgmod.load_config()
    assert "TON" not in brain.system_prompt(cfg)
    cfg["assistant"]["ton"] = "cru"
    assert "TON : très familier et cru" in brain.system_prompt(cfg) and "outil creer" in brain.system_prompt(cfg)
    cfgmod.DATA = tmp / "data"
    assert "tons possibles" in pc.reglages("changer", "ton", "poli")
    assert "'familier'" in pc.reglages("changer", "ton", "Familier")


def test_fast_wake():
    """Réveil : le petit modèle répond d'abord, le principal ne sert qu'en rattrapage ou pour la suite."""
    import numpy as np
    from jarvis.voice import SR, Listener
    calls, woke = [], []

    def make(fast_text, main_text):
        l = object.__new__(Listener)
        l.fast, l.on_wake, l._keep = object(), lambda: woke.append(1), False
        l.quick_text = lambda audio: (calls.append("rapide"), fast_text)[1]
        l.transcribe = lambda audio, strict=False, hotwords=None: (calls.append(f"principal {len(audio) / SR:.1f}"), main_text)[1]
        return l
    short, long_ = np.zeros(SR, "float32"), np.zeros(SR * 4, "float32")
    assert make("Jarvis.", "x").spot_wake(short) == (True, "") and calls == ["rapide"] and woke == [1]
    calls.clear()
    assert make("Jarvis, ouvre crome", "Jarvis, ouvre Chrome.").spot_wake(long_) == (True, "ouvre Chrome.")
    assert calls == ["rapide", "principal 4.0"]
    calls.clear()                          # raté par le petit modèle : le principal écoute tout (6 s au plus), une fois
    assert make("Charme vise", "Jarvis, mets la radio").spot_wake(long_) == (True, "mets la radio")
    assert calls == ["rapide", "principal 4.0"]
    calls.clear()
    del woke[:]
    assert make("il fait beau", "il fait beau dehors").spot_wake(long_) == (False, "") and not woke
    assert calls == ["rapide", "principal 4.0"]
    calls.clear()                          # 19/12 : « Jarvis » au milieu de la phrase (bruit avant) réveille aussi
    assert make("bon alors Jarvis ouvre mes images", "x").spot_wake(short) == (True, "ouvre mes images")


def test_speech_starts_early():
    """La voix part phrase par phrase ; les phrases courtes sont gardées en cache."""
    import threading
    from jarvis.voice import Speaker, split_sentences
    assert split_sentences("C'est fait. Le fichier est rangé dans Documents. Oui.") == \
        ["C'est fait.", "Le fichier est rangé dans Documents. Oui."]
    sp = object.__new__(Speaker)
    sp.cfg, sp.stop, sp.speaking, sp._mixer, sp._sapi = {}, threading.Event(), threading.Event(), None, None
    events = []
    sp._clip = lambda text: (events.append("prépare " + text), (text, False))[1]
    sp._play = lambda path: events.append("dit " + path)
    sp._edge("Un. Voici la deuxième phrase. Et la troisième phrase.")
    assert [e for e in events if e.startswith("dit")] == ["dit Un.", "dit Voici la deuxième phrase.", "dit Et la troisième phrase."]
    assert events.index("dit Un.") > events.index("prépare Un.")
    def broken(text):
        if "deuxième" in text: raise OSError("plus de réseau")
        return text, False
    sp._clip, said = broken, []
    sp._sapi_say = lambda text: said.append(text)
    sp._edge("Première phrase assez longue. Voici la deuxième phrase. Et la troisième phrase.")
    assert said == ["Voici la deuxième phrase. Et la troisième phrase."]
    try:
        sp._edge("Voici la deuxième phrase.")
        raise AssertionError("devait échouer")
    except OSError:
        pass


def test_display_scaling_and_hidden_engine_console():
    from jarvis import widget
    from jarvis.blob import bubble
    try:
        assert widget.set_scale(1.5) == 1.5 and (widget.W, widget.H, widget.B) == (720, 285, 270)
    finally:
        widget.set_scale(1.0)
    assert (widget.W, widget.H, widget.B) == widget.BASE
    small, b1 = bubble("ouvre chrome", "C'est fait.", asking=True)
    big, b2 = bubble("ouvre chrome", "C'est fait.", asking=True, scale=2.0)
    assert 1.8 < big.size[0] / small.size[0] < 2.2 and 1.8 < big.size[1] / small.size[1] < 2.2
    assert b2["oui"][3] - b2["oui"][1] == 2 * (b1["oui"][3] - b1["oui"][1])
    import subprocess
    import jarvis.__main__ as main
    seen, real_platform, real_init = [], sys.platform, subprocess.Popen.__init__
    subprocess.Popen.__init__ = lambda self, args, *r, **kw: seen.append(kw.get("creationflags", 0))
    sys.platform = "win32"
    try:
        main.hide_child_consoles()
        for args in ([r"C:\\x\\claude.exe", "--print"], '"C:\\Program Files\\x\\claude.exe" -p', ["cmd.exe", "/k"], "notepad"):
            subprocess.Popen.__init__(None, args)
    finally:
        sys.platform, subprocess.Popen.__init__ = real_platform, real_init
    assert seen == [0x08000000, 0x08000000, 0, 0], seen



def test_long_memory():
    import datetime as dt
    import json
    import time
    from jarvis.brain import system_prompt
    from jarvis.core import journal
    from jarvis.tools import souvenirs
    cfgmod.DATA = _coremod.DATA = tmp / "data"
    extras.MEMORY_FILE = tmp / "data" / "memoire.json"
    extras.MEMORY_FILE.write_text(json.dumps(["Il aime le café serré"]), encoding="utf-8")     # ancien format
    souvenirs._write_pending([])
    assert extras.load_facts()[0]["source"] == "dit" and extras.load_memory() == ["Il aime le café serré"]
    assert tools.execute("memoriser", {"information": "il aime le cafe serré."}) == "Je le savais déjà."
    # un échange est mis de côté, puis relu au calme par un appel à part
    core, asked = make_core(), []
    reply = ('Voici : {"faits": [{"texte": "Sa sœur Léa habite à Rennes, anniversaire le 3 mai", "categorie": '
             '"personne"}, {"texte": "Il aime le café serré", "categorie": "preference"}, {"texte": "x"}], '
             '"resume": "Il a parlé de sa sœur Léa."}')
    core.brain.side = lambda prompt, system="": asked.append(prompt) or reply
    core.ask("Ma sœur Léa habite à Rennes et son anniversaire est le 3 mai")
    core.ask("[Instruction planifiée « x »] fais le point")               # demande interne : pas retenue
    assert len(souvenirs._pending()) == 1
    assert not souvenirs.due() and souvenirs.due(time.time() + souvenirs.IDLE + 1)
    assert souvenirs.run(core) == ["Sa sœur Léa habite à Rennes, anniversaire le 3 mai"]
    assert "Ma sœur Léa" in asked[0] and "café serré" in asked[0] and "Instruction planifiée" not in asked[0]
    fact = extras.load_facts()[-1]
    assert fact["source"] == "auto" and fact["categorie"] == "personne" and fact["date"] == dt.date.today().isoformat()
    assert len(extras.load_facts()) == 2 and souvenirs._pending() == [] and not souvenirs.due()
    today = tmp / "data" / "resumes" / f"{dt.date.today().isoformat()}.md"
    assert "Il a parlé de sa sœur Léa." in today.read_text(encoding="utf-8")
    assert "[memoire] retenu : Sa sœur Léa" in (tmp / "data" / "journal.log").read_text(encoding="utf-8")
    # que des ordres brefs : aucun appel ; cerveau en panne : rien n'est perdu ; cerveau sans appel à part : vidé
    asked.clear()
    souvenirs.note("monte le volume", "C'est fait.")
    assert souvenirs.run(core) == [] and not asked and souvenirs._pending() == []
    core.brain.side = lambda prompt, system="": 1 / 0
    souvenirs.note("Je pars en vacances en Bretagne tout le mois d'août", "Noté.")
    assert souvenirs.run(core) == [] and len(souvenirs._pending()) == 1 and not souvenirs.due()
    del core.brain.side
    assert souvenirs.run(core) == [] and souvenirs._pending() == []
    CONFIG["memoire_automatique"] = False
    souvenirs.note("Mon médecin est le docteur Martin à Granville", "Noté.")
    assert souvenirs._pending() == []
    CONFIG["memoire_automatique"] = True
    assert souvenirs.parse("n'importe quoi") == ([], "") and souvenirs.parse('{"faits": "non", "resume": 3}')[0] == []
    # recherche dans toute la mémoire, sans accents ni limite de date
    tools.execute("contacts", {"action": "ajouter", "nom": "Paul Durand", "email": "paul@exemple.fr"})
    with open(tmp / "data" / "journal.log", "a", encoding="utf-8") as f:
        f.write("2024-03-02 10:00:00 [vous] range les factures du bateau dans Documents/Bateau\n")
    out = tools.execute("se_souvenir", {"recherche": "anniversaire de lea"})
    assert out.startswith("[retenu le") and "3 mai" in out.splitlines()[0], out
    assert "paul@exemple.fr" in tools.execute("se_souvenir", {"recherche": "Durand"})
    assert "[lui, le 2024-03-02 à 10:00]" in tools.execute("se_souvenir", {"recherche": "factures bateau"})
    assert "résumé du" in tools.execute("se_souvenir", {"recherche": "soeur"})
    assert tools.execute("se_souvenir", {"recherche": "zanzibar"}).startswith("Rien trouvé")
    assert "Il a parlé de sa sœur" in tools.execute("se_souvenir", {"jour": "aujourd'hui"})
    assert "ses demandes ce jour-là" in tools.execute("se_souvenir", {"jour": "2024-03-02"})
    assert tools.execute("se_souvenir", {"jour": "2001-01-01"}).startswith("Rien en mémoire")
    assert "Léa" in tools.execute("se_souvenir", {})
    # la consigne ne grossit pas sans fin : les leçons et le plus récent, le reste par se_souvenir
    extras._save_memory(["Leçon : vérifier avant d'affirmer"] + [f"fait numéro {i}" for i in range(120)])
    prompt = system_prompt(CONFIG)
    assert "Leçon : vérifier" in prompt and "fait numéro 119" in prompt and "- fait numéro 5\n" not in prompt
    assert "41 informations plus anciennes" in prompt and "se_souvenir" in prompt
    # appel à part des cerveaux : sans outil, sans toucher à la conversation
    client = FakeClient([B(content=[B(type="text", text='{"faits": []}')])])
    brain = ClaudeBrain(CONFIG, client=client)
    assert brain.side("question", "système") == '{"faits": []}' and brain.messages == []
    assert "tools" not in client.calls[0] and client.calls[0]["system"] == "système"
    extras._save_memory([])
    tools.execute("contacts", {"action": "supprimer", "nom": "Paul Durand"})


def test_proposed_skills():
    import json
    import time
    from jarvis.core import Channel
    from jarvis.tools import competences, registry, savoir
    cfgmod.DATA = _coremod.DATA = tmp / "data"
    for name in ("propositions.json", "a_apprendre.json", "savoir_faire.json"):
        (tmp / "data" / name).unlink(missing_ok=True)
    core, said, asked = make_core(), [], []

    class Chan(Channel):
        def notify(self, message): said.append(message)
    core.default = Chan()
    folder = tmp / "rangement"
    plan = []
    core.brain.ask = lambda text: [tools.execute(n, a) for n, a in plan] and "C'est fait."
    reply = {"garder": True, "nom": "Ranger Factures", "description": "ranger une facture dans son dossier.",
             "etapes": [1, 2, 9], "parametres": [{"nom": "dossier", "description": "dossier de rangement",
                                                  "valeur": str(folder)},
                                                 {"nom": "absent", "description": "x", "valeur": "introuvable"}]}
    core.brain.side = lambda prompt, system="": asked.append(prompt) or json.dumps(reply)
    # une demande à un seul outil, une demande en erreur, une demande interne : rien à proposer
    plan[:] = [("creer_dossier", {"chemin": str(folder)})]
    core.ask("crée le dossier de rangement")
    plan[:] = [("creer_dossier", {"chemin": str(folder)}), ("lire_fichier", {"chemin": str(folder / "absent.txt")})]
    core.ask("crée le dossier et lis le fichier")
    plan[:] = [("creer_dossier", {"chemin": str(folder)}),
               ("ecrire_fichier", {"chemin": str(folder / "facture.txt"), "contenu": "payée"})]
    core.ask("[Instruction planifiée « x »] range la facture")
    assert competences._read(competences._pending_file()) == [] and registry.runtime.suivi is None
    # plusieurs outils sans erreur : mise de côté, examinée au calme, proposée une seule fois
    plan.insert(1, ("lire_memoire", {}))                        # une consultation n'est pas une étape
    core.ask("range la facture dans le dossier de rangement")
    pending = competences._read(competences._pending_file())
    assert len(pending) == 1 and [s["outil"] for s in pending[0]["etapes"]] == ["creer_dossier", "ecrire_fichier"]
    assert not competences.due() and competences.due(time.time() + competences.IDLE + 1)
    proposal = competences.run(core)
    assert proposal["nom"] == "ranger_factures" and proposal["parametres"] == {"dossier": "dossier de rangement"}
    assert proposal["etapes"][0]["arguments"] == {"chemin": "{dossier}"}
    assert proposal["etapes"][1]["arguments"]["chemin"].startswith("{dossier}")
    assert "range la facture" in asked[0] and "1. creer_dossier" in asked[0] and "lire_memoire" not in asked[0]
    assert len(said) == 1 and "ranger une facture dans son dossier, en 2 étapes" in said[0]
    assert "ranger_factures" in tools.TOOLS["proposition_procedure"].description and registry.dirty
    assert savoir.load() == [] and competences._read(competences._pending_file()) == []
    core.ask("range la facture dans le dossier de rangement")   # la même : jamais reproposée
    assert competences._read(competences._pending_file()) == [] and not competences.due(time.time() + 1e6)
    # il dit oui : la procédure est apprise et se rejoue avec une autre valeur
    assert "ranger_factures" in tools.execute("proposition_procedure", {"decision": "voir"})
    assert "apprise (2 étapes)" in tools.execute("proposition_procedure", {"decision": "garder"})
    other = tmp / "rangement2"
    assert "exécutée" in tools.execute("refaire", {"nom": "ranger_factures", "valeurs": {"dossier": str(other)}})
    assert (other / "facture.txt").read_text(encoding="utf-8") == "payée"
    assert tools.execute("proposition_procedure", {"decision": "garder"}) == "Aucune proposition en attente."
    assert "(aucune)" in tools.TOOLS["proposition_procedure"].description
    # une autre manipulation : pas avant quatre heures, puis refusée, donc écartée pour de bon
    plan[:] = [("ecrire_fichier", {"chemin": str(folder / "a.txt"), "contenu": "un"}),
               ("copier", {"source": str(folder / "a.txt"), "destination": str(folder / "b.txt")})]
    core.ask("écris la note et copie-la")
    assert not competences.due(time.time() + competences.IDLE + 1)
    assert competences.due(time.time() + competences.GAP + 1)
    reply.update(nom="ranger_factures", description="copier la note", etapes="non", parametres=[])
    assert competences.run(core)["nom"] == "ranger_factures_2" and len(said) == 2
    assert tools.execute("proposition_procedure", {"decision": "refuser"}).startswith("Entendu")
    assert [p["nom"] for p in savoir.load()] == ["ranger_factures"]
    core.ask("écris la note et copie-la")
    assert competences._read(competences._pending_file()) == []
    # jugée sans intérêt, réponse illisible, outil interdit, réglage coupé : aucune question
    competences._write(competences._file(), [dict(p, quand=0) for p in competences.proposals()])
    plan[:] = [("lister_dossier", {"chemin": str(folder)}), ("lire_fichier", {"chemin": str(folder / "a.txt")})]
    core.ask("que contient le dossier de rangement")
    reply["garder"] = False
    assert competences.run(core) is None and len(said) == 2
    core.ask("que contient le dossier de rangement")
    assert competences._read(competences._pending_file()) == []
    assert competences.build("n'importe quoi", pending[0]["etapes"]) is None
    assert competences.candidate([{"outil": "creer_dossier", "arguments": {}, "ok": True},
                                  {"outil": "refaire", "arguments": {}, "ok": True}]) == []
    assert competences.candidate([{"outil": "souris", "arguments": {"x": 1, "y": 2}, "ok": True},
                                  {"outil": "taper_texte", "arguments": {"texte": "a"}, "ok": True}]) == []
    CONFIG["competences_automatiques"] = False
    plan[:] = [("creer_dossier", {"chemin": str(folder)}), ("lister_dossier", {"chemin": str(folder)})]
    core.ask("crée puis liste le dossier")
    assert competences._read(competences._pending_file()) == []
    CONFIG["competences_automatiques"] = True
    for name in ("propositions.json", "savoir_faire.json"):
        (tmp / "data" / name).unlink(missing_ok=True)
    savoir.refresh()
    competences.refresh()
    registry.dirty = False


def test_index_pc():
    """Index du PC : fichiers (nom et contenu), e-mails, mise à jour incrémentale, exclusions, sans FTS5."""
    import contextlib
    import time
    import zipfile
    from email.message import EmailMessage
    from jarvis.tools import index, mail
    docs = tmp / "Papiers"
    docs.mkdir(exist_ok=True)
    (docs / "Auto").mkdir(exist_ok=True)
    (docs / "Auto" / "Facture garage Dupont.txt").write_text("Vidange et pneus. Total 300 euros.\n"
                                                             "Mot de passe: tralala\n", encoding="utf-8")
    with zipfile.ZipFile(docs / "Lettre.docx", "w") as z:
        z.writestr("word/document.xml", "<w:p><w:t>Résiliation de l'assurance du bateau</w:t></w:p>")
    (docs / "notes.md").write_text("Penser à l'assurance de la maison.", encoding="utf-8")
    (docs / ".git").mkdir(exist_ok=True)
    (docs / ".git" / "config.txt").write_text("assurance cachée", encoding="utf-8")
    (docs / "identifiants banque.txt").write_text("assurance 9999", encoding="utf-8")
    (docs / "id_rsa").write_text("assurance", encoding="utf-8")
    (docs / "gros.txt").write_text("assurance " * 40, encoding="utf-8")
    assert index.is_secret(".env") and index.is_secret("Mots de passe.xlsx") and index.is_secret("mes_mdp.txt")
    assert not index.is_secret("facture garage.pdf") and not index.is_secret("codes postaux.txt")
    CONFIG["index"]["dossiers"] = [str(docs)]
    CONFIG["index"]["taille_max_mo"] = 0.0002                       # 209 octets : gros.txt n'est indexé que par son nom

    def texts(msgs):
        return {u: m.as_bytes() for u, m in msgs.items()}

    def letter(sender, subject, body, date="Mon, 14 Dec 2026 10:00:00 +0100"):
        m = EmailMessage()
        m["From"], m["Subject"], m["Date"] = sender, subject, date
        m.set_content(body)
        return m

    inbox = texts({3: letter("Claire Martin <claire@example.com>", "Sortie en mer", "On sort le bateau samedi ?"),
                   4: letter("Garage Dupont <garage@example.com>", "Votre facture", "Ci-joint. token: xyz987")})

    class Box:
        def select(self, *a, **k):
            return "OK", [b"2"]

        def response(self, name):
            return name, [b"77"]

        def uid(self, cmd, *args):
            if cmd == "search":
                return "OK", [" ".join(str(u) for u in inbox).encode()]
            u = int(args[0])
            return "OK", [(f"1 (UID {u} RFC822.SIZE {len(inbox[u])} BODY[] {{1}}".encode(), inbox[u]), b")"]

        def logout(self):
            pass

    real_imap = mail._imap
    mail._imap = Box
    os.environ["JARVIS_EMAIL_ADDRESS"], os.environ["JARVIS_EMAIL_PASSWORD"] = "moi@example.com", "x"
    try:
        for fts in (None, False):                                   # avec FTS5, puis la recherche simple de secours
            index.clear()
            index.FTS = fts
            assert "vide" in tools.execute("chercher_index", {"recherche": "facture"})
            assert index.due()
            out = index.run()
            assert out.startswith("4 fichiers suivis (4 lus ou relus), 2 e-mails"), out
            assert not index.due() and index.due(time.time() + index.INTERVAL + 1)
            hit = index.search("où est la facture du garage", "fichiers")
            assert hit[0]["ref"].endswith("Facture garage Dupont.txt") and "Vidange" in hit[0]["extrait"] or fts is False, hit
            assert hit[0]["titre"] == "Facture garage Dupont.txt"
            refs = [h["titre"] for h in index.search("quels documents parlent de l'assurance", "fichiers")]
            assert sorted(refs) == ["Lettre.docx", "notes.md"], refs      # ni le secret, ni .git, ni le trop gros
            assert [h["titre"] for h in index.search("gros")] == ["gros.txt"]
            m = index.search("retrouve le mail de Claire sur le bateau", "mails")
            assert m[0]["qui"].startswith("Claire Martin") and m[0]["titre"] == "Sortie en mer", m
            assert not index.search("tralala") and not index.search("xyz987")
            text = tools.execute("chercher_index", {"recherche": "bateau"})
            assert "[mail du 14/12/2026] De : Claire Martin" in text and "Lettre.docx" in text, text
            assert index.run().startswith("4 fichiers suivis (0 lus ou relus), 0 e-mails")
            assert "4 fichiers et 2 e-mails" in tools.execute("index_pc", {"action": "etat"})
        inbox.update(texts({9: letter("Port de Granville <port@example.com>", "Place au ponton", "Place B12.")}))
        (docs / "notes.md").unlink()
        (docs / "Lettre.docx").write_bytes(b"illisible")
        assert index.run().startswith("3 fichiers suivis (1 lus ou relus), 1 e-mails")
        assert index.search("ponton")[0]["genre"] == "mail" and not index.search("assurance", "fichiers")
        assert [h["titre"] for h in index.search("lettre")] == ["Lettre.docx"]     # illisible : gardé par son nom
        assert "coupée" in tools.execute("index_pc", {"action": "couper"})
        assert not index.due(time.time() + index.INTERVAL + 1) and CONFIG["index"]["actif"] is False
        tools.execute("index_pc", {"action": "activer"})
        assert CONFIG["index"]["actif"] is True
        assert "effacé" in tools.execute("index_pc", {"action": "vider"}) and not index._path().exists()
    finally:
        mail._imap = real_imap
        index.FTS = None
        os.environ.pop("JARVIS_EMAIL_ADDRESS", None)
        os.environ.pop("JARVIS_EMAIL_PASSWORD", None)
        (tmp / "data" / "reglages_voix.json").unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            index.clear()


def test_long_tasks():
    import json
    import time
    from jarvis.core import Channel
    from jarvis.tools import registry, souvenirs, travaux
    cfgmod.DATA = _coremod.DATA = tmp / "data"
    (tmp / "data" / "travaux.json").unlink(missing_ok=True)
    core, said, seen = make_core(), [], []

    class Chan(Channel):
        def notify(self, message): said.append(message)
        def confirm(self, question): return True
    core.default = Chan()
    folder = tmp / "bateau"
    folder.mkdir(exist_ok=True)
    (folder / "brouillon.txt").write_text("vieux", encoding="utf-8")
    replies = {3: ["Voilà, c'est en ordre.", "ÉTAPE ÉCHOUÉE : le tableau est introuvable",
                   "Tout y est.\nÉTAPE RÉUSSIE : dossier complet, trois pièces rangées."]}

    def brain(text):
        seen.append(text)
        n = int(re.search(r"étape (\d+) sur", text).group(1))
        if n == 1:
            tools.execute("ecrire_fichier", {"chemin": str(folder / "note.txt"), "contenu": "devis reçu"})
            assert "ne s'utilise pas" in tools.execute("lancer_mission", {"nom": "x", "description": "y"})
            return "J'ai écrit la note.\nÉtape réussie : note écrite dans le dossier du bateau"
        if n == 2:
            out = tools.execute("supprimer", {"chemin": str(folder / "brouillon.txt")})
            if out.startswith("Action annulée"):
                return "ACCORD NÉCESSAIRE : mettre brouillon.txt à la corbeille"
            return "ÉTAPE RÉUSSIE : brouillon supprimé"
        return replies[3].pop(0)
    core.brain.ask = brain
    # le plan : refusé s'il est vide ou trop long, enregistré sinon, numéros retirés
    assert travaux.verdict("bla\nÉTAPE RÉUSSIE : fait.") == ("reussie", "fait.")
    assert travaux.verdict("- étape échouée — rien")[0] == "echouee" and travaux.verdict("rien de clair")[0] == ""
    assert tools.execute("lancer_travail", {"nom": "x", "objectif": "y", "etapes": []}).startswith("ERREUR")
    assert "limite" in tools.execute("lancer_travail", {"nom": "x", "objectif": "y", "etapes": ["a"] * 13})
    out = tools.execute("lancer_travail", {"nom": "Dossier bateau", "objectif": "Préparer le dossier du bateau.",
                                           "etapes": ["1. Écrire la note du devis", "Étape 2 : supprimer le brouillon",
                                                      "Vérifier que le dossier est complet"]})
    assert "3 étapes" in out, out
    assert "existe déjà" in tools.execute("lancer_travail", {"nom": "dossier bateau", "objectif": "y", "etapes": ["a"]})
    saved = json.loads((tmp / "data" / "travaux.json").read_text(encoding="utf-8"))
    assert [e["texte"] for e in saved["travaux"][0]["etapes"]][:2] == ["Écrire la note du devis", "supprimer le brouillon"]
    # au calme seulement ; une étape à la fois, état écrit après chacune
    core.last = time.time()
    assert not travaux.due(core) and travaux.due(core, time.time() + 60)
    calm = lambda: setattr(core, 'last', 0) or travaux.due(core)
    assert calm()
    pending = len(souvenirs._pending())
    assert travaux.advance(core) == "Dossier bateau, étape 1 : reussie"
    assert (folder / "note.txt").exists() and registry.runtime.garde is None and core.channel is None
    assert len(souvenirs._pending()) == pending                 # une étape n'est pas une discussion à retenir
    assert "étape 1 sur 3" in seen[0] and "Restera ensuite" in seen[0] and "Déjà fait" not in seen[0]
    assert "en cours, 1 étapes sur 3 traitées ; prochaine : 2. supprimer" in tools.execute("travaux", {"action": "etat"})
    # l'irréversible attend son accord : rien n'est supprimé, la question est posée une fois
    assert travaux.advance(core).endswith("accord") and (folder / "brouillon.txt").exists()
    assert len(said) == 1 and "ton accord pour mettre brouillon.txt à la corbeille" in said[0]
    assert "Déjà fait :\n1. Écrire la note du devis — note écrite" in seen[1]
    assert not calm() and travaux.advance(core) == ""
    assert "attend son accord" in tools.execute("travaux", {"action": "reprendre"})
    assert "Accord noté" in tools.execute("travaux", {"action": "accord"})
    assert travaux.advance(core).endswith("reussie") and not (folder / "brouillon.txt").exists()
    assert "Il a donné son accord pour : mettre brouillon.txt" in seen[2]
    # arrêt du PC en pleine étape : repris à la même étape, avec la mise en garde
    data = travaux.load()
    data["travaux"][0]["en_route"] = True
    travaux.save(data)
    assert travaux.recover() == ["Je reprends le travail « Dossier bateau » à l'étape 3 sur 3."]
    # contrôle : pas de verdict = essai raté ; deux ratés = bloqué et annoncé ; puis reprise et compte rendu
    assert travaux.advance(core).endswith("sans verdict") and len(said) == 1
    assert "peut-être été commencée avant un arrêt" in seen[3] and "dernière étape" in seen[3]
    assert travaux.advance(core).endswith("echouee") and "bloqué à l'étape 3 sur 3" in said[1]
    assert "essai précédent" in seen[4] and "avant un arrêt" not in seen[4]
    assert not calm() and "blocage : le tableau est introuvable" in tools.execute("travaux", {"action": "etat"})
    assert "relancé à l'étape 3" in tools.execute("travaux", {"action": "reprendre", "nom": "bateau"})
    assert travaux.advance(core) == "Dossier bateau : terminé"
    assert "terminé, 3 étapes faites. dossier complet" in said[2] and len(said) == 3
    detail = tools.execute("travaux", {"action": "etat", "nom": "dossier bateau"})
    assert "terminé" in detail and "2. [faite] supprimer le brouillon — brouillon supprimé" in detail
    assert tools.execute("travaux", {"action": "pause"}) == "Aucun travail ouvert."
    # pause, étape passée, annulation, limite du jour, réglage coupé
    travaux.create("Tri", "Trier.", ["un", "deux"])
    travaux.create("Autre", "Autre chose.", ["seule"])
    assert "précise le travail (Tri, Autre)" in tools.execute("travaux", {"action": "pause"})
    assert "en pause" in tools.execute("travaux", {"action": "pause", "nom": "tri"})
    assert travaux._current(travaux.load())["nom"] == "Autre"
    assert "annulé" in tools.execute("travaux", {"action": "annuler", "nom": "Autre"}) and not calm()
    assert "Étape 1 passée" in tools.execute("travaux", {"action": "passer", "nom": "tri"}) and calm()
    data = travaux.load()
    data.update(jour=travaux._today(), etapes_jour=40)
    travaux.save(data)
    assert not calm() and travaux.advance(core) == "" and travaux.advance(core) == ""
    assert len(said) == 4 and "limite de 40 étapes" in said[3] and len(seen) == 6
    CONFIG["travaux"]["etapes_par_jour"] = 50
    assert calm()
    assert "coupés" in tools.execute("travaux", {"action": "couper"}) and not calm()
    assert CONFIG["travaux"]["actif"] is False
    assert "coupés" in tools.execute("lancer_travail", {"nom": "z", "objectif": "y", "etapes": ["a"]})
    tools.execute("travaux", {"action": "activer"})
    core.brain.ask = lambda text: (_ for _ in ()).throw(RuntimeError("panne"))
    assert travaux.advance(core).endswith("echouee") and registry.runtime.garde is None
    assert "panne" in travaux.load()["travaux"][-2]["motif"]
    CONFIG["travaux"]["etapes_par_jour"] = 40
    (tmp / "data" / "travaux.json").unlink(missing_ok=True)
    (tmp / "data" / "reglages_voix.json").unlink(missing_ok=True)


def test_gpu_listening_and_stopwatch():
    """V1 : Whisper sur la carte avec repli, faisceau court, fin de phrase par détecteur de voix, chronomètre."""
    import queue as _q
    import threading
    import time as _t
    import numpy as np
    from jarvis import chrono
    from jarvis.voice import FRAME, SR, EndDetector, Listener, beam_for, load_whisper, whisper_plan
    cfg = dict(CONFIG["voix"])
    assert cfg["whisper_device"] == "auto" and cfg["whisper_modele"] == "small"      # PC d'attente : comme avant
    assert whisper_plan(cfg, cards=0) == [("cpu", "small")]
    assert whisper_plan(cfg, cards=1) == [("cuda", "large-v3-turbo"), ("cpu", "small")]
    assert whisper_plan(dict(cfg, whisper_device="cpu"), cards=1) == [("cpu", "small")]
    assert whisper_plan(dict(cfg, whisper_device="cuda"), cards=0)[0][0] == "cuda"

    made = []

    class Model:
        def __init__(self, name, device, compute_type):
            made.append((name, device, compute_type))
            self.device = device

        def transcribe(self, audio, **kw):
            if self.device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found")
            return iter([]), None
    model, device, name = load_whisper(cfg, factory=Model, cards=1)       # bibliothèques CUDA absentes : repli
    assert (device, name) == ("cpu", "small") and made == [("large-v3-turbo", "cuda", "int8_float16"), ("small", "cpu", "int8")]
    Model.transcribe = lambda self, audio, **kw: (iter([]), None)
    assert load_whisper(cfg, factory=Model, cards=1)[1:] == ("cuda", "large-v3-turbo")

    assert beam_for(cfg, 2.0) == 5 and beam_for(dict(cfg, faisceau_court=1), 2.0) == 1 and beam_for(cfg, 12.0) == 5 and beam_for(dict(cfg, phrase_courte=0), 2.0) == 5

    # détecteur de voix (faux) : la parole s'arrête à 1,0 s dans une fenêtre qui en fait 1,6
    win = int(1.6 * SR)
    stop_at = {"fin": win - int(0.8 * SR)}
    det = EndDetector.create(cfg, detect=lambda audio: [(0, stop_at["fin"])])
    frames = [np.zeros(FRAME, "int16")] * 25
    assert det.tail == 0.55 and det.ended(frames)      # 0.39 : 0,7 → 0,55 s
    stop_at["fin"] = win - int(0.2 * SR)
    assert not det.ended(frames)
    assert not EndDetector(0.5, lambda a: []).ended(frames)                 # rien reconnu : on attend le silence
    broken = EndDetector(0.5, lambda a: 1 / 0)
    assert not broken.ended(frames) and broken.failed
    assert EndDetector.create(dict(cfg, fin_vad=0)) is None
    try:                                                                     # le vrai Silero, s'il est installé
        import faster_whisper  # noqa: F401
        real = EndDetector.create(cfg)
        assert real is not None and not real.ended([np.zeros(FRAME, "int16")] * 20)
    except ImportError:
        pass

    # enregistrement : 1 s de voix puis du silence ; le détecteur coupe vers 0,5 s, le repli à 1,3 s
    def listener(vad):
        l = object.__new__(Listener)
        l.np, l.cfg, l.q, l.noise, l._keep = np, cfg, _q.Queue(), 150.0, False
        l.cancel, l.vad, l.last = threading.Event(), vad, {}
        loud, calm = np.full(FRAME, 3000, "int16"), np.zeros(FRAME, "int16")
        for f in [loud] * 13 + [calm] * 40:
            l.q.put(f)
        l._flush = lambda: None
        return l
    l = listener(EndDetector(0.5, lambda a: [(0, len(a) - int(0.6 * SR))]))
    audio = l.record()
    assert l.last["fin_par"] == "détecteur" and 0.45 <= l.last["fin"] <= 0.7, l.last
    assert abs(l.last["parole"] - 1.04) < 0.2 and len(audio) < SR * 1.8
    l = listener(None)
    l.record()
    assert l.last["fin_par"] == "silence" and abs(l.last["fin"] - 1.28) < 0.1
    l = listener(EndDetector(0.5, lambda a: [(0, len(a) - int(0.6 * SR))]))
    l.record(silence=2.5)                                                    # dictée : pas de coupe rapide
    assert l.last["fin_par"] == "silence"

    # chronomètre : une ligne par demande, outils comptés une fois
    lines = []
    c = chrono.begin({"parole": 1.2, "fin": 0.52, "fin_par": "détecteur", "transcription": 0.31,
                      "modele": "large-v3-turbo, cuda"})
    tools.execute("lire_memoire", {})
    c.mesure("cerveau", 2.0)
    chrono.premier_son()
    _t.sleep(0.01)
    line = chrono.finish(write=lines.append)
    assert lines == [line] and chrono.current is None
    for part in ("parole 1.2 s", "fin de phrase 0.52 s (détecteur)", "transcription 0.31 s (large-v3-turbo, cuda)",
                 "cerveau ", "outils ", "(1)", "premiers mots à"):
        assert part in line, line
    assert chrono.finish(write=lines.append) == "" and len(lines) == 1


def test_direct_orders_without_brain():
    """V3 : phrases simples reconnues sur place ; au moindre doute, le cerveau comme avant."""
    import json
    import time as _t
    from jarvis import chrono, direct
    from jarvis.tools import registry
    now = _t.strptime("2026-12-16 09:05", "%Y-%m-%d %H:%M")
    apps = {"spotify": "Spotify"}
    m = lambda t: direct.match(t, CONFIG, shortcuts=apps, now=now)
    expect = {
        "Monte le volume.": ("volume", {"action": "monter"}),
        "Baisse un peu le son s'il te plaît": ("volume", {"action": "baisser"}),
        "Mets le volume à 30 %": ("volume", {"action": "niveau", "niveau": 30}),
        "volume à cinquante": ("volume", {"action": "niveau", "niveau": 50}),
        "Coupe le son": ("volume", {"action": "muet"}),
        "Mets la musique en pause": ("media", {"action": "pause"}),       # 0.45 : plus une bascule
        "Chanson suivante": ("media", {"action": "suivant"}),
        "Quelle heure est-il ?": ("", {}),
        "Jarvis, on est quel jour ?": ("", {}),
        "Tu peux me mettre un minuteur de 3 minutes ?": ("minuteur", {"secondes": 180, "message": "Le minuteur de 3 minutes est terminé."}),
        "Un minuteur d’une demi-heure": ("minuteur", {"secondes": 1800, "message": "Le minuteur de 30 minutes est terminé."}),
        "Minuteur de 1 h 30 pour le rôti": ("minuteur", {"secondes": 5400, "message": "Le minuteur de 1 heure et 30 minutes est terminé : le rôti."}),
        "Lance un minuteur de vingt-cinq minutes": ("minuteur", {"secondes": 1500, "message": "Le minuteur de 25 minutes est terminé."}),
        "Retiens que Paul préfère le thé.": ("memoriser", {"information": "Paul préfère le thé"}),
        "Ajoute du pain à ma liste": ("taches", {"action": "ajouter", "texte": "du pain"}),
        "Ouvre Chrome.": ("ouvrir_application", {"nom": "chrome"}),
        "Ouvre le bloc-notes": ("ouvrir_application", {"nom": "bloc-notes"}),
        "Lance Spotify s'il te plaît": ("ouvrir_application", {"nom": "Spotify"}),
    }
    for text, (tool, args) in expect.items():
        o = m(text)
        assert o is not None and (o.tool, o.args) == (tool, args), (text, o)
    assert m("Quelle heure est-il ?").reply == "Il est 9 h 05."
    assert m("On est quel jour ?").reply == "Nous sommes le mercredi 16 décembre."
    assert m("Quelle heure est-il à New York ?").reply == "À New York, il est 3 h 05."      # 0.45 : calculé sur place
    for doubt in ("Ouvre Chrome et cherche la météo", "Ouvre le fichier facture", "Monte le volume et ouvre Chrome",
                  "Quelle heure est-il à la gare ?", "Note que je dois appeler Marc", "Ouvre Photoshop",
                  "Mets le volume à 300", "Encore", "Minuteur de 5 minutes pour que je pense au four",
                  "Pourquoi le volume est si bas ?", "Monte le volume de la télé", ""):
        assert m(doubt) is None, doubt
    assert direct.number("quatre vingt dix") == 90 and direct.number("soixante et onze") == 71
    assert direct.seconds("4 minutes et demie") == 270 and direct.seconds("2 h 15") == 8100

    # dans le coeur : l'outil est appelé, pas le cerveau ; le cerveau est mis au courant ensuite
    core = make_core()
    calls, saved = [], {n: registry.TOOLS[n].func for n in ("volume", "ouvrir_application")}
    registry.TOOLS["volume"].func = lambda action, niveau=50: (calls.append((action, niveau)), f"Volume : {action}.")[1]
    registry.TOOLS["ouvrir_application"].func = lambda nom, arguments="": "ERREUR : application introuvable"
    try:
        c = chrono.begin({})
        assert core.ask("Monte le volume.") == "Volume monté." and calls == [("monter", 50)] and not core.brain.asked
        assert c.voie == "direct" and c.nb_outils == 1
        chrono.finish(write=lambda line: None)
        assert core.ask("Encore un peu") == "Volume monté." and len(calls) == 2      # répète le dernier ordre
        assert core.ask("Ouvre Chrome") == "réponse à " + core.brain.asked[-1]      # échec de l'outil : au cerveau
        first = core.brain.asked[-1]
        assert first.startswith("[Fait directement") and "« Monte le volume. » → Volume monté." in first
        assert first.endswith("\nOuvre Chrome") and not core.aside
        core.ask("Merci")
        assert core.brain.asked[-1] == "Merci"                                     # raconté une seule fois
        core.config["ordres_directs"] = False
        core.ask("Monte le volume")
        assert core.brain.asked[-1] == "Monte le volume" and len(calls) == 2
    finally:
        core.config["ordres_directs"] = True
        for n, f in saved.items():
            registry.TOOLS[n].func = f

    # procédure apprise sans paramètres : rejouée directement ; avec paramètres : au cerveau
    folder = cfgmod.DATA
    folder.mkdir(exist_ok=True)
    (folder / "savoir_faire.json").write_text(json.dumps([
        {"nom": "sauvegarde_photos", "description": "x", "etapes": [{"outil": "lire_memoire", "arguments": {}}]},
        {"nom": "ecrire_a", "description": "x", "parametres": {"qui": "nom"},
         "etapes": [{"outil": "lire_memoire", "arguments": {}}]}]), encoding="utf-8")
    try:
        o = m("Refais la sauvegarde photos")
        assert o and o.tool == "refaire" and o.args == {"nom": "sauvegarde_photos"}
        assert m("sauvegarde photos").tool == "refaire" and m("lance écrire à") is None
        assert core.ask("Refais la sauvegarde photos") == "C'est fait : sauvegarde photos."
    finally:
        (folder / "savoir_faire.json").unlink()


def test_streamed_answer_spoken_while_written():
    """V2 : la réponse part à la voix phrase par phrase pendant que Claude l'écrit."""
    import asyncio
    import threading
    import time as _t
    import claude_agent_sdk as sdk
    from jarvis.brain import ForfaitBrain
    from jarvis.voice import SentenceFeed, Speaker

    feed = SentenceFeed()
    for chunk in ("Il fait ", "beau à Saint-Malo. Le vent", " souffle à 20 nœuds.\n\n", "**Sources :** http://x.fr"):
        feed.feed(chunk)
    feed.close()
    assert feed.pieces == ["Il fait beau à Saint-Malo.", " Le vent souffle à 20 nœuds."] and list(feed) == feed.pieces
    feed = SentenceFeed()
    feed.feed("Oui. C'est fait, le fichier est rangé. Voici :\n```\nprint(1). ok\n```\nFin")
    assert feed.pieces[0] == "Oui. C'est fait, le fichier est rangé." and len(feed.pieces) == 2
    feed.close()
    assert feed.pieces[-1].endswith("Fin") and "```" in feed.pieces[1]

    # le haut-parleur dit chaque phrase dès qu'elle arrive ; entre deux, le micro est rouvert
    sp = Speaker({"tts": "edge"})
    events = []
    sp._clip = lambda text: (events.append("prépare " + text), (text, False))[1]
    sp._play = lambda path: events.append("dit " + path)
    feed, gaps = SentenceFeed(), []

    def writer():
        feed.feed("Je regarde la météo de demain.")
        feed.feed("\n")                                      # fin du bloc de texte (avant l'appel d'outil)
        _t.sleep(0.6)
        gaps.append(sp.speaking.is_set())                    # pendant que Claude travaille encore
        feed.feed(" Demain il fera beau toute la journée.")
        feed.close()
    threading.Thread(target=writer).start()
    started = []
    assert sp.say_stream(feed, on_start=lambda: started.append(1)) == 2
    assert [e for e in events if e.startswith("dit")] == ["dit Je regarde la météo de demain.",
                                                          "dit Demain il fera beau toute la journée."]
    assert started == [1] and gaps == [False] and not sp.speaking.is_set()

    # côté cerveau : les événements partiels de l'Agent SDK partent à la voix, la réponse finale reste entière
    class Client:
        async def query(self, text): pass

        async def receive_response(self):
            def ev(e, parent=None):
                return sdk.StreamEvent(uuid="u", session_id="s", event=e, parent_tool_use_id=parent)
            yield ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Bonjour JB. "}})
            yield ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "(agent)"}}, parent="t1")
            yield ev({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Il est midi."}})
            yield ev({"type": "content_block_stop"})
            yield sdk.AssistantMessage(content=[sdk.TextBlock(text="Bonjour JB. Il est midi.")], model="sonnet")
            yield sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                                    num_turns=1, session_id="s", result="Bonjour JB. Il est midi.")
    brain = object.__new__(ForfaitBrain)
    brain.sdk, brain.client, brain.session_id, brain.on_tool = sdk, Client(), None, lambda n, a: None
    brain._save_session = lambda: None
    got = []
    brain.on_text = got.append
    assert asyncio.run(brain._ask("heure ?")) == "Bonjour JB. Il est midi."
    assert got == ["Bonjour JB. ", "Il est midi.", "\n"]
    brain.on_text = None
    assert asyncio.run(brain._ask("heure ?")) == "Bonjour JB. Il est midi."
    assert "include_partial_messages" in {f for f in vars(make_brain_options())}

    # canal voix : rien n'est dit deux fois ; ce qui n'est pas passé par le flux est dit d'un bloc
    from jarvis.__main__ import VoiceChannel
    said = []
    sp = Speaker({"tts": "edge"})
    sp._clip = lambda text: (text, False)
    sp._play = lambda path: said.append(path)

    class Core:
        config = {"voix": {"flux": True}, "assistant": {"nom": "Jarvis"}}
        def emit(self, kind, text): pass
        def ask(self, text, channel=None, stream=None):
            if text == "flux":
                for chunk in ("Voici la première phrase. ", "Et voilà la seconde phrase.\n"):
                    stream(chunk)
                return "Voici la première phrase. Et voilà la seconde phrase."
            if text == "erreur":
                stream("Je commence à regarder. ")
                return "La limite d'utilisation de votre forfait Claude est atteinte pour le moment."
            return "Volume monté."
    vc = VoiceChannel(Core(), sp, None, lambda *a: None)
    vc.ask("flux")
    assert said == ["Voici la première phrase.", "Et voilà la seconde phrase."]
    del said[:]
    vc.ask("monte le volume")
    assert said == ["Volume monté."]
    del said[:]
    vc.ask("erreur")
    assert said[0] == "Je commence à regarder." and "limite" in said[-1]



def test_automatic_recall_before_each_request():
    """K1 : ce que Jarvis sait du sujet est retrouvé sur place et glissé devant la demande."""
    from jarvis.tools import extras, souvenirs
    saved = extras.MEMORY_FILE.read_text(encoding="utf-8") if extras.MEMORY_FILE.exists() else None
    summaries = cfgmod.DATA / "resumes"
    summaries.mkdir(parents=True, exist_ok=True)
    day = summaries / "2026-12-10.md"
    try:
        extras.add_fact("Le garagiste de JB s'appelle Martin, garage du Port à Granville.", "personne")
        extras.add_fact("JB préfère le thé vert le matin.", "preference")
        day.write_text("- Révision de la Clio prévue chez Martin le 20 décembre.\n", encoding="utf-8")
        found = souvenirs.recall("Appelle le garagiste Martin pour la révision")
        assert any("Martin, garage du Port" in ln for ln in found), found
        assert any("Révision de la Clio" in ln and "résumé du 2026-12-10" in ln for ln in found), found
        assert souvenirs.recall("Quel temps fera-t-il demain ?") == []
        assert souvenirs.recall("Mets un peu de musique") == []
        known = "- Le garagiste de JB s'appelle Martin, garage du Port à Granville."
        assert not any("garage du Port" in ln for ln in souvenirs.recall("garagiste Martin", known))
        core = make_core()
        core.ask("Prends rendez-vous chez le garagiste Martin")
        asked = core.brain.asked[-1]
        assert asked.startswith("[Rappel automatique") and "garage du Port" in asked
        assert asked.endswith("]\nPrends rendez-vous chez le garagiste Martin")
        core.ask("Raconte une blague")
        assert core.brain.asked[-1] == "Raconte une blague"
        core.config["rappel_automatique"] = False
        core.ask("Prends rendez-vous chez le garagiste Martin")
        assert core.brain.asked[-1] == "Prends rendez-vous chez le garagiste Martin"
    finally:
        core.config["rappel_automatique"] = True
        day.unlink()
        if saved is None:
            extras.MEMORY_FILE.unlink()
        else:
            extras.MEMORY_FILE.write_text(saved, encoding="utf-8")


def test_local_voice_piper_with_fallback():
    """V4 : voix locale Piper (hors ligne), avec repli sur Edge si elle manque."""
    import wave
    from jarvis import voice as v
    folder = tmp / "voix_locales"
    got = []

    class Resp:
        def __init__(self, url): self.url = url
        def raise_for_status(self): pass
        def iter_content(self, n): yield (b"x" * 2_000_000 if self.url.split("?")[0].endswith(".onnx") else b"{}")
    model, conf = v.download_piper("fr_FR-siwis-medium", folder, get=lambda url, **kw: (got.append(url), Resp(url))[1])
    assert model.stat().st_size == 2_000_000 and conf.read_bytes() == b"{}"
    assert got[1] == ("https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/"
                      "fr_FR-siwis-medium.onnx?download=true")
    v.download_piper("fr_FR-siwis-medium", folder, get=lambda *a, **k: 1 / 0)          # déjà là : rien à refaire

    class Voice:
        def synthesize_wav(self, text, wav, syn_config=None):
            got.append(syn_config.length_scale)
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(22050)
            wav.writeframes(b"\0\0" * 22050)
    try:
        import piper_tts  # noqa: F401
        out = str(tmp / "phrase.wav")
        v.piper_to_wav(Voice(), "Bonjour", out, "+25%")
        assert abs(got[-1] - 0.8) < 1e-6 and wave.open(out).getnframes() == 22050
    except ImportError:
        pass
    sp = v.Speaker({"tts": "piper", "tts_vitesse": "+0%"})
    sp._piper = types.SimpleNamespace()
    v.piper_to_wav, saved = (lambda voice, text, path, rate="+0%": open(path, "wb").write(b"R" * 600)), v.piper_to_wav
    try:
        path, temporary = sp._clip("Une phrase assez longue pour ne pas être gardée en cache, voilà.")
        assert path.endswith(".wav") and temporary and os.path.getsize(path) == 600
        os.remove(path)
        sp._edge_clip = lambda text: ("edge.mp3", False)
        v.piper_to_wav = lambda *a, **k: 1 / 0                                  # Piper en panne : Edge prend le relais
        assert sp._clip("Phrase de secours un peu longue, encore une fois, pour le test.") == ("edge.mp3", False)
        assert sp._engine() == "edge"
    finally:
        v.piper_to_wav = saved
    assert v.Speaker({"tts": "sapi"})._engine() == "sapi" and v.Speaker({})._engine() == "edge"
    assert "piper" in tools.execute("reglages", {"action": "changer", "reglage": "moteur_voix", "valeur": "locale"})
    tools.execute("reglages", {"action": "changer", "reglage": "moteur_voix", "valeur": "edge"})


def test_small_local_model_for_simple_requests():
    """V5 : en mode mixte, le simple reste local (rapide, gratuit) et le riche va droit à Claude."""
    import requests
    from jarvis.brain import MixteBrain, OllamaBrain, complex_request
    for simple in ("ouvre chrome", "quelle est la capitale du Pérou ?", "mets la lumière du salon à 40 %",
                   "combien font 12 fois 7 ?"):
        assert not complex_request(simple), simple
    for rich in ("cherche sur internet le prix du gazole", "résume mes mails de ce matin",
                 "ouvre Excel puis remplis le tableau", "pourquoi le ciel est bleu ?", "x " * 31):
        assert complex_request(rich), rich

    class Local:
        system = "s"
        def __init__(self): self.asked = []
        def ask(self, text): self.asked.append(text); return "fait en local"
        def reset(self): pass

    class Strong(FakeBrain):
        on_text = None
        def ask(self, text):
            self.streams = getattr(self, "streams", []) + [self.on_text]
            return super().ask(text)
    cfgmod.DATA = tmp / "data"
    local, strong = Local(), Strong()
    brain = MixteBrain(CONFIG, on_tool=lambda n, a: None, local=local, strong_factory=lambda: strong)
    brain.set_renfort(True)
    assert brain.ask("ouvre chrome") == "fait en local" and brain.last_route == "local"
    brain.on_text = feed = lambda chunk: None
    assert brain.ask("résume mes mails de ce matin").startswith("réponse à") and brain.last_route == "claude"
    assert local.asked == ["ouvre chrome"] and strong.streams == [feed] and strong.on_text is None
    brain.set_renfort(False)                                  # renfort coupé : tout reste local
    assert brain.ask("résume mes mails") == "fait en local"
    brain.set_renfort(True)

    # Ollama : modèle gardé chargé, sans réflexion cachée, fenêtre assez grande pour les outils
    sent = []

    class R:
        def raise_for_status(self): pass
        def json(self): return {"message": {"role": "assistant", "content": "Bonjour."}}
    saved = requests.post
    requests.post = lambda url, **kw: (sent.append(kw["json"]), R())[1]
    try:
        ob = OllamaBrain(CONFIG)
        assert ob.ask("salut") == "Bonjour."
    finally:
        requests.post = saved
    assert sent[0]["keep_alive"] == -1 and sent[0]["think"] is bool(CONFIG["cerveau"].get("ollama_reflexion")) and sent[0]["options"]["num_ctx"] == ob._window() >= 8192   # 21/12 : 16384 (résident : 8192)


def test_voice_cut_while_speaking():
    """0.30 : un mot de JB coupe Jarvis pendant qu'elle parle ou travaille ; son propre écho ne la coupe pas."""
    import threading
    import time as _t
    import numpy as np
    from jarvis import core as coremod
    from jarvis.voice import BargeIn, Listener, Speaker, follow_up, spot_cut

    # les mots : forts (toujours), faibles (en tête de phrase et plus fort que l'écho), ceux qu'elle dit elle-même
    assert spot_cut("Stop !") == "stop" and spot_cut("Arrête, arrête.") == "stop"
    assert spot_cut("Non non, t'embête pas avec ça") == "stop" and spot_cut("laisse tomber") == "stop"
    assert spot_cut("Tais-toi.") == "tais" and spot_cut("Jarvis ?") == "tais" and spot_cut("c'est bon merci") == "tais"
    assert spot_cut("il fera douze degrés demain matin") is None and spot_cut("") is None
    said = "Le bus s'arrête devant la mairie. Non, il ne passe pas le dimanche."
    assert spot_cut("le bus s'arrête devant la mairie", said) is None           # son écho
    assert spot_cut("non il ne passe pas le dimanche", said) is None
    assert spot_cut("s'arrête devant la mairie stop", said) == "stop"           # lui, par-dessus elle
    assert spot_cut("devant la mairie non pas ça", "devant la mairie") == "stop"    # faible, après l'écho seulement
    assert spot_cut("la mairie est fermée non", "devant la mairie") is None     # « non » au milieu : trop courant
    assert spot_cut("non pas ça", loud=False) is None and spot_cut("stop", loud=False) == "stop"
    assert spot_cut("stop", loud=False, strict=True) is None                    # réglage « fort »
    assert spot_cut("minute papillon", extra=["Minute papillon"]) == "stop"
    # la suite de sa phrase devient la demande ; un simple « tais-toi » n'en est pas une
    assert follow_up("douze degrés. Stop. Non, t'embête pas avec ça.") == ""
    assert follow_up("Stop, stop. C'est bon, merci.") == "" and follow_up("") == ""
    assert follow_up("demain matin. Non, mets plutôt la radio.") == "mets plutôt la radio."
    assert follow_up("Arrête. Ouvre Chrome") == "Ouvre Chrome"
    assert follow_up("Non, tu fais une mauvaise route, je voulais la météo de Caen") == "je voulais la météo de Caen"
    assert follow_up("il fera douze degrés demain", "Il fera douze degrés demain matin.") == ""     # que son écho
    assert follow_up("ouvre plutôt le courrier", "Il fera douze degrés.") == "ouvre plutôt le courrier"

    # le guetteur : transcrit les dernières secondes, une fois de temps en temps, et prévient au premier mot
    heard, cuts = ["il fera douze degrés"], []
    frame = lambda level: np.full(1280, level, dtype="int16")
    b = BargeIn({}, lambda audio: heard[0], lambda kind, text, frames: cuts.append((kind, text, len(frames))),
                said=lambda: "Il fera douze degrés demain.", threaded=False)
    for _ in range(20):
        b.feed(frame(900), 900.0, True, 100.0)          # elle parle seule : le micro capte son écho
    assert cuts == [] and not b.busy
    heard[0] = "douze degrés non pas ça"
    for _ in range(4):
        b.feed(frame(1000), 1000.0, True, 100.0)        # « non » pas plus fort que l'écho : ignoré
    assert cuts == []
    for _ in range(6):
        b.feed(frame(4000), 4000.0, True, 100.0)        # dit nettement plus fort : c'est lui
    assert cuts and cuts[0][0] == "stop" and cuts[0][2] <= 30
    # ce qui est transcrit repart de l'instant où le son est monté (sa voix à lui), pas de toute la fenêtre
    seg = b._segment(True, 100.0)
    assert 4 <= len(seg) < len(b.window) and int(seg[2][0]) == 4000 and int(seg[0][0]) == 1000
    del cuts[:]
    b.reset()
    heard[0] = "arrête"
    for _ in range(4):
        b.feed(frame(50), 50.0, False, 100.0)           # silence pendant qu'elle travaille : rien à transcrire
    assert cuts == [] and b.fresh == 0
    for _ in range(4):
        b.feed(frame(2000), 2000.0, False, 100.0)
    assert cuts[0][:2] == ("stop", "arrête")

    # le micro : pendant qu'elle parle, les trames vont au guetteur ; après la coupure, tout est gardé pour la suite
    sp = Speaker({"tts": "edge"})
    ear = object.__new__(Listener)
    ear.np, ear.speaker, ear.q, ear.noise, ear.on_level = np, sp, __import__("queue").Queue(), 100.0, None
    ear._loud = ear._keep = ear.watch = ear._recording = False
    ear.cut, got = None, []
    ear.on_cut = lambda kind, text: got.append(kind)
    ear.barge = BargeIn({}, lambda audio: "stop", ear._cut, said=sp.said, threaded=False)
    block = np.full((1280, 1), 3000, dtype="int16")
    ear._callback(block, 1280, None, None)
    assert ear.q.qsize() == 1                           # au repos : file normale
    ear._flush()
    sp.speaking.set()
    for _ in range(4):
        ear._callback(block, 1280, None, None)
    assert got == ["stop"] and sp.stop.is_set() and ear.cut["kind"] == "stop" and ear.q.qsize() == 4
    ear._callback(block, 1280, None, None)              # elle n'a pas encore fini de se taire : gardé quand même
    assert ear.q.qsize() == 5
    cut = ear.take_cut()
    assert cut["text"] == "stop" and ear._keep and ear.cut is None
    sp.speaking.clear()
    sp.stop.clear()
    ear.watch = True                                    # elle travaille en silence : « stop » est guetté aussi
    ear._flush()
    for _ in range(4):
        ear._callback(block, 1280, None, None)
    assert got == ["stop", "stop"]
    ear.take_cut()
    ear._recording = True                               # question oui / non en cours : le micro reste à elle
    ear._flush()
    ear._callback(block, 1280, None, None)
    assert ear.q.qsize() == 1 and ear.cut is None
    ear.cut = {"kind": "tais", "text": "chut", "said": "", "t": _t.monotonic() - 5}
    sp.speaking.set()                                   # coupure jamais reprise, elle reparle : le guet reprend
    ear._recording = False
    ear._callback(block, 1280, None, None)
    assert ear.cut is None

    # le cœur : une demande arrêtée n'est ni dite ni retenue ; le cerveau apprend qu'il a été coupé
    core = make_core()
    asked = []

    class Slow:
        system = ""
        on_text = None
        def ask(self, text):
            asked.append(text)
            core.cancel()
            return "Claude a renvoyé une erreur : interrupted"
        def cancel(self): asked.append("cancel")
        def reload_tools(self): pass
    core.brain = Slow()
    assert core.ask("une question longue à souhait pour le cerveau") == coremod.INTERROMPU and "cancel" in asked
    core.brain.ask = lambda text: (asked.append(text), "D'accord.")[1]
    core.coupee = True
    assert core.ask("mets plutôt la radio du matin sur le salon") == "D'accord."
    assert "couper la parole" in asked[-1] and not core.coupee and not core.interrupted

    # Ollama : « stop » empêche l'étape suivante
    import requests
    from jarvis.brain import OllamaBrain
    ob = OllamaBrain(CONFIG)

    class R:
        def raise_for_status(self): pass
        def json(self):
            ob.cancel()
            return {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "outil_inconnu_pour_le_test", "arguments": {}}}]}}
    saved = requests.post
    requests.post = lambda url, **kw: R()
    try:
        assert ob.ask("fais une longue manipulation") == "(interrompu)"
    finally:
        requests.post = saved


def test_voice_channel_cut_and_short_answers():
    """0.30 : coupée, elle ne dit plus rien ; par défaut trois phrases au plus, « la suite » dit le reste."""
    import threading
    import time as _t
    from jarvis.__main__ import LONG, SUITE, VoiceChannel
    from jarvis.core import plain
    from jarvis.voice import Speaker
    said = []
    sp = Speaker({"tts": "edge"})
    sp._clip = lambda text: (text, False)

    class Ear:
        cut = barge = None
        watch = False
    ear = Ear()

    def play(path):
        said.append(path)
        if path.startswith("Coupe-moi"):                # il dit « stop » pendant cette phrase
            ear.cut = {"kind": "stop", "text": "stop", "said": path, "t": _t.monotonic()}
            sp.stop.set()
            core.interrupted = True
    sp._play = play
    five = ["Phrase numéro un ici. ", "Phrase numéro deux ici. ", "Phrase numéro trois ici. ",
            "Phrase numéro quatre ici. ", "Phrase numéro cinq ici.\n"]

    class Core:
        config = {"voix": {"flux": True, "phrases_max": 3}, "assistant": {"nom": "Jarvis", "reponses": "bref"}}
        interrupted = False
        watching = []
        def emit(self, kind, text): pass
        def ask(self, text, channel=None, stream=None):
            self.watching.append(ear.watch)
            if text == "coupe":
                for chunk in ("Coupe-moi maintenant si tu veux. ", "Cette phrase ne doit pas sortir. "):
                    stream(chunk)
                    _t.sleep(0.15)
                return "(interrompu)"
            if "bloc" in text:
                return "".join(five).strip()
            for chunk in five:
                stream(chunk)
            return "".join(five).strip()
    core = Core()
    vc = VoiceChannel(core, sp, ear, lambda *a: None)
    vc.ask("coupe")
    assert said == ["Coupe-moi maintenant si tu veux."] and ear.cut is not None and not vc.busy
    assert core.watching == [True] and ear.watch is False
    del said[:]
    core.interrupted = False
    vc.ask("cinq phrases")                               # en flux : trois dites, le reste gardé
    assert said == ["Phrase numéro un ici.", "Phrase numéro deux ici.", "Phrase numéro trois ici."]
    assert vc.rest == "Phrase numéro quatre ici. Phrase numéro cinq ici." and ear.cut is None
    del said[:]
    vc.ask("d'un bloc")                                  # d'un bloc (ordre direct, cerveau local) : pareil
    assert len(said) == 3 and vc.rest.startswith("Phrase numéro quatre")
    del said[:]
    vc.ask("explique-moi cinq phrases")                  # il demande du détail : tout est dit
    assert len(said) == 5 and vc.rest == ""
    core.config["voix"]["phrases_max"] = 0
    del said[:]
    vc.ask("cinq phrases")
    assert len(said) == 5
    assert SUITE.match(plain("La suite.")) and SUITE.match("continue") and not SUITE.match("continue la recherche")
    assert LONG.search(plain("Détaille-moi ça")) and LONG.search("raconte la suite") and not LONG.search("quelle heure est-il")


def test_request_never_runs_forever():
    """0.30 : une demande est bornée dans le temps, ne répète pas trois fois le même appel, dit ce qui a raté."""
    import asyncio
    import time as _t
    from jarvis import core as coremod
    from jarvis.brain import ForfaitBrain, system_prompt
    from jarvis.config import DEFAULTS
    # réglages par défaut prudents : rien ne se lance seul en arrière-plan
    assert DEFAULTS["travaux"]["actif"] is False and DEFAULTS["competences_automatiques"] is False
    assert DEFAULTS["cerveau"]["delai_max"] == 90 and DEFAULTS["cerveau"]["effort"] == "medium"
    quiet = {**CONFIG, "travaux": {"actif": False}}
    assert "lancer_travail" not in system_prompt(quiet) and "lancer_travail" in system_prompt(CONFIG)
    assert "Ne tourne jamais en rond" in system_prompt(quiet) and "Ce que tu sais déjà sur lui" in system_prompt(quiet)

    core = make_core()
    seen = []

    class Stuck:
        system = ""
        on_text = None
        stopped = False
        def ask(self, text):
            t0 = _t.time()
            while not self.stopped and _t.time() - t0 < 5:
                _t.sleep(0.02)
            return "Claude a renvoyé une erreur : interrupted"
        def cancel(self): self.stopped = True; seen.append("cancel")
        def reload_tools(self): pass
    core.brain = Stuck()
    core.config = {**CONFIG, "cerveau": {**CONFIG["cerveau"], "delai_max": 0.2}}
    t0 = _t.time()
    assert core.ask("cherche partout un fichier introuvable sur ce disque") == coremod.TROP_LONG
    assert _t.time() - t0 < 2 and seen == ["cancel"] and not core.interrupted
    core.brain.stopped = False
    core.brain.ask = lambda text: "Chrome est ouvert."
    assert core.ask("ouvre le navigateur habituel de la maison") == "Chrome est ouvert." and not core.late

    # le même appel trois fois dans une demande est refusé ; un outil en erreur n'est jamais annoncé « fait »
    import claude_agent_sdk as sdk
    b = object.__new__(ForfaitBrain)
    b.sdk, b.asyncio, b.config, b.on_tool = sdk, asyncio, CONFIG, lambda n, a: None
    b._calls, b._failed = {}, ""
    handler = next(t for t in b._sdk_tools() if t.name == "lire_fichier").handler
    out = [asyncio.run(handler({"chemin": "Z:/nexiste/pas.txt"})) for _ in range(3)]
    assert "même appel" in out[2]["content"][0]["text"] and out[2]["is_error"]
    assert "même appel" not in out[1]["content"][0]["text"]
    assert b._failed.startswith("ERREUR")


def test_open_application_fast_honest_and_tolerant():
    """0.31 : nom écorché reconnu, recherche bornée sur le disque, et « vérifié » seulement si c'est vrai."""
    import tempfile
    import time as _t
    from pathlib import Path
    from jarvis import direct
    from jarvis.tools import system
    assert system.squash("Une app build") == "appbuild" and system.squash("le Bloc-notes") == "blocnotes"
    cat = {system.squash(n): (n, "chemin", f"C:/x/{n}.lnk") for n in
           ("NapBuild", "Google Chrome", "Spotify", "Bloc-notes", "Visual Studio Code", "Steam", "App Installer")}
    for said, want in {"NapBuild": "NapBuild", "une app build": "NapBuild", "nappe build": "NapBuild",
                       "Nap Bild": "NapBuild", "chrome": "Google Chrome", "spotifi": "Spotify",
                       "le bloc note": "Bloc-notes", "visual studio": "Visual Studio Code"}.items():
        hit, score = system.match_app(said, cat)
        assert hit and cat[hit][0] == want, (said, hit, score)
    for said in ("la météo", "photoshop", "word", "un"):
        assert system.match_app(said, cat)[0] is None, said

    # ordre direct : le nom écorché part sans IA, et elle dit le nom compris
    apps = {direct.key(n): n for n, _, _ in cat.values()}
    order = direct.match("Lance une app build", CONFIG, shortcuts=apps)
    assert order and order.args == {"nom": "NapBuild"} and order.reply == "J'ouvre NapBuild."
    assert direct.match("Lance la recherche de mes factures", CONFIG, shortcuts=apps) is None

    # recherche de dernier recours : un dossier au bon nom, son programme, en temps borné
    root = Path(tempfile.mkdtemp(prefix="jarvis_apps_"))
    (root / "Projets" / "NapBuild" / "bin").mkdir(parents=True)
    (root / "Projets" / "NapBuild" / "NapBuild.exe").write_text("x")
    (root / "Projets" / "NapBuild" / "uninstall.exe").write_text("x")
    (root / "Projets" / "node_modules" / "napbuild").mkdir(parents=True)
    (root / "Projets" / "node_modules" / "napbuild" / "napbuild.exe").write_text("x")
    (root / "Autre").mkdir()
    (root / "Autre" / "Lancer.bat").write_text("x")
    t0 = _t.time()
    found = system._hunt("une app build", roots=[root])
    assert found == str(root / "Projets" / "NapBuild" / "NapBuild.exe") and _t.time() - t0 < 2
    assert system._hunt("photoshop", roots=[root]) is None

    # appris : retrouvé tout de suite la fois suivante
    system.LEARNED = root / "applications.json"
    saved_catalog = dict(system._catalog)
    try:
        system._catalog.update(t=_t.time(), apps={}, busy=False)
        system._learn("NapBuild", found)
        assert system._learned() == {"NapBuild": found} and system.match_app("nap build", system.app_catalog())[0] == "napbuild"
    finally:
        system.LEARNED = None
        system._catalog.update(saved_catalog)

    # vérification : seuls une fenêtre ou un programme de CE logiciel comptent
    def run(after_w, after_p, before_w=None, before_p=None):
        shots = [(before_w or {1: "Jarvis", 2: "YouTube - Chrome"}, before_p or {10: "chrome.exe"})]
        def snap():
            return shots.pop(0) if shots else (after_w, after_p)
        return system._verified_launch("napbuild", wait=0.3, snapshot=snap,
                                       opener=lambda n, a: ("Lancé : NapBuild", "NapBuild", "C:/x/NapBuild.lnk"))
    ok = run({1: "Jarvis", 2: "YouTube - Chrome", 3: "NapBuild - Nouveau projet"}, {10: "chrome.exe", 11: "napbuild.exe"})
    assert "Vérifié : fenêtre « NapBuild" in ok
    # un onglet qui change de titre et un programme sans rapport qui démarre : ce n'est pas une preuve
    bad = run({1: "Jarvis", 2: "Autre vidéo - Chrome"}, {10: "chrome.exe", 12: "searchhost.exe"})
    assert bad.startswith("ERREUR") and "rien n'est apparu" in bad
    already = run({1: "Jarvis", 5: "NapBuild"}, {10: "chrome.exe"}, before_w={1: "Jarvis", 5: "NapBuild"})
    assert "déjà ouvert" in already
    missing = system._verified_launch("zzz", wait=0.1, snapshot=lambda: ({}, {}),
                                      opener=lambda n, a: ("ERREUR : aucun logiciel", "", ""))
    assert missing.startswith("ERREUR : aucun logiciel")


def make_brain_options():
    from jarvis.brain import ForfaitBrain
    import claude_agent_sdk as sdk
    b = object.__new__(ForfaitBrain)
    import asyncio
    b.sdk, b.asyncio, b.config, b.system, b.on_tool = sdk, asyncio, CONFIG, "x", lambda n, a: None
    o = b._build_options()
    assert o.include_partial_messages is True
    return o


class sans_ollama:
    """Ni le vrai Ollama du PC ni son programme : « installation sans Ollama », sur le PC de JB aussi."""
    def __enter__(self):
        from jarvis import local
        self.fake, self.prog = FakeOllama(up=False).__enter__(), local.program
        local.program = lambda: None
        return self
    def __exit__(self, *exc):
        from jarvis import local
        local.program = self.prog
        return self.fake.__exit__(*exc)


class FakeOllama:
    """Faux service Ollama : remplace requests.get / requests.post le temps d'un test."""
    def __init__(self, models=(), up=True):
        self.models, self.up, self.loaded, self.posts = list(models), up, [], []

    class R:
        def __init__(self, data, code=200): self.data, self.status_code, self.text = data, code, str(data)
        def raise_for_status(self): pass
        def json(self): return self.data

    def get(self, url, **kw):
        import requests
        if not self.up:
            raise requests.ConnectionError("refus")
        if url.endswith("/api/version"):
            return self.R({"version": "0.40.23"})
        if url.endswith("/api/tags"):
            return self.R({"models": [{"name": m} for m in self.models]})
        if url.endswith("/api/ps"):
            return self.R({"models": [{"name": m, "size": 10, "size_vram": 10} for m in self.loaded]})
        raise AssertionError(url)

    def post(self, url, **kw):
        import requests
        if not self.up:
            raise requests.ConnectionError("refus")
        body = kw["json"]
        self.posts.append((url.rsplit("/", 1)[-1], body))
        if url.endswith("/api/generate"):
            if body.get("keep_alive") == 0:
                self.loaded = [m for m in self.loaded if m != body["model"]]
            return self.R({})
        if body["model"] not in self.models:
            return self.R({"error": f"model '{body['model']}' not found"}, 404)
        self.loaded.append(body["model"])
        return self.R({"message": {"role": "assistant", "content": f"réponse de {body['model']}"}})

    def __enter__(self):
        import requests
        self.saved = (requests.get, requests.post)
        requests.get, requests.post = self.get, self.post
        return self

    def __exit__(self, *a):
        import requests
        requests.get, requests.post = self.saved


def test_local_first_0_32():
    """0.32 : local d'office sur une installation neuve, forfait gardé sur une installation en service,
    profils de modèles, un seul modèle chargé, vérification d'Ollama, jamais Claude sans accord."""
    import json
    import shutil
    from jarvis import direct, local
    from jarvis.brain import MixteBrain, make_brain
    from jarvis.tools import pc as _pc
    data = cfgmod.DATA
    saved_files = {n: (data / n).read_text(encoding="utf-8") for n in ("cerveau_auto.json", "reglages_voix.json")
                   if (data / n).exists()}
    try:
        # --- qui réfléchit : neuf = local ; déjà en service = forfait, sans rien imposer
        for n in ("cerveau_auto.json", "reglages_voix.json"):
            (data / n).unlink(missing_ok=True)
        fresh = tmp / "neuf"
        fresh.mkdir(exist_ok=True)
        cfgmod.DATA = fresh
        c = cfgmod.load_config()
        assert c["cerveau"]["fournisseur"] == "ollama" and c["cerveau"]["renfort_claude"] is False
        assert c["cerveau"]["fournisseur_choisi"] is False
        used = tmp / "en_service"
        (used / "journal").mkdir(parents=True, exist_ok=True)
        cfgmod.DATA = used
        with sans_ollama():                                  # le vrai Ollama du PC ne compte pas ici
            assert cfgmod.load_config()["cerveau"]["fournisseur"] == "forfait"
            shutil.rmtree(used / "journal")                  # le choix est gardé, même si les traces disparaissent
            assert cfgmod.load_config()["cerveau"]["fournisseur"] == "forfait"
        cfgmod.save_setting("cerveau", "fournisseur", "ollama")     # « passe en mode local » : son choix prime
        c = cfgmod.load_config()
        assert c["cerveau"]["fournisseur"] == "ollama" and c["cerveau"]["fournisseur_choisi"] is True
        # --- profils : quatre d'origine, modèle changé dans la config sans toucher au code, ancien réglage repris
        cfgmod.DATA = fresh
        c = cfgmod.load_config()
        assert list(c["cerveau"]["profils"]) == ["generaliste", "abliterated", "developpement", "rapide", "gros"]
        assert cfgmod.profile(c)["nom"] == "generaliste" and cfgmod.profile(c)["contexte"] == 16384
        old = cfgmod.resolve(cfgmod._merge(cfgmod.DEFAULTS, {"cerveau": {"ollama_modele": "mistral:7b"}}),
                             {"cerveau": {"ollama_modele": "mistral:7b"}})
        assert cfgmod.profile(old)["modele"] == "mistral:7b"
        own = cfgmod.resolve(cfgmod._merge(cfgmod.DEFAULTS, {"cerveau": {"profil": "juriste", "profils": {
            "juriste": {"modele": "droit:8b", "contexte": 32768, "alias": ["droit"]}, "rapide": "petit:1b"}}}))
        assert cfgmod.profile(own) == {"nom": "juriste", "modele": "droit:8b", "contexte": 32768, "reflexion": False,
                                       "pour": "", "alias": ["droit"], "delai_max": 0.0}
        assert cfgmod.profile(own, "rapide")["modele"] == "petit:1b" and _pc.find_profile(own, "le droit") == "juriste"
        assert _pc.find_profile(c, "sans filtre") == "abliterated" and _pc.find_profile(c, "mode code") == "developpement"
        assert _pc.find_profile(c, "dévelop") == "developpement" and _pc.find_profile(c, "sombre") is None
        assert local.same("qwen3", "qwen3:latest") and not local.same("qwen3:4b", "qwen3:14b")
        # --- vérification d'Ollama : absent, arrêté, modèle manquant, prêt
        gen, dev = cfgmod.profile(c)["modele"], cfgmod.profile(c, "developpement")["modele"]
        saved_prog = local.program
        local.program = lambda: None
        try:
            with FakeOllama(up=False):
                st = local.check(c)
                assert st["etat"] == "absent" and "Installer-local.bat" in st["message"]
                local.program = lambda: "/x/ollama"
                saved_start, local.start = local.start, lambda cfg, wait=20.0: False
                st = local.check(c)
                local.start = saved_start
                assert st["etat"] == "arrete" and "menu Démarrer" in st["message"]
            with FakeOllama(models=[dev]):
                st = local.check(c)
                assert st["etat"] == "sans_modele" and gen in st["message"] and "profil developpement" in st["message"]
            with FakeOllama(models=[gen, dev]) as fake:
                assert local.check(c)["ok"]
                # --- cerveau local : profil changé à chaud, l'ancien modèle quitte la carte
                c["cerveau"]["profils"]["rapide"]["modele"] = "qwen3.5:4b-q4_K_M"      # 0.45 : ce profil aussi reprend un modèle installé
                seen = []
                brain = make_brain(c, on_tool=lambda n, a: seen.append(n))
                assert type(brain).__name__ == "OllamaBrain" and brain.model == gen
                core = make_core()
                core.config = tools.runtime.config = c
                core.brain = brain
                assert brain.ask("bonjour") == f"réponse de {gen}" and fake.loaded == [gen]
                assert fake.posts[-1][1]["options"]["num_ctx"] == 16384 and fake.posts[-1][1]["think"] is bool(c["cerveau"].get("ollama_reflexion"))
                out = tools.execute("profil_modele", {"action": "lister"})
                assert "generaliste (actif)" in out and "abliterated" in out and "PAS téléchargé" in out
                order = direct.match("passe en mode développement", c)
                assert order and order.tool == "profil_modele" and order.args["profil"] == "developpement"
                assert direct.match("mets le mode sombre", c) is None
                assert direct.run(order, tools.execute) == "Profil developpement."
                assert brain.model == dev and fake.loaded == []          # un seul gros modèle à la fois
                assert brain.ask("écris une fonction") == f"réponse de {dev}" and len(brain.messages) == 5
                assert json.loads((fresh / "reglages_voix.json").read_text(encoding="utf-8"))["cerveau"]["profil"] == "developpement"
                assert cfgmod.load_config()["cerveau"]["profil"] == "developpement"     # gardé au prochain lancement
                out = tools.execute("profil_modele", {"action": "changer", "profil": "rapide"})
                assert out.startswith("ERREUR") and "pas téléchargé" in out and brain.model == dev
                # --- en local, rien ne part chez Claude : ni mission de fond, ni changement de mode non demandé
                assert tools.execute("lancer_mission", {"nom": "x", "description": "y"}).startswith("ERREUR")
                tools.runtime.phrase = "range mon bureau"
                assert tools.execute("reglages", {"action": "changer", "reglage": "cerveau", "valeur": "forfait"}).startswith("ERREUR")
                assert "tout local" in tools.execute("renfort_claude", {"actif": True})
                fake.models.remove(dev)                                   # modèle retiré d'Ollama : message clair
                assert "n'est pas téléchargé" in brain.ask("encore") and len(brain.messages) == 5
            with FakeOllama(up=False):
                assert "Ollama ne répond pas" in brain.ask("allô") and len(brain.messages) == 5
                # passer en local quand rien n'est prêt : refusé, l'installation en service n'est pas cassée
                tools.runtime.phrase = "passe en mode local"
                out = tools.execute("reglages", {"action": "changer", "reglage": "cerveau", "valeur": "local"})
                assert out.startswith("ERREUR") and "je ne change rien" in out
        finally:
            local.program = saved_prog
        # --- au lancement : la proposition du local est faite une fois à l'installation restée sur le forfait
        from jarvis.__main__ import LOCAL_OFFER, local_notes
        cfgmod.DATA = tmp / "propose"
        cfgmod.DATA.mkdir(exist_ok=True)
        import jarvis.config as _c
        forfait = {"cerveau": {"fournisseur": "forfait"}}
        assert local_notes(forfait) == [LOCAL_OFFER] and local_notes(forfait) == []
    finally:
        cfgmod.DATA = data
        tools.runtime.config = CONFIG
        for n, text in saved_files.items():
            (data / n).write_text(text, encoding="utf-8")
        (data / "cerveau_auto.json").unlink(missing_ok=True)


class FakeHermes:
    """Fausse passerelle Hermes : /health, POST /v1/runs, flux d'événements, arrêt, accord."""
    def __init__(self, script=None, key="cle-locale-de-test-0123"):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        fake = self
        self.key, self.runs, self.approvals, self.stopped = key, [], [], threading.Event()
        self.approved = threading.Event()
        self.clarified = []
        self.script = script or (lambda fake, body: [
            {"event": "message.delta", "delta": "Je "}, {"event": "tool.started", "tool": "terminal", "preview": "dir"},
            {"event": "tool.completed", "tool": "terminal", "error": False},
            {"event": "run.completed", "output": "C'est prêt dans Documents.",
             "runtime": {"provider": "custom", "model": "qwen-64k"}}])

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"
            def log_message(self, *a): pass
            def _json(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            def _auth(self):
                return self.headers.get("Authorization") == f"Bearer {fake.key}"
            def do_GET(self):
                if self.path == "/health":
                    return self._json(200, {"status": "ok"})
                if not self._auth():
                    return self._json(401, {"error": {"message": "clé"}})
                if self.path.endswith("/events"):
                    self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                    self.wfile.write(b": open\n\n"); self.wfile.flush()
                    for seq, ev in enumerate(fake.script(fake, fake.runs[-1])):
                        if callable(ev):
                            ev = ev()
                        if ev is None:
                            continue
                        ev = {"run_id": "run_1", "seq": seq, **ev}
                        self.wfile.write(f"id: {seq}\ndata: {json.dumps(ev)}\n\n".encode()); self.wfile.flush()
                    self.wfile.write(b": stream closed\n\n")
                    return
                self._json(200, {"run_id": "run_1", "status": "running"})
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not self._auth():
                    return self._json(401, {"error": {"message": "clé"}})
                if self.path == "/v1/runs":
                    fake.runs.append(body)
                    return self._json(202, {"run_id": "run_1", "status": "started"})
                if self.path.endswith("/approval"):
                    fake.approvals.append(body); fake.approved.set()
                    return self._json(200, {"resolved": 1})
                if self.path.endswith("/clarify"):
                    fake.clarified.append(body)
                    return self._json(200, {"resolved": 1})
                if self.path.endswith("/stop"):
                    fake.stopped.set()
                    return self._json(200, {"status": "stopping"})
                self._json(404, {})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown(); self.server.server_close()


def test_hermes_bridge_0_33():
    """0.33 : pont Hermes (runs, flux, arrêt, accord), routage direct → cerveau → Hermes, rien en ligne sans oui,
    serveur MCP de Jarvis (clé, outils offerts, accord pour un outil délicat), configuration écrite par l'installateur."""
    import importlib.util
    import threading
    import time as _t
    import requests
    import yaml
    from jarvis import hermes, mcp_serveur
    from jarvis.tools import registry
    saved_env = {k: os.environ.get(k) for k in ("HERMES_HOME", "JARVIS_HERMES_CLE")}
    saved_prog = hermes.program
    home = tmp / "hermes_home"
    home.mkdir(exist_ok=True)
    os.environ["HERMES_HOME"] = str(home)
    os.environ.pop("JARVIS_HERMES_CLE", None)
    fake = FakeHermes()
    cfg = {**CONFIG, "hermes": {**CONFIG["hermes"], "url": fake.url, "demarrage": False, "mcp_port": 0},
           "projets": {**CONFIG["projets"], "actif": False}}       # ici le pont seul ; les projets : test 0.36
    try:
        # --- routage : seul le complexe part chez Hermes ; « demande à Hermes » force ; réglages respectés
        assert hermes.route("crée-moi une application de gestion de stock", cfg)
        assert hermes.route("fais une recherche approfondie sur les pompes à chaleur", cfg)
        assert hermes.route("demande à Hermes de ranger mes photos", cfg) == "ranger mes photos"
        for simple in ("monte le volume", "explique-moi la relativité", "crée un dossier Projets", "ouvre Android Studio",
                       "retrouve ma facture de novembre", "écris un mail à Paul", "programme un minuteur"):
            assert hermes.route(simple, cfg) is None, simple
        assert hermes.route("crée-moi une application", {**cfg, "hermes": {**cfg["hermes"], "aiguillage": False}}) is None
        assert hermes.route("demande à Hermes de ranger", {**cfg, "hermes": {**cfg["hermes"], "actif": False}}) is None
        # --- configuration de Hermes lue : local ou en ligne
        local_cfg = {"model": {"default": "qwen-64k", "provider": "custom", "base_url": "http://localhost:11434/v1"}}
        assert hermes.model_route(local_cfg)["local"] and hermes.model_route(local_cfg)["modele"] == "qwen-64k"
        assert not hermes.model_route({"model": {"default": "x", "provider": "openrouter"}})["local"]
        assert not hermes.model_route({**local_cfg, "fallback_providers": [{"provider": "anthropic"}]})["local"]
        assert not hermes.model_route({**local_cfg, "auxiliary": {"vision": {"provider": "openrouter"}}})["local"]
        assert hermes.model_route({**local_cfg, "auxiliary": {"vision": {"provider": "auto"}}})["local"]
        assert not hermes.model_route({"model": {"provider": "custom", "base_url": "https://api.exemple.com/v1"}})["local"]
        # --- état : absent, sans clé, prêt
        hermes.program = lambda: None
        hermes._absent = 0.0
        assert hermes.check({**cfg, "hermes": {**cfg["hermes"], "url": "http://127.0.0.1:9"}})["etat"] == "absent"
        hermes._absent = 0.0
        assert hermes.check(cfg)["etat"] == "sans_cle"
        (home / ".env").write_text(f"API_SERVER_ENABLED=true\nAPI_SERVER_KEY={fake.key}\n", encoding="utf-8")
        (home / "config.yaml").write_text(yaml.safe_dump(local_cfg), encoding="utf-8")
        state = hermes.check(cfg)
        assert state["ok"] and state["local"] and state["modele"] == "qwen-64k", state
        # --- un travail suivi jusqu'au bout
        seen = []
        res = hermes.run(cfg, "fais le travail", on_event=lambda e: seen.append(e["event"]), session="s1",
                         instructions="consigne")
        assert res["ok"] and res["texte"] == "C'est prêt dans Documents." and res["outils"] == ["terminal"], res
        assert res["modele"] == "custom / qwen-64k" and seen[-1] == "run.completed"
        assert fake.runs[-1] == {"input": "fais le travail", "session_id": "s1", "instructions": "consigne"}
        # --- accord demandé : la question est posée, la réponse part avec l'identité exacte de la demande
        def with_approval(f, body):
            yield {"event": "approval.request", "command": "del C:\\Temp\\x.txt", "request_id": "p1",
                   "execution_generation": 3, "choices": ["once", "deny"]}
            f.approved.wait(5)
            yield {"event": "run.completed", "output": "Supprimé." if f.approvals[-1]["choice"] == "once" else "Refusé."}
        fake.script = with_approval
        asked = []
        res = hermes.run(cfg, "supprime", confirm=lambda q: asked.append(q) or True)
        assert res["texte"] == "Supprimé." and res["accords"] == 1 and "del C:\\Temp\\x.txt" in asked[0]
        assert fake.approvals[-1] == {"request_id": "p1", "execution_generation": 3, "choice": "once"}
        fake.approved.clear()
        res = hermes.run(cfg, "supprime")                         # personne pour répondre : refus
        assert res["texte"] == "Refusé." and fake.approvals[-1]["choice"] == "deny"
        # --- arrêt : le travail est arrêté chez Hermes
        def endless(f, body):
            yield {"event": "tool.started", "tool": "terminal"}
            f.stopped.wait(5)
            yield {"event": "run.cancelled"}
        fake.script = endless
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()
        res = hermes.run(cfg, "long travail", cancel=stop)
        assert res["etat"] == "arrete" and not res["ok"] and fake.stopped.is_set()
        fake.stopped.clear()
        res = hermes.run(cfg, "long travail", timeout=0.3)        # délai dépassé : arrêté aussi
        assert res["etat"] == "delai" and fake.stopped.is_set()
        # --- échec annoncé, clé refusée
        fake.script = lambda f, body: [{"event": "run.failed", "error": "modèle introuvable"}]
        res = hermes.run(cfg, "x")
        assert res["etat"] == "echec" and "introuvable" in res["erreur"]
        os.environ["JARVIS_HERMES_CLE"] = "mauvaise"
        res = hermes.run(cfg, "x")
        assert res["etat"] == "refuse" and "clé" in res["erreur"]
        os.environ.pop("JARVIS_HERMES_CLE")

        # --- dans le cœur : direct → cerveau → Hermes
        core = make_core()
        core.config = cfg
        fake.script = lambda f, body: [{"event": "tool.started", "tool": "terminal"},
                                       {"event": "run.completed", "output": "Application créée dans Documents."}]
        n = len(fake.runs)
        events = []
        core.observers.append(lambda kind, text: events.append((kind, text)))
        assert core.ask("explique-moi la relativité") != "Application créée dans Documents." and len(fake.runs) == n
        answer = core.ask("crée-moi une application de gestion de stock")
        assert answer == "Application créée dans Documents." and len(fake.runs) == n + 1
        assert fake.runs[-1]["input"] == "crée-moi une application de gestion de stock"
        assert fake.runs[-1]["session_id"].startswith("jarvis-") and "voix haute" in fake.runs[-1]["instructions"]
        assert ("action", "Je confie le travail à Hermes") in events and any("confié à Hermes" in a for a in core.aside)
        assert core.ask("demande à Hermes de trier mes photos") and fake.runs[-1]["input"] == "trier mes photos"
        # l'outil du cerveau passe par le même chemin
        out = tools.execute("confier_a_hermes", {"tache": "écris un script de sauvegarde"})
        assert out == "Application créée dans Documents." and fake.runs[-1]["input"] == "écris un script de sauvegarde"
        # arrêt pendant le travail (« stop », menu Annuler)
        fake.script = endless
        fake.stopped.clear()
        threading.Timer(0.3, core.cancel).start()
        assert core.ask("développe un jeu de morpion") == _coremod.INTERROMPU and fake.stopped.is_set()
        # Hermes réglé sur un modèle en ligne : question posée ; refus = rien ne part, le cerveau répond
        (home / "config.yaml").write_text(yaml.safe_dump({"model": {"default": "gpt", "provider": "openrouter"}}),
                                          encoding="utf-8")
        fake.script = lambda f, body: [{"event": "run.completed", "output": "fait en ligne"}]
        n, questions = len(fake.runs), []
        class Refuse(_coremod.Channel):
            def confirm(self, question): questions.append(question); return False
        answer = core.ask("crée-moi un site web pour mon club", channel=Refuse())
        assert len(fake.runs) == n and answer != "fait en ligne" and "en ligne" in questions[0], (answer, questions)
        class Accept(_coremod.Channel):
            def confirm(self, question): return True
        assert core.ask("crée-moi un site web pour mon club", channel=Accept()) == "fait en ligne"
        (home / "config.yaml").write_text(yaml.safe_dump(local_cfg), encoding="utf-8")
        # Hermes arrêté : la demande revient au cerveau, sans erreur ; demandé par son nom : la raison est dite
        down = {**cfg, "hermes": {**cfg["hermes"], "url": "http://127.0.0.1:9"}}
        core.config = down
        hermes.program = lambda: "hermes"
        assert "ne répond pas" not in core.ask("crée-moi une application de notes")
        assert "ne répond pas" in core.ask("demande à Hermes de ranger mes photos")
        core.config = cfg

        # --- serveur MCP de Jarvis : clé exigée, outils choisis, accord pour le délicat
        mcfg = {**cfg, "hermes": {**cfg["hermes"], "outils": ["memoriser", "supprimer", "renfort_claude", "inconnu"]}}
        assert [t.name for t in mcp_serveur.offered(mcfg)] == ["memoriser", "supprimer"]
        every = [t.name for t in mcp_serveur.offered({**cfg, "hermes": {**cfg["hermes"], "outils": "tous"}})]
        assert "volume" in every and not set(every) & mcp_serveur.JAMAIS
        default = [t.name for t in mcp_serveur.offered(cfg)]
        assert "ouvrir_application" in default and "executer_powershell" not in default
        assert not mcp_serveur.start(mcfg, secret="")               # sans clé : ne démarre pas
        assert mcp_serveur.start(mcfg, secret="cle-mcp-0123456789")
        try:
            url = f"http://127.0.0.1:{mcp_serveur._server.server_address[1]}/mcp"
            rpc = lambda method, params=None, key="cle-mcp-0123456789", i=1: requests.post(url, timeout=10, json={
                "jsonrpc": "2.0", "id": i, "method": method, "params": params or {}},
                headers={"Authorization": f"Bearer {key}"})
            assert rpc("tools/list", key="autre").status_code == 401
            assert requests.post(url, json={}, timeout=10).status_code == 401
            assert requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, timeout=10, headers={
                "Authorization": "Bearer cle-mcp-0123456789", "Origin": "https://exemple.com"}).status_code == 401
            init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}).json()["result"]
            assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "jarvis"
            assert requests.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=10,
                                 headers={"Authorization": "Bearer cle-mcp-0123456789"}).status_code == 202
            listed = rpc("tools/list").json()["result"]["tools"]
            assert [t["name"] for t in listed] == ["memoriser", "supprimer"] and listed[0]["inputSchema"]["type"] == "object"
            r = rpc("tools/call", {"name": "memoriser", "arguments": {"information": "Hermes est relié"}}).json()["result"]
            assert not r["isError"] and r["content"][0]["type"] == "text"
            r = rpc("tools/call", {"name": "volume", "arguments": {}}).json()["result"]
            assert r["isError"] and "non offert" in r["content"][0]["text"]
            # outil délicat : la question est posée même si les confirmations sont coupées ; refus = rien n'est fait
            victim = tmp / "Documents" / "a_garder.txt"
            victim.parent.mkdir(exist_ok=True)
            victim.write_text("x")
            saved_confirm, saved_conf = registry.runtime.confirm, registry.runtime.config
            asked = []
            registry.runtime.config = {**CONFIG, "securite": {"confirmations": False}}
            registry.runtime.confirm = lambda q, *a: asked.append(q) or False
            try:
                r = rpc("tools/call", {"name": "supprimer", "arguments": {"chemin": str(victim)}}).json()["result"]
            finally:
                registry.runtime.confirm, registry.runtime.config = saved_confirm, saved_conf
            assert asked and r["isError"] and victim.exists(), (asked, r)
            assert not getattr(registry.forcer, "on", False)
            assert rpc("inconnue/methode").json()["error"]["code"] == -32601
            assert requests.get(url, headers={"Authorization": "Bearer cle-mcp-0123456789"}, timeout=10).status_code == 405
        finally:
            mcp_serveur.stop()

        # --- installateur : configuration écrite sans rien casser de celle de Hermes
        spec = importlib.util.spec_from_file_location("installer_hermes", Path(__file__).resolve().parent.parent
                                                      / "outils" / "installer_hermes.py")
        inst = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(inst)
        assert inst.variant_name("huihui_ai/qwen3.5-abliterated:9b", 64000) == "qwen3.5-abliterated:9b-64k"
        (home / "config.yaml").write_text(yaml.safe_dump({
            "model": {"default": "claude", "provider": "anthropic"}, "terminal": {"backend": "local"},
            "mcp_servers": {"autre": {"command": "npx"}}}), encoding="utf-8")
        (home / ".env").write_text("# mes clés\nOPENROUTER_API_KEY=sk-or-x\nAPI_SERVER_KEY=change-me\n", encoding="utf-8")
        (home / "config.yaml.avant-jarvis").unlink(missing_ok=True)
        key = inst.configure(cfg, "qwen3:1.7b-64k", 64000)
        written = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
        assert written["model"] == {"default": "qwen3:1.7b-64k", "provider": "custom",
                                    "base_url": "http://127.0.0.1:11434/v1", "context_length": 64000}
        assert written["terminal"] == {"backend": "local"} and written["approvals"]["mode"] == "manual"
        assert written["mcp_servers"]["autre"] == {"command": "npx"}
        j = written["mcp_servers"]["jarvis"]
        assert j["url"].startswith("http://127.0.0.1:") and j["headers"]["Authorization"] == "Bearer ${API_SERVER_KEY}"
        assert "anthropic" in (home / "config.yaml.avant-jarvis").read_text(encoding="utf-8")
        env = hermes.read_env(home / ".env")
        assert env["API_SERVER_ENABLED"] == "true" and env["OPENROUTER_API_KEY"] == "sk-or-x"
        assert len(key) == 48 and env["API_SERVER_KEY"] == key and "# mes clés" in (home / ".env").read_text(encoding="utf-8")
        assert inst.configure(cfg, "qwen3:1.7b-64k", 64000) == key      # relancé : la clé ne change pas
        assert hermes.key() == key and hermes.model_route()["local"]
    finally:
        fake.close()
        hermes.program = saved_prog
        hermes._absent = 0.0
        for k, v in saved_env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_interface_unique_0_34():
    """0.34 : une seule fenêtre (carte, conversation, travail, paramètres) servie en local ; conversations
    multiples gardées sur le disque ; pièces jointes ; suivi du travail ; question ouverte de Hermes remontée ;
    coffre des clés et API ajoutées sans toucher au code."""
    import threading
    import time as _t
    import requests
    from jarvis import coffre, conversations, fenetre, hermes
    from jarvis.hud import Hud
    cfgmod.DATA = tmp / "data"
    saved_root = cfgmod.ROOT
    cfgmod.ROOT = tmp
    for old in (tmp / "data" / "conversations", tmp / "data" / "coffre.json", tmp / "data" / "apis.json"):
        if old.is_dir():
            import shutil
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
    core = make_core()
    core.config = {**CONFIG, "ordres_directs": False, "rappel_automatique": False,
                   "hermes": {**CONFIG["hermes"], "actif": False}}
    resets = []
    core.brain.reset = lambda: resets.append(1)
    hud = Hud(core)
    base = f"http://127.0.0.1:{hud.port}"
    get = lambda path, **q: requests.get(base + path, params={"t": hud.token, **q}, timeout=10)
    post = lambda path, body=None: requests.post(base + path, params={"t": hud.token}, json=body or {}, timeout=10)

    def wait(cond, seconds=5.0):
        end = _t.time() + seconds
        while _t.time() < end and not cond():
            _t.sleep(0.02)
        assert cond()
    try:
        # --- la page et le jeton
        page = get("/").text
        for part in ("m-compact", "data-m=\"conversation\"", "data-m=\"travail\"", "id=\"goutte\"", "id=\"param\"",
                     "id=\"t-stop\"", "id=\"joindre\"", "id=\"modele\""):
            assert part in page, part
        assert 'id="orb"' not in page                                    # l'anneau est écarté : la goutte seulement
        assert requests.get(base + "/etat", params={"t": "faux"}, timeout=10).status_code == 403
        assert requests.get(base + "/etat", params={"t": hud.token}, headers={"Host": "evil.example"},
                            timeout=10).status_code == 403
        st = get("/etat").json()
        assert st["mode"] == "compact" and st["version"].startswith("0.") and st["premier_plan"] is False

        # --- conversations : enregistrées, plusieurs, reprise avec le fil rendu au cerveau
        assert post("/ask", {"text": "bonjour"}).json()["ok"]
        wait(lambda: len(hud.store.get()["messages"]) == 2)
        first = hud.store.current
        assert hud.store.get()["titre"] == "bonjour"
        assert [m["r"] for m in get("/conversation").json()["messages"]] == ["vous", "jarvis"]
        assert post("/conversations", {"action": "nouvelle"}).json()["courante"] != first
        wait(lambda: len(resets) == 1)                              # conversation neuve : le cerveau repart de zéro
        assert core.preface == ""
        core.ask("deuxième sujet")
        second = hud.store.current
        listing = get("/conversations").json()["liste"]
        assert [c["id"] for c in listing] == [second, first] and listing[0]["courante"]
        assert [c["id"] for c in get("/conversations", q="bonjour").json()["liste"]] == [first]
        assert post("/conversations", {"action": "ouvrir", "id": first}).json()["courante"] == first
        wait(lambda: len(resets) == 2 and "bonjour" in core.preface)
        core.ask("on continue")
        assert core.brain.asked[-1].startswith("[Il reprend la conversation « bonjour »") and core.preface == ""
        assert core.brain.asked[-1].endswith("on continue")
        assert post("/conversations", {"action": "renommer", "id": first, "titre": "Salutations"}).status_code == 200
        assert hud.store.get(first)["titre"] == "Salutations"
        assert post("/conversations", {"action": "ouvrir", "id": "../etat"}).status_code == 400
        assert post("/conversations", {"action": "supprimer", "id": second}).status_code == 200
        assert [c["id"] for c in hud.store.listing()] == [first]
        store2 = conversations.Store()                              # au lancement suivant : la même conversation
        assert store2.current == first and len(store2.get()["messages"]) == 4

        # --- pièces jointes : rangées dans data/pieces, glissées devant la demande
        r = requests.post(base + "/joindre", params={"t": hud.token, "n": "../../note secrète.txt"},
                          data="Le code du portail est 4321.".encode(), timeout=10).json()
        assert r["nom"] == "note secrète.txt" and (tmp / "data" / "pieces" / r["id"] / r["nom"]).is_file()
        n = len(core.brain.asked)
        assert post("/ask", {"text": "lis ma note", "pieces": [r["id"], "../../etc"]}).json()["ok"]
        wait(lambda: len(core.brain.asked) == n + 1)
        assert "Le code du portail est 4321." in core.brain.asked[-1] and core.brain.asked[-1].endswith("lis ma note")
        wait(lambda: hud.store.get()["messages"][-2]["t"] == "lis ma note\n📎 note secrète.txt")
        assert post("/ask", {"text": ""}).status_code == 400

        # --- suivi du travail : étapes, fichiers, code, erreurs, fin
        core.work("demande", texte="fais le travail")
        target = tmp / "data" / "essai_034.py"
        core._on_tool("ecrire_fichier", {"chemin": str(target), "contenu": "print('bonjour')\n"})
        tools.execute("ecrire_fichier", {"chemin": str(target), "contenu": "print('bonjour')\n"})
        core._on_tool("lire_fichier", {"chemin": str(tmp / "absent_034.txt")})
        tools.execute("lire_fichier", {"chemin": str(tmp / "absent_034.txt")})
        core._hermes_event({"event": "tool.started", "tool": "terminal", "preview": "pytest -q"})
        w = get("/travail").json()
        assert w["actif"] and [e["etat"] for e in w["etapes"]] == ["ok", "erreur", "en cours"], w["etapes"]
        assert w["etapes"][2]["source"] == "hermes" and w["faites"] == 2
        assert str(target) in w["fichiers"] and w["code"][0]["texte"] == "print('bonjour')\n"
        assert w["code"][1] == {"titre": "terminal", "texte": "pytest -q"}
        assert len(w["erreurs"]) == 1 and "introuvable" in w["erreurs"][0]["texte"]
        core._hermes_event({"event": "tool.completed", "tool": "terminal", "duration": 2.5, "error": True,
                            "preview": "1 failed"})
        core.work("repos")
        w = get("/travail").json()
        assert not w["actif"] and w["etapes"][2]["etat"] == "erreur" and w["etapes"][2]["duree"] == 2.5
        assert len(w["erreurs"]) == 2 and w["erreurs"][1]["texte"] == "1 failed"

        # --- arrêt, confirmation, question ouverte affichée dans la fenêtre
        stopped = []
        core.cancel = lambda: stopped.append(1)
        post("/stop")
        wait(lambda: stopped == [1])
        hud.clients.append(__import__("queue").Queue())             # une fenêtre est ouverte
        got = []
        core.channel = None
        threading.Thread(target=lambda: got.append(core.question("Quel nom ?", ["alpha", "beta"], default="seul")),
                         daemon=True).start()
        wait(lambda: hud.pending_question is not None)
        assert get("/etat").json()["question"] == {"q": "Quel nom ?", "choix": ["alpha", "beta"]}
        post("/reponse", {"text": "gamma"})
        wait(lambda: got == ["gamma"])
        assert hud.pending_question is None
        hud.clients.clear()
        assert core.question("Quel nom ?", default="seul") == "seul"       # fenêtre fermée, canal muet : il décide seul

        # --- modèles : ce que dit la configuration, rien de présumé
        m = get("/modeles").json()
        assert m["fournisseur"] == "forfait" and m["local"] is False
        assert {p["nom"] for p in m["profils"]} >= {"generaliste", "developpement", "rapide"}
        assert all(p["present"] in (None, True, False) for p in m["profils"])
        assert "retenu" in post("/modele", {"profil": "developpement"}).json()["message"]
        assert core.config["cerveau"]["profil"] == "developpement"
        assert post("/modele", {"profil": "inexistant"}).status_code == 400

        # --- niveaux et premier plan gardés d'un lancement à l'autre
        assert post("/fenetre", {"mode": "travail", "premier_plan": True}).json() == {
            "ok": True, "mode": "travail", "premier_plan": True}
        assert json.loads((tmp / "data" / "interface.json").read_text(encoding="utf-8")) == {
            "mode": "travail", "premier_plan": True, "lecture": True, "lecture_choisie": False}
        x, y, w_, h_ = fenetre.geometry("compact")
        k_ = fenetre.scale()                         # écran du PC : mise à l'échelle Windows
        assert (w_, h_) == (int(400 * k_), int(580 * k_)) and x > 0 and y > 0 and fenetre.geometry("travail")[2] <= fenetre.work_area()[2] - fenetre.work_area()[0]
        assert fenetre.find("Jarvis") is None or sys.platform == "win32"

        # --- coffre : clé jamais renvoyée, retirée de .env, API ajoutée et appelée sans que le modèle voie la clé
        (tmp / ".env").write_text("JARVIS_BRAVE_CLE=ancienne\nAUTRE=1\n", encoding="utf-8")
        secret = "BSA-secret-0123456789"
        assert post("/parametres/cle", {"nom": "JARVIS_BRAVE_CLE", "valeur": secret}).json()["nom"] == "JARVIS_BRAVE_CLE"
        assert os.environ["JARVIS_BRAVE_CLE"] == secret
        assert (tmp / ".env").read_text(encoding="utf-8") == "AUTRE=1\n"
        raw = get("/parametres").text
        assert secret not in raw and secret not in (tmp / "data" / "coffre.json").read_text(encoding="utf-8") \
            or sys.platform != "win32"
        assert secret not in raw
        keys = {k["nom"]: k for k in get("/parametres").json()["cles"]}
        assert keys["JARVIS_BRAVE_CLE"]["presente"] and keys["JARVIS_BRAVE_CLE"]["ou"] == "coffre"
        os.environ.pop("JARVIS_BRAVE_CLE")
        assert coffre.load_into_env() == ["JARVIS_BRAVE_CLE"] and os.environ["JARVIS_BRAVE_CLE"] == secret
        for bad in ("ANTHROPIC_API_KEY", "PATH", "a", "PYTHONPATH"):
            assert post("/parametres/cle", {"nom": bad, "valeur": "x"}).status_code == 400, bad
        assert post("/parametres/cle", {"nom": "JARVIS_BRAVE_CLE", "supprimer": True}).json()["supprimee"]
        assert "JARVIS_BRAVE_CLE" not in os.environ
        assert post("/parametres/api", {"nom": "x", "url": "http://api.exemple.fr"}).status_code == 400     # clé en clair
        assert post("/parametres/api", {"nom": "x", "url": "https://u:p@api.exemple.fr"}).status_code == 400
        assert post("/parametres/api", {"nom": "Démo API", "url": "https://api.exemple.fr/v1/", "auth": "entete",
                                        "champ": "X-Api-Key", "cle": "cle-demo-abcdef",
                                        "description": "démonstration"}).json()["nom"] == "demo_api"
        assert "cle-demo-abcdef" not in get("/parametres").text
        calls = []

        class R:
            status_code, text = 200, ""
            def json(self): return {"ok": True, "echo": "cle-demo-abcdef"}
        saved_request = requests.request
        requests.request = lambda method, url, **kw: calls.append((method, url, kw)) or R()
        try:
            assert "demo_api" in tools.execute("api_externe", {"action": "lister"})
            out = tools.execute("api_externe", {"action": "appeler", "nom": "Démo API", "chemin": "/search",
                                                "parametres": {"q": "mer"}})
            assert out.startswith("Réponse 200 de demo_api") and "cle-demo-abcdef" not in out and "•••" in out
            method, url, kw = calls[0]
            assert (method, url) == ("GET", "https://api.exemple.fr/v1/search") and kw["params"] == {"q": "mer"}
            assert kw["headers"]["X-Api-Key"] == "cle-demo-abcdef" and kw["allow_redirects"] is False
            for path in ("https://voleur.fr/x", "//voleur.fr/x", "x@voleur.fr"):
                assert tools.execute("api_externe", {"action": "appeler", "nom": "demo_api",
                                                     "chemin": path}).startswith("ERREUR"), path
            assert len(calls) == 1
        finally:
            requests.request = saved_request
        assert post("/parametres/api", {"nom": "demo_api", "supprimer": True}).json()["supprimee"]
        assert "JARVIS_API_DEMO_API" not in os.environ and coffre.apis_list() == []

        # --- voix et mémoire depuis les paramètres
        assert "+20%" in post("/parametres/voix", {"cle": "vitesse_voix", "valeur": "20"}).json()["message"]
        assert core.config["voix"]["tts_vitesse"] == "+20%"
        post("/parametres/voix", {"cle": "phrases_max", "valeur": "5"})
        post("/parametres/voix", {"cle": "coupure", "valeur": "fort"})
        assert core.config["voix"]["phrases_max"] == 5 and core.config["voix"]["coupure"] == "fort"
        saved = json.loads((tmp / "data" / "reglages_voix.json").read_text(encoding="utf-8"))["voix"]
        assert saved["phrases_max"] == 5 and saved["tts_vitesse"] == "+20%"
        assert post("/parametres/voix", {"cle": "voix", "valeur": "inconnue"}).status_code == 400
        assert post("/parametres/voix", {"essai": True}).status_code == 400         # pas de voix dans ce lancement
        said = []
        hud.on_say = said.append
        assert hud.lecture and not hud.lecture_choisie     # 0.39 : une demande écrite est dite aussi, d'origine
        post("/ask", {"text": "dis-le"})
        wait(lambda: said == ["réponse à dis-le"])
        post("/lecture", {"on": False})                     # son choix, lui, est gardé
        assert not hud.lecture and hud.lecture_choisie
        assert json.loads((tmp / "data" / "interface.json").read_text(encoding="utf-8"))["lecture_choisie"] is True
        post("/lecture", {"on": True})
        extras._save_memory([])
        assert post("/parametres/memoire", {"action": "ajouter", "texte": "JB aime le café", "categorie": "preference"}).status_code == 200
        assert post("/parametres/memoire", {"action": "ajouter", "texte": "JB aime le café"}).status_code == 400
        post("/parametres/memoire", {"action": "modifier", "ancien": "JB aime le café", "texte": "JB aime le thé"})
        mem = get("/parametres").json()["memoire"]
        assert [f["texte"] for f in mem["faits"]] == ["JB aime le thé"] and mem["faits"][0]["categorie"] == "preference"
        post("/parametres/memoire", {"action": "supprimer", "ancien": "JB aime le thé"})
        assert extras.load_facts() == []
        post("/parametres/memoire", {"action": "reglage", "nom": "rappel", "valeur": False})
        assert core.config["rappel_automatique"] is False

        # --- question ouverte de Hermes : posée à l'utilisateur, sa réponse renvoyée à Hermes
        assert hermes.open_question({"prompt": "Quel  dossier ?", "options": [{"label": "Bureau"}, "Documents"]}) == (
            "Quel dossier ?", ["Bureau", "Documents"])
        saved_env = {k: os.environ.get(k) for k in ("HERMES_HOME", "JARVIS_HERMES_CLE")}
        fake = FakeHermes(script=lambda fake, body: [
            {"event": "clarify.request", "request_id": "q1", "question": "Quel dossier ?", "choices": ["Bureau"]},
            {"event": "run.completed", "output": "Rangé."}])
        os.environ["JARVIS_HERMES_CLE"] = fake.key
        hcfg = {**CONFIG, "hermes": {**CONFIG["hermes"], "url": fake.url, "demarrage": False}}
        try:
            asked = []
            res = hermes.run(hcfg, "range", ask=lambda q, c: asked.append((q, c)) or "Documents")
            assert res["ok"] and res["questions"] == 1 and asked == [("Quel dossier ?", ["Bureau"])]
            assert fake.clarified == [{"request_id": "q1", "answer": "Documents"}]
            hermes.run(hcfg, "range")                                   # personne pour répondre : il décide seul
            assert fake.clarified[-1]["answer"] == hermes.SANS_REPONSE
        finally:
            fake.close()
            for k, v in saved_env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    finally:
        hud.server.shutdown()
        cfgmod.ROOT = saved_root
        for k in ("mode", "premier_plan"):
            pass
        (tmp / "data" / "interface.json").unlink(missing_ok=True)
        CONFIG["cerveau"]["profil"] = "generaliste"
        CONFIG["voix"].update(tts_vitesse="+8%", phrases_max=3, coupure=True)
        CONFIG["rappel_automatique"] = True
        (tmp / "data" / "reglages_voix.json").unlink(missing_ok=True)


def test_voix_naturelle_0_35():
    """0.35 : conversation continue, pauses tolérées selon la longueur, phrase en suspens attendue,
    appui-pour-parler (touche et bouton), transcription affichée en direct, volume et vitesse de la voix,
    réponse relayée à la fenêtre pendant qu'elle s'écrit."""
    import collections
    import queue as _q
    import threading
    import time as _t
    import numpy as np
    import requests
    from jarvis import direct, ecoute
    from jarvis.hud import Hud, VOIX
    from jarvis.voice import FRAME, SR, EndDetector, Listener, Speaker

    # --- conversation continue ou suivi
    assert ecoute.mode({}) == "continue" and ecoute.mode({"conversation": "suivi"}) == "suivi"
    assert ecoute.window({"conversation": "continue", "conversation_veille": 45}) == 45
    assert ecoute.window({"conversation": "suivi", "suivi_secondes": 5}) == 5
    assert ecoute.window({"conversation": "suivi", "suivi_secondes": 0}) == 0
    plain = _coremod.plain
    for said in ("mode conversation", "Conversation continue.", "reste à l'écoute", "Jarvis, passe en mode conversation"):
        assert ecoute.CONV_ON.match(plain(said).replace(",", "")), said
    assert ecoute.CONV_OFF.match(plain("arrête la conversation continue")) and not ecoute.CONV_ON.match("quelle conversation")
    m = ecoute.LONGUE.match(plain("Écoute-moi jusqu'au bout, j'ai un projet"))
    assert m and m.group(1) == "j'ai un projet"
    assert ecoute.LONGUE.match(plain("laisse-moi t'expliquer")) and not ecoute.LONGUE.match("ecoute de la musique")
    assert ecoute.A_TOI.search(plain("et voilà pour le plan, à toi.")) and not ecoute.A_TOI.search("a toi de voir ensuite")

    # --- patience : un ordre court se conclut vite, une longue explication tolère les pauses
    cfg = {"fin_vad": 0.7, "pause_longue": 2.5, "silence_fin": 1.3}
    assert ecoute.patience(1.5, cfg) == 0.7 and ecoute.patience(4.0, cfg) == 0.7
    assert 1.5 < ecoute.patience(8.0, cfg) < 1.7 and ecoute.patience(12.0, cfg) == 2.5 == ecoute.patience(40.0, cfg)
    assert ecoute.patience(40.0, dict(cfg, pause_longue=0)) == 0.7            # patience coupée

    # --- phrase en suspens
    for t in ("Ouvre le dossier et", "je voudrais que tu, euh", "Envoie le message à Paul,", "Alors voilà…",
              "il faut que", "ajoute le fichier dans le"):
        assert ecoute.unfinished(t), t
    assert ecoute.unfinished("Ouvre le dossier des factures et.")           # point mis par la transcription : en suspens quand même
    for t in ("Ouvre le dossier.", "Quelle heure est-il ?", "et", "lance la musique", "mets le volume à vingt",
              "Moi aussi.", "Je n'en veux plus.", "Regarde-la.", "Tu viens avec ?"):
        assert not ecoute.unfinished(t), t
    assert ecoute.join("Ouvre le dossier et,", "Montre-moi les photos.") == "Ouvre le dossier et montre-moi les photos."
    assert ecoute.join("C'est bon.", "Autre chose.") == "C'est bon. Autre chose." and ecoute.join("", "x") == "x"

    # --- transcription en direct : un calcul à la fois, texte cumulé, blocs figés aux pauses
    shown, heard = [], []

    def fake_transcribe(audio):
        heard.append(len(audio) / SR)
        return f"mot{len(heard)}"
    live = ecoute.Live(fake_transcribe, shown.append, every=0.0, block=1.0, threaded=False)
    frame = np.zeros(FRAME, "int16")
    chunks = []
    for i in range(6):
        chunks.append(frame)
        live.feed(chunks, 0)
    assert shown == ["mot1"] and abs(heard[0] - 6 * FRAME / SR) < 0.01
    chunks += [frame] * 8
    live.feed(chunks, 4)                                  # plus d'une seconde et une pause : le bloc est figé
    assert shown[-1] == "mot2" and live.base == 14 and live.done == "mot2"
    chunks += [frame] * 6
    live.feed(chunks, 0)                                  # seule la suite est recalculée
    assert shown[-1] == "mot2 mot3" and abs(heard[-1] - 6 * FRAME / SR) < 0.01
    live.prefix = "Avant."
    chunks += [frame] * 6
    live.feed(chunks, 0)
    assert shown[-1] == "Avant. mot2 mot4"
    live.off = True
    chunks += [frame] * 6
    live.feed(chunks, 0)
    assert len(heard) == 4                                # réglage coupé : plus aucun calcul
    live.off, n = False, len(shown)
    live.stop()
    live._job(live.gen - 1, [frame], 99, False)           # calcul d'un enregistrement fini : n'affiche plus rien
    assert len(shown) == n
    broken = ecoute.Live(lambda a: 1 / 0, shown.append, every=0.0, threaded=False)
    broken.feed([frame] * 6, 0)
    assert broken.failed and len(shown) == n

    # --- touches : noms compris, appui tenu seulement, relâchement
    assert ecoute.parse_keys("ctrl droite") == [0xA3] and ecoute.parse_keys("Ctrl+Alt+Espace") == [0x11, 0x12, 0x20]
    assert ecoute.parse_keys("f9") == [0x78] and ecoute.parse_keys("ctrl+alt+j") == [0x11, 0x12, ord("J")]
    assert ecoute.parse_keys("touche magique") == [] and ecoute.parse_keys("") == []
    pressed, events = set(), []
    watch = ecoute.KeyWatch("ctrl droite", events.append, hold=0.25, state=lambda k: k in pressed)
    assert watch.usable()
    pressed.add(0xA3)
    watch.tick(0.0)
    watch.tick(0.1)
    pressed.clear()
    watch.tick(0.15)
    assert events == []                                   # frappe brève : rien
    pressed.add(0xA3)
    watch.tick(1.0)
    watch.tick(1.2)
    assert events == []
    watch.tick(1.3)
    watch.tick(2.0)
    assert events == [True]
    pressed.clear()
    watch.tick(2.1)
    assert events == [True, False]
    assert not ecoute.KeyWatch("touche magique", events.append).usable()
    del events[:]                                         # Ctrl droite + C : un raccourci ordinaire, pas un appui
    pressed.update({0xA3, ord("C")})
    watch.tick(3.0)
    pressed.discard(ord("C"))
    watch.tick(3.1)
    watch.tick(3.6)
    assert events == [] and watch.solo
    pressed.clear()
    watch.tick(3.7)
    pressed.add(0xA3)
    watch.tick(4.0)
    watch.tick(4.3)
    pressed.add(ord("C"))                                 # déjà en train de parler : une autre touche ne coupe rien
    watch.tick(4.4)
    assert events == [True]
    pressed.clear()
    watch.tick(4.5)
    assert events == [True, False] and not ecoute.KeyWatch("f9", events.append, state=lambda k: False).solo
    # conversation ouverte : un mot seul n'est accepté que si c'est une réponse courante
    from jarvis.voice import SHORT_OK
    assert {"oui", "non", "merci", "d'accord", "stop"} <= SHORT_OK and "bonjour" not in SHORT_OK
    if sys.platform != "win32":
        assert not ecoute.native_hotkey("ctrl+alt+space", lambda: None) and not ecoute.press("ctrl+alt+space")

    # --- enregistrement
    vcfg = dict(CONFIG["voix"], fin_vad=0.5, pause_longue=2.5, silence_fin=1.3)
    loud, calm = np.full(FRAME, 3000, "int16"), np.zeros(FRAME, "int16")

    class FakeSpeaker:
        speaking, stop = threading.Event(), threading.Event()

    def listener(frames, vad="auto"):
        l = object.__new__(Listener)
        l.np, l.cfg, l.q, l.noise, l._keep = np, vcfg, _q.Queue(), 150.0, False
        l.cancel, l.last, l.ptt, l.pending = threading.Event(), {}, threading.Event(), ""
        l.ring, l.speaker, l.model_name, l.device = collections.deque(maxlen=6), FakeSpeaker(), "essai", "cpu"
        # faux détecteur : la parole s'arrête là où les trames deviennent calmes
        l.vad = EndDetector(0.5, lambda a: [(0, len(a) - int(np.argmax(np.abs(a[::-1]) > 0.01)))]) if vad == "auto" else vad
        for f in frames:
            l.q.put(f)
        l._flush = lambda: None
        return l
    # ordre court : fini après 0,5 s de silence
    l = listener([loud] * 13 + [calm] * 40)
    l.record()
    assert l.last["fin_par"] == "détecteur" and 0.45 <= l.last["fin"] <= 0.7, l.last
    # longue explication (20 s) avec une pause de 1,6 s au milieu : pas coupée, finie après environ 2,5 s
    l = listener([loud] * 250 + [calm] * 20 + [loud] * 25 + [calm] * 60)
    audio = l.record()
    assert len(audio) / SR > 23.5 and 2.3 <= l.last["fin"] <= 3.2, (len(audio) / SR, l.last)
    # la même pause après 2 s de parole : la phrase est finie
    l = listener([loud] * 25 + [calm] * 20 + [loud] * 25 + [calm] * 60)
    assert len(l.record()) / SR < 3.0
    # patience coupée : une longue phrase finit comme une courte
    vcfg["pause_longue"] = 0
    l = listener([loud] * 250 + [calm] * 20 + [loud] * 25 + [calm] * 60)
    assert len(l.record()) / SR < 21.0
    vcfg["pause_longue"] = 2.5

    # appui-pour-parler : ni seuil ni silence, la phrase dure tant que la touche est tenue
    l = listener([calm] * 4 + [loud] * 10 + [calm] * 40 + [loud] * 10)
    l.ptt.set()
    released = []

    class Releasing(_q.Queue):                            # la touche est relâchée quand tout a été lu
        def get(self, timeout=None):
            if self.qsize() == 1:
                l.ptt.clear()
                released.append(1)
            return super().get(timeout=timeout)
    rq = Releasing()
    while not l.q.empty():
        rq.put(l.q.get())
    l.q = rq
    audio = l.record()
    assert released and l.last["fin_par"] == "appui" and abs(len(audio) / SR - 64 * FRAME / SR) < 0.2, l.last
    l.hold(True)
    assert l.ptt.is_set()
    l.speaker.speaking.set()
    l.hold(True)
    assert l.speaker.stop.is_set()                         # il prend la parole : elle se tait
    l.speaker.speaking.clear()
    l.speaker.stop.clear()
    l.hold(False)
    assert not l.ptt.is_set()
    # réveil par l'appui : le début de la phrase (la dernière demi-seconde) est rendu à l'enregistrement
    l = listener([])
    l.hotkey, l.wake, l.on_wake = threading.Event(), None, None
    woke = []
    l.on_wake = lambda how="": woke.append(how)
    l._flush = lambda: Listener._flush(l)
    l.ring.extend([loud] * 3)
    l.ptt.set()
    assert l.wait_for_wake() == "appui" and l.q.qsize() == 3 and woke == ["appui"] and l._keep

    # phrase en suspens : elle attend la suite et recolle ; l'appui ne relance jamais l'écoute
    texts = iter(["Ouvre le dossier et", "montre-moi les photos."])
    partial = []
    l = listener([loud] * 13 + [calm] * 20 + [loud] * 13 + [calm] * 30)
    l.transcribe = lambda audio, strict=False, hotwords=None: next(texts)
    l.on_partial = partial.append
    assert l.listen() == "Ouvre le dossier et montre-moi les photos." and l.last["reprises"] == 1
    assert partial == ["Ouvre le dossier et …"]
    l = listener([loud] * 13 + [calm] * 20)
    l.transcribe = lambda audio, strict=False, hotwords=None: "Ouvre le dossier et"
    assert l.listen(start_timeout=0.2) == "Ouvre le dossier et"            # rien ne suit : la phrase part telle quelle
    l = listener([loud] * 13 + [calm] * 20)
    l.on_partial = partial.append
    l.transcribe = lambda audio, strict=False, hotwords=None: ""
    assert l.listen() == "" and partial[-1] == ""                           # rien de compris : la bulle s'efface

    # longue demande : « à toi » la termine
    texts = iter(["Alors voilà mon idée.", "Il faut refaire le site, à toi."])
    l = listener([loud] * 13 + [calm] * 40 + [loud] * 13 + [calm] * 40)
    l.transcribe = lambda audio, strict=False, hotwords=None: next(texts)
    assert l.dictate(end_words=ecoute.A_TOI, idle=0.5) == "Alors voilà mon idée. Il faut refaire le site,"

    # --- sa voix : volume et vitesse, à la voix et dans les réglages
    sp = object.__new__(Speaker)
    sp.cfg = {"volume": 40}
    assert sp.volume() == 0.4
    sp.cfg = {}
    assert sp.volume() == 1.0
    sp.cfg = {"volume": "n'importe quoi"}
    assert sp.volume() == 1.0
    saved_voice = dict(CONFIG["voix"])
    try:
        CONFIG["voix"].update(volume=100, tts_vitesse="+8%")
        o = direct.match("parle moins fort", CONFIG)
        assert o.tool == "reglages" and o.args == {"action": "changer", "reglage": "volume_voix", "valeur": "80"}
        assert direct.match("parle plus fort", CONFIG).tool == ""                # déjà au maximum : dit, rien à faire
        assert direct.match("plus fort", CONFIG).tool == "volume"               # le son de Windows, comme avant
        o = direct.match("Jarvis, parle plus vite", CONFIG)
        assert o.args["reglage"] == "vitesse_voix" and o.args["valeur"] == "20"
        assert direct.match("parle plus lentement", CONFIG).args["valeur"] == "-4"
        assert "volume_voix" in pc.reglages("changer", "volume_voix", "55") and CONFIG["voix"]["volume"] == 55
        pc.reglages("changer", "conversation", "suivi")
        assert CONFIG["voix"]["conversation"] == "suivi"
        pc.reglages("changer", "pauses_tolerees", "9")
        assert CONFIG["voix"]["pause_longue"] == 6.0

        # --- la fenêtre : réglages, bouton tenu, bulle provisoire, réponse au fil de l'écriture
        core = make_core()
        core.config = {**CONFIG, "ordres_directs": False, "rappel_automatique": False,
                       "hermes": {**CONFIG["hermes"], "actif": False}}
        chunks_seen = []
        core.observers.append(lambda k, t: chunks_seen.append((k, t)))
        hud = Hud(core)
        base = f"http://127.0.0.1:{hud.port}"
        get = lambda path: requests.get(base + path, params={"t": hud.token}, timeout=10)
        post = lambda path, body=None: requests.post(base + path, params={"t": hud.token}, json=body or {}, timeout=10)
        try:
            page = get("/").text
            for part in ("id=\"conv\"", "micState(", "function live(", "function flux(", "'dictee'", "'flux'"):
                assert part in page, part
            for key in ("volume_voix", "conversation", "conversation_veille", "pause_longue", "transcription_directe",
                        "appui_parler"):
                assert key in VOIX
            voix = {v["cle"]: v for v in get("/parametres").json()["voix"]}
            assert voix["volume_voix"]["valeur"] == 55 and voix["conversation"]["valeur"] == "suivi"
            assert voix["appui_parler"]["valeur"] == "ctrl droite" and voix["transcription_directe"]["valeur"] is True
            assert post("/parametres/voix", {"cle": "volume_voix", "valeur": "250"}).json()["ok"]
            assert core.config["voix"]["volume"] == 100
            assert post("/parametres/voix", {"cle": "conversation", "valeur": "continue"}).json()["ok"]
            assert core.config["voix"]["conversation"] == "continue"
            assert post("/parametres/voix", {"cle": "appui_parler", "valeur": "touche magique"}).status_code >= 400
            assert post("/parametres/voix", {"cle": "appui_parler", "valeur": ""}).json()["ok"]
            assert core.config["voix"]["appui_parler"] == ""
            assert post("/parametres/voix", {"cle": "appui_parler", "valeur": "F9"}).json()["ok"]
            assert core.config["voix"]["appui_parler"] == "f9"
            st = get("/etat").json()
            assert st["conversation"] == "veille" and st["appui"] is False
            assert post("/micro", {"appui": True}).status_code >= 400          # pas de voix : refus clair
            holds = []
            hud.on_hold = holds.append
            assert post("/micro", {"appui": True}).json()["ok"] and post("/micro", {"appui": False}).json()["ok"]
            assert holds == [True, False] and get("/etat").json()["appui"] is True
            mics = []
            hud.on_mic = lambda: mics.append(1)
            post("/micro")
            assert mics == [1] and holds == [True, False]
            client = _q.Queue()
            hud.clients.append(client)
            core.emit("dictee", "bonjour je")
            core.emit("conversation", "ouverte")
            assert client.get(timeout=2) == ("dictee", "bonjour je") and client.get(timeout=2) == ("conversation", "ouverte")
            assert get("/etat").json()["conversation"] == "ouverte"

            # la réponse est relayée pendant qu'elle s'écrit : à la voix (stream) et à la fenêtre (flux)
            class Streaming:
                on_text = None
                system = ""

                def ask(self, text):
                    for piece in ("Bon", "jour ", "JB."):
                        self.on_text(piece)
                    return "Bonjour JB."

                def reload_tools(self):
                    pass
            core.brain = Streaming()
            spoken = []
            assert core.ask("dis bonjour", stream=spoken.append) == "Bonjour JB." and spoken == ["Bon", "jour ", "JB."]
            assert [t for k, t in chunks_seen if k == "flux"] == ["Bon", "jour ", "JB."]
            got = []
            while not client.empty():
                got.append(client.get())
            kinds = [k for k, _ in got]
            assert kinds.count("flux") == 3 and kinds.index("vous") < kinds.index("flux") < kinds.index("jarvis")
            assert core.brain.on_text is None
            assert core.ask("encore") == "Bonjour JB."                         # sans voix : la fenêtre reçoit quand même le flux
            journal = "".join(p.read_text(encoding="utf-8") for p in (tmp / "data").rglob("*.jsonl")) if \
                list((tmp / "data").rglob("*.jsonl")) else ""
            assert "bonjour je" not in journal                                 # le provisoire n'est pas journalisé
        finally:
            hud.server.shutdown()
            (tmp / "data" / "interface.json").unlink(missing_ok=True)
    finally:
        CONFIG["voix"].clear()
        CONFIG["voix"].update(saved_voice)
        (tmp / "data" / "reglages_voix.json").unlink(missing_ok=True)


def test_boucle_vocale_0_35():
    """0.35 : la boucle de conversation. Continue : après une réponse, elle écoute sans mot de réveil, un bruit
    ne referme rien, « merci » met en veille ; suivi : comme avant ; bascule à la voix ; longue demande."""
    import threading
    from jarvis import __main__ as app, ecoute
    from jarvis import voice as voicemod
    script, said, asked, events, calls = [], [], [], [], []

    class FakeSpeaker:
        def __init__(self, cfg):
            self.speaking, self.stop = threading.Event(), threading.Event()

        def say(self, text):
            said.append(text)

        def say_stream(self, pieces, on_start=None):
            for p in pieces:
                said.append(p)

    class FakeListener:
        def __init__(self, cfg, speaker):
            self.cancel, self.last, self.cut, self.barge, self.watch = threading.Event(), {}, None, None, False
            self.wakes = 0

        def _on_hotkey(self):
            pass

        def hold(self, on):
            calls.append(("hold", on))

        def wait_for_wake(self):
            self.wakes += 1
            calls.append("réveil")
            if not script:
                raise KeyboardInterrupt
            return "mot"

        def listen(self, start_timeout=6.0, strict=False):
            calls.append(("écoute", round(start_timeout), strict))
            if not script:
                raise KeyboardInterrupt
            return script.pop(0)

        def dictate(self, end_words=None, idle=20.0):
            calls.append(("dictée", end_words is ecoute.A_TOI))
            return script.pop(0)

        def take_cut(self):
            return None

        def close(self):
            calls.append("fermé")

    class FakeCore:
        default = None
        interrupted = False

        def __init__(self, voix):
            self.config = {"assistant": {"nom": "Jarvis", "appellation": "JB"}, "voix": voix}

        def emit(self, kind, text):
            events.append((kind, text))

        def ask(self, text, channel=None, stream=None):
            asked.append(text)
            return "Réponse."

        def reset(self):
            pass

    saved = (voicemod.Listener, voicemod.Speaker, voicemod.beep, app.announce_missed, cfgmod.save_setting)
    voicemod.Listener, voicemod.Speaker, voicemod.beep = FakeListener, FakeSpeaker, lambda *a, **k: None
    app.announce_missed = lambda core: None
    kept = []
    cfgmod.save_setting = lambda section, name, value: kept.append((section, name, value))

    def run(voix, lines):
        script[:] = lines
        for box in (said, asked, events, calls):
            box.clear()
        app.run_voice(FakeCore(voix), threading.Event())
    try:
        # conversation continue : l'écoute d'après réponse dure jusqu'à la veille, stricte, et survit à un bruit
        voix = {"conversation": "continue", "conversation_veille": 45, "flux": False, "phrases_max": 0}
        run(voix, ["quelle est la capitale du Pérou", "et celle du Chili", "merci"])
        assert asked == ["quelle est la capitale du Pérou", "et celle du Chili"]
        listens = [c for c in calls if c[0] == "écoute"]
        assert listens[0] == ("écoute", 6, False) and listens[1] == ("écoute", 12, True) == listens[2]   # 0.43 : 12 s au plus après une réponse
        assert calls.count("réveil") == 2 and calls[-1] == "fermé"          # « merci » : retour à la veille
        assert ("conversation", "ouverte") in events and events.count(("conversation", "veille")) == 2
        # mode suivi : quelques secondes seulement
        voix = {"conversation": "suivi", "suivi_secondes": 5, "flux": False, "phrases_max": 0}
        run(voix, ["bonjour toi", ""])
        assert [c for c in calls if c[0] == "écoute"][1] == ("écoute", 5, True) and asked == ["bonjour toi"]
        # bascule à la voix, gardée dans les réglages
        run(voix, ["mode conversation", "quelle heure est-il vraiment", "merci"])
        assert voix["conversation"] == "continue" and kept[-1] == ("voix", "conversation", "continue")
        assert asked == ["quelle heure est-il vraiment"] and any("sans mot de réveil" in t for t in said)
        assert [c for c in calls if c[0] == "écoute"][1] == ("écoute", 45, True)
        run(voix, ["arrête la conversation continue", ""])
        assert voix["conversation"] == "suivi" and not asked
        # longue demande : « écoute-moi jusqu'au bout » … « à toi »
        run(voix, ["écoute-moi jusqu'au bout", "Je veux refaire le site. Avec une page de contact.", ""])
        assert ("dictée", True) in calls and asked == ["Je veux refaire le site. Avec une page de contact."]
        run(voix, ["laisse-moi t'expliquer, c'est pour le garage", "il faut les rappeler lundi", ""])
        assert asked == ["c'est pour le garage il faut les rappeler lundi"], asked
    finally:
        voicemod.Listener, voicemod.Speaker, voicemod.beep, app.announce_missed, cfgmod.save_setting = saved


def test_projets_0_36():
    """0.36 « vibe coding » : espace par projet (dossier, Git, historique, mémoire), travail confié à Hermes, contrôle
    réel par Jarvis (tests et lancement), correction redemandée, suite à la voix, retour en arrière, Blender par script."""
    import subprocess
    import time as _t
    import yaml
    from jarvis import hermes, mcp_serveur, projets as P
    from jarvis.tools import blender as blender_tool
    saved_env = {k: os.environ.get(k) for k in ("HERMES_HOME", "JARVIS_HERMES_CLE")}
    saved_prog, saved_cfg = hermes.program, tools.runtime.config
    home = tmp / "hermes_home36"
    home.mkdir(exist_ok=True)
    os.environ["HERMES_HOME"] = str(home)
    os.environ.pop("JARVIS_HERMES_CLE", None)
    fake = FakeHermes()
    (home / ".env").write_text(f"API_SERVER_ENABLED=true\nAPI_SERVER_KEY={fake.key}\n", encoding="utf-8")
    (home / "config.yaml").write_text(yaml.safe_dump({"model": {"default": "qwen-64k", "provider": "custom",
                                                                "base_url": "http://localhost:11434/v1"}}), encoding="utf-8")
    hermes.program = lambda: "hermes"
    cfg = {**CONFIG, "hermes": {**CONFIG["hermes"], "url": fake.url, "demarrage": False},
           "projets": {**CONFIG["projets"], "dossier": str(tmp / "projets36"), "observation": 3},
           "blender": {"chemin": "", "delai_max": 60}}
    tools.runtime.config = cfg

    def folder_of(body):
        return Path(re.search(r"Dossier du projet : (.+)", body["instructions"]).group(1).strip())

    BON = "def ttc(ht, taux=20):\n    return round(ht * (1 + taux / 100), 2)\n"
    FAUX = "def ttc(ht, taux=20):\n    return round(ht * taux / 100, 2)\n"
    TEST = ("import unittest\nfrom calcul import ttc\n\nclass T(unittest.TestCase):\n    def test_ttc(self):\n"
            "        self.assertEqual(ttc(100), 120.0)\n\nif __name__ == '__main__':\n    unittest.main()\n")

    def agent(buggy_first=True, always_buggy=False):
        def script(f, body):
            d = folder_of(body)
            fixing = "échec" in body["input"]
            (d / "calcul.py").write_text(FAUX if always_buggy or (buggy_first and not fixing) else BON, encoding="utf-8")
            (d / "test_calcul.py").write_text(TEST, encoding="utf-8")
            (d / "main.py").write_text("from calcul import ttc\nprint('TTC de 100 :', ttc(100))\n", encoding="utf-8")
            (d / ".jarvis" / "commandes.txt").write_text("LANCER: python main.py\nTESTER: python -m unittest -q\n",
                                                         encoding="utf-8")
            return [{"event": "tool.started", "tool": "write_file", "preview": str(d / "calcul.py")},
                    {"event": "tool.completed", "tool": "write_file", "error": False},
                    {"event": "run.completed", "output": "Le logiciel est écrit.\nLANCER: python main.py"}]
        return script
    try:
        # --- reconnaître : création, suite, rien
        assert P.name_from("crée-moi un petit logiciel de gestion de mes factures, avec une interface moderne") == "gestion factures"
        assert P.route("crée-moi un petit logiciel de calcul de TVA", cfg)[:2] == ("creer", "calcul tva")
        assert P.route("monte le volume", cfg) is None and P.route("ajoute un bouton", cfg) is None    # aucun projet ouvert
        assert P.route("crée-moi un logiciel", {**cfg, "projets": {**cfg["projets"], "actif": False}}) is None
        assert P.read_commands({"dossier": str(tmp)}, "ok\n- LANCER: `python app.py`\nTESTER: aucune") == \
            {"lancer": "python app.py", "tester": ""}

        # --- création à la voix : projet, Hermes, test en échec constaté par Jarvis, correction, versions
        core = make_core()
        core.config = tools.runtime.config = cfg
        events = []
        core.observers.append(lambda kind, text: events.append((kind, text)))
        fake.script = agent()
        n = len(fake.runs)
        answer = core.ask("crée-moi un petit logiciel de calcul de TVA")
        project = P.current(cfg)
        d = Path(project["dossier"])
        assert project["nom"] == "calcul tva" and d.parent == tmp / "projets36" and (d / ".jarvis" / "MEMOIRE.md").exists()
        assert len(fake.runs) == n + 2, answer                       # le travail, puis une correction
        assert fake.runs[n]["input"] == "crée-moi un petit logiciel de calcul de TVA"
        assert "voix haute" in fake.runs[n]["instructions"] and "commandes.txt" in fake.runs[n]["instructions"]
        assert fake.runs[n]["session_id"].startswith("jarvis-projet-calcul-tva-")
        assert "python -m unittest -q" in fake.runs[n + 1]["input"] and "AssertionError" in fake.runs[n + 1]["input"]
        assert answer.startswith("Nouveau projet « calcul tva ». Tests réussis après 1 correction. Le programme s'est "
                                 "exécuté sans erreur."), answer      # le constat de Jarvis d'abord
        assert answer.endswith("Le logiciel est écrit.") and "LANCER" not in answer, answer
        assert ("projet", "calcul tva") in events and any("fait dans le projet calcul tva" in a for a in core.aside)
        assert (d / "calcul.py").read_text(encoding="utf-8") == BON
        if P.has_git():
            log = P.versions(project, 10)
            assert any("Projet créé par Jarvis" in v for v in log) and any("Jarvis : crée-moi" in v for v in log), log
            assert P.git(project, "status", "--porcelain")[1] == ""          # .jarvis/ hors des versions
            assert ".jarvis/" in (d / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        work = P.history_tail(project, 5, ("travail",))[-1]
        assert work["corrections"] == 1 and "Tests réussis" in work["verdict"] and work["fichiers"] >= 3 or not P.has_git()
        assert P.load(d)["tester"] == "python -m unittest -q" and "_parti" not in P.load(d)

        # --- suite à la voix : « ajoute… » va au projet ouvert, avec son contexte
        def more(f, body):
            (folder_of(body) / "remise.py").write_text("def remise(p, t):\n    return p * (1 - t / 100)\n", encoding="utf-8")
            return [{"event": "run.completed", "output": "Remise ajoutée."}]
        fake.script = more
        n = len(fake.runs)
        answer = core.ask("ajoute une fonction de remise")
        assert len(fake.runs) == n + 1 and fake.runs[-1]["input"] == "ajoute une fonction de remise"
        assert "Derniers travaux" in fake.runs[-1]["instructions"] and "LANCER: python main.py" in fake.runs[-1]["instructions"]
        assert answer.startswith("Tests réussis.") and answer.endswith("Remise ajoutée.") and (d / "remise.py").exists()
        assert core.ask("monte le volume") != answer and len(fake.runs) == n + 1     # un ordre direct reste direct
        answer = core.ask("dans le projet calcul tva, note que la TVA est à 20 %")
        assert len(fake.runs) == n + 2 and fake.runs[-1]["input"] == "note que la TVA est à 20 %"

        # --- ordres sans IA sur le projet ouvert
        n = len(fake.runs)
        assert core.ask("lance les tests").startswith("Tests réussis")
        assert "sans erreur" in core.ask("lance-le") and "TTC de 100" in tools.execute("projet", {"action": "lancer"})
        assert "calcul tva" in core.ask("quels sont mes projets") and "Lancement : python main.py" in core.ask("où en est le projet")
        assert "noté" in tools.execute("projet", {"action": "noter", "texte": "base SQLite"}) and "base SQLite" in P.memory(project)
        assert len(fake.runs) == n
        if P.has_git():                                              # retour en arrière : une version de plus, rien de perdu
            (d / "remise.py").write_text("def remise(p, t):\n    return 0\n", encoding="utf-8")
            P.work(core, project, "casse la remise")                 # (le faux Hermes réécrit remise.py : aucun changement réel)
            said = core.ask("reviens en arrière")
            assert "état d'avant" in said and len(fake.runs) == n + 1, said
            assert "casse la remise" in said and (d / "calcul.py").exists()
            assert any("retour avant" in v for v in P.versions(project, 3))
            assert P.git(project, "status", "--porcelain")[1] == ""

        # --- l'échec qui dure est dit tel quel ; « corrige » joint la dernière erreur
        fake.script = agent(always_buggy=True)
        n = len(fake.runs)
        answer = core.ask("refais le calcul autrement")
        assert len(fake.runs) == n + 3, answer                       # 1 travail + 2 corrections (corrections_max)
        assert "Les tests échouent encore après 2 corrections" in answer and "Dis « corrige »" in answer, answer
        assert core.ask("lance les tests").startswith("Les tests échouent")
        fake.script = agent(buggy_first=False)
        answer = core.ask("corrige")
        assert "Dernier contrôle fait par Jarvis" in fake.runs[-1]["input"] and "Tests réussis." in answer, answer
        # Hermes dit que c'est fait mais rien n'a changé : signalé
        fake.script = lambda f, body: [{"event": "run.completed", "output": "C'est fait."}]
        if P.has_git():
            assert "aucun fichier du projet n'a changé" in core.ask("ajoute un export Excel")
        # un programme qui plante au lancement : constaté, correction demandée
        def crash(f, body):
            dd = folder_of(body)
            (dd / "main.py").write_text("print('ok')\n" if "échec" in body["input"] else "raise SystemExit('boum au lancement')\n",
                                        encoding="utf-8")
            return [{"event": "run.completed", "output": "Modifié."}]
        fake.script = crash
        n = len(fake.runs)
        answer = core.ask("change le lancement")
        assert len(fake.runs) == n + 2 and "boum au lancement" in fake.runs[-1]["input"] and "sans erreur" in answer, answer

        # --- fermer, veille, rouvrir, second projet, liste
        assert "fermé" in core.ask("ferme le projet") and P.current(cfg) is None
        n = len(fake.runs)
        core.ask("ajoute un bouton")
        assert len(fake.runs) == n                                   # plus de projet ouvert : phrase ordinaire
        assert core.ask("ouvre le projet calcul").startswith("Projet calcul tva ouvert") and P.current(cfg)["id"] == "calcul-tva"
        reg = P._registry(); reg["vu"] = _t.time() - 3600; P._save_registry(reg)
        assert P.route("ajoute un bouton", cfg) is None and P.current(cfg) is not None      # trop vieux : plus une suite
        assert P.route("dans le projet, ajoute un bouton", cfg)[0] == "suite"               # nommé : toujours
        fake.script = agent(buggy_first=False)
        answer = core.ask("fais-moi un jeu de morpion")
        assert answer.startswith("Nouveau projet « morpion » (je ferme calcul tva).") and P.current(cfg)["id"] == "morpion"
        assert [e["nom"] for e in P.listing()][:2] == ["morpion", "calcul tva"] or len(P.listing()) == 2
        # « demande à Hermes » reste un travail libre, sans projet
        n = len(P.listing())
        fake.script = lambda f, body: [{"event": "run.completed", "output": "Photos triées."}]
        assert core.ask("demande à Hermes de créer un script de tri") == "Photos triées." and len(P.listing()) == n

        # --- dossier existant adopté : rien n'y change hors .jarvis/, Git posé
        old = tmp / "ancien_projet"
        old.mkdir(exist_ok=True)
        (old / "app.py").write_text("print('ancien')\n", encoding="utf-8")
        out = tools.execute("projet", {"action": "adopter", "dossier": str(old), "nom": "ancien outil"})
        assert "ancien outil" in out and P.current(cfg)["dossier"] == str(old) and (old / ".jarvis" / "projet.json").exists()
        assert P.commands(P.current(cfg))["lancer"] == "python app.py"
        if P.has_git():
            assert any("État avant Jarvis" in v for v in P.versions(P.current(cfg)))
        assert "retiré" in tools.execute("projet", {"action": "oublier"}) and old.exists() and len(P.listing()) == n
        assert P.editor("vs code", cfg)[0] == "vscode" and P.editor("android studio", cfg)[0] == "android studio"
        assert P.editor("pycharm", {**cfg, "projets": {**cfg["projets"], "editeurs": {"PyCharm": "/x/pycharm"}}}) == ("PyCharm", "/x/pycharm")

        # --- rien ne part : Hermes arrêté → le cerveau répond, aucun projet créé ; modèle en ligne refusé → projet retiré
        core.config = {**cfg, "hermes": {**cfg["hermes"], "url": "http://127.0.0.1:9"}}
        assert "ne répond pas" not in core.ask("crée-moi une application de notes") and len(P.listing()) == n
        core.config = cfg
        (home / "config.yaml").write_text(yaml.safe_dump({"model": {"default": "gpt", "provider": "openrouter"}}), encoding="utf-8")
        class Refuse(_coremod.Channel):
            def confirm(self, question): return False
        runs = len(fake.runs)
        core.ask("crée-moi un site web pour mon club", channel=Refuse())
        assert len(fake.runs) == runs and len(P.listing()) == n and not (tmp / "projets36" / "club").exists()

        # --- Blender par script (faux Blender : exécute le script, code 1 s'il lève)
        runner = tmp / "faux_blender.py"
        runner.write_text("import runpy, sys\nargs = sys.argv[1:]\nprint('Blender 4.2.0')\n"
                          "if '--version' in args: sys.exit(0)\n"
                          "try:\n    runpy.run_path(args[args.index('--python') + 1], run_name='__main__')\n"
                          "except Exception as e:\n    import traceback; traceback.print_exc(); sys.exit(1)\n", encoding="utf-8")
        if os.name == "nt":
            prog = tmp / "blender.bat"
            prog.write_text(f'@"{sys.executable}" "{runner}" %*\r\n', encoding="utf-8")
        else:
            prog = tmp / "blender"
            prog.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{runner}" "$@"\n', encoding="utf-8")
            prog.chmod(0o755)
        assert "introuvable" in tools.execute("blender", {"action": "etat"}) or blender_tool.find(cfg)
        cfg["blender"]["chemin"] = str(prog)
        assert blender_tool.find(cfg) == str(prog) and "Blender 4.2.0" in tools.execute("blender", {"action": "etat"})
        P.open_project(P.find("morpion"))
        asked = []
        tools.runtime.confirm = lambda q, detail="": asked.append(q) or True
        out = tools.execute("blender", {"action": "script", "script": "open('cube.blend', 'w').write('cube')\nprint('cube fait')"})
        work = Path(P.current(cfg)["dossier"]) / "blender"
        assert out.startswith("Script exécuté sans erreur") and "cube.blend" in out and "cube fait" in out, out
        assert (work / "cube.blend").exists() and asked and "Blender" in asked[0] and len(list(work.glob("script_*.py"))) >= 1
        out = tools.execute("blender", {"action": "script", "script": "raise ValueError('objet absent')"})
        assert out.startswith("ERREUR") and "objet absent" in out
        assert "aucun fichier" in tools.execute("blender", {"action": "script", "script": "print(1)"}).lower()
        ctx = P.context(P.current(cfg), cfg, blender_tool.find(cfg))
        assert "--background" in ctx and str(prog) in ctx
        assert P.route("dans Blender, crée un cube rouge", cfg)[0] == "suite"
        P.close()
        assert P.route("dans Blender, crée un cube rouge", cfg)[:2] == ("creer", "cube rouge")
        # Hermes reçoit l'outil blender, jamais l'outil projet (pas de boucle)
        names = [t.name for t in mcp_serveur.offered(cfg)]
        assert "blender" in names and "projet" not in names and "projet" in mcp_serveur.JAMAIS
        # la fenêtre connaît le projet ouvert
        from jarvis.hud import Hud
        P.open_project(P.find("morpion"))
        hud = Hud(core)
        assert hud.status()["projet"]["nom"] == "morpion" and len(hud.get("/projets", {})["liste"]) == n
    finally:
        for p in P.listing():
            pr = P.load(p["dossier"]) if p["present"] else None
            if pr:
                P.stop_launched(pr)
        P.close()
        fake.close()
        hermes.program = saved_prog
        tools.runtime.config = saved_cfg
        tools.runtime.confirm = lambda question: True
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_mise_a_jour_un_clic():
    from jarvis import maj, direct
    from jarvis.config import DEFAULTS, ROOT
    import copy
    cfg = copy.deepcopy(DEFAULTS)
    sha = "a" * 40
    assert maj.parse(sha + " 0.38.0\n") == (sha, "0.38.0") and maj.parse("pas un commit") == ("", "") and maj.parse("") == ("", "")
    assert maj.nouvelle((sha, "0.38.0"), ("b" * 40, "0.37.0")) == "0.38.0"
    assert maj.nouvelle((sha, "0.38.0"), (sha, "0.38.0")) == ""
    assert maj.nouvelle(("", ""), ("b" * 40, "0.37.0")) == ""                      # sans réseau : rien
    assert maj.nouvelle((sha, "0.36.0"), ("", "0.37.0")) == ""                     # installation à la main : jamais redescendue
    assert maj.nouvelle((sha, "0.38.0"), ("", "0.37.0")) == "0.38.0"
    o = direct.match("Mets-toi à jour", cfg)
    assert o and o.tool == "services" and o.args == {"action": "mettre_a_jour"}, o
    o = direct.match("Jarvis, es-tu à jour ?", cfg)
    assert o and o.args == {"action": "version"}, o
    stable = (ROOT / "STABLE").read_text().strip()
    assert maj.parse(stable)[0], stable
    bat = (ROOT / "Jarvis-Installer.bat").read_bytes()
    assert b"#PS#" in bat and b"\r\n" in bat and all(c < 128 for c in bat), "installateur : ASCII et fins de ligne Windows"
    print("OK  mise à jour en un clic")


def test_finitions_0_37():
    """0.37 : mémoire et carte graphique, partage avec ComfyUI, garde des services, reprise après un arrêt,
    démarrage avec Windows, essais de validation."""
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from jarvis import direct, ressources as R, services as S, validation as V
    from jarvis import projets as P

    # --- lecture de nvidia-smi ---
    cards = R.parse_cartes("NVIDIA GeForce RTX 5070 Ti, 16303, 12040, 37, 61\nGPU sans mesure, [N/A], [N/A], [N/A], [N/A]\n")
    assert len(cards) == 1 and cards[0]["total"] == 16303 and cards[0]["libre"] == 4263 and cards[0]["pct"] == 73.9
    assert cards[0]["charge"] == 37 and cards[0]["temperature"] == 61
    apps = R.parse_programmes("4120, C:\\Program Files\\Ollama\\ollama.exe, [N/A]\n5310, python.exe, 6200\nrien\n")
    assert apps == [{"pid": 4120, "nom": "ollama.exe", "mo": None}, {"pid": 5310, "nom": "python.exe", "mo": 6200}]
    assert R.parse_cartes("") == [] and R.ram()["total"] > 0

    # --- faux Ollama et faux ComfyUI sur cette machine ---
    state = {"ps": [], "queue": {"queue_running": [], "queue_pending": []}, "free": 0, "unload": [],
             "vram_free": 2 * 1024 ** 3}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, data):
            body = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/ps":
                return self._send({"models": state["ps"]})
            if self.path == "/api/version":
                return self._send({"version": "9.9"})
            if self.path == "/queue":
                return self._send(state["queue"])
            if self.path == "/system_stats":
                return self._send({"devices": [{"vram_total": 16 * 1024 ** 3, "vram_free": state["vram_free"]}]})
            self._send({})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/free":
                state["free"] += 1
                state["vram_free"] = 16 * 1024 ** 3
            if self.path == "/api/generate" and data.get("keep_alive") == 0:
                state["unload"].append(data["model"])
                state["ps"] = [m for m in state["ps"] if m["name"] != data["model"]]
            self._send({})

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    cfg = json.loads(json.dumps(CONFIG))
    cfg["cerveau"]["ollama_url"] = url
    cfg["creation"]["comfyui_url"] = url
    saved_data = cfgmod.DATA
    saved_cache = dict(R._smi_cache)
    try:
        go = 1024 ** 3
        state["ps"] = [{"name": "qwen3.5:9b", "size": 7 * go, "size_vram": 7 * go}]
        snap = R.snapshot(cfg)
        assert snap["comfyui"] == {"en_cours": 0, "en_attente": 0, "vram_total": 16384, "vram_libre": 2048}
        assert snap["modeles"][0]["nom"] == "qwen3.5:9b"
        said = R.text(dict(snap, cartes=cards))
        assert "RTX 5070 Ti" in said and "en entier sur la carte" in said and "ComfyUI : au repos, occupe 14,0 Go" in said
        assert "aucune carte NVIDIA" in R.text(dict(snap, cartes=[]))

        # avant une génération : le modèle local quitte la carte
        assert R.avant_generation(cfg) == ["qwen3.5:9b"] and state["unload"] == ["qwen3.5:9b"]
        # après : le Comfy Desktop de JB garde la main (jamais vidé) ; celui de Jarvis rend la carte, sauf s'il a
        # encore du travail
        assert R.apres_generation(cfg) is False and state["free"] == 0
        R.ACTIF = url                                   # le faux ComfyUI joue celui lancé par Jarvis
        cfg["creation"]["port_jarvis"] = server.server_address[1]
        try:
            state["queue"] = {"queue_running": [[1]], "queue_pending": []}
            assert R.apres_generation(cfg) is False and state["free"] == 0
            state["queue"] = {"queue_running": [], "queue_pending": []}
            assert R.apres_generation(cfg) is True and state["free"] == 1
            cfg["ressources"]["partage"] = False
            assert R.apres_generation(cfg) is False and R.avant_generation(cfg) == [] and state["free"] == 1
        finally:
            R.ACTIF = None
            cfg["creation"].pop("port_jarvis", None)
        cfg["ressources"]["partage"] = True

        # avant une réponse locale : d'après la dernière mesure
        R.dernier.clear()
        assert R.avant_reponse(cfg) == ""                               # pas encore de mesure : rien, aucun appel
        state["vram_free"] = 2 * go
        R.dernier.update(dict(R.snapshot(cfg), cartes=cards))
        assert R.avant_reponse(cfg) == "libere" and state["free"] == 2  # ComfyUI au repos gardait 14 Go
        state["vram_free"] = 2 * go
        state["queue"] = {"queue_running": [[1]], "queue_pending": []}
        R.dernier.update(dict(R.snapshot(cfg), cartes=cards))
        assert R.avant_reponse(cfg) == "occupe" and state["free"] == 2  # il génère : on n'y touche pas
        state["queue"] = {"queue_running": [], "queue_pending": []}
        state["ps"] = [{"name": "qwen3.5:9b", "size": 7 * go, "size_vram": 7 * go}]
        R.dernier.update(dict(R.snapshot(cfg), cartes=cards))
        assert R.avant_reponse(cfg) == "" and state["free"] == 2        # modèle déjà en entier sur la carte

        # « libère la carte »
        out = R.liberer(cfg, "tout")
        assert "qwen3.5:9b" in out and "ComfyUI a rendu la mémoire" in out and state["free"] == 3

        # alertes : une fois par sujet
        R._alertes.clear()
        base = {"ram": dict(R.ram(), pct=95.0), "cartes": cards, "comfyui": None,
                "modeles": [{"nom": "m", "taille": 7 * go, "carte": 3 * go, "contexte": 0}]}
        first = R.alertes(base, cfg, now=1e6)
        assert len(first) == 2 and "presque pleine" in first[0] and "ne tient pas en entier" in first[1]
        assert R.alertes(base, cfg, now=1e6 + 2000) == [] and len(R.alertes(base, cfg, now=1e6 + 7 * 3600)) == 2
        calm = {"ram": dict(R.ram(), pct=40.0), "cartes": cards, "comfyui": None, "modeles": []}
        assert R.alertes(calm, cfg, now=9e9) == []

        # --- machine seule ---
        assert S.local_only(cfg, env={}) == []
        far = json.loads(json.dumps(cfg))
        far["cerveau"]["ollama_url"] = "http://192.168.1.20:11434"
        notes = S.local_only(far, env={"OLLAMA_HOST": "0.0.0.0:11434"})
        assert len(notes) == 2 and "autre machine" in notes[0] and "OLLAMA_HOST" in notes[1]
        assert S.local_only(cfg, env={"OLLAMA_HOST": "127.0.0.1:11434"}) == []

        # --- garde des services ---
        up = {"ollama": False}
        calls, told = [], []
        saved = (S.utiles, S.en_marche, S.relancer)
        S.utiles = lambda c: ["ollama"]
        S.en_marche = lambda c, n: up[n]
        S.relancer = lambda c, n: calls.append(n) or up[n]
        S._garde.clear()
        try:
            for i in range(3):
                S.tick(cfg, told.append, now=100.0 + i)
            assert calls == ["ollama"] * 3 and len(told) == 1 and "ne répond plus" in told[0]
            S.tick(cfg, told.append, now=200.0)                         # en pause : pas de nouvelle relance
            assert len(calls) == 3
            S.relancer = lambda c, n: calls.append(n) or up.update({n: True}) or True
            S.tick(cfg, told.append, now=100.0 + 700)                   # pause finie : relancé, et dit
            assert len(calls) == 4 and told[-1].endswith("est reparti.") and len(told) == 2
            S.tick(cfg, told.append, now=1000.0)
            assert len(calls) == 4 and len(told) == 2
            S._garde.clear()
            up["ollama"] = False                                        # panne courte : relancé du premier coup, rien de dit
            S.tick(cfg, told.append, now=2000.0)
            assert len(calls) == 5 and len(told) == 2
        finally:
            S.utiles, S.en_marche, S.relancer = saved
            S._garde.clear()
        states = S.etat(cfg)
        assert [s["nom"] for s in states] == ["ollama", "hermes", "outils", "comfyui"]
        assert states[0]["ok"] and states[0]["detail"] == "version 9.9" and states[3]["ok"]
        assert "ComfyUI" in S.text(states)

        # --- démarrage avec Windows ---
        assert "demarrage.pyw" in S.autostart_command() and (cfgmod.ROOT / "outils" / "demarrage.pyw").exists()
        if sys.platform != "win32":
            assert S.autostart() is None and S.autostart(True) is None
            assert tools.execute("services", {"action": "demarrage_windows", "actif": True}).startswith("ERREUR")

        # --- session et reprise ---
        cfgmod.DATA = tmp / "data37"
        S._session.clear()
        prev = S.ouvrir_session(now=1000.0, boot=500.0)
        assert prev == {"existe": False, "propre": True, "travail": None, "arret": 0.0, "redemarre": False}
        S.fermer_session()
        prev = S.ouvrir_session(now=2000.0, boot=500.0)                 # arrêt voulu : rien à reprendre
        assert prev["existe"] and prev["propre"] and S.notes_reprise(prev, cfg) == []
        S.travail_debut("projet", "ajoute un bouton Quitter", "morpion")
        S.battement(now=2100.0)
        seen = json.loads((cfgmod.DATA / "session.json").read_text(encoding="utf-8"))
        assert seen["propre"] is False and seen["travail"]["projet"] == "morpion"
        prev = S.ouvrir_session(now=5000.0, boot=4000.0)                # Windows a redémarré depuis le dernier battement
        assert prev["redemarre"] and not prev["propre"] and prev["travail"]["texte"] == "ajoute un bouton Quitter"
        notes = S.notes_reprise(prev, cfg)
        assert len(notes) == 1 and "Le PC a redémarré" in notes[0] and "morpion" in notes[0] and "reprends" in notes[0]
        assert S.a_reprendre()["projet"] == "morpion"
        order = direct.match("reprends", cfg)
        assert order is not None and (order.tool, order.args) == ("services", {"action": "reprendre"})
        assert direct.match("Oui, reprends le travail", cfg) is not None
        assert S.a_reprendre(now=time.time() + 25 * 3600) is None       # périmé au bout d'un jour
        assert direct.match("reprends", cfg) is None                    # plus rien à reprendre : phrase ordinaire
        S.travail_debut("hermes", "range mes factures")
        prev = S.ouvrir_session(now=6000.0, boot=4000.0)                # arrêt brutal sans redémarrage
        assert not prev["redemarre"] and "J'ai été arrêté" in S.notes_reprise(prev, cfg)[0]
        S.oublier_reprise()
        S.travail_debut("hermes", "x")
        S.travail_fin()
        prev = S.ouvrir_session(now=7000.0, boot=4000.0)                # travail fini avant l'arrêt : rien
        assert S.notes_reprise(prev, cfg) == []
        off = json.loads(json.dumps(cfg))
        off["services"]["reprise"] = False
        assert S.notes_reprise({"existe": True, "propre": False, "travail": {"texte": "x", "debut": time.time()}}, off) == []

        # un travail de projet est noté dans la session pendant qu'il tourne, effacé ensuite
        during = []
        saved_work = P._work
        P._work = lambda core, project, demande: during.append(dict(S._session["travail"])) or "fait"
        try:
            assert P.work(None, {"nom": "morpion"}, "ajoute un score") == "fait"
        finally:
            P._work = saved_work
        assert during[0]["genre"] == "projet" and during[0]["projet"] == "morpion" and S._session["travail"] is None

        # --- ordres à la voix ---
        for phrase, tool_name, args in [
                ("libère la carte graphique", "ressources", {"action": "liberer"}),
                ("Jarvis, état de la mémoire", "ressources", {"action": "etat"}),
                ("combien de mémoire il reste ?", "ressources", {"action": "etat"}),
                ("est-ce que tout tourne ?", "services", {"action": "etat"}),
                ("relance les services", "services", {"action": "relancer"}),
                ("démarre avec Windows", "services", {"action": "demarrage_windows", "actif": True}),
                ("ne démarre plus avec Windows", "services", {"action": "demarrage_windows", "actif": False})]:
            order = direct.match(phrase, cfg)
            assert order is not None and (order.tool, order.args) == (tool_name, args), phrase
        assert direct.match("libère de la place sur le disque", cfg) is None
        saved_cfg = tools.runtime.config
        tools.runtime.config = cfg
        try:
            out = tools.execute("ressources", {"action": "etat"})
            assert "Mémoire vive" in out and "ComfyUI" in out
            out = tools.execute("services", {"action": "etat"})
            assert "Ollama (modèles locaux) : version 9.9" in out
            assert tools.execute("services", {"action": "relancer", "nom": "truc"}).startswith("ERREUR")
            assert "aucun travail interrompu" in tools.execute("services", {"action": "reprendre"}) \
                or tools.execute("services", {"action": "reprendre"}).startswith("ERREUR")
        finally:
            tools.runtime.config = saved_cfg
        assert "ressources" in tools.TOOLS and "services" in tools.TOOLS and len(tools.TOOLS) >= 88

        # --- fenêtre : onglet Système ---
        from jarvis.hud import Hud
        from jarvis.core import Core
        hud = Hud(Core(cfg))
        sysd = hud.get("/systeme", {})
        assert sysd["ram"]["total"] > 0 and [s["nom"] for s in sysd["services"]][0] == "ollama" and sysd["partage"] is True
        assert "data-p=\"systeme\"" in (cfgmod.ROOT / "jarvis" / "hud.html").read_text(encoding="utf-8")

        # --- validation : coupure d'Internet dans le programme, la machine reste joignable ---
        import requests
        with V.HorsLigne() as net:
            assert requests.get(url + "/api/version", timeout=5).json()["version"] == "9.9"
            try:
                requests.get("https://example.com", timeout=5)
                raise AssertionError("la coupure ne coupe pas")
            except requests.RequestException:
                pass
            assert net.refus
        assert os.environ.get("HF_HUB_OFFLINE") is None
        assert len([n for n in dir(V) if re.fullmatch(r"e\d\d_\w+", n)]) == 17
        try:
            V.modele_pret(far)
            raise AssertionError("modèle dit prêt alors qu'Ollama est injoignable")
        except V.NonEssaye:
            pass
    finally:
        server.shutdown()
        server.server_close()
        cfgmod.DATA = saved_data
        S._session.clear()
        R.dernier.clear()
        R._alertes.clear()
        R._smi_cache.update(saved_cache)




def test_menu_mode_model_and_adoption():
    """Après la 0.37 : le local et les modèles déjà dans Ollama sont repris d'office ; mode et modèle se
    choisissent d'un clic (clic droit sur Jarvis), sans toucher à config.yaml."""
    import json
    from jarvis import core as coremod, local
    data = cfgmod.DATA
    home = tmp / "retour_local"
    (home / "journal").mkdir(parents=True, exist_ok=True)        # installation qui a déjà servi
    cfgmod.DATA = home
    saved_prog, local.program = local.program, lambda: None
    saved_cfg = tools.runtime.config
    try:
        with sans_ollama():
            assert cfgmod.load_config()["cerveau"]["fournisseur"] == "forfait"   # sans Ollama : forfait
        mine = "huihui_ai/qwen3-abliterated:14b"
        with FakeOllama(models=["nomic-embed-text:latest", mine + "-64k", mine]) as fake:
            c = cfgmod.load_config()                    # Ollama a un modèle : local repris, « forfait » gardé revu
            assert c["cerveau"]["fournisseur"] == "ollama"
            assert cfgmod.profile(c)["modele"] == mine and cfgmod.profile(c, "abliterated")["modele"] == mine
            assert local.check(c)["ok"]
            saved = coremod.make_brain
            core = coremod.Core(c)
            try:
                assert type(core.brain).__name__ == "OllamaBrain" and core.mode() == "ollama"
                assert core.local_models() == [mine]
                out = core.set_mode("mixte")
                assert out.startswith("C'est fait : je tourne en mixte") and type(core.brain).__name__ == "MixteBrain", out
                assert cfgmod.load_config()["cerveau"]["fournisseur"] == "mixte"         # gardé au prochain lancement
                assert core.set_mode("ollama").startswith("C'est fait : je tourne en local") and type(core.brain).__name__ == "OllamaBrain"
                fake.models.append("gemma4:12b")
                assert core.local_models() == [mine, "gemma4:12b"]
                assert core.set_model("gemma4:12b") == "Modèle gemma4:12b (profil generaliste)." and core.brain.model == "gemma4:12b"
                assert cfgmod.profile(cfgmod.load_config())["modele"] == "gemma4:12b"
                assert core.set_model("absent:1b").startswith("ERREUR")
                coremod.make_brain = lambda config, on_tool=None: FakeBrain()
                assert core.set_mode("forfait") == "C'est fait : je passe par Claude, le forfait." and core.mode() == "forfait"
            finally:
                coremod.make_brain = saved
        with FakeOllama(up=False):                      # Ollama arrêté : on ne quitte pas ce qui marche
            out = core.set_mode("ollama")
            assert out.startswith("ERREUR") and "je ne change rien" in out and core.mode() == "forfait"
    finally:
        local.program = saved_prog
        cfgmod.DATA = data
        tools.runtime.config = saved_cfg
        tools.runtime.core = None


def test_conversation_gros_0_38():
    """0.38 : réponses développées d'origine, bascule à la voix, outils choisis pour le modèle local (la fenêtre
    ne déborde plus), réponse locale en flux, téléchargement tolérant, profil « gros » mesuré et choisi."""
    import copy
    import json
    import requests
    from jarvis import direct
    from jarvis.brain import MixteBrain, style_of, system_prompt
    from jarvis.tools import registry
    cfg = copy.deepcopy(CONFIG)
    cfg["assistant"]["reponses"] = "conversation"        # config.yaml de JB : « bref » depuis la 0.43
    # --- style des réponses
    assert cfgmod.DEFAULTS["assistant"]["reponses"] == "conversation" and style_of(cfg) == "conversation"
    talk = system_prompt(cfg)
    assert "COMMENT TU PARLES" in talk and "trente mots" not in talk and "réponds-y" in talk
    cfg["assistant"]["reponses"] = "bref"
    short = system_prompt(cfg)
    assert "RÈGLE PRINCIPALE" in short and "trente mots au plus" in short and "COMMENT TU PARLES" not in short
    assert "telecharger" in talk and "telecharger" in short
    m = lambda t: direct.match(t, CONFIG)
    for said in ("Réponds plus longuement", "Jarvis, développe tes réponses s'il te plaît", "tes réponses sont trop courtes",
                 "sois plus bavarde", "parle-moi normalement"):
        o = m(said)
        assert o and o.kind == "style_long" and o.args["valeur"] == "conversation" and o.verbatim, said
    for said in ("Sois bref", "sois brève", "fais court", "réponds plus court", "tu parles trop longuement"):
        o = m(said)
        assert o and o.kind == "style_bref" and o.args["valeur"] == "bref", said
    assert m("fais court-circuiter la lampe") is None and m("développe une application de factures") is None
    o = m("installe le gros modèle")
    assert o and o.tool == "profil_modele" and o.args == {"action": "installer_gros"}

    class Brainless:
        refreshed = 0
        def refresh_system(self): Brainless.refreshed += 1
    from jarvis.core import Core
    core = Core.__new__(Core)
    import threading
    core.config, core.brain, core.lock = cfg, Brainless(), threading.RLock()
    saved_core, saved_cfg, data = tools.runtime.core, tools.runtime.config, cfgmod.DATA
    with tempfile.TemporaryDirectory() as d:
        cfgmod.DATA = Path(d)
        tools.runtime.core, tools.runtime.config = core, cfg
        try:
            out = tools.execute("reglages", {"action": "changer", "reglage": "reponses", "valeur": "conversation"})
            assert out.startswith("D'accord, je réponds plus longuement") and cfg["assistant"]["reponses"] == "conversation"
            assert Brainless.refreshed == 1
            assert json.loads((Path(d) / "reglages_voix.json").read_text(encoding="utf-8"))["assistant"]["reponses"] == "conversation"
            assert tools.execute("reglages", {"action": "changer", "reglage": "reponses", "valeur": "bref"}) == "D'accord, je fais court."
            assert cfg["assistant"]["reponses"] == "bref"
        finally:
            tools.runtime.core, tools.runtime.config, cfgmod.DATA = saved_core, saved_cfg, data
    # la voix : tout est dit en conversation, trois phrases en bref
    from jarvis.__main__ import VoiceChannel
    vc = VoiceChannel.__new__(VoiceChannel)
    vc.core = B(config={"voix": {"phrases_max": 3}, "assistant": {"reponses": "conversation"}})
    assert vc._limit("quel temps fait-il") == 5          # 0.43 : 5 phrases dites au plus, même en conversation
    vc.core.config["assistant"]["reponses"] = "bref"
    assert vc._limit("quel temps fait-il") == 3 and vc._limit("explique-moi la marée") == 0

    # --- outils choisis pour le modèle local
    everything = sum(registry._weight(n) for n in registry.TOOLS)
    assert everything > 40000                                   # d'où le débordement d'une fenêtre de 16 000 jetons
    assert registry.pick("bonjour", everything + 1) is None     # tout tient : tout est donné
    base = registry.pick("pourquoi le ciel est bleu", 24000)
    assert {"telecharger", "chercher_web", "ouvrir_application", "lire_page_web"} <= base and "tele" not in base
    assert "tele" not in registry.pick("télécharge-moi le manuel en PDF", 24000)
    assert "tele" in registry.pick("mets la télé sur la une", 24000)
    assert {"envoyer_email", "contacts"} <= registry.pick("envoie un mail à Claire", 24000)
    assert "creer" in registry.pick("génère une image de chat", 24000)
    assert sum(registry._weight(n) for n in registry.pick("copie ce fichier, envoie un mail, génère une image, "
                                                           "clique sur le bouton du site", 24000)) <= 24000
    kept = registry.pick("bonjour", 24000, keep=["tele", "marees"])
    assert {"tele", "marees"} <= kept

    sent = []

    class R:
        status_code = 200
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    replies = [{"message": {"role": "assistant", "content": "", "tool_calls": [
                   {"function": {"name": "tele", "arguments": {"action": "inconnue"}}}]}, "prompt_eval_count": 9000},
               {"message": {"role": "assistant", "content": "Je ne le trouve pas."}}]
    orig = requests.post
    from jarvis import ressources as _res                   # pas de choix de modèle d'après la vraie carte du PC
    real_choice = _res.choix_modele
    _res.choix_modele = lambda config, model, ctx: {"modele": model, "contexte": ctx, "carte": True, "raison": ""}
    # seuls les appels de conversation comptent : sur un PC où Ollama tourne, le choix du modèle peut en décharger un
    # (ni le préchauffage qu'un essai précédent a pu laisser tourner en fond : il envoie le seul message « ok »)
    mine = lambda url, kw: url.endswith("/api/chat") and kw["json"]["messages"][-1].get("content") != "ok"
    requests.post = lambda url, **kw: ((sent.append(copy.deepcopy(kw["json"])), R(replies.pop(0)))[1]
                                       if mine(url, kw) else R({"message": {"role": "assistant", "content": ""}}))
    saved_choose = OllamaBrain._choose
    OllamaBrain._choose = lambda self: ""          # le modèle et la fenêtre du profil, quelle que soit la carte du PC
    try:
        ob = OllamaBrain({**CONFIG, "assistant": {**CONFIG["assistant"], "reponses": "conversation"}})
        assert "COMMENT TU PARLES" in ob.system
        huge = "x" * 60000                       # 21/12 : plus que la fenêtre de 16384 jetons
        ob.messages += [{"role": "user", "content": huge}, {"role": "assistant", "content": "vieux"},
                        {"role": "user", "content": "récent"}, {"role": "assistant", "content": "oui"}]
        assert ob.ask("télécharge le manuel") == "Je ne le trouve pas."
        names = [t["function"]["name"] for t in sent[0]["tools"]]
        assert "telecharger" in names and "tele" not in names and len(names) < len(tools.TOOLS)
        assert len(json.dumps(sent[0]["tools"], ensure_ascii=False)) < 16384 * 3 * 0.6
        assert all(huge not in str(m.get("content")) for m in sent[0]["messages"])         # le plus vieux est retiré
        assert sent[0]["messages"][0]["role"] == "system" and sent[0]["messages"][1]["content"].endswith("]\nrécent")    # 0.45 : résumé devant
        assert "tele" in [t["function"]["name"] for t in sent[1]["tools"]]      # outil appelé de mémoire : décrit ensuite
        assert sent[0]["stream"] is False and ob.ratio < 3.0                    # estimation corrigée d'après Ollama
        # consigne refaite sans perdre la conversation
        ob.config = copy.deepcopy(CONFIG)
        ob.config["assistant"]["reponses"] = "bref"
        n = len(ob.messages)
        ob.refresh_system()
        assert "RÈGLE PRINCIPALE" in ob.messages[0]["content"] and len(ob.messages) == n
        # un résultat d'outil énorme ne remplit pas la fenêtre
        registry.TOOLS["essai_long_038"] = registry.Tool("essai_long_038", "essai", {}, [], lambda: "y" * 90000)
        replies[:] = [{"message": {"role": "assistant", "content": "", "tool_calls": [
                          {"function": {"name": "essai_long_038", "arguments": {}}}]}},
                      {"message": {"role": "assistant", "content": "Lu."}}]
        ob2 = OllamaBrain(CONFIG)
        assert ob2.ask("lis") == "Lu." and len(ob2.messages[-2]["content"]) < 20000 and "suite coupée" in ob2.messages[-2]["content"]
        del registry.TOOLS["essai_long_038"]

        # réponse au fil de l'écriture
        class Stream:
            status_code = 200
            def iter_lines(self):
                for part in ("Bonjour JB. ", "Je pense que la Bretagne ", "te plaira."):
                    yield json.dumps({"message": {"role": "assistant", "content": part}}).encode()
                yield b""
                yield json.dumps({"message": {"role": "assistant", "content": ""}, "done": True,
                                  "prompt_eval_count": 7000}).encode()
            def close(self): Stream.closed = True
        kws = []
        requests.post = lambda url, **kw: (kws.append(kw), Stream())[1] if mine(url, kw) else R({})
        ob3, heard = OllamaBrain(CONFIG), []
        ob3.on_text = heard.append
        assert ob3.ask("Bretagne ou Alpes ?") == "Bonjour JB. Je pense que la Bretagne te plaira."
        assert heard == ["Bonjour JB. ", "Je pense que la Bretagne ", "te plaira."] and Stream.closed
        assert kws[0]["stream"] is True and kws[0]["json"]["stream"] is True
        # mixte : la règle locale survit à un changement de style
        mb = MixteBrain(copy.deepcopy(CONFIG), local=OllamaBrain(CONFIG), strong_factory=lambda: None)
        mb.refresh_system()
        assert "DÉLÉGUER" in mb.local.system.upper() or mb.local.suffix in mb.local.system
    finally:
        OllamaBrain._choose = saved_choose
        requests.post = orig
        _res.choix_modele = real_choice

    # --- téléchargement : une page donne ses fichiers, un fichier est gardé
    class Get:
        def __init__(self, url, headers, body): self.url, self.headers, self.body = url, headers, body
        text = property(lambda self: self.body.decode())
        def raise_for_status(self): pass
        def iter_content(self, n): yield self.body
        def __enter__(self): return self
        def __exit__(self, *a): pass
    page = b'<a href="/docs/manuel.pdf">Manuel</a> <a href="apropos.html">x</a> <a href="https://cdn.exemple.fr/pilote.zip">z</a>'
    answers = {"https://exemple.fr/support": Get("https://exemple.fr/support", {"content-type": "text/html; charset=utf-8"}, page),
               "https://exemple.fr/docs/manuel.pdf": Get("https://exemple.fr/docs/manuel.pdf", {"content-type": "application/pdf"}, b"%PDF-1.7 essai"),
               "https://exemple.fr/get?id=3": Get("https://exemple.fr/get?id=3", {"content-type": "application/pdf"}, b"%PDF"),
               "https://exemple.fr/vide.pdf": Get("https://exemple.fr/vide.pdf", {"content-type": "application/pdf"}, b"")}
    saved_get = requests.get
    requests.get = lambda url, **kw: answers[url]
    try:
        with tempfile.TemporaryDirectory() as d:
            out = pc.telecharger("exemple.fr/support", d)
            assert out.startswith("ERREUR : cette adresse est une page web") and "https://exemple.fr/docs/manuel.pdf" in out
            assert "https://cdn.exemple.fr/pilote.zip" in out and "apropos" not in out and not os.listdir(d)
            out = pc.telecharger("https://exemple.fr/docs/manuel.pdf", d)
            assert out.startswith("Téléchargé") and (Path(d) / "manuel.pdf").read_bytes() == b"%PDF-1.7 essai"
            assert pc.telecharger("https://exemple.fr/get?id=3", d, nom="notice").startswith("Téléchargé")
            assert (Path(d) / "notice.pdf").exists()
            assert pc.telecharger("https://exemple.fr/vide.pdf", d).startswith("ERREUR") and not (Path(d) / "vide.pdf").exists()
    finally:
        requests.get = saved_get

    # --- profil « gros » : présent, à la demande, choisi d'après les mesures
    gros = cfgmod.profile(CONFIG, "gros")
    assert (gros["modele"] == "gemma4:26b-a4b-it-qat" or "30b" in gros["modele"]) and gros["delai_max"] == 240   # adopté s'il est installé and pc.find_profile(CONFIG, "le gros modèle") == "gros"
    assert pc.find_profile(CONFIG, "puissant") == "gros" and pc.find_profile(CONFIG, "rapide") == "rapide"
    import yaml
    ROOT = Path(__file__).resolve().parent.parent
    plan = yaml.safe_load((ROOT / "outils" / "modeles-candidats.yaml").read_text(encoding="utf-8"))
    assert [c["modele"] for c in plan["candidats"]["gros"]][0] == "gemma4:26b-a4b-it-qat" and plan["debit_min"] == 12
    sys.path.insert(0, str(ROOT / "outils"))
    import installer_local
    res = [{"profil": "gros", "modele": "a:27b", "ok": True, "outil": True, "debit": 6.0},
           {"profil": "gros", "modele": "b:26b", "ok": True, "outil": False, "debit": 40.0},
           {"profil": "gros", "modele": "c:27b", "ok": True, "outil": True, "debit": 31.0},
           {"profil": "gros", "modele": "d:27b", "ok": False}]
    best, why = installer_local.choose(res, "gros", 12)
    assert best["modele"] == "c:27b" and "au-dessus" in why
    best, why = installer_local.choose(res[:2], "gros", 12)
    assert best["modele"] == "a:27b" and "lent" in why
    assert installer_local.choose(res[3:], "gros", 12)[0] is None
    bat = (ROOT / "Installer-gros-modele.bat").read_bytes()
    assert b"outils\\meilleur_modele.py" in bat and b"\r\n" in bat and bat.isascii()      # 0.45 : règle et compare, puis garde


def test_mode_muet_0_41():
    """0.41 : voix coupée d'un mot, d'une touche ou d'un clic ; elle écoute toujours et répond par écrit, en grand."""
    import copy
    import threading
    from jarvis import direct
    from jarvis.core import Core
    from jarvis.voice import Speaker
    from jarvis.widget import Lecture
    m = lambda t: direct.match(t, CONFIG)
    for said in ("mode muet", "Jarvis, coupe la voix", "réponds par écrit", "passe en mode silencieux", "ne parle plus",
                 "tais-toi et écris", "mets-toi en muet"):
        o = m(said)
        assert o and o.kind == "muet_oui" and o.args == {"action": "changer", "reglage": "muet", "valeur": "oui"}, said
    for said in ("reparle", "remets la voix", "parle-moi", "mode voix", "tu peux reparler", "réponds à voix haute"):
        o = m(said)
        assert o and o.kind == "muet_non" and o.args["valeur"] == "non", said
    assert m("parle plus fort").kind == "voix_fort" and m("coupe le son").kind == "muet"      # le volume de Windows
    assert m("écris un mail à Claire") is None and m("silence") is None
    assert cfgmod.DEFAULTS["voix"]["muet"] is False and cfgmod.DEFAULTS["voix"]["raccourci_muet"] == "ctrl+alt+m"

    cfg = copy.deepcopy(CONFIG)
    core = Core.__new__(Core)
    core.config, core.lock, core.observers, seen, stopped = cfg, threading.RLock(), [], [], []
    core.observers.append(lambda kind, text: seen.append((kind, text)))
    core.on_mute = [stopped.append]
    from jarvis.core import Channel
    core.default, core.extra_notifiers = Channel(), []
    saved_core, saved_cfg, data = tools.runtime.core, tools.runtime.config, cfgmod.DATA
    with tempfile.TemporaryDirectory() as d:
        cfgmod.DATA = Path(d)
        tools.runtime.core, tools.runtime.config = core, cfg
        try:
            out = tools.execute("reglages", {"action": "changer", "reglage": "muet", "valeur": "oui"})
            assert out.startswith("Voix coupée") and core.muted() and stopped == [True] and ("muet", "1") in seen
            assert json.loads((Path(d) / "reglages_voix.json").read_text(encoding="utf-8"))["voix"]["muet"] is True
            sp, played = Speaker(cfg["voix"]), []
            sp._edge = played.append
            sp._sapi_say = played.append
            sp._clip = lambda text: (text, False)
            sp._play = played.append
            sp.say("Tu ne dois pas m'entendre.")
            assert sp.say_stream(iter(["Une phrase. ", "Une autre phrase."])) == 0 and played == []
            assert core.set_mute(None, announce=True) == "Je te reparle." and not core.muted()      # bascule (raccourci, menu)
            assert seen[-1] == ("notification", "Je te reparle.") and ("muet", "") in seen
            sp.say("Là, oui.")
            assert played == ["Là, oui."]
            assert tools.execute("reglages", {"action": "changer", "reglage": "muet", "valeur": "non"}) == "Je te reparle."
        finally:
            tools.runtime.core, tools.runtime.config, cfgmod.DATA = saved_core, saved_cfg, data
    assert Lecture.linger("court") == 12.0 and 40 < Lecture.linger("x" * 600) < 70 and Lecture.linger("x" * 9000) == 240.0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
    print("TOUS LES TESTS PASSENT")
