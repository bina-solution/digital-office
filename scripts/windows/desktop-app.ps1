# NOTE: ASCII ONLY. Windows PowerShell 5.1 reads a BOM-less .ps1 as the system ANSI codepage.
# desktop-app.ps1 - THE DESKTOP APP, after `dgo.cmd run` (DGO-3546, the owner's msg 5267: the command line's run
# installs the app the official way and opens its window, and says whether a version is installed and what is newer).
#
#     desktop-app.ps1 -Dir <the office's folder> [-Repo <the same, as WSL sees it>] [-Distro Ubuntu] [-Status]
#
# -Dir is dgo.cmd's own folder (%~dp0); WSL names it for the distro (wslpath -a, as dgo.cmd does) unless -Repo does.
#
# One line first: what is installed (Settings -> Apps), what is out for this office. Then, for a person at this
# window: not installed or older -> the version's installer, downloaded and checked against the release's digest, run
# silently for this user (/S /currentuser: the same installer a person downloads, its Start-menu entry and its line
# in Settings -> Apps, no administrator) - and the window opened. -Status: the line alone.
#
# WHAT to install is decided once for every system, in the distro: scripts/desktop_app.py (plan, fetch). This file
# only reads what Windows has, runs the installer and opens the window; macOS and Linux are scripts/desktop-app.sh.
#
# WHO IS AT IT: a run nobody watches gets the line alone - the desktop app's own "Start" runs `dgo.cmd run` and reads
# its lines through a pipe, and a silent install there would close the very app that asked. A console whose input
# and output are not redirected is a person's.
# DGO_DESKTOP_APP=0 (Windows' environment here, the office's .env in desktop_app.py) says nothing and does nothing.
# Never fails the run: dgo.cmd calls this after the office is up, and every failure here is one line.
param(
    [string]$Dir = '',
    [string]$Repo = '',
    [string]$Distro = 'Ubuntu',
    [switch]$Status
)
$ErrorActionPreference = 'Stop'
$tag = if ($env:DGO_CLI_NAME) { "[$env:DGO_CLI_NAME]" } else { '[dgo]' }
function Say([string]$Text) { Write-Output ("$tag " + ($Text -replace [char]0x2014, '-')) }

# The app's line in Settings -> Apps (this user's, else the computer's): its version and the folder it is in.
function Get-Installed {
    $e = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
                          'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue |
        Where-Object { "$($_.DisplayName)" -like 'Digital Office*' } | Select-Object -First 1
    if (-not $e) { return $null }
    # electron-builder writes no InstallLocation here: the uninstaller's folder is the app's (desktop-app.yml)
    $dir = "$($e.InstallLocation)".Trim('"')
    if (-not $dir -and "$($e.UninstallString)" -match '^\s*"([^"]+)"') { $dir = Split-Path $Matches[1] }
    return [pscustomobject]@{ Version = "$($e.DisplayVersion)"; Exe = $(if ($dir) { Join-Path $dir 'Digital Office.exe' } else { '' }) }
}

# A program in the distro. 'Continue' here: under 'Stop', Windows PowerShell 5.1 turns a native program's first line
# on stderr into a terminating error, and the line that says why would be lost. Its output is UTF-8 and 5.1 reads it
# in the console's codepage: a profile named in Hebrew (C:\Users\<Hebrew>) came back from wslpath as other letters -
# so UTF-8 for the call, and the console's own encoding back after it (none to set when the output is a pipe).
function Invoke-Wsl([string[]]$Words) {
    $ErrorActionPreference = 'Continue'
    $was = $null
    try { $was = [Console]::OutputEncoding; [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
    try {
        $out = & wsl.exe -d $Distro -u root --exec @Words 2>&1
        $code = $LASTEXITCODE
    } finally {
        if ($was) { try { [Console]::OutputEncoding = $was } catch { } }
    }
    return [pscustomobject]@{ Code = $code; Lines = @($out | ForEach-Object { "$_" }) }
}

# scripts/desktop_app.py in the distro, by its own words; its last line is the JSON answer. Every value goes as
# --name=value, one word: 5.1 drops an empty argument to a native program, and `--installed ''` took the next word.
function Invoke-Decision([string[]]$Words) {
    $r = Invoke-Wsl (@('python3', "$Repo/scripts/desktop_app.py") + $Words)
    $out = $r.Lines
    $code = $r.Code
    $json = @($out | ForEach-Object { "$_" } | Where-Object { $_.StartsWith('{') }) | Select-Object -Last 1
    $said = @($out | ForEach-Object { "$_" } | Where-Object { -not $_.StartsWith('{') }) -join ' '
    return [pscustomobject]@{ Code = $code; Plan = $(if ($json) { $json | ConvertFrom-Json } else { $null }); Said = $said }
}

function Open-App($App) {
    if ($App -and $App.Exe -and (Test-Path -LiteralPath $App.Exe)) {
        Start-Process -FilePath $App.Exe     # a second start of the app brings its one window forward
        return $true
    }
    return $false
}

try {
    if ("$env:DGO_DESKTOP_APP" -eq '0') { exit 0 }   # the office's .env is read by desktop_app.py ("off")
    if (-not $Repo) {
        if (-not $Dir) { Say 'the desktop app: desktop-app.ps1 was given neither -Dir nor -Repo'; exit 0 }
        $w = Invoke-Wsl @('wslpath', '-a', [IO.Path]::GetFullPath($Dir))
        $Repo = "$($w.Lines | Select-Object -First 1)".Trim()
        if ($w.Code -ne 0 -or -not $Repo.StartsWith('/')) { Say "the desktop app: WSL could not name $Dir ($Repo)"; exit 0 }
    }

    $app = Get-Installed
    $have = if ($app) { $app.Version } else { '' }
    if ($have -notmatch '^[0-9A-Za-z.+~-]*$') { $have = '' }   # a version, or nothing: it is passed on as a word
    $d = Invoke-Decision @('plan', '--asset=win-x64.exe', "--installed=$have", "--repo=$Repo")
    if (-not $d.Plan) { Say "the desktop app: its plan could not be made (scripts/desktop_app.py: $($d.Said))"; exit 0 }
    $plan = $d.Plan
    if ($plan.action -eq 'off') { exit 0 }
    Say $plan.line
    if ($Status) { exit 0 }

    $attended = -not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected
    if (-not $attended) {
        if ($plan.action -in 'install', 'update') { Say '  nobody is at this window: the next dgo.cmd run from one installs it' }
        exit 0
    }
    if ($plan.action -notin 'install', 'update') {
        # none: what is installed is not the version for this office (0.3.12's is the white window) - not opened
        if ($plan.action -eq 'current') { [void](Open-App $app) }
        exit 0
    }

    $tmp = Join-Path $env:TEMP ('dgo-desktop-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    try {
        $setup = Join-Path $tmp 'dgo-desktop-win-x64.exe'
        $w = Invoke-Wsl @('wslpath', '-u', $setup)
        $target = $w.Lines | Select-Object -First 1
        if ($w.Code -ne 0 -or -not "$target".StartsWith('/')) { Say "  the desktop app: WSL could not name $setup ($target)"; exit 0 }
        Say "  downloading $($plan.offered) and checking its digest..."
        $f = Invoke-Decision @('fetch', '--asset=win-x64.exe', "--installed=$have", "--repo=$Repo", "--to=$target")
        if ($f.Code -ne 0 -or -not (Test-Path -LiteralPath $setup)) {
            Say "  the desktop app was not installed: $($f.Said)"
            exit 0
        }
        if ($app) { Say "  updating: the app closes, and opens again when its installer is done" }
        $p = Start-Process -FilePath $setup -ArgumentList '/S', '/currentuser' -Wait -PassThru
        $app = Get-Installed
        if ($app -and $app.Version -eq $plan.offered) {
            Say "  the desktop app $($app.Version): installed - in the Start menu and in Settings -> Apps; opening its window"
            if (-not (Open-App $app)) { Say "  its window could not be opened: $($app.Exe) is not there" }
        } else {
            $now = if ($app) { $app.Version } else { 'nothing' }
            Say "  the installer ended ($($p.ExitCode)), but Settings -> Apps lists $now, not $($plan.offered)"
        }
    } finally {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
} catch {
    Say "the desktop app: $($_.Exception.Message)"
}
exit 0
