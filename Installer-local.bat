@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Jarvis en local : Ollama, modeles, mesures ===
if not exist .venv\Scripts\activate.bat (echo Lancez d abord install.bat. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python outils\installer_local.py %*
echo.
echo Le rapport est dans data\local-rapport.txt : envoyez-le pour le choix des modeles.
pause
