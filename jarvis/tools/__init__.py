"""Importe tous les modules d'outils pour les enregistrer dans le registre."""
from . import affichage, annulation, bilan, browser, connecteurs, extensions, extras, files, interface, mail, missions, pc, perso, planning, regles, savoir, system  # noqa: F401
from .registry import TOOLS, anthropic_tools, execute, ollama_tools, runtime  # noqa: F401
