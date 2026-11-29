param(
    [switch]$Smoke,
    [switch]$OfflineDemo,
    [string]$DataDirectory
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Install the development dependencies as documented in README.md.'
}

$desktopArgs = @()
if ($Smoke) { $desktopArgs += '--smoke' }
if ($OfflineDemo) { $desktopArgs += '--offline-demo' }
if ($DataDirectory) { $desktopArgs += @('--data-dir', $DataDirectory) }

& $python -X faulthandler (Join-Path $PSScriptRoot 'desktop\main.py') @desktopArgs
exit $LASTEXITCODE
