@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Jarvis : installation de Hermes Agent (taches complexes) ===
if not exist .venv\Scripts\activate.bat (echo Lancez d abord install.bat. & pause & exit /b 1)
call .venv\Scripts\activate.bat
python outils\installer_hermes.py %*
echo.
echo Le rapport est dans data\hermes-rapport.txt : envoyez-le.
pause
