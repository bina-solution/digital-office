# wsl-restart.ps1 - one checkpointed restart of WSL, so a .wslconfig change (memory, swap, reclaim) takes effect
# without anyone at the machine. DGO-2621 / DGO-2620.
#
# WHY THIS EXISTS
#   .wslconfig is read only when WSL starts. host-budget.ps1 wrote memory=12GB and autoMemoryReclaim=dropcache on
#   2026-11-27 (the owner: «שיהיה לhp 12 gb של זיכרון רק בשביל הלשכה»), and the HP kept running on 10 GB with 3.2 GB
#   in swap, because nothing in the office restarts WSL. Run from inside WSL, `wsl --shutdown` kills its own caller, so
#   the restart is handed to Windows: a one-shot scheduled task runs this file from C:, where it survives the VM.
#
# WHAT IT DOES
#   1. waits until n8n has no execution running (at most -WaitMinutes; the 2026-08-12 restart orphaned 105 of them);
#   2. a CHECKPOINT in every Postgres of the office - platform-keepalive.ps1 -Shutdown, the office's own stop;
#   3. `wsl --shutdown`, then the distro is started again and the keepalive task anchors it; the containers come back
#      by their own restart policy, as after a reboot.
#   Every step goes to %LOCALAPPDATA%\platform-os\wsl-restart.log.
#
#       powershell -File wsl-restart.ps1 -In 3      # registers the one-shot task 3 minutes from now, and returns
#       powershell -File wsl-restart.ps1 -Now       # what the task runs
param([int]$In = 0, [switch]$Now, [string]$Distro = 'Ubuntu', [int]$WaitMinutes = 10)
$ErrorActionPreference = 'Continue'
$dir = Join-Path $env:LOCALAPPDATA 'platform-os'
$log = Join-Path $dir 'wsl-restart.log'
$task = 'Platform-OS-WSL-Restart'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
function Log($m) { $l = "{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m; Add-Content -Path $log -Value $l -Encoding utf8; $l }

if ($In -gt 0) {
    $ps = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $act = New-ScheduledTaskAction -Execute 'conhost.exe' `
        -Argument ('--headless "' + $ps + '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Now -Distro ' + $Distro)
    $trg = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes($In)
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes ($WaitMinutes + 20))
    $who = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $task -Action $act -Trigger $trg -Settings $set -Principal $who -Force | Out-Null
    Log "registered: WSL restarts at $((Get-Date).AddMinutes($In).ToString('HH:mm:ss'))"
    exit 0
}
if (-not $Now) { 'usage: -In <minutes> | -Now'; exit 2 }

$docker = @('-d', $Distro, '-u', 'root', '-e', 'docker', '-H', 'unix:///run/bbox-docker.sock')
Log "restart: before, $((& wsl.exe @docker ps -q 2>$null | Measure-Object).Count) container(s)"
# 1. n8n idle
$end = (Get-Date).AddMinutes($WaitMinutes)
# the query goes in on stdin: a double quote inside a native argument does not survive Windows PowerShell 5.1
$q = 'select count(*) from execution_entity where "stoppedAt" is null and status in (''running'', ''new'');'
# the office's database, found by its compose service, never by a name that carries one office's deployment (it asked
# for n8n-postgres-hp on every office, and elsewhere the wait was skipped without a word — DGO-2843); none: no wait
$db = @(& wsl.exe @docker ps -q --filter label=com.docker.compose.service=n8n-postgres 2>$null |
        Where-Object { $_ -match '^[0-9a-f]{6,}$' }) | Select-Object -First 1
if (-not $db) { Log "  n8n: this office runs no n8n database - nothing to wait for"; $end = Get-Date }
while ((Get-Date) -lt $end) {
    $n = $q | & wsl.exe @docker exec -i $db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -tA' 2>$null
    $n = ("$n").Trim()
    if ($n -eq '0' -or $n -eq '') { break }
    Log "  n8n: $n execution(s) running - waiting"
    Start-Sleep -Seconds 20
}
# 2. the office's own checkpoint
$keep = Join-Path (Split-Path $PSCommandPath -Parent) 'platform-keepalive.ps1'
& (Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe') -NoProfile -NonInteractive -ExecutionPolicy Bypass `
    -File $keep -Shutdown -Distro $Distro 2>&1 | ForEach-Object { Log "  $_" } | Out-Null
# 3. the restart
Log "wsl --shutdown"
& wsl.exe --shutdown
Start-Sleep -Seconds 8
& wsl.exe -d $Distro -u root -e true 2>$null
# the keepalive task by its own place and name since the office's tasks moved into «\Digital Office\» (the old root
# name is the one -Install removes: started silently in vain — DGO-2843); the old name too, for an office not moved yet
$kept = Get-ScheduledTask -TaskPath '\Digital Office\' -TaskName 'Keepalive' -ErrorAction SilentlyContinue
if ($kept) { Start-ScheduledTask -TaskPath '\Digital Office\' -TaskName 'Keepalive' -ErrorAction SilentlyContinue }
else { Start-ScheduledTask -TaskName 'Platform-OS-Keepalive' -ErrorAction SilentlyContinue }
Log "keepalive task started: $(if ($kept) { '\Digital Office\Keepalive' } else { 'Platform-OS-Keepalive (the old name)' })"
Log ("WSL up again: " + ((& wsl.exe -d $Distro -e free -m 2>$null | Select-String '^Mem:') -replace '\s+', ' '))
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 20
    $c = (& wsl.exe @docker ps -q 2>$null | Measure-Object).Count
    if ($c -ge 40) { break }
}
Log "restart: after, $c container(s)"
Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
