"""E-mail : lire, repérer les mails suivis (étoilés) restés sans réponse, rédiger, montrer le brouillon et
n'envoyer qu'après accord. Passe par IMAP et SMTP (Gmail : mot de passe d'application dans .env)."""
from __future__ import annotations

import datetime as dt
import html as _html
import mimetypes
import os
import re
from email.message import EmailMessage

from .files import resolve
from .registry import tool

_seen: dict[str, tuple[str, str]] = {}      # identifiant court -> (dossier, numéro), pour répondre ensuite
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
GUIDE = ("Gmail n'est pas encore connecté. Pour le brancher (5 minutes, une seule fois) : "
         "1) sur ton compte Google, Sécurité : active la validation en deux étapes ; "
         "2) va sur myaccount.google.com/apppasswords, crée un mot de passe d'application nommé « Jarvis » "
         "(16 lettres) ; 3) dans les Paramètres de Jarvis, onglet Clés : « Adresse Gmail » "
         "(JARVIS_EMAIL_ADDRESS) et « Mot de passe d'application Gmail » (JARVIS_EMAIL_PASSWORD). "
         "Pour suivre un mail : mets-lui une étoile dans Gmail (ou le libellé choisi dans les réglages).")
NOT_SET = "ERREUR : " + GUIDE
D_EMAILS = {"suivi": "etoile", "libelle": "Suivi", "anciennete_jours": 0, "signature": "", "brouillons": True}


def _creds() -> tuple[str, str]:
    return os.environ.get("JARVIS_EMAIL_ADDRESS", ""), os.environ.get("JARVIS_EMAIL_PASSWORD", "")


def _imap():
    import imaplib
    address, password = _creds()
    host = os.environ.get("JARVIS_IMAP_HOST", "imap.gmail.com")
    if os.environ.get("JARVIS_IMAP_SSL", "1") == "0":           # serveur local sans chiffrement (essais)
        box = imaplib.IMAP4(host, int(os.environ.get("JARVIS_IMAP_PORT", "143")))
    elif os.environ.get("JARVIS_IMAP_PORT"):
        box = imaplib.IMAP4_SSL(host, int(os.environ["JARVIS_IMAP_PORT"]))
    else:
        box = imaplib.IMAP4_SSL(host)                           # port 993 par défaut
    box.login(address, password)
    return box


def _header(msg, key: str) -> str:
    from email.header import decode_header, make_header
    try:
        return str(make_header(decode_header(msg.get(key, "") or "")))
    except Exception:
        return msg.get(key, "") or ""


def _body(msg) -> str:
    plain = rich = ""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            text = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if part.get_content_type() == "text/plain" and not plain:
            plain = text
        elif part.get_content_type() == "text/html" and not rich:
            rich = text
    if not plain and rich:
        plain = _html.unescape(re.sub(r"(?s)<(script|style).*?</\1>|<[^>]+>", " ", rich))
    return " ".join(plain.split())


def _starred_folder(box) -> str:
    """Dossier des messages suivis (« Suivis » / « Starred » chez Gmail), sinon la boîte de réception."""
    try:
        _, folders = box.list()
        for raw in folders or []:
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            if "\\Flagged" in line:
                return line.rsplit(' "', 1)[-1].strip('"') if ' "' in line else line.split()[-1]
    except Exception:
        pass
    return "INBOX"


def _fetch(box, folder: str, numbers: list[bytes], excerpt: int, full: bool = False) -> list[dict]:
    import email
    from email.utils import parseaddr, parsedate_to_datetime
    out = []
    for n in numbers:
        _, raw = box.fetch(n, "(BODY.PEEK[] FLAGS)")
        if not raw or not isinstance(raw[0], tuple):
            continue
        msg = email.message_from_bytes(raw[0][1])
        ref = (folder, n.decode() if isinstance(n, bytes) else str(n))
        key = next((k for k, v in _seen.items() if v == ref), None) or f"m{len(_seen) + 1}"   # même mail, même nom
        _seen[key] = ref
        when, age = "", None
        try:
            d = parsedate_to_datetime(msg.get("Date"))
            when = d.strftime("%d/%m/%Y %H:%M")
            age = (dt.datetime.now(d.tzinfo) - d).total_seconds() / 86400 if d.tzinfo else None
        except Exception:
            when = msg.get("Date", "")
        body = _body(msg)
        frm = _header(msg, "From")
        item = {"id": key, "de": frm, "sujet": _header(msg, "Subject"), "date": when, "texte": body[:excerpt]}
        if full:
            name, addr = parseaddr(frm)
            item.update(nom=name or addr, adresse=addr, msgid=(msg.get("Message-ID") or "").strip(),
                        age_jours=age, complet=body[:8000])
        out.append(item)
    return out


def _flag_folder(box, flag: str, default: str = "INBOX") -> str:
    """Dossier IMAP portant cet attribut spécial (\\Flagged, \\Sent, \\Important…)."""
    try:
        _, folders = box.list()
        for raw in folders or []:
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            if flag.lower() in line.lower():
                return line.rsplit(' "', 1)[-1].strip('"') if ' "' in line else line.split()[-1]
    except Exception:
        pass
    return default


def _format(items: list[dict]) -> str:
    return "\n\n".join(f"[{m['id']}] De : {m['de']}\nSujet : {m['sujet']}\nDate : {m['date']}\n{m['texte']}"
                       for m in items)


@tool("lire_emails",
      "Lit les derniers e-mails reçus. Chaque message porte un identifiant (m1, m2…) à réutiliser avec "
      "repondre_email.",
      {"nombre": {"type": "integer", "description": "Nombre d'e-mails (défaut 5)."},
       "non_lus_seulement": {"type": "boolean"},
       "recherche": {"type": "string", "description": "Mot à chercher dans l'expéditeur ou le sujet (optionnel)."},
       "depuis_jours": {"type": "integer", "description": "Ne garder que les e-mails des N derniers jours."}})
def lire_emails(nombre: int = 5, non_lus_seulement: bool = False, recherche: str = "", depuis_jours: int = 0) -> str:
    if not all(_creds()):
        return NOT_SET
    box = _imap()
    try:
        box.select("INBOX", readonly=True)
        criteria = ["UNSEEN" if non_lus_seulement else "ALL"]
        if recherche:
            word = recherche.replace('"', "")
            criteria = [criteria[0], "OR", "FROM", f'"{word}"', "SUBJECT", f'"{word}"']
        if int(depuis_jours) > 0:
            d = dt.date.today() - dt.timedelta(days=int(depuis_jours))
            criteria += ["SINCE", f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"]
        _, data = box.search(None, *criteria)
        numbers = data[0].split()[-max(1, min(int(nombre), 40)):]
        return _format(_fetch(box, "INBOX", list(reversed(numbers)), 500)) or "Aucun e-mail."
    finally:
        try:
            box.logout()
        except Exception:
            pass


# --- mails suivis : étoile, libellé ou « important », restés sans réponse --------------------------------
def options() -> dict:
    from .registry import runtime
    return {**D_EMAILS, **((runtime.config or {}).get("emails") or {})}


def _ignores_path():
    from .. import config as _config
    return _config.DATA / "mails_ignores.json"


def _ignores() -> list[str]:
    import json
    try:
        return list(json.loads(_ignores_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _suivi_folder(box, mode: str, libelle: str) -> tuple[str, list[str]]:
    """(dossier, critères IMAP) selon la façon de suivre : étoile, libellé Gmail ou marqueur important."""
    if mode == "libelle" and libelle:
        return libelle, ["ALL"]
    if mode == "important":
        return _flag_folder(box, "\\Important"), ["ALL"]
    return _flag_folder(box, "\\Flagged"), ["FLAGGED"]


def _repondus(box, items: list[dict]) -> set[str]:
    """Message-ID des mails auxquels une réponse figure dans « Envoyés » (Gmail ne pose pas toujours \\Answered)."""
    sent = _flag_folder(box, "\\Sent", "")
    done: set[str] = set()
    if not sent:
        return done
    try:
        box.select(f'"{sent}"', readonly=True)
    except Exception:
        return done
    for it in items:
        mid = it.get("msgid") or ""
        if not mid:
            continue
        for head in ("In-Reply-To", "References"):
            try:
                _, data = box.search(None, "HEADER", head, f'"{mid.replace(chr(34), "")}"')
                if data and data[0].split():
                    done.add(mid)
                    break
            except Exception:
                break
    return done


def suivis_sans_reponse(jours: int | None = None, limite: int = 15) -> list[dict]:
    """Les mails suivis sans réponse, du plus ancien au plus récent (texte complet compris)."""
    o = options()
    jours = int(o["anciennete_jours"] if jours is None else jours)
    me = _creds()[0].lower()
    box = _imap()
    try:
        folder, criteria = _suivi_folder(box, str(o["suivi"]), str(o["libelle"]))
        box.select(f'"{folder}"', readonly=True)
        criteria = list(criteria) + ["UNANSWERED"]
        if jours > 0:
            d = dt.date.today() - dt.timedelta(days=jours)
            criteria += ["BEFORE", f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"]
        _, data = box.search(None, *criteria)
        numbers = data[0].split()[-max(1, int(limite) * 2):]
        items = _fetch(box, folder, list(reversed(numbers)), 400, full=True)
        ignored = set(_ignores())
        items = [m for m in items if m.get("adresse", "").lower() != me and m.get("msgid") not in ignored]
        done = _repondus(box, items)
        items = [m for m in items if m.get("msgid") not in done][:int(limite)]
    finally:
        try:
            box.logout()
        except Exception:
            pass
    for m in items:
        _suivis[m["id"]] = m
    return items


def _age(jours) -> str:
    if jours is None:
        return ""
    j = int(jours)
    return "aujourd'hui" if j < 1 else "hier" if j < 2 else f"il y a {j} jours" if j < 30 else f"il y a {j // 30} mois"


@tool("emails_a_traiter",
      "Liste les e-mails SUIVIS (étoile, ou libellé choisi) auxquels il n'a pas encore répondu et qui attendent "
      "depuis plusieurs jours. Sert au rappel « il est temps de répondre à… » : pour chacun, propose en une "
      "phrase ce que tu répondrais, puis utilise repondre_email s'il est d'accord.",
      {"jours": {"type": "integer", "description": "Ancienneté minimale en jours (défaut 7, 0 = tous)."}})
def emails_a_traiter(jours: int = 7) -> str:
    if not all(_creds()):
        return NOT_SET
    items = suivis_sans_reponse(int(jours))
    if not items:
        return "Aucun e-mail suivi en attente de réponse."
    return f"{len(items)} e-mail(s) suivi(s) sans réponse depuis au moins {jours} jours :\n\n" + _format(items)


# --- l'encadré des mails suivis : liste, mail complet, brouillon modifiable, Envoyer / Ignorer -----------
_suivis: dict[str, dict] = {}           # identifiant -> mail suivi (texte complet)
_brouillons: dict[str, str] = {}        # identifiant -> brouillon montré dans l'encadré


def _ligne(m: dict) -> dict:
    return {"id": m["id"], "de": m.get("nom") or m["de"], "adresse": m.get("adresse", ""), "sujet": m["sujet"] or "(sans objet)",
            "age": _age(m.get("age_jours")), "extrait": " ".join(m.get("texte", "").split())[:160],
            "brouillon": bool(_brouillons.get(m["id"]))}


def _montrer_suivis(ouvert: str = "") -> None:
    from .. import artefacts
    items = list(_suivis.values())
    donnees = {"connecte": True, "items": [_ligne(m) for m in items], "ouvert": ouvert}
    if ouvert and ouvert in _suivis:
        donnees["detail"] = _detail(ouvert)
    n = len(items)
    try:
        artefacts.montrer("mails_suivis", "Mails suivis sans réponse",
                          donnees, f"{n} mail{'s' if n > 1 else ''} · clique pour lire et répondre", ident="mails_suivis")
    except Exception as e:
        print(f"[mail] encadré : {type(e).__name__}: {e}")


def _detail(ident: str) -> dict:
    m = _suivis[ident]
    return {"id": ident, "de": m["de"], "adresse": m.get("adresse", ""), "sujet": m["sujet"], "date": m["date"],
            "age": _age(m.get("age_jours")), "texte": m.get("complet") or m.get("texte", ""),
            "brouillon": _brouillons.get(ident, "")}


def _rediger(m: dict) -> str:
    """Brouillon de réponse par le cerveau (question à part, sans outil) ; à défaut, une trame polie."""
    from .registry import runtime
    o = options()
    who = ((runtime.config or {}).get("assistant") or {}).get("appellation") or ""
    prompt = ("Rédige en français la réponse que JB pourrait envoyer à ce mail. Naturelle, courte et utile, "
              "formule d'appel et de fin comprises" + (f", signée « {o['signature']} »" if o["signature"] else "")
              + ". Si une information te manque, laisse une parenthèse [à compléter]. Réponds UNIQUEMENT par le "
              f"texte du mail.\n\nDe : {m['de']}\nObjet : {m['sujet']}\nDate : {m['date']}\n\n"
              f"{(m.get('complet') or m.get('texte') or '')[:4000]}")
    core = getattr(runtime, "core", None)
    brain = getattr(core, "brain", None)
    text = ""
    if brain is not None and hasattr(brain, "side"):
        import threading
        box: dict = {}
        t = threading.Thread(target=lambda: box.setdefault("t", brain.side(prompt, "Tu rédiges des e-mails pour JB.",
                                                                              format="")),
                             daemon=True)
        t.start()
        t.join(90)
        text = str(box.get("t") or "").strip()
    if not text:
        first = (m.get("nom") or "").split(" ")[0]
        text = (f"Bonjour{(' ' + first) if first and '@' not in first else ''},\n\n"
                "Merci pour ton message. [à compléter]\n\nBonne journée,\n" + (o["signature"] or who or ""))
    return text.strip()


def _action_ouvrir(d: dict) -> dict:
    ident = str(d.get("id") or "")
    if ident not in _suivis:
        raise LookupError("mail inconnu : rafraîchis la liste")
    if not _brouillons.get(ident) and options()["brouillons"]:
        _brouillons[ident] = _rediger(_suivis[ident])
    return _detail(ident)


def _action_envoyer(d: dict) -> dict:
    """Clic sur « Envoyer » dans l'encadré : c'est la validation explicite de JB."""
    ident, corps = str(d.get("id") or ""), str(d.get("corps") or "").strip()
    if not corps:
        raise ValueError("le brouillon est vide")
    message = _envoyer_reponse(ident, corps)
    if message.startswith("ERREUR"):
        raise RuntimeError(message[9:])
    _suivis.pop(ident, None)
    _brouillons.pop(ident, None)
    return {"message": message, "reste": len(_suivis)}


def _action_ignorer(d: dict) -> dict:
    import json
    ident = str(d.get("id") or "")
    m = _suivis.pop(ident, None)
    _brouillons.pop(ident, None)
    if m and m.get("msgid"):
        keep = (_ignores() + [m["msgid"]])[-500:]
        _ignores_path().parent.mkdir(parents=True, exist_ok=True)
        _ignores_path().write_text(json.dumps(keep), encoding="utf-8")
    return {"message": "Ignoré.", "reste": len(_suivis)}


def _action_rediger(d: dict) -> dict:
    ident = str(d.get("id") or "")
    if ident not in _suivis:
        raise LookupError("mail inconnu")
    _brouillons[ident] = _rediger(_suivis[ident])
    return _detail(ident)


def _action_brouillon(d: dict) -> dict:
    """JB modifie le brouillon dans l'encadré : gardé pour un « oui, envoie » dit à voix haute."""
    ident = str(d.get("id") or "")
    if ident in _suivis:
        _brouillons[ident] = str(d.get("corps") or "")
    return {"ok": True}


try:
    from .. import artefacts as _artefacts
    _artefacts.actions.update({"mail_ouvrir": _action_ouvrir, "mail_envoyer": _action_envoyer,
                               "mail_ignorer": _action_ignorer, "mail_rediger": _action_rediger,
                               "mail_brouillon": _action_brouillon})
except Exception as _e:                     # encadrés indisponibles : les outils marchent quand même
    print(f"[mail] actions de l'encadré : {_e}")


@tool("mails_suivis",
      "Affiche dans un encadré les mails SUIVIS (étoile / libellé) auxquels il n'a pas répondu : expéditeur, objet, "
      "âge, extrait. Un clic ouvre le mail complet avec un brouillon de réponse modifiable et les boutons Envoyer / "
      "Ignorer. Pour « affiche mes mails suivis sans réponse et propose-moi des réponses ». Rien n'est envoyé "
      "sans son clic ou son « oui, envoie ».",
      {"jours": {"type": "integer", "description": "Ancienneté minimale en jours (défaut : réglage, 0)."}})
def mails_suivis(jours: int | None = None) -> str:
    if not all(_creds()):
        try:
            from .. import artefacts
            artefacts.montrer("mails_suivis", "Mails suivis", {"connecte": False, "guide": GUIDE, "items": []},
                              "pas encore connecté", ident="mails_suivis")
        except Exception:
            pass
        return NOT_SET
    _suivis.clear()
    items = suivis_sans_reponse(jours)
    _montrer_suivis()
    if not items:
        return "Aucun mail suivi en attente de réponse. Tout est à jour."
    plus_vieux = max((m.get("age_jours") or 0) for m in items)
    return (f"{len(items)} mail{'s' if len(items) > 1 else ''} suivi{'s' if len(items) > 1 else ''} sans réponse, "
            f"le plus ancien {_age(plus_vieux)}. Ils sont dans l'encadré : clique sur un mail pour le lire, "
            "je te propose une réponse.\n[détail]\n" + _format(items))


@tool("brouillon_mail",
      "Place TON brouillon de réponse à un mail suivi (identifiant m1, m2…) dans l'encadré, ouvert sur ce mail, "
      "pour qu'il le relise et le modifie. Il l'envoie ensuite d'un clic, ou en disant « oui, envoie » "
      "(alors appelle repondre_email avec ce même texte).",
      {"identifiant": {"type": "string"}, "corps": {"type": "string"}}, ["identifiant", "corps"])
def brouillon_mail(identifiant: str, corps: str) -> str:
    if identifiant not in _suivis:
        return f"ERREUR : mail {identifiant} inconnu : appelle d'abord mails_suivis."
    _brouillons[identifiant] = corps.strip()
    _montrer_suivis(ouvert=identifiant)
    return "Brouillon affiché dans l'encadré. Il peut l'envoyer d'un clic ou dire « oui, envoie »."


# --- envoi : toujours un aperçu, puis l'accord -------------------------------
def _preview(to: str, subject: str, body: str, attachments: list | None = None, note: str = ""):
    """Montre le brouillon dans une fiche et renvoie (question dite, résumé affiché dans la bulle)."""
    from .affichage import afficher
    paragraphs = "".join(f"<p>{_html.escape(p).replace(chr(10), '<br>')}</p>" for p in body.split("\n\n") if p.strip())
    extra = ""
    if attachments:
        extra = "<p class='doux'>Pièces jointes : " + _html.escape(", ".join(str(a) for a in attachments)) + "</p>"
    try:
        afficher(titre=subject or "(sans objet)", sous_titre=f"Brouillon pour {to}{note}",
                 html=paragraphs + extra, taille="moyenne")
    except Exception:
        pass
    return "Ça te va, je l'envoie ?", f"À : {to} — {subject}\n{' '.join(body.split())[:220]}"


def _send(msg: EmailMessage) -> None:
    import smtplib
    address, password = _creds()
    host = os.environ.get("JARVIS_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("JARVIS_SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=30) as s:
        if os.environ.get("JARVIS_SMTP_STARTTLS", "1") != "0":     # toujours chiffré, sauf serveur local d'essai
            s.starttls()
            s.login(address, password)
        s.send_message(msg)


REFUSED_HINT = ("Si l'envoi est refusé : demande-lui en quelques mots ce qu'il veut changer, corrige le texte, "
                "puis rappelle cet outil pour lui montrer la nouvelle version.")


@tool("envoyer_email",
      "Rédige et envoie un e-mail. Écris toi-même un message complet et naturel à partir de ce qu'il "
      "demande (formule d'appel, corps, formule de fin, sa signature si tu la connais). Le brouillon lui est "
      "montré à l'écran et n'est envoyé qu'après son accord : ne lui lis pas le texte à voix haute. "
      + REFUSED_HINT,
      {"destinataire": {"type": "string", "description": "Adresse e-mail (plusieurs séparées par des virgules). "
                                                         "Si tu n'as qu'un nom, cherche d'abord dans les contacts."},
       "sujet": {"type": "string"}, "corps": {"type": "string"},
       "pieces_jointes": {"type": "array", "items": {"type": "string"}, "description": "Chemins de fichiers."}},
      ["destinataire", "sujet", "corps"], always=True,
      confirm=lambda a: _preview(a["destinataire"], a["sujet"], a["corps"], a.get("pieces_jointes")))
def envoyer_email(destinataire: str, sujet: str, corps: str, pieces_jointes: list | None = None) -> str:
    address, password = _creds()
    if not address or not password:
        return NOT_SET
    if not re.fullmatch(r"\s*[^@\s,]+@[^@\s,]+\.[^@\s,]+(\s*,\s*[^@\s,]+@[^@\s,]+\.[^@\s,]+)*\s*", destinataire):
        return f"ERREUR : adresse invalide : {destinataire}. Cherche l'adresse dans les contacts ou demande-la."
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = address, destinataire, sujet
    msg.set_content(corps)
    for item in pieces_jointes or []:
        p = resolve(item)
        if not p.is_file():
            return f"ERREUR : pièce jointe introuvable : {p}"
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        main, _, sub = ctype.partition("/")
        msg.add_attachment(p.read_bytes(), maintype=main, subtype=sub, filename=p.name)
    _send(msg)
    from . import annulation
    annulation.record(f"e-mail envoyé à {destinataire}", None)
    return f"E-mail envoyé à {destinataire}."


def _original(identifiant: str):
    import email
    if identifiant not in _seen:
        raise LookupError(f"message {identifiant} inconnu : relis d'abord les e-mails pour obtenir son identifiant")
    folder, number = _seen[identifiant]
    box = _imap()
    try:
        box.select(f'"{folder}"', readonly=True)
        _, raw = box.fetch(number.encode(), "(BODY.PEEK[])")
        return email.message_from_bytes(raw[0][1])
    finally:
        try:
            box.logout()
        except Exception:
            pass


ACCORD_ORAL = re.compile(r"\b(?:oui|ok|okay|d'accord|vas y|c'est bon|parfait|valide|go)\b.*\benvoie\b|"
                         r"^\W*(?:jarvis\W*)?envoie(?: le| la| ca| ce mail| la reponse| le mail)?(?: maintenant)?\W*$")


def _accord_oral(identifiant: str, corps: str) -> bool:
    """« Oui, envoie » dit par JB sur le brouillon déjà affiché dans l'encadré, texte inchangé : accord explicite."""
    from ..direct import fold
    from .registry import runtime
    shown = _brouillons.get(identifiant, "")
    return bool(shown) and " ".join(shown.split()) == " ".join(str(corps).split()) \
        and bool(ACCORD_ORAL.search(fold(runtime.phrase or "")))


def _reply_preview(a: dict):
    if _accord_oral(a["identifiant"], a["corps"]):
        return ""                               # déjà relu dans l'encadré et validé de vive voix
    try:
        original = _original(a["identifiant"])
    except Exception as e:
        return f"Répondre au message {a['identifiant']} ?", str(e)
    to = _header(original, "Reply-To") or _header(original, "From")
    subject = _header(original, "Subject")
    return _preview(to, subject if subject.lower().startswith("re") else f"Re: {subject}", a["corps"],
                    note=" (réponse)")


@tool("repondre_email",
      "Répond à un e-mail déjà lu, désigné par son identifiant (m1, m2…). Écris une réponse complète. Le "
      "brouillon lui est montré et n'est envoyé qu'après son accord. " + REFUSED_HINT,
      {"identifiant": {"type": "string"}, "corps": {"type": "string"}}, ["identifiant", "corps"],
      always=True, confirm=_reply_preview)
def repondre_email(identifiant: str, corps: str) -> str:
    out = _envoyer_reponse(identifiant, corps)
    if not out.startswith("ERREUR"):
        _suivis.pop(identifiant, None)
        _brouillons.pop(identifiant, None)
    return out


def _envoyer_reponse(identifiant: str, corps: str) -> str:
    """Envoi réel de la réponse (appelé seulement après accord : clic dans l'encadré ou « oui » de JB)."""
    address, password = _creds()
    if not address or not password:
        return NOT_SET
    try:
        original = _original(identifiant)
    except LookupError as e:
        return f"ERREUR : {e}."
    from email.utils import parseaddr
    to = parseaddr(_header(original, "Reply-To") or _header(original, "From"))[1]
    subject = _header(original, "Subject")
    msg = EmailMessage()
    msg["From"], msg["To"] = address, to
    msg["Subject"] = subject if subject.lower().startswith("re") else f"Re: {subject}"
    if original.get("Message-ID"):
        msg["In-Reply-To"] = original["Message-ID"]
        msg["References"] = ((original.get("References", "") + " ") if original.get("References") else "") \
            + original["Message-ID"]
    msg.set_content(corps)
    _send(msg)
    folder, number = _seen[identifiant]
    try:                                    # le message d'origine est marqué « répondu »
        box = _imap()
        box.select(f'"{folder}"')
        box.store(number.encode(), "+FLAGS", "\\Answered")
        box.logout()
    except Exception:
        pass
    return f"Réponse envoyée à {to}."
