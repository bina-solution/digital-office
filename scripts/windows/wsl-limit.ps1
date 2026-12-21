# wsl-limit.ps1 - no run of the watchdog outlives its time, whatever it waits on (DGO-3690).
#
# Measured on the HP, 2026-12-18: the WSL VM lost its disk at 10:39Z and every `& wsl.exe ...` of the health check
# waited on it for ever. DGO-3687 gave the tick's first call a time of its own (Invoke-WslBounded) and a restart of
# such a VM. The calls after it - the ones whose output is read: docker ps, psql, journalctl, the guest guard, the
# CHECKPOINT at shutdown, fstrim - still had no limit. A VM that freezes in the middle of a tick held that PowerShell
# until somebody shut the VM down, and a trim that hangs stops every later trim (never two at once).
#
# One limit for all of them, with no call rewritten (their quoting is PowerShell 5.1's own, and it works): a second
# runspace IN this process waits for the run's time ($Seconds), and from then on ends every wsl.exe this process
# started and has not had back. taskkill /T, because wsl.exe starts a second wsl.exe and that one is what waits on
# the VM. The call that was waiting returns with a non-zero exit code, and the script goes on to the line that says
# what failed. Nothing is ended before the time. After it the time is spent: a new call is ended within $Every
# seconds, so the calls still to come cost seconds, not the run.
#
# What it ended is counted (.Said.Ended), so the caller can say "the VM stopped answering" and not read an ended
# call's empty output as a number - "0 containers" was said for 53 hours of a running office (DGO-2188). A call that
# has a time of its own says so by its process id (.Said["own<pid>"], Invoke-WslBounded) and is left to it.
#
# And the run itself has an end ($EndAt): a run can be held by what is not a wsl.exe call at all - on an office that
# lives in the guest, every read of its folder is a read through \\wsl.localhost, a question to the VM with no time of
# its own. Such a run is ended, with its line written first; 35 of them sat until 13:29Z that day.
#
# Dot-sourced by platform-keepalive.ps1 and platform-disk-trim.ps1 when it is beside them. ASCII only.

function Start-WslLimit {
    param([int]$Seconds, [int]$EndAt = 0, [string]$LogFile = '', [string]$What = '', [int]$Every = 1)
    try {
        $said = [hashtable]::Synchronized(@{ Ended = 0 })
        $began = (Get-Process -Id $PID).StartTime
        $ps = [powershell]::Create()
        [void]$ps.AddScript({
            param($Parent, $Began, $Seconds, $EndAt, $LogFile, $What, $Every, $Said)
            function Say([string]$Text) {
                if (-not $LogFile) { return }
                $line = '{0}  LIMIT {1}: {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $What, $Text
                try { Add-Content -LiteralPath $LogFile -Value $line -Encoding utf8 -ErrorAction Stop } catch { }
            }
            function Mine {
                # this process's own wsl.exe calls: its children, started after it was (Windows uses a process id again,
                # and an orphan of an earlier holder of this id is nobody's to end)
                @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$Parent AND Name='wsl.exe'" -ErrorAction SilentlyContinue |
                  Where-Object { -not $_.CreationDate -or $_.CreationDate -ge $Began })
            }
            $clock = [Diagnostics.Stopwatch]::StartNew()
            Start-Sleep -Seconds $Seconds
            $seen = @{}; $sweeps = 0
            while ($true) {
                # each call once: one that taskkill could not end is not found, counted and written again every second
                $late = @(Mine | Where-Object {
                    -not $Said.ContainsKey("own$($_.ProcessId)") -and -not $seen.ContainsKey("$($_.ProcessId)@$($_.CreationDate)") })
                if ($late.Count -gt 0) {
                    # counted and written BEFORE the call is ended: the run goes on the moment its call returns,
                    # and it must already read the count; a run that then ends at once must not take the line with it
                    foreach ($w in $late) { $seen["$($w.ProcessId)@$($w.CreationDate)"] = $true }
                    $Said.Ended = [int]$Said.Ended + $late.Count
                    Say ('{0} wsl.exe call(s) had no answer {1} s into the run and are ended' -f $late.Count, $Seconds)
                }
                foreach ($w in $late) { & taskkill.exe /PID $w.ProcessId /T /F 2>&1 | Out-Null }
                if ($EndAt -gt 0 -and $clock.Elapsed.TotalSeconds -ge $EndAt) {
                    Say "the run itself had no end $EndAt s in and is ended: what holds it is not a wsl.exe call that could be ended"
                    foreach ($w in (Mine)) { & taskkill.exe /PID $w.ProcessId /T /F 2>&1 | Out-Null }
                    Stop-Process -Id $Parent -Force       # this process alone: what it started apart (a trim) is not its tree to end
                }
                $sweeps++
                Start-Sleep -Seconds $(if ($sweeps -le 30) { $Every } else { 5 })      # a held run is not asked about every second for ever
            }
        }.ToString()).AddArgument($PID).AddArgument($began).AddArgument($Seconds).AddArgument($EndAt).AddArgument($LogFile).AddArgument($What).AddArgument($Every).AddArgument($said)
        return @{ Shell = $ps; Handle = $ps.BeginInvoke(); Said = $said }
    } catch { return $null }       # no limit is how it was before: never a reason not to run
}

function Stop-WslLimit {
    param($Limit)
    try { if ($Limit) { $Limit.Shell.Stop(); $Limit.Shell.Dispose() } } catch { }
}
