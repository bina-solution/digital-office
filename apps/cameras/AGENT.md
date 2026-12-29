# Operating «מצלמות» (the `cameras` app)

The office's camera, controlled from the office's own screen: **live view, the shutter, the exposure, and
every photograph filed in «קבצים»**. It speaks **Canon CCAPI** — plain HTTP on the camera's port (8080 on an
EOS 77D) — because that is the door the camera leaves open over Wi-Fi, and the machine that runs the office
needs no cable to the camera.

## The camera it is set to

No camera is named in the app: an office sets its own, or finds it (DGO-2812). The address is
the camera's own, shown on the camera's screen when its Wi-Fi is on. It is set in this order of precedence:

1. `CAMERAS_CAMERAS` in the app's environment (`CAMERAS_CAMERAS="192.168.1.2:8080"`, or a JSON list);
2. what the person typed on the screen («כתובת המצלמה» → «קבע») — kept in the DGO folder, `data/cameras/state/cameras.json` (`/data` in the container);

`GET /api/cameras` says what the app is set to; `GET /api/status` says whether that camera answers and what it is.

When the camera it is set to does not answer, `status` **looks for it on the home network** (`find`, DGO-2812): the
/24 of the office's own LAN address (`DGO_WG_ENDPOINT`, which `dgo run` keeps; `CAMERAS_LAN` overrides with CIDRs),
by the camera's doors — 8080 answering `/ccapi`, or 15740 (PTP/IP). A CCAPI camera found there is kept (as if set on
the screen) and answered at once; a PTP/IP-only one is named with its address; none → the screen says the camera is off
or not on the home Wi-Fi, with the camera's own menu path. On a phone (`CAMERAS_LAN=here`, app.json `runtime`) it
looks only when a person presses «חפש ברשת» (`/api/status?find=1`): a phone is carried into other people's networks. The answer stands 60 s. A Wi-Fi camera's address comes from
the home router, so nobody reads it off the camera or types it.

## Running it

```bash
./scripts/dc up -d --build cameras
./scripts/dc logs --tail 50 cameras
curl -s http://cameras:8996/healthz                     # {"ok": true}
curl -s http://cameras:8996/api/status                  # model, firmware, settings, card, battery
curl -s -o frame.jpg http://cameras:8996/api/liveview    # one frame of the live view
curl -s -X POST -H 'content-type: application/json' -d '{}' http://cameras:8996/api/shoot   # shoot + file it
```

`/api/shoot` is the whole pipeline in one call, and it is what the shutter button on the screen does: half
press (AF), full press, read the newest file off the card, download it, PUT it into «קבצים» under `/מצלמות`.
Its answer is `{"file", "drive", "bytes", "preview"}` — `drive` is the path a person can open in «קבצים».

## The protocol, written inside the app

The screen has a «פרוטוקול» page (`/protocol.html`) — what CCAPI is, the endpoint table, the pipeline of one
photograph, and the PTP/USB side (the door the Android apps use). Change the protocol work, change that page:
it is where a person is sent when they ask how the camera works.

## Traps

- **One client at a time.** The camera answers one client; Canon Camera Connect on a phone holding it makes
  the office's calls fail. If the screen says «לא מחובר» while the camera's Wi-Fi is on, close the phone app.
- **The same network.** The container must reach the camera's address. If the camera opens its own Wi-Fi, the
  machine running the office must be on it — or better, put the camera on the office's own Wi-Fi.
- **The camera sleeps.** Its Wi-Fi drops after minutes of no use; a failed call is usually that, not a bug.
- **A card must be in it** — the picture is read off the card, not from the shutter's memory.
- **No direct calls from a browser.** The camera sends no CORS header, so the page cannot talk to it; every
  call in this app goes through the app's own server on purpose. Never "simplify" that away.
