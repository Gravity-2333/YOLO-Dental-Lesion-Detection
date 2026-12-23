param(
    [Parameter(Mandatory = $true)][string]$Workspace,
    [string]$Python = "python",
    [ValidateRange(1, 3600)][int]$Timeout = 120
)

$ErrorActionPreference = "Stop"
# Send only to the workspace's authenticated private host channel. Never kill by PID/name/port.
& $Python (Join-Path $PSScriptRoot "host_maintenance.py") --workspace $Workspace --timeout $Timeout shutdown
exit $LASTEXITCODE
