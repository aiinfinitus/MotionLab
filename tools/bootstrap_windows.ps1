# MotionLab — bootstrap local de desenvolvimento Windows.
# Nao instala nada globalmente, nao baixa modelos e nao baixa browsers Chromium.
# Requer py launcher com Python 3.14.2 e Node/npm no PATH para a parte Node opcional.

param(
    [switch]$IncludeNode
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$PythonVersion = (& py -3.14 -c "import sys; print('.'.join(map(str, sys.version_info[:3])))").Trim()
if ($PythonVersion -ne "3.14.2") {
    throw "Python 3.14.2 exigido para o ambiente reproduzivel; encontrado: $PythonVersion"
}

if (-not (Test-Path ".venv")) {
    & py -3.14 -m venv .venv
}

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
& $VenvPython -m pip install --disable-pip-version-check -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install falhou" }

if ($IncludeNode) {
    $NodeVersion = (& node --version).Trim()
    if ($NodeVersion -ne "v22.22.2") {
        throw "Node v22.22.2 exigido para a suite vendorizada; encontrado: $NodeVersion"
    }
    Push-Location (Join-Path $RepoRoot "vendor\scene_engine")
    try {
        $env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = "1"
        & npm ci --ignore-scripts
        if ($LASTEXITCODE -ne 0) { throw "npm ci falhou" }
    }
    finally {
        Pop-Location
    }
}

& $VenvPython tools\diagnose_environment.py --output artifacts\environment_diagnostic.json | Out-Null
Write-Host "Bootstrap concluido. Diagnostico: artifacts\environment_diagnostic.json"
