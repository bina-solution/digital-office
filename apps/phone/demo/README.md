# The phone's film — shot by a script

A film of the Android app as a DGO of the herd (DGO-3686), upright, in the shape of the phone it is watched on: the
phone's own screen, recorded on the device, and above it this DGO's panel — every command that was run here and what it
really answered, each at the second it happened, with the film's clock. Nothing in it is typed by hand or drawn:
`film.py` does the taps and runs the commands, writes down what happened (`film.json`), and `cut.py` lays the
phone under the words.

| File | Runs on | What it is |
|---|---|---|
| `film.py` | a DGO of the herd (the one the business is run from) | the director: the device's finger and eyes, the commands, the event log |
| `cut.py` | the film studio (kolnoa's container: ffmpeg, a headless Chrome) | the cutter: a picture of the panel per moment, over the phone's clip |
| `panel.html` | the studio's headless Chrome | the DGO's half of the frame, drawn from `film.json` with the platform's palette |

## What it needs

- An Android device of the herd: `apps/android-emulator` running on some machine, and that machine in this
  DGO's Computers (`dgo computers list` gives its id). The device's door client (`device.py`) is carried there
  by the script; nothing is installed on that machine.
- The film studio (`apps/kolnoa`) on the same machine as the device.
- This DGO linked to the herd's hub, and the hub able to make an invite (`dgo via <hub> link join invite`).
- The APK to film, as a file on the device's machine (`packaging/android/build-local.sh --abi x86_64` for an
  emulator on an x86_64 host).

## Shooting it

```bash
python3 apps/phone/demo/film.py shoot --host <computer id> --apk <path on that machine> --fresh
```

```bash
python3 apps/phone/demo/film.py cut --host <computer id> --font <a Hebrew .ttf, optional>
```

The film is `ci-artifacts/phone-film/film.mp4` (1080×2280, 30 fps, H.264). A shot in `film.json`
may carry `speed` (how much faster it plays) and `skip` (seconds left out of its beginning): change them there and cut
again, nothing is filmed twice. `film.py look --host …` prints
what is written on the phone's screen with its tap points, and `film.py tap --host … "<words>"` taps them — a
dry run's eyes and finger, and how a new shot is written.

A shot that went wrong can be shot again alone (`film.py shoot --host … --only sms`) only when the device
stands where that shot begins. The shots that use the phone (`status`, `open`, `call`, `sms`, `azaria`) begin
anywhere. The first-run shots (`install` to `give`) each change the phone for good — its owner exists, its
wizard is done, it has joined — so one of them is shot again from `install`, on a `--fresh` device. `--only`
adds to the `film.json` in the work folder, and refuses one that is the film of another APK; a whole shoot
starts its own.

A shot is recorded as a take. Only a take whose shot happened becomes the shot's clip and its lines in
`film.json`, the two together; a take that is not kept is removed from the device, the device's container,
the machine's film folder and the studio. `cut.py` refuses a clip that is not the take `film.json` describes.

`--fresh` is required when the device already holds the app: the film starts from a phone that has never seen
it, so the app is uninstalled first, and its DGO goes with it. Nothing is removed on the hub: the place the
phone had in the herd under its name stays listed there.

The shots, in order: `install` · `first` · `owner` · `wizard` · `inside` · `join` · `give` · `status` · `open`
· `call` · `sms` · `azaria`. `give` is the owner giving the phone to the DGO as a person does it: the app's own
«הטלפון» screen, «לאשר» on each of its three rows, Android's own question answered each time (its count is
`android_asked` in `film.json`), and «לתת שליטה» for the DGO in the herd that asked.

## The machine the device runs on

The film is only as smooth as the device's machine. Before every shot the script reads that machine's memory
pressure (`/proc/pressure/memory`, the share of the last ten seconds in which something waited for memory)
and waits for it to fall under 40%; a quarter of an hour without room ends the shoot with the numbers, and
nothing is filmed. Measured on the Dell, 2026-12-19: with 63 Claude sessions resident and the swap full, the
device (2 GB) drove the pressure to 40–92%, a device command took minutes, and the emulator itself exited
(-11) five times in one night; with the device off the same machine stood at 1–3%. Take the machine's
heavy-job slot for the hour (`scripts/ops/heavy-hold.sh start "<label>"`), and when that is not enough the
film waits for the machine — a phone that stalls because its host swaps is not the app's phone.

## What the film may and may not show

- **No invite.** The panel says that one was made and nothing more. From the moment it is typed, the cut
  covers the phone's whole screen to the end of that shot: the page moves under the keyboard, under the thumb
  and when the join lays it out again, it prints what the invite holds under the field, and it never empties
  the field — a box measured at one moment is not where the invite is at the next, and where it
  travels is not measured. A cover is never taken off inside a shot, and the shot ends only once a
  reading of the screen shows no field on it, so the next shot's first frame cannot show it either. What was
  typed into a field is never among the words the script reads off the screen, so it cannot reach a log or
  an error. The invite is for that phone alone, once: by the end of its shot it is spent. When the shot
  stops before that, its take is removed and the error names the two commands that list and revoke the
  invite on the hub.
- **No password.** The owner of the filmed phone is made up; the password is generated by `film.py`, kept in
  `ci-artifacts/phone-film/owner.pw` (mode 600) and never printed or written to `film.json`.
- **Nothing is typed into a field that does not hold the cursor.** After the tap the screen is read again
  with the keyboard up: the field under the label must be the one with the cursor, or the step stops before
  a letter is sent — a tap that did not land would put a password, in clear, into the field before it.
- **Two limits, said.** On the device's machine the typed text is, for the moment of the call, an argument
  of the door's client and of `adb` (the door has no verb that takes text another way). And the words a
  stopped step prints are the screen's own words, which on the pairing page include what the invite holds —
  the inviting DGO and its door, not the invite.
- **No business data.** The device is a test device. The message it sends goes to its own line.
- **The clocks are real.** Every time on the panel is measured where the command ran. A long wait plays
  faster (`speed` in `film.json`, `--wait-speed`), and the panel still says how long it really was. The two
  halves are aligned to about a second: the recorder is started by a call that takes a moment to return.
- **A stalled device is counted, not hidden.** When Android asks whether to wait for an app (a starved
  emulator), `film.py` answers «Wait», counts it (`stalls` in `film.json`) and goes on. A launch Android
  killed for not starting in ten seconds is given again and counted (`opened_again`).
- **A machine with no room is not filmed.** Before each shot the script reads the memory pressure of the
  machine the device runs on, waits while it is over 40%, and stops after fifteen minutes of that; the
  numbers each shot began at are in `film.json` (`host`). An emulator on a machine that is out of memory
  shows a phone that stalls, and that is the machine's film, not the app's.
- **Three things the script does that a person does not.** After the install it asks Android to compile the
  app's code at once (`cmd package compile`), which a store's install does by itself and a file's install
  leaves for a night on the charger, and it waits for the device to come to rest before the first opening
  (`rest_load` is the load it was let go at). It opens the app with Android's launch verb, not a finger on
  its icon, and looks fourteen seconds later: `first_open_s` includes them. And it types with the device's
  keyboard verb, which knows Latin letters only: the Hebrew on the phone is what the app wrote, never what
  the script typed.

## How a shot is written

A shot is a function in `film.py`: `with f.shot("<id>", "<title>")` starts the device's recorder and ends it;
inside, `f.dev.tap("<words>")` is a finger, `f.office([...])` a command of this DGO shown on the panel with
its answer and its seconds, `f.say`, `f.fact` and `f.pic` the caption, a number and a picture this DGO
received. No coordinate is written: a step waits for words on the screen, and when they never come the error
is what the screen says instead (and how many readings the device's door refused). The fixed pauses that
remain are each a measured one, named where it stands: the keyboard's four seconds, the launch's fourteen,
the twenty after an uninstall.

## What has run, and what has only been read

Run on a device: all twelve shots, on the Dell's test device, 2026-12-22 and 23, with a debug build of the app. What the
run taught is in the script: words are typed in counted pieces and the field's length is read after each (the device's
keyboard drops letters when its machine is busy), a field low on the screen is lifted over the keyboard before it is
tapped, and Azaria's own words are read from her session's log. The last shot was taken on a phone that had just
booted, and `skip` leaves out Android's «System UI isn't responding» before it: a shot is taken once the device rests.

Before that, read by a second reader with no device: two defects that could have put an invite or a password on film (a
failed second take cut under the first take's covers; a secret typed into a field that never took the
cursor) and fourteen smaller ones. Each is fixed, or designed around (the recorder's start is still not
measured: covers start early and hold to the shot's end), or said above as a limit (the typed text on the
device's machine). The fixes are held by `test_film.py` — the screens and the calls that would have caused
them, without a device:

```bash
python3 -m unittest apps/phone/demo/test_film.py
```

Run in the studio, with no device: the covers. `cut_check.py` makes three takes that are no phone —
one flat colour, a red box where a field would be — cuts them with the real `cut.py`, panel and palette, and
reads the film's own pixels back. For a tall screen (720×1600) and for one on its side (1600×1080, laid in by its
width with room above and below), twenty readings each: the box is red before
its cover; a cover of the whole screen is black across the whole band from before its own time to the shot's
end, in a shot played at double speed, and the words over it keep their colour; a field's cover is black to
the field's four corners, and the rows just above and below it keep the screen's colour; a shot that skips its
beginning starts after it, and its cover moves with it. A film.json whose
clip is not the length it says is refused («shot-02.mp4 is not the take film.json describes for shot 2»).

```bash
python3 apps/phone/demo/cut_check.py --host <the studio's machine>
```

It works in a folder of its own in the studio and removes it; four minutes on a quiet machine, ten on a busy one.

On another device the first run is a proving run, shot by shot: `--only <shot>` with `film.py look`
beside it, the words fixed as the screens show them. The typing check fails closed — if that device's
`uiautomator` does not say which field holds the cursor, the `owner` and `join` shots stop before typing,
and that is the first thing to look at.
