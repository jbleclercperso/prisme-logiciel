"""Importe tous les modules d'outils pour les enregistrer dans le registre."""
from . import affichage, agent, annulation, apis, bilan, blender, browser, calcul, civitai, comfystudio, competences, connecteurs, creation, extensions, extras, files, gros_fichiers, index, interface, mail, missions, pc, perso, planning, projets, regles, ressources, savoir, souvenirs, studio, system, tele, travaux  # noqa: F401
from . import encadres, index_carte  # noqa: F401  (0.40 : encadrés, carte du PC, second cerveau)
from . import applis  # noqa: F401  (0.40 : mini-applications sur mesure, « crée-moi un outil »)
from . import seuils, telephone  # noqa: F401  (0.40 : alertes à seuils, fichiers vers le téléphone)
from . import recette  # noqa: F401  (0.44 rendu premium : fiche recette avec photo)
from . import applis_apprises  # noqa: F401  (chantier applis : logiciels appris en fond, ordres en plusieurs étapes)
from . import horloge  # noqa: F401  (0.45 : heure ailleurs, jours dits, minuteurs et rappels en cours)
import importlib as _importlib
for _nom in ("gestes", "numeros", "repondre_web", "composes", "voir_ecran", "encadre", "habitudes", "meilleur_modele"):    # 0.45 : lots développés à part
    try:
        _importlib.import_module("." + _nom, __name__)
    except Exception as _e:                                          # un lot en panne ne doit pas empêcher Jarvis de se lancer
        print(f"[outils] {_nom} indisponible ({type(_e).__name__}: {_e}).")
from .registry import TOOLS, anthropic_tools, execute, ollama_tools, runtime  # noqa: F401
