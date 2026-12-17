@echo off
REM dgo.cmd - the Windows entry point. Clone anywhere on C:, open CMD, cd here, run: dgo run
REM (The alias beside it, the command's name before 0.4, runs this file.)
REM DGO-CMD-COMMAND: the alias runs this file only when it finds this line - 0.4's one-line entry had none.
REM
REM dgo itself is a bash script and the stack's engine is Docker CE inside the WSL distro
REM `Ubuntu`, so this hands the command to that distro against THIS directory. There is no second
REM checkout and no second engine: the repo you cloned is the repo that runs.
REM
REM Docker Desktop is never used. dgo pins itself to the project engine's own socket
REM (/run/dgo-docker.sock), so Docker Desktop may be installed, running, or absent - it makes no
REM difference. See context/dgo/running-on-wsl.md.
setlocal enabledelayedexpansion

REM The name it speaks as (DGO-2484, dgo-cli.yaml cli-102): dgo, or the alias's when the alias started it; any other
REM value is dgo. The distro is handed the command by that same name (./dgo, or the alias there, which speaks as
REM itself), so the alias runs in the distro exactly what it ran before 0.4 and no variable has to cross into WSL.
REM cli-104 kept the bytes to the hand-off.
if not "%DGO_CLI_NAME%"=="bbox" set "DGO_CLI_NAME=dgo"

REM %~dp0 always ends in a backslash. Passing "C:\path\" to wsl.exe makes the final \" read as an
REM ESCAPED QUOTE, which swallows the closing quote, shifts every following argument, and surfaces
REM as `/bin/bash: -c: unexpected EOF while looking for matching '` from the second call - a quoting
REM error that says nothing about the real cause. Strip the trailing backslash first.
set "BBOX_DIR=%~dp0"
if "%BBOX_DIR:~-1%"=="\" set "BBOX_DIR=%BBOX_DIR:~0,-1%"

REM ---------------------------------------------------------------------------------------------
REM `dgo dialable` - whether another office can DIAL this one is a fact of the MACHINE: WSL's
REM networking mode, which is one line in %UserProfile%\.wslconfig and a restart of WSL. Neither can
REM be reached from inside the distro, so this verb is answered here and never handed over - not even
REM by a moved folder below: its -Undo is the repair for a WSL that will not start, which is exactly
REM when the new folder (on WSL's own disk) cannot be reached. It changes nothing without a typed YES
REM (scripts\windows\wsl-mirrored.ps1 says why it is not part of `dgo run`): -Check reports only.
if /i "%~1"=="dialable" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%BBOX_DIR%\scripts\windows\wsl-mirrored.ps1" %2 %3 %4
  exit /b !errorlevel!
)

REM ---------------------------------------------------------------------------------------------
REM This folder may be the OLD copy of an office that moved to WSL's own disk (`dgo home move`, DGO-2019): its
REM MOVED-TO.txt names the new folder on its second line (in ASCII: the move names it so), and every command runs
REM there. Read here, near the top, and never by rewriting this file - cmd.exe reads a batch file as it runs it, so
REM a file replaced under it ends nowhere. A new folder that cannot be reached (WSL down) is said, never guessed.
if exist "%BBOX_DIR%\MOVED-TO.txt" (
  set "BBOX_MOVED_TO="
  for /f "usebackq skip=1 delims=" %%t in ("%BBOX_DIR%\MOVED-TO.txt") do if not defined BBOX_MOVED_TO set "BBOX_MOVED_TO=%%t"
  if not defined BBOX_MOVED_TO (
    echo [%DGO_CLI_NAME%] this folder was moved, and MOVED-TO.txt does not say where. Open it to read the new folder.
    exit /b 1
  )
  REM the new folder's own entry by the name this one was called: dgo.cmd there, or the alias's - the one every version has
  set "BBOX_MOVED_CMD=!BBOX_MOVED_TO!\%DGO_CLI_NAME%.cmd"
  if not exist "!BBOX_MOVED_CMD!" set "BBOX_MOVED_CMD=!BBOX_MOVED_TO!\bbox.cmd"
  if not exist "!BBOX_MOVED_CMD!" (
    echo [%DGO_CLI_NAME%] the office moved to !BBOX_MOVED_TO!, which cannot be reached now - is WSL running? Try: wsl.exe -d Ubuntu -e true
    exit /b 1
  )
  set "BBOX_MOVED_FROM=%BBOX_DIR%"
  call "!BBOX_MOVED_CMD!" %*
  exit /b !errorlevel!
)

for /f "usebackq delims=" %%p in (`wsl.exe -d Ubuntu -e wslpath -a "!BBOX_DIR!"`) do set "BBOX_REPO=%%p"
if not defined BBOX_REPO goto :no_wsl
if "%BBOX_REPO%"=="" goto :no_wsl

REM ---------------------------------------------------------------------------------------------
REM Keep the stack alive across reboots. WSL2 is ON-DEMAND: nothing starts it at boot, and it tears
REM the distro down once the last client detaches. So a machine that has run `dgo run` will still
REM lose the whole stack on the next restart, sleep or update reboot - measured 2026-08-12, when a
REM Windows Update reboot at 06:38 left this host down for 4h37m with Windows up the entire time.
REM
REM Docker restart policies do NOT cover this: they only apply once dockerd is running, and dockerd
REM cannot run if the distro is not up. The missing link is above Docker, on the Windows side.
REM
REM Installing here (not in ./dgo) is deliberate: it is a Windows Task Scheduler task, so it cannot
REM be created from inside the distro. Idempotent, quiet, and never fails the run - if it cannot
REM register, `dgo run` still proceeds and the operator simply does not get reboot survival.
REM Runs BEFORE the handoff so the anchor also holds the distro open during a long first build.
REM An office that MOVED onto WSL's own disk (DGO-2019) installs it from the OLD folder, on C: - the old folder's entry
REM says which (BBOX_MOVED_FROM) when it hands over: a monitor read from the disk it watches would be silent exactly
REM when WSL will not start. That copy follows MOVED-TO.txt to the office.
set "BBOX_KEEPALIVE_DIR=%BBOX_DIR%"
if defined BBOX_MOVED_FROM set "BBOX_KEEPALIVE_DIR=%BBOX_MOVED_FROM%"
if /i "%~1"=="run" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%BBOX_KEEPALIVE_DIR%\scripts\windows\platform-keepalive.ps1" -Install >nul 2>&1
  if errorlevel 1 echo [%DGO_CLI_NAME%] note: reboot-survival keepalive could not be registered; the stack will still run, but will not come back on its own after a restart.
  REM The Windows firewall is converged onto what .env DECLARES (the one UDP port a listening office
  REM publishes for its tunnel - DGO_WG_PUBLISH_BIND/PORT). Here and not in ./dgo for the same reason
  REM as the keepalive: it is a Windows object, unreachable from inside the distro. Costs nothing when
  REM the state already matches; asks for administrator consent ONCE when a rule must change; never
  REM fails the run - an office with a closed door is still an office, and the note says which link waits.
  powershell -NoProfile -ExecutionPolicy Bypass -File "%BBOX_DIR%\scripts\windows\firewall-converge.ps1"
)

wsl.exe -d Ubuntu -u root -- bash -lc "cd '%BBOX_REPO%' && ./%DGO_CLI_NAME% %*"
set "DGO_RC=%errorlevel%"
REM AGAIN, after the run: a fresh office DECLARES its tunnel address during its first run (the
REM app's own prepare step writes it to .env), which is after the pass above read the file. Without
REM this second look the office said it was dialable while Windows still dropped the packets, until
REM somebody ran `dgo run` a second time. Costs nothing when the state already matches.
if /i "%~1"=="run" powershell -NoProfile -ExecutionPolicy Bypass -File "%BBOX_DIR%\scripts\windows\firewall-converge.ps1"
REM WHERE THE OFFICE IS, for this user's other programs: the desktop app reads %UserProfile%\.dgo\office.json to
REM name a stopped office and start it (v04b-003). The profile is Windows' side, so it is written here; after the
REM hand-off, so the bytes up to it stay as cli-104 kept them (cmd.exe resumes a running file by byte offset).
REM This folder, and the one on C: that handed over after a move (it reads BBOX_MOVED_FROM itself); never fails.
if /i "%~1"=="run" powershell -NoProfile -ExecutionPolicy Bypass -File "%BBOX_DIR%\scripts\windows\office-record.ps1" -Dir "%BBOX_DIR%" >nul 2>&1
REM THE DESKTOP APP, once a whole run brought the office up (DGO-3546, the owner's msg 5267): which version Settings ->
REM Apps lists and which is out for this office; a person at this window gets it installed through its own installer
REM and its window opened. What to install is decided in the distro (scripts/desktop_app.py); never fails the run.
if /i "%~1"=="run" if "%~2"=="" if "%DGO_RC%"=="0" if exist "%~dp0scripts\windows\desktop-app.ps1" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\windows\desktop-app.ps1" -Dir "%~dp0."
exit /b %DGO_RC%

:no_wsl
echo [%DGO_CLI_NAME%] could not resolve this directory inside the WSL distro 'Ubuntu'.
echo [%DGO_CLI_NAME%] Is WSL installed and the distro present?  Check: wsl -l -v
exit /b 1
