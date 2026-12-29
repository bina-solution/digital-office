"""cameras — the office's camera control: the Canon the office can see, aim, shoot and file.

The camera is reached over Wi-Fi by Canon's Camera Control API (CCAPI): plain HTTP on the camera's own
port (8080 on an EOS 77D), under /ccapi/ver100/. The phone apps that do this speak the same protocol —
CCAPI over Wi-Fi, or PTP over USB — and the office uses CCAPI, because the machine that runs the office
needs no cable to the camera.

Why every call is relayed here and not made by the page: the camera sends no CORS header, the console
loads this screen in an iframe, and a page cannot read a response it is not allowed to read. The server
holds the camera's address and speaks to it; the browser only speaks to the server.

Every photograph taken from this screen is copied into «קבצים» under /מצלמות through the drive app, so the
picture survives even if the camera's card is formatted.

The protocol this speaks, endpoint by endpoint, is written on the app's own «פרוטוקול» page (static/protocol.html).
"""
import base64
import http.server
import json
import os
import re
import socket
import socketserver
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
PORT = int(os.environ.get("CAMERAS_PORT", "8996"))
DRIVE = os.environ.get("CAMERAS_DRIVE_URL", "http://drive:8975").rstrip("/")
FOLDER = os.environ.get("CAMERAS_DRIVE_FOLDER", "/מצלמות")
API_KEY = os.environ.get("CAMERAS_CCAPI_KEY", "")
TIMEOUT = float(os.environ.get("CAMERAS_TIMEOUT", "8"))
DATA = os.environ.get("CAMERAS_DATA", "/data")
CCAPI = "/ccapi/ver100"


def home_lan(endpoint):
    """The /24 of the office's own LAN address — `DGO_WG_ENDPOINT`, which `dgo run` writes and follows when the lease
    moves (apps/dgo-extend/hooks/prepare) — or "" when it is not a private IPv4 address."""
    import ipaddress
    host = (endpoint or "").strip()
    if host.count(":") == 1:                     # host:port — an IPv6 address has more, and is not looked in
        host = host.split(":")[0]
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        return ""
    home = any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))   # RFC 1918
    return str(ipaddress.ip_network("%s/24" % ip, strict=False)) if home else ""


#: Where the office looks for its camera when the address it is set to does not answer (DGO-2812): the home network of
#: the machine that runs the office — `CAMERAS_LAN` (CIDRs) where an office names it, else the /24 of its own LAN address.
#: A camera on Wi-Fi takes its address from the home router, so a set address goes stale —
#: the app once shipped with one, on a network the HP's home does not have. The camera is found again by the doors it
#: opens: CCAPI's 8080 answering /ccapi, or PTP/IP's 15740 (the door of EOS Utility and Camera Connect) taking a
#: connection. Nobody types an address.
LAN = os.environ.get("CAMERAS_LAN", "").strip() or home_lan(os.environ.get("DGO_WG_ENDPOINT", ""))
DOORS = {8080: "ccapi", 15740: "ptpip"}
#: `here` (a phone, app.json `runtime`): the network it is on now, looked through only when a person presses «חפש ברשת» —
#: a phone is carried into other people's networks.
FIND_EVERY = 60          # seconds a search's answer stands: a /24 is ~5 s of connects, never on every status


def lan():
    """The networks to look in: what the office declared, or the /24 this phone is on now — a 192.168 one, as a home's
    Wi-Fi and a camera's own are: a mobile carrier gives a phone a 10.x address, and that network is not looked through."""
    if LAN != "here":
        return LAN
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))          # sends nothing: it picks the address this device would send from
            mine = s.getsockname()[0]
            return home_lan(mine) if mine.startswith("192.168.") else ""
        except OSError:
            return ""


def base(url):
    """One address as a camera's base url: http, and the CCAPI port when none is given."""
    if not url.startswith("http"):
        url = "http://" + url
    if not re.search(r":\d+($|/)", url.split("//", 1)[-1]):
        url = url.rstrip("/") + ":8080"
    return url.rstrip("/")


def cameras():
    """The cameras this office knows: [(id, name, base url)] — the first is the default.

    The office's env, else what the person set from the screen or a search found."""
    raw = os.environ.get("DGO_CCAPI_CAMERAS") or os.environ.get("CAMERAS_CAMERAS") or ""
    if not raw:
        try:
            with open(os.path.join(DATA, "cameras.json"), encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            pass
    raw = (raw or "").strip()
    if not raw:
        return []
    try:
        if raw.startswith("[") or raw.startswith("{"):
            data = json.loads(raw)
            items = data.get("cameras", []) if isinstance(data, dict) else data
            out = []
            for i, c in enumerate(items):
                if isinstance(c, str):
                    c = {"url": c}
                url = (c.get("url") or c.get("ip") or "").strip()
                if url:
                    out.append((c.get("id") or "camera%d" % (i + 1),
                                c.get("name") or c.get("label") or "מצלמה", base(url)))
            return out
        out = []
        for i, url in enumerate([x.strip() for x in raw.replace(";", ",").split(",") if x.strip()]):
            out.append(("camera%d" % (i + 1), "מצלמה %d" % (i + 1), base(url)))
        return out
    except ValueError:
        return []


def pick(cid):
    cams = cameras()
    for c in cams:
        if c[0] == cid:
            return c
    return cams[0] if cams else None


class Refused(Exception):
    pass


def call(cam, method, path, body=None, raw=False, timeout=None):
    """One request to the camera, with the answer as text (or bytes when raw)."""
    url = cam[2] + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if API_KEY:
        headers["X-API-Key"] = API_KEY
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
            b = r.read()
            return b if raw else b.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise Refused("%s %s -> %s" % (method, path, e.code))
    except (urllib.error.URLError, OSError) as e:
        raise Refused("the camera did not answer at %s (%s)" % (cam[2], getattr(e, "reason", e)))


def remember(url, name="מצלמה"):
    """The office's camera, kept in the DGO folder — what a person sets on the screen, and what a search found."""
    item = {"cameras": [{"id": "camera1", "name": name, "url": base(url)}]}
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, "cameras.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=2)
    os.replace(tmp, os.path.join(DATA, "cameras.json"))
    return item


_found = [0.0, None]     # [when, answer] of the last search


def reach(cam, timeout=3.0):
    """A camera on the home network takes a connection in milliseconds; an address with nothing behind it is told in
    3 s here (room for a camera waking its Wi-Fi, a lost SYN or two), not in the 8 s a camera's slow answers (a shot,
    a download) are given — the screen opened on a 13 s blank while the camera was off (measured 2026-12-05)."""
    if not cam[2]:
        raise Refused("עוד לא נקבעה מצלמה ללשכה הזאת")
    try:
        u = urllib.parse.urlparse(cam[2])
        socket.create_connection((u.hostname, u.port or 80), timeout=timeout).close()
    except (OSError, ValueError) as e:
        raise Refused("the camera did not answer at %s (%s)" % (cam[2], e))


_finding = threading.Lock()


def find(cidrs=None, doors=None, timeout=0.6, workers=256, fresh=False):
    """[{"address", "door"}] — every address on the office's LAN that opens a camera's door, CCAPI first. The office's
    own search (no `cidrs`) runs one at a time — a second status waits for the first's answer — and stands FIND_EVERY."""
    if cidrs is not None:
        return search(cidrs, doors or DOORS, timeout, workers)
    with _finding:
        if not fresh and _found[1] is not None and time.time() - _found[0] < FIND_EVERY:
            return _found[1]
        found = search(lan(), doors or DOORS, timeout, workers)
        _found[:] = [time.time(), found]
        return found


def search(cidrs, doors, timeout=0.6, workers=256):
    """One sweep of `cidrs` for `doors` ({port: door}): [{"address", "door"}], CCAPI first."""
    import concurrent.futures
    import ipaddress
    hosts = []
    for c in re.split(r"[,;\s]+", (cidrs or "").strip()):
        try:
            net = ipaddress.ip_network(c, strict=False) if c else None
        except ValueError:
            net = None
        if net is None or net.num_addresses > 1024:    # a /22 at most: a home network, never a sweep of the world
            continue
        hosts += [str(h) for h in (net.hosts() if net.num_addresses > 2 else net)]

    def one(host):
        got = []
        for port, door in doors.items():
            try:
                socket.create_connection((host, port), timeout=timeout).close()
            except OSError:
                continue
            if door == "ccapi":
                # another device's 8080 (a router's page, a printer, a port that speaks no HTTP at all) is not a camera;
                # asked bare — the camera's API key is never sent to a device that has not yet shown it is the camera
                try:
                    with urllib.request.urlopen("http://%s:%d/ccapi" % (host, port), timeout=3) as r:
                        if b'"ver100"' not in r.read(65536):
                            continue
                except urllib.error.HTTPError as e:
                    # a camera that answers its CCAPI root with an error status (busy, 503) is still the camera; its
                    # body says so (G66) — any other device's error page is not
                    try:
                        said = e.read(65536)
                    except Exception:  # noqa: BLE001 — a body that stalls or breaks off: not this door
                        continue
                    if b'"ver100"' not in said:
                        continue
                except Exception:  # noqa: BLE001 — anything but a CCAPI answer: not this door (BadStatusLine included)
                    continue
            got.append({"address": "%s:%d" % (host, port), "door": door})
        return got

    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        return sorted((f for fs in ex.map(one, hosts) for f in fs), key=lambda f: f["door"] != "ccapi")


def to_drive(name, data, tries=0):
    """Copy one photograph into «קבצים». Returns the path there, or raises."""
    path = FOLDER.rstrip("/") + "/" + name
    q = urllib.parse.urlencode({"path": path})
    req = urllib.request.Request(DRIVE + "/api/fs/content?" + q, data=data, method="PUT",
                                 headers={"Content-Type": "image/jpeg"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            r.read()
        return path
    except urllib.error.HTTPError as e:
        if e.code == 409 and tries < 3:
            stem, dot, ext = name.rpartition(".")
            return to_drive("%s-%d%s%s" % (stem, tries + 2, dot, ext), data, tries + 1)
        raise Refused("«קבצים» refused the copy (%s)" % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise Refused("«קבצים» did not answer (%s)" % getattr(e, "reason", e))


def flat(xml):
    """CCAPI answers in XML: tag names with no namespace, last one winning."""
    out = {}
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return out
    for el in root.iter():
        out[el.tag.split("}")[-1]] = (el.text or "").strip()
    return out


def settings(cam):
    """The exposure the camera is set to, as the screen shows it."""
    out = {}
    for key in ("av", "tv", "iso", "wb"):
        try:
            vals = flat(call(cam, "GET", CCAPI + "/shooting/settings/" + key))
        except Refused:
            continue
        if vals.get("current"):
            able = [v for k, v in vals.items() if k.startswith("ability") and v]
            out[key] = {"current": vals["current"], "choices": able}
    return out


def status(cam, looked=False, asked=False):
    """What the screen needs before it can shoot: the model, whether it is awake, the card, the exposure. A camera that
    does not answer where it is set, or was never set, is looked for on the home network (`find`) — once per status
    (`looked`), and on a phone only when a person asked for it (`asked`)."""
    s = {"id": cam[0], "name": cam[1], "url": cam[2], "reachable": False}
    heard = False       # something took the connection there: a busy camera, or another device by now
    try:
        reach(cam)
        heard = True
        d = flat(call(cam, "GET", CCAPI + "/deviceinformation"))
        s["reachable"] = True
        s["model"] = d.get("productname") or d.get("modelname") or ""
        s["firmware"] = d.get("firmwareversion", "")
        s["serial"] = d.get("serialnumber", "")
        s["api"] = d.get("apiversion", "")
        s["settings"] = settings(cam)
        try:
            s["storage"] = flat(call(cam, "GET", CCAPI + "/devicestatus/storage"))
        except Refused:
            pass
        try:
            s["battery"] = flat(call(cam, "GET", CCAPI + "/devicestatus/battery"))
        except Refused:
            pass
    except Refused as e:
        s["error"] = str(e)
        where = cam[2].split("//")[-1]
        if looked:
            if heard:
                s["error"] = "המצלמה נמצאה בכתובת %s, אבל ענתה בשגיאה (%s). מנסים שוב בעוד רגע." % (where, e)
        elif LAN == "here" and not asked:
            s["error"] = (("הכתובת %s ענתה בשגיאה (%s): המצלמה עסוקה, או שזה כבר מכשיר אחר." % (where, e) if heard
                           else "המצלמה לא עונה בכתובת %s." % where if where else "עוד לא נקבעה מצלמה.")
                          + " לוחצים «חפש ברשת», או כותבים את הכתובת שהמצלמה מראה על המסך שלה.")
        elif LAN == "here" and not lan():
            s["error"] = "הטלפון לא ברשת Wi-Fi שאפשר לחפש בה. מחברים אותו לרשת של המצלמה, או כותבים את הכתובת שהיא מראה."
        elif asked and not LAN and not heard:
            s["error"] = "לא ידועה הרשת של הלשכה, ולכן אין איפה לחפש. כותבים את הכתובת שהמצלמה מראה על המסך שלה."
        elif LAN:
            s["found"] = found = find(fresh=asked)
            if found and found[0]["door"] == "ccapi":      # it moved: its new address is kept, as if set on the screen
                try:
                    remember(found[0]["address"], cam[1])
                except OSError:
                    pass
                return status((cam[0], cam[1], base(found[0]["address"])), looked=True)
            if found:
                s["error"] = ("המצלמה נמצאה ברשת בכתובת %s, בדלת PTP/IP (EOS Utility / Camera Connect) — "
                              "היישום מדבר כרגע רק CCAPI" % found[0]["address"])
            else:
                # the camera's own menu words in an LTR isolate (U+2066…U+2069): inside a Hebrew line the arrows and
                # the English otherwise come out in reverse order (seen at 375 px, 2026-12-05)
                s["error"] = ("אף מצלמה לא עונה ברשת (%s): המצלמה כבויה או לא על ה-Wi-Fi הזה. בתפריט המצלמה: "
                              "⁦Menu → Wi-Fi function → Remote control (EOS Utility)⁩, ואז בוחרים את הרשת הזאת" % lan())
    return s


def card_dirs(cam):
    """(card, directory) pairs the camera holds, asked rather than guessed — ver100 names the cards card1…"""
    dirs = []
    for card in ("card1", "card2", "card0"):
        try:
            ls = call(cam, "GET", CCAPI + "/contents/" + card + "?kind=dir")
        except Refused:
            continue
        dirs += [(card, d) for d in re.findall(r"[A-Za-z0-9_\-]+", ls) if d.upper().startswith("1")]
        if dirs:
            break
    return dirs or [("card1", "100CANON")]


def newest_on_card(cam):
    """The card's newest picture — the one a shot just made lands as."""
    names = []
    for card, folder in card_dirs(cam):
        try:
            ls = call(cam, "GET", CCAPI + "/contents/%s/%s?kind=number" % (card, folder))
        except Refused:
            continue
        names += [(card, folder, n) for n in re.findall(r"[A-Za-z0-9_\-]+\.JPE?G", ls, re.I)]
    return names[-1] if names else (None, None, None)


def shoot(cam):
    """Take one photograph: ask the camera to shoot, then file the picture where the office keeps them."""
    try:
        call(cam, "POST", CCAPI + "/shooting/control/shutterbutton", {"af": True, "afDrive": True}, timeout=30)
        time.sleep(0.5)
        call(cam, "POST", CCAPI + "/shooting/control/shutterbutton", {"af": False, "afDrive": True}, timeout=30)
    except Refused as e:
        raise Refused("the camera did not shoot: %s" % e)
    for _ in range(14):
        time.sleep(0.8)
        card, folder, name = newest_on_card(cam)
        if not name:
            continue
        try:
            data = call(cam, "GET", CCAPI + "/contents/%s/%s/%s" % (card, folder, name), raw=True, timeout=90)
        except Refused:
            continue
        if data[:2] != b"\xff\xd8":
            continue
        path = to_drive(name, data) if DRIVE else ""     # no «קבצים» here: it stays on the camera's card, and that is said
        return {"file": name, "drive": path, "bytes": len(data),
                "preview": "data:image/jpeg;base64," + base64.b64encode(data).decode()}
    raise Refused("the camera shot, but the picture did not reach the card in time")


class H(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def js(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False), "application/json")

    def body(self):
        n = int(self.headers.get("content-length") or 0)
        return self.rfile.read(n) if n else b""

    def do_HEAD(self):
        return self.do_GET()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        if p == "/healthz":
            return self.js({"ok": True})
        if p == "/api/cameras":
            return self.js({"cameras": [{"id": c[0], "name": c[1], "url": c[2]} for c in cameras()]})
        if p == "/api/status":
            return self.js(status(pick(q.get("id", [""])[0]) or ("camera1", "מצלמה", ""), asked="find" in q))
        if p == "/api/liveview":
            cam = pick(q.get("id", [""])[0])
            if not cam:
                return self.js({"error": "עוד לא נקבעה מצלמה"}, 400)
            try:
                call(cam, "POST", CCAPI + "/shooting/liveview", {"camera": "idle", "liveviewsize": "medium"})
                data = call(cam, "GET", CCAPI + "/shooting/liveview/flipdetail?kind=image", raw=True)
                if data[:2] != b"\xff\xd8":
                    raise Refused("המצלמה לא שלחה תמונה")
                return self.send(200, data, "image/jpeg")
            except Refused as e:
                return self.js({"error": str(e)}, 502)
        if p == "/api/probe":
            addr = q.get("addr", [""])[0].strip()
            if not addr:
                return self.js({"error": "צריך כתובת"}, 400)
            cam = ("probe", "probe", base(addr))
            try:
                return self.js({"url": cam[2], "device": flat(call(cam, "GET", CCAPI + "/deviceinformation"))})
            except Refused as e:
                return self.js({"error": str(e)}, 502)
        if re.match(r"^/live/?$", p):
            # the live view is a place of its own (gate G83): `/live` hands the page, which starts the camera from
            # the path. The page's own state is in the address; nothing else about it lives on the server.
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        try:
            req = json.loads(self.body() or b"{}")
        except ValueError:
            req = {}
        cam = pick(req.get("id") or q.get("id", [""])[0])
        if p == "/api/cameras/set":
            url = (req.get("url") or "").strip()
            name = (req.get("name") or "מצלמה").strip()
            if not url:
                return self.js({"error": "צריך כתובת"}, 400)
            try:
                item = remember(url, name)
            except OSError as e:
                return self.js({"error": "לא ניתן לשמור (%s)" % e}, 500)
            return self.js({"ok": True, "cameras": item["cameras"]})
        if p == "/api/shoot":
            if not cam:
                return self.js({"error": "עוד לא נקבעה מצלמה"}, 400)
            try:
                return self.js(shoot(cam))
            except Refused as e:
                return self.js({"error": str(e)}, 502)
        if p == "/api/setting":
            if not cam:
                return self.js({"error": "עוד לא נקבעה מצלמה"}, 400)
            key, value = req.get("key", ""), req.get("value", "")
            if key not in ("av", "tv", "iso", "wb"):
                return self.js({"error": "הגדרה לא מוכרת"}, 400)
            try:
                call(cam, "PUT", CCAPI + "/shooting/settings/" + key, {key: value})
                return self.js({"ok": True, "key": key, "value": value})
            except Refused as e:
                return self.js({"error": str(e)}, 502)
        if p == "/api/af":
            if not cam:
                return self.js({"error": "עוד לא נקבעה מצלמה"}, 400)
            try:
                call(cam, "POST", CCAPI + "/shooting/control/shutterbutton", {"af": True, "afDrive": True})
                return self.js({"ok": True})
            except Refused as e:
                return self.js({"error": str(e)}, 502)
        return self.js({"error": "not found"}, 404)

    def log_message(self, *a):
        pass


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    print("cameras on :%d (%d camera(s) set)" % (PORT, len(cameras())), flush=True)
    S(("0.0.0.0", PORT), H).serve_forever()
