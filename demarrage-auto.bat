@echo off
chcp 65001 >nul
rem Jarvis se lance a chaque ouverture de session Windows (sans fenetre noire).
rem Pour annuler : demarrage-auto.bat non   (ou dire a Jarvis : ne demarre plus avec Windows)
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set CHOIX=%1
if "%CHOIX%"=="" set CHOIX=oui
python -m jarvis --demarrage-windows %CHOIX%
pause
