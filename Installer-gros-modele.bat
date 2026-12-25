@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Jarvis : gros modele local (26 milliards) ===
echo Telecharge deux candidats (environ 24 Go), les mesure sur ce PC et garde le meilleur.
if not exist .venv\Scripts\activate.bat (echo Lancez d abord Jarvis-Installer.bat. ^& pause ^& exit /b 1)
call .venv\Scripts\activate.bat
python outils\installer_local.py --profils gros --sans-hermes --choisir --oui %*
echo.
echo Le rapport est dans data\local-rapport.txt.
pause
