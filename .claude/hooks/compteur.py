"""Compte les demandes de la session. Toutes les 8 demandes, rappelle à l'assistant de proposer une
session neuve (le texte écrit ici est ajouté au contexte de la demande)."""
import json
import os
import sys
import tempfile

try:
    data = json.load(sys.stdin)
except ValueError:
    data = {}
session = "".join(c for c in str(data.get("session_id", "session")) if c.isalnum() or c in "-_")[:80]
path = os.path.join(tempfile.gettempdir(), f"jarvis-demandes-{session}.txt")
try:
    count = int(open(path).read()) + 1
except (OSError, ValueError):
    count = 1
try:
    open(path, "w").write(str(count))
except OSError:
    pass
big = len(str(data.get("prompt", ""))) > 1200
if count % 8 == 0 or (big and count > 3):
    why = f"{count} demandes dans cette session" if count % 8 == 0 else "grosse demande dans une session déjà entamée"
    print(f"[Rappel automatique : {why}. Applique la règle « Sessions courtes et relais » de CLAUDE.md : mets "
          "RELAIS.md à jour, pousse, ouvre toi-même une session neuve avec create_session (en y recopiant la "
          "demande si elle est grosse) et dis à JB en une ligne quel titre ouvrir.]")
