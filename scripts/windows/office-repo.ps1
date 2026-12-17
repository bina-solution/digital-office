# office-repo.ps1 - WHERE THE OFFICE IS, from a script that may be running from the copy left on C:
#
# `dgo home move` (DGO-2019) puts the office's folder on WSL's own disk and leaves the old folder on C: marked with
# MOVED-TO.txt - line 1 the guest's path, line 2 the Windows path of the new folder, written and read back by the move.
#
# The scheduled tasks deliberately keep running THE SCRIPTS ON C:, and that stays: a monitor read through the guest is
# silent exactly when the guest will not start. But a helper that WRITES INTO the office (data\power: the disk facts,
# the fstrim request, the power hold's status and log) must follow the mark. Before this file each of them answered
# "the folder I am in", so after a move every one of them wrote into the folder the owner was told he may remove, and
# the live office read nothing - the move's third reading, DGO-2019.
#
# One answer, one place: the three helpers beside this file dot-source it instead of repeating the rule.
function Get-OfficeRepoFrom {
    # $ScriptPath is a script's own $PSCommandPath; do not pass a folder.
    param([Parameter(Mandatory = $true)][string]$ScriptPath)
    $here = Split-Path (Split-Path (Split-Path $ScriptPath -Parent) -Parent) -Parent
    if (-not $here) { return '' }
    $moved = Join-Path $here 'MOVED-TO.txt'
    if (Test-Path -LiteralPath $moved) {
        # line 2: the Windows path. A mark being written (or a torn one) has no line 2 - then this folder is the
        # answer, which is what it still is until the move completes.
        $to = (Get-Content -LiteralPath $moved -ErrorAction SilentlyContinue | Select-Object -Skip 1 -First 1)
        if ($to) {
            $to = $to.Trim()
            # a path that is not there is not an answer: the office is still here (an unfinished move, or a folder
            # somebody removed) - written to the place that exists beats written to nowhere.
            if ($to -and (Test-Path -LiteralPath $to)) { return $to }
        }
    }
    return $here
}
