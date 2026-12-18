"""Importe tous les modules d'outils pour les enregistrer dans le registre."""
from . import affichage, agent, annulation, apis, bilan, browser, competences, connecteurs, creation, extensions, extras, files, index, interface, mail, missions, pc, perso, planning, regles, savoir, souvenirs, system, tele, travaux  # noqa: F401
from .registry import TOOLS, anthropic_tools, execute, ollama_tools, runtime  # noqa: F401
