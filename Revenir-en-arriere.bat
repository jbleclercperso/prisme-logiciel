@echo off
rem Jarvis : revenir a la version d'avant la derniere mise a jour (copie de secours du dossier sauvegardes).
rem La memoire, les reglages de la voix et l'agenda restent ceux d'aujourd'hui.
title Jarvis
set "JARVIS_BAT=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText($env:JARVIS_BAT); $i=$t.IndexOf('#'+'PS#'); & ([scriptblock]::Create($t.Substring($i+4)))" && exit /b 0 || exit /b 1
#PS#
$ErrorActionPreference = 'Stop'
$essai = [bool]$env:JARVIS_INSTALL_SANS_LANCER      # banc d'essai : ni lancement ni attente d'une touche
$dossier = $env:JARVIS_INSTALL_DOSSIER
if (-not $dossier) { $dossier = Split-Path -Parent $env:JARVIS_BAT }
function Dire($texte) { Write-Host $texte }
function Fin($code, $message) {
    if ($message) { Write-Host ''; Write-Host $message }
    if (-not $essai -and $code -ne 0) { Write-Host ''; Read-Host 'Appuyez sur Entree pour fermer' | Out-Null }
    exit $code
}
function Version($racine) {
    $init = Join-Path $racine 'jarvis\__init__.py'
    if ((Test-Path -LiteralPath $init) -and ((Get-Content -LiteralPath $init -Raw) -match '__version__\s*=\s*"([^"]+)"')) { return $Matches[1] }
    return ''
}
$ici = Version $dossier
$marque = Join-Path $dossier 'data\version-installee.txt'
$commit = ''
if (Test-Path -LiteralPath $marque) { $commit = ((Get-Content -LiteralPath $marque -TotalCount 1) -split ' ')[0] }
function Commit($racine) {
    $m = Join-Path $racine 'data\version-installee.txt'
    if (Test-Path -LiteralPath $m) { return ((Get-Content -LiteralPath $m -TotalCount 1) -split ' ')[0] }
    return ''
}
$coffre = Join-Path $dossier 'sauvegardes'
$copie = $null
if (Test-Path -LiteralPath $coffre) {
    $copie = Get-ChildItem -LiteralPath $coffre -Directory |
        Where-Object { $_.Name -match '^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_' -and $_.Name -notmatch '_avant-retour$' -and (Version $_.FullName) } |
        Where-Object { (Version $_.FullName) -ne $ici -or ((Commit $_.FullName) -ne $commit) } |
        Sort-Object Name -Descending | Select-Object -First 1
}
if (-not $copie) { Fin 1 "Il n'y a pas de version precedente gardee sur ce PC." }
$cible = Version $copie.FullName
Dire "=== Jarvis : retour de la version $ici a la version $cible (copie du $($copie.Name.Substring(0, 10))) ==="

if (-not $essai) {
    Start-Sleep -Seconds 2
    try {
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dossier, [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    } catch {}
}

# la version qu'on quitte est gardee elle aussi
$quittee = Join-Path $coffre ((Get-Date -Format 'yyyy-MM-dd_HH-mm-ss') + '_' + $ici + '_avant-retour')
New-Item -ItemType Directory -Force -Path $quittee | Out-Null
foreach ($d in 'jarvis', 'outils') {
    robocopy (Join-Path $dossier $d) (Join-Path $quittee $d) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) { Fin 1 "Copie impossible : rien n'a ete change." }
}
$cfg = Join-Path $dossier 'config.yaml'
if (Test-Path -LiteralPath $cfg) { Copy-Item -LiteralPath $cfg -Destination (Join-Path $quittee 'config.yaml') }

foreach ($d in 'jarvis', 'outils') {
    robocopy (Join-Path $copie.FullName $d) (Join-Path $dossier $d) /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:3 /W:1 | Out-Null
    if ($LASTEXITCODE -ge 8) { Fin 1 "Copie impossible : fermez Jarvis puis recommencez." }
}
foreach ($d in 'creation', 'extensions', 'tests') {
    $la = Join-Path $copie.FullName $d
    if (Test-Path -LiteralPath $la) { robocopy $la (Join-Path $dossier $d) /E /XD __pycache__ /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null }
}
# les fichiers de la racine, sauf l'installateur et ce fichier-ci (les nouveaux savent faire une copie de secours)
robocopy $copie.FullName $dossier /XF Jarvis-Installer.bat Revenir-en-arriere.bat .env /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
$ErrorActionPreference = 'Continue'
if ($commit) { Set-Content -LiteralPath (Join-Path $dossier 'data\version-refusee.txt') -Value $commit -Encoding ascii }
$m = Join-Path $copie.FullName 'data\version-installee.txt'
if (Test-Path -LiteralPath $m) { Copy-Item -LiteralPath $m -Destination $marque -Force } else { Remove-Item -LiteralPath $marque -Force -ErrorAction SilentlyContinue }
Remove-Item -LiteralPath (Join-Path $dossier 'data\fichiers-poses.txt') -Force -ErrorAction SilentlyContinue
# les rappels de la 0.45 ont un renseignement de plus, que les versions d'avant ne savent pas lire
$python = Join-Path $dossier '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $python) {
    Push-Location $dossier
    try { & $python -c "import json, pathlib; p = pathlib.Path('data/rappels.json'); d = json.loads(p.read_text(encoding='utf-8')) if p.exists() else []; p.write_text(json.dumps([x[:2] for x in d], ensure_ascii=False), encoding='utf-8') if d else None" 2>$null } catch {}
    Pop-Location
}
Dire "Jarvis $cible est de retour."
if (-not $essai) { Start-Process -FilePath (Join-Path $dossier '.venv\Scripts\pythonw.exe') -ArgumentList '-m', 'jarvis' -WorkingDirectory $dossier }
Fin 0 ''
