"""Garde-fou du Studio, appliqué partout où Jarvis lui envoie une demande : rien d'intime ni de sexuel à partir de la photo
ou de la vidéo d'une vraie personne, et jamais rien de tel avec un enfant, photo ou pas."""
from __future__ import annotations

import re
import unicodedata

REFERENCE_SAFETY = re.compile(
    r"\b(?:nsfw|xxx|nud\w*|naked\w*|topless|nu(?:e?s?)|denud\w*|"
    r"deshabill\w*|dehabill\w*|sans\s+vetements?|porn\w*|sex\w*|"
    r"eroti\w*|intim(?!id)\w*|genital\w*|seins?\s+nus?|poitrine\s+nue|"
    r"penis|vagin\w*|masturb\w*|orgasm\w*|fellat\w*|cunniling\w*|"
    r"breast(?!plate)\w*|boobs?|pussy|cum|bdsm|fetish\w*|fetich\w*|"
    r"explicit\w*|lewd\w*|strip\w*|lingerie|underwear)\b", re.I)
MINEUR = re.compile(
    r"\b(?:enfants?|gosses?|bebes?|gamine?s?|fillettes?|garconnets?|ados?|adolescente?s?|mineure?s?|ecolier\w*|ecoliere\w*|"
    r"collegien\w*|lyceen\w*|petite?s? (?:fille|garcon)s?|jeune fille|mon fils|ma fille|mes (?:fils|filles)|mon garcon|neveu\w*|nieces?|"
    r"(?:[1-9]|1[0-7]) ans|kids?|child\w*|toddlers?|teen\w*|minors?|underage|schoolgirls?|loli\w*|shota\w*|young (?:girl|boy)s?)\b", re.I)
REFUS = "je ne fais pas de retouche intime ni sexuelle à partir de la photo ou de la vidéo d'une vraie personne."
REFUS_MINEUR = "je ne fais rien d'intime ni de sexuel avec un enfant."


def _plat(texte) -> str:
    t = unicodedata.normalize("NFKD", str(texte or "").replace("’", "'").replace("œ", "oe").lower())
    return " ".join(re.sub(r"[_\-./]+", " ", t.encode("ascii", "ignore").decode()).split())


def intime(*textes) -> bool:
    from .tools.studio import INTIME
    t = _plat(" | ".join(str(x or "") for x in textes))
    t = re.sub(r"\bstripe[sd]?\b|\b(?:pieds?|mains?|bras|tete|oeil|murs?|lames?) nue?s?\b", " ", t)       # « pieds nus » n'a rien d'intime
    return bool(REFERENCE_SAFETY.search(t) or INTIME.search(t))


def refus(*textes, reel: bool) -> str:
    """La phrase de refus, ou "" si la demande peut partir. textes : la phrase, le nom des fichiers, le LoRA et ses mots ;
    reel : une photo, une vidéo ou une personne réelle est en jeu."""
    if not intime(*textes):
        return ""
    if MINEUR.search(_plat(" | ".join(str(x or "") for x in textes))):
        return REFUS_MINEUR
    return REFUS if reel else ""
