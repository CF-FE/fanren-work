# Run only in the original user's interactive, non-elevated session.
$ErrorActionPreference = 'Stop'
$profileName = 'fanren-review'
$daemon = '4d2635f9-d2c7-425e-97de-960fd2c7464d'
$base = Join-Path $HOME '.multica'
$cli = Join-Path $base 'bin\multica.exe'
$work = Join-Path $env:LOCALAPPDATA 'MulticaReview'
$source = Join-Path $work 'review-input'
$account = [Security.Principal.WindowsIdentity]::GetCurrent()
if (([Security.Principal.WindowsPrincipal]$account).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Use the normal desktop session for DSH'
}
if ((Get-Content "$base\daemon.id" -Raw).Trim() -eq $daemon -or
    (Get-ChildItem "$base\profiles\*\daemon.id" -ErrorAction SilentlyContinue)) {
    throw 'Check for conflicting daemon identities before registration'
}
$cfg = Get-Content "$base\profiles\$profileName\config.json" -Raw | ConvertFrom-Json
if (!$cfg.token -or $cfg.server_url.TrimEnd('/') -ne 'http://10.207.56.3:8080' -or
    $cfg.workspace_id -ne 'e25be43b-82b6-419d-9085-bb5c5700b1af') {
    throw 'Check the dedicated profile login'
}
Remove-Variable cfg
foreach ($dir in @($work,$source)) {
    if ((Get-Item $dir).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected review root' }
}
if ((Get-Acl $source).Owner -ne $account.Name) { throw 'Review source must be user-owned' }
if (!(Test-Path "$source\.git")) {
    if (Get-ChildItem $source -Force) { throw 'Expected empty review seed' }
    git -C $source init -q -b main
    if ($LASTEXITCODE) { throw 'Review init failed' }
    git -C $source -c user.name=MulticaReview -c user.email=review@localhost commit --allow-empty -q -m 'Empty review worktree seed'
    if ($LASTEXITCODE) { throw 'Review seed failed' }
}
$tree = git -C $source rev-parse 'HEAD^{tree}'
if ($LASTEXITCODE -or $tree -ne '4b825dc642cb6eb9a060e54bf8d69288fbee4904' -or
    (git -C $source remote) -or (git -C $source status --porcelain --ignored)) {
    throw 'Review source must be empty, local and clean'
}
# Limit discovery to DSH in this process only. Keep the normal PATH for review tools.
$other = 'AMP ANTIGRAVITY CLAUDE CODEARTS CODEBUDDY CODEX COPILOT CURSOR DEVECO DEVIN DIM DROID GROK HERMES KIMI KIRO MCODE MUSE OMP OPENCLAW OPENCODE PI QODERCLICN QODER QWENPAW QWEN REASONIX TRAECLI ZCODE ZEROCLAW'
foreach ($provider in $other.Split(' ')) {
    [Environment]::SetEnvironmentVariable("MULTICA_${provider}_PATH", "$work\no-provider\$provider.exe", 'Process')
}
$env:MULTICA_DSH_PATH = "$base\integrations\dsh\dsh-multica-workspace.cmd"
if (!(Test-Path $env:MULTICA_DSH_PATH)) { throw 'Original launcher missing' }
$env:MULTICA_DSH_MODEL = 'local-gpt/gpt-6.1-terra'
& $cli --profile $profileName daemon start --foreground --daemon-id $daemon --device-name win-work-review --runtime-name win-work-review --workspaces-root "$work\runs" --max-concurrent-tasks 3 --no-auto-update
exit $LASTEXITCODE
