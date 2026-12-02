@echo off
REM bbox.cmd - the Windows name before 0.4; dgo.cmd beside it is the command (DGO-2484, cli-102). Same arguments,
REM output (it speaks as bbox and runs ./bbox in the distro) and exit code: started without `call`, which would expand
REM the arguments twice. A checkout writes this file before dgo.cmd, whose 0.4 entry ran bbox.cmd back - so this runs
REM dgo.cmd only when dgo.cmd is the command (its DGO-CMD-COMMAND line), never in a loop. Under 1215 bytes on purpose
REM (oracle_test.go): a call inside an older bbox.cmd when this replaced it resumes past the end and stops.
setlocal
findstr /l /c:"DGO-CMD-COMMAND" "%~dp0dgo.cmd" >nul 2>&1 || (
  echo [bbox] error: dgo.cmd beside this file is not the command yet - this checkout is being updated. Run it again. 1>&2
  exit /b 1
)
set "DGO_CLI_NAME=bbox"
"%~dp0dgo.cmd" %*
