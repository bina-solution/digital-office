<#
    platform-keepalive.ps1 - keep the WSL-hosted stack running across reboots, sleep and logoff.

    ASCII ONLY, DELIBERATELY. An earlier version of this file used em-dashes in its comments and
    PowerShell parsed it as ANSI, which shifted bytes and broke quote pairing across the whole
    script. Do not reintroduce non-ASCII characters here.

    WHY THIS EXISTS
    ---------------
    On 2026-08-12 Windows Update rebooted this laptop twice (06:35 MoUsoCoreWorker, 06:38
    TrustedInstaller). Windows came back at 06:39. The stack did not - it stayed down for
    4 hours 25 minutes, until an agent happened to run a `wsl` command at 11:03.

    Every link in the chain was already correct EXCEPT the first one:

        Windows boots            OK
        WSL distro starts        <-- MISSING. Nothing invokes it. WSL is on-demand.
        systemd (PID 1)          OK   (systemd enabled in /etc/wsl.conf)
        docker.service           OK   (systemctl is-enabled docker -> enabled)
        containers               OK   (RestartPolicy = unless-stopped on all 47)

    WSL2 only starts a distro when something asks for it. No login, no `wsl` command, no stack.
    .wslconfig already sets vmIdleTimeout=86400000, so this is NOT idle-shutdown - the distro
    simply never started.

    WHAT THIS DOES
    --------------
    Idempotent. Safe to run every few minutes. `wsl -d <distro> -e true` starts a stopped distro
    and is a no-op on a running one, so there is no "is it running" parse to get wrong (the
    `wsl -l -v` output is UTF-16 and painful to parse reliably).

    Then it verifies the two things that can still be wrong once the distro is up:
      - docker.service actually active (not merely enabled)
      - a plausible number of containers running

    INSTALL
    -------
        powershell -ExecutionPolicy Bypass -File platform-keepalive.ps1 -Install

    Registers a scheduled task with three triggers: at startup, at logon, and every 5 minutes.
    The recurring trigger is the workhorse - it self-heals regardless of whether any single
    trigger fires, and covers resume-from-sleep, which has no reliable trigger of its own on
    all Windows builds.

    LIMITATION worth knowing: a task that must run with NOBODY LOGGED IN needs stored
    credentials. -Install registers it to run as the current user, which needs no password but
    means an unattended overnight reboot leaves the stack down until someone logs in.
#>

[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Status,
    [switch]$Elevated,
    [switch]$Shutdown,
    [switch]$HealthCheck,
    [switch]$HostFacts,
    [string]$Distro   = 'Ubuntu',
    [string]$TaskName = 'Keepalive',
    # ONE place in Windows' task list (C29, #131): every task of the office lives in this folder, so the Task
    # Scheduler library shows one "Digital Office" with its sub-tasks (Keepalive, Boot, Health, Shutdown). The
    # three root-level Platform-OS-* tasks of earlier installs are removed once the folder's are verified.
    [string]$TaskFolder = '\Digital Office\',
    [int]$MinContainers = 20,
    [int]$MinFreeGB = 20,
    # the health check's own session probe may take this long, and a VM that lost its disk AGAIN after a restart is
    # restarted at most once in this many minutes (DGO-3687: Invoke-WslBounded, Get-LostDisk, Restart-DeadVm)
    [int]$ProbeSeconds = 60,
    [int]$RestartEveryMinutes = 60
)

$ErrorActionPreference = 'Stop'
$LogDir  = Join-Path $env:LOCALAPPDATA 'platform-os'
$LogFile = Join-Path $LogDir 'keepalive.log'

# The office's folder: the one this script is in - or, when the office MOVED off C: onto WSL's own disk
# (`dgo home move`, DGO-2019), the one that folder's MOVED-TO.txt names on its second line (the Windows path). The
# scheduled tasks keep running THIS copy, on C:, on purpose: a monitor read from the disk it watches would be
# silent exactly when WSL will not start (the move's second reader).
function Get-OfficeRepo {
    # one rule for every helper on this side (scripts\windows\office-repo.ps1, DGO-2019): the folder this copy lives in,
    # or - when the office MOVED off C: onto WSL's own disk (`dgo home move`) - the one its MOVED-TO.txt names.
    . (Join-Path $PSScriptRoot 'office-repo.ps1')
    return (Get-OfficeRepoFrom -ScriptPath $PSCommandPath)
}

function Write-Log {
    param([string]$Message)
    if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
    $line = "{0}  {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -Path $LogFile -Value $line -Encoding utf8
    Write-Output $line
}

function Get-ContainerCount {
    $out = & wsl.exe -d $Distro -u root -e docker -H unix:///run/bbox-docker.sock ps -q 2>&1
    return (@($out | Where-Object { $_ -match '^[0-9a-f]{6,}$' })).Count
}

function Install-GuestGuard {
    # THE GUEST'S OWN MEMORY GUARD (scripts\wsl\guest-memory.sh, DGO-2188). A new wsl.exe session needs 512 KB of
    # contiguous memory inside the guest; when there is none, every wsl.exe times out (0x8007274c) while the office
    # runs - 53 hours on the HP, 2026-11-22 to 11-24, ended only by restarting Windows. What keeps those blocks has
    # to run INSIDE the guest (nothing from this side can get in once they are gone), so this side only puts it
    # there: once, and again whenever the guard's file changed. One short wsl.exe call says what is installed (the
    # guard's sha256 and the folder it mirrors its state into, and whether its timer runs).
    # THE MIRROR IS THIS SIDE'S OWN FOLDER ($LogDir, on C:), never the office's: an office moved onto the guest's
    # disk (`dgo home move`) is read from Windows through the guest - the door that is shut when this matters.
    #
    # CALLED FROM THE HEALTH CHECK, the one task that runs this script on a timer (every 5 minutes): the 2-minute
    # task is the anchor (`wsl.exe ... sleep infinity`), and runs no line of this file (the second reader's first
    # finding - as first written, nothing scheduled ever installed the guard).
    #
    # NOT UNDER 'Stop': with it, one line on a native command's stderr is a terminating error (PowerShell 5.1,
    # also with 2>&1 and 2>$null), and the install's every refusal speaks on stderr - so each would have been
    # swallowed below and retried every tick with nothing said. Here stderr is folded into the answer INSIDE the
    # guest, the exit code is read, and a refusal is logged once per distinct text.
    $ErrorActionPreference = 'Continue'
    try {
        $src = Join-Path (Split-Path $PSScriptRoot -Parent) 'wsl\guest-memory.sh'
        if (-not (Test-Path -LiteralPath $src)) { return }
        if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
        $mirror = $LogDir
        # hex on both sides: the folder's name itself never crosses wsl.exe's console to be compared
        $sha  = [Security.Cryptography.SHA256]::Create()
        $mirrorHash = -join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($mirror)) | ForEach-Object { $_.ToString('x2') })
        $want = ((Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash.ToLower() + ' ' + $mirrorHash)
        # `; true`: the command's own exit is always 0, so a non-zero exit is wsl.exe saying no session got in -
        # and then nothing is concluded from whatever text came back in place of an answer
        $have = @(& wsl.exe -d $Distro -u root -e sh -c 'cat /etc/dgo/guest-memory.stamp 2>/dev/null; echo; systemctl is-active dgo-guest-memory.timer 2>/dev/null; true' 2>$null)
        if ($LASTEXITCODE -ne 0) { return }
        $stamp  = [string]($have | Select-Object -First 1)
        $active = [bool]($have | Where-Object { "$_" -eq 'active' })
        if ($stamp.Trim() -eq $want -and $active) { return }
        $wslSrc = [string]((& wsl.exe -d $Distro -e wslpath -a "$src" 2>$null) | Select-Object -First 1)
        if ($LASTEXITCODE -ne 0 -or $wslSrc -notlike '/*') { return }     # an error's text is not a path
        $out = @(& wsl.exe -d $Distro -u root -e sh -c 'bash "$0" install --mirror "$1" 2>&1' "$wslSrc" "$mirror" 2>$null)
        $code = $LASTEXITCODE
        $warnFile = Join-Path $LogDir 'guest-memory.warn'
        if ($code -eq 0) {
            Write-Log "guest memory guard installed in '$Distro' ($($want.Substring(0, 12)))"
            Remove-Item -LiteralPath $warnFile -ErrorAction SilentlyContinue
        } else {
            $said = ([string]($out | ForEach-Object { "$_" } | Where-Object { $_.Trim() } | Select-Object -Last 1)).Trim()
            $warn = "guest memory guard did not install (exit $code): $said"
            $last = ''
            if (Test-Path -LiteralPath $warnFile) { $last = [string](Get-Content -LiteralPath $warnFile -Raw -ErrorAction SilentlyContinue) }
            if ($last.Trim() -ne $warn) {
                Write-Log "WARN  $warn"
                Set-Content -LiteralPath $warnFile -Value $warn -Encoding utf8
            }
        }
    } catch {
        try { Write-Log "WARN  guest memory guard: $_" } catch { }
    }
}

function Get-GuestMemory {
    # What the guard measured at its last pass, read from this side's own folder on C: (its mirror) - WITHOUT
    # wsl.exe, which is the one thing that cannot be had while the fault it guards against is there. $null when
    # the file was not written in the last five minutes (the guard writes every minute): an old number is never
    # shown as today's. The file's own time on THIS side's clock, never the guest's `at`: after the host slept,
    # the guest's clock can be minutes behind or ahead, and a fresh reading would read stale for ever (or a stale
    # one fresh).
    try {
        $f = Join-Path $LogDir 'guest-memory.json'
        if (-not (Test-Path -LiteralPath $f)) { return $null }
        if (((Get-Date).ToUniversalTime() - (Get-Item -LiteralPath $f).LastWriteTimeUtc).TotalSeconds -gt 300) { return $null }
        return (Get-Content -LiteralPath $f -Raw -ErrorAction Stop | ConvertFrom-Json)
    } catch { return $null }
}

function Invoke-WslBounded {
    # ONE wsl.exe CALL THAT CANNOT HOLD THE TICK (DGO-3687). Measured 2026-12-18 on the HP: from 10:40Z the health
    # check's first wsl.exe call (`wsl.exe -d <distro> -u root -e /bin/true`) never came back - the VM was there and dead -
    # so no tick reached the line that says NO-SESSION. Task Scheduler ended each task at its 4 minutes, but not its
    # PowerShell: 35 of them sat on that one call until the VM was shut down by hand at 13:29Z (Windows PowerShell log,
    # one id 400 per tick and no id 403 before 13:29:09Z). Nothing was written for 2 h 50 min.
    # The exit code when wsl.exe answers in time; $null when it does not, and then the whole tree is ended (wsl.exe
    # starts a second wsl.exe, and that one is what waits on the VM). No stream is read: under 'Stop' a native
    # command's stderr is a terminating error (see Install-GuestGuard), and nothing here needs its words.
    param([string[]]$WslArgs, [int]$Seconds = 60)
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = 'wsl.exe'
        $psi.Arguments = (@($WslArgs | ForEach-Object { if ("$_" -match '\s') { '"' + $_ + '"' } else { "$_" } }) -join ' ')
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $p = [System.Diagnostics.Process]::Start($psi)
        # this call has a time of its own, so the run's limit leaves it alone (DGO-3690, wsl-limit.ps1): the restart
        # of a dead VM below is three such calls, and nothing may end one of them early and call that its answer
        try { if ($script:WslLimit) { $script:WslLimit.Said["own$($p.Id)"] = $true } } catch { }
        if ($p.WaitForExit($Seconds * 1000)) { return [int]$p.ExitCode }
    } catch { return -1 }       # wsl.exe could not be started at all: a refusal, as its own non-zero exit is
    try {
        $kill = New-Object System.Diagnostics.ProcessStartInfo
        $kill.FileName = 'taskkill.exe'
        $kill.Arguments = '/PID ' + $p.Id + ' /T /F'
        $kill.UseShellExecute = $false
        $kill.CreateNoWindow = $true
        $null = [System.Diagnostics.Process]::Start($kill).WaitForExit(15000)
    } catch { }                 # no answer stays no answer, whether or not its tree could be ended
    return $null
}

function Get-LostDisk {
    # DID WINDOWS TAKE THE DISK AWAY FROM THE VM THAT RUNS NOW (DGO-3687)? Measured 2026-12-18 10:39:38Z on the HP:
    #   Ntfs/Operational 141   "An operation failed because the disk was full" - C: showed 5.39 GB free, all of it
    #                          NTFS's own reserve; a request for 1 MB was refused
    #   VHDMP-Operational 126  I/O failed with status 0xC000007F on ...\ext4.vhdx
    #   VHDMP-Operational 11   "Surface for VHD ...\ext4.vhdx is invalidated and will be removed (unsurfaced)"
    # The distro's disk is a sparse file on C:; when it cannot grow, Windows removes it from the VM. The VM is not
    # stopped - it stays, with no disk, and nothing in it can write again (the same pair on 2026-12-12 18:08Z). So
    # every wsl.exe call hangs, the anchor's task stays Running, and a keepalive that only STARTS a stopped distro has
    # nothing to do. Only a new VM gets the disk back.
    # Asked of Windows' own log, never of the guest, and of no process: the same log writes id 17 ("has been
    # surfaced") each time the disk is given to a VM, so the disk is lost exactly when the NEWEST of the two that
    # names THIS distro's disk (WSL's own record of it, as platform-disk-facts.ps1 reads it) is id 11. Measured:
    # 12-16 02:39:53Z id 17, 12-18 10:39:38Z id 11, 12-18 13:29:12Z id 17 (the new VM). Newest by the log's own
    # record number, not by the clock: a clock set back between the two would put the id 17 before the id 11 and
    # call a working VM lost. The path is looked for, never the message's words - those follow Windows' language.
    # AND THE LOSS MUST BE OF THE VM THAT RUNS NOW: its process (vmmemWSL) was created BEFORE that id 11. The log
    # alone is not enough, measured: after the loss of 2026-12-12 18:08Z it wrote nothing at all until Windows was
    # started again on 12-16, so the VM that was started on 12-13 04:53Z has no id 17 - for three days of an office
    # that worked, the newest record was a removal, and on 12-13 no new session got in three times (exit -1, gone
    # by itself in minutes). A restart on those two would have been three outages. The process's creation is read
    # through CIM: Get-Process gives no StartTime for it to a user who is not elevated.
    # $null when the disk is whole, when the log holds neither, when no such process is found (an earlier WSL names
    # it vmmem, as every other VM's), and when anything cannot be read: no answer is never a reason to restart an
    # office.
    param($AsOf = $null)        # a past moment, to read what a tick then would have seen; by default now
    try {
        $vhd = ''
        foreach ($k in @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction Stop)) {
            $p = Get-ItemProperty -LiteralPath $k.PSPath -ErrorAction SilentlyContinue
            if ($p -and $p.DistributionName -eq $Distro -and $p.BasePath) {
                $name = if ($p.VhdFileName) { [string]$p.VhdFileName } else { 'ext4.vhdx' }
                $vhd = Join-Path (([string]$p.BasePath) -replace '^\\\\\?\\', '') $name
            }
        }
        if (-not $vhd) { return $null }
        $q = @{ LogName = 'Microsoft-Windows-VHDMP-Operational'; Id = 11, 17 }
        if ($AsOf) { $q.EndTime = $AsOf }
        # no event at all is an error to Get-WinEvent: caught below, $null
        $last = @(Get-WinEvent -FilterHashtable $q -ErrorAction Stop |
                  Where-Object {
                      $said = [string]$_.Message + ' ' + ((@($_.Properties) | ForEach-Object { [string]$_.Value }) -join ' ')
                      $said.IndexOf($vhd, [StringComparison]::OrdinalIgnoreCase) -ge 0
                  } | Sort-Object RecordId | Select-Object -Last 1)
        if ($last.Count -eq 0 -or $last[0].Id -ne 11) { return $null }
        $vm = @(Get-CimInstance Win32_Process -Filter "Name='vmmemWSL'" -ErrorAction Stop | Sort-Object CreationDate | Select-Object -Last 1)
        if ($vm.Count -eq 0 -or -not $vm[0].CreationDate -or $vm[0].CreationDate -ge $last[0].TimeCreated) { return $null }
        $status = if ([string]$last[0].Message -match '0x[0-9A-Fa-f]{8}') { $Matches[0] } else { 'no status' }
        return [pscustomobject]@{ At = $last[0].TimeCreated; Vhd = $vhd; Status = $status }
    } catch { return $null }
}

function Restart-DeadVm {
    # THE ONE RESTART THIS SIDE DOES BY ITSELF (DGO-3687), and only when two things are true together: no new
    # session gets into the VM within its time (the caller asked, Invoke-WslBounded), and Windows removed the disk
    # of the VM that runs now (Get-LostDisk: its log, and the VM's own process). Never on "no new session" alone:
    # on 2026-11-22 the office ran for 53 hours while no session got in (DGO-2188), and a restart there would have
    # been the outage. Never on the log alone: a VM that answers is never shut down here, whatever a log says.
    # `wsl --shutdown` ends the dead VM (measured 12-18 13:28:23Z by hand: exit 0 in 45 s, and C: got 5.8 GB back -
    # the dead VM's swap file), the distro is started again, and the anchor's task is started as wsl-restart.ps1
    # starts it; the containers come back by their own restart policy, as after a reboot. No checkpoint first: there
    # is no disk to write one to.
    # A NEW LOSS AFTER A RESTART IS ANSWERED ONCE IN $RestartEveryMinutes: while C: is still full the new VM loses
    # its disk again, and a restart every tick would be a crash of every database every five minutes. The stamp is
    # the time of the last attempt. It is written BEFORE the shutdown, so a tick that dies half way cannot make the
    # next one faster, and AGAIN after it: a C: with not one byte left takes no stamp, and the shutdown is what
    # gives C: room. A loss OLDER than the stamp is the same one, not yet answered - that shutdown gave no answer,
    # or the distro did not start: it is tried again in every tick in which no session gets in.
    # Returns what was said, whether a restart was tried and whether the distro answered after it.
    # Write-Log's echo is thrown away here: it would become
    # part of that answer.
    param($Lost)
    $ErrorActionPreference = 'Continue'
    $full = if ($Lost.Status -eq '0xC000007F') { ' - C: was full' } else { '' }
    $what = "Windows removed the disk of the running VM at $($Lost.At.ToString('yyyy-MM-dd HH:mm:ss')) ($($Lost.Status) on $($Lost.Vhd))$full, and no new session gets into it"
    $stamp = Join-Path $LogDir 'vm-restart.stamp'
    $no = ''
    try {
        if (Test-Path -LiteralPath $stamp) {
            $stampAt = (Get-Item -LiteralPath $stamp).LastWriteTimeUtc
            $ago = [int]((Get-Date).ToUniversalTime() - $stampAt).TotalMinutes
            if ($Lost.At.ToUniversalTime() -gt $stampAt -and $ago -lt $RestartEveryMinutes) {
                $no = "$what; it was restarted $ago min ago and lost its disk again, so it is NOT restarted before $RestartEveryMinutes min have passed: C: has to be given room"
            }
        }
    } catch { }
    if ($no) {
        Write-Log "DISK LOST  $no" | Out-Null
        return [pscustomobject]@{ Done = $false; Tried = $false; Said = $no }
    }
    $mark = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss') + '  ' + $what
    try {
        if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
        Set-Content -LiteralPath $stamp -Value $mark -Encoding utf8 -ErrorAction Stop
    } catch { }
    Write-Log "DISK LOST  $what - restarting it (wsl --shutdown)" | Out-Null
    $free0 = [math]::Round((Get-PSDrive -Name C).Free / 1GB, 1)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $down = Invoke-WslBounded -WslArgs @('--shutdown') -Seconds 90
    Write-Log ("  wsl --shutdown: " + $(if ($null -eq $down) { 'no answer in 90 s' } else { "exit $down" }) + " after $([int]$sw.Elapsed.TotalSeconds) s") | Out-Null
    Start-Sleep -Seconds 5
    try { Set-Content -LiteralPath $stamp -Value $mark -Encoding utf8 -ErrorAction Stop } catch { }
    $free1 = [math]::Round((Get-PSDrive -Name C).Free / 1GB, 1)
    $up = Invoke-WslBounded -WslArgs @('-d', $Distro, '-u', 'root', '-e', '/bin/true') -Seconds $ProbeSeconds
    # the anchor by its own place and name, and the earlier root-level name for an office not moved into the folder
    $kept = Get-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($kept) { Start-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -ErrorAction SilentlyContinue }
    else { Start-ScheduledTask -TaskName 'Platform-OS-Keepalive' -ErrorAction SilentlyContinue }
    # said as done only when the distro answered (DGO-4814): on 2026-12-30 three attempts in a row, with C: at 0 GB, gave no
    # answer at all and were each written down as RESTARTED - the office stayed down until Windows itself was restarted
    $ok = ($up -eq 0)
    $did = $(if ($ok) { 'restarted' } else { 'NOT restarted, though it was tried' }) + " by the health check: wsl --shutdown " + $(if ($null -eq $down) { 'gave no answer in 90 s' } else { "exit $down" }) +
           ", the distro's start " + $(if ($null -eq $up) { "gave no answer in $ProbeSeconds s" } else { "exit $up" }) +
           ", $([int]$sw.Elapsed.TotalSeconds) s in all; C: $free0 GB free before, $free1 GB after the shutdown"
    Write-Log ($(if ($ok) { 'RESTARTED  ' } else { 'NOT RESTARTED  ' }) + $did) | Out-Null
    return [pscustomobject]@{ Done = $ok; Tried = $true; Said = "$what; $did" }
}

function Invoke-Keepalive {
    # 1. Start the distro. Idempotent: no-op if running, boots it if stopped.
    #    -u root so it does not depend on the login user's shell profile succeeding.
    $recovered = $false
    try {
        & wsl.exe -d $Distro -u root -e /bin/true 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "wsl exited $LASTEXITCODE" }
    } catch {
        Write-Log "FAIL  could not start distro '$Distro': $_"
        return
    }

    # 1b. The guest's own memory guard, put there by this side (see Install-GuestGuard).
    Install-GuestGuard

    # 2. docker enabled is not the same as docker active. A freshly booted distro may still
    #    be activating.
    $state = (& wsl.exe -d $Distro -u root -e systemctl is-active docker 2>&1 | Out-String).Trim()
    if ($state -ne 'active') {
        Write-Log "docker is '$state' - starting it"
        & wsl.exe -d $Distro -u root -e systemctl start docker 2>&1 | Out-Null
        Start-Sleep -Seconds 5
        $state = (& wsl.exe -d $Distro -u root -e systemctl is-active docker 2>&1 | Out-String).Trim()
        $recovered = $true
    }

    # 3. Container census. NOTE the socket is not the default one on this host.
    $count = Get-ContainerCount

    if ($count -lt $MinContainers) {
        Write-Log "WARN  docker=$state but only $count containers running (expected at least $MinContainers)"
        Write-Log "      restart policies are unless-stopped so they should come up on their own."
        Write-Log "      If this persists the stack needs a real bring-up, not a keepalive."
    }
    elseif ($recovered) {
        Write-Log "RECOVERED  distro and docker started, $count containers running"
    }
    # Steady state logs nothing. This runs every 5 minutes and must not fill the disk.
}

function Install-Task {
    # THE ANCHOR. Measured 2026-08-12: WSL tears the distro down as soon as the last client
    # detaches, even with systemd as PID 1 and vmIdleTimeout=86400000 in .wslconfig.
    #   11:16:04  Ubuntu = Stopped   (seconds after commands finished)
    #   11:17:44  Ubuntu = Running   (only because the keepalive poked it)
    # The stack was therefore not running at all - it was being cold-started every few minutes,
    # living for seconds, then dying. Symptoms: dockerd uptime 9s, containers perpetually
    # "Up 14 seconds", n8n logging "Last session crashed" repeatedly, 105 orphaned executions.
    #
    # Poking WSL on a timer does NOT fix this - it just restarts it after each death. The fix is
    # to hold ONE long-lived process inside the distro so the client count never reaches zero.
    # Task Scheduler owns that process; if it ever dies the 5-minute trigger starts a new one,
    # and MultipleInstances=IgnoreNew stops duplicates piling up.
    # WINDOW VISIBILITY: wsl.exe is a CONSOLE application. A scheduled task with an Interactive
    # principal that executes it directly pops a visible terminal window every time it fires -
    # every 2 minutes, forever. Reported by the owner 2026-08-12 ("terminal windows opening by
    # themselves, 3 in the past minutes") and it was entirely self-inflicted.
    #
    # Launching through powershell.exe -WindowStyle Hidden gives the child an already-hidden
    # console to inherit, so nothing appears on screen. PowerShell also stays alive for the
    # lifetime of the child, which keeps the task in the Running state - that is what makes
    # MultipleInstances=IgnoreNew work as the duplicate guard.
    # Launch through hidden-run.vbs. powershell -WindowStyle Hidden was NOT enough - the process
    # still creates its console before hiding it, which is a visible flash every 2 minutes. wscript
    # is a GUI-subsystem binary and WScript.Shell.Run(cmd, 0, True) never creates a window at all.
    # The True makes it block for the child's lifetime, so the task stays Running and
    # MultipleInstances=IgnoreNew still guards against duplicate anchors.
    #
    # SINCE 2026-10-15: conhost.exe --headless, and hidden-run.vbs is gone. VBScript is being retired
    # from Windows (this machine logged a VBScriptDeprecationAlert every 12 minutes, one per launch), and
    # a keepalive that stops launching the day it is switched off takes the office down with it.
    # conhost --headless hosts the console application with no window at all, and lives exactly as long
    # as it - the three things hidden-run.vbs gave, measured under Task Scheduler with this task's
    # principal (DGO-625): the task is Running for the child's whole life, the child's exit code is the
    # task's result, no visible window is owned by either process, and a second start is ignored
    # (IgnoreNew) - so the duplicate guard still holds.
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' `
        -Argument ('--headless wsl.exe -d ' + $Distro + ' -u root -e /bin/sleep infinity')

    # Delays are load-bearing, measured 2026-08-12 on a real reboot:
    #   11:40:27 Windows booted
    #   11:40:38 ARSO signed the user in (11s)
    #   11:40:41 logon trigger fired 3s later -> anchor died 0xC000013A immediately, because
    #            LxssManager/vmcompute were not ready yet. Stack stayed down.
    #   11:45:41 the 5-minute backstop fired -> anchor held, distro up, 47 containers.
    # So it DID self-heal, but cost 5 minutes it did not need to. A 60s logon delay lets WSL's
    # subsystem finish starting, and the 2-minute repeat (was 5) halves the worst case if it
    # still loses the race.
    $tStart = New-ScheduledTaskTrigger -AtStartup
    $tStart.Delay = 'PT90S'
    $tLogon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $tLogon.Delay = 'PT60S'
    $tEvery = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
                -RepetitionInterval (New-TimeSpan -Minutes 2)

    # ExecutionTimeLimit ZERO is load-bearing: the action is a process that never exits by design.
    # Any non-zero limit would have Task Scheduler kill the anchor and drop the stack.
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

    # RunLevel Highest requires an ELEVATED shell to register. The keepalive does not need
    # elevation to do its job - wsl.exe runs fine as the ordinary user - so default to Limited
    # and let the caller opt into Highest with -Elevated when running as admin.
    $level = if ($Elevated) { 'Highest' } else { 'Limited' }
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
        -LogonType Interactive -RunLevel $level

    # An AtStartup trigger requires an ELEVATED shell to register - it is a machine-scope trigger,
    # independent of any user session. RunLevel is not what blocks it; the trigger itself is.
    # So: try the full set, and if that is refused, fall back to logon+recurring, which registers
    # fine unelevated. Degrading is better than failing, but SAY which one landed.
    $withBoot = $true
    try {
        Register-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -Action $action `
            -Trigger @($tStart, $tLogon, $tEvery) -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
    } catch {
        $withBoot = $false
        try {
            Register-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -Action $action `
                -Trigger @($tLogon, $tEvery) -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
        } catch {
            Write-Output "REGISTRATION FAILED even without the startup trigger: $_"
            return
        }
    }

    # VERIFY rather than assume. The previous version printed INSTALLED after a failed
    # registration, which is exactly the kind of false success this project keeps getting bitten by.
    $check = Get-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $check) {
        Write-Output "REGISTRATION REPORTED OK BUT TASK IS NOT PRESENT - treat as failed."
        return
    }

    # AT BOOT WITH NOBODY SIGNED IN (C29, measured 2026-11-28 on the HP: all three tasks "Interactive only", so after a
    # Windows restart the office waited for a logon). An Interactive principal never runs while no one is signed in,
    # whatever its triggers say. A SECOND task beside the keepalive, with an S4U principal (runs whether the user is
    # signed in or not, no password stored), holds the same anchor from boot. It is a second task and not the
    # keepalive itself on purpose: if WSL refused to start in a non-interactive session, the logon keepalive above
    # still brings the office up exactly as before - the new task can only add. Registering S4U needs an elevated
    # shell (-Elevated); unelevated, it is said and skipped. Its first real proof is a watched Windows restart.
    $bootTask = $false
    if ($Elevated) {
        try {
            $s4u = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Highest
            $tBoot = New-ScheduledTaskTrigger -AtStartup
            $tBoot.Delay = 'PT90S'
            Register-ScheduledTask -TaskPath $TaskFolder -TaskName 'Boot' -Action $action -Trigger $tBoot `
                -Settings $settings -Principal $s4u -Force -ErrorAction Stop | Out-Null
            $bootTask = $null -ne (Get-ScheduledTask -TaskPath $TaskFolder -TaskName 'Boot' -ErrorAction SilentlyContinue)
        } catch {
            Write-Output "  Boot (S4U, at startup) NOT registered: $_"
        }
    }

    Install-CompanionTasks
    Remove-LegacyTasks

    $trig = if ($withBoot) { 'startup(+90s) + logon(+60s) + every 2 min' } else { 'logon(+60s) + every 2 min (NO startup trigger)' }
    $boot = if ($bootTask) { 'Boot (S4U) at startup with nobody signed in' } else { 'NO Boot task (needs -Elevated)' }
    Write-Log "INSTALLED '$TaskFolder$TaskName' runlevel=$level triggers=$trig; $boot; distro='$Distro'"
    Write-Output ""
    Write-Output "Verify:  Get-ScheduledTask -TaskPath '$TaskFolder'"
    Write-Output "Run now: Start-ScheduledTask -TaskPath '$TaskFolder' -TaskName '$TaskName'"
    Write-Output "Log:     $LogFile"
    if (-not $withBoot) {
        Write-Output ""
        Write-Output "WITHOUT the startup trigger this recovers the stack when you LOG IN, and"
        Write-Output "self-heals every 5 minutes thereafter - but a reboot with nobody logging in"
        Write-Output "leaves the stack down until someone does. To add the boot trigger, run this"
        Write-Output "once from an Administrator PowerShell:"
        Write-Output ""
        Write-Output "  powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Install -Elevated"
    }
}

function Install-CompanionTasks {
    $ps = (Get-Command powershell.exe).Source
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
        -LogonType Interactive -RunLevel Limited

    # --- graceful shutdown, triggered by System event 1074 (shutdown/restart initiated) ---
    # There is no -AtShutdown trigger in New-ScheduledTaskTrigger, and Task Scheduler's own
    # shutdown handling does not run actions. An event trigger on 1074 fires the moment something
    # initiates the restart, which is the earliest hook available without Group Policy.
    try {
        $xpath = "<QueryList><Query Id='0' Path='System'><Select Path='System'>*[System[(EventID=1074)]]</Select></Query></QueryList>"
        $cls = Get-CimClass -ClassName MSFT_TaskEventTrigger -Namespace Root/Microsoft/Windows/TaskScheduler
        $evt = New-CimInstance -CimClass $cls -ClientOnly
        $evt.Subscription = $xpath
        $evt.Enabled = $true

        $act = New-ScheduledTaskAction -Execute 'conhost.exe' `
            -Argument ('--headless "' + $ps + '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Shutdown -Distro ' + $Distro)
        # Short limit: if we have not finished in 60s the machine is going down anyway.
        $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Seconds 60)

        Register-ScheduledTask -TaskPath $TaskFolder -TaskName 'Shutdown' -Action $act -Trigger $evt `
            -Settings $set -Principal $principal -Force -ErrorAction Stop | Out-Null
        Write-Output "  registered ${TaskFolder}Shutdown (event 1074, best effort)"
    } catch {
        Write-Output "  ${TaskFolder}Shutdown NOT registered: $_"
    }

    # --- health check every 5 minutes, alerts on TRANSITION only ---
    try {
        $act2 = New-ScheduledTaskAction -Execute 'conhost.exe' `
            -Argument ('--headless "' + $ps + '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -HealthCheck -Distro ' + $Distro)
        $t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) `
                -RepetitionInterval (New-TimeSpan -Minutes 5)
        $set2 = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 4)

        Register-ScheduledTask -TaskPath $TaskFolder -TaskName 'Health' -Action $act2 -Trigger $t2 `
            -Settings $set2 -Principal $principal -Force -ErrorAction Stop | Out-Null
        Write-Output "  registered ${TaskFolder}Health (every 5 min, alerts on transition)"
    } catch {
        Write-Output "  ${TaskFolder}Health NOT registered: $_"
    }
}

# The root-level tasks of installs before the folder. Removed only once the folder's keepalive exists (Install-Task
# verifies it first), so a failed install never leaves the office with no anchor at all.
$LegacyTasks = @('Platform-OS-Keepalive', 'Platform-OS-Shutdown', 'Platform-OS-Health')

function Remove-LegacyTasks {
    foreach ($n in $LegacyTasks) {
        if (Get-ScheduledTask -TaskPath '\' -TaskName $n -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskPath '\' -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue
            Write-Output "  removed the earlier root-level task $n"
        }
    }
}

function Uninstall-Task {
    foreach ($n in @($TaskName, 'Boot', 'Shutdown', 'Health')) {
        Unregister-ScheduledTask -TaskPath $TaskFolder -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue
    }
    Remove-LegacyTasks
    Write-Log "REMOVED tasks: $TaskFolder($TaskName, Boot, Shutdown, Health) and the root-level Platform-OS-* ones"
}

function Show-Status {
    Write-Output "=== scheduled tasks ($TaskFolder) ==="
    foreach ($n in @('Boot', 'Shutdown', 'Health')) {
        $o = Get-ScheduledTask -TaskPath $TaskFolder -TaskName $n -ErrorAction SilentlyContinue
        Write-Output ("  " + $n + ": " + $(if ($o) { [string]$o.State + ", logon " + [string]$o.Principal.LogonType } else { 'not installed' }))
    }
    $t = Get-ScheduledTask -TaskPath $TaskFolder -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $t) {
        $old = Get-ScheduledTask -TaskPath '\' -TaskName 'Platform-OS-Keepalive' -ErrorAction SilentlyContinue
        Write-Output $(if ($old) { "  the earlier root-level Platform-OS-Keepalive is installed: run -Install to move it into $TaskFolder" } else { "  NOT INSTALLED" })
    }
    else {
        Write-Output ("  state: " + $t.State + ", logon " + [string]$t.Principal.LogonType)
        $i = Get-ScheduledTaskInfo -TaskPath $TaskFolder -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($i) {
            Write-Output ("  last run:    " + $i.LastRunTime)
            Write-Output ("  last result: " + $i.LastTaskResult)
            Write-Output ("  next run:    " + $i.NextRunTime)
        }
    }

    Write-Output "=== windows uptime ==="
    $b = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    $up = New-TimeSpan -Start $b -End (Get-Date)
    Write-Output ("  booted " + $b + "   uptime " + $up.ToString('dd\.hh\:mm\:ss'))

    Write-Output "=== stack ==="
    Write-Output ("  containers running: " + (Get-ContainerCount))

    if (Test-Path $LogFile) {
        Write-Output "=== last 10 log lines ==="
        Get-Content $LogFile -Tail 10 | ForEach-Object { Write-Output ("  " + $_) }
    }
}

function Invoke-GracefulShutdown {
    # WHY: Windows kills the WSL VM outright on restart, so Postgres never checkpoints and does
    # CRASH RECOVERY on the way back up. That is not cosmetic - the 2026-08-12 restart left 105
    # orphaned n8n executions, which errorHandler01 then swept into NEEDS_REVIEW, falsely flagging
    # ~N client documents for human attention. A clean stop removes that whole class of damage.
    #
    # HONEST LIMITATION: this is BEST EFFORT. Windows does not wait for Task Scheduler tasks during
    # shutdown the way it waits for Group Policy shutdown scripts. Triggering on System event 1074
    # (shutdown initiated) buys a head start, usually a few seconds, before the axe falls. So the
    # order below matters more than completeness: stop the WRITERS first so the databases stop
    # receiving work, then checkpoint the databases. (That order was the first version's; see below for
    # why it stops nothing now.)
    #
    # SINCE 2026-10-15 (DGO-634): a CHECKPOINT in each of this office's Postgres servers, and nothing is
    # stopped. The first version stopped containers by name - n8n-postgres-owner-laptop and its
    # neighbours, another deployment's names, so on this office it stopped nothing - and stopping is the
    # wrong tool anyway: `docker stop` marks a container manually stopped, and restart: unless-stopped then
    # leaves it DOWN after the very reboot it was stopped for. A CHECKPOINT writes every dirty page now, so
    # the crash recovery after the axe falls has almost nothing to replay, and no container changes state.
    # The servers are found by IMAGE (postgres, supabase/postgres - not postgres-meta, not postgrest), and
    # only among the containers THIS checkout's compose project runs: the engine also carries a
    # neighbour's stack, whose databases are its own business. Measured on hp-laptop: four servers
    # (n8n, supabase, plane, authentik), each answered CHECKPOINT; the neighbour's was left out.
    Write-Log "SHUTDOWN signal - a CHECKPOINT in every Postgres of this office (best effort)"
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $repo = Get-OfficeRepo
    # The office's folder as the distro names it: asked of WSL itself, which reads both a C:\ path and a
    # \\wsl.localhost\<distro>\... one (`dgo home move` puts the folder there, DGO-2019) - a path built by hand
    # from the drive letter came out as /mnt/\... for the second, and the checkpoint then found no database.
    $wd = ((& wsl.exe -d $Distro -e wslpath -a "$repo" 2>$null) | Select-Object -First 1)
    if (-not $wd) { $wd = '/mnt/' + $repo.Substring(0, 1).ToLower() + ($repo.Substring(2) -replace '\\', '/') }
    $dbs  = @()
    try {
        $rows = & wsl.exe -d $Distro -u root -e docker -H unix:///run/bbox-docker.sock ps `
                  --filter "label=com.docker.compose.project.working_dir=$wd" --format '{{.Names}} {{.Image}}' 2>$null
        $dbs = @($rows | Where-Object { $_ -match '^\S+ (\S+/)?postgres:\S+$' } | ForEach-Object { ($_ -split ' ')[0] })
    } catch { Write-Log "  could not list the databases: $_" }
    $done = 0       # the ones that answered: a call the run's limit ended (DGO-3690) is listed, not checkpointed
    foreach ($c in $dbs) {
        try {
            $r = & wsl.exe -d $Distro -u root -e docker -H unix:///run/bbox-docker.sock exec $c `
                    sh -c 'psql -U ${POSTGRES_USER:-postgres} -d ${POSTGRES_DB:-${POSTGRES_USER:-postgres}} -tAc CHECKPOINT' 2>&1
            if ($LASTEXITCODE -eq 0) { $done++ }
            Write-Log ("  {0}: {1} at {2}s" -f $c, (($r | Out-String).Trim()), $sw.Elapsed.TotalSeconds.ToString('0.0'))
        } catch {
            Write-Log ("  {0}: failed - {1}" -f $c, $_)
        }
    }
    $sw.Stop()
    Write-Log "SHUTDOWN checkpointed $done of $($dbs.Count) database(s) in $($sw.Elapsed.TotalSeconds.ToString('0.0'))s"
}

function Write-HostFacts {
    # WHAT THE VM CANNOT SEE: the memory of the machine it runs on. On 2026-10-06 Windows was down
    # to 275 MB free of 16 GB - the WSL VM holding 6.5 GB of it - and WSL stopped answering for two
    # minutes, while the office's own machine screen read "memory 64%": the VM's figure, which is
    # the only one it can measure. This is the one part of the office that runs ON the host, so it
    # writes the host's figure where the office reads it: <checkout>\data\power\host.json, the
    # directory the machine service already shares with a host-side agent.
    #
    # A fact, never a failure: whatever goes wrong here is swallowed, and a file that stops being
    # written simply goes stale - the reader shows nothing rather than an old number.
    try {
        $repo = Get-OfficeRepo
        $dir  = Join-Path $repo 'data\power'
        if (-not (Test-Path $dir)) { return }
        $os  = Get-CimInstance Win32_OperatingSystem
        $doc = '{"updated_at":' + [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() +
               ',"os":"windows","mem_total":' + ([int64]$os.TotalVisibleMemorySize * 1024) +
               ',"mem_free":' + ([int64]$os.FreePhysicalMemory * 1024) + (Get-DiskFacts) + '}'
        [System.IO.File]::WriteAllText((Join-Path $dir 'host.json'), $doc, (New-Object System.Text.UTF8Encoding($false)))
        # the same facts beside the guest memory guard's mirror, this side's own folder: the guard reads Windows' free
        # memory there and gives back its page cache when Windows runs short (scripts/wsl/guest-memory.sh, DGO-2623)
        if (Test-Path $LogDir) {
            [System.IO.File]::WriteAllText((Join-Path $LogDir 'host.json'), $doc, (New-Object System.Text.UTF8Encoding($false)))
        }
    } catch { }
}

function Get-DiskFacts {
    # C: and the distro's .vhdx, as only this side sees them (DGO-1393): platform-disk-facts.ps1 says why. Its own
    # file, like the power hold, so that a fault in it can never break this one: whatever it does not answer well is
    # left out of host.json, never guessed.
    try {
        $f = Join-Path $PSScriptRoot 'platform-disk-facts.ps1'
        if (-not (Test-Path $f)) { return '' }
        $s = [string](& $f -Distro $Distro)
        # only pairs that make a JSON object of their own (a {GUID} in a path is fine; a torn answer is not)
        if ($s.StartsWith(',"')) { $null = ConvertFrom-Json ('{' + $s.Substring(1) + '}'); return $s }
    } catch { }
    return ''
}

function Invoke-DiskTrim {
    # C: BACK FROM THE DISTRO'S SPARSE .VHDX (DGO-1393): platform-disk-trim.ps1 says when and why. Its own file, like
    # the power hold, so that a fault in it can never break this one; every failure is swallowed here on purpose.
    try {
        $f = Join-Path $PSScriptRoot 'platform-disk-trim.ps1'
        if (Test-Path $f) { & $f -Distro $Distro -MinFreeGB $MinFreeGB | Out-Null }
    } catch { }
}

function Invoke-PowerHold {
    # THE POWER HALF OF THE SAME TICK. The office declares what the host must do when it locks or
    # closes its lid (machine /api/power; defaults: keep running) and on macOS an agent enforces it.
    # On Windows nothing did - /api/power read "agent": "absent" on 2026-10-09, with the owner about
    # to leave the office working unattended over Shabbat. The work lives in its own file so that a
    # fault in it can never break this one; every failure is swallowed here on purpose.
    try {
        $hold = Join-Path $PSScriptRoot 'platform-power-hold.ps1'
        if (Test-Path $hold) {
            $repo = Get-OfficeRepo
            & $hold -Repo $repo | Out-Null
        }
    } catch { }
}

function Sync-HostScripts {
    # THE COPY ON C: FOLLOWS THE OFFICE'S TEXT (DGO-4072, DGO-3695). After `dgo home move` the tasks run this folder
    # on C: on purpose (Get-OfficeRepo says why), and nothing ever copied a newer file into it: on the HP it was the
    # text of 2026-12-02, a fix to this file ran nowhere until it was copied by hand (DGO-3687), and on 2026-12-23
    # nine of its files were not the office's. So the health tick takes the office's scripts\windows\*.ps1 and
    # scripts\wsl\guest-memory.sh by itself:
    #   - only when a session got into the guest this tick (the office's folder is read through it), and LAST in the
    #     tick, once its state is written: a read of that folder has no time of its own;
    #   - only when this copy is not the office's own folder (an office that never moved runs its own files);
    #   - only the office's COMMITTED text: the very bytes read are what the office's last commit holds (their git
    #     blob id is HEAD's) - a session's edit, saved or not, or a file never committed is not taken (Test-OfficeCommitted);
    #   - the changed files as ONE set (the keepalive and the trim load wsl-limit.ps1 beside them), and only once
    #     every one of them has been still for ten minutes;
    #   - a .ps1 that does not parse stops the whole set until its next text: nothing of the set is taken alone;
    #   - each written beside and put in place with Replace, this file last, the old text kept in
    #     $LogDir\backup-sync\ (nothing is ever deleted, and a file the office no longer has stays), one keepalive.log
    #     line per file; a set that could not all be put in place is put back from those copies - never half of one,
    #     and never a file gone (a Replace that failed half-way has its old text in the copy already);
    #   - a refusal or a failure is said once, and again each day it lasts (sync.json keeps the last words), and
    #     tried again on every tick.
    # Cheap on a tick: one listing of each folder; a file is read only when its length or time, or its copy's here,
    # changed since the last look (sync.json, this side's own folder) - a copy changed by hand is put right too.
    $rec = @{}
    $recFile = Join-Path $LogDir 'sync.json'
    $save = { try { [System.IO.File]::WriteAllText($recFile, (ConvertTo-Json -Compress -InputObject $rec), (New-Object System.Text.UTF8Encoding($false))) } catch { } }
    $say = {
        param([string]$Text)
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); $at = [int64]0
        [void][int64]::TryParse([string]$rec['!said_at'], [ref]$at)
        if ($rec['!said'] -ne $Text -or ($now - $at) -gt 86400) {
            try { Write-Log ('WARN  sync: ' + $Text) | Out-Null } catch { }
            $rec['!said_at'] = [string]$now
        }
        $rec['!said'] = $Text
    }
    $stamp = {
        param($w)
        $d = '-'
        if (Test-Path -LiteralPath $w.dst) { $i = Get-Item -LiteralPath $w.dst -Force; $d = '{0}:{1}' -f $i.Length, $i.LastWriteTimeUtc.Ticks }
        return ('{0}:{1}|{2}' -f $w.src.Length, $w.src.LastWriteTimeUtc.Ticks, $d)
    }
    try {
        $repo = Get-OfficeRepo
        $here = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
        if (-not $repo -or -not $here -or ($repo.TrimEnd('\') -eq $here.TrimEnd('\'))) { return }
        try { (Get-Content -LiteralPath $recFile -Raw -ErrorAction Stop | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $rec[$_.Name] = [string]$_.Value } } catch { }
        $want = @()
        foreach ($f in @(Get-ChildItem -LiteralPath (Join-Path $repo 'scripts\windows') -Filter '*.ps1' -File -ErrorAction Stop)) {
            $want += [pscustomobject]@{ src = $f; dst = (Join-Path $PSScriptRoot $f.Name); key = ('scripts\windows\' + $f.Name) }
        }
        $g = Join-Path $repo 'scripts\wsl\guest-memory.sh'
        if (Test-Path -LiteralPath $g) {
            $want += [pscustomobject]@{ src = (Get-Item -LiteralPath $g); dst = (Join-Path $here 'scripts\wsl\guest-memory.sh'); key = 'scripts\wsl\guest-memory.sh' }
        }
        $take = @(); $young = $false
        foreach ($w in $want) {
            $sig = & $stamp $w
            if ($rec[$w.key] -eq $sig) { continue }                  # both sides as they were at the last look
            $new = [System.IO.File]::ReadAllBytes($w.src.FullName)
            $same = $false
            if (Test-Path -LiteralPath $w.dst) {
                $old = [System.IO.File]::ReadAllBytes($w.dst)
                $same = ($old.Length -eq $new.Length) -and ([Convert]::ToBase64String($old) -eq [Convert]::ToBase64String($new))
            }
            if ($same) { $rec[$w.key] = $sig; continue }
            if (((Get-Date).ToUniversalTime() - $w.src.LastWriteTimeUtc).TotalMinutes -lt 10) { $young = $true }
            $take += [pscustomobject]@{ w = $w; bytes = $new; sig = $sig }
        }
        if ($take.Count -eq 0) { $rec.Remove('!said'); $rec.Remove('!said_at'); & $save; return }
        if ($young) { & $save; return }                              # the changed ones looked at again next tick
        # staged beside each file, every .ps1 parsed as PowerShell itself will read it, before any is put in place. A
        # set refused is not recorded as looked at - not the file that does not parse, not the others - so it waits
        # whole for that file's next text, and is read again each tick meanwhile (said once)
        $bad = @()
        foreach ($t in $take) {
            $tmp = $t.w.dst + '.sync-tmp'
            [System.IO.File]::WriteAllBytes($tmp, $t.bytes)
            if ($t.w.dst -like '*.ps1') {
                $tok = $null; $errs = $null
                [void][System.Management.Automation.Language.Parser]::ParseFile($tmp, [ref]$tok, [ref]$errs)
                if (@($errs).Count -gt 0) { $bad += ($t.w.key + ': ' + [string]@($errs)[0].Message) }
            }
        }
        if ($bad.Count -gt 0) {
            & $say ("the office's scripts were not taken - " + ($bad -join '; '))
            & $save; return
        }
        $ids = @{}
        foreach ($t in $take) { $t | Add-Member -NotePropertyName id -NotePropertyValue (Get-GitBlobId $t.bytes); $ids[$t.w.key] = $t.id }
        $c = Test-OfficeCommitted -Repo $repo -Files $ids
        if ($c -ne $true) {
            $what = if ($null -eq $c) { 'git could not be asked in the guest' } else { 'not all of it is what the last commit holds' }
            & $say ("waiting: {0} - {1}" -f (@($take | ForEach-Object { $_.w.key }) -join ', '), $what)
            & $save; return
        }
        $bak = Join-Path $LogDir ('backup-sync\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
        $put = @(); $cur = $null
        # the file the tasks run last: a set that fails before it never touched it
        $order = @($take | Where-Object { $_.w.key -ne 'scripts\windows\platform-keepalive.ps1' }) +
                 @($take | Where-Object { $_.w.key -eq 'scripts\windows\platform-keepalive.ps1' })
        try {
            foreach ($t in $order) {
                $tmp = $t.w.dst + '.sync-tmp'
                if (Test-Path -LiteralPath $t.w.dst) {
                    if (-not (Test-Path -LiteralPath $bak)) { New-Item -ItemType Directory -Path $bak -Force | Out-Null }
                    $b = Join-Path $bak (Split-Path $t.w.dst -Leaf)
                    $cur = [pscustomobject]@{ t = $t; bak = $b }
                    [System.IO.File]::Replace($tmp, $t.w.dst, $b)
                    $put += $cur; $cur = $null
                } else {
                    Move-Item -LiteralPath $tmp -Destination $t.w.dst
                    $put += [pscustomobject]@{ t = $t; bak = $null }
                }
            }
        } catch {
            # NEVER HALF A SET, NEVER A FILE GONE - by renames alone, which need no free byte (a full C: is when a
            # Replace fails). The file whose Replace failed half-way (1177, ERROR_UNABLE_TO_MOVE_REPLACEMENT_2: its
            # old text already moved to the copy, nothing in its place) first: its old text moved back, or failing
            # that its new one (parsed, committed) - never nothing, for this file the tasks run would never start
            # again; with the new text there, the set put in place stays new (whole when it is the keepalive, last;
            # else the files after it are named, still old, and taken next tick). Else what was put in place goes
            # back to its old text, the new moved aside (.sync-new-<stamp>; a file new here stays: no old text loads
            # it). Tried again next tick.
            $err = "$_"
            $lost = @(); $kept = $false
            $aside = '.sync-new-' + (Split-Path $bak -Leaf)
            # Each step judged by the file being there afterwards, not by whether the move threw; the file in flight
            # tried three times a second apart (a scanner's hold on a file just written is what fails a Replace).
            if ($cur -and -not (Test-Path -LiteralPath $cur.t.w.dst)) {
                $dst = $cur.t.w.dst
                foreach ($n in 1, 2, 3) {
                    if ($n -gt 1) { Start-Sleep -Seconds 1 }
                    try { [System.IO.File]::Move($cur.bak, $dst) } catch { }
                    if (Test-Path -LiteralPath $dst) { break }
                    try { [System.IO.File]::Move($dst + '.sync-tmp', $dst) } catch { }
                    if (Test-Path -LiteralPath $dst) { $kept = $true; break }
                }
                if ($kept) {
                    $old = @($order | Where-Object { $t0 = $_; $t0 -ne $cur.t -and -not @($put | Where-Object { $_.t -eq $t0 }).Count })
                    $lost += ($cur.t.w.key + ' (the new text put there, and the set put in place left new' +
                              $(if ($old.Count) { '; still old, taken next tick: ' + (@($old | ForEach-Object { $_.w.key }) -join ', ') } else { '' }) +
                              '; its old text: ' + $cur.bak + ')')
                } elseif (-not (Test-Path -LiteralPath $dst)) {
                    $lost += ($cur.t.w.key + ' (NOTHING in its place; its new text: ' + $dst + '.sync-tmp, its old: ' + $cur.bak + ')')
                }
            }
            foreach ($p in $put) {
                if ($kept -or -not $p.bak) { continue }
                $dst = $p.t.w.dst; $new = $dst + $aside
                try { [System.IO.File]::Move($dst, $new) } catch { }
                if (Test-Path -LiteralPath $dst) { $lost += ($p.t.w.key + ' (still the new text; its old text: ' + $p.bak + ')'); continue }
                try { [System.IO.File]::Move($p.bak, $dst) } catch { }
                if (Test-Path -LiteralPath $dst) { continue }                            # its old text back
                try { [System.IO.File]::Move($new, $dst) } catch { }
                if (Test-Path -LiteralPath $dst) { $lost += ($p.t.w.key + ' (still the new text; its old text: ' + $p.bak + ')') }
                else { $lost += ($p.t.w.key + ' (NOTHING in its place; its new text: ' + $new + ', its old: ' + $p.bak + ')') }
            }
            if ($lost.Count -eq 0) { & $say ("the office's scripts were not put in place, and what was is back as it was - " + $err) }
            else { try { Write-Log ('ERROR sync: not put back - ' + ($lost -join '; ') + ' - after: ' + $err) | Out-Null } catch { } }
            & $save; return
        }
        foreach ($p in $put) {
            $was = if ($p.bak) { 'the old text kept in ' + $bak } else { 'new here' }
            Write-Log ("SYNC  took {0} from the office's commit ({1}; {2})" -f $p.t.w.key, $p.t.id.Substring(0, 12), $was) | Out-Null
            $rec[$p.t.w.key] = & $stamp $p.t.w
        }
        $rec.Remove('!said'); $rec.Remove('!said_at')
        & $save
    } catch {
        & $say ("$_"); & $save
    }
}

function Get-GitBlobId {
    # the id git gives these bytes as a file's text ("blob <length>\0" + bytes, SHA-1): what `git rev-parse
    # HEAD:<path>` answers when the commit holds exactly them
    param([byte[]]$Bytes)
    $h = [Security.Cryptography.SHA1]::Create()
    $head = [System.Text.Encoding]::ASCII.GetBytes('blob ' + $Bytes.Length + [char]0)
    [void]$h.TransformBlock($head, 0, $head.Length, $null, 0)
    [void]$h.TransformFinalBlock($Bytes, 0, $Bytes.Length)
    return (-join ($h.Hash | ForEach-Object { $_.ToString('x2') }))
}

function Test-OfficeCommitted {
    # WHETHER THESE BYTES ARE WHAT THE OFFICE'S LAST COMMIT HOLDS (DGO-4072): each key's blob in HEAD is the id of
    # the very bytes read here (Get-GitBlobId), so what is copied is what was checked - an edit or a revert between
    # the read and the question cannot slip through, and a file never committed has no blob. Windows has no git, so
    # git is asked inside the guest, in one call with a time of its own (Invoke-WslBounded); `rev-parse` only reads
    # objects - nothing in .git is written, no filter or hook of the folder's config is run. $Files: key -> blob id.
    # $true or $false; $null when it could not be asked (no answer, or a folder that is no guest or drive path).
    param([string]$Repo, [hashtable]$Files)
    $d = $Distro; $p = $null
    if ($Repo -match '^\\\\wsl(?:\.localhost|\$)\\([^\\]+)(\\.*)$') { $d = $Matches[1]; $p = $Matches[2] -replace '\\', '/' }
    elseif ($Repo -match '^([A-Za-z]):(\\.*)?$') { $p = '/mnt/' + $Matches[1].ToLower() + ($Matches[2] -replace '\\', '/') }
    if (-not $p -or $p -match "['""]" -or @($Files.Keys | Where-Object { $_ -match "['""]" }).Count -gt 0) { return $null }
    # no double quote in the text: Invoke-WslBounded puts the whole of it in one pair
    $git = "git -c safe.directory='*'"
    $sh = "cd '$p' || exit 3; $git rev-parse -q --verify HEAD >/dev/null || exit 3"
    foreach ($k in $Files.Keys) {
        if ([string]$Files[$k] -notmatch '^[0-9a-f]{40}$') { return $null }
        $sh += "; $git rev-parse -q --verify 'HEAD:" + ($k -replace '\\', '/') + "' | grep -qxF " + $Files[$k] + ' || exit 10'
    }
    $rc = Invoke-WslBounded -WslArgs @('-d', $d, '-e', 'sh', '-c', ($sh + '; exit 0')) -Seconds $ProbeSeconds
    if ($rc -eq 0) { return $true }
    if ($rc -eq 10) { return $false }       # git's own answer: another text in HEAD, or none (10: no wsl.exe code)
    return $null                            # no answer, or not git's (no folder or no commit: 3, wsl.exe: other)
}

function Invoke-HealthCheck {
    # THE DEAD VM BEFORE ANYTHING ELSE (DGO-3687). The three calls below find the office through MOVED-TO.txt, and
    # on an office that lives in the guest that is a \\wsl.localhost path: a question to the guest with no time of
    # its own. So the one question that has a time comes first, and with it the one state this check ends by itself:
    # a VM that no new session gets into AND whose disk Windows removed (C: full) answers nothing and never will -
    # it is restarted in this tick, not after the 2 h 50 min of 2026-12-18. These need wsl.exe, the registry,
    # Windows' log and C: alone, and catch their own errors. What they found is said below, where the state is written.
    # The probe has a time of its own (Invoke-WslBounded): a VM that is there and dead holds this call for ever, and
    # a tick that never comes back says nothing. $ProbeSeconds is twice what WSL takes to refuse by itself (the
    # exit -1 of 2026-12-13 came 33 s into the tick), so its own answer is still the one that is read.
    $sessionExit = -1; $dead = $null
    try {
        $sessionExit = Invoke-WslBounded -WslArgs @('-d', $Distro, '-u', 'root', '-e', '/bin/true') -Seconds $ProbeSeconds
        if ($sessionExit -ne 0) {
            $lost = Get-LostDisk
            if ($lost) { $dead = Restart-DeadVm -Lost $lost }
        }
    } catch { }
    $hostSide = {
        Write-HostFacts     # on every tick: it must not depend on anything below succeeding
        Invoke-PowerHold    # second, for the same reason - a host that sleeps takes the office with it
        Invoke-DiskTrim     # third: a full C: stops the VM from outside (DGO-625, DGO-1393)
    }
    # WHEN NO SESSION GOT IN, THE OFFICE'S FOLDER WAITS UNTIL THE ALERT IS WRITTEN (DGO-3690). On an office that lives
    # in the guest these three reach its folder through \\wsl.localhost - a question to the same VM that just gave no
    # answer, and one with no time of its own. Asked first, such a tick could be held there and never say NO-SESSION
    # (whether that read blocks or fails fast against a frozen VM is not measured, so the alert does not depend on
    # it). On every other tick the order is as it was.
    if ($sessionExit -eq 0) { & $hostSide }
    # WHY: nothing told anyone the platform was down. The 2026-08-12 outage ran 4h37m and was found
    # by chance. This writes to the Windows EVENT LOG (durable, survives the session, greppable)
    # rather than only to a file nobody opens, and raises a desktop notification on transition.
    #
    # Reports on TRANSITION, not on every tick - an alert that fires every 5 minutes is an alert
    # nobody reads.
    $stateFile = Join-Path $LogDir 'health.state'
    # READ DEFENSIVELY. Measured 2026-10-15 (DGO-625): the real state file had been EMPTY since
    # 2026-08-31 19:01 - written in the minute the machine went down, so its bytes never reached the
    # disk - and (Get-Content -Raw) of an empty file is $null, whose .Trim() is a terminating error.
    # Every tick for 45 days died on that line, before it could rewrite the file: the office had no
    # health alert at all, the three-hour WSL outage of that morning included. A state that cannot be
    # read is 'unknown', never a reason to stop checking.
    $prev = 'unknown'
    try {
        if (Test-Path $stateFile) {
            $raw = Get-Content $stateFile -Raw -ErrorAction Stop
            if ($raw -and $raw.Trim()) { $prev = $raw.Trim() }
        }
    } catch { }

    $count = 0; $execs = -1; $why = ''
    try {
        # CAN A NEW SESSION GET IN AT ALL (DGO-2188)? Every reading below is asked through a new wsl.exe session.
        # When none gets in, the census reads 0 containers and this check said "only 0 containers running" for 53
        # hours of an office that was running (2026-11-22). Asked first, and named as what it is - with what the
        # guest's own guard last measured, which reaches this side without wsl.exe.
        # It was asked at the top of this tick (DGO-3687), and so was Windows' log about the VM's disk: what was
        # done about a disk that is gone, or why it was not, is the finding.
        if ($dead) { throw ('DISK-LOST ' + $dead.Said) }
        if ($sessionExit -ne 0) {
            $g = Get-GuestMemory
            $said = if ($g) { " the guest's guard, at its last pass: $($g.blocks) free 512 KB block(s), $($g.fails_2m) failed allocation(s) in 2 min" } else { " the guest's guard has written nothing for five minutes" }
            $how = if ($null -eq $sessionExit) { "no answer in $ProbeSeconds s" } else { "exit $sessionExit" }
            throw "NO-SESSION no new wsl.exe session gets into '$Distro' ($how): nothing can be asked of the office from Windows, whether or not it runs;$said"
        }
        # a session got in: the guest's own guard is put there, or put there again when its file changed. HERE,
        # because this check is the task that runs on a timer (Install-GuestGuard says why); it catches its own errors.
        Install-GuestGuard
        $count = Get-ContainerCount
        # THE PIPELINE, WHERE THIS OFFICE HAS ONE. Its database is found by its compose SERVICE, not by a
        # container name: a name carries the deployment (this file asked for n8n-postgres-owner-laptop
        # until 2026-10-15, on an office whose containers end in -hp, so every tick would have read
        # "No such container" as a failed check), and an office that does not run n8n has no pipeline
        # to stall.
        $db = @(& wsl.exe -d $Distro -u root -e docker -H unix:///run/bbox-docker.sock ps -q `
                  --filter label=com.docker.compose.service=n8n-postgres 2>&1 |
                Where-Object { $_ -match '^[0-9a-f]{6,}$' }) | Select-Object -First 1
        if ($count -lt $MinContainers) { $why = "only $count containers running (expected >= $MinContainers)" }
        elseif ($db) {
            # The column is camelCase, so Postgres REQUIRES double quotes around it - unquoted it
            # folds to "startedat" and errors. Those quotes have to survive PowerShell AND wsl.exe,
            # so they are backslash-escaped here. Measured failure without this:
            #   ERROR: column "startedat" does not exist
            # which the health check then correctly reported as unhealthy - a false alarm caused by
            # the checker, not the stack. Worth keeping the fail-loud behaviour, but not the bug.
            $q = 'select count(*) from execution_entity where \"startedAt\" > now() - interval ''15 minutes'';'
            $r = & wsl.exe -d $Distro -u root -e docker -H unix:///run/bbox-docker.sock `
                    exec -i $db psql -U example -d n8n -t -A -c $q 2>&1
            $execs = [int](($r | Where-Object { $_ -match '^\s*\d+\s*$' } | Select-Object -First 1))
            # Zero executions in 15 minutes with a healthy container count means the stack is UP but
            # the pipeline is DEAD - the failure mode that looks fine to every container-level check.
            if ($execs -eq 0) { $why = "stack is up ($count containers) but ZERO executions in 15 min - pipeline stalled" }
        }
        # THE HOST'S DISK (DGO-625, measured 2026-10-15): the office stopped because C: filled. WSL's
        # ext4.vhdx grows into the host's free space and does not give it back by itself, and with 2.3 GB
        # left the VM was stopped from outside - three hours down, while this check (dead since August)
        # said nothing. Below the floor the check is unhealthy BEFORE the office stops.
        $freeGB = [math]::Round((Get-PSDrive -Name C).Free / 1GB, 1)
        if (-not $why -and $freeGB -lt $MinFreeGB) {
            $why = "C: has only $freeGB GB free (floor $MinFreeGB GB) - WSL's disk grows into it, and the office stops when it is full"
        }
        # THE VM'S MEMORY (DGO-625): every new wsl.exe session needs a 512 KB contiguous ring buffer (an
        # order-7 allocation, vmbus_alloc_ring). When the VM's memory is fragmented the kernel logs
        # "page allocation failure" and the new session times out (Wsl/Service/0x8007274c): the office
        # keeps running, but nothing new can reach it. The guest's own guard holds those blocks and says how
        # many are left (DGO-2188, Get-GuestMemory); where it has written nothing, the kernel's log of the last
        # tick is counted as before.
        $g = Get-GuestMemory
        if ($g) {
            # three passes in a row, not one: a bad minute the guard repaired by itself is its work, not an alarm,
            # and an alarm that fires and clears around a threshold is one nobody reads
            if (-not $why -and -not $g.ok -and [int]$g.bad_passes -ge 3) {
                $why = "the WSL guest is short of contiguous memory for $($g.bad_passes) minutes ($($g.why)) - new wsl.exe sessions will time out (0x8007274c) while the office runs"
            }
        } else {
            $frag = & wsl.exe -d $Distro -u root -e sh -c "journalctl -k --since '-6 min' --no-pager 2>/dev/null | grep -c 'page allocation failure'" 2>&1
            $fails = [int](($frag | Where-Object { $_ -match '^\s*\d+\s*$' } | Select-Object -First 1))
            if (-not $why -and $fails -gt 0) {
                $why = "the WSL kernel failed $fails memory allocation(s) in 6 min - new wsl.exe sessions time out (0x8007274c) while the office runs"
            }
        }
    } catch {
        # the two failures that are findings of their own, said as what they are (see the top of the try)
        $why = if ("$_" -like 'NO-SESSION *') { "$_".Substring(11) }
               elseif ("$_" -like 'DISK-LOST *') { "$_".Substring(10) }
               else { "health check itself failed: $_" }
    }
    # A CALL THE RUN'S LIMIT HAD TO END IS THE FINDING (DGO-3690). The VM answered the probe and then stopped
    # answering: every reading after that is an ended call's empty output, not a number - it would say "only 0
    # containers" of an office nobody could ask. Not after a restart of a dead VM: that one says its own words.
    $cut = Get-WslCut
    if ($cut -gt 0 -and -not $dead) {
        $why = "the WSL VM stopped answering in the middle of this check: $cut wsl.exe call(s) had no answer and were ended at the run's limit, so nothing read after that is a reading"
    }

    $now = if ($why) { 'unhealthy' } else { 'healthy' }
    # WHAT IS WRITTEN FROM HERE ON CAN FAIL, AND A TICK WITH NO SESSION STILL OWES ITS HOST-SIDE ACTS (DGO-3690): they
    # wait for the alert, so they are in the finally - an error below costs the tick its words, not its power hold.
    try {
        # WRITTEN THROUGH A TEMPORARY FILE, so a machine that goes down mid-write leaves the previous state
        # or none - never the empty file that silenced this check for 45 days.
        # A STATE THAT CANNOT BE WRITTEN IS NO REASON TO SAY NOTHING (DGO-3690). A C: with no room is how the VM of
        # 2026-12-18 was lost, and on such a C: this write is the first to fail: it ended the tick before a word of
        # it was said. The alert now goes out anyway - and again at the next tick, for as long as nothing can keep
        # that it was said. A recovery is the other way round: it is announced on the tick that can keep it.
        $tmp = $stateFile + '.tmp'
        $kept = $false
        try {
            Set-Content -Path $tmp -Value $now -Encoding utf8
            Move-Item -Path $tmp -Destination $stateFile -Force
            $kept = $true
        } catch { }

        $pipe = if ($execs -ge 0) { "$execs executions in 15 min" } else { 'no n8n pipeline on this office' }
        # A RESTART IS SAID EVEN WHEN THE STATE DID NOT CHANGE (DGO-3687): C: under its floor comes before C: full, so
        # the office is already 'unhealthy' when its disk goes (on 2026-12-18 it had been for two days), and the one
        # act this check does by itself would reach no event log.
        # One that was tried and failed is said too, each time (DGO-4814).
        $acted = [bool]($dead -and $dead.Tried)
        # AN OFFICE THAT CANNOT BE ASKED IS SAID EVEN WHEN THE STATE DID NOT CHANGE (DGO-3690). C: under its floor
        # makes the office 'unhealthy' for days (2026-12-16 to 12-18), and a VM that then stops answering changes
        # nothing in that word: no line, no event, no toast - one more way for a dead VM to be met in silence. So
        # beside the state is kept whether the finding is that nothing can be asked at all ('deaf': no session got
        # in, or a call had to be ended), and entering that from any other state is a transition of its own. Said
        # once: the next tick finds 'deaf' already there. A file that cannot be read or written is no reason to stop
        # checking.
        $deaf = [bool]($why -and (($sessionExit -ne 0) -or ($cut -gt 0)))
        $kindFile = Join-Path $LogDir 'health.kind'
        $wasDeaf = $false
        try { if (Test-Path -LiteralPath $kindFile) { $wasDeaf = (("" + (Get-Content -LiteralPath $kindFile -Raw -ErrorAction Stop)).Trim() -eq 'deaf') } } catch { }
        $nowDeaf = ($deaf -and -not $wasDeaf)
        if ($now -ne $prev -or $acted -or $nowDeaf) {
            if ($now -eq 'unhealthy') {
                # The log line and the event each by itself: both are files on C:, and a C: with no room must not
                # stop the toast. The toast is not caught: one that fails and cannot even write that it did ends
                # the tick, the kind below is then not kept, and the alert is said again at the next tick.
                try { Write-Log "ALERT  $why" } catch { }
                try { Write-EventLogEntry -Level Warning -Message "DGO UNHEALTHY: $why" } catch { }
                Show-Toast -Title 'DGO is DOWN' -Body $why
            } elseif ($prev -eq 'unknown') {
                # A first look is not a recovery: nothing was reported down, so nothing is announced.
                Write-Log "FIRST CHECK  healthy - $count containers, $pipe"
            } else {
                Write-Log "RECOVERED  $count containers, $pipe"
                if ($kept) {
                    Write-EventLogEntry -Level Information -Message "DGO recovered: $count containers, $pipe"
                    Show-Toast -Title 'DGO recovered' -Body "$count containers, $pipe"
                }
            }
        }
        # Kept only once it was said: an alert that an error above cut short is said again at the next tick.
        try { Set-Content -LiteralPath $kindFile -Value $(if ($deaf) { 'deaf' } else { 'asked' }) -Encoding utf8 -ErrorAction Stop } catch { }
    } finally {
        if ($sessionExit -ne 0) { & $hostSide }     # last when no session got in: what there is to say is already written
        # the copy on C: takes the office's committed text (DGO-4072) - last, when a session got in: its reads of the
        # office's folder have no time of their own, and the state above is written by then
        if ($sessionExit -eq 0) { Sync-HostScripts }
    }
}

function Write-EventLogEntry {
    param([string]$Level, [string]$Message)
    try {
        if (-not [Diagnostics.EventLog]::SourceExists('PlatformOS')) {
            New-EventLog -LogName Application -Source 'PlatformOS' -ErrorAction Stop
        }
        Write-EventLog -LogName Application -Source 'PlatformOS' -EntryType $Level -EventId 9001 -Message $Message
    } catch {
        # Creating an event source needs elevation the first time. Non-fatal - the log file and the
        # toast still fire, so a failure here must not swallow the alert.
        Write-Log "  (event log unavailable: $_)"
    }
}

function Show-Toast {
    param([string]$Title, [string]$Body)
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $n = New-Object System.Windows.Forms.NotifyIcon
        $n.Icon = [System.Drawing.SystemIcons]::Warning
        $n.Visible = $true
        $n.ShowBalloonTip(20000, $Title, $Body, [System.Windows.Forms.ToolTipIcon]::Warning)
        Start-Sleep -Seconds 12
        $n.Dispose()
    } catch {
        Write-Log "  (toast unavailable: $_)"
    }
}

function Get-WslCut {
    # how many wsl.exe calls of this run its limit had to end so far (wsl-limit.ps1); 0 when there is no limit
    try { if ($script:WslLimit) { return [int]$script:WslLimit.Said.Ended } } catch { }
    return 0
}

function Invoke-Limited {
    # EVERY wsl.exe CALL OF A RUN HAS THE RUN'S TIME, NOT ITS OWN FOR EVER (DGO-3690; wsl-limit.ps1 says how). The
    # health check's first call is bounded by itself (DGO-3687); the ones after it, whose output is read, were not, and
    # neither were the shutdown's nor the keepalive's. $Seconds is under the task's own limit (Health 4 min, Shutdown
    # 1 min), so the run still writes its line before Task Scheduler ends it. $EndAt is the run's own end: a run held
    # by what is not a wsl.exe call (a read of the office's folder through \\wsl.localhost) is ended then, with its
    # line written - for the health check before the next tick starts. A copy of these scripts that has no
    # wsl-limit.ps1 beside it, or one that came out wrong (copied on a day C: is full), runs as it did before:
    # the limit is never a reason for a tick not to run.
    param([int]$Seconds, [int]$EndAt = 0, [string]$What, [scriptblock]$Run)
    $limit = $null
    try {
        $lib = Join-Path $PSScriptRoot 'wsl-limit.ps1'
        if (Test-Path -LiteralPath $lib) { . $lib; $limit = Start-WslLimit -Seconds $Seconds -EndAt $EndAt -LogFile $LogFile -What $What }
    } catch { $limit = $null }
    $script:WslLimit = $limit       # the run reads what the limit had to end (Get-WslCut); $null with no limit
    try { & $Run } finally { if ($limit) { Stop-WslLimit $limit } }
}

if     ($Install)     { Install-Task }
elseif ($Uninstall)   { Uninstall-Task }
elseif ($Status)      { Show-Status }
elseif ($Shutdown)    { Invoke-Limited -Seconds 50  -EndAt 58  -What 'shutdown'  -Run { Invoke-GracefulShutdown } }
elseif ($HealthCheck) { Invoke-Limited -Seconds 225 -EndAt 290 -What 'health'    -Run { Invoke-HealthCheck } }
elseif ($HostFacts)   { Write-HostFacts }
else                  { Invoke-Limited -Seconds 600 -EndAt 660 -What 'keepalive' -Run { Invoke-Keepalive } }   # a cold start is minutes
