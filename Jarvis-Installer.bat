@echo off
rem Jarvis en un clic : telecharge la version validee, l'installe ou la met a jour, puis lance Jarvis.
rem Un seul fichier : double-cliquez, c'est tout. Les reglages et la memoire (data, .env, config.yaml) sont gardes.
title Jarvis
set "JARVIS_BAT=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText($env:JARVIS_BAT); $i=$t.IndexOf('#'+'PS#'); & ([scriptblock]::Create($t.Substring($i+4)))"
exit /b %ERRORLEVEL%
#PS#
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$depot = 'jbleclercperso/prisme-logiciel'
$branche = 'ccr-4ebd9c8f-428bf3'
$essai = [bool]$env:JARVIS_INSTALL_SANS_LANCER      # banc d'essai : ni lancement ni attente d'une touche
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

function Dire($texte) { Write-Host $texte }
function Fin($code, $message) {
    if ($message) { Write-Host ''; Write-Host $message }
    try { Stop-Transcript | Out-Null } catch {}
    if (-not $essai -and $code -ne 0) { Write-Host ''; Read-Host 'Appuyez sur Entree pour fermer' | Out-Null }
    exit $code
}
function Lancer($dossier) {
    if ($essai) { return }
    $pythonw = Join-Path $dossier '.venv\Scripts\pythonw.exe'
    Start-Process -FilePath $pythonw -ArgumentList '-m', 'jarvis' -WorkingDirectory $dossier
}

# ---------------------------------------------------------------- 1. le dossier de Jarvis
$ici = Split-Path -Parent $env:JARVIS_BAT
$dossier = $env:JARVIS_INSTALL_DOSSIER
if (-not $dossier -and (Test-Path (Join-Path $ici 'jarvis\__init__.py'))) { $dossier = $ici }
if (-not $dossier) {
    try {
        $lien = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'
        if (Test-Path $lien) {
            $ancien = (New-Object -ComObject WScript.Shell).CreateShortcut($lien).WorkingDirectory
            if ($ancien -and (Test-Path (Join-Path $ancien 'jarvis\__init__.py'))) { $dossier = $ancien }
        }
    } catch {}
}
if (-not $dossier) { $dossier = Join-Path $env:USERPROFILE 'Jarvis' }
New-Item -ItemType Directory -Force -Path (Join-Path $dossier 'data') | Out-Null
try { Start-Transcript -Path (Join-Path $dossier 'data\installation.log') -Force | Out-Null } catch {}
Dire "=== Jarvis ==="
Dire "Dossier : $dossier"

# ---------------------------------------------------------------- 2. la version validee
$marque = Join-Path $dossier 'data\version-installee.txt'
$installee = ''
if (Test-Path $marque) { $installee = ((Get-Content $marque -TotalCount 1) -split ' ')[0] }
$pret = Test-Path (Join-Path $dossier '.venv\Scripts\pythonw.exe')
$sha = $env:JARVIS_INSTALL_SHA
$version = ''
if (-not $sha) {
    # VERSION-VALIDEE depuis la 0.45 ; STABLE reste a la 0.44 pour les anciens installateurs, qui ne font pas de copie de secours
    foreach ($nom in 'VERSION-VALIDEE', 'STABLE') {
        try {
            $ligne = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 "https://raw.githubusercontent.com/$depot/$branche/$nom").Content
            $mots = ($ligne -split "`n")[0].Trim() -split ' '
            if ($mots[0] -match '^[0-9a-f]{40}$') {
                $sha = $mots[0]
                if ($mots.Count -gt 1) { $version = $mots[1] }
                break
            }
        } catch {}
    }
    if (-not $sha) {
        if ($installee -and $pret) { Dire "Pas d'acces a Internet : je lance la version deja installee."; Lancer $dossier; Fin 0 '' }
        Fin 1 "Impossible de joindre GitHub pour telecharger Jarvis. Verifiez la connexion Internet puis recommencez."
    }
}
if ($sha -notmatch '^[0-9a-f]{40}$') { Fin 1 "Version validee illisible. Recommencez dans quelques minutes." }

if ($sha -eq $installee -and $pret) {
    Dire "Jarvis est a jour. Lancement."
    Lancer $dossier
    Fin 0 ''
}

# ---------------------------------------------------------------- 3. fermer Jarvis s'il tourne dans ce dossier
if (-not $essai) {
    Start-Sleep -Seconds 2
    try {
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dossier, [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    } catch {}
}

# ---------------------------------------------------------------- 4. telecharger et poser les fichiers
Dire "Telechargement de Jarvis $version..."
$tmp = Join-Path $env:TEMP ('jarvis-maj-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$zip = Join-Path $tmp 'jarvis.zip'
try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 300 "https://codeload.github.com/$depot/zip/$sha" -OutFile $zip
    Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
} catch { Fin 1 "Le telechargement a echoue : $($_.Exception.Message)" }
$source = (Get-ChildItem -LiteralPath $tmp -Directory | Select-Object -First 1).FullName
if (-not $source -or -not (Test-Path (Join-Path $source 'jarvis\__init__.py'))) { Fin 1 "Archive inattendue : rien n'a ete change." }

# ---------------------------------------------------------------- 4 bis. copie de secours, avant d'ecrire quoi que ce soit
$codes = @('jarvis', 'outils')
function Relatifs($racine) {
    foreach ($c in $codes) {
        $r = Join-Path $racine $c
        if (Test-Path -LiteralPath $r) {
            Get-ChildItem -LiteralPath $r -Recurse -File | Where-Object { $_.FullName -notmatch '[\\/]__pycache__[\\/]' } |
                ForEach-Object { $_.FullName.Substring($racine.Length).TrimStart('\', '/') }
        }
    }
}
$copie = ''
$init = Join-Path $dossier 'jarvis\__init__.py'
if (Test-Path -LiteralPath $init) {
    $avant = 'inconnue'
    if ((Get-Content -LiteralPath $init -Raw) -match '__version__\s*=\s*"([^"]+)"') { $avant = $Matches[1] }
    Dire "Copie de secours de la version $avant..."
    $coffre = Join-Path $dossier 'sauvegardes'
    $copie = Join-Path $coffre ((Get-Date -Format 'yyyy-MM-dd_HH-mm-ss') + '_' + $avant)
    New-Item -ItemType Directory -Force -Path $copie | Out-Null
    robocopy $dossier $copie /XF .env /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
    $rate = $LASTEXITCODE -ge 8
    foreach ($d in 'jarvis', 'outils', 'creation', 'extensions', 'tests') {
        if (Test-Path -LiteralPath (Join-Path $dossier $d)) {
            robocopy (Join-Path $dossier $d) (Join-Path $copie $d) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
            if ($LASTEXITCODE -ge 8) { $rate = $true }
        }
    }
    robocopy (Join-Path $dossier 'data') (Join-Path $copie 'data') *.json version-installee.txt /MAX:5000000 /NFL /NDL /NJH /NJS /NP /R:1 /W:1 | Out-Null
    if ($rate -or -not (Test-Path -LiteralPath (Join-Path $copie 'jarvis\__init__.py'))) { Fin 1 "La copie de secours a echoue : rien n'a ete change." }
    Get-ChildItem -LiteralPath $coffre -Directory | Where-Object { $_.Name -match '^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_' } |
        Sort-Object Name -Descending | Select-Object -Skip 6 | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

# ce que la version precedente avait pose : pour reconnaitre ce qui a ete ajoute ou retouche sur ce PC
$suivi = Join-Path $dossier 'data\fichiers-poses.txt'
$poses = @{}
if (Test-Path -LiteralPath $suivi) {
    foreach ($l in Get-Content -LiteralPath $suivi -Encoding UTF8) { $p = $l -split ' ', 2; if ($p.Count -eq 2) { $poses[$p[1]] = $p[0] } }
}
$neufs = @(Relatifs $source)
$retouches = @()
foreach ($f in @($poses.Keys)) {
    $la = Join-Path $dossier $f
    if (Test-Path -LiteralPath $la) {
        if ((Get-FileHash -LiteralPath $la -Algorithm SHA1).Hash -ne $poses[$f]) { $retouches += $f }
        elseif ($neufs -notcontains $f) { Remove-Item -LiteralPath $la -Force -ErrorAction SilentlyContinue }     # pose par nous, retire de la nouvelle version
    }
}
$ajouts = @(Relatifs $dossier | Where-Object { $neufs -notcontains $_ })

Dire "Mise en place des fichiers (reglages et memoire gardes)..."
$garder = @('.env')
if (Test-Path (Join-Path $dossier 'config.yaml')) { $garder += 'config.yaml' }
robocopy $source $dossier /E /XD data .venv .git __pycache__ jarvis outils sauvegardes /XF $garder /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
if ($LASTEXITCODE -ge 8) { Fin 1 "Copie des fichiers impossible (dossier ouvert ailleurs ?)." }
foreach ($code in $codes) {      # /E et pas /MIR : ce qui a ete ajoute sur ce PC reste
    robocopy (Join-Path $source $code) (Join-Path $dossier $code) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) { Fin 1 "Copie du programme impossible : fermez Jarvis puis recommencez." }
}
$neufs | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $dossier $_) -Algorithm SHA1).Hash + ' ' + $_ } | Set-Content -LiteralPath $suivi -Encoding UTF8
if ($ajouts.Count) { Dire "Fichiers ajoutes sur ce PC, gardes : $($ajouts -join ', ')" }
if ($retouches.Count) { Dire "Fichiers retouches sur ce PC, remplaces par la nouvelle version (les tiens sont dans $copie) : $($retouches -join ', ')" }
if (-not (Test-Path (Join-Path $dossier 'Jarvis-Installer.bat'))) { Copy-Item -LiteralPath $env:JARVIS_BAT -Destination (Join-Path $dossier 'Jarvis-Installer.bat') }
if (-not (Test-Path (Join-Path $dossier '.env')) -and (Test-Path (Join-Path $dossier '.env.example'))) {
    Copy-Item (Join-Path $dossier '.env.example') (Join-Path $dossier '.env')
}
Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue

# ---------------------------------------------------------------- 5. Python et ses bibliotheques
$ErrorActionPreference = 'Continue'
$python = Join-Path $dossier '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $base = $null
    if (Get-Command py -ErrorAction SilentlyContinue) { $base = @('py', '-3') }
    elseif ((Get-Command python -ErrorAction SilentlyContinue) -and ((& python --version 2>&1) -match '^Python 3')) { $base = @('python') }
    if (-not $base -and (Get-Command winget -ErrorAction SilentlyContinue)) {
        Dire "Python manque : installation (une fois)..."
        winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Null
        $neuf = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (Test-Path $neuf) { $base = @($neuf) }
    }
    if (-not $base) {
        Start-Process 'https://www.python.org/downloads/'
        Fin 1 "Python manque. Installez-le depuis la page qui vient de s'ouvrir (cochez 'Add to PATH'), puis relancez ce fichier."
    }
    Dire "Preparation de Python..."
    $reste = @()
    if ($base.Count -gt 1) { $reste = $base[1..($base.Count - 1)] }
    & $base[0] @reste -m venv (Join-Path $dossier '.venv')
    if (-not (Test-Path $python)) { Fin 1 "Python n'a pas pu preparer son environnement." }
}
$listes = @('requirements.txt', 'requirements-voix.txt', 'requirements-voix-locale.txt')
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { $listes += 'requirements-carte.txt' }
$empreinte = ($listes | ForEach-Object { $f = Join-Path $dossier $_; if (Test-Path $f) { (Get-FileHash $f -Algorithm SHA1).Hash } }) -join '-'
$marqueLib = Join-Path $dossier 'data\bibliotheques.txt'
$deja = ''
if (Test-Path $marqueLib) { $deja = (Get-Content $marqueLib -TotalCount 1) }
if ($empreinte -ne $deja) {
    Dire "Installation des bibliotheques (quelques minutes la premiere fois)..."
    & $python -m pip install -q --disable-pip-version-check --upgrade pip
    $complet = $true
    foreach ($liste in $listes) {
        $f = Join-Path $dossier $liste
        if (-not (Test-Path $f)) { continue }
        & $python -m pip install -q --disable-pip-version-check -r $f
        if ($LASTEXITCODE -ne 0) {
            if ($liste -eq 'requirements.txt') { Fin 1 "Les bibliotheques de base n'ont pas pu s'installer. Le detail est dans data\installation.log." }
            Dire "[!] $liste : installation incomplete, Jarvis marchera quand meme (voix ou carte reduite)."
            $complet = $false
        }
    }
    if ($complet) { Set-Content -Path $marqueLib -Value $empreinte -Encoding ascii }
}

# ---------------------------------------------------------------- 6. raccourci, marque de version, lancement
try { & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dossier 'outils\raccourci.ps1') | Out-Null } catch {}
Set-Content -Path $marque -Value "$sha $version" -Encoding ascii
if ($copie) { Dire "Pour revenir a la version d'avant : double-cliquez sur Revenir-en-arriere.bat (ou dites : reviens a la version d'avant)." }
Dire "Jarvis $version est installe. Lancement."
Lancer $dossier
Fin 0 ''
