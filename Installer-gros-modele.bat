@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Jarvis : le meilleur modele local pour ce PC ===
echo Telecharge les gros modeles qui tiennent sur la carte graphique (28 Go environ), les regle, les compare avec
echo le modele actuel et garde le meilleur. Rien n est supprime. Ferme ComfyUI pour la comparaison.
echo Ctrl+C arrete ; relancer reprend ou il en etait. Pour voir sans rien telecharger : ajouter --verifier
if not exist .venv\Scripts\activate.bat (echo Lancez d abord Jarvis-Installer.bat. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python outils\meilleur_modele.py %*
echo.
echo Le detail est dans data\meilleur-modele.txt, le tableau dans data\essai-modeles.txt.
pause
