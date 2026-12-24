"""What a test process reads of the checkout (DGO-2582, plans/ci-wheel.yaml wci-204) — loaded by Python itself when this
folder is first on PYTHONPATH, and silent unless DGO_CI_TRACE names where to write.

G72 (scripts/refactor/plane-tests-lint.py) puts this folder first on a test's PYTHONPATH and DGO_CI_TRACE in its
environment when it is asked to record (G72_TRACE_DIR). Every interpreter of the test — the test's own and every
Python child that inherits the environment — then writes $DGO_CI_TRACE.<pid>.<ns>.json: each path it opened, each
folder it listed (os.listdir, os.scandir) and each pattern it globbed, by Python's own audit events, and the file of
every module it imported. G72 turns those into the test's inputs; a test is then run again only when one of them
changed. A test with no trace is one the record does not hold: it runs.

What no audit event says is recorded too, because each was a way for a test to be skipped with an input it did not
show (the second look at DGO-2582 and its second reader, 2026-12-10):
  * a path whose EXISTENCE it asked (os.stat, os.lstat, os.access: Path.exists, os.path.isdir, pytest's search for
    conftest.py and its ini files) — "stat" for a file that is there, "statdir" for a folder, "absent" for a path that
    is not (it runs once one appears);
  * every program it STARTED (subprocess, os.system, os.exec*, os.posix_spawn, os.spawn*), with its arguments, its
    folder, what of its environment the test set itself, and whether this file will trace it — a Python child that
    inherits this DGO_CI_TRACE and this folder does; bash, node or git do not, and G72 does not hold a test whose
    untraced child was pointed at the checkout;
  * a process that ENDS without its exit handlers: each one writes its file at once, saying it is not complete, and
    replaces it at exit — a child killed (SIGKILL, an unhandled SIGTERM) leaves that word, and G72 does not hold its
    test; a forked child begins a file of its own at the first thing it records, and one that leaves by os._exit
    (multiprocessing's workers) or becomes another program (os.exec*) writes it first. Each program has its own
    file: an exec keeps the pid.

Python's site module imports the FIRST sitecustomize on the path, so this one shadows the system's (Debian's carries
apport's hook, which no test needs); it imports nothing of the checkout and changes nothing a test sees.
"""
import atexit
import json
import os
import re
import stat as _st
import sys
import time

_OUT = os.environ.get("DGO_CI_TRACE")
if _OUT:
    _seen = {}
    _spawned = []
    _HERE = os.path.dirname(os.path.abspath(__file__))
    _file = [""]
    _stat = os.stat
    _ENV0 = {k: v for k, v in os.environ.items()}  # what the test was started with: what it sets later, it handed over
    _LISTED = ("os.listdir", "os.scandir")

    def _write(doc):
        try:  # whole or not at all: a reader never meets half a file
            with open(_file[0] + ".part", "w", encoding="utf-8") as f:
                json.dump(doc, f)
            os.replace(_file[0] + ".part", _file[0])
        except Exception:
            pass

    def _begin():
        """This program's own file, written as «not complete»: an end without exit handlers leaves it so."""
        _file[0] = f"{_OUT}.{os.getpid()}.{time.time_ns()}.json"
        _write({"incomplete": True, "argv": sys.argv})

    def _forked():
        # a forked child's file is begun at the first thing it records, not here: subprocess's preexec_fn forks too,
        # and the program it execs then would leave a file that never completes — for a child that read nothing
        _file[0] = ""
        # …and its own starts only: the parent's are in the parent's file, and each worker repeating them would count
        # them again against the files they left (the second reader: two starts, one fork — unheld for nothing)
        del _spawned[:]

    def _note(p, event):
        if p is None or isinstance(p, int):  # a descriptor: what it names was opened (and seen) before
            return
        if not _file[0]:
            _begin()
        try:  # (abspath asks for the folder the process is in, which a test may have removed)
            p = os.fsdecode(p)
            key = p if event == "glob.glob" else os.path.abspath(p)
            # the first word on a path stays — but a listing says more than any of them: a folder asked first whether
            # it is there (every resolve() asks each folder of its path) and listed after is a listing (the second
            # reader); an absence asked first stays one against a later stat or open, whatever the test made there
            if key not in _seen or (event in _LISTED and _seen[key] not in _LISTED):
                _seen[key] = event
        except Exception:
            return

    def _text(a):
        try:
            return os.fsdecode(a)
        except Exception:
            return str(a)

    def _traced(prog, argv, env):
        """Whether a child will write a trace of its own into this one's: a Python that loads this file (no -I, -E or
        -S before its script) and whose environment carries this DGO_CI_TRACE and this folder."""
        if not re.fullmatch(r"python[0-9.]*", os.path.basename(prog)) and os.path.abspath(prog) != os.path.abspath(
                sys.executable or ""):  # never realpath: it would ask os.lstat, which is noted below
            return False
        i = 1
        while i < len(argv):
            a = argv[i]
            if a == "--" or a == "-" or not a.startswith("-"):
                break
            i += 1
            if a.startswith("--"):
                i += a == "--check-hash-based-pycs"  # the one long option that takes a value
                continue
            for j, c in enumerate(a[1:]):
                if c in "IES":
                    return False
                if c in "cm":  # what follows is the code or the module
                    i = len(argv)
                    break
                if c in "WX":  # its value: the rest of the cluster, or the next argument
                    i += j == len(a) - 2
                    break
        env = os.environ if env is None else {_text(k): _text(v) for k, v in env.items()}
        # this folder FIRST on its path: the first sitecustomize found is the one Python imports
        return env.get("DGO_CI_TRACE") == _OUT and env.get("PYTHONPATH", "").split(os.pathsep)[0] == _HERE

    def _spawn(prog, argv, cwd, env):
        if not _file[0]:
            _begin()
        one = {"argv": [], "cwd": "", "traced": False}
        try:
            one["argv"] = [_text(a) for a in ([argv] if isinstance(argv, (str, bytes, os.PathLike))
                                               else list(argv or []))]
            prog = _text(prog) if prog is not None else (one["argv"][0] if one["argv"] else "")
            one["cwd"] = os.path.abspath(_text(cwd)) if cwd is not None else os.getcwd()
            # what the child's environment holds that the test was not started with — given in env=, or set in
            # os.environ before an env=None start: a path handed over so
            given = sorted({_text(v) for k, v in (os.environ if env is None else env).items()
                            if _ENV0.get(_text(k)) != _text(v)})
            if given:
                one["env"] = given
            one["traced"] = _traced(prog, one["argv"], env)
        except Exception:
            one["unknown"] = True  # a start not understood is a start not followed
        if not _spawned or _spawned[-1] != one:  # subprocess's own posix_spawn says the same start again
            _spawned.append(one)

    def _hook(event, args):
        try:  # a hook that raises makes the test's own call raise: whatever goes wrong here is not the test's
            if event in ("open", "os.listdir", "os.scandir", "glob.glob"):
                _note(args[0] if args else None, event)
            elif event == "subprocess.Popen":  # (executable, args, cwd, env), the shell already in args
                _spawn(args[0], args[1], args[2], args[3])
            elif event == "os.system":  # (command): a shell
                _spawn("sh", ["sh", "-c", args[0]], None, None)
            elif event in ("os.exec", "os.posix_spawn"):  # (path, args, env)
                _spawn(args[0], args[1], None, args[2])
                if event == "os.exec":  # this process becomes that program: its atexit never runs
                    _dump()
            elif event == "os.spawn":  # (mode, path, args, env)
                _spawn(args[1], args[2], None, args[3])
        except Exception:
            pass

    def _existence(path, k):
        if k.get("dir_fd") is not None:  # relative to a descriptor: not a path of its own
            return
        try:
            st = _stat(path)
        except OSError:
            _note(path, "absent")
        except Exception:
            pass
        else:
            _note(path, "statdir" if _st.S_ISDIR(st.st_mode) else "stat")

    def _asked(real):
        def asked(path, *a, **k):
            try:
                st = real(path, *a, **k)
            except OSError:
                if k.get("dir_fd") is None:
                    _note(path, "absent")
                raise
            if k.get("dir_fd") is None:
                _note(path, "statdir" if _st.S_ISDIR(st.st_mode) else "stat")
            return st
        return asked

    def _access(real):
        def access(path, *a, **k):
            r = real(path, *a, **k)
            _existence(path, k)
            return r
        return access

    def _same(real, mine):
        # …and the same answer to «may I pass dir_fd / follow_symlinks to it», which shutil asks of os.stat itself
        for kind in ("supports_dir_fd", "supports_fd", "supports_follow_symlinks", "supports_effective_ids"):
            s = getattr(os, kind, None)
            if isinstance(s, set) and real in s:
                s.add(mine)
        return mine

    def _dump():
        if not _file[0]:
            _begin()
        modules = sorted({os.path.abspath(m.__file__) for m in list(sys.modules.values())
                          if isinstance(getattr(m, "__file__", None), str)})
        _write({"argv": sys.argv, "cwd": os.getcwd(), "seen": dict(_seen), "spawned": list(_spawned),
                "modules": modules, "existence": sys.version_info >= (3, 11)})

    _exit = os._exit

    def _leave(*a, **k):
        try:
            _dump()
        finally:
            _exit(*a, **k)

    _begin()
    os.register_at_fork(after_in_child=_forked)
    sys.addaudithook(_hook)
    os._exit = _leave
    if sys.version_info >= (3, 11):  # before it, pathlib bound os.stat as a method of its accessor
        os.stat = _same(os.stat, _asked(os.stat))
        os.lstat = _same(os.lstat, _asked(os.lstat))
        os.access = _same(os.access, _access(os.access))
    atexit.register(_dump)


# THE EXIT GUARD (DGO-3654), a duty of its own: silent unless DGO_TEST_GUARD names a file prefix, and independent of the
# trace above. Three of v0.4.3's seven reds were a test's process dying AFTER «OK» (2026-12-19/20): a daemon thread
# printing a traceback at exit (apps/sites, e24963ac7) and a daemon thread inside a real TLS line to api.telegram.org at
# teardown (the relay, ad139733e, 15 of 48 runs crashed). The crash is chance; its cause is certain on every run, so
# this writes, at exit, what each Python process of a test left: a line it opened to a public name or address (looked
# up or connected; the attempt is recorded, online or not), a thread that died on an exception nobody caught, and a
# daemon thread still alive with where it stood. scripts/ci/test_guard.py reads it for G72 (plane-tests-lint.py).
_GUARD = os.environ.get("DGO_TEST_GUARD")
if _GUARD:
    import ipaddress as _ipaddress
    import threading as _threading

    _found = {"net": [], "died": []}
    _NEAR = (".localhost", ".invalid", ".test", ".example", ".local", ".internal", ".lan", ".home.arpa")

    def _public(h):
        """The name or address when it is on the internet; None for the loopback, a private net, a bare service name."""
        if isinstance(h, bytes):
            h = h.decode("ascii", "replace")
        if not isinstance(h, str) or not h:
            return None
        h = h.strip("[]").rstrip(".").lower()
        try:
            return h if _ipaddress.ip_address(h.split("%")[0]).is_global else None
        except ValueError:
            pass
        return None if ("." not in h or h.endswith(_NEAR)) else h

    def _net(event, args):
        if not event.startswith("socket."):
            return
        try:
            if event == "socket.getaddrinfo":
                h = _public(args[0])
                if h:
                    _found["net"].append(f"looked up {h}" + (f":{args[1]}" if args[1] else ""))
            elif event == "socket.connect" and isinstance(args[1], tuple) and args[1]:
                h = _public(args[1][0])
                if h:
                    _found["net"].append(f"connected to {h}:{args[1][1]}")
        except Exception:
            pass

    _hook0 = _threading.excepthook

    def _died(a):
        try:
            _found["died"].append(f"thread {getattr(a.thread, 'name', '?')} died on {a.exc_type.__name__}")
        except Exception:
            pass
        _hook0(a)

    def _guard_exit():
        try:
            frames, alive = sys._current_frames(), []
            for t in _threading.enumerate():
                if t is _threading.main_thread() or not t.daemon or not t.is_alive():
                    continue
                f = frames.get(t.ident)
                alive.append(t.name + (f" at {os.path.basename(f.f_code.co_filename)}:{f.f_code.co_name}" if f else ""))
            doc = {"argv": [str(a) for a in sys.argv[:2]], "net": sorted(set(_found["net"]))[:20],
                   "died": _found["died"][:20], "daemon": alive[:20]}
            if doc["net"] or doc["died"] or doc["daemon"]:
                with open(f"{_GUARD}.{os.getpid()}.json", "w", encoding="utf-8") as fh:
                    json.dump(doc, fh)
        except Exception:
            pass

    sys.addaudithook(_net)
    _threading.excepthook = _died
    atexit.register(_guard_exit)   # the first exit handler registered runs LAST: after every one the test registers

    # Only the guard put this folder on the path (G72 guards every Python test, and traces only in the proof): the
    # Python's own sitecustomize, which this one shadows, still runs — Homebrew's adds its site-packages, and without
    # it a test that needs them would read NOT RUN on the Mac. A traced run keeps the trace's word above: no other.
    if not _OUT:
        try:
            import importlib.util as _ilu
            _here = os.path.dirname(os.path.abspath(__file__))
            for _p in sys.path:
                _f = os.path.join(_p or ".", "sitecustomize.py")
                if _p and os.path.abspath(_p) != _here and os.path.isfile(_f):
                    _spec = _ilu.spec_from_file_location("_dgo_system_sitecustomize", _f)
                    _spec.loader.exec_module(_ilu.module_from_spec(_spec))
                    break
        except Exception:
            pass
