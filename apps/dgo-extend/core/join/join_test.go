package join

import (
	"bufio"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/platform/golib/pyoracle"
)

// ── without the oracle ──────────────────────────────────────────────────────────────────────────

// What SignAct signs, line by line, is what platform-base/app-management/signed_act.py builds again to check it
// (DGO-4811; its own test writes the same lines); each act has a nonce of its own, so none can be sent twice.
func TestSignActSignsTheWholeAct(t *testing.T) {
	j, err := New(Config{Office: "phone", Label: "phone", Dir: t.TempDir(), DeclaredBy: "app",
		Decl: &Declaration{Hub: "http://127.0.0.1:1", Direction: "use"}})
	if err != nil {
		t.Fatal(err)
	}
	const path = "/api/apps/notes/enable"
	body := []byte(`{"a":1}`)
	claim := j.SignAct("phone-1a", "dell", "POST", path, body)
	f := strings.Split(claim, " ")
	if len(f) != 6 || f[0] != "v1" || f[1] != "phone-1a" || f[2] != "dell" || len(f[4]) != 32 {
		t.Fatalf("the claim: %q", claim)
	}
	sig, err := base64.StdEncoding.DecodeString(f[5])
	if err != nil {
		t.Fatal(err)
	}
	signs := func(body []byte) bool {
		sum := sha256.Sum256(body)
		msg := strings.Join([]string{"dgo-act/1", "phone-1a", "dell", f[3], f[4], "POST", path, hex.EncodeToString(sum[:])}, "\n")
		return ed25519.Verify(j.id.Ed25519.Public().(ed25519.PublicKey), []byte(msg), sig)
	}
	if !signs(body) || signs([]byte(`{"a":2}`)) {
		t.Fatal("the signature is not over the act as it is sent")
	}
	if next := strings.Split(j.SignAct("phone-1a", "dell", "POST", path, body), " "); next[4] == f[4] {
		t.Fatal("two acts carry one nonce")
	}
}

func TestPyDumpsWritesWhatPythonSigned(t *testing.T) {
	dec := json.NewDecoder(strings.NewReader(`{"v":1,"tag":"a/b+","iv":"x","ct":"שלום 😀\"\\\n","n":null,"t":true,"l":[1,"a"]}`))
	dec.UseNumber()
	var v map[string]any
	if err := dec.Decode(&v); err != nil {
		t.Fatal(err)
	}
	got, err := pyDumps(v)
	if err != nil {
		t.Fatal(err)
	}
	// json.dumps(v, sort_keys=True) in CPython 3.12, byte for byte; \x5c is a backslash, so that every
	// \uXXXX below is the six characters Python writes, not the character
	want := "{\"ct\": \"\x5cu05e9\x5cu05dc\x5cu05d5\x5cu05dd\x5cu2028\x5cud83d\x5cude00\x5c\"\x5c\x5c\x5cn\", " +
		"\"iv\": \"x\", \"l\": [1, \"a\"], \"n\": null, \"t\": true, \"tag\": \"a/b+\", \"v\": 1}"
	if string(got) != want {
		t.Fatalf("pyDumps:\n got %s\nwant %s", got, want)
	}
}

func TestIdentityIsKeptAndNeverReminted(t *testing.T) {
	dir := t.TempDir()
	p := filepath.Join(dir, IdentityFile)
	a, err := LoadOrMint(p)
	if err != nil {
		t.Fatal(err)
	}
	if fi, _ := os.Stat(p); fi.Mode().Perm() != 0o600 {
		t.Fatalf("identity file mode %v, want 0600", fi.Mode().Perm())
	}
	b, err := LoadOrMint(p)
	if err != nil || a.Public() != b.Public() {
		t.Fatalf("a second read is another identity: %v %v / %v", a.Public(), b.Public(), err)
	}
	if fp := a.Public().Fingerprint; !fpRE.MatchString(fp) {
		t.Fatalf("fingerprint %q", fp)
	}
	os.WriteFile(p, []byte("{"), 0o600)
	if _, err := LoadOrMint(p); err == nil {
		t.Fatal("an unreadable identity must be an error, never a new identity")
	}
}

func TestParseDeclaration(t *testing.T) {
	env := func(m map[string]string) func(string) string { return func(k string) string { return m[k] } }
	if d, err := ParseDeclaration(env(nil)); d != nil || err != nil {
		t.Fatalf("no DGO_JOIN is no join: %v %v", d, err)
	}
	d, err := ParseDeclaration(env(map[string]string{"DGO_JOIN": "link.staging.digital-office.co.il", "DGO_JOIN_PIN": "d8ef-3633-d515-cc82", "DGO_JOIN_DIRECTION": "use"}))
	if err != nil || d.Hub != "https://link.staging.digital-office.co.il" || d.Direction != "use" || d.door() != "wss://link.staging.digital-office.co.il/carry" {
		t.Fatalf("%+v %v", d, err)
	}
	for _, bad := range []map[string]string{
		{"DGO_JOIN": "http://link.example.org"},
		{"DGO_JOIN": "https://link.example.org", "DGO_JOIN_PIN": "nope"},
		{"DGO_JOIN": "https://link.example.org", "DGO_JOIN_DIRECTION": "all"},
		{"DGO_JOIN": "DGOJOIN1:e30"},
	} {
		if _, err := ParseDeclaration(env(bad)); err == nil {
			t.Errorf("must be refused: %v", bad)
		}
	}
}

func TestOfferCarriesOnlyPublicMaterial(t *testing.T) {
	id, _ := LoadOrMint(filepath.Join(t.TempDir(), IdentityFile))
	o, err := NewOffer("phone", "הטלפון", "use", []int{3}, id, time.Unix(1_800_000_000, 0))
	if err != nil {
		t.Fatal(err)
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimPrefix(o.Text, offerPrefix))
	if err != nil {
		t.Fatal(err)
	}
	var doc map[string]any
	json.Unmarshal(raw, &doc)
	if doc["office"] != "phone" || doc["direction"] != "use" || doc["label"] != "הטלפון" || doc["expires_at"].(float64) != 1_800_000_600 ||
		fmt.Sprint(doc["used_slots"]) != "[3]" {
		t.Fatalf("offer %v", doc)
	}
	if bytes.Contains(raw, []byte("private")) || bytes.Contains(raw, []byte("seed")) || bytes.Contains(raw, []byte("token")) {
		t.Fatalf("an offer names only public keys: %s", raw)
	}
	if _, err := NewOffer("Phone!", "", "", nil, id, time.Now()); err == nil {
		t.Fatal("an office id pairing.py refuses must be refused here")
	}
}

// ── the oracle: apps/dgo-extend's join_api.Hub, the Python every door runs ────────────────────────

type host struct {
	url string
	t   *testing.T
}

func startHost(t *testing.T, link ...string) *host {
	t.Helper()
	ext := ""
	for d, _ := os.Getwd(); ; d = filepath.Dir(d) {
		if _, err := os.Stat(filepath.Join(d, "apps", "dgo-extend", "join_api.py")); err == nil {
			ext = filepath.Join(d, "apps", "dgo-extend")
			break
		}
		if filepath.Dir(d) == d {
			noOracle(t, "not inside the checkout: no apps/dgo-extend/join_api.py above here")
		}
	}
	if _, err := exec.LookPath("openssl"); err != nil {
		noOracle(t, "no openssl on PATH (pairing.py signs and seals with it)")
	}
	var py []string
	for _, c := range pyoracle.Candidates {
		if _, err := exec.LookPath(c[0]); err == nil {
			py = c
			t.Log(pyoracle.Pinned(c))
			break
		}
	}
	if py == nil {
		noOracle(t, "no python on PATH")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.CommandContext(ctx, py[0], append(append(py[1:], "-B", filepath.Join("testdata", "host.py"), ext, t.TempDir()), link...)...)
	cmd.Stderr = os.Stderr
	out, _ := cmd.StdoutPipe()
	if err := cmd.Start(); err != nil {
		cancel()
		t.Fatal(err)
	}
	t.Cleanup(func() { cancel(); cmd.Wait() })
	line, err := bufio.NewReader(out).ReadString('\n')
	if err != nil || !strings.HasPrefix(line, "PORT ") {
		t.Fatalf("the oracle host did not start: %q %v", line, err)
	}
	return &host{url: "http://127.0.0.1:" + strings.TrimSpace(line[5:]), t: t}
}

func noOracle(t *testing.T, why string) {
	t.Helper()
	if os.Getenv("DGO_ORACLE_REQUIRED") == "1" {
		t.Fatal("DGO_ORACLE_REQUIRED=1 and " + why)
	}
	t.Skip(why)
}

func (h *host) do(method, path string, body any) map[string]any {
	h.t.Helper()
	b, _ := json.Marshal(body)
	req, _ := http.NewRequest(method, h.url+path, bytes.NewReader(b))
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		h.t.Fatal(err)
	}
	defer resp.Body.Close()
	var doc map[string]any
	json.NewDecoder(resp.Body).Decode(&doc)
	if resp.StatusCode != 200 {
		h.t.Fatalf("%s %s: %d %v", method, path, resp.StatusCode, doc)
	}
	return doc
}

func (h *host) identity() Public {
	id := h.do("GET", "/ctl/host", nil)["identity"].(map[string]any)
	return Public{Ed25519: id["ed25519"].(string), WG: id["wg"].(string)}
}

func joinerOf(t *testing.T, h *host, office, pin string) *Joiner {
	t.Helper()
	j, err := New(Config{Office: office, Label: "הטלפון", Dir: t.TempDir(), DeclaredBy: "app",
		Decl: &Declaration{Hub: h.url, Pin: pin, Direction: "use"}})
	if err != nil {
		t.Fatal(err)
	}
	return j
}

func TestOracleJoinByApproval(t *testing.T) {
	h := startHost(t)
	hostID := h.identity()
	j := joinerOf(t, h, "phone", Fingerprint(hostID.Ed25519, hostID.WG))
	ctx := context.Background()

	if s := j.Step(ctx); s["state"] != "waiting" {
		t.Fatalf("first pass: %v", s)
	}
	// the host's screen shows the request with the fingerprint the phone shows
	h.do("POST", "/ctl/approve", map[string]any{"office": "phone"})
	if s := j.Step(ctx); s["state"] != "joined" || s["peer"] != "vps1" {
		t.Fatalf("after the approval: %v", s)
	}
	recs, tokens, err := j.Records()
	if err != nil {
		t.Fatal(err)
	}
	r := recs["vps1"]
	tun := r["tunnel"].(map[string]any)
	links := r["links"].([]any)[0].(map[string]any)
	if tokens["vps1"] == "" || r["kind"] != "paired" || tun["door"] != "wss://link.example.org/carry" ||
		tun["role"] != "joiner" || links["office"] != "phone" || links["direction"] != "serve" {
		t.Fatalf("the record the join wrote: %v (token %t)", r, tokens["vps1"] != "")
	}
	// the host wrote its half: the phone, riding its door
	theirs := h.do("GET", "/ctl/host", nil)["records"].(map[string]any)["phone"].(map[string]any)
	if theirs["pair_id"] != r["pair_id"] || theirs["identity"].(map[string]any)["ed25519"] != j.Identity().Ed25519 {
		t.Fatalf("the host's record of the phone: %v", theirs)
	}
	// the store is the truth, 0600, and a second pass asks nothing
	if fi, _ := os.Stat(filepath.Join(j.c.Dir, StoreFile)); fi.Mode().Perm() != 0o600 {
		t.Fatalf("store mode %v", fi.Mode().Perm())
	}
	if s := j.Step(ctx); s["state"] != "joined" {
		t.Fatalf("a joined office asks again: %v", s)
	}
	if st := j.Status(); st["declared_by"] != "app" || st["fingerprint"] != j.Identity().Fingerprint || len(st["joined"].(map[string]any)) != 1 {
		t.Fatalf("status %v", st)
	} else if b, _ := json.Marshal(st); bytes.Contains(b, []byte(tokens["vps1"])) {
		t.Fatal("the status shows the link token")
	}
}

// toward sends the invite's https://link.example.org to the oracle's port: the invite is used as it was minted.
type toward string

func (to toward) RoundTrip(r *http.Request) (*http.Response, error) {
	out := r.Clone(r.Context())
	out.URL.Scheme, out.URL.Host = "http", strings.TrimPrefix(string(to), "http://")
	return http.DefaultTransport.RoundTrip(out)
}

func TestOracleJoinByAnInviteGivenOnTheScreen(t *testing.T) {
	h := startHost(t)
	inv := h.do("POST", "/ctl/invite", map[string]any{"office": "phone", "direction": "serve"})
	text, _ := inv["text"].(string)
	ctx := context.Background()
	dir := t.TempDir()
	client := &http.Client{Transport: toward(h.url)}
	j, err := New(Config{Office: "phone", Dir: dir, Client: client})
	if err != nil {
		t.Fatal(err)
	}
	if _, code, err := j.Take(ctx, "DGOPAIR1:"+text[9:], "use"); code != 400 || err == nil {
		t.Fatalf("an offer where an invite is asked: %d %v", code, err)
	}
	st, code, err := j.Take(ctx, text, "use")
	if err != nil || code != 200 || st["state"] != "joined" || st["declared_by"] != "screen" {
		t.Fatalf("an invite joins with nobody: %d %v %v", code, st, err)
	}
	if c, _ := st["code"].(map[string]any); c["hub"] != "https://link.example.org" {
		t.Fatalf("the status names the host the code names: %v", st)
	}
	if b, _ := json.Marshal(st); bytes.Contains(b, []byte(text[9:30])) {
		t.Fatal("the status shows the code, which holds the invite's key")
	}
	// a restart carries it: the code is in the store, the record is the truth
	j, _ = New(Config{Office: "phone", Dir: dir, Client: client})
	if s := j.Step(ctx); s["state"] != "joined" || s["peer"] != "vps1" {
		t.Fatalf("after a restart: %v", s)
	}
	if s := j.Drop(); s["state"] != "off" || len(s["joined"].(map[string]any)) != 1 {
		t.Fatalf("dropping the code keeps the link it wrote: %v", s)
	}

	other, _ := New(Config{Office: "other", Dir: t.TempDir(), Client: client})
	if _, code, err := other.Take(ctx, text, "use"); code != 409 || err == nil {
		t.Fatalf("an invite for «phone» given to «other»: %d %v", code, err)
	}
	d, _ := ParseDeclaration(func(k string) string { return map[string]string{"DGO_JOIN": text}[k] })
	declared, _ := New(Config{Office: "other", Dir: t.TempDir(), Client: client, Decl: d, DeclaredBy: "env"})
	if s := declared.Step(ctx); s["state"] != "failed" {
		t.Fatalf("declared, an invite for «phone» must not admit «other» either: %v", s)
	}
	if _, code, _ := declared.Take(ctx, text, "use"); code != 409 {
		t.Fatalf("a code given while the app declares a door: %d", code)
	}
}

// A host this phone holds through one door is never replaced by a grant through another: an invite from
// elsewhere whose grant names «vps1» takes neither vps1's keys nor its token (join_api._complete).
// A phone is «phone» until a herd says which phone it is (Config.Adopt, DGO-3686): the host mints the invite
// for an office by name, and the phone that takes it — having joined nothing — is that office from then on.
func TestOracleTheFirstInviteNamesAPhone(t *testing.T) {
	h := startHost(t)
	inv := h.do("POST", "/ctl/invite", map[string]any{"office": "phone-dana", "direction": "serve"})
	text, _ := inv["text"].(string)
	ctx := context.Background()
	dir := t.TempDir()
	client := &http.Client{Transport: toward(h.url)}
	j, err := New(Config{Office: "phone", Adopt: true, Dir: dir, Client: client})
	if err != nil {
		t.Fatal(err)
	}
	st, code, err := j.Take(ctx, text, "use")
	if err != nil || code != 200 || st["state"] != "joined" || st["office"] != "phone-dana" || j.Office() != "phone-dana" {
		t.Fatalf("an invite for «phone-dana» taken by a phone with no name of its own: %d %v %v (office %s)", code, st, err, j.Office())
	}
	records, _, err := j.Records()
	if err != nil || len(records) != 1 {
		t.Fatalf("the record the join wrote: %v %v", records, err)
	}
	for host, rec := range records {
		if b, _ := json.Marshal(rec["links"]); !bytes.Contains(b, []byte(`"office":"phone-dana"`)) {
			t.Fatalf("the record of %s links another office: %s", host, b)
		}
	}
	// a restart keeps the name: it is in the store, beside the record that knows it
	j, err = New(Config{Office: "phone", Adopt: true, Dir: dir, Client: client})
	if err != nil || j.Office() != "phone-dana" {
		t.Fatalf("after a restart the phone is %q: %v", j.Office(), err)
	}
	// …and a name another office knows it by is never changed. A code from an office whose pair stands is that same
	// connection: nothing is asked, and the code is not spent
	next := h.do("POST", "/ctl/invite", map[string]any{"office": "phone-ron", "direction": "serve"})
	alive := true
	j.c.Alive = func(string) bool { return alive }
	pair := func() any { recs, _, _ := j.Records(); return recs["vps1"]["pair_id"] }
	since := records["vps1"]["paired_at"]
	first := pair()
	if st, code, err := j.Take(ctx, next["text"].(string), "use"); code != 200 || err != nil || st["state"] != "joined" || j.Office() != "phone-dana" || pair() != first {
		t.Fatalf("a second code from an office it holds: %d %v %v (office %s)", code, st, err, j.Office())
	}
	// where that pair is dead, the code makes it again — under the name THIS invite gives, which is the pair's alone
	alive = false
	if st, code, err := j.Take(ctx, next["text"].(string), "use"); code != 200 || err != nil || st["state"] != "joined" || pair() == first {
		t.Fatalf("a code for a pair that is dead: %d %v %v", code, st, err)
	}
	if recs, _, _ := j.Records(); since == nil || recs["vps1"]["since"] != since {
		t.Fatalf("a pair made again since %v, and it was first made %v", recs["vps1"]["since"], since)
	}
	if j.NameTo("vps1") != "phone-ron" || j.Office() != "phone-dana" || j.NameTo("another") != "phone-dana" {
		t.Fatalf("named %q to vps1, itself %q", j.NameTo("vps1"), j.Office())
	}
	// the pair ended from here: the record, the token and the code go, and the loop does not join it again
	if code, err := j.Forget("nobody"); code != 404 || err == nil {
		t.Fatalf("forgetting an office it does not hold: %d %v", code, err)
	}
	if code, err := j.Forget("vps1"); code != 200 || err != nil {
		t.Fatalf("forgetting vps1: %d %v", code, err)
	}
	recs, tokens, _ := j.Records()
	if s := j.Step(ctx); s["state"] != "off" || len(recs) != 0 || len(tokens) != 0 || len(j.Status()["joined"].(map[string]any)) != 0 {
		t.Fatalf("after the pair was ended: %v, %d records, %d tokens", s, len(recs), len(tokens))
	}
	// an office that says its own name is never named by an invite
	fixed, _ := New(Config{Office: "other", Dir: t.TempDir(), Client: client})
	if _, code, err := fixed.Take(ctx, next["text"].(string), "use"); code != 409 || err == nil || fixed.Office() != "other" {
		t.Fatalf("an office with a name of its own took an invite's: %d %v (office %s)", code, err, fixed.Office())
	}
}

func TestOracleAnotherDoorNeverReplacesAHostThePhoneHolds(t *testing.T) {
	h := startHost(t)
	evil := startHost(t, "evil.example.org") // its office calls itself vps1 too
	ctx := context.Background()
	j := joinerOf(t, h, "phone", "")
	j.Step(ctx)
	h.do("POST", "/ctl/approve", map[string]any{"office": "phone"})
	if s := j.Step(ctx); s["state"] != "joined" {
		t.Fatalf("%v", s)
	}
	before, tokens, _ := j.Records()
	inv := evil.do("POST", "/ctl/invite", map[string]any{"office": "phone"})["text"].(string)
	j.c.Decl, j.c.Client = nil, &http.Client{Transport: toward(evil.url)}
	if s, _, _ := j.Take(ctx, inv, "use"); s["state"] != "failed" || !strings.Contains(s["error"].(string), "another door") {
		t.Fatalf("a grant naming vps1 through another door: %v", s)
	}
	after, tokensAfter, _ := j.Records()
	if fmt.Sprint(after) != fmt.Sprint(before) || tokensAfter["vps1"] != tokens["vps1"] {
		t.Fatal("the record of vps1 was replaced through another door")
	}
}

// The screen reads the joiner while a pass waits on a hub that does not answer: it is answered at once.
func TestTheStateIsReadWhileAPassWaitsOnTheHub(t *testing.T) {
	stall := make(chan struct{})
	slow := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { <-stall }))
	defer slow.Close()
	defer close(stall)
	j, err := New(Config{Office: "phone", Dir: t.TempDir(), Decl: &Declaration{Hub: slow.URL, Direction: "use"}})
	if err != nil {
		t.Fatal(err)
	}
	go j.Step(context.Background())
	time.Sleep(100 * time.Millisecond) // the pass is inside its POST /join
	done := make(chan map[string]any)
	go func() { done <- j.Status() }()
	select {
	case st := <-done:
		if st["office"] != "phone" {
			t.Fatalf("%v", st)
		}
	case <-time.After(time.Second):
		t.Fatal("the screen's read waited on the hub")
	}
}

func TestOracleRefusesWhatAPartyInTheMiddleChanged(t *testing.T) {
	h := startHost(t)
	hostID := h.identity()
	ctx := context.Background()
	for _, c := range []struct{ mode, says string }{
		{"wg", "WireGuard"},              // the cleartext tunnel key swapped: the signature holds, the grant does not
		{"ct", "signature on the reply"}, // a byte of the seal: the signature over it breaks first
	} {
		j := joinerOf(t, h, "phone-"+c.mode, hostID.Ed25519)
		if s := j.Step(ctx); s["state"] != "waiting" {
			t.Fatalf("%s: %v", c.mode, s)
		}
		h.do("POST", "/ctl/approve", map[string]any{"office": "phone-" + c.mode})
		h.do("POST", "/ctl/tamper", map[string]any{"mode": c.mode})
		s := j.Step(ctx)
		if s["state"] != "failed" || !strings.Contains(s["error"].(string), c.says) {
			t.Fatalf("%s: a tampered reply must be refused saying %q: %v", c.mode, c.says, s)
		}
		if recs, _, _ := j.Records(); len(recs) != 0 {
			t.Fatalf("%s: a refused reply wrote %v", c.mode, recs)
		}
	}
}

func TestOracleWrongPinAndRefusal(t *testing.T) {
	h := startHost(t)
	ctx := context.Background()
	other, _ := LoadOrMint(filepath.Join(t.TempDir(), IdentityFile))
	j := joinerOf(t, h, "phone", other.Public().Ed25519)
	j.Step(ctx)
	h.do("POST", "/ctl/approve", map[string]any{"office": "phone"})
	if s := j.Step(ctx); s["state"] != "failed" || j.restUntil.Sub(time.Now()) < 10*time.Minute {
		t.Fatalf("a reply from an office the pin does not name: %v (rests %v)", s, time.Until(j.restUntil))
	}

	k := joinerOf(t, h, "phone-no", "")
	k.Step(ctx)
	h.do("POST", "/ctl/refuse", map[string]any{"office": "phone-no"})
	if s := k.Step(ctx); s["state"] != "refused" {
		t.Fatalf("a refused request: %v", s)
	}
	if s := k.Step(ctx); s["state"] != "refused" {
		t.Fatalf("a refused office asks again at once: %v", s)
	}
}
