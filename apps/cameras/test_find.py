#!/usr/bin/env python3
"""The office finds its camera on the home network by the doors it opens (server.find, DGO-2812), against stand-ins on
127.0.0.1 — a CCAPI camera, an 8080 that is not a camera, and a PTP/IP door:
    python3 apps/cameras/test_find.py
2026-12-05: the app was set to 192.168.1.2, a network the HP's home does not have, and the EOS 77D's address comes from
the home router — a set address goes stale, so a person would have had to read it off the camera and type it."""
import http.server
import os
import socket
import sys
import tempfile
import threading
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core"))
os.environ["CAMERAS_DATA"] = tempfile.mkdtemp()
import server  # noqa: E402


def serve(answers):
    """An HTTP stand-in on a free port: path → (code, body)."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = answers.get(self.path, (404, b"no"))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, s.server_address[1]


CAMERA = {"/ccapi": (200, b'{"ver100": [{"path": "/ccapi/ver100/deviceinformation"}]}'),
          "/ccapi/ver100/deviceinformation": (200, b"<r><productname>Canon EOS 77D</productname></r>")}


class Find(unittest.TestCase):
    def setUp(self):
        self.cam, self.cam_port = serve(CAMERA)
        # a router's page that answers /ccapi with 200 too: an answer without CCAPI's "ver100" is not a camera
        self.page, self.page_port = serve({"/": (200, b"<html>router</html>"), "/ccapi": (200, b"<html>server1</html>")})
        self.junk = socket.socket()                       # a port that speaks no HTTP: bytes, then close
        self.junk.bind(("127.0.0.1", 0))
        self.junk.listen(4)
        self.junk_port = self.junk.getsockname()[1]

        def babble():
            while True:
                try:
                    c, _ = self.junk.accept()
                except OSError:
                    return
                c.sendall(b"\x00\x01garbage\r\n\r\n")
                c.close()
        threading.Thread(target=babble, daemon=True).start()
        self.ptp = socket.socket()
        self.ptp.bind(("127.0.0.1", 0))
        self.ptp.listen(4)
        self.ptp_port = self.ptp.getsockname()[1]
        server._found[:] = [0.0, None]

    def tearDown(self):
        for s in (self.cam, self.page):
            s.shutdown()
            s.server_close()
        self.ptp.close()
        self.junk.close()

    def test_the_camera_is_found_by_its_doors_and_a_router_page_is_not_a_camera(self):
        found = server.find("127.0.0.1/32", {self.page_port: "ccapi", self.junk_port: "ccapi", self.cam_port: "ccapi",
                                             self.ptp_port: "ptpip"})
        self.assertEqual(found, [{"address": "127.0.0.1:%d" % self.cam_port, "door": "ccapi"},
                                 {"address": "127.0.0.1:%d" % self.ptp_port, "door": "ptpip"}])

    def test_the_home_network_is_the_24_of_the_offices_own_lan_address(self):
        self.assertEqual(server.home_lan("192.168.16.101"), "192.168.16.0/24")      # the HP's, as `dgo run` wrote it
        self.assertEqual(server.home_lan("192.168.16.101:51830"), "192.168.16.0/24")
        for not_home in ("", "vps1.example.com", "203.0.113.7", "127.0.0.1", "fe80::1"):
            self.assertEqual(server.home_lan(not_home), "", not_home)

    def test_no_network_declared_looks_nowhere_and_a_world_sized_one_is_refused(self):
        self.assertEqual(server.find("", {self.cam_port: "ccapi"}), [])
        self.assertEqual(server.find("10.0.0.0/8", {self.cam_port: "ccapi"}), [])

    def test_a_camera_that_moved_is_found_kept_and_answered(self):
        old = ("camera1", "Canon EOS 77D", "http://127.0.0.1:1")         # nothing answers there
        with unittest.mock.patch.object(server, "LAN", "127.0.0.1/32"), \
                unittest.mock.patch.object(server, "DOORS", {self.cam_port: "ccapi"}):
            s = server.status(old)
        self.assertTrue(s["reachable"])
        self.assertEqual(s["model"], "Canon EOS 77D")
        self.assertEqual(server.cameras()[0][2], "http://127.0.0.1:%d" % self.cam_port)   # kept for the next call

    def test_a_ptpip_camera_is_named_with_its_address_not_called_unreachable(self):
        with unittest.mock.patch.object(server, "LAN", "127.0.0.1/32"), \
                unittest.mock.patch.object(server, "DOORS", {self.ptp_port: "ptpip"}):
            s = server.status(("camera1", "Canon EOS 77D", "http://127.0.0.1:1"))
        self.assertFalse(s["reachable"])
        self.assertIn("127.0.0.1:%d" % self.ptp_port, s["error"])
        self.assertIn("PTP/IP", s["error"])

    def test_nothing_on_the_network_says_what_to_do_on_the_camera(self):
        with unittest.mock.patch.object(server, "LAN", "127.0.0.1/32"), \
                unittest.mock.patch.object(server, "DOORS", {1: "ptpip"}):
            s = server.status(("camera1", "Canon EOS 77D", "http://127.0.0.1:1"))
        self.assertFalse(s["reachable"])
        self.assertIn("Wi-Fi", s["error"])
        self.assertEqual(s["found"], [])

    def test_a_new_office_has_no_camera_of_anybody_and_finds_its_own(self):
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(server, "DATA", d), \
                unittest.mock.patch.object(server, "DOORS", {self.cam_port: "ccapi"}):
            self.assertEqual(server.cameras(), [])
            none = ("camera1", "מצלמה", "")
            self.assertIn("עוד לא נקבעה", server.status(none)["error"])
            with unittest.mock.patch.object(server, "LAN", "127.0.0.1/32"):
                self.assertTrue(server.status(none)["reachable"])

    def test_a_phone_looks_through_a_network_only_when_asked(self):
        none = ("camera1", "מצלמה", "")
        with unittest.mock.patch.object(server, "LAN", "here"), \
                unittest.mock.patch.object(server, "lan", lambda: "127.0.0.1/32"), \
                unittest.mock.patch.object(server, "DOORS", {self.cam_port: "ccapi"}):
            s = server.status(none)
            self.assertIn("חפש ברשת", s["error"])
            self.assertNotIn("found", s)
            self.assertTrue(server.status(none, asked=True)["reachable"])
        with unittest.mock.patch.object(server, "LAN", "here"), unittest.mock.patch.object(server, "lan", lambda: ""):
            self.assertIn("Wi-Fi", server.status(none, asked=True)["error"])

    def test_a_camera_that_is_there_and_busy_is_not_said_to_be_silent(self):
        busy, port = serve({"/ccapi": CAMERA["/ccapi"], "/ccapi/ver100/deviceinformation": (503, b"busy")})
        try:
            with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(server, "DATA", d), \
                    unittest.mock.patch.object(server, "LAN", "here"), \
                    unittest.mock.patch.object(server, "lan", lambda: "127.0.0.1/32"), \
                    unittest.mock.patch.object(server, "DOORS", {port: "ccapi"}):
                asked = server.status(("camera1", "מצלמה", ""), asked=True)["error"]
                self.assertIn("נמצאה בכתובת 127.0.0.1:%d" % port, asked)
                self.assertIn("503", asked)
                self.assertNotIn("חפש ברשת", asked)
                self.assertIn("503", server.status(("camera1", "מצלמה", "http://127.0.0.1:%d" % port))["error"])
        finally:
            busy.shutdown()
            busy.server_close()

    def test_a_phone_on_a_carriers_network_looks_nowhere(self):
        for mine, want in (("192.168.7.9", "192.168.7.0/24"), ("10.41.7.9", ""), ("100.80.1.2", "")):
            sock = unittest.mock.MagicMock()
            sock.__enter__.return_value.getsockname.return_value = (mine, 1)
            with unittest.mock.patch.object(server, "LAN", "here"), \
                    unittest.mock.patch.object(server.socket, "socket", return_value=sock):
                self.assertEqual(server.lan(), want)

    def test_an_office_whose_network_is_not_known_is_told_that(self):
        with unittest.mock.patch.object(server, "LAN", ""):
            self.assertIn("לא ידועה הרשת", server.status(("camera1", "מצלמה", ""), asked=True)["error"])

    def test_with_no_files_app_a_picture_stays_on_the_card_and_is_shown(self):
        jpeg = b"\xff\xd8picture"
        with unittest.mock.patch.object(server, "DRIVE", ""), unittest.mock.patch.object(server.time, "sleep"), \
                unittest.mock.patch.object(server, "newest_on_card", lambda cam: ("card1", "100CANON", "IMG_1.JPG")), \
                unittest.mock.patch.object(server, "call", lambda cam, method, path, body=None, raw=False, timeout=None: jpeg if raw else ""):
            got = server.shoot(("camera1", "מצלמה", "http://127.0.0.1:1"))
        self.assertEqual((got["file"], got["drive"], got["bytes"]), ("IMG_1.JPG", "", len(jpeg)))


if __name__ == "__main__":
    unittest.main(verbosity=1)
