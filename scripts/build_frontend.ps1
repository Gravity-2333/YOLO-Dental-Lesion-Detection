[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$frontendRoot = Join-Path $projectRoot "frontend"
$distRoot = Join-Path $frontendRoot "dist"

function Invoke-BuildStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Build step failed with exit code $LASTEXITCODE. Build stopped; do not publish the output."
    }
}

# Resolve executables before exporting or installing anything. No shell-built command strings.
$pythonProgram = (Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$npmProgram = (Get-Command "npm.cmd" -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$nodeProgram = (Get-Command "node.exe" -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
foreach ($folder in @($projectRoot, $frontendRoot)) {
    if ((Get-Item -LiteralPath $folder).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Build paths must not be links or junctions."
    }
}
if (Test-Path -LiteralPath $distRoot) {
    if ((Get-Item -LiteralPath $distRoot).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "The generated dist directory must not be a link or junction."
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $frontendRoot "package-lock.json") -PathType Leaf)) {
    throw "The checked-in frontend lockfile is required."
}

Push-Location $projectRoot
try {
    Invoke-BuildStep -Program $nodeProgram -Arguments @("--version")
    Invoke-BuildStep -Program $npmProgram -Arguments @("--version")
    Invoke-BuildStep -Program $pythonProgram -Arguments @("scripts/export_openapi.py")
    Push-Location $frontendRoot
    try {
        if (-not $SkipInstall) {
            # Fail on package engine mismatches rather than merely printing warnings.
            Invoke-BuildStep -Program $npmProgram -Arguments @("ci", "--engine-strict")
        } else {
            Write-Warning "Skipping installation: this run does not verify a clean lockfile install."
        }
        Invoke-BuildStep -Program $npmProgram -Arguments @("run", "generate:api")
        Invoke-BuildStep -Program $npmProgram -Arguments @("run", "typecheck")
        Invoke-BuildStep -Program $npmProgram -Arguments @("run", "build:application")
    } finally {
        Pop-Location
    }
    $metadata = Get-Content -LiteralPath (Join-Path $distRoot "build-meta.json") -Raw | ConvertFrom-Json
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        $schemaBytes = [IO.File]::ReadAllBytes((Join-Path $projectRoot "docs/api/openapi.json"))
        $schemaHash = [BitConverter]::ToString($hasher.ComputeHash($schemaBytes)).Replace("-", "").ToLowerInvariant()
    } finally {
        $hasher.Dispose()
    }
    if ($metadata.mode -ne "application" -or $metadata.api_schema_sha256 -cne $schemaHash) {
        throw "Built frontend mode or API contract does not match. Do not publish the output."
    }
    # Reuse the runtime's file/path/manifest checks and current API identity check.
    Invoke-BuildStep -Program $pythonProgram -Arguments @("scripts/preflight.py", "--frontend-dist", $distRoot, "--format", "text")
    Write-Host "Application build verified: $($metadata.build_id)"
    Write-Host "Output: $distRoot"
    Write-Host "No service was started or deployed. Workspace/model/device acceptance is still required."
} finally {
    Pop-Location
}
