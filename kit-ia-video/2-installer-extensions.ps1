# A lancer sur le NOUVEAU PC, une fois ComfyUI installe. Installe les extensions necessaires
# et relie ComfyUI au dossier de modeles (NAS ou disque) sans rien recopier.
#   powershell -ExecutionPolicy Bypass -File 2-installer-extensions.ps1 -ComfyUI "C:\ComfyUI_windows_portable\ComfyUI" -Modeles "D:\IA-Video\models"
param([string]$ComfyUI = "", [string]$Modeles = "", [switch]$SansPause)
$ErrorActionPreference = "Stop"
if (-not $ComfyUI) { $ComfyUI = Read-Host "Dossier ComfyUI (celui qui contient custom_nodes et models)" }
if (-not (Test-Path (Join-Path $ComfyUI "custom_nodes"))) { Write-Host "custom_nodes introuvable dans $ComfyUI"; exit 1 }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Host "Installe d'abord Git : winget install Git.Git"; exit 1 }

$depots = @(
    "https://github.com/Comfy-Org/ComfyUI-Manager",          # gestionnaire d'extensions (cite par la doc officielle)
    "https://github.com/kijai/ComfyUI-KJNodes",              # requis par le flux officiel Wan Animate
    "https://github.com/Fannovel16/comfyui_controlnet_aux",  # requis par le flux officiel Wan Animate (pose, visage)
    "https://github.com/Gourieff/ComfyUI-ReActor",           # face swap photo et video
    "https://github.com/city96/ComfyUI-GGUF",                # lecture des modeles .gguf (a confirmer : non verifie)
    "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite" # lecture et ecriture de videos (a confirmer : non verifie)
)
Push-Location (Join-Path $ComfyUI "custom_nodes")
foreach ($d in $depots) {
    $nom = Split-Path $d -Leaf
    if (Test-Path $nom) { Write-Host "deja la : $nom"; continue }
    git clone --depth 1 $d
    if ($LASTEXITCODE -ne 0) { Write-Host "ECHEC : $nom (installe-le depuis ComfyUI-Manager)" -ForegroundColor Yellow }
}
Pop-Location
Write-Host "Extensions clonees. Leurs dependances s'installent au prochain demarrage via ComfyUI-Manager"
Write-Host "(bouton 'Install missing custom nodes'), et pour ReActor en lancant custom_nodes\ComfyUI-ReActor\install.bat."

if ($Modeles) {
    $yaml = Join-Path $ComfyUI "extra_model_paths.yaml"
    $base = $Modeles -replace "\\", "/"
    @"
jb_modeles:
    base_path: $base
    diffusion_models: diffusion_models
    unet: diffusion_models
    loras: loras
    text_encoders: text_encoders
    clip: text_encoders
    vae: vae
    clip_vision: clip_vision
    insightface: insightface
    facerestore_models: facerestore_models
    hyperswap: hyperswap
"@ | Set-Content -Path $yaml -Encoding UTF8
    Write-Host "ComfyUI lira les modeles dans $Modeles (fichier $yaml)."
}
if (-not $SansPause) { Read-Host "Entree pour fermer" }
