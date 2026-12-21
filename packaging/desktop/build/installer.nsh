; The Windows installer's own pages (DGO-3530, the owner's msg 5207). His two words: «שישאל אותי, לא כאילו לחצתי על
; זה ואז פשוט התחיל להתקין הכל» — nothing is installed before he says so — and «בסגנון של אפליקציות רשמיות»: one page
; that says what will happen, in the office's look and the computer's language. electron-builder's assisted installer
; (electron-builder.yml `nsis:`) includes this file, and its template (app-builder-lib templates/nsis/
; assistedInstaller.nsh, read at 26.18.0) inserts the macros below at their hooks. What the person sees, in order:
;
;   who it is for («all users / only me»)  never asked: this user only, no administrator (customInstallMode); an
;                                           install for all users alone is updated where it is
;   the folder page                         gone: the folder is said on the asking page, «Change the folder…» there
;   the asking page                         customPageAfterChangeDir — after the install mode is set, because setting
;                                           it resets $INSTDIR (multiUser.nsh setInstallModePerUser): a folder chosen
;                                           on a page before it would be lost. MUI's welcome page, so the office's
;                                           sidebar (build/installerSidebar.bmp) is beside it; «Install» its button
;   progress                                the template's, its header in these words
;   done                                    customFinishPage: «Open the Digital Office», then «Finish»
;
; Words: Hebrew on a Windows that speaks Hebrew, English on any other — the app's own rule (src/ui/i18n.js `pick`),
; so the installer and the app's first screen speak one language. 1033 and 1037 are the two languages
; electron-builder.yml `installerLanguages` builds in; where the app has the same word, it is the app's
; (test/installer.test.mjs holds them equal). No colour is named here: the pages are Windows' own and MUI's, the
; office's colours are in the two bitmaps (scripts/app_icons.py renders them from the palette).
;
; Only the installer has these pages: the uninstaller is built in a pass of its own (BUILD_UNINSTALLER) and keeps the
; template's. makensis runs with -WX, so a variable, function or string the pass does not use would fail the build.

!ifndef BUILD_UNINSTALLER

!include FileFunc.nsh

LangString dgoCaption 1033 "Install the Digital Office"
LangString dgoCaption 1037 "התקנת הלשכה הדיגיטלית"
LangString dgoAskTitle 1033 "Install the Digital Office"
LangString dgoAskTitle 1037 "התקנת הלשכה הדיגיטלית"
LangString dgoAskText 1033 "The Digital Office will be installed on this computer for you alone, with no administrator's password, and will be in the Start menu and on the desktop.$\r$\n$\r$\nThe app's folder:$\r$\n$INSTDIR$\r$\n$\r$\nWhen it is installed the app opens, checks the computer, and asks before it installs the office itself."
LangString dgoAskText 1037 "הלשכה הדיגיטלית תותקן במחשב הזה עבורך בלבד, בלי סיסמת מנהל, ותופיע בתפריט התחל ובשולחן העבודה.$\r$\n$\r$\nהתיקייה של היישום:$\r$\n$INSTDIR$\r$\n$\r$\nבסוף ההתקנה היישום נפתח, בודק את המחשב ושואל לפני שהוא מתקין את הלשכה עצמה."
LangString dgoAskTextAll 1033 "The Digital Office is already installed on this computer for all its users, and will be updated there.$\r$\n$\r$\nThe app's folder:$\r$\n$INSTDIR$\r$\n$\r$\nWhen it is installed the app opens, checks the computer, and asks before it installs the office itself."
LangString dgoAskTextAll 1037 "הלשכה הדיגיטלית כבר מותקנת במחשב הזה לכל המשתמשים, ותתעדכן שם.$\r$\n$\r$\nהתיקייה של היישום:$\r$\n$INSTDIR$\r$\n$\r$\nבסוף ההתקנה היישום נפתח, בודק את המחשב ושואל לפני שהוא מתקין את הלשכה עצמה."
LangString dgoAskChange 1033 "Change the folder…"
LangString dgoAskChange 1037 "שינוי התיקייה…"
LangString dgoAskChangeTitle 1033 "Which folder should the app be installed in?"
LangString dgoAskChangeTitle 1037 "באיזו תיקייה להתקין את היישום?"
LangString dgoInstallBtn 1033 "Install"
LangString dgoInstallBtn 1037 "התקנה"
LangString dgoProgressTitle 1033 "Installing"
LangString dgoProgressTitle 1037 "מתקין"
LangString dgoProgressText 1033 "The Digital Office is being installed on this computer."
LangString dgoProgressText 1037 "הלשכה הדיגיטלית מותקנת במחשב הזה."
LangString dgoDoneTitle 1033 "The Digital Office is installed"
LangString dgoDoneTitle 1037 "הלשכה הדיגיטלית הותקנה"
LangString dgoDoneText 1033 "It is in the Start menu and on the desktop.$\r$\n$\r$\nWhen it first opens it checks the computer — space, memory and WSL — and asks before it installs the office itself."
LangString dgoDoneText 1037 "היא בתפריט התחל ובשולחן העבודה.$\r$\n$\r$\nבפתיחה הראשונה היא בודקת את המחשב — מקום, זיכרון ו-WSL — ושואלת לפני שהיא מתקינה את הלשכה עצמה."
LangString dgoDoneRun 1033 "Open the Digital Office"
LangString dgoDoneRun 1037 "פתיחת הלשכה הדיגיטלית"
LangString dgoDoneBtn 1033 "Finish"
LangString dgoDoneBtn 1037 "סיום"

; the window's title says what it is doing, in the person's language, not «Digital Office Setup»
Caption "$(dgoCaption)"

!endif

; the page that asks «all users or only me» is never shown: this user only, and no administrator is asked for — except
; where the office is installed for all users and for nobody alone (only v0.4.0 offered it): that one is updated where
; it is, with Windows' administrator prompt, never installed a second time beside it (the second reader, DGO-3530)
!macro customInstallMode
  !ifndef BUILD_UNINSTALLER
    ${If} $hasPerMachineInstallation == "1"
    ${AndIf} $hasPerUserInstallation != "1"
      StrCpy $isForceMachineInstall "1"
    ${Else}
      StrCpy $isForceCurrentInstall "1"
    ${EndIf}
  !endif
!macroend

!macro customPageAfterChangeDir
  !insertmacro skipPageIfUpdated
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW dgoAskShow
  !define MUI_WELCOMEPAGE_TITLE "$(dgoAskTitle)"
  !define MUI_WELCOMEPAGE_TEXT "$(dgoAskText)"
  !insertmacro MUI_PAGE_WELCOME

  ; the template's progress page comes next and takes these
  !define MUI_PAGE_HEADER_TEXT "$(dgoProgressTitle)"
  !define MUI_PAGE_HEADER_SUBTEXT "$(dgoProgressText)"

  ; after the page: MUI declares $mui.WelcomePage.Text in it (Pages/Welcome.nsh), and makensis wants a variable
  ; declared before a line uses it
  Var dgoAskChangeBtn

  Function dgoAskShow
    ; nothing before this page to go back to, and its button is the app's own «Install»
    GetDlgItem $0 $HWNDPARENT 3
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $HWNDPARENT 1
    SendMessage $0 ${WM_SETTEXT} 0 "STR:$(dgoInstallBtn)"
    ; below MUI's text (120u 45u, 195u × 130u) and inside the page (193u high)
    ${NSD_CreateButton} 120u 177u 90u 14u "$(dgoAskChange)"
    Pop $dgoAskChangeBtn
    ${NSD_OnClick} $dgoAskChangeBtn dgoAskChange
    Call dgoAskSay
  FunctionEnd

  ; what the page says: an update for all users says so, and neither promises what the other does
  Function dgoAskSay
    ${If} $installMode == "all"
      ${NSD_SetText} $mui.WelcomePage.Text "$(dgoAskTextAll)"
    ${Else}
      ${NSD_SetText} $mui.WelcomePage.Text "$(dgoAskText)"
    ${EndIf}
  FunctionEnd

  Function dgoAskChange
    Pop $0
    nsDialogs::SelectFolderDialog "$(dgoAskChangeTitle)" "$INSTDIR"
    Pop $0
    ${If} $0 == "error"
    ${OrIf} $0 == ""
      Return
    ${EndIf}
    ; the app's own folder inside the one chosen, as the template's folder page makes it (instFilesPre) — but only
    ; where the chosen folder is not already it, by its last name: the template looks for the name ANYWHERE in the
    ; path, so «D:\Digital Office Backups» would be installed into as it is, and the uninstaller removes $INSTDIR
    ; whole (the second reader, DGO-3530). NSIS compares without case.
    StrCpy $1 $0 1 -1
    ${If} $1 == "\"
      StrCpy $0 $0 -1
    ${EndIf}
    ${GetFileName} $0 $1
    ${If} $1 != "${APP_FILENAME}"
      StrCpy $0 "$0\${APP_FILENAME}"
    ${EndIf}
    StrCpy $INSTDIR $0
    Call dgoAskSay
  FunctionEnd
!macroend

!macro customFinishPage
  ; the template's StartApp (assistedInstaller.nsh), under a name of its own: a custom finish page replaces it
  Function dgoStartApp
    ${if} ${isUpdated}
      StrCpy $1 "--updated"
    ${else}
      StrCpy $1 ""
    ${endif}
    ${StdUtils.ExecShellAsUser} $0 "$launchLink" "open" "$1"
  FunctionEnd

  Function dgoDoneShow
    ; the installation is done: nothing to go back to, nothing to cancel
    GetDlgItem $0 $HWNDPARENT 3
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $HWNDPARENT 2
    ShowWindow $0 ${SW_HIDE}
  FunctionEnd

  !define MUI_PAGE_CUSTOMFUNCTION_SHOW dgoDoneShow
  !define MUI_FINISHPAGE_TITLE "$(dgoDoneTitle)"
  !define MUI_FINISHPAGE_TEXT "$(dgoDoneText)"
  ; its text is five lines in Hebrew: 60u, not MUI's 40 (Pages/Finish.nsh), and the checkbox below it at 110u
  !define MUI_FINISHPAGE_TEXT_LARGE
  !define MUI_FINISHPAGE_RUN
  !define MUI_FINISHPAGE_RUN_TEXT "$(dgoDoneRun)"
  !define MUI_FINISHPAGE_RUN_FUNCTION dgoStartApp
  !define MUI_FINISHPAGE_BUTTON "$(dgoDoneBtn)"
  !insertmacro MUI_PAGE_FINISH
!macroend

; Removing the app leaves nothing of it behind (the owner's Windows diagnosis, msg 5220, point 11): electron-builder's
; uninstaller (templates/nsis/uninstaller.nsh, read at 26.18.0) inserts this before it removes the app's files and its
; own shortcuts, and `deleteAppDataOnUninstall` (electron-builder.yml) removes %APPDATA%. Never on an update: an update
; runs this same uninstaller (${isUpdated}), and the updater's cache holds the installer that is running then.
;   %LOCALAPPDATA%\dgo-desktop-updater   electron-updater's downloads (113 MB measured on his computer): `<package
;                                        name>-updater`, package.json `name`
;   «Digital Office.lnk»                 a shortcut under the app's English name (his computer had both, 18:22 and
;                                        18:25); the Hebrew one (shortcutName) is the template's own to remove
; The office's folder (%USERPROFILE%\DigitalOffice) is the office's, not the app's: never touched here.
!macro customUnInstall
  ${ifNot} ${isUpdated}
    RMDir /r "$LOCALAPPDATA\dgo-desktop-updater"
    ${ifNot} ${isKeepShortcuts}
      Delete "$SMPROGRAMS\Digital Office.lnk"
      Delete "$DESKTOP\Digital Office.lnk"
    ${endIf}
  ${endIf}
!macroend
