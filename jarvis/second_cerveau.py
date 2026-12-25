"""Second cerveau (0.40) : retrouver ce que Jarvis sait, classé, par les mots ET par le sens.

- Base SQLite data/cerveau.db : faits retenus (memoire.json), résumés des journées, bilans, conversations, échanges
  du journal. Plein texte FTS5 classé par bm25 (accents ignorés, préfixes). Mise à jour incrémentale (empreinte
  par passage), quelques millisecondes quand rien n'a changé.
- Recherche par le sens : vecteurs locaux par Ollama (bge-m3 : multilingue, bon en français, 1,2 Go ; calculés en
  fond, jamais pendant une demande), fusion des deux classements (RRF). Sans le modèle : plein texte seul.
- Fiche « personnes et projets » (data/fiches_personnes.json) tenue d'après les faits retenus, les contacts et les
  projets : glissée avant une question qui nomme quelqu'un ou un projet connu.
L'index des documents du PC (data/index.db) est interrogé en plus (tools/index.py)."""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import struct
import threading
import time
import unicodedata
from pathlib import Path

from . import config as _config

MODELE = "bge-m3"
DB: Path | None = None              # remplacé dans les tests
FICHES: Path | None = None
MAJ_S = 120                         # au plus une relecture des sources toutes les deux minutes
SENS_MIN = 0.60                     # ressemblance minimale (cosinus) pour un souvenir « par le sens »
_lock = threading.RLock()
_etat = {"maj": 0.0, "sens": None, "fond": False, "matrice": None}
_reveil = threading.Event()         # un échange vient d'avoir lieu : l'index sera relu au calme


def _plain(text: str) -> str:
    s = str(text or "").lower().replace("œ", "oe").replace("æ", "ae")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _db() -> Path:
    return DB or _config.DATA / "cerveau.db"


def _fiches_path() -> Path:
    return FICHES or _config.DATA / "fiches_personnes.json"


def _open() -> sqlite3.Connection:
    p = _db()
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(p), timeout=10, check_same_thread=False)
    with contextlib.suppress(sqlite3.Error):
        c.execute("PRAGMA journal_mode=WAL")            # 0.45 : lire pendant que le fil de fond écrit
    c.execute("CREATE TABLE IF NOT EXISTS docs (id INTEGER PRIMARY KEY, source TEXT, ref TEXT UNIQUE, jour TEXT, "
              "texte TEXT, empreinte TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS vecteurs (id INTEGER PRIMARY KEY, modele TEXT, v BLOB)")
    c.execute("CREATE TABLE IF NOT EXISTS meta (cle TEXT PRIMARY KEY, valeur TEXT)")
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'plein'").fetchone():
        c.execute("CREATE VIRTUAL TABLE plein USING fts5(texte, tokenize = 'unicode61 remove_diacritics 2')")
    c.commit()
    return c


# --------------------------------------------------------------------------- sources
def sources() -> list[tuple[str, str, str, str]]:
    """(source, ref unique, jour AAAA-MM-JJ, texte) de tout ce qui est su."""
    out = []
    try:
        from .tools.extras import load_facts
        for i, f in enumerate(load_facts()):
            out.append(("fait", "fait:" + hashlib.sha1(f["texte"].encode()).hexdigest()[:16], f["date"], f["texte"]))
    except Exception:
        pass
    for folder, src in ((_config.DATA / "resumes", "resume"), (_config.DATA / "bilans", "bilan")):
        for path in sorted(folder.glob("*.md")) if folder.exists() else []:
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for n, ln in enumerate(lines):
                ln = ln.strip().lstrip("-# ").strip()
                if len(ln) > 8:
                    out.append((src, f"{src}:{path.stem}:{n}", path.stem[:10], ln[:1500]))
    conv = _config.DATA / "conversations"
    for path in sorted(conv.glob("*.json")) if conv.exists() else []:
        if path.name == "etat.json":
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for n, m in enumerate(data.get("messages") or []):
            r, t = m.get("r"), str(m.get("t") or "")
            if r in ("vous", "jarvis", "user", "assistant", "moi", "elle") and 12 <= len(t) and not t.startswith("["):
                out.append(("conversation", f"conv:{path.stem}:{n}", str(m.get("h", ""))[:10],
                            ("lui : " if r in ("vous", "user", "moi") else "elle : ") + t[:1500]))
    try:
        lines = (_config.DATA / "journal.log").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for ln in lines:
        m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) \[(vous|jarvis)\] (.*)", ln)
        if m and not m[4].startswith("[") and len(m[4]) >= 12:
            out.append(("journal", f"journal:{m[1]} {m[2]}:{m[3]}", m[1],
                        ("lui : " if m[3] == "vous" else "elle : ") + m[4][:1500]))
    seen: dict[str, int] = {}
    uniq = []
    for src, ref, jour, texte in out:                       # même seconde, même fait répété : références distinctes
        n = seen.get(ref, 0)
        seen[ref] = n + 1
        uniq.append((src, ref if not n else f"{ref}#{n}", jour, texte))
    return uniq


def mettre_a_jour(force: bool = False) -> int:
    """Ajoute, change ou retire ce qui a bougé. Renvoie le nombre de passages modifiés."""
    if not force and time.time() - _etat["maj"] < MAJ_S:
        return 0
    _etat["maj"] = time.time()
    items = sources()
    with _lock, contextlib.closing(_open()) as c:
        old = {ref: (i, emp) for i, ref, emp in c.execute("SELECT id, ref, empreinte FROM docs")}
        n, vus = 0, set()
        for src, ref, jour, texte in items:
            emp = hashlib.sha1(texte.encode()).hexdigest()[:16]
            vus.add(ref)
            got = old.get(ref)
            if got and got[1] == emp:
                continue
            if got:
                c.execute("DELETE FROM plein WHERE rowid = ?", (got[0],))
                c.execute("DELETE FROM vecteurs WHERE id = ?", (got[0],))
                c.execute("UPDATE docs SET texte = ?, jour = ?, empreinte = ? WHERE id = ?", (texte, jour, emp, got[0]))
                i = got[0]
            else:
                i = c.execute("INSERT INTO docs (source, ref, jour, texte, empreinte) VALUES (?,?,?,?,?)",
                              (src, ref, jour, texte, emp)).lastrowid
            c.execute("INSERT INTO plein (rowid, texte) VALUES (?, ?)", (i, texte))
            n += 1
        for ref, (i, _) in old.items():
            if ref not in vus:
                c.execute("DELETE FROM plein WHERE rowid = ?", (i,))
                c.execute("DELETE FROM vecteurs WHERE id = ?", (i,))
                c.execute("DELETE FROM docs WHERE id = ?", (i,))
                n += 1
        c.commit()
    if n:
        _etat["matrice"] = None
        try:
            construire_fiches()
        except Exception as e:
            print(f"[second cerveau] fiches : {e}")
    return n


# --------------------------------------------------------------------------- plein texte
STOP = set("les des une que qui quoi est sur pour pas par avec dans mon mes ton tes son ses nos vos leur aux moi toi lui "
           "elle nous vous ils elles sais sait dit dire sujet propos quel quelle quand comment deja etait cette ces tout "
           "tous plus jarvis fais faire peux veux est-ce estce rappelle souviens souvenir".split())


def termes(q: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+", _plain(q))
    return [w for w in found if len(w) > 2 and w not in STOP] or [w for w in found if len(w) > 1]


def plein_texte(q: str, limite: int = 10) -> list[dict]:
    ts = termes(q)
    if not ts:
        return []
    quoted = [f'"{t}" *' for t in ts]
    with contextlib.closing(_open()) as c:
        for expr in dict.fromkeys((" AND ".join(quoted), " OR ".join(quoted))):
            try:
                rows = c.execute("SELECT d.id, d.source, d.jour, d.texte, bm25(plein) FROM plein JOIN docs d ON d.id = plein.rowid "
                                 "WHERE plein MATCH ? ORDER BY bm25(plein), d.jour DESC LIMIT ?", (expr, limite)).fetchall()
            except sqlite3.OperationalError:
                rows = []
            if rows:
                return [{"id": i, "source": s, "jour": j, "texte": t, "score": -b} for i, s, j, t, b in rows]
    return []


# --------------------------------------------------------------------------- sens (vecteurs locaux)
def _ollama() -> str:
    try:
        from . import local
        from .tools.registry import runtime
        return local.base(runtime.config).rstrip("/")
    except Exception:
        return "http://127.0.0.1:11434"


def sens_disponible(rafraichir: bool = False) -> bool:
    if _etat["sens"] is not None and not rafraichir:
        return _etat["sens"]
    try:
        import requests
        tags = requests.get(_ollama() + "/api/tags", timeout=1.5).json().get("models", [])
        _etat["sens"] = any(str(m.get("name", "")).split(":")[0] == MODELE for m in tags)
    except Exception:
        _etat["sens"] = False
    return _etat["sens"]


def vecteurs(textes: list[str], timeout: float = 30.0) -> list[list[float]] | None:
    import requests
    try:
        r = requests.post(_ollama() + "/api/embed", timeout=timeout,
                          json={"model": MODELE, "input": textes, "keep_alive": "10m",
                                "options": {"num_gpu": 0}})   # sur le processeur : la carte reste au modèle qui parle
        r.raise_for_status()
        return r.json().get("embeddings")
    except Exception:
        return None


def _pack(v: list[float]) -> bytes:
    return struct.pack(f"{len(v)}f", *v)


def calculer_vecteurs(lot: int = 32, budget: float = 120.0, pause=lambda: None) -> int:
    """En fond : calcule les vecteurs manquants (par lots). Renvoie combien ont été faits."""
    if not sens_disponible():
        return 0
    t0, fait = time.time(), 0
    while time.time() - t0 < budget:
        with _lock, contextlib.closing(_open()) as c:
            rows = c.execute("SELECT d.id, d.texte FROM docs d LEFT JOIN vecteurs v ON v.id = d.id AND v.modele = ? "
                             "WHERE v.id IS NULL ORDER BY d.jour DESC LIMIT ?", (MODELE, lot)).fetchall()
        if not rows:
            break
        vs = vecteurs([t[:2000] for _, t in rows], timeout=180.0)       # premier lot : chargement du modèle
        if not vs or len(vs) != len(rows):
            break
        with _lock, contextlib.closing(_open()) as c:
            c.executemany("INSERT OR REPLACE INTO vecteurs (id, modele, v) VALUES (?,?,?)",
                          [(i, MODELE, _pack(v)) for (i, _), v in zip(rows, vs)])
            c.commit()
        fait += len(rows)
        _etat["matrice"] = None
        pause()
    return fait


def nb_vecteurs() -> int:
    if _etat.get("nbv_t", 0) > time.time() - 60:
        return _etat["nbv"]
    try:
        with _lock, contextlib.closing(_open()) as c:
            n = c.execute("SELECT COUNT(*) FROM vecteurs WHERE modele = ?", (MODELE,)).fetchone()[0]
    except sqlite3.Error:
        n = 0
    _etat.update(nbv=n, nbv_t=time.time())
    return n


def par_le_sens(q: str, limite: int = 10, timeout: float = 1.5) -> list[dict]:
    if not sens_disponible() or not nb_vecteurs():
        return []
    vq = vecteurs([q], timeout=timeout)
    if not vq:
        return []
    import numpy as np
    rows, m = _matrice()
    if not rows:
        return []
    qv = np.asarray(vq[0], dtype=np.float32)
    if m.shape[1] != qv.shape[0]:
        return []
    sims = (m @ qv) / (np.linalg.norm(qv) + 1e-9)
    best = np.argsort(-sims)[:limite]
    return [{"id": rows[i][0], "source": rows[i][1], "jour": rows[i][2], "texte": rows[i][3], "score": float(sims[i])}
            for i in best]


def _matrice() -> tuple[list, object]:
    """Tous les vecteurs, gardés en mémoire (0.45 : relus de la base à chaque question avant). Refaits si l'index bouge."""
    if _etat["matrice"] is None:
        import numpy as np
        with contextlib.closing(_open()) as c:
            rows = c.execute("SELECT d.id, d.source, d.jour, d.texte, v.v FROM vecteurs v JOIN docs d ON d.id = v.id "
                             "WHERE v.modele = ?", (MODELE,)).fetchall()
        m = (np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float32).reshape(len(rows), -1).copy() if rows
             else np.zeros((0, 1), dtype=np.float32))
        m /= np.linalg.norm(m, axis=1, keepdims=True) + 1e-9
        _etat["matrice"] = ([r[:4] for r in rows], m)
    return _etat["matrice"]


def chercher(q: str, limite: int = 8, sens: bool = True, timeout: float = 1.5) -> list[dict]:
    """Recherche hybride : plein texte (bm25) + sens (cosinus), fusionnés par rangs réciproques (RRF)."""
    mettre_a_jour()
    a = plein_texte(q, 20)
    b = [x for x in par_le_sens(q, 20, timeout) if x["score"] >= SENS_MIN] if sens else []
    fusion: dict[int, dict] = {}
    for liste, nom in ((a, "mots"), (b, "sens")):
        for rang, x in enumerate(liste):
            e = fusion.setdefault(x["id"], {**x, "rrf": 0.0, "par": []})
            e["rrf"] += 1.0 / (60 + rang)
            e["par"].append(nom)
    out, vus = [], set()
    for x in sorted(fusion.values(), key=lambda x: (-x["rrf"], [-ord(ch) for ch in x["jour"] or ""])):
        k = re.sub(r"\W+", " ", _plain(x["texte"]))[:160]
        if k in vus:                                        # même phrase dans le journal et la conversation
            continue
        vus.add(k)
        out.append(x)
    return out[:limite]


# --------------------------------------------------------------------------- personnes et projets
NON_NOMS = set("JB Jarvis Claude Ollama Windows Le La Les Un Une Il Elle Ils Elles Je Tu On Nous Vous Ce Cette Ces "
               "Son Sa Ses Mon Ma Mes Pour Par Avec Dans Sur Et Ou Mais Quand Comme Si Pas Lundi Mardi Mercredi Jeudi "
               "Vendredi Samedi Dimanche IA PC GPU Qwen ComfyUI Comfy Studio Demande Projet Rappel".split())


def construire_fiches() -> dict:
    """{nom: {"genre": personne|projet, "faits": [...], "contact": "..."}} d'après les faits retenus, contacts, projets."""
    from .tools.extras import load_facts
    fiches: dict[str, dict] = {}

    def fiche(nom: str, genre: str) -> dict:
        return fiches.setdefault(nom, {"genre": genre, "faits": [], "contact": ""})
    try:
        for c in json.loads((_config.DATA / "contacts.json").read_text(encoding="utf-8")):
            nom = str(c.get("nom") or c.get("name") or "").strip()
            if nom:
                fiche(nom, "personne")["contact"] = ", ".join(f"{k} {v}" for k, v in c.items() if v and k not in ("nom", "name"))
    except (OSError, ValueError, AttributeError):
        pass
    try:
        from . import projets
        for p in projets.listing():
            fiche(p["nom"], "projet")
    except Exception:
        pass
    for f in load_facts():
        texte, cat = f["texte"], f.get("categorie", "")
        noms = {m[2] for m in re.finditer(r"(?:\b([a-zà-ÿ][\w']*)[ '’])?\b([A-ZÉÈ][a-zéèêëàâîïôûüç]+(?:[ -][A-ZÉÈ][a-zéèêëàâîïôûüç]+)?)", texte)
                if _plain(m[1] or "") not in _LIEU}          # « habite à Caen » : un lieu, pas une personne (0.45)
        for nom in fiches:
            if re.search(rf"\b{re.escape(_plain(nom))}\b", _plain(texte)):
                noms.add(nom)
        for nom in noms:
            if nom in NON_NOMS or nom.split()[0] in NON_NOMS:
                continue
            if nom not in fiches and cat not in ("personne", "projet"):
                continue                                     # un mot à majuscule quelconque : pas une fiche
            fi = fiche(nom, fiches.get(nom, {}).get("genre") or ("projet" if cat == "projet" else "personne"))
            if texte not in fi["faits"]:
                fi["faits"].append(texte)
    try:
        _fiches_path().write_text(json.dumps(fiches, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    return fiches


def fiches() -> dict:
    try:
        d = json.loads(_fiches_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def fiches_pour(texte: str, limite: int = 2) -> list[str]:
    """Les fiches des personnes ou projets nommés dans la phrase, en lignes courtes (pour le rappel automatique)."""
    flat = _plain(texte)
    out = []
    for nom, f in fiches().items():
        if len(nom) < 3 or not re.search(rf"\b{re.escape(_plain(nom))}\b", flat):
            continue
        faits = "; ".join(f.get("faits", [])[-4:])
        line = f"[fiche {f.get('genre', 'personne')} : {nom}] " + (faits or "(rien d'autre de retenu)")
        if f.get("contact"):
            line += f" — contact : {f['contact']}"
        out.append(line[:500])
        if len(out) >= limite:
            break
    return out


# --------------------------------------------------------------------------- fond
def demarrer(core=None, delai: float = 60.0) -> None:
    """Fil discret : relecture des sources et calcul des vecteurs quand Jarvis est au calme."""
    if _etat["fond"]:
        return
    _etat["fond"] = True

    def pause() -> None:
        time.sleep(0.2)
        while core is not None and getattr(core, "channel", None) is not None:
            time.sleep(2)
        try:                                            # jamais pendant une génération ComfyUI (mémoire, processeur)
            from . import ressources
            from .tools.registry import runtime
            while core is not None and ressources.comfy_genere(runtime.config):
                time.sleep(20)
        except Exception:
            pass

    def loop() -> None:
        time.sleep(delai)
        while True:
            try:
                sens_disponible(rafraichir=not _etat["sens"])
                mettre_a_jour(force=True)
                if calculer_vecteurs(pause=pause) or _etat["matrice"] is None:
                    if _etat["sens"]:
                        _matrice()                      # prêt d'avance : la question suivante n'attend pas
            except Exception as e:
                print(f"[second cerveau] {type(e).__name__}: {e}")
            _reveil.wait(600)                       # un échange a eu lieu : relu au calme, au plus toutes les 2 minutes
            _reveil.clear()
            time.sleep(max(20.0, MAJ_S - (time.time() - _etat["maj"])))
            pause()
    threading.Thread(target=loop, daemon=True, name="second-cerveau").start()


def signaler() -> None:
    """Un échange vient d'être noté : l'index sera mis à jour en fond."""
    _reveil.set()


def perime() -> None:
    """Un fait vient d'être oublié ou corrigé : fiches refaites tout de suite, index relu à la prochaine recherche."""
    _etat["maj"] = 0.0
    try:
        construire_fiches()
    except Exception as e:
        print(f"[second cerveau] fiches : {e}")
    signaler()


# --------------------------------------------------------------------------- de quoi parle-t-il ? (0.45)
# Rien n'est rappelé pour une question générale : seulement pour un renvoi au passé, une question sur lui ou les siens,
# ou un nom connu. Reconnu par la phrase seule, en moins d'une milliseconde.
_MOI = r"(?:je|j'|on|nous|tu|t'|m'|me|moi|nos|notre|mon|ma|mes)"
PASSE = re.compile(
    r"\bt'(?:ai|avais) (?:deja )?(?:\w+ )?(?:dit|parle|demande|raconte|explique|montre|donne|confie|promis)|"
    r"\b(?:je|j'ai|j'avais) (?:deja )?(?:dit|raconte)|\bj'avais (?:deja )?(?:decide|choisi|prevu|note)|"
    r"\btu (?:m'(?:as|avais)|avais|as) (?:deja )?(?:dit|raconte|propose|conseille|explique|trouve|recommande)|"
    r"\b(?:on|nous) (?:s'est |s'etait |a|avait|avons|avions|en a|en avait) ?(?:deja )?(?:dit|parle|decide|convenu|prevu|"
    r"choisi|fait|vu|discute)|"
    r"\b(?:dont|de quoi) (?:on|je|tu|nous) (?:\w+ )?(?:parl|discut|a parle|avait parle|ai parle)\w*|"
    r"\bqu'?(?:est ce )?qu'on (?:avait|a) (?:dit|decide|fait|prevu|choisi)|"
    r"\btu (?:te |t'en )(?:souviens|rappelles)|\bsouviens toi|\brappelle toi\b|\b(?:on|j'|nous) en (?:etait|etais|etions)\b|"
    rf"\b(?:la derniere fois|l'autre (?:jour|fois|soir))\b(?=.*\b{_MOI}\b)|"
    r"\bqu'est ce que (?:j'ai|on a|tu as) (?:fait|dit|demande|decide|regarde|cherche) (?:hier|avant hier|lundi|mardi|"
    r"mercredi|jeudi|vendredi|samedi|dimanche|la semaine derniere|cette semaine|ce matin)")
# « c'était quand… », « c'est quoi déjà… » : seulement si la mémoire a vraiment de quoi répondre
PASSE_LEGER = re.compile(r"\brappelle moi (?:le|la|les|l'|ce|qui|quel|quelle|comment|ou)\b|\bc'etait (?:quand|quoi|qui|ou|combien)\b|\bdeja\W*$|\bquand est ce qu(?:e j'|'on |e je )|"
                         r"\bquand (?:j'ai|on a|ai je|avons nous)\b")
PERSO = re.compile(r"\b(?:mon|ma|mes|notre|nos)\b (?!dieu\b|avis\b|foi\b)\w|\b(?:sur|de|pour|chez|a|avec) moi\b|"
                   r"\b(?:j'habite|je m'appelle|je suis ne|j'ai prefere|je prefere|j'aime|je bosse|je travaille)\b|"
                   r"\b(?:je |j')\w+ (?:quoi|quel(?:le)?s?|combien)\b(?! (?:faire|dire|si))")
_ARTICLES = {"un", "une", "des", "le", "la", "les", "du", "ce", "cet", "cette", "ces", "l", "d", "quel", "quelle"}
_LIEU = {"a", "au", "aux", "en", "vers", "sur", "dans", "entre", "jusqu"}
_noms: dict = {"cle": None, "noms": {}}


def noms_connus() -> dict[str, str]:
    """{nom replié: genre} des personnes et projets de la mémoire (faits, contacts, fiches). Gardé tant que rien ne bouge."""
    from .tools import extras
    faits = extras.load_facts()
    fi = fiches()
    cle = (tuple((f["texte"], f.get("categorie")) for f in faits), tuple(fi))
    if _noms["cle"] == cle:
        return _noms["noms"]
    noms: dict[str, str] = {_plain(n): f.get("genre", "personne") for n, f in fi.items() if len(n) > 2}
    try:
        for c in json.loads((_config.DATA / "contacts.json").read_text(encoding="utf-8")):
            noms.setdefault(_plain(c.get("nom") or ""), "personne")
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    for f in faits:
        if f.get("categorie") not in ("personne", "projet"):
            continue
        genre = "projet" if f["categorie"] == "projet" else "personne"
        for m in re.finditer(r"(?:\b(?P<avant>[a-zà-ÿ][\w']*)[ '’])?\b(?P<nom>[A-ZÉÈ][\w-]+(?: [A-ZÉÈ][\w-]+)?)", f["texte"]):
            av, nom = _plain(m["avant"] or ""), m["nom"]
            if nom.split()[0] in NON_NOMS or av in _LIEU or av in ("du", "l") or len(nom) < 3:
                continue
            if not m.start() and f["texte"].split()[0] in ("Son", "Sa", "Ses", "Il", "Elle", "Le", "La", "Les"):
                continue
            noms.setdefault(_plain(nom), genre)
    noms.pop("", None)
    _noms.update(cle=cle, noms=noms)
    return noms


def noms_dits(texte: str) -> list[str]:
    """Les personnes et projets connus que la phrase nomme vraiment : pas « Paul Verlaine » pour Paul, ni « un prisme »
    pour le projet Prisme, ni « à Martin-Église » pour un lieu."""
    mots = re.findall(r"[\w-]+", texte)
    plats = [_plain(m) for m in mots]
    noms = noms_connus()
    out = []
    morceaux = {p for n in noms for p in n.split()}
    for nom, genre in noms.items():
        ps = re.findall(r"[a-z0-9-]+", nom)
        court = [ps] + ([ps[:1], ps[-1:]] if genre == "personne" and len(ps) > 1 else [])   # « Paul » pour « Paul Martin »
        for ref in court:
            for i in range(len(mots) - len(ref) + 1):
                if plats[i:i + len(ref)] != ref or nom in out:
                    continue
                j = i + len(ref)
                avant = plats[i - 1] if i else ""
                if avant in ("saint", "sainte", "dit", "dire", "mot"):
                    continue                                # « Saint Paul », « comment on dit voilier en anglais »
                if mots[i][0].islower() and avant in _ARTICLES:
                    continue                                # « un prisme », « la pierre » : le nom commun
                if genre == "projet" and avant in ("un", "une", "des"):
                    continue
                if avant in _LIEU and genre == "personne" and avant not in ("a", "sur", "vers"):
                    continue
                if j < len(mots) and mots[j][0].isupper() and plats[j] not in morceaux:
                    continue                                # « Paul Verlaine »
                if i > 1 and mots[i - 1][0].isupper() and plats[i - 1] not in morceaux and len(plats[i - 1]) > 2:
                    continue
                out.append(nom)
    return out


_GENERAL = re.compile(r"\b(?:qui (?:etait|est|sont|a invente|a ecrit|a peint|a gagne)|c'est quoi (?:un|une|des|la difference)|"
                      r"qu'est ce qu'(?:un|une)|c'est qui|definition|que veut dire|ca veut dire quoi|comment (?:marche|fonctionne|"
                      r"on fait|fait on)|pourquoi (?:le|la|les|on|l'))\b")


def nature(texte: str) -> str:
    """« passe » (renvoi à un échange ou un fait passé), « leger » (peut-être), « nom » (personne ou projet connu),
    « perso » (lui, ses affaires), ou « » : question générale ou ordre, rien à rappeler."""
    f = _plain(str(texte).replace("’", "'")).replace("-", " ")
    f = re.sub(r"\s+", " ", f)
    if PASSE.search(f):
        return "passe"
    if noms_dits(texte):
        return "nom"
    if PASSE_LEGER.search(f):
        return "leger"
    if PERSO.search(f) and not _GENERAL.search(f):
        return "perso"
    return ""


def proches(texte: str, deja: str = "", limite: int = 2, seuil: float = 0.62) -> list[dict]:
    """Au plus `limite` faits, résumés ou bilans trouvés par le sens (exigeant). Vide tant que le modèle de sens n'a pas
    été vu en fond : jamais d'attente ici (0.45)."""
    if not _etat["sens"]:
        return []
    out, flat = [], _plain(deja)
    try:                                                # l'historique brut est trop bavard : pas de conversation ici
        for x in par_le_sens(texte, 30, timeout=0.5):
            if x["score"] >= seuil and x["source"] in ("fait", "resume", "bilan") and _plain(x["texte"])[:80] not in flat:
                out.append(x)
    except Exception:
        pass
    return out[:limite]


def rappel(texte: str, deja: str = "", limite: int = 2, seuil: float = 0.62) -> list[str]:
    """Fiches des personnes ou projets nommés, puis souvenirs trouvés par le sens."""
    noms = {"fait": "retenu", "resume": "résumé du", "bilan": "bilan du"}
    return fiches_pour(texte) + [f"[{noms[x['source']]} {x['jour']}, par le sens] {x['texte'][:220]}"
                                 for x in proches(texte, deja, limite, seuil)]


def stats() -> dict:
    if not _db().exists():
        return {"passages": 0, "vecteurs": 0, "sens": sens_disponible()}
    with _lock, contextlib.closing(_open()) as c:
        n = c.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        v = c.execute("SELECT COUNT(*) FROM vecteurs WHERE modele = ?", (MODELE,)).fetchone()[0]
    return {"passages": n, "vecteurs": v, "sens": sens_disponible(), "modele": MODELE, "fiches": len(fiches())}
