@echo off
chcp 65001 >nul
rem Les 17 essais de validation de la mission, avec mesures. Fermer Jarvis avant de lancer.
rem Rapport : data\validation-rapport.txt (a renvoyer).
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python -m jarvis --validation %*
echo.
echo Rapport : data\validation-rapport.txt
pause
