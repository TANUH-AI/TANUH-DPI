# Builds one desktop app on Windows. Needs Python 3.12 and Node.js. No model files are needed or packed.
#   powershell -ExecutionPolicy Bypass -File desktop\build_windows.ps1 balsuraksha|karyoai
param([Parameter(Mandatory)][ValidateSet("balsuraksha", "karyoai")][string]$App)
$ErrorActionPreference = "Stop"
function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }
$Repo = Split-Path $PSScriptRoot -Parent
$Name = @{ balsuraksha = "Balsuraksha"; karyoai = "KaryoAI" }[$App]
$Ui = Join-Path $Repo (@{ balsuraksha = "malnutrition\ui"; karyoai = "karyotype\ui" }[$App])
$Build = "$PSScriptRoot\.build"; $Dist = "$PSScriptRoot\dist"; $Venv = "$Build\venv"

Push-Location $Ui
try {
    if (-not (Test-Path node_modules)) { npm ci; Assert-Ok "npm ci" }
    npm run build; Assert-Ok "page build"
} finally { Pop-Location }

if (-not (Test-Path "$Venv\Scripts\python.exe")) { py -3.12 -m venv $Venv; Assert-Ok "venv" }
& "$Venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check --timeout 90 --retries 10 -r "$PSScriptRoot\requirements.txt"
Assert-Ok "pip install"
Push-Location $Repo
try {
    & "$Venv\Scripts\python.exe" -m PyInstaller desktop\app.spec --noconfirm --clean --log-level WARN --distpath $Dist --workpath "$Build\work-$App" -- $App
    Assert-Ok "PyInstaller"
} finally { Pop-Location }

$Report = "$Build\selftest-$App.json"
$run = Start-Process "$Dist\$Name\$Name.exe" -ArgumentList "--selftest `"$Report`"" -Wait -PassThru
if ($run.ExitCode -ne 0) { Get-Content $Report; throw "self-test failed" }
$Zip = "$Dist\$Name-windows-x86_64.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
& "$env:SystemRoot\System32\tar.exe" -a -c -f $Zip -C $Dist $Name; Assert-Ok "zip"
Get-FileHash $Zip -Algorithm SHA256 | Format-List
