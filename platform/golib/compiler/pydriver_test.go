package compiler

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"testing"
)

// ONE PYTHON FOR THE RENDER ORACLE (DGO-2511). Every render case used to start its own interpreter: the start, the
// imports, compiling reconcile.py's 5,600 lines (PYTHONDONTWRITEBYTECODE keeps no .pyc) and PyYAML's pure-Python parse
// of the state and of every app's compose — again in each of the ~160 cases, the compiler package's minutes on the CI
// runner. A long-lived driver now runs each call AS THE PROGRAM: runpy.run_path(reconcile.py, run_name="__main__")
// in the case's own tree, its argv, a devnull stdin, its stdout and stderr redirected at the file descriptors (so a
// child process it starts writes where the program's would), and SystemExit read as the interpreter reads it. Between
// calls the driver gives back what a process would have taken with it: the working directory, the environment,
// sys.path, and every module the tree's own files brought in (serve.py, instances.py: each tree has its own copy).
// yaml.safe_load is a function of its text, parsed once per text and handed out as a deep copy (the read verbs'
// driver does the same). The hash seed is a process's, so there is one driver per seed.
//
// It is the default since its proof (DGO_ORACLE_PROCESS=1 makes every call a process, as before).
// DGO_ORACLE_CROSSCHECK=1 runs every call BOTH ways on two copies of the tree and fails on any difference in stdout,
// stderr, exit status or the tree it leaves: the proof that the driver answers as the program does, re-run whenever
// this file or reconcile.py's shape changes (go-test.yml, `oracle: crosscheck`). Its first run on the CI runner
// (45639383664, 2026-11-25): 158 calls of the render oracle, three hash seeds among them, 0 differences — and the
// driver's half of that run took about a sixth of the process half's time.

const renderDriver = `import copy, json, os, runpy, sys, traceback
import yaml
_parse, _parsed = yaml.safe_load, {}
def _safe_load(stream):
    if not isinstance(stream, str):
        return _parse(stream)
    if stream not in _parsed:
        _parsed[stream] = _parse(stream)
    return copy.deepcopy(_parsed[stream])
yaml.safe_load = _safe_load
real_in = sys.stdin
base_cwd, base_env, base_path = os.getcwd(), dict(os.environ), list(sys.path)
for line in real_in:
    req = json.loads(line)
    tree, argv, out = req["dir"], req["argv"], req["out"]
    script = os.path.join(tree, "platform", "manager", "reconcile.py")
    os.chdir(tree)
    sys.argv = [script] + argv
    sys.stdout.flush(); sys.stderr.flush()
    keep = [os.dup(0), os.dup(1), os.dup(2)]
    code = 0
    with open(os.devnull, "rb") as null, open(out + ".1", "wb") as f1, open(out + ".2", "wb") as f2:
        os.dup2(null.fileno(), 0); os.dup2(f1.fileno(), 1); os.dup2(f2.fileno(), 2)
        sys.stdin = open(0, "r", closefd=False)
        try:
            runpy.run_path(script, run_name="__main__")
        except SystemExit as e:
            if e.code is None:
                code = 0
            elif isinstance(e.code, int):
                code = e.code & 0xFF
            else:
                print(e.code, file=sys.stderr)
                code = 1
        except BaseException:
            traceback.print_exc()
            code = 1
        finally:
            sys.stdout.flush(); sys.stderr.flush()
            sys.stdin = real_in
            for fd, saved in enumerate(keep):
                os.dup2(saved, fd); os.close(saved)
    os.chdir(base_cwd)
    os.environ.clear(); os.environ.update(base_env)
    sys.path[:] = base_path
    prefix = os.path.realpath(tree) + os.sep
    for name, mod in list(sys.modules.items()):
        where = getattr(mod, "__file__", None)
        if where and os.path.realpath(where).startswith(prefix):
            del sys.modules[name]
    sys.stdout.write(f"{code}\n"); sys.stdout.flush()
`

// pyDriver is one long-lived interpreter running renderDriver.
type pyDriver struct {
	cmd  *exec.Cmd
	in   io.WriteCloser
	out  *bufio.Reader
	seed string
}

var pyDrivers struct {
	sync.Mutex
	idle map[string][]*pyDriver // by hash seed
}

func takeDriver(t *testing.T, py []string, seed string) *pyDriver {
	t.Helper()
	pyDrivers.Lock()
	if n := len(pyDrivers.idle[seed]); n > 0 {
		d := pyDrivers.idle[seed][n-1]
		pyDrivers.idle[seed] = pyDrivers.idle[seed][:n-1]
		pyDrivers.Unlock()
		return d
	}
	pyDrivers.Unlock()
	cmd := exec.Command(py[0], append(append([]string{}, py[1:]...), "-c", renderDriver)...)
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "PYTHONDONTWRITEBYTECODE=1", "PYTHONHASHSEED="+seed)
	cmd.Stderr = os.Stderr // the driver's own trouble, never a case's: a case's stderr goes to its file
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatalf("starting the oracle's driver: %v", err)
	}
	return &pyDriver{cmd: cmd, in: in, out: bufio.NewReader(out), seed: seed}
}

func giveDriver(d *pyDriver) {
	pyDrivers.Lock()
	defer pyDrivers.Unlock()
	if pyDrivers.idle == nil {
		pyDrivers.idle = map[string][]*pyDriver{}
	}
	pyDrivers.idle[d.seed] = append(pyDrivers.idle[d.seed], d)
}

// pyVerbDriven is pyVerb through a driver: the same three answers.
func pyVerbDriven(t *testing.T, py []string, dir, seed string, argv ...string) (string, string, int) {
	t.Helper()
	d := takeDriver(t, py, seed)
	out := filepath.Join(t.TempDir(), "answer")
	req := fmt.Sprintf(`{"dir": %s, "argv": %s, "out": %s}`+"\n", jsonText(dir), jsonList(argv), jsonText(out))
	if _, err := io.WriteString(d.in, req); err != nil {
		t.Fatalf("the oracle's driver: %v", err)
	}
	line, err := d.out.ReadString('\n')
	if err != nil {
		t.Fatalf("the oracle's driver ended: %v", err)
	}
	code, err := strconv.Atoi(strings.TrimSpace(line))
	if err != nil {
		t.Fatalf("the oracle's driver said %q", line)
	}
	giveDriver(d)
	stdout, err1 := os.ReadFile(out + ".1")
	stderr, err2 := os.ReadFile(out + ".2")
	if err1 != nil || err2 != nil {
		t.Fatalf("the oracle's driver left no answer: %v %v", err1, err2)
	}
	return strings.ReplaceAll(string(stdout), "\r\n", "\n"), strings.ReplaceAll(string(stderr), "\r\n", "\n"), code
}

// jsonList is a JSON list of texts (jsonText, pyreading_test.go, spells each).
func jsonList(xs []string) string {
	q := make([]string, len(xs))
	for i, x := range xs {
		q[i] = jsonText(x)
	}
	return "[" + strings.Join(q, ", ") + "]"
}

// raised is a stderr with its traceback's frames taken out: the text before «Traceback (most recent call last):» and
// the exception line it ends with; a stderr with no traceback is itself.
func raised(stderr string) string {
	head, tb, found := strings.Cut(stderr, "Traceback (most recent call last):")
	if !found {
		return stderr
	}
	lines := strings.Split(strings.TrimRight(tb, "\n"), "\n")
	return head + "Traceback … " + lines[len(lines)-1]
}

// pyCrossCheck runs one call both ways on two copies of dir (DGO_ORACLE_CROSSCHECK=1) and fails on any difference;
// dir is left as the PROCESS left it, so the case goes on exactly as it would have.
func pyCrossCheck(t *testing.T, py []string, dir, seed string, argv ...string) (string, string, int) {
	t.Helper()
	twin := t.TempDir()
	copyTreeForTest(t, dir, twin)
	pOut, pErr, pCode := pyVerbProcess(t, py, dir, seed, argv...)
	dOut, dErr, dCode := pyVerbDriven(t, py, twin, seed, argv...)
	// the tree's own path, in whatever reconcile.py may print or write: the twin's spelled as the original's, as it
	// is, with forward slashes, and escaped as JSON escapes a Windows path
	same := strings.NewReplacer(twin, dir, filepath.ToSlash(twin), filepath.ToSlash(dir),
		strings.ReplaceAll(twin, `\`, `\\`), strings.ReplaceAll(dir, `\`, `\\`)).Replace
	dOut, dErr = same(dOut), same(dErr)
	// a traceback's frames differ (runpy's own are in the driver's): what comes before it and the exception it ends
	// with must be the same, word for word
	if pCode != dCode || pOut != dOut || raised(pErr) != raised(dErr) {
		t.Errorf("the driver answers %v otherwise than the program:\n--- process (exit %d):\n%s%s--- driver (exit %d):\n%s%s",
			argv, pCode, pOut, pErr, dCode, dOut, dErr)
	}
	a, b := treeOf(t, dir), treeOf(t, twin)
	for p, v := range a {
		if same(b[p]) != v {
			t.Errorf("the driver leaves %s otherwise than the program does", p)
		}
	}
	for p := range b {
		if _, ok := a[p]; !ok {
			t.Errorf("the driver leaves %s, which the program does not", p)
		}
	}
	return pOut, pErr, pCode
}
