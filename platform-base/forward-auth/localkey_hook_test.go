package main

import (
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

// The office's verb (hooks/local-key) as dgo runs it, with stand-ins for the three things it leans on — scripts/dc
// (it prints what compose and the service would: a warning first, then whatever the case says the service said),
// scripts/lib.sh and docker — so its reading of the answers, its refusals and its exit codes are pinned without an
// engine. Skipped where there is no bash (this image's build stage is alpine: sh only); it runs wherever the office's
// own verbs do.
func TestTheLocalKeyHook(t *testing.T) {
	bash, err := exec.LookPath("bash")
	if err != nil {
		t.Skip("no bash here: the hook is a bash script")
	}
	hook, err := os.ReadFile(filepath.Join("hooks", "local-key"))
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	put := func(rel, text string, mode os.FileMode) {
		t.Helper()
		p := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(text), mode); err != nil {
			t.Fatal(err)
		}
	}
	gone := func(rels ...string) {
		for _, rel := range rels {
			os.Remove(filepath.Join(root, rel))
		}
	}
	put("platform-base/forward-auth/hooks/local-key", string(hook), 0o755)
	put("scripts/lib.sh", `read_env() { sed -n "s/^$1=//p" "`+root+`/.env" 2>/dev/null | tail -1; }`+"\n", 0o644)
	// dc: `run … forward-auth <flag> …` notes its words and its stdin, warns as compose does, then says said.<flag>
	// and exits code.<flag>; `port` answers the file dcport. Nothing else, and never an engine.
	put("scripts/dc", `#!/usr/bin/env bash
R="`+root+`"
case "${1:-}" in
  run)
    while [ $# -gt 0 ] && [ "$1" != forward-auth ]; do shift; done; shift
    echo 'time="2026-12-03T20:00:00+02:00" level=warning msg="The \"UNSET\" variable is not set. Defaulting to a blank string."' >&2
    printf '%s\n' "$*" > "$R/words"; cat > "$R/stdin"
    cat "$R/said.$1" 2>/dev/null; exit "$(cat "$R/code.$1" 2>/dev/null || echo 0)" ;;
  port) [ "${2:-} ${3:-}" = "forward-auth 9079" ] && [ -s "$R/dcport" ] && cat "$R/dcport" ;;
  *) exit 64 ;;
esac
`, 0o755)
	put("bin/docker", `#!/usr/bin/env bash
[ "${1:-}" = port ] && [ "${3:-}" = 9079/tcp ] || exit 64
echo "$2" > "`+root+`/asked-container"
[ -s "`+root+`/dockerport" ] && cat "`+root+`/dockerport"
`, 0o755)
	run := func(args ...string) (string, int) {
		t.Helper()
		gone("words", "stdin")
		cmd := exec.Command(bash, append([]string{filepath.Join(root, "platform-base/forward-auth/hooks/local-key")}, args...)...)
		cmd.Env = append(os.Environ(), "PATH="+filepath.Join(root, "bin")+string(os.PathListSeparator)+os.Getenv("PATH"),
			"DOCKER_HOST=unix:///nonexistent/the-hook-test.sock")
		out, err := cmd.CombinedOutput()
		var ee *exec.ExitError
		switch {
		case err == nil:
			return string(out), 0
		case errors.As(err, &ee):
			return string(out), ee.ExitCode()
		}
		t.Fatalf("the hook did not run: %v", err)
		return "", -1
	}
	read := func(rel string) string { b, _ := os.ReadFile(filepath.Join(root, rel)); return string(b) }
	want := func(what, out string, code int, wantOut string, wantCode int) {
		t.Helper()
		if out != wantOut || code != wantCode {
			t.Errorf("%s:\n got  %d %q\n want %d %q", what, code, out, wantCode, wantOut)
		}
	}
	const noDoor = "[forward-auth] this office has no local-key door now: its sign-in service is not running, or FORWARD_AUTH_LOCAL_LISTEN is declared empty\n"
	const key = "MCowBQYDK2VwAyEA1234567890abcdefghijklmnopq"    // 43 characters, as a key is written on a command line
	const dashed = "-Cdash0BQYDK2VwAyEA1234567890abcdefghijklmn" // one in 64 begins with «-»

	// Three things a published port may have behind it: the door (it answers its health question), another program
	// (it answers something else), and nobody (the office declared no door: the mapping is there, no listener is).
	listening := func(status int) string {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/healthz" {
				http.NotFound(w, r)
				return
			}
			w.WriteHeader(status)
		}))
		t.Cleanup(srv.Close)
		return strings.TrimPrefix(srv.URL, "http://127.0.0.1:")
	}
	theDoor, another, viaCompose := listening(200), listening(404), listening(200)
	nobody := func() string {
		l, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		defer l.Close()
		return strconv.Itoa(l.Addr().(*net.TCPAddr).Port)
	}()
	at := "http://127.0.0.1:" + theDoor + "\n"

	// ── where the door is
	put(".env", "DEPLOYMENT_NAME=acme\n", 0o600)
	put("dockerport", "127.0.0.1:"+theDoor+"\n", 0o644)
	out, code := run("door")
	want("the door, by the engine's word and its own answer", out, code, at, 0)
	if got := strings.TrimSpace(read("asked-container")); got != "forward-auth-acme" {
		t.Errorf("the engine was asked about %q, want the compose's own container name", got)
	}
	put("dockerport", "0.0.0.0:"+theDoor+"\n[::]:"+theDoor+"\n", 0o644)
	out, code = run("door")
	want("a publish that is not the loopback is no door", out, code, noDoor, 1)
	put("dockerport", "127.0.0.1:"+nobody+"\n", 0o644)
	out, code = run("door")
	want("a published port nobody listens behind (the office declared no door) is no door", out, code, noDoor, 1)
	put("dockerport", "127.0.0.1:"+another+"\n", 0o644)
	out, code = run("door")
	want("a published port another program answers on is no door", out, code, noDoor, 1)
	gone("dockerport")
	put("dcport", "127.0.0.1:"+viaCompose+"\n", 0o644)
	out, code = run("door")
	want("the engine names no such container: compose is asked", out, code, "http://127.0.0.1:"+viaCompose+"\n", 0)
	put("dcport", "0.0.0.0:"+viaCompose+"\n", 0o644)
	out, code = run("door")
	want("compose's answer that is not the loopback is no door", out, code, noDoor, 1)
	gone("dcport")
	out, code = run("door")
	want("no door anywhere", out, code, noDoor, 1)
	put("dockerport", "127.0.0.1:"+theDoor+"\n", 0o644)

	// ── add
	put(".env", "", 0o600)
	put("said.-local-key-add", "key 0123456789abcdef for owner\nreplaced fedcba9876543210, which owner had under the same name\n", 0o644)
	out, code = run("add", key, "owner", "--name", "app@pc")
	want("add: the key line past compose's warning, what it replaced, and the door", out, code,
		"[forward-auth] key 0123456789abcdef for owner\n[forward-auth] replaced fedcba9876543210, which owner had under the same name\n[forward-auth] door "+at, 0)
	if read("stdin") != key+" owner\n" || strings.TrimSpace(read("words")) != "-local-key-add -local-key-name app@pc" {
		t.Errorf("the service was handed %q on stdin and the words %q", read("stdin"), read("words"))
	}
	put("said.-local-key-add", "key 0123456789abcdef for owner\n", 0o644)
	out, code = run("add", dashed)
	want("add: a key that begins with «-» is a key", out, code, "[forward-auth] key 0123456789abcdef for owner\n[forward-auth] door "+at, 0)
	if read("stdin") != dashed+" \n" || strings.TrimSpace(read("words")) != "-local-key-add" {
		t.Errorf("a dashed key: stdin %q, words %q", read("stdin"), read("words"))
	}
	put("said.-local-key-add", "forward-auth: -local-key-add: this office has 2 admins who are people: name the account the key signs in\n", 0o644)
	put("code.-local-key-add", "1\n", 0o644)
	out, code = run("add", key)
	want("add: the service's refusal, in its own words", out, code, "[forward-auth] no key was enrolled: this office has 2 admins who are people: name the account the key signs in\n", 1)
	put("said.-local-key-add", "", 0o644)
	out, code = run("add", key)
	want("add: the service said nothing", out, code, "[forward-auth] no key was enrolled: the service gave no answer\n", 1)
	gone("code.-local-key-add")
	put("said.-local-key-add", "key 0123456789abcdef for owner\n", 0o644)
	put("dockerport", "127.0.0.1:"+nobody+"\n", 0o644)
	out, code = run("add", key)
	want("add: no door, no key", out, code, noDoor, 1)
	if read("stdin") != "" || read("words") != "" {
		t.Errorf("with no door the service was still asked to enrol (words %q)", read("words"))
	}
	put("dockerport", "127.0.0.1:"+theDoor+"\n", 0o644)
	for name, c := range map[string]struct {
		args []string
		out  string
	}{
		"an unknown option":   {[]string{"add", key, "--nonsense"}, "[forward-auth] local-key add: no option --nonsense\n"},
		"no key":              {[]string{"add"}, "[forward-auth] local-key add: the public key (base64) is missing\n"},
		"a name with no text": {[]string{"add", key, "--name"}, "[forward-auth] local-key add: --name takes a text\n"},
		"two accounts":        {[]string{"add", key, "a", "b"}, "[forward-auth] local-key add: one key and at most one account\n"},
	} {
		out, code = run(c.args...)
		want("add: "+name, out, code, c.out, 2)
		if read("words") != "" {
			t.Errorf("add: %s reached the service", name)
		}
	}

	// ── list, revoke
	put("said.-local-keys", "0123456789abcdef  owner  2026-12-03  app@pc\nfedcba9876543210  guest  2026-12-01  the kitchen computer\n", 0o644)
	out, code = run("list")
	want("list", out, code, "[forward-auth] 0123456789abcdef  owner  2026-12-03  app@pc\n[forward-auth] fedcba9876543210  guest  2026-12-01  the kitchen computer\n", 0)
	put("said.-local-keys", "(no local key is enrolled)\n", 0o644)
	out, code = run("list")
	want("an empty list", out, code, "[forward-auth] (no local key is enrolled)\n", 0)
	put("said.-local-keys", "forward-auth: -local-keys: /etc/forward-auth/local-keys: line 2 is not a key\n", 0o644)
	put("code.-local-keys", "1\n", 0o644)
	out, code = run("list")
	want("a keys file that does not read", out, code, "[forward-auth] the keys were not read: /etc/forward-auth/local-keys: line 2 is not a key\n", 1)
	put("said.-local-keys", "Error response from daemon: no such image\n", 0o644)
	out, code = run("list")
	want("a service that did not run", out, code, "[forward-auth] the keys were not read: the service gave no answer\n", 1)

	put("said.-local-key-revoke", "key 0123456789abcdef of owner is revoked; a session it already opened ends at owner's sign-out or at its own end\n", 0o644)
	out, code = run("revoke", "0123456789abcdef")
	want("revoke", out, code, "[forward-auth] key 0123456789abcdef of owner is revoked; a session it already opened ends at owner's sign-out or at its own end\n", 0)
	if read("stdin") != "0123456789abcdef\n" {
		t.Errorf("revoke handed the service %q", read("stdin"))
	}
	put("said.-local-key-revoke", "forward-auth: -local-key-revoke: no key \"nope\"\n", 0o644)
	put("code.-local-key-revoke", "1\n", 0o644)
	out, code = run("revoke", "nope")
	want("revoking a key that is not there", out, code, "[forward-auth] nothing was revoked: no key \"nope\"\n", 1)
	out, code = run("revoke")
	want("revoke with no id", out, code, "[forward-auth] local-key revoke: which key? (local-key list)\n", 2)

	// ── the verb itself
	out, code = run("frobnicate")
	want("an unknown verb", out, code, "[forward-auth] local-key: no verb «frobnicate» (add | list | revoke | door)\n", 2)
	if out, code = run("--help"); code != 0 || !strings.HasPrefix(out, "local-key add <public key> [account]") {
		t.Errorf("--help: %d %q", code, out)
	}
	if out, code = run(); code != 1 || !strings.HasPrefix(out, "local-key add <public key> [account]") {
		t.Errorf("no verb at all: %d %q", code, out)
	}
}
