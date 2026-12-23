[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Workspace,
    [string]$FrontendDist,
    [string]$Python = 'python',
    [ValidateRange(1, 65535)][int]$Port = 8007,
    [string]$LanAddress,
    [string[]]$AllowedClients = @()
)

$ErrorActionPreference = 'Stop'
if (-not $FrontendDist) {
    $FrontendDist = Join-Path $PSScriptRoot '../frontend/dist'
}
$pythonProgram = (Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$workspacePath = (Resolve-Path -LiteralPath $Workspace).Path
$frontendPath = (Resolve-Path -LiteralPath $FrontendDist).Path
if (-not (Test-Path -LiteralPath $workspacePath -PathType Container) -or
    -not (Test-Path -LiteralPath $frontendPath -PathType Container)) {
    throw 'Workspace and frontend build must be existing directories.'
}

$hostAddress = '127.0.0.1'
$network = @()
if ($LanAddress) {
    if (-not $AllowedClients.Count) { throw 'LAN HTTP requires an explicit allowed client network.' }
    $hostAddress = $LanAddress
    $network += '--lan-http'
    foreach ($client in $AllowedClients) { $network += @('--allow-client', $client) }
} elseif ($AllowedClients.Count) {
    throw 'Specify LanAddress when allowing LAN clients.'
}

$options = @('--workspace', $workspacePath, '--require-current-workspace', '--frontend-dist', $frontendPath,
    '--host', $hostAddress, '--port', "$Port") + $network

& $pythonProgram (Join-Path $PSScriptRoot 'preflight.py') @options --models warn --format text
if ($LASTEXITCODE -ne 0) {
    throw "Startup checks failed with exit code $LASTEXITCODE. The server was not started."
}

& $pythonProgram (Join-Path $PSScriptRoot 'start_api.py') @options
exit $LASTEXITCODE
