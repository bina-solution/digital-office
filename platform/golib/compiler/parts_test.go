package compiler

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// The parts of an app (DGO-2542) — the same cases as platform/manager/test_resolve.py's, in Go. The render's own
// parity with reconcile.py (filtered includes, the overlay, parts.off, a refused cut) is TestRenderMatchesPython's.

const partsComposeText = `# the engine's own file
services:
  main:
    image: engine:1
    depends_on:
      db: { condition: service_healthy }
  # the second worker, and why
  worker-2:
    image: engine:1
    depends_on:
      main: { condition: service_healthy }
  worker-2-runner:
    image: runner:1
    depends_on: [worker-2]

  db:   # its own database
    image: postgres:17
networks:
  traefik-network:
    external: true
`

func TestCutServicesLeavesOutWholeBlocksAndKeepsEveryOtherByte(t *testing.T) {
	text, cut := cutServices(partsComposeText, map[string]bool{"worker-2": true, "worker-2-runner": true})
	if strings.Join(cut, ",") != "worker-2,worker-2-runner" || strings.Contains(text, "worker-2") {
		t.Fatalf("cut %v:\n%s", cut, text)
	}
	if !strings.HasPrefix(text, "# the engine's own file\nservices:\n  main:\n") ||
		!strings.Contains(text, "  db:   # its own database\n    image: postgres:17\nnetworks:\n") ||
		!strings.HasSuffix(text, "    external: true\n") {
		t.Fatalf("what is kept is not the file's own text:\n%s", text)
	}
	if same, none := cutServices(partsComposeText, map[string]bool{}); same != partsComposeText || len(none) != 0 {
		t.Fatalf("nothing named must leave the file as it was")
	}
	crlf, cut := cutServices(strings.ReplaceAll(partsComposeText, "\n", "\r\n"), map[string]bool{"db": true})
	lf, _ := cutServices(partsComposeText, map[string]bool{"db": true})
	if strings.Join(cut, ",") != "db" || crlf != strings.ReplaceAll(lf, "\n", "\r\n") {
		t.Fatalf("CRLF lines are cut the same way and keep their ends:\n%q", crlf)
	}
}

func TestEndpointHostIsTheHostOfAnyScheme(t *testing.T) {
	for in, want := range map[string]string{
		"postgres://supabase-db:5432": "supabase-db", " HTTP://Kong:8000/x ": "kong", "redis://redis": "redis",
		"supabase-db:5432": "", "": "",
	} {
		if got := endpointHost(in); got != want {
			t.Errorf("endpointHost(%q) = %q, want %q", in, got, want)
		}
	}
	if endpointHost(5) != "" {
		t.Error("a number names no host")
	}
}

func TestValidateSaysWhatAPartGetsWrong(t *testing.T) {
	engine := func(parts string) map[string]string {
		return map[string]string{
			"apps/engine/app.json": manifest("engine", 3, `"compose":"docker-compose.yml",`+
				`"capabilities":[{"name":"workflow"},{"name":"speech"}],"use":[{"capability":"sql"}],"parts":`+parts),
			"apps/engine/docker-compose.yml": partsComposeText,
			"platform-base/pg/app.json":      manifest("pg", 1, `"capabilities":[{"name":"sql"}]`),
		}
	}
	good := `[{"id":"engine-worker-2","services":["worker-2","worker-2-runner"],"title":{"he":"x","en":"x"}},` +
		`{"id":"engine-speech","services":["db"],"title":{"he":"x","en":"x"},"serves":["speech"],` +
		`"when_off":{"alias":{"host":"engine-db","capability":"sql"}}}]`
	expectErrs(t, validation(t, engine(good)))
	bad := `[{"id":"engine","services":["nope","main"],"title":{"he":"x","en":"x"},"extra":1},` +
		`{"id":"Off","services":[],"title":{"he":"x","en":"x"},"serves":["nothing"],"when_off":{"alias":{"host":"x","capability":"kv"}}},` +
		`{"id":"engine-x","services":["main"],"title":{"he":"x","en":"x"},"stores":["data/engine/db"]}]`
	expectErrs(t, validation(t, engine(bad)),
		"engine: parts[0] has the key 'extra', which a part does not have",
		"engine: parts[0] names the service 'nope', which engine's compose does not declare",
		"engine: parts[1] id 'Off' is not an id the state can name (a-z, 0-9, -)",
		"engine: parts[1] names no service — a part is the services it leaves out",
		"engine: parts[1] serves 'nothing', which engine does not provide",
		"engine: parts[1] when_off.alias leaves its name to 'kv', which engine does not require",
		"engine: the service 'main' is in two parts (parts[0] and parts[2])",
		"engine: parts[2] stores 'data/engine/db', which engine's data.paths does not list — a part's store is one of its app's own",
		"part conflict: 'engine' is a part of engine and an app's id — platform.state.yaml names both the same way")

	// what an off part's work goes to (DGO-4038): the app's own service that is in no part, for one the part has
	answers := func(a string) string {
		return `[{"id":"engine-worker-2","services":["worker-2","worker-2-runner"],"title":{"he":"x","en":"x"},"when_off":{"answers":` + a + `}},` +
			`{"id":"engine-speech","services":["db"],"title":{"he":"x","en":"x"}}]`
	}
	expectErrs(t, validation(t, engine(answers(`{"service":"main","for":"worker-2","env":{"MODE":"one"}}`))))
	expectErrs(t, validation(t, engine(answers(`{"service":"db","for":"main","env":{"MODE":1}}`))),
		"engine: parts[0] when_off.answers names 'db' — not a service engine runs whatever its parts are",
		"engine: parts[0] when_off.answers is for 'main', which is not a service of the part",
		"engine: parts[0] when_off.answers env MODE is not text")
}

func TestThePreviousCompileIsWhatGeneratedHolds(t *testing.T) {
	repo := t.TempDir()
	if apps, off, served := previousCompile(repo); apps != nil || len(off) != 0 || len(served) != 0 {
		t.Errorf("no .generated/ is no previous compile: %v %v %v", apps, off, served)
	}
	put(t, repo, ".generated/resolved.json", `{"order": ["n8n"], "migrated": ["n8n", 7, "supabase"]}`)
	put(t, repo, ".generated/parts.off", "n8n-worker-2\nsupabase-studio \n")
	put(t, repo, ".generated/parts.served", "apitools-asr\n")
	apps, off, served := previousCompile(repo)
	if len(apps) != 2 || !apps["n8n"] || !apps["supabase"] || len(off) != 2 || !off["n8n-worker-2"] ||
		!off["supabase-studio"] || len(served) != 1 || !served["apitools-asr"] {
		t.Errorf("previousCompile = %v %v %v", apps, off, served)
	}
	for _, bad := range []string{`{"migrated": "n8n"}`, "not json", `["n8n"]`} {
		put(t, repo, ".generated/resolved.json", bad)
		if apps, _, _ := previousCompile(repo); apps != nil {
			t.Errorf("resolved.json %q is no previous compile, got %v", bad, apps)
		}
	}
}

func TestAStoreHoldsDataWhenItHasAnEntryOrCannotBeListed(t *testing.T) {
	repo := t.TempDir()
	if storeHoldsData(repo, "data/n8n/db") {
		t.Error("a store that is not there holds nothing")
	}
	put(t, repo, "data/n8n/db/PG_VERSION", "17\n")
	if !storeHoldsData(repo, "data/n8n/db") {
		t.Error("a store with an entry holds data")
	}
	store := filepath.Join(repo, "data", "n8n", "db")
	if err := os.Remove(filepath.Join(store, "PG_VERSION")); err != nil {
		t.Fatal(err)
	}
	if storeHoldsData(repo, "data/n8n/db") {
		t.Error("an empty store holds nothing")
	}
	put(t, repo, "data/n8n/file", "x")
	if storeHoldsData(repo, "data/n8n/file") || storeHoldsData(repo, "data/n8n/file/db") {
		t.Error("a file, or a path through one, is no store")
	}
	if runtime.GOOS != "windows" && os.Getuid() != 0 { // root lists any folder
		if err := os.Chmod(store, 0); err != nil {
			t.Fatal(err)
		}
		defer os.Chmod(store, 0o755)
		if !storeHoldsData(repo, "data/n8n/db") {
			t.Error("a store this user may not list is a database server's own: it holds data")
		}
	}
}

func TestAWaitFileNamesTheServicesWhoseStoresRunFromTheirVolume(t *testing.T) {
	repo := t.TempDir()
	if waitsOnVolume(repo, "n8n", []string{"n8n-postgres"}) {
		t.Error("no wait file: nothing waits")
	}
	put(t, repo, "data/.moves/wait/n8n.yml", "# GENERATED\nservices:\n  n8n-postgres:\n    volumes:\n"+
		"    - postgres_storage:/var/lib/postgresql/data\nvolumes:\n  n8n-worker-2:\n    external: true\n")
	if !waitsOnVolume(repo, "n8n", []string{"n8n-postgres"}) {
		t.Error("the wait file names n8n-postgres")
	}
	if waitsOnVolume(repo, "n8n", []string{"n8n-worker-2"}) {
		t.Error("a volume's key under volumes: is no service")
	}
	if waitsOnVolume(repo, "other", []string{"n8n-postgres"}) {
		t.Error("another app's wait file is not n8n's")
	}
}
