$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$buildRoot = Join-Path $root ('.tools\portable-' + [guid]::NewGuid().ToString('N'))
Push-Location (Join-Path $root 'frontend')
try {
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
} finally { Pop-Location }

Push-Location $root
try {
    $freeze = @('--noconfirm', '--noupx', '--onedir', '--windowed', '--name', 'TG Radar',
        '--paths', "$root\backend", '--add-data', "$root\backend\tg_radar\demo_seed.json:tg_radar",
        '--add-data', "$root\backend\tg_radar\source_catalog.json:tg_radar", '--collect-data', 'webview',
        '--icon', "$PSScriptRoot\tg-radar.ico", '--add-data', "$PSScriptRoot\tg-radar.ico:desktop",
        '--hidden-import', 'webview.platforms.winforms', '--add-data', "$root\frontend\dist:frontend/dist",
        '--add-data', "$root\frontend\src\i18n\en.json:frontend/src/i18n",
        '--distpath', "$buildRoot\dist", '--workpath', "$buildRoot\work", '--specpath', $buildRoot,
        'desktop/main.py')
    & $python -m PyInstaller @freeze
    if ($LASTEXITCODE -ne 0) { throw 'Portable build failed.' }
    $app = Join-Path $buildRoot 'dist\TG Radar'
    Set-Content -LiteralPath (Join-Path $app 'Offline demo.cmd') -Encoding Ascii -Value @(
        '@echo off',
        'start "" "%~dp0TG Radar.exe" --offline-demo'
    )
    & $python (Join-Path $PSScriptRoot 'collect-notices.py') $app
    if ($LASTEXITCODE -ne 0) { throw 'Third-party notice collection failed.' }
    Write-Output $app
} finally { Pop-Location }
