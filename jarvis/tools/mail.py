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
NOT_SET = ("ERREUR : messagerie non configurée. Il faut JARVIS_EMAIL_ADDRESS et JARVIS_EMAIL_PASSWORD dans le "
           "fichier .env (pour Gmail : un mot de passe d'application).")


def _creds() -> tuple[str, str]:
    return os.environ.get("JARVIS_EMAIL_ADDRESS", ""), os.environ.get("JARVIS_EMAIL_PASSWORD", "")


def _imap():
    import imaplib
    address, password = _creds()
    box = imaplib.IMAP4_SSL(os.environ.get("JARVIS_IMAP_HOST", "imap.gmail.com"))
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


def _fetch(box, folder: str, numbers: list[bytes], excerpt: int) -> list[dict]:
    import email
    out = []
    for n in numbers:
        _, raw = box.fetch(n, "(BODY.PEEK[] FLAGS)")
        if not raw or not isinstance(raw[0], tuple):
            continue
        msg = email.message_from_bytes(raw[0][1])
        key = f"m{len(_seen) + 1}"
        _seen[key] = (folder, n.decode() if isinstance(n, bytes) else str(n))
        when = ""
        try:
            from email.utils import parsedate_to_datetime
            when = parsedate_to_datetime(msg.get("Date")).strftime("%d/%m/%Y %H:%M")
        except Exception:
            when = msg.get("Date", "")
        out.append({"id": key, "de": _header(msg, "From"), "sujet": _header(msg, "Subject"), "date": when,
                    "texte": _body(msg)[:excerpt]})
    return out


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


@tool("emails_a_traiter",
      "Liste les e-mails SUIVIS (marqués d'une étoile) auxquels il n'a pas encore répondu et qui attendent "
      "depuis plusieurs jours. Sert au rappel « il est temps de répondre à… » : pour chacun, propose en une "
      "phrase ce que tu répondrais, puis utilise repondre_email s'il est d'accord.",
      {"jours": {"type": "integer", "description": "Ancienneté minimale en jours (défaut 7, 0 = tous)."}})
def emails_a_traiter(jours: int = 7) -> str:
    if not all(_creds()):
        return NOT_SET
    box = _imap()
    try:
        folder = _starred_folder(box)
        box.select(f'"{folder}"', readonly=True)
        criteria = ["FLAGGED", "UNANSWERED"]
        if int(jours) > 0:
            d = dt.date.today() - dt.timedelta(days=int(jours))
            criteria += ["BEFORE", f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"]
        _, data = box.search(None, *criteria)
        numbers = data[0].split()[-15:]
        items = _fetch(box, folder, list(reversed(numbers)), 700)
        if not items:
            return "Aucun e-mail suivi en attente de réponse."
        return f"{len(items)} e-mail(s) suivi(s) sans réponse depuis au moins {jours} jours :\n\n" + _format(items)
    finally:
        try:
            box.logout()
        except Exception:
            pass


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


def _reply_preview(a: dict):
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
