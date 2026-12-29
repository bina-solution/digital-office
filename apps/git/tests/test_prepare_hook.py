"""hooks/prepare when the forge does not start: the reason is said, and nothing waits for it (DGO-4269).

The registry had deleted the pinned image, so `up` failed at once — and the hook still asked the forge's health 30 times,
4 seconds apart, on every `dgo run`. The hook runs here as it is, beside a lib.sh of stubs that count what it did."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "hooks" / "prepare"

LIB = r"""
say() { echo "$*"; }; cn() { echo "$1-x"; }; cy= cr= cg= c0=; DN=x
running() { [ -e "$T/up" ]; }
sleep() { echo . >> "$T/sleeps"; }
dcx() {
  echo "$*" >> "$T/calls"
  case "$1" in
    up) [ -z "${UP_SAYS:-}" ] || printf '%s\n\n' "$UP_SAYS" >&2
        [ -n "${COMES_UP:-}" ] && touch "$T/up"
        [ -z "${UP_SAYS:-}" ] ;;
    exec) [ -e "$T/up" ] ;;
  esac
}
"""


class ForgeDoesNotStart(unittest.TestCase):
    def setUp(self):
        self.t = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t)
        (self.t / "apps/git/hooks").mkdir(parents=True)
        (self.t / "scripts").mkdir()
        shutil.copy(HOOK, self.t / "apps/git/hooks/prepare")
        (self.t / "scripts/lib.sh").write_text(LIB)

    def run_hook(self, **env):
        r = subprocess.run(["bash", str(self.t / "apps/git/hooks/prepare")], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "T": str(self.t), **env})
        count = lambda f, w: (self.t / f).read_text().count(w) if (self.t / f).exists() else 0
        return r.returncode, r.stdout, count("sleeps", "."), count("calls", "healthz")

    def test_a_failed_start_says_why_and_is_not_waited_for(self):
        rc, out, sleeps, asked = self.run_hook(UP_SAYS="forge Pulling\nError response from daemon: manifest unknown")
        self.assertEqual((rc, sleeps, asked), (0, 0, 0))
        self.assertIn("did not start", out)
        self.assertIn("Error response from daemon: manifest unknown", out)

    def test_a_value_of_the_settings_file_is_not_repeated(self):
        _, out, _, _ = self.run_hook(UP_SAYS='failed to read /x/.env: line 4: unterminated quoted value "madeup-value')
        self.assertIn("did not start", out)
        self.assertNotIn("madeup-value", out)

    def test_an_up_that_failed_on_something_else_still_goes_on(self):
        rc, out, _, asked = self.run_hook(UP_SAYS="a warning, and exit 1", COMES_UP="1")
        self.assertEqual(rc, 0)
        self.assertNotIn("did not start", out)
        self.assertGreater(asked, 0)

    def test_a_forge_that_starts_is_asked_for_its_health(self):
        rc, out, sleeps, asked = self.run_hook(COMES_UP="1")
        self.assertEqual((rc, sleeps), (0, 0))
        self.assertGreater(asked, 0)


if __name__ == "__main__":
    unittest.main()
