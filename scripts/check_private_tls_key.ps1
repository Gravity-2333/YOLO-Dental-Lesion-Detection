$ErrorActionPreference = 'Stop'
$tlsKeyPath = [Environment]::GetEnvironmentVariable('DENTAL_TLS_KEY')
if (-not [IO.Path]::IsPathRooted($tlsKeyPath)) { throw 'Absolute TLS key path required' }
if (([IO.File]::GetAttributes($tlsKeyPath) -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Linked TLS key' }
$tlsOwner = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$tlsAllowed = @($tlsOwner, 'S-1-5-18') | Select-Object -Unique
$tlsAcl = [IO.File]::GetAccessControl($tlsKeyPath)
if ($tlsAcl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $tlsOwner) { throw 'TLS key owner mismatch' }
$tlsRules = @($tlsAcl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
if ($tlsRules.Count -eq 0) { throw 'TLS key access rules missing' }
$tlsReadable = $false
foreach ($rule in $tlsRules) {
    if ($rule.IdentityReference.Value -notin $tlsAllowed -or $rule.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow) { throw 'Unsafe TLS key permissions' }
    if ($rule.IdentityReference.Value -eq $tlsOwner -and ($rule.FileSystemRights -band [Security.AccessControl.FileSystemRights]::ReadData)) { $tlsReadable = $true }
}
if (-not $tlsReadable) { throw 'TLS key is not readable by owner' }
'{"private":true}'
