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
_etat = {"maj": 0.0, "sens": None, "fond": False}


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
    with _lock, contextlib.closing(_open()) as c:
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
    with _lock, contextlib.closing(_open()) as c:
        rows = c.execute("SELECT d.id, d.source, d.jour, d.texte, v.v FROM vecteurs v JOIN docs d ON d.id = v.id "
                         "WHERE v.modele = ?", (MODELE,)).fetchall()
    if not rows:
        return []
    m = np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    qv = np.asarray(vq[0], dtype=np.float32)
    sims = (m @ qv) / (np.linalg.norm(m, axis=1) * np.linalg.norm(qv) + 1e-9)
    best = np.argsort(-sims)[:limite]
    return [{"id": rows[i][0], "source": rows[i][1], "jour": rows[i][2], "texte": rows[i][3], "score": float(sims[i])}
            for i in best]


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
        noms = set(re.findall(r"\b([A-ZÉÈ][a-zéèêëàâîïôûüç]+(?:[ -][A-ZÉÈ][a-zéèêëàâîïôûüç]+)?)", texte))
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

    def loop() -> None:
        time.sleep(delai)
        while True:
            try:
                mettre_a_jour(force=True)
                calculer_vecteurs(pause=pause)
            except Exception as e:
                print(f"[second cerveau] {type(e).__name__}: {e}")
            time.sleep(600)
    threading.Thread(target=loop, daemon=True, name="second-cerveau").start()


def rappel(texte: str, deja: str = "", limite: int = 2, seuil: float = 0.62) -> list[str]:
    """Pour le rappel automatique avant chaque demande : fiches des personnes ou projets nommés, puis au plus
    `limite` souvenirs trouvés par le sens (exigeant : seuil élevé, faits et résumés d'abord). Rapide (< 1 s)."""
    out = fiches_pour(texte)
    try:
        mettre_a_jour()
        flat = _plain(deja)
        hits = [x for x in par_le_sens(texte, 30, timeout=0.5) if x["score"] >= seuil
                and x["source"] in ("fait", "resume", "bilan")]     # l'historique brut est trop bavard ici
        hits.sort(key=lambda x: -x["score"])
        for x in hits:
            if _plain(x["texte"])[:80] in flat:
                continue
            out.append(f"[{ {'fait': 'retenu', 'resume': 'résumé du', 'bilan': 'bilan du'}.get(x['source'], x['source'])} "
                       f"{x['jour']}, par le sens] {x['texte'][:220]}")
            if len(out) >= limite + len(fiches_pour(texte)):
                break
    except Exception:
        pass
    return out


def stats() -> dict:
    if not _db().exists():
        return {"passages": 0, "vecteurs": 0, "sens": sens_disponible()}
    with _lock, contextlib.closing(_open()) as c:
        n = c.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        v = c.execute("SELECT COUNT(*) FROM vecteurs WHERE modele = ?", (MODELE,)).fetchone()[0]
    return {"passages": n, "vecteurs": v, "sens": sens_disponible(), "modele": MODELE, "fiches": len(fiches())}
