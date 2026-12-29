# host-budget.ps1 - the HP's memory split: the office's VM may take 12 GB, and Windows runs the OS alone in the rest.
# DGO-2621 / DGO-2620 set 12 GB; DGO-3095 (2026-12-09) set 8; DGO-4246 (2026-12-25) put 12 back, why below.
#
# WHY 12 AGAIN (DGO-4246, the owner in msg 8160: the whole white computer is the office's, and the change to 8 was a
# serious bug). DGO-3095 answered a Windows that did not run alone by shrinking the office, the wrong side: on 12-24 the
# VM at 8 GB held 5.0 of its 6 GB swap, load 43 on 6 cores, no free 512 KB block, and Windows could not reach it
# ("deaf") from 11:10; Windows itself still held ~7 GB (Chrome, a Claude Code session on the old C: checkout) with
# 913 MB free. The office's sessions run inside the office now (bina-claude), so the cure is the owner's rule: nothing
# but the OS on Windows (steps 2-4 below), and the office gets its 12. The history of 8 is kept below as it was.
#
# WHY 8, NOT 12 (DGO-3095, measured on the HP): the owner's split of 2026-11-27 gave Windows "the OS alone (<= 3 GB)" and
# the office 12. Windows does not run alone: the office's own work is driven from Claude sessions on Windows (claude.exe,
# 7 processes and 1.9 GB on 2026-12-09), and with them Windows held 6.6 GB of 16.0. With the VM allowed 12 GB, Windows
# was left 402-779 MB on 12-06/07; on 12-07 14:04 the VM froze (11 h 44 min hung), and on 12-08 00:35-01:47 Windows ran
# out of commit (stack overruns, OutOfMemoryException, claude.exe crashed c00000fd). 8 GB keeps the VM's worst case
# (~8.3 GB with its own overhead) beside Windows' measured 6.6 GB with ~1 GB to spare, and the commit charge ~5 GB under
# its limit. The office's own resident set at rest was 5.7 GB (AnonPages) on 12-09: it fits, and a burst above the cap
# goes to the VM's swap (slower), never to Windows' last page (a frozen machine).
#
# WHY THIS EXISTS
#   The owner, 2026-11-27, with a photo of Task Manager at 98%: «על הhp עצמו לא אמור לרוץ כלום תעבור תנקה ... כדי שאם
#   מפעילים מחדש מחשב רק המערכת הפעלה רצה (גג 3 גיגה) והלשכה בקבלת 12». Measured that morning: 16,027 MB in all, WSL
#   capped at 10 GB, and Windows starting on its own: Docker Desktop (a second VM beside the office's own dockerd), Edge,
#   OneDrive, Opera and its updaters, Figma Agent, NVIDIA Omniverse, CopyQ, Copilot, Chrome's helpers, a PostgreSQL 17
#   and a SQL Server writer nobody in the office uses, and Claude's Cowork VM service.
#
# WHAT IT DOES (-Apply), every change recorded for -Undo in %LOCALAPPDATA%\platform-os\host-budget.json:
#   1. .wslconfig: [wsl2] memory=12GB; [experimental] autoMemoryReclaim=dropcache (`gradual` breaks dockerd run as a WSL
#      service: context/private/notes/DGO-2145/wsl-disk-research.md). The file before the first change is kept beside it. It
#      applies at WSL's next start (a restart of the machine, or `wsl --shutdown`) - never forced here.
#   2. Autostart: every Run entry (user and machine) but the KEEP list is switched off the way Settings > Startup does
#      it (StartupApproved, first byte 03); Startup-folder shortcuts are moved aside; scheduled tasks outside \Microsoft\
#      and the office's own Platform-OS-* are disabled; packaged apps' startup tasks are set «disabled by the user».
#   3. Services nobody in the office uses are set to Manual and stopped (SERVICES). Nothing is uninstalled.
#   4. What is already running from the switched-off list is ended now (STOP), so the budget holds before the next
#      restart too; -Undo starts nothing again (each comes back at its own next start, once step 2 is undone).
#
#       powershell -File host-budget.ps1 -Check    # what would change; exit 1 when something would
#       powershell -File host-budget.ps1 -Apply
#       powershell -File host-budget.ps1 -Undo     # everything back as the record says
param([switch]$Check, [switch]$Apply, [switch]$Undo)
$ErrorActionPreference = 'Continue'

$KEEP = 'SecurityHealth|RtkAudUService|Platform-OS'            # what Windows itself and the office need at start
$SERVICES = @('postgresql-x64-17', 'SQLWriter', 'CoworkVMService')
$STOP = @('copyq', 'CopilotApp', 'CopilotAppHost', 'PhoneExperienceHost', 'figma_agent', 'OneDrive', 'opera', 'Docker Desktop',
          # DGO-4246, measured 2026-12-25 00:20 beside a VM of 7.0 GB: the DGO desktop app 1.1 GB, Claude for Windows
          # 1.0 GB, Chrome 0.7 GB - the office's sessions and screens run inside the office, not on this Windows
          'Digital Office', 'claude', 'chrome')
$WSL_MEMORY = '12GB'
$dir = Join-Path $env:LOCALAPPDATA 'platform-os'
$record = Join-Path $dir 'host-budget.json'
$aside = Join-Path $dir 'startup-disabled'
New-Item -ItemType Directory -Force -Path $dir, $aside | Out-Null
$changes = New-Object System.Collections.ArrayList
function Note($kind, $where, $name, $before) { [void]$changes.Add([ordered]@{kind=$kind; where=$where; name=$name; before=$before}); "  $kind  $name" }

if ($Undo) {
    if (-not (Test-Path $record)) { 'nothing recorded: nothing to undo'; exit 0 }
    foreach ($c in (Get-Content $record -Raw | ConvertFrom-Json)) {
        switch ($c.kind) {
            'wslconfig' { Copy-Item $c.before $c.where -Force }
            'run'       { if ($c.before) { Set-ItemProperty -Path $c.where -Name $c.name -Value ([byte[]]($c.before -split ',')) } else { Remove-ItemProperty -Path $c.where -Name $c.name -ErrorAction SilentlyContinue } }
            'startup'   { Move-Item (Join-Path $aside $c.name) $c.where -Force }
            'task'      { Enable-ScheduledTask -TaskPath $c.where -TaskName $c.name | Out-Null }
            'appx'      { Set-ItemProperty -Path $c.where -Name State -Value ([int]$c.before) }
            'service'   { Set-Service -Name $c.name -StartupType $c.before; if ($c.before -eq 'Automatic') { Start-Service $c.name } }
        }
        "  undone  $($c.kind) $($c.name)"
    }
    Remove-Item $record; exit 0
}
$do = [bool]$Apply

# 1. WSL's memory
$wc = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path $wc) {
    $text = Get-Content $wc -Raw
    $new = $text -replace '(?m)^\s*memory\s*=.*$', "memory=$WSL_MEMORY" -replace '(?m)^\s*autoMemoryReclaim\s*=.*$', 'autoMemoryReclaim=dropcache'
    if ($new -notmatch '(?m)^memory=') { $new = $new -replace '(?m)^\[wsl2\]\s*$', "[wsl2]`r`nmemory=$WSL_MEMORY" }
    # ...and the reclaim it promises below, when the file has none: the HP's .wslconfig (2026-12-09) had `memory=8GB` and
    # no autoMemoryReclaim line, because the -replace above only REWRITES a line that exists. So pages the VM freed were
    # never handed back, and Windows sat at 375-1,100 MB while the VM held 9 GB (the run DGO-3095, S1).
    if ($new -notmatch '(?m)^\s*autoMemoryReclaim\s*=') {
        if ($new -match '(?m)^\[experimental\]\s*$') { $new = $new -replace '(?m)^\[experimental\]\s*$', "[experimental]`r`nautoMemoryReclaim=dropcache" }
        else { $new = $new.TrimEnd() + "`r`n`r`n[experimental]`r`nautoMemoryReclaim=dropcache`r`n" }
    }
    if ($new -ne $text) {
        $bak = "$wc.host-budget-backup"
        if (-not (Test-Path $bak)) { Copy-Item $wc $bak }
        if ($do) { Set-Content -Path $wc -Value $new -NoNewline -Encoding ascii }
        Note 'wslconfig' $wc "memory=$WSL_MEMORY autoMemoryReclaim=dropcache (applies at WSL's next start)" $bak
    }
}

# 2a. Run entries -> StartupApproved off
foreach ($pair in @(@('HKCU:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'),
                    @('HKLM:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'))) {
    $run, $ok = $pair
    if (-not (Test-Path $run)) { continue }
    foreach ($name in (Get-Item $run).Property) {
        if ($name -match $KEEP) { continue }
        $cur = (Get-ItemProperty -Path $ok -Name $name -ErrorAction SilentlyContinue).$name
        if ($cur -and $cur[0] -eq 3) { continue }
        if ($do) { if (-not (Test-Path $ok)) { New-Item -Path $ok -Force | Out-Null }
                   Set-ItemProperty -Path $ok -Name $name -Value ([byte[]](3,0,0,0,0,0,0,0,0,0,0,0)) -Type Binary }
        Note 'run' $ok $name ($(if ($cur) { $cur -join ',' } else { '' }))
    }
}
# 2b. Startup folders
foreach ($sf in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('CommonStartup'))) {
    Get-ChildItem $sf -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -notmatch $KEEP -and $_.Name -ne 'desktop.ini' } | ForEach-Object {
        if ($do) { Move-Item $_.FullName (Join-Path $aside $_.Name) -Force }
        Note 'startup' $_.FullName $_.Name ''
    }
}
# 2c. Scheduled tasks outside Windows' own and the office's
# the office's own tasks live in «\Digital Office\» under plain names (Keepalive, Boot, Health, Shutdown): kept by their
# FOLDER — by name alone the next -Apply would have switched the office's own keepalive off (DGO-2843)
$OFFICE_TASKS = '\Digital Office\'
Get-ScheduledTask | Where-Object { $_.State -ne 'Disabled' -and $_.TaskPath -notlike '\Microsoft\*' -and $_.TaskPath -ne $OFFICE_TASKS -and $_.TaskName -notmatch $KEEP } | ForEach-Object {
    $t = $_
    if ($do) { try { Disable-ScheduledTask -TaskPath $t.TaskPath -TaskName $t.TaskName -ErrorAction Stop | Out-Null }
               catch { "  needs admin  task $($t.TaskName)"; return } }
    Note 'task' $t.TaskPath $t.TaskName ''
}
# 2d. Packaged apps' startup tasks (Copilot, Phone Link, Claude ...): State 2 = enabled, 1 = disabled by the user
$apps = 'HKCU:\Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\SystemAppData'
if (Test-Path $apps) {
    Get-ChildItem $apps -ErrorAction SilentlyContinue | ForEach-Object { Get-ChildItem $_.PSPath -ErrorAction SilentlyContinue } | ForEach-Object {
        $st = (Get-ItemProperty -Path $_.PSPath -Name State -ErrorAction SilentlyContinue).State
        if ($st -eq 2 -or $st -eq 4) {
            if ($do) { Set-ItemProperty -Path $_.PSPath -Name State -Value 1 }
            Note 'appx' $_.PSPath ($_.PSParentPath.Split('\')[-1] + '\' + $_.PSChildName) $st
        }
    }
}
# 3. Services nobody in the office uses
foreach ($s in $SERVICES) {
    $svc = Get-Service -Name $s -ErrorAction SilentlyContinue
    if (-not $svc -or $svc.StartType -ne 'Automatic') { continue }
    if ($do) { try { Set-Service -Name $s -StartupType Manual -ErrorAction Stop }
               catch { "  needs admin  service $s"; continue }
               Stop-Service -Name $s -Force -ErrorAction SilentlyContinue }
    Note 'service' '' $s 'Automatic'
}
# 4. What still runs from the list above
foreach ($n in $STOP) {
    $ps = @(Get-Process -Name $n -ErrorAction SilentlyContinue)
    if (-not $ps.Count) { continue }
    $mb = [int](($ps | Measure-Object WorkingSet64 -Sum).Sum / 1MB)
    if ($do) { $ps | Stop-Process -Force -ErrorAction SilentlyContinue }
    "  $(if ($do) { 'ended' } else { 'would end' })  $n x$($ps.Count) ($mb MB)"
}

if ($do -and $changes.Count) {
    $old = @(); if (Test-Path $record) { $old = @(Get-Content $record -Raw | ConvertFrom-Json) }
    ($old + $changes) | ConvertTo-Json -Depth 4 | Set-Content -Path $record -Encoding utf8
}
"{0} change(s) {1}" -f $changes.Count, $(if ($do) { 'applied; -Undo puts them back' } else { 'would be made (-Apply)' })
if ($Check -and $changes.Count) { exit 1 }
