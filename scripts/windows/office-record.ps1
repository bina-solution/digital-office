# NOTE: ASCII ONLY. Windows PowerShell 5.1 reads a BOM-less .ps1 as the system ANSI codepage.
# office-record.ps1 - WHERE THE OFFICE IS, said to the programs of this user that are not the office.
#
# The office on a Windows computer lives in a folder its owner chose (a clone on C:, or WSL's own disk after
# `dgo home move`), and nothing outside that folder knew where: the desktop app asked port 80 and, when the office
# was stopped, said "no office on this computer" - it could neither name it nor start it (v04b-003).
# So the office says it. dgo.cmd runs this at every `run`, and the record is one small file in the user's own
# profile - the same home the installer keeps its core in (%USERPROFILE%\.dgo):
#
#     %USERPROFILE%\.dgo\office.json   { "dir":  "<the folder dgo.cmd runs the office from>",
#                                        "from": "<the folder on C: that hands over to it, after a move>",
#                                        "at":   "<when this folder was recorded, UTC>" }
#
# The profile and not %LOCALAPPDATA%: a packaged program (MSIX) gets a private copy of AppData, so a record
# written or read from inside one would be a different file from the one every other program sees.
# Its reader is packaging/desktop/src/local.js recorded().
#
# It never fails the run: an office without its record still runs, and the app says so on its own screen.
# Rewritten only when the folder changed, so the file's time is the day the office was recorded somewhere new.
#
# -From is read from dgo.cmd's own variable (BBOX_MOVED_FROM, set by the old folder's dgo.cmd as it hands over) when
# it is not given: an empty "" on a command line is an argument to cmd.exe and no argument at all to PowerShell,
# which then refused the whole call ("Missing an argument for parameter 'From'") and wrote nothing.
#
# After a move it also carries the Windows Claude app's memory of the folder. The app keys each folder's memory by its
# path (%USERPROFILE%\.claude\projects\<the path, every character but a letter or a digit as ->), so a session in the
# new folder started with none of what the office learned in the old one (the HP, 2026-12-03: 92 memory files stayed
# under C--Users-user-Desktop-Desktop-MyDGO, DGO-2818). The new folder's key becomes a junction to the old one's -
# one memory under both names, as the move does for the in-office Claude - and only while the new key does not exist.
# -Projects names another projects folder (tests).
param(
    [Parameter(Mandatory = $true)][string]$Dir,
    [string]$From = '',
    [string]$Path = '',
    [string]$Projects = ''
)
$ErrorActionPreference = 'Stop'
function Get-ClaudeKey([string]$Folder) { return ($Folder -creplace '[^A-Za-z0-9]', '-') }   # exact, as the app's own
try {
    if (-not $From) { $From = "$env:BBOX_MOVED_FROM" }
    if (-not $Path) { $Path = Join-Path (Join-Path $env:USERPROFILE '.dgo') 'office.json' }
    $Dir = $Dir.Trim().TrimEnd('\')
    $From = $From.Trim().TrimEnd('\')
    if (-not $Dir) { exit 0 }
    if ($From -and $From -ne $Dir) {
        try {
            if (-not $Projects) { $Projects = Join-Path (Join-Path $env:USERPROFILE '.claude') 'projects' }
            $old = Join-Path $Projects (Get-ClaudeKey $From)
            $new = Join-Path $Projects (Get-ClaudeKey $Dir)
            if ((Test-Path -LiteralPath $old -PathType Container) -and -not (Test-Path -LiteralPath $new)) {
                New-Item -ItemType Junction -Path $new -Target $old | Out-Null
            }
        } catch { }   # the memory is a convenience: the record below is still written
    }
    if (Test-Path -LiteralPath $Path) {
        try {
            $was = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($was.dir -eq $Dir -and "$($was.from)" -eq $From) { exit 0 }
        } catch { }   # a torn or foreign file is replaced
    }
    $rec = [ordered]@{ dir = $Dir }
    if ($From) { $rec.from = $From }
    $rec.at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    $home_ = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $home_)) { New-Item -ItemType Directory -Force -Path $home_ | Out-Null }
    # written beside itself and moved into place: a reader never meets half a record. UTF-8 without a BOM - the
    # folder's name may be Hebrew, and the app reads the file as UTF-8.
    $tmp = "$Path.tmp-$PID"
    [System.IO.File]::WriteAllText($tmp, (($rec | ConvertTo-Json -Compress) + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tmp -Destination $Path -Force
} catch {
    exit 0
}
exit 0
