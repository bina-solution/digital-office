#!/usr/bin/env python3
"""test_migrate — an office whose agent ran as bina-ds moves to azaria (DGO-4070): hooks/migrate on throwaway trees.

    python3 apps/azaria/test_migrate.py      (G72 runs it; needs bash, python3 with yaml, no engine and no office)

`docker` is a small stand-in that keeps containers and volumes in a folder, and runs carry-home.sh for real on two
folders: what is asserted is what an office would find — its port in .env, its conversations in azaria's home, the old
containers gone and their volume whole, the state written only once azaria is up.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DOCKER = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
R = os.environ["FAKE_ENGINE"]; P = os.path.join(R, "containers.json")
C = json.load(open(P)); a = sys.argv[1:]
def save(): json.dump(C, open(P, "w"))
def vol(n): return os.path.join(R, "volumes", n)
def find(x): return next((c for c in C if x in (c["id"], c["name"])), None)
open(os.path.join(R, "log"), "a").write(" ".join(a[:2]) + "\n")
if a[0] == "info": sys.exit(0)
if a[0] == "stop" and os.environ.get("FAKE_STUCK") in a: print("cannot stop", file=sys.stderr)
if a[0] == "ps":
    f = [a[i + 1] for i, x in enumerate(a) if x == "--filter"]; every = any(x.startswith("-a") for x in a)
    for c in C:
        if not every and c["state"] != "running": continue
        ok = True
        for x in f:
            k, _, v = x.partition("=")
            if k == "label":
                n, _, w = v.partition("=")
                ok &= {"com.docker.compose.project": c["project"], "com.docker.compose.service": c["service"]}.get(n) == w
            if k == "name": ok &= c["name"] == v.strip("^$")
        if ok: print(c["id"])
elif a[0] == "inspect":
    c = find(a[-1])
    if not c: sys.exit(1)
    if ".State.Running" in a[2]: print("/" + c["name"] if c["state"] == "running" else "")
    else: print(c["image"] if ".Image" in a[2] else c.get("health", ""))
elif a[:2] == ["image", "inspect"]: sys.exit(0 if os.path.exists(os.path.join(R, "image")) else 1)
elif a[:2] == ["volume", "inspect"]: sys.exit(0 if os.path.isdir(vol(a[2])) else 1)
elif a[:2] == ["volume", "create"]: os.makedirs(vol(a[-1]), exist_ok=True)
elif a[0] in ("stop", "start"):
    stuck = os.environ.get("FAKE_STUCK") if a[0] == "stop" else None
    for x in filter(lambda x: find(x) and x != stuck, a[1:]):                      # one that is not here is an error, and the others are done all the same
        if a[0] == "start" or find(x)["state"] == "running": find(x)["state"] = "running" if a[0] == "start" else "exited"
    save(); sys.exit(0 if all(map(find, a[1:])) and stuck not in a else 1)
elif a[0] == "rm":
    C = [c for c in C if c["id"] not in a[2:]]; save()
elif a[0] == "run":
    m = {v.split(":")[1]: v.split(":")[0] for i, v in enumerate(a) if a[i - 1] == "-v"}
    s = open(m["/carry-home.sh"]).read().replace("/src", vol(m["/src"])).replace("/dst", vol(m["/dst"]))
    if os.environ.get("FAKE_FREE"): s = s.replace("df -Pk", "fakedf")
    if os.environ.get("FAKE_BREAK") and a[-1] == "carry": s = s.replace("-xpf -", "-xpf - --exclude=b", 1)   # one file short
    pre = 'fakedf() { printf "h\\nd 1 1 %s 1 /\\n" "$FAKE_FREE"; }\n'
    sys.exit(subprocess.run(["sh", "-c", pre + s, "carry-home.sh", a[-1]]).returncode)
'''


class Migrate(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="azaria-migrate-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo, self.engine = os.path.join(self.root, "office"), os.path.join(self.root, "engine")
        for d in ("apps/azaria/hooks", "scripts", "platform/manager"):
            os.makedirs(os.path.join(self.repo, d))
        for f in ("apps/azaria/hooks/migrate", "apps/azaria/carry-home.sh", "scripts/lib.sh"):
            shutil.copy(os.path.join(REPO, f), os.path.join(self.repo, f))
        for f in os.listdir(os.path.join(REPO, "platform/manager")):
            if f.endswith(".py") and not f.startswith("test_"):
                shutil.copy(os.path.join(REPO, "platform/manager", f), os.path.join(self.repo, "platform/manager"))
        os.makedirs(os.path.join(self.root, "bin")); os.makedirs(os.path.join(self.engine, "volumes"))
        fake = os.path.join(self.root, "bin", "docker")
        Path(fake).write_text(DOCKER); os.chmod(fake, 0o755)
        self.env("DEPLOYMENT_NAME=test\nBINA_DS_AGENT_BIND=127.0.0.1\nBINA_DS_AGENT_PORT=3081\n")
        self.state("  bina-ds: { state: enabled, by: cli }\n  drive: { state: enabled, by: user }\n")
        self.old = self.volume("t_bina_ds_home", {"sessions/--office--/a": "one", "sessions/--office--/b": "two", ".credentials.yaml": "old",
                                                  "attachments/p.png": "p", "profiles/bina/cordis.patch.yml": "mine", "claude-archive/big": "x", "default-engine.json": "claude",
                                                  "api-token": "old-token"}, age=5000)
        self.containers(old="running", new="created")
        self.dc()

    def path(self, *p):
        return os.path.join(self.repo, *p)

    def env(self, text):
        Path(self.path(".env")).write_text(text)

    def state(self, apps):
        Path(self.path("platform.state.yaml")).write_text("schema_version: 1\napps:\n" + apps)

    def volume(self, name, files, age=0):
        base = os.path.join(self.engine, "volumes", name)
        os.makedirs(base, exist_ok=True)
        for f, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(base, f)), exist_ok=True)
            Path(base, f).write_text(text)
            os.utime(os.path.join(base, f), (time.time() - age,) * 2)
        return base

    def containers(self, old="", new="", health=""):
        rows = [{"id": "x1", "name": "bina-ds-other", "project": "other", "service": "bina-ds", "state": "running", "image": "i"}]
        if old:
            rows += [{"id": "o1", "name": "bina-ds-test", "project": "t", "service": "bina-ds", "state": old, "image": "i"},
                     {"id": "o2", "name": "bina-ds-llm-routes-test", "project": "t", "service": "bina-ds-llm-routes", "state": old, "image": "i"}]
        if new:
            rows.append({"id": "n1", "name": "azaria-test", "project": "t", "service": "azaria", "state": new, "image": "i", "health": health})
        Path(self.engine, "containers.json").write_text(json.dumps(rows))

    def run_it(self, **extra):
        env = {**os.environ, "PATH": os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"], "FAKE_ENGINE": self.engine,
               "COMPOSE_PROJECT_NAME": "t", **extra}
        r = subprocess.run(["bash", self.path("apps/azaria/hooks/migrate")], cwd=self.repo, env=env, capture_output=True, text=True, timeout=300)
        self.said = r.stdout + r.stderr
        return r.returncode

    def there(self):
        return {c["name"]: c["state"] for c in json.loads(Path(self.engine, "containers.json").read_text())}

    def kept(self, f):
        """What gave way: `.before-carry/<when>/<file>`, the latest."""
        base = Path(self.engine, "volumes", "t_azaria_home", ".before-carry")
        found = sorted(p for p in base.glob("*/" + f)) if base.is_dir() else []
        return found[-1].read_text() if found else None

    def new(self, f):
        p = os.path.join(self.engine, "volumes", "t_azaria_home", f)
        return Path(p).read_text() if os.path.isfile(p) else None

    def written(self):
        return Path(self.path("platform.state.yaml")).read_text()

    def test_the_conversations_come_and_the_old_container_goes(self):
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/a"), self.new("sessions/--office--/b")), ("one", "two"))
        self.assertEqual((self.new(".credentials.yaml"), self.new("profiles/bina/cordis.patch.yml"), self.new("attachments/p.png")), ("old", "mine", "p"))
        self.assertEqual(self.new("default-engine.json"), "claude", "the engine the office chose")
        self.assertEqual((self.new("claude-archive/big"), self.new("api-token")), (None, None), "what the agent does not read, and the app's own token, stay")
        self.assertEqual(self.there(), {"bina-ds-other": "running", "azaria-test": "running", "azaria-llm-routes-test": "running"},
                         "its own old containers alone are removed, and azaria starts")
        self.assertTrue(os.path.isfile(os.path.join(self.old, "sessions/--office--/a")), "the old volume is whole")
        self.assertIn("bina-ds: { state: enabled", self.written(), "azaria is not up yet: a take that fails must find the old line")

    def test_the_state_is_written_once_azaria_is_up_and_a_second_run_changes_nothing(self):
        self.run_it()
        self.containers(new="running", health="healthy")
        Path(self.engine, "volumes/t_azaria_home/sessions/--office--/a").write_text("went on")
        self.assertEqual(self.run_it(), 0, self.said)
        import yaml
        apps = yaml.safe_load(self.written())["apps"]
        self.assertEqual((apps["azaria"]["state"], apps["bina-ds"]["state"], apps["drive"]["state"]), ("enabled", "disabled", "enabled"))
        before = self.written()
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.written(), self.new("sessions/--office--/a"), self.said.strip()), (before, "went on", ""))

    def test_a_home_with_conversations_of_its_own_keeps_them_and_gets_the_others(self):
        self.volume("t_azaria_home", {"sessions/--office--/a": "azaria's", ".credentials.yaml": "azaria's"})
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/a"), self.new("sessions/--office--/b"), self.new(".credentials.yaml")), ("azaria's", "two", "azaria's"))
        self.assertIn("azaria's own stay, being newer: .credentials.yaml", self.said)
        self.assertIsNone(self.kept("sessions/--office--/a"), "nothing of azaria's gave way")

    def test_what_the_old_agent_wrote_after_a_rollback_comes_too(self):
        """An update taken, rolled back, and taken again: the marker is there, and days of conversations after it."""
        self.run_it()
        new = os.path.join(self.engine, "volumes/t_azaria_home/sessions/--office--")
        os.remove(os.path.join(new, "b"))                                       # deleted in azaria: does not come back
        self.volume("t_bina_ds_home", {"sessions/--office--/a": "one, and on", "sessions/--office--/c": "three"}, age=-60)
        self.containers(old="running", new="exited")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/a"), self.new("sessions/--office--/b"), self.new("sessions/--office--/c")), ("one, and on", None, "three"))
        self.assertEqual(self.kept("sessions/--office--/a"), "one", "what gave way is kept")
        self.assertNotIn("bina-ds-test", self.there())
        self.assertEqual(self.new(".carrying-from-bina-ds/sessions/--office--/a"), None, "nothing is left aside")

    def test_an_azaria_that_runs_empty_gets_them_and_goes_on(self):
        self.containers(old="created", new="running", health="healthy")
        self.volume("t_azaria_home", {".credentials.yaml": "fresh"})
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/a"), self.new(".credentials.yaml"), self.kept(".credentials.yaml")), ("one", "old", "fresh"))
        self.assertEqual(self.there()["azaria-test"], "running")

    def test_the_port_an_office_chose_goes_with_it(self):
        self.env("DEPLOYMENT_NAME=test\nBINA_DS_AGENT_BIND=127.0.0.1\nBINA_DS_AGENT_PORT=13081\nBINA_DS_CPUS=4\n")
        self.assertEqual(self.run_it(), 0, self.said)
        env = Path(self.path(".env")).read_text()
        self.assertIn("\nAZARIA_AGENT_PORT=13081", env)
        self.assertIn("\nAZARIA_CPUS=4", env)
        self.assertNotIn("AZARIA_AGENT_BIND", env, "the default is azaria's own")

    def test_a_copy_that_breaks_leaves_the_old_agent_running_and_is_done_again(self):
        self.assertEqual(self.run_it(FAKE_BREAK="1"), 1)
        self.assertEqual(self.there(), {"bina-ds-other": "running", "bina-ds-test": "running", "bina-ds-llm-routes-test": "running", "azaria-test": "created"})
        self.assertIn("NOT carried", self.said)
        self.assertIsNone(self.new("sessions/--office--/a"), "a copy that is not whole puts nothing in azaria's home")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/b"), self.new("attachments/p.png")), ("two", "p"))

    def dc(self, build="exit 0", up="", after="", services="azaria $(seq 1 90000)"):
        """scripts/dc: `up` puts azaria in the engine, starts it (over one that was made and never started) and it is
        healthy, as a real one can be by the time `up` returns. It lists more services than a pipe holds, azaria first."""
        Path(self.path("scripts/dc")).write_text(f"""#!/usr/bin/env bash
echo "dc $*" >> '{self.engine}/log'
case "$1" in config) printf '%s\\n' {services} ;; pull) exit 1 ;; build) {build} ;; up) {up}
python3 - <<'PY'
import json
p = '{self.engine}/containers.json'; c = [x for x in json.load(open(p)) if not x["name"].startswith("azaria")]
c += [dict(id="n" + s, name=s + "-test", project="t", service=s, state="running", image="new", health="healthy") for s in ("azaria", "azaria-llm-routes")]
json.dump(c, open(p, "w"))
PY
{after} ;; esac
""")
        os.chmod(self.path("scripts/dc"), 0o755)

    def log(self):
        return Path(self.engine, "log").read_text().splitlines()

    def test_the_new_agent_works_before_the_old_one_is_removed_and_the_runs_own_up(self):
        """On a small server the run's `up` comes after every image is built, one at a time (DGO-4086)."""
        self.containers(old="running")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual(self.there(), {"bina-ds-other": "running", "azaria-test": "running", "azaria-llm-routes-test": "running"})
        log = self.log()
        first = lambda word: next(i for i, x in enumerate(log) if x.startswith(word))
        self.assertLess(first("dc build azaria"), first("stop"), "the old agent works while the image is made")
        last_stop = max(i for i, x in enumerate(log) if x.startswith("stop"))
        self.assertLess(last_stop, first("dc up -d --no-deps --no-build --wait --wait-timeout 300 azaria azaria-llm-routes"))
        self.assertLess(first("dc up"), first("rm -f"))

    def test_an_image_another_take_left_is_not_this_versions(self):
        """EXW, 2026-12-23: v0.4.5's azaria was here, made by a take that was rolled back."""
        Path(self.engine, "image").touch()
        self.containers(old="running")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertIn("dc build azaria", self.log())

    def test_an_azaria_that_does_not_start_gives_the_old_agent_back(self):
        for how in ({"up": "exit 1"}, {"after": "exit 1"}):          # nothing of it started; and it did, and `up` still failed
            self.dc(**how)
            self.assertEqual(self.run_it(), 1)
            there = self.there()
            self.assertEqual((there["bina-ds-test"], there["bina-ds-llm-routes-test"]), ("running", "running"), self.said)
            self.assertNotEqual(there["azaria-test"], "running", "the port is the old agent's")
        self.assertIn("bina-ds: { state: enabled", self.written())
        self.dc()
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertNotIn("bina-ds-test", self.there())
        self.assertEqual(self.new("sessions/--office--/a"), "one")

    def test_the_run_that_starts_azaria_does_not_write_the_state(self):
        """It may still fail and be rolled back: the version before reads this same file, and must find its agent on."""
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertIn("bina-ds: { state: enabled", self.written())
        self.assertEqual(self.run_it(), 0, self.said)                                   # a later bring-up writes it
        self.assertRegex(self.written(), r"(?m)^  azaria: +\{ state: enabled")

    def test_an_old_agent_that_cannot_be_stopped_works_on(self):
        for stuck in ("bina-ds-llm-routes-test", "o2"):         # by name while the home is copied; by id before azaria starts
            self.assertEqual(self.run_it(FAKE_STUCK=stuck), 1, self.said)
            self.assertEqual((self.there()["bina-ds-test"], self.there()["bina-ds-llm-routes-test"]), ("running", "running"), self.said)
            self.assertFalse([x for x in self.log() if x.startswith("dc up")])
            self.volume("t_azaria_home", {"sessions/--office--/a": "one", "sessions/--office--/b": "two"})

    def test_an_old_agent_that_was_stopped_is_not_started_by_a_failure(self):
        self.containers(old="exited")
        self.dc(up="exit 1")
        self.assertEqual(self.run_it(), 1)
        self.assertEqual(self.there()["bina-ds-test"], "exited")

    def test_nothing_is_stopped_where_azaria_is_not_compiled(self):
        self.dc(services="drive bina-ds")
        self.assertEqual(self.run_it(), 1)
        self.assertEqual(self.there()["bina-ds-test"], "running")
        self.assertFalse([x for x in self.log() if x.startswith(("stop", "dc build", "dc up"))])

    def test_the_old_agent_works_until_the_new_one_has_an_image(self):
        self.containers(old="running")
        self.dc("exit 1")
        self.assertEqual(self.run_it(), 1)
        self.assertEqual((self.there()["bina-ds-test"], self.new("sessions/--office--/a")), ("running", None), self.said)
        self.dc(f"touch '{self.engine}/image'")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual(("bina-ds-test" in self.there(), self.new("sessions/--office--/a")), (False, "one"))

    def test_the_updater_reads_the_old_app_as_retired(self):
        """The updater that takes this version is the OLD one: a service gone after an update is the update's fault,
        unless its own diff takes the line `  <service>:` out of a compose file (scripts/follow.sh retired()). The old
        app's file leaves the tree whole, so both lines are in that diff — with the comment 77b224344 gave them, too — and
        no compose file may bring one back."""
        retired = re.search(r'grep -qE "(\^-  \$\{1.*?)" <<<', Path(REPO, "scripts/follow.sh").read_text(encoding="utf-8")).group(1)
        for key in ("bina-ds", "bina-ds-llm-routes"):
            pattern = retired.replace("${1//./\\\\.}", key).replace("\\$", "$")
            for line in (f"-  {key}:", f"-  {key}:   # retired for azaria"):
                self.assertEqual(subprocess.run(["grep", "-qE", pattern], input=line, text=True).returncode, 0, (pattern, line))
        # git leaves the ignored caches of a folder it removed, so an office that updated still has them: no file of the app is there
        self.assertEqual([str(p) for p in Path(REPO, "apps/bina-ds").rglob("*") if p.is_file() and "__pycache__" not in p.parts], [])
        for f in Path(REPO, "apps").glob("*/docker-compose*.yml"):
            self.assertNotRegex(f.read_text(encoding="utf-8"), r"(?m)^  bina-ds(-llm-routes)?:", str(f))

    def test_an_office_that_was_moved_by_hand_is_finished(self):
        """examplef and exampler, 2026-12-23: the state written and the home copied by hand, both port lines in .env,
        the old containers stopped and still there; azaria has worked since."""
        self.env("DEPLOYMENT_NAME=test\nBINA_DS_AGENT_PORT=13081\nAZARIA_AGENT_PORT=13081\n")
        self.state("  bina-ds: { state: disabled, by: cli }\n  azaria: { state: enabled, by: cli }\n")
        self.volume("t_azaria_home", {"sessions/--office--/a": "one, and on", "sessions/--office--/b": "two", "sessions/--office--/n": "new since"})
        self.containers(old="exited", new="running", health="healthy")
        env, state = Path(self.path(".env")).read_text(), self.written()
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual([self.new("sessions/--office--/" + f) for f in "abn"], ["one, and on", "two", "new since"])
        self.assertEqual(self.there(), {"bina-ds-other": "running", "azaria-test": "running"}, "only this office's own old containers go")
        self.assertEqual((Path(self.path(".env")).read_text(), self.written()), (env, state))
        Path(self.engine, "log").write_text("")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertNotRegex(Path(self.engine, "log").read_text(), r"(?m)^(stop|rm|run) ")

    def test_a_run_of_chosen_services_writes_the_state_in_the_same_run(self):
        """A take of chosen apps is judged by the core's diff alone: what goes must be declared off (hooks/onboard)."""
        shutil.copy(os.path.join(REPO, "apps/azaria/hooks/onboard"), self.path("apps/azaria/hooks/onboard"))
        self.run_it()
        self.containers(new="running", health="healthy")
        env = {**os.environ, "PATH": os.path.join(self.root, "bin") + os.pathsep + os.environ["PATH"], "FAKE_ENGINE": self.engine, "COMPOSE_PROJECT_NAME": "t"}
        for only, want in (("", "bina-ds: { state: enabled"), ("azaria azaria-llm-routes", "bina-ds:          { state: disabled")):
            subprocess.run(["bash", self.path("apps/azaria/hooks/onboard")], cwd=self.repo, env={**env, "DGO_RUN_ONLY": only}, check=True, timeout=300)
            self.assertIn(want, self.written())

    def test_no_room_stops_nothing(self):
        self.assertEqual(self.run_it(FAKE_FREE="1000"), 1)
        self.assertEqual(self.there()["bina-ds-test"], "running")
        self.assertIn("no room", self.said)

    def test_an_office_that_ran_both_is_left_with_azaria(self):
        """bina-ds left the tree (DGO-4081): beside azaria it would stay a container no version knows."""
        self.state("  bina-ds: { state: enabled }\n  azaria: { state: enabled }\n")
        self.volume("t_azaria_home", {"sessions/--office--/n": "its own"})
        self.containers(old="running", new="running", health="healthy")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertEqual((self.new("sessions/--office--/a"), self.new("sessions/--office--/n")), ("one", "its own"))
        self.assertEqual(self.there(), {"bina-ds-other": "running", "azaria-test": "running"})
        self.assertRegex(self.written(), r"bina-ds: *\{ state: disabled, by: migration \}")
        self.assertIn("azaria: { state: enabled }", self.written())
        Path(self.engine, "log").write_text("")
        self.assertEqual(self.run_it(), 0, self.said)
        self.assertNotRegex(Path(self.engine, "log").read_text(), r"(?m)^(stop|rm|run) ")

    def test_the_lists_that_name_its_container_name_the_new_one(self):
        self.env("DEPLOYMENT_NAME=test\nKADIMA_LIMIT_CONTAINERS=bina-ds-test,azaria-group-relay-test\nMACHINE_LIMIT_CONTAINERS=x-test, bina-ds-test\n")
        self.assertEqual(self.run_it(), 0, self.said)
        env = Path(self.path(".env")).read_text()
        self.assertIn("KADIMA_LIMIT_CONTAINERS=azaria-test,azaria-group-relay-test\n", env)
        self.assertRegex(env, r"MACHINE_LIMIT_CONTAINERS=[\"']?x-test, azaria-test")

    def test_an_office_that_does_not_run_it_is_left_alone(self):
        for apps in ("  bina-ds: { enabled: false }\n",
                     "  bina-ds: { state: enabled, linked: hp }\n"):
            self.state(apps)
            self.assertEqual(self.run_it(), 0, self.said)
            self.assertEqual((self.there()["bina-ds-test"], self.new("sessions/--office--/a"), self.said.strip()), ("running", None, ""), apps)


if __name__ == "__main__":
    unittest.main(verbosity=1)
