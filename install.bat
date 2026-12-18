@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Installation de Jarvis ===
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version || (echo Python introuvable. Installez Python 3.11+ depuis https://www.python.org/downloads/ en cochant "Add to PATH". & pause & exit /b 1)
%PY% -m venv .venv || (echo Echec de creation du venv & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo Echec installation du coeur & pause & exit /b 1)
pip install -r requirements-voix.txt || echo [!] Une partie de la voix n'a pas pu s'installer : le mode texte fonctionnera quand meme.
pip install -r requirements-voix-locale.txt || echo [!] Voix locale Piper non installee : la voix Edge reste en service.
where nvidia-smi >nul 2>nul && (echo Carte NVIDIA detectee : bibliotheques CUDA pour l'ecoute rapide... & pip install -r requirements-carte.txt || echo [!] CUDA non installe : l'ecoute restera sur le processeur.)
if not exist .env copy .env.example .env >nul
echo.
echo === Termine. ===
powershell -NoProfile -ExecutionPolicy Bypass -File outils\raccourci.ps1
python -m jarvis --diagnostic
echo.
echo Jarvis reflechit en local, sur ce PC : lancez maintenant Installer-local.bat (Ollama et les modeles).
echo Pour passer par l abonnement Claude a la place : Connexion-Claude.bat, puis fournisseur: forfait dans config.yaml.
echo Ensuite : Jarvis.bat (voix) ou Jarvis-texte.bat (clavier).
pause
