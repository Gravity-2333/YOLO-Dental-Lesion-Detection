$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
& node (Join-Path $projectRoot 'frontend/node_modules/vite/bin/vite.js') --config (Join-Path $PSScriptRoot 'vite.config.mjs') --configLoader native
exit $LASTEXITCODE
