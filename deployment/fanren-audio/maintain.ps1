param([Parameter(Mandatory)][ValidateSet('Install','Prepare','Status','Accept','Rollback')][string]$Action,
      [string]$InputPath,[string]$Expected)
$ErrorActionPreference='Stop'
$base='C:\ProgramData\FanrenAudioLocal'
$program=Join-Path $base 'program'
$python='C:\ProgramData\FanrenAudioRuntime416\venv\Scripts\python.exe'
$me=[Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'maintenance only' }
function Assert-Pin($file,$pin) {
    if ($pin -notmatch '^[a-f0-9]{64}$' -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $pin) {throw "pin mismatch $file"}
}
function Protect-Tree($dir,$write) {
    $rights=@('*S-1-5-18:(OI)(CI)F','*S-1-5-32-544:(OI)(CI)F')
    foreach($sid in @($roles.writer)) {
        $level=if ($sid -in $write) {'M'} else {'RX'}
        $rights+="*${sid}:(OI)(CI)$level"
    }
    & "$env:SystemRoot\System32\icacls.exe" $dir /inheritance:r /grant:r @rights
    if($LASTEXITCODE){throw 'ACL'}
}
if($Action -eq 'Install'){
    if(Test-Path $base){throw 'existing root'}
    $manifest=Join-Path $PSScriptRoot 'manifest.json'
    Assert-Pin $manifest $Expected
    $files=(Get-Content $manifest -Encoding UTF8 -Raw | ConvertFrom-Json).PSObject.Properties
    foreach($f in $files){Assert-Pin (Join-Path $PSScriptRoot $f.Name) $f.Value}
    $roles=Get-Content (Join-Path $PSScriptRoot 'principals.json') -Encoding UTF8 -Raw | ConvertFrom-Json
    $config=Get-Content (Join-Path $PSScriptRoot 'release.json') -Encoding UTF8 -Raw | ConvertFrom-Json
    Assert-Pin $python $config.pins.launcher
    & $python -B -I "$PSScriptRoot\program\runtime_local.py"
    if($LASTEXITCODE){throw "fixed runtime unavailable"}
    New-Item -ItemType Directory -Path $base | Out-Null
    Protect-Tree $base @()
    foreach($f in $files){
        $dst=Join-Path $base $f.Name
        New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
        [IO.File]::Copy((Join-Path $PSScriptRoot $f.Name),$dst,$false)
        Assert-Pin $dst $f.Value
    }
    $issue=(Get-Content (Join-Path $base 'contract.json') -Encoding UTF8 -Raw | ConvertFrom-Json).scope.issue
    $homeDir=Join-Path $base "tasks\$issue"
    foreach($name in 'inputs','owner','work'){
        New-Item -ItemType Directory -Force -Path (Join-Path $homeDir $name) | Out-Null
    }
    Protect-Tree (Join-Path $homeDir 'work') @($roles.writer)
    return
}
if($Action -in 'Prepare','Accept'){
    & $python -B -I -S "$program\local_task.py" ($Action.ToLowerInvariant()) $InputPath $Expected
} else {
    & $python -B -I -S "$program\local_task.py" ($Action.ToLowerInvariant())
}
if($LASTEXITCODE){throw 'maintenance failed'}
