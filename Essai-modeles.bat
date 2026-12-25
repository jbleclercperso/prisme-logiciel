@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Jarvis : quel est mon meilleur modele ? ===
echo Teste les modeles deja installes dans Ollama, sans rien telecharger ni rien ouvrir. 25 minutes au plus.
echo Fermer cette fenetre arrete l essai ; Ctrl+C aussi, et remet les modeles d avant.
if not exist .venv\Scripts\activate.bat (echo Lancez d abord Jarvis-Installer.bat. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python outils\essai_modeles.py %*
echo.
echo Le tableau est dans data\essai-modeles.txt.
pause
