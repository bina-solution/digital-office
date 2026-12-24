<#
    platform-disk-facts.ps1 - the host's disk as only Windows sees it, for the office to read (DGO-1393).

    ASCII ONLY, DELIBERATELY - same reason as platform-keepalive.ps1: PowerShell 5.1 reads a file without a BOM as
    ANSI, and a non-ASCII character shifts bytes and breaks quote pairing.

    WHY THIS EXISTS
    ---------------
    On 2026-11-05 C: was at 100% (3.2 GB of 476 GB free) and every build of the office stopped, while the engine inside
    the VM read its ext4 as 865 GB free: the ext4 lives in the distro's .vhdx ON C:, and the VM can see neither that
    file nor anything else on the drive (DGO-625). What fills C: is only visible from here. So the health check
    (platform-keepalive.ps1 -HealthCheck, every 5 minutes) asks this file and appends its answer to
    <checkout>\data\power\host.json, beside the memory figures:
      c_free, c_total         C: in bytes
      vhdx_path, vhdx_size    the distro's virtual disk, from WSL's own record of it (HKCU\...\Lxss), and its length
      vhdx_sparse             whether it is a sparse file (it was on the HP: WSL 2.1's sparse VHD, and its ext4 is
                              mounted with discard - so what is deleted inside does come back to C:)
      vhdx_on_disk            what it really occupies on C: - for a sparse file far less than its length; measured
                              at most once an hour (it compiles a call into Windows), kept in disk-facts.cache;
                              a measure that failed is kept 15 minutes, then asked again
      on_disk_at              when vhdx_on_disk and the Recycle Bin were measured (the hour's, not the tick's)
      swap_vhdx_path,         WSL's swap file and its bytes (DGO-4072): 6.4 GB on the HP that nothing measured, in
      swap_vhdx               %TEMP%\<a folder per VM start>\swap.vhdx (or .wslconfig's swapFile). In use while WSL
                              runs. swap_vhdx_other: the bytes of older ones beside it, when any are left
      recycle_bin,            C:'s Recycle Bin for this user, bytes and items (SHQueryRecycleBin), hourly with the
      recycle_bin_items       vhdx's on-disk bytes
      survey_at               when disk-survey.json was last written (its time on disk)
      survey_state,           the survey's own state (disk-survey.state): running | done | failed | died | unreadable -
      survey_started_at,      died is a survey whose process is gone without an answer (the 12-10 request that never
      survey_error            came back, issues/a-c-drive-survey-the-office-asks-for-...); one still running after
                              -SurveyMaxHours is ended and failed; while the state cannot be read nothing is started,
                              and a state that could not be read for -SurveyMaxHours is written over as failed
    The gap inside the vhdx - what was deleted in the guest and never came back to C: - is vhdx_on_disk less what
    the guest holds; only the guest sees the second, so the office's reader computes it (platform-base/machine/
    windows_disk.py). A wsl.exe question here would hold the tick on a frozen VM (DGO-3690).

    THE SURVEY. Where the rest of C: goes needs a walk of the drive, which is minutes, not a tick: when the office
    asks for one (<checkout>\data\power\disk-survey.request exists), and once a night by itself (DGO-4072: between
    -NightFrom and -NightTo local time, when the last one started more than 20 hours ago), the tick starts this file
    with -Survey on its own, hidden and at idle priority (robocopy inherits it), never two at once; it writes
    data\power\disk-survey.json - every folder of C:\, of the profile, of AppData and of the Desktop two levels down,
    with its bytes, the page, hibernation and swap files, and the distro's vhdx and WSL's swap.vhdx as rows of their
    own (`file`, and `kind` vhdx or swap: their folder's bytes include them at their LENGTH, which for the sparse vhdx
    is not what it holds on C:) - and exits. `robocopy /L` only LISTS: nothing is copied, timestamped or deleted,
    and it reads the file system's records, not the files. Its state is in data\power\disk-survey.state from start to end.

    THE MEMORY SURVEY. With C: freed, the C: mount still failed git with "Input/output error" while Windows had 0.3-0.8
    GB of 16.8 GB free and the VM sat at its 10 GB cap (2026-11-05): ~6 GB were held outside the VM by processes no tick
    listed. On data\power\proc-survey.request the tick writes data\power\proc-survey.json at once (it is quick): the
    machine's memory and commit totals, the 40 largest processes and the 25 largest names summed (forty browser tabs
    are one name). Read-only, like everything here.

    OUTPUT (without -Survey): one line, ',"key":value' pairs, or nothing. Every part is optional: a part that fails is
    left out, never guessed, and nothing here writes, starts or stops anything but the survey it was asked for.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu', [switch]$Survey, [string]$Why = 'request',
      # the night's survey: local hours [NightFrom, NightTo), at most one start in SurveyEveryHours
      [int]$NightFrom = 1, [int]$NightTo = 5, [int]$SurveyEveryHours = 20,
      # a survey still running after this is stuck (the HP's took 24 to 58 minutes): ended, so the next one can start
      [int]$SurveyMaxHours = 8)

$ErrorActionPreference = 'Stop'
# the office's folder, which after `dgo home move` is NOT the folder these scripts stay in (office-repo.ps1, DGO-2019)
. (Join-Path $PSScriptRoot 'office-repo.ps1')
$Repo = Get-OfficeRepoFrom -ScriptPath $PSCommandPath
$Power = Join-Path $Repo 'data\power'
$StateFile = Join-Path $Power 'disk-survey.state'

function Get-UnixNow { return [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() }

function Write-JsonFile {
    # beside, then into place: a reader never reads half a file. The temporary name carries this process's id (the
    # tick and the survey both write the state), and a file that is there is REPLACED in one step: Windows
    # PowerShell's Move-Item -Force deletes it first, and a tick that read in between found no state at all.
    # Move-Item where Replace cannot: no file yet, or \\wsl.localhost - the HP's data\power since `dgo home move` -
    # which answers Replace "The request is not supported" (measured 2026-12-23, Windows PowerShell 5.1); there a
    # read at that moment finds no file, and the only write it can meet is the survey's last word.
    param([string]$Path, [string]$Text)
    $tmp = '{0}.{1}.tmp' -f $Path, $PID
    [System.IO.File]::WriteAllText($tmp, $Text, (New-Object System.Text.UTF8Encoding($false)))
    if ([System.IO.File]::Exists($Path)) {
        try { [System.IO.File]::Replace($tmp, $Path, [NullString]::Value); return } catch { }
    }
    # a file that cannot be written at all takes back its own temporary copy of a moment ago - else a state that
    # cannot be written leaves one beside it on every tick
    try { Move-Item -LiteralPath $tmp -Destination $Path -Force }
    catch { try { [System.IO.File]::Delete($tmp) } catch { }; throw }
}

function Get-SurveyState {
    # $null when there is none; state 'unreadable' when the file is there and cannot be read - nothing is started on
    # that guess, which could be a second survey beside a running one
    if (-not (Test-Path -LiteralPath $StateFile)) { return $null }
    try {
        $o = Get-Content -LiteralPath $StateFile -Raw -ErrorAction Stop | ConvertFrom-Json
        if ($o -and $o.state) { return $o }
        $why = 'it is empty'
    } catch { $why = [string]$_.Exception.Message }
    return [pscustomobject]@{ state = 'unreadable'; error = ('the state file cannot be read: ' + $why) }
}

function Set-SurveyState {
    param($Doc)
    try { Write-JsonFile -Path $StateFile -Text (ConvertTo-Json -Compress -InputObject ([pscustomobject]$Doc)) } catch { }
}

function Get-DistroVhd {
    # the distro's virtual disk, from WSL's own record of it (HKCU\...\Lxss); $null when there is none
    foreach ($k in @(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction SilentlyContinue)) {
        $p = Get-ItemProperty -LiteralPath $k.PSPath -ErrorAction SilentlyContinue
        if ($p -and $p.DistributionName -eq $Distro -and $p.BasePath) {
            $base = ([string]$p.BasePath) -replace '^\\\\\?\\', ''
            $name = if ($p.VhdFileName) { [string]$p.VhdFileName } else { 'ext4.vhdx' }
            $vhd = Join-Path $base $name
            if (Test-Path -LiteralPath $vhd) { return [string]$vhd }
            return $null
        }
    }
    return $null
}

function Find-SwapVhdx {
    # WSL's swap files, the newest first: .wslconfig's swapFile= when it names one, else WSL 2's own place - a new
    # folder of %TEMP% per VM start (measured on the HP 2026-12-23: Temp\0D3C7DBE-...\swap.vhdx, 6.4 GB), or Temp
    # itself. .NET's own enumeration: a few hundred folders are milliseconds, so this is asked on every tick.
    $paths = New-Object System.Collections.ArrayList
    try {
        $cfg = Join-Path $env:USERPROFILE '.wslconfig'
        if (Test-Path -LiteralPath $cfg) {
            foreach ($l in @(Get-Content -LiteralPath $cfg -ErrorAction SilentlyContinue)) {
                if ($l -match '^\s*swapFile\s*=\s*(.+?)\s*$') { [void]$paths.Add(($Matches[1] -replace '\\\\', '\')) }
            }
        }
    } catch { }
    try {
        $t = Join-Path $env:LOCALAPPDATA 'Temp'
        [void]$paths.Add((Join-Path $t 'swap.vhdx'))
        foreach ($d in [System.IO.Directory]::EnumerateDirectories($t)) { [void]$paths.Add((Join-Path $d 'swap.vhdx')) }
    } catch { }
    # one file once: a set without case (Windows' paths have none), on the file's own full name - .wslconfig may
    # name the same file with other slashes. Select-Object -Unique is quadratic and minds case.
    $found = New-Object System.Collections.ArrayList
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($p in $paths) {
        try {
            if ([System.IO.File]::Exists($p)) {
                $i = Get-Item -LiteralPath $p -Force
                if ($seen.Add([string]$i.FullName)) { [void]$found.Add($i) }
            }
        } catch { }
    }
    return @($found | Sort-Object -Property LastWriteTimeUtc -Descending)
}

function Get-TreeBytes {
    # the bytes of a folder's files: robocopy /L counts them natively (fast), /XJ keeps it out of junction loops; -1
    # when it cannot be read
    param([string]$Path)
    try {
        $o = & robocopy.exe $Path 'NULL' /L /E /XJ /R:0 /W:0 /NFL /NDL /NJH /BYTES /NP 2>$null
        foreach ($l in @($o)) { if ($l -match '^\s*Bytes\s*:\s*(\d+)') { return [int64]$Matches[1] } }
    } catch { }
    return [int64]-1
}

function Invoke-Survey {
    try { (Get-Process -Id $PID).PriorityClass = 'Idle' } catch { }
    $started = Get-UnixNow
    Set-SurveyState @{ state = 'running'; pid = $PID; started_at = $started; why = $Why }
    try {
        $secs = Invoke-SurveyWalk
        Set-SurveyState @{ state = 'done'; pid = $PID; started_at = $started; finished_at = (Get-UnixNow); seconds = $secs; why = $Why }
    } catch {
        Set-SurveyState @{ state = 'failed'; pid = $PID; started_at = $started; finished_at = (Get-UnixNow); why = $Why
                           error = ([string]$_.Exception.Message) }
    }
}

function Invoke-SurveyWalk {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $rows = New-Object System.Collections.ArrayList
    $dirs = New-Object System.Collections.ArrayList
    foreach ($base in @('C:\', $env:USERPROFILE, $env:LOCALAPPDATA, $env:APPDATA, (Join-Path $env:USERPROFILE 'Desktop'))) {
        foreach ($d in @(Get-ChildItem -LiteralPath $base -Force -Directory -ErrorAction SilentlyContinue)) {
            if (-not ($d.Attributes -band [IO.FileAttributes]::ReparsePoint)) { [void]$dirs.Add($d.FullName) }
            if ($base -eq (Join-Path $env:USERPROFILE 'Desktop')) {
                foreach ($e in @(Get-ChildItem -LiteralPath $d.FullName -Force -Directory -ErrorAction SilentlyContinue)) {
                    if (-not ($e.Attributes -band [IO.FileAttributes]::ReparsePoint)) { [void]$dirs.Add($e.FullName) }
                }
            }
        }
    }
    foreach ($p in ($dirs | Select-Object -Unique)) {
        [void]$rows.Add([pscustomobject]@{ path = $p; bytes = (Get-TreeBytes $p) })
    }
    # every file at the drive's root - the page, hibernation and swap files among them - from the folder's LISTING: a
    # file Windows holds open cannot be asked for its length one by one (Get-Item), which is why the survey of
    # 2026-12-13 has no pagefile.sys and no hiberfil.sys row (DGO-4072)
    foreach ($f in @(Get-ChildItem -LiteralPath 'C:\' -Force -File -ErrorAction SilentlyContinue)) {
        [void]$rows.Add([pscustomobject]@{ path = [string]$f.FullName; bytes = [int64]$f.Length; file = $true })
    }
    try {
        $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        [void]$rows.Add([pscustomobject]@{ path = ('C:\$Recycle.Bin\' + $sid); bytes = (Get-TreeBytes ('C:\$Recycle.Bin\' + $sid)) })
    } catch { }
    # the distro's disk and WSL's swap as rows of their own, at the LENGTH their folder's bytes counted them (DGO-4072):
    # the reader takes them out of that folder and puts in what they hold on C: now - known by their `kind`, not by a
    # path the tick may not have
    $files = @()
    try { $v = Get-DistroVhd; if ($v) { $files += [pscustomobject]@{ f = (Get-Item -LiteralPath $v -Force); kind = 'vhdx' } } } catch { }
    try { foreach ($s in @(Find-SwapVhdx)) { $files += [pscustomobject]@{ f = $s; kind = 'swap' } } } catch { }
    foreach ($x in $files) {
        # C:'s own only: a swapFile= or a distro on another drive is not what fills C:
        if (-not ([string]$x.f.FullName).StartsWith('C:\', [StringComparison]::OrdinalIgnoreCase)) { continue }
        [void]$rows.Add([pscustomobject]@{ path = [string]$x.f.FullName; bytes = [int64]$x.f.Length; file = $true; kind = $x.kind })
    }
    $doc = [pscustomobject]@{ updated_at = (Get-UnixNow); seconds = [int]$sw.Elapsed.TotalSeconds
                              items = @($rows | Sort-Object -Property bytes -Descending) }
    Write-JsonFile -Path (Join-Path $Power 'disk-survey.json') -Text (ConvertTo-Json -Depth 4 -InputObject $doc)
    return [int]$sw.Elapsed.TotalSeconds
}

function Invoke-ProcSurvey {
    $os = Get-CimInstance Win32_OperatingSystem
    $ps = @(Get-Process -ErrorAction SilentlyContinue)
    $top = @($ps | Sort-Object -Property WorkingSet64 -Descending | Select-Object -First 40 |
             ForEach-Object { [pscustomobject]@{ name = $_.ProcessName; id = $_.Id; ws = [int64]$_.WorkingSet64; private = [int64]$_.PrivateMemorySize64 } })
    $names = @($ps | Group-Object -Property ProcessName | ForEach-Object {
                 [pscustomobject]@{ name = $_.Name; count = $_.Count
                                    ws = [int64](($_.Group | Measure-Object -Property WorkingSet64 -Sum).Sum)
                                    private = [int64](($_.Group | Measure-Object -Property PrivateMemorySize64 -Sum).Sum) } } |
               Sort-Object -Property ws -Descending | Select-Object -First 25)
    $doc = [pscustomobject]@{ updated_at = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
                              mem_total = [int64]$os.TotalVisibleMemorySize * 1024; mem_free = [int64]$os.FreePhysicalMemory * 1024
                              commit_limit = [int64]$os.TotalVirtualMemorySize * 1024; commit_free = [int64]$os.FreeVirtualMemory * 1024
                              processes = $ps.Count; top = $top; by_name = $names }
    $tmp = Join-Path $Power 'proc-survey.json.tmp'
    [System.IO.File]::WriteAllText($tmp, (ConvertTo-Json -Depth 4 -InputObject $doc), (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tmp -Destination (Join-Path $Power 'proc-survey.json') -Force
}

if ($Survey) { Invoke-Survey; return }

# where Windows' memory went, when the office asks: quick, so it runs here, the request taken away first
try {
    $preq = Join-Path $Power 'proc-survey.request'
    if (Test-Path -LiteralPath $preq) { Remove-Item -LiteralPath $preq -Force; Invoke-ProcSurvey }
} catch { }

function Test-SurveyAlive {
    # the process a 'running' state names is still that survey: a powershell that started no later than the state says
    param($State)
    try {
        $p = Get-Process -Id ([int]$State.pid) -ErrorAction Stop
        if ($p.ProcessName -ne 'powershell') { return $false }
        $t = ([DateTimeOffset]$p.StartTime.ToUniversalTime()).ToUnixTimeSeconds()
        return ($t -le ([int64]$State.started_at + 120))
    } catch { return $false }
}

function Start-Survey {
    # on its own, hidden, at idle priority (robocopy, its child, inherits the class); the state written by the starter
    # too, so a survey that dies before its first line is still seen
    param([string]$Reason)
    try {
        # the path quoted: PowerShell 5.1 joins these with spaces and quotes nothing
        $p = Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -PassThru -ArgumentList @(
            '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'),
            '-Survey', '-Distro', $Distro, '-Why', $Reason)
        try { $p.PriorityClass = 'Idle' } catch { }
        Set-SurveyState @{ state = 'running'; pid = $p.Id; started_at = (Get-UnixNow); why = $Reason }
    } catch {
        Set-SurveyState @{ state = 'failed'; started_at = (Get-UnixNow); finished_at = (Get-UnixNow); why = $Reason
                           error = ('not started: ' + [string]$_.Exception.Message) }
    }
}

# THE SURVEY: its state, and a start when the office asked for one or the night has none yet (DGO-4072)
$st = $null
try {
    $st = Get-SurveyState
    $alive = $false
    $sf = Join-Path $Power 'disk-survey.json'
    if ($st -and $st.state -eq 'running') {
        $alive = Test-SurveyAlive $st
        if ($alive -and ((Get-UnixNow) - [int64]$st.started_at) -gt ($SurveyMaxHours * 3600)) {
            # A SURVEY THAT NEVER ENDS HOLDS EVERY LATER ONE (a walk stuck on a folder): ended - the process is the
            # survey's own, Test-SurveyAlive said so. Its robocopy children are listed first, the survey stopped, then
            # they are (stopped first, the survey could start one more), and it is failed only once it is gone: a
            # survey still alive stays 'running', and the next tick ends it again
            $kids = @()
            try { $kids = @(Get-CimInstance Win32_Process -Filter ('ParentProcessId=' + [int]$st.pid) -ErrorAction SilentlyContinue |
                            Where-Object { $_.Name -eq 'robocopy.exe' }) } catch { }
            try { Stop-Process -Id ([int]$st.pid) -Force -ErrorAction Stop } catch { }
            foreach ($c in $kids) { try { Stop-Process -Id ([int]$c.ProcessId) -Force -ErrorAction SilentlyContinue } catch { } }
            try { Wait-Process -Id ([int]$st.pid) -Timeout 5 -ErrorAction SilentlyContinue } catch { }
            if (-not (Test-SurveyAlive $st)) {
                Set-SurveyState @{ state = 'failed'; pid = $st.pid; started_at = $st.started_at; finished_at = (Get-UnixNow)
                                   why = $st.why; error = ('ended: still running after {0} h, with no answer' -f $SurveyMaxHours) }
                $alive = $false
                $st = Get-SurveyState
            }
        } elseif (-not $alive) {
            # read again first: a survey that wrote 'done' and exited between the two reads is not a death
            $again = Get-SurveyState
            if ($again -and $again.state -eq 'running' -and [string]$again.pid -eq [string]$st.pid) {
                # its answer written since it started, and only its last word lost: it finished
                $wrote = [int64]0
                try { if (Test-Path -LiteralPath $sf) { $wrote = ([DateTimeOffset](Get-Item -LiteralPath $sf).LastWriteTimeUtc).ToUnixTimeSeconds() } } catch { }
                if ($wrote -ge [int64]$st.started_at -and $wrote -gt 0) {
                    Set-SurveyState @{ state = 'done'; pid = $st.pid; started_at = $st.started_at; finished_at = $wrote; why = $st.why }
                } else {
                    Set-SurveyState @{ state = 'died'; pid = $st.pid; started_at = $st.started_at; finished_at = (Get-UnixNow)
                                       why = $st.why; error = 'the survey process ended without writing an answer' }
                }
            }
            $st = Get-SurveyState
        }
    }
    # a state that is there and cannot be read may be a running survey's: nothing is started on a guess, and a
    # request waits for a tick that can read it. No survey runs past -SurveyMaxHours, so a state not written for
    # longer is no running survey's (a write torn when the machine went down) and is written over - else it would
    # blind every later night
    if ($st -and $st.state -eq 'unreadable') {
        $age = $null
        try { $age = (Get-UnixNow) - ([DateTimeOffset](Get-Item -LiteralPath $StateFile).LastWriteTimeUtc).ToUnixTimeSeconds() } catch { }
        if ($null -ne $age -and $age -gt ($SurveyMaxHours * 3600)) {
            Set-SurveyState @{ state = 'failed'; finished_at = (Get-UnixNow)
                               error = ('{0}, for {1} h: written over' -f $st.error, [int]($age / 3600)) }
            $st = Get-SurveyState
        }
    }
    $blind = [bool]($st -and $st.state -eq 'unreadable')
    $reason = $null
    $req = Join-Path $Power 'disk-survey.request'
    if ($blind) { }
    elseif (Test-Path -LiteralPath $req) {
        # taken away first so no tick starts two; one already running answers it
        Remove-Item -LiteralPath $req -Force
        $reason = 'request'
    } else {
        $h = (Get-Date).Hour
        if ($h -ge $NightFrom -and $h -lt $NightTo) {
            $last = [int64]0
            if ($st -and $st.started_at) { $last = [int64]$st.started_at }
            else {
                if (Test-Path -LiteralPath $sf) { $last = ([DateTimeOffset](Get-Item -LiteralPath $sf).LastWriteTimeUtc).ToUnixTimeSeconds() }
            }
            if (((Get-UnixNow) - $last) -gt ($SurveyEveryHours * 3600)) { $reason = 'night' }
        }
    }
    if ($reason -and -not $alive) { Start-Survey -Reason $reason; $st = Get-SurveyState }
} catch { }

$out = ''
try {
    $c = Get-PSDrive -Name C
    $out += ',"c_free":' + [int64]$c.Free + ',"c_total":' + ([int64]$c.Free + [int64]$c.Used)
} catch { }
$vhd = $null
try {
    $vhd = Get-DistroVhd
    if ($vhd) {
        $f = Get-Item -LiteralPath $vhd
        $sparse = if ($f.Attributes -band [IO.FileAttributes]::SparseFile) { 'true' } else { 'false' }
        $out += ',"vhdx_path":' + (ConvertTo-Json -Compress -InputObject ([string]$vhd)) +
                ',"vhdx_size":' + [int64]$f.Length + ',"vhdx_sparse":' + $sparse
    }
} catch { }
# THE HOURLY PART. A sparse file's length is not what it holds on C: (measured 2026-11-05: 207 GB long, sparse): the
# clusters it really occupies are what GetCompressedFileSize answers, for sparse and compressed files. The Recycle Bin's
# bytes are SHQueryRecycleBin's. Asking either compiles a call into Windows, so they are asked at most once an hour and
# the answers kept in disk-facts.cache (a cache of an earlier shape, without the bin, is measured again).
try {
    $cache = Join-Path $Power 'disk-facts.cache'
    $k0 = $null
    try { $k0 = Get-Content -LiteralPath $cache -Raw -ErrorAction Stop | ConvertFrom-Json } catch { }
    # kept an hour when both answered, 15 minutes when one failed: asked again soon, but not compiled on every tick
    $whole = [bool]($k0 -and ($null -ne $k0.on_disk -or -not $vhd) -and $null -ne $k0.rb)
    $ttl = $(if ($whole) { 3600 } else { 900 })
    $fresh = ($k0 -and ((Get-UnixNow) - [int64]$k0.at) -lt $ttl -and [string]$k0.path -eq [string]$vhd -and
              ($k0.PSObject.Properties.Name -contains 'rb'))
    if (-not $fresh) {
        $onDisk = $null; $rb = $null; $rbN = $null
        # its own try: a compile that fails (C: full - csc writes to %TEMP%) still writes the cache below, so it is
        # tried again in 15 minutes, not on every tick
        if (-not ('DgoDiskFacts.NativeV2' -as [type])) { try {
            Add-Type -Namespace DgoDiskFacts -Name NativeV2 -MemberDefinition @'
[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
public static extern uint GetCompressedFileSizeW(string lpFileName, out uint lpFileSizeHigh);
[StructLayout(LayoutKind.Sequential)]
public struct RBINFO { public int cbSize; public long i64Size; public long i64NumItems; }
[DllImport("shell32.dll", CharSet = CharSet.Unicode)]
public static extern int SHQueryRecycleBinW(string pszRootPath, ref RBINFO pSHQueryRBInfo);
'@
        } catch { } }
        if ($vhd) {
            try {
                $hi = [uint32]0
                $lo = [DgoDiskFacts.NativeV2]::GetCompressedFileSizeW([string]$vhd, [ref]$hi)
                if ($lo -ne [uint32]::MaxValue -or [Runtime.InteropServices.Marshal]::GetLastWin32Error() -eq 0) {
                    $onDisk = ([int64]$hi * 4294967296) + [int64]$lo
                }
            } catch { }
        }
        try {
            $i = New-Object DgoDiskFacts.NativeV2+RBINFO
            $i.cbSize = [Runtime.InteropServices.Marshal]::SizeOf($i)
            if ([DgoDiskFacts.NativeV2]::SHQueryRecycleBinW('C:\', [ref]$i) -eq 0) { $rb = [int64]$i.i64Size; $rbN = [int64]$i.i64NumItems }
        } catch { }
        $k0 = [pscustomobject]@{ at = (Get-UnixNow); path = $(if ($vhd) { [string]$vhd } else { '' }); on_disk = $onDisk; rb = $rb; rb_n = $rbN }
        try { [System.IO.File]::WriteAllText($cache, (ConvertTo-Json -Compress -InputObject $k0), (New-Object System.Text.UTF8Encoding($false))) } catch { }
    }
    if ($vhd -and $null -ne $k0.on_disk) { $out += ',"vhdx_on_disk":' + [int64]$k0.on_disk }
    if ($null -ne $k0.rb) { $out += ',"recycle_bin":' + [int64]$k0.rb + ',"recycle_bin_items":' + [int64]$k0.rb_n }
    if (($vhd -and $null -ne $k0.on_disk) -or $null -ne $k0.rb) { $out += ',"on_disk_at":' + [int64]$k0.at }
} catch { }
# WSL's swap file, on every tick (it comes and goes with the VM)
try {
    # C:'s own only, as the survey's rows: a swapFile= on another drive does not fill C:
    $sw = @(Find-SwapVhdx | Where-Object { ([string]$_.FullName).StartsWith('C:\', [StringComparison]::OrdinalIgnoreCase) })
    if ($sw.Count -gt 0) {
        $out += ',"swap_vhdx_path":' + (ConvertTo-Json -Compress -InputObject ([string]$sw[0].FullName)) + ',"swap_vhdx":' + [int64]$sw[0].Length
        if ($sw.Count -gt 1) { $out += ',"swap_vhdx_other":' + [int64](($sw | Select-Object -Skip 1 | Measure-Object -Property Length -Sum).Sum) }
    }
} catch { }
# the survey: when its answer was written, and its state
try {
    $sf = Join-Path $Power 'disk-survey.json'
    if (Test-Path -LiteralPath $sf) { $out += ',"survey_at":' + ([DateTimeOffset](Get-Item -LiteralPath $sf).LastWriteTimeUtc).ToUnixTimeSeconds() }
    if ($st -and $st.state) {
        $out += ',"survey_state":' + (ConvertTo-Json -Compress -InputObject ([string]$st.state))
        if ($st.started_at) { $out += ',"survey_started_at":' + [int64]$st.started_at }
        if ($st.error) { $out += ',"survey_error":' + (ConvertTo-Json -Compress -InputObject ([string]$st.error)) }
    }
} catch { }
$out
