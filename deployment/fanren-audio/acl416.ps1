param([ValidateSet('init','writer','verify')][string]$Role)
$ErrorActionPreference = 'Stop'
$root = 'C:\ProgramData\FanrenAudioLocal'
$admin = @('S-1-5-18','S-1-5-32-544')
function Test-Protection($path,$allowed,$scratchSid=$null) {
    $item = Get-Item -LiteralPath $path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'reparse' }
    $a = Get-Acl -LiteralPath $path
    if ($allowed -notcontains $a.GetOwner([Security.Principal.SecurityIdentifier]).Value) { throw 'owner' }
    foreach ($rule in $a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($scratchSid -and $rule.IdentityReference.Value -eq $scratchSid -and
            $rule.FileSystemRights.value__ -eq 0x110156) { continue }
        if ($rule.AccessControlType -eq 'Allow' -and
            ($rule.FileSystemRights.value__ -band 0x500d0156) -and
            $allowed -notcontains $rule.IdentityReference.Value) { throw 'unexpected write access' }
    }
}
Test-Protection $root $admin
$config = Join-Path $root 'principals.json'
Test-Protection $config $admin
$principals = Get-Content -Raw -LiteralPath $config | ConvertFrom-Json
$writer=[string]$principals.writer
if($writer -notmatch '^S-1-5-21-\d+-\d+-\d+-\d+$' -or $admin -contains $writer){throw 'writer'}
$me=[Security.Principal.WindowsIdentity]::GetCurrent()
if($Role -eq 'writer' -and ($me.User.Value -ne $writer -or ([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))){throw 'wrong writer'}
if ($Role -eq 'init' -and -not ([Security.Principal.WindowsPrincipal]::new($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'admin required' }
Test-Protection $PSScriptRoot $admin
foreach ($entry in Get-ChildItem -Force -LiteralPath $PSScriptRoot) { Test-Protection $entry.FullName $admin }
Test-Protection (Join-Path $root 'active.json') $admin
Test-Protection (Join-Path $root 'tasks') $admin
$issue = (Get-Content -Raw -LiteralPath (Join-Path $root 'active.json') | ConvertFrom-Json).issue
if ($issue -notmatch '^[0-9a-f-]{36}$') { throw 'invalid task' }
$root = Join-Path (Join-Path $root 'tasks') $issue
Test-Protection $root $admin
Test-Protection (Join-Path $root 'contract.json') $admin
foreach ($name in 'work','inputs','owner') {
    $allowed = switch ($name) { 'work' { $admin + $writer } default { $admin } }
    $p = Join-Path $root $name
    # Only the scratch directory may have DSH's temporary restricted-token ACE.
    $scratchSid=$null
    if ($name -eq 'work') {
        $caps=@((Get-Acl -LiteralPath $p).GetAccessRules($true,$false,[Security.Principal.SecurityIdentifier]) |
            Where-Object { $_.AccessControlType -eq 'Allow' -and $_.IdentityReference.Value -match '^S-1-4-[0-9]+-[0-9]+$' -and
                $_.FileSystemRights.value__ -eq 0x110156 -and $_.InheritanceFlags.value__ -eq 3 })
        if ($caps.Count -eq 1) { $scratchSid=$caps[0].IdentityReference.Value }
    }
    Test-Protection $p $allowed $scratchSid
    foreach ($entry in Get-ChildItem -Force -LiteralPath $p -Recurse) { Test-Protection $entry.FullName $allowed $scratchSid }
}
if ($Role -ne 'init') {
    foreach ($name in 'once','anchor') { Test-Protection (Join-Path $root $name) $admin }
}
