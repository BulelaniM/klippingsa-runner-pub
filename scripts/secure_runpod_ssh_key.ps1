param([Parameter(Mandatory=$true)][string]$KeyPath)
$ErrorActionPreference = 'Stop'
$taskKeyPath = (Resolve-Path -LiteralPath $KeyPath).Path
if (-not (Test-Path -LiteralPath $taskKeyPath -PathType Leaf)) { throw 'SSH_KEY_FILE_REQUIRED' }
$taskUserSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$taskSystemSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-18')
$taskAdminsSid = New-Object System.Security.Principal.SecurityIdentifier('S-1-5-32-544')
$taskAllowedSids = @($taskUserSid.Value, $taskSystemSid.Value, $taskAdminsSid.Value)
$taskObservedAcl = [System.IO.File]::GetAccessControl($taskKeyPath)
$taskOwner = $taskObservedAcl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
if ($taskOwner -ne $taskUserSid.Value) { throw 'SSH_KEY_OWNER_MISMATCH' }
$taskUnexpected = @($taskObservedAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]) | Where-Object {
    $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -notin $taskAllowedSids
})
# Preserve an already secure ACL. Rewriting its owner/SACL requires privileges
# that an ordinary unattended Windows task should never need.
if ($taskUnexpected.Count -ne 0 -or -not $taskObservedAcl.AreAccessRulesProtected) {
    $taskObservedAcl.SetAccessRuleProtection($true, $false)
    foreach ($taskRule in @($taskObservedAcl.GetAccessRules($true, $false, [System.Security.Principal.SecurityIdentifier]))) {
        $taskObservedAcl.RemoveAccessRuleSpecific($taskRule)
    }
    foreach ($taskSid in @($taskUserSid, $taskSystemSid, $taskAdminsSid)) {
        $taskRule = New-Object System.Security.AccessControl.FileSystemAccessRule($taskSid, 'FullControl', 'Allow')
        $taskObservedAcl.AddAccessRule($taskRule)
    }
    [System.IO.File]::SetAccessControl($taskKeyPath, $taskObservedAcl)
    $taskObservedAcl = [System.IO.File]::GetAccessControl($taskKeyPath)
}
$taskUnexpected = @($taskObservedAcl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]) | Where-Object {
    $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -notin $taskAllowedSids
})
$taskOwner = $taskObservedAcl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
if ($taskUnexpected.Count -ne 0 -or $taskOwner -ne $taskUserSid.Value -or -not $taskObservedAcl.AreAccessRulesProtected) {
    throw 'SSH_KEY_ACL_VERIFICATION_FAILED'
}
[pscustomobject]@{status='SECURE_PRIVATE_KEY'; owner_verified=$true; inheritance_disabled=$true; unexpected_access_rules=0} | ConvertTo-Json -Compress
