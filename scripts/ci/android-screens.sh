#!/usr/bin/env bash
# android-screens.sh <out-dir> — every state of Android's own system UI on the office's Android device, for the phone
# mode's research (the owner, msg 2059, DGO-1883): «מחקר עומק על המבנה של מערכת ההפעלה של פיקסל כולל צילומי מסך של כל
# מצב (הבית, הישומים, שוב עליון …)». One PNG per state and the screen's own words (uiautomator XML beside it), first in
# English, then in Hebrew — the office's language, right to left — and the main ones once more in the dark theme.
#
# The device is apps/android-emulator, asked through its door with its own client (device.py: shell, screenshot), so
# its supervisor keeps its heat rule; run by .github/workflows/android-screens.yml once the device runs. A state
# that does not come is a warning, never the end of the run: the other screens are still worth having.
set -uo pipefail
# The screens' words are Hebrew too, printed through python (device.py): its io is UTF-8 here, or a Windows runner
# dies on the first Hebrew line (G10, portability-lint).
export PYTHONIOENCODING=utf-8
out="${1:?usage: android-screens.sh <out-dir>}"
DEV="${DEVICE_PY:-apps/android-emulator/device.py}"
mkdir -p "${out}"
n=0

a() { timeout 120 python3 "${DEV}" shell "$@"; }

shot() {  # <name> [settle seconds] — the screen as it is now
  n=$((n + 1))
  local f try
  f="$(printf '%s/%02d-%s' "${out}" "${n}" "$1")"
  sleep "${2:-6}"
  # an all-black frame (a 720x1600 one is ~8 KB) is a display that was off or not yet drawn — the first run
  # (46058044203) had 19 of 23 so: the screen is woken and the frame taken again
  for try in 1 2 3; do
    timeout 120 python3 "${DEV}" screenshot "${f}.png" || echo "::warning::no screenshot of $1"
    [ "$(stat -c %s "${f}.png" 2>/dev/null || echo 0)" -gt 20000 ] && break
    a input keyevent KEYCODE_WAKEUP > /dev/null 2>&1; sleep 6
  done
  if a uiautomator dump /sdcard/ui.xml > /dev/null 2>&1; then a cat /sdcard/ui.xml > "${f}.xml" 2>/dev/null || true; fi
  echo "$(date -u +%T) $1: $(stat -c %s "${f}.png" 2>/dev/null || echo 0) bytes"
}

tap_on() {  # <regex> — tap the middle of the first node whose content-desc or text matches, read from the screen's dump
  local xy
  a uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || return 1
  xy="$(a cat /sdcard/ui.xml | python3 -c '
import re, sys
want = re.compile(sys.argv[1], re.I)
for m in re.finditer(r"<node [^>]*>", sys.stdin.read()):
    n = m.group(0)
    said = " ".join(re.findall(r"(?:content-desc|text)=\"([^\"]*)\"", n))
    b = re.search(r"bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", n)
    if b and want.search(said):
        x1, y1, x2, y2 = map(int, b.groups()); print((x1 + x2) // 2, (y1 + y2) // 2); break
' "$1")"
  [ -n "${xy}" ] && a input tap ${xy}
}

awake() {  # the screen on and the swipe lock out of the way (a swipe on a one-core device can read as a tap)
  a input keyevent KEYCODE_WAKEUP > /dev/null 2>&1
  a wm dismiss-keyguard > /dev/null 2>&1
  sleep 4
}

read -r W H < <(a wm size | tr -d '\r' | sed -nE 's/.*: ([0-9]+)x([0-9]+).*/\1 \2/p' | tail -1)
[ -n "${W:-}" ] || { W=1080; H=2400; }
cx=$((W / 2))
up() { a input swipe "${cx}" $((H * $1 / 100)) "${cx}" $((H * $2 / 100)) "${3:-400}"; }
home() { a input keyevent KEYCODE_HOME; sleep 3; }

booted() {  # the launcher and the system UI answer again (after a restart of the framework)
  for _ in $(seq 1 90); do
    if [ "$(a getprop sys.boot_completed | tr -d '\r')" = 1 ] && a pidof com.android.systemui > /dev/null 2>&1; then
      sleep 20; return 0
    fi
    sleep 5
  done
  return 1
}

# the phone as a person keeps it: gesture navigation, a swipe lock screen, the screen kept on, a few apps opened
# (they are what Recents shows) and a few notifications (what the shade shows)
setup() {
  a cmd overlay enable com.android.internal.systemui.navbar.gestural > /dev/null 2>&1 || true
  a locksettings set-disabled false > /dev/null 2>&1 || true
  a settings put system screen_off_timeout 2147483647 > /dev/null 2>&1 || true
  a svc power stayon true > /dev/null 2>&1 || true
  awake
  for c in APP_CALCULATOR APP_CONTACTS APP_CALENDAR APP_GALLERY; do
    a am start -W -a android.intent.action.MAIN -c "android.intent.category.${c}" > /dev/null 2>&1 || true
  done
  a am start -W -a android.settings.SETTINGS > /dev/null 2>&1 || true
  home
  a cmd notification post -S bigtext -t "'$1'" dgo-1 "'$2'" > /dev/null 2>&1 || true
  a cmd notification post -t "'$3'" dgo-2 "'$4'" > /dev/null 2>&1 || true
  a cmd notification post -t "'$5'" dgo-3 "'$6'" > /dev/null 2>&1 || true
}

round() {  # <tag> — every state once; the lock screen last, so nothing else is taken behind the lock
  local t="$1"
  awake
  a input keyevent KEYCODE_BACK > /dev/null 2>&1   # a dialog left by a restart («… isn't responding») is closed
  home; shot "${t}-home"
  # the drawer: Android's own all-apps key (run 46060770695's swipe up never registered on the one-core device)
  a input keyevent KEYCODE_ALL_APPS; shot "${t}-app-drawer" 8
  home
  a input swipe "${cx}" $((H * 45 / 100)) "${cx}" $((H * 45 / 100)) 1500; shot "${t}-home-long-press"
  a input keyevent KEYCODE_BACK; home
  a cmd statusbar expand-notifications; shot "${t}-shade-notifications"
  a cmd statusbar expand-settings; shot "${t}-quick-settings" 10
  # the power menu from its button in the quick settings: a long press on power opens the assistant here (and Gemini
  # on a Pixel 10, whose own way is power + volume up)
  if tap_on '^(power menu|תפריט הפעלה|תפריט כיבוי)$'; then shot "${t}-power-menu" 8; a input keyevent KEYCODE_BACK; fi
  a cmd statusbar collapse; home
  a input keyevent KEYCODE_APP_SWITCH; shot "${t}-recents"
  home
  a am start -W -a android.settings.SETTINGS > /dev/null 2>&1; shot "${t}-settings-app"
  a input keyevent KEYCODE_VOLUME_UP; shot "${t}-volume-panel" 1
  a input keyevent KEYCODE_BACK; home
  a input keyevent KEYCODE_SLEEP; sleep 4; a input keyevent KEYCODE_WAKEUP
  shot "${t}-lock-screen" 8
  awake; home
}

echo "Android $(a getprop ro.build.version.release | tr -d '\r') (${W}x${H}), build $(a getprop ro.build.display.id | tr -d '\r')"
setup "Azaria" "The weekly report is ready: 12 documents, 3 waiting for a signature." \
      "Meeting at 10:00" "Exampleu - design review" "Files" "3 files synced"
round en

# Hebrew: the Google APIs image is debuggable, so its shell may `su` to set the system language and restart the
# framework with it
if a su 0 id 2>/dev/null | grep -q 'uid=0'; then
  a su 0 setprop persist.sys.locale he-IL
  a su 0 setprop ctl.restart zygote
  sleep 30
  if booted; then
    sleep 60   # after a restart the apps start late, and one that is slow raises «… isn't responding» (run 46060770695)
    setup "עזריה" "הדוח השבועי מוכן: 12 מסמכים, 3 ממתינים לחתימה." "פגישה ב-10:00" "דוגמה - סקירת עיצוב" "קבצים" "3 קבצים סונכרנו"
    round he
    a cmd uimode night yes; sleep 5
    home; shot "he-dark-home"
    a cmd statusbar expand-notifications; shot "he-dark-shade-notifications"
    a cmd statusbar expand-settings; shot "he-dark-quick-settings"
    a cmd statusbar collapse
    # the device is the office's: it goes back to how it was
    a cmd uimode night no
    a su 0 setprop persist.sys.locale en-US
    a su 0 setprop ctl.restart zygote
    sleep 30; booted || echo "::warning::the framework did not come back in English"
  else
    echo "::warning::the framework did not come back in Hebrew: the English screens are the whole set"
  fi
else
  echo "::warning::no root shell on this image: no Hebrew round"
fi
ls -l "${out}" | grep -c '\.png$' | xargs -I{} echo "{} screens in ${out}"
