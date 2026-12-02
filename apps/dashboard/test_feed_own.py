"""own_machine: a linked office that lends no Computers app is read through THIS office's own connection to its machine
(msg 2298). Run: python3 apps/dashboard/test_feed_own.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import feed  # noqa: E402

FLEET = [
    {"id": "computer_local-local", "host": "172.18.0.1", "builtin": True},
    {"id": "computer_ssh-exf", "host": "93.184.216.5"},
    {"id": "computer_ssh-lent", "host": "9.9.9.9", "shared": True},
    {"id": "computer_ssh-named", "host": "box.example.org"},
]


class OwnMachine(unittest.TestCase):
    def test_the_address_the_endpoint_resolves_to(self):
        real = feed.socket.gethostbyname
        feed.socket.gethostbyname = lambda name: {"link.exf.example": "93.184.216.5"}[name]
        try:
            self.assertEqual(feed.own_machine("link.exf.example", FLEET), "computer_ssh-exf")
        finally:
            feed.socket.gethostbyname = real

    def test_the_endpoint_by_its_own_name(self):
        self.assertEqual(feed.own_machine("box.example.org", FLEET), "computer_ssh-named")

    def test_never_a_lent_machine_nor_the_built_in_one(self):
        self.assertEqual(feed.own_machine("9.9.9.9", FLEET), "")
        self.assertEqual(feed.own_machine("172.18.0.1", FLEET), "")

    def test_no_match_no_endpoint_no_fleet(self):
        self.assertEqual(feed.own_machine("10.0.0.7", FLEET), "")
        self.assertEqual(feed.own_machine("", FLEET), "")
        self.assertEqual(feed.own_machine("93.184.216.5", {"_error": "HTTP 502"}), "")


if __name__ == "__main__":
    unittest.main()
