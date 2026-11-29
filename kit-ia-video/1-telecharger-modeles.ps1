# Telecharge les modeles listes dans modeles.csv vers un dossier (NAS ou disque local),
# ranges comme ComfyUI les attend. Reprend la ou il s'est arrete si on le relance.
#   Clic droit > "Executer avec PowerShell", ou :
#   powershell -ExecutionPolicy Bypass -File 1-telecharger-modeles.ps1 -Destination "\\MONNAS\home\IA-Video" -Profil essentiel
param(
    [string]$Destination = "",
    [ValidateSet("essentiel", "essentiel12", "complet", "h3")][string]$Profil = "essentiel",
    [string]$Liste = "",
    [switch]$SansPause
)
$ErrorActionPreference = "Stop"
if (-not $Destination) {
    $Destination = Read-Host "Dossier de destination (exemple \\MONNAS\home\IA-Video ou D:\IA-Video)"
}
if (-not $Destination) { Write-Host "Aucun dossier indique."; exit 1 }
New-Item -ItemType Directory -Force -Path $Destination | Out-Null

if (-not $Liste) { $Liste = Join-Path $PSScriptRoot "modeles.csv" }
$lignes = @(Import-Csv -Path $Liste -Delimiter ";")
if ($Profil -eq "essentiel") { $lignes = @($lignes | Where-Object { $_.profil -eq "essentiel" }) }
elseif ($Profil -eq "essentiel12") { $lignes = @($lignes | Where-Object { ($_.profil -eq "essentiel" -and $_.chemin -notmatch "Q5_K_M") -or $_.profil -eq "leger" }) }
elseif ($Profil -eq "complet") { $lignes = @($lignes | Where-Object { $_.profil -ne "h3" }) }
else { $lignes = @($lignes | Where-Object { $_.profil -eq "h3" }) }
$total = ($lignes | ForEach-Object { [double]::Parse($_.taille_go, [Globalization.CultureInfo]::InvariantCulture) } | Measure-Object -Sum).Sum
Write-Host ("{0} fichiers, environ {1:N0} Go, vers {2}" -f $lignes.Count, $total, $Destination)

$echecs = @()
$n = 0
foreach ($l in $lignes) {
    $n++
    $nom = Split-Path $l.chemin -Leaf
    $dossier = Join-Path $Destination ($l.dossier -replace "/", "\")
    New-Item -ItemType Directory -Force -Path $dossier | Out-Null
    $cible = Join-Path $dossier $nom
    $url = "https://huggingface.co/" + $l.depot + "/resolve/main/" + [uri]::EscapeUriString($l.chemin)
    $attendu = [double]::Parse($l.taille_go, [Globalization.CultureInfo]::InvariantCulture) * 1GB
    if ((Test-Path $cible) -and $attendu -gt 0.01GB -and ((Get-Item $cible).Length -ge $attendu * 0.985)) {
        Write-Host ("[{0}/{1}] deja la : {2}" -f $n, $lignes.Count, $nom)
        continue
    }
    Write-Host ("[{0}/{1}] {2}  ({3} Go) - {4}" -f $n, $lignes.Count, $nom, $l.taille_go, $l.usage)
    & curl.exe -L -C - --retry 8 --retry-delay 5 --fail -o $cible $url
    if ($LASTEXITCODE -ne 0) { $echecs += $nom; Write-Host "   ECHEC (code $LASTEXITCODE)" -ForegroundColor Red }
}

$zip = Join-Path $Destination "models\insightface\models\buffalo_l.zip"
$cibleZip = Join-Path $Destination "models\insightface\models\buffalo_l"
if ((Test-Path $zip) -and -not (Test-Path $cibleZip)) {
    Expand-Archive -Path $zip -DestinationPath $cibleZip
    Write-Host "buffalo_l decompresse."
}
Copy-Item $Liste (Join-Path $Destination "modeles.csv") -Force
$flux = Join-Path $PSScriptRoot "workflows"
if (Test-Path $flux) { Copy-Item $flux -Destination $Destination -Recurse -Force }
if ($echecs.Count) {
    Write-Host ("Termine avec {0} echec(s) : {1}. Relance le script pour reprendre." -f $echecs.Count, ($echecs -join ", ")) -ForegroundColor Yellow
} else {
    Write-Host "Tout est telecharge." -ForegroundColor Green
}
if (-not $SansPause) { Read-Host "Entree pour fermer" }
if ($echecs.Count) { exit 1 }
