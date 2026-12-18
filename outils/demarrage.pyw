"""Lanceur de Jarvis à l'ouverture de session Windows (sans fenêtre noire).

Inscrit par Jarvis dans la clé « Run » de la session (« démarre avec Windows », ou demarrage-auto.bat).
Windows ne donne pas de dossier de travail à ce qu'il lance : on se place dans le dossier de Jarvis."""
import os
import sys
from pathlib import Path

racine = Path(__file__).resolve().parent.parent
os.chdir(racine)
sys.path.insert(0, str(racine))
sys.argv = ["jarvis", "--demarrage", *sys.argv[1:]]

from jarvis.__main__ import main  # noqa: E402

main()
