$ErrorActionPreference = 'Stop'
$controlTarget = [Environment]::GetEnvironmentVariable('DENTAL_CONTROL_TARGET')
$controlMode = [Environment]::GetEnvironmentVariable('DENTAL_CONTROL_MODE')
if (-not [IO.Path]::IsPathRooted($controlTarget)) { throw 'Absolute control directory required' }
$controlSid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$systemSid = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
if ($controlMode -eq 'create') {
    if ([IO.Directory]::Exists($controlTarget) -or [IO.File]::Exists($controlTarget)) { throw 'Control directory already exists' }
    $directoryAcl = [Security.AccessControl.DirectorySecurity]::new()
    $directoryAcl.SetAccessRuleProtection($true, $false)
    $directoryAcl.SetOwner($controlSid)
    foreach ($grantSid in @($controlSid, $systemSid)) {
        $accessRule = [Security.AccessControl.FileSystemAccessRule]::new(
            $grantSid, [Security.AccessControl.FileSystemRights]::FullControl,
            ([Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit),
            [Security.AccessControl.PropagationFlags]::None, [Security.AccessControl.AccessControlType]::Allow)
        $directoryAcl.AddAccessRule($accessRule)
    }
    $null = [IO.Directory]::CreateDirectory($controlTarget, $directoryAcl)
} elseif ($controlMode -ne 'check') { throw 'Invalid mode' }
if (([IO.File]::GetAttributes($controlTarget) -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Linked control directory' }
$actualAcl = [IO.Directory]::GetAccessControl($controlTarget)
if (-not $actualAcl.AreAccessRulesProtected -or $actualAcl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $controlSid.Value) { throw 'Control owner or inheritance mismatch' }
$allowedSids = @($controlSid.Value, $systemSid.Value) | Select-Object -Unique
$actualRules = @($actualAcl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
if ($actualRules.Count -ne $allowedSids.Count) { throw 'Unexpected control permissions' }
foreach ($accessRule in $actualRules) {
    if ($accessRule.IsInherited -or $accessRule.IdentityReference.Value -notin $allowedSids -or
        $accessRule.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow -or
        $accessRule.FileSystemRights -ne [Security.AccessControl.FileSystemRights]::FullControl -or
        $accessRule.InheritanceFlags -ne ([Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit) -or
        $accessRule.PropagationFlags -ne [Security.AccessControl.PropagationFlags]::None) { throw 'Unsafe control permissions' }
}
'{"private":true}'
