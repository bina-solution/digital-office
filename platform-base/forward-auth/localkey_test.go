package main

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The local key (localkey.go, DGO-2793): the app on the office's own computer proves a key it holds and gets this
// service's ordinary session — on a door of its own, to a program and never to a page, once per nonce, for the one
// account the key was enrolled for, and for nobody the moment the key, the account or the rule says no.

const localDoorHost = "127.0.0.1:9079"

// localServer is testServer with the door on: a keys file in a fresh folder.
func localServer(t *testing.T) *server {
	t.Helper()
	s := testServer(t)
	s.localKeys = &localKeys{path: filepath.Join(t.TempDir(), "local-keys")}
	return s
}

// enrolled makes a pair and enrols its public half for user.
func enrolled(t *testing.T, s *server, user string) (ed25519.PrivateKey, string) {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	k, err := s.localKeys.add(pub, user, "test "+localKeyID(pub), time.Now()) // a name of its own: a name is one app
	if err != nil {
		t.Fatalf("enrol: %v", err)
	}
	return priv, k.ID
}

func doorReq(path string, body any) *http.Request {
	j, _ := json.Marshal(body)
	r := httptest.NewRequest("POST", "http://"+localDoorHost+path, bytes.NewReader(j))
	r.Host = localDoorHost
	r.Header.Set("Content-Type", "application/json")
	return r
}

func door(s *server, r *http.Request) *httptest.ResponseRecorder {
	w := httptest.NewRecorder()
	s.localDoor().ServeHTTP(w, r)
	return w
}

// hello asks for a nonce and returns it.
func hello(t *testing.T, s *server, id string) string {
	t.Helper()
	w := door(s, doorReq("/local/hello", map[string]string{"id": id}))
	var got struct {
		Nonce string `json:"nonce"`
		Until int64  `json:"until"`
	}
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &got) != nil || got.Nonce == "" || got.Until <= time.Now().Unix() {
		t.Fatalf("hello answered %d %s", w.Code, w.Body)
	}
	return got.Nonce
}

func signFor(priv ed25519.PrivateKey, external, id, nonce string) string {
	return base64.StdEncoding.EncodeToString(ed25519.Sign(priv, localKeyMessage(external, id, nonce)))
}

func enter(s *server, id, nonce, sig string) *httptest.ResponseRecorder {
	return door(s, doorReq("/local/enter", map[string]string{"id": id, "nonce": nonce, "sig": sig}))
}

// 1. The key's answer opens the ordinary session of the account it was enrolled for.
func TestALocalKeyOpensTheAccountsOrdinarySession(t *testing.T) {
	s := localServer(t)
	priv, id := enrolled(t, s, "owner")
	nonce := hello(t, s, id)
	w := enter(s, id, nonce, signFor(priv, s.external, id, nonce))
	var got struct {
		User   string `json:"user"`
		Cookie struct {
			Name, Value, URL, Domain string
			Secure                   bool
			Expires                  int64
		} `json:"cookie"`
	}
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &got) != nil {
		t.Fatalf("enter answered %d %s", w.Code, w.Body)
	}
	if got.User != "owner" || got.Cookie.Name != cookieName || got.Cookie.URL != s.external || got.Cookie.Secure != s.secureCookie {
		t.Fatalf("the answer names %+v", got)
	}
	if w.Header().Get("Cache-Control") != "no-store" || len(w.Result().Cookies()) != 0 {
		t.Fatalf("the answer is kept, or sets a cookie on the door's own host: %v", w.Header())
	}
	// the value IS a session of this service: the gate reads it as the form's own
	r := httptest.NewRequest("GET", "/whoami", nil)
	r.AddCookie(&http.Cookie{Name: got.Cookie.Name, Value: got.Cookie.Value})
	sess, err := s.sign.read(r, time.Now(), s.store())
	if err != nil || sess.User.Name != "owner" || sess.Exp.Unix() != got.Cookie.Expires {
		t.Fatalf("the cookie does not read as owner's session: %v %+v", err, sess)
	}
	if left := time.Until(sess.Exp); left > s.sign.ttl || left < s.sign.ttl-time.Minute {
		t.Fatalf("the session lasts %s, not a session's life %s", left, s.sign.ttl)
	}
}

// 2. A nonce is good once, for the id it was handed to, for a minute; and a signature is for THIS office.
func TestALocalKeysAnswerIsRefused(t *testing.T) {
	s := localServer(t)
	priv, id := enrolled(t, s, "owner")
	_, otherPriv, _ := ed25519.GenerateKey(rand.Reader)
	otherPrivEnrolled, otherID := enrolled(t, s, "owner")
	_ = otherPrivEnrolled

	refused := func(name string, w *httptest.ResponseRecorder) {
		t.Helper()
		if w.Code != http.StatusForbidden || strings.TrimSpace(w.Body.String()) != `{"error":"refused"}` {
			t.Fatalf("%s: answered %d %s", name, w.Code, w.Body)
		}
	}

	n := hello(t, s, id)
	good := signFor(priv, s.external, id, n)
	if w := enter(s, id, n, good); w.Code != 200 {
		t.Fatalf("the first answer: %d %s", w.Code, w.Body)
	}
	refused("the same answer again", enter(s, id, n, good))
	refused("the same nonce with a new right signature", enter(s, id, n, signFor(priv, s.external, id, n)))

	n = hello(t, s, id)
	refused("another key's signature", enter(s, id, n, signFor(otherPriv, s.external, id, n)))

	n = hello(t, s, id)
	refused("a signature made for another office", enter(s, id, n, signFor(priv, "http://auth.other.example", id, n)))

	n = hello(t, s, otherID)
	refused("a nonce handed to another id", enter(s, id, n, signFor(priv, s.external, id, n)))

	n = hello(t, s, id)
	refused("a signature over another nonce", enter(s, id, n, signFor(priv, s.external, id, "x"+n)))

	n = hello(t, s, id)
	refused("no signature", enter(s, id, n, ""))

	// a nonce this service did not make: random bytes of the right length, one changed letter, another office's
	made := make([]byte, 32)
	rand.Read(made)
	forged := base64.RawURLEncoding.EncodeToString(made)
	refused("a nonce nobody made", enter(s, id, forged, signFor(priv, s.external, id, forged)))
	n = hello(t, s, id)
	bent := n[:20] + map[bool]string{true: "A", false: "B"}[n[20] != 'A'] + n[21:]
	refused("a nonce with one letter changed", enter(s, id, bent, signFor(priv, s.external, id, bent)))
	// a nonce has one spelling: a line break inside it, or its last letter written with its spare bits set, is the
	// same bytes to a lenient reader and another string to the spent list — neither is a nonce here
	n = hello(t, s, id)
	broken := n[:10] + "\n" + n[10:]
	refused("a nonce with a line break in it", enter(s, id, broken, signFor(priv, s.external, id, broken)))
	const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
	respelt := n[:42] + string(letters[strings.IndexByte(letters, n[42])|1])
	if raw, err := base64.RawURLEncoding.DecodeString(respelt); err != nil || len(raw) != 32 || respelt == n {
		t.Fatalf("the test's other spelling is not one: %v", err)
	}
	refused("a nonce spelt another way", enter(s, id, respelt, signFor(priv, s.external, id, respelt)))
	other := localServer(t)
	other.sign = &signer{key: []byte("another office's secret, 32 bytes long!!"), ttl: time.Hour}
	theirs, _, _ := other.newLocalNonce(id, time.Now())
	refused("a nonce another office made", enter(s, id, theirs, signFor(priv, s.external, id, theirs)))

	// a nonce older than its minute
	old, _, _ := s.newLocalNonce(id, time.Now().Add(-2*localNonceTTL))
	refused("a nonce two minutes old", enter(s, id, old, signFor(priv, s.external, id, old)))
	if until, live := s.localNonceLive(n, id, time.Now()); !live || time.Until(until) > localNonceTTL || time.Until(until) < localNonceTTL-5*time.Second {
		t.Fatalf("a new nonce lives %s, want a minute", time.Until(until))
	}

	// a wrong answer does NOT cost the key its nonce: only its right answer spends it (so nobody else can)
	n = hello(t, s, id)
	refused("a wrong answer", enter(s, id, n, signFor(otherPriv, s.external, id, n)))
	if w := enter(s, id, n, signFor(priv, s.external, id, n)); w.Code != 200 {
		t.Fatalf("the right answer after somebody's wrong one on the same nonce: %d %s", w.Code, w.Body)
	}
}

// 3. An id nobody enrolled gets a nonce exactly as an enrolled one does, and the one refusal — even when the
// stand-in key its answer is checked against would say «valid».
func TestAnUnknownKeyLearnsNothing(t *testing.T) {
	s := localServer(t)
	_, priv, _ := ed25519.GenerateKey(rand.Reader)
	id := localKeyID(priv.Public().(ed25519.PublicKey))
	n := hello(t, s, id)
	w := enter(s, id, n, signFor(priv, s.external, id, n))
	if w.Code != http.StatusForbidden || strings.TrimSpace(w.Body.String()) != `{"error":"refused"}` {
		t.Fatalf("an unknown key: %d %s", w.Code, w.Body)
	}
	// the stand-in key is one nobody can sign for; were it ever one somebody could, «not enrolled» still comes first
	was := localNoKey
	localNoKey = priv.Public().(ed25519.PublicKey)
	defer func() { localNoKey = was }()
	n = hello(t, s, id)
	if !ed25519.Verify(localNoKey, localKeyMessage(s.external, id, n), ed25519.Sign(priv, localKeyMessage(s.external, id, n))) {
		t.Fatal("the test's own signature does not verify")
	}
	if w := enter(s, id, n, signFor(priv, s.external, id, n)); w.Code != http.StatusForbidden {
		t.Fatalf("an id nobody enrolled, with an answer that verifies under the stand-in key: %d %s", w.Code, w.Body)
	}
	localNoKey = was
	if len(localNoKey) != ed25519.PublicKeySize || bytes.Equal(localNoKey, make([]byte, ed25519.PublicKeySize)) {
		t.Fatalf("the stand-in key is %d bytes, or all zeros (a point anyone can sign for)", len(localNoKey))
	}
	if len(s.localUsed.until) != 0 {
		t.Fatalf("an unknown key's answers left %d spent nonce(s)", len(s.localUsed.until))
	}
	for _, bad := range []string{"", "short", strings.Repeat("g", 16), strings.Repeat("A", 16), strings.Repeat("a", 17)} {
		if w := door(s, doorReq("/local/hello", map[string]string{"id": bad})); w.Code != http.StatusBadRequest {
			t.Fatalf("hello with id %q answered %d", bad, w.Code)
		}
		if w := enter(s, bad, "n", "s"); w.Code != http.StatusBadRequest {
			t.Fatalf("enter with id %q answered %d", bad, w.Code)
		}
	}
}

// 4. The key, the account and the rule each end it at the next request.
func TestALocalKeyStopsWhenItsKeyOrAccountDoes(t *testing.T) {
	answer := func(s *server, priv ed25519.PrivateKey, id string) int {
		n := hello(t, s, id)
		return enter(s, id, n, signFor(priv, s.external, id, n)).Code
	}

	s := localServer(t)
	priv, id := enrolled(t, s, "owner")
	if c := answer(s, priv, id); c != 200 {
		t.Fatalf("before: %d", c)
	}
	if _, ok, err := s.localKeys.revoke(id); !ok || err != nil {
		t.Fatalf("revoke: %v %v", ok, err)
	}
	if c := answer(s, priv, id); c != http.StatusForbidden {
		t.Fatalf("a revoked key answered %d", c)
	}

	s = localServer(t)
	priv, id = enrolled(t, s, "owner")
	delete(s.users.byName, "owner")
	if c := answer(s, priv, id); c != http.StatusForbidden {
		t.Fatalf("a key of a deleted account answered %d", c)
	}

	s = localServer(t)
	priv, id = enrolled(t, s, "owner")
	s.users.byName["owner"].unusable = true
	if c := answer(s, priv, id); c != http.StatusForbidden {
		t.Fatalf("a key of an account with no password answered %d", c)
	}

	s = localServer(t)
	priv, id = enrolled(t, s, "owner")
	was := secondStep
	secondStep = map[string]bool{"owner": true}
	defer func() { secondStep = was }()
	if c := answer(s, priv, id); c != http.StatusForbidden {
		t.Fatalf("a key of an account with a second step answered %d", c)
	}
	secondStep = was

	// a keys file that does not read: nobody is signed in by it, and the door says the one refusal
	s = localServer(t)
	priv, id = enrolled(t, s, "owner")
	if err := os.WriteFile(s.localKeys.path, []byte("{not a key\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if c := answer(s, priv, id); c != http.StatusForbidden {
		t.Fatalf("a broken keys file answered %d", c)
	}

	// the door with no keys configured (a server built without FORWARD_AUTH_LOCAL_LISTEN never serves it; if it did)
	s = testServer(t)
	if c := enter(s, strings.Repeat("a", 16), "n", "s").Code; c != http.StatusForbidden {
		t.Fatalf("a server with no local keys answered %d", c)
	}
}

// 5. The door answers a program on this machine, never a page: each mark of a browser, a foreign Host, a GET or a
// form is refused before a nonce is made.
func TestTheLocalDoorIsNotABrowsersDoor(t *testing.T) {
	s := localServer(t)
	_, id := enrolled(t, s, "owner")
	body := map[string]string{"id": id}
	cases := map[string]func(*http.Request){
		"Origin":             func(r *http.Request) { r.Header.Set("Origin", "http://evil.example") },
		"Origin null":        func(r *http.Request) { r.Header.Set("Origin", "null") },
		"Referer":            func(r *http.Request) { r.Header.Set("Referer", "http://console.localhost/") },
		"Sec-Fetch-Site":     func(r *http.Request) { r.Header.Set("Sec-Fetch-Site", "cross-site") },
		"a form":             func(r *http.Request) { r.Header.Set("Content-Type", "application/x-www-form-urlencoded") },
		"text/plain":         func(r *http.Request) { r.Header.Set("Content-Type", "text/plain") },
		"no content type":    func(r *http.Request) { r.Header.Del("Content-Type") },
		"GET":                func(r *http.Request) { r.Method = "GET" },
		"the edge's host":    func(r *http.Request) { r.Host = "auth.localhost" },
		"a LAN address":      func(r *http.Request) { r.Host = "192.168.1.20:9079" },
		"a rebinding name":   func(r *http.Request) { r.Host = "127.0.0.1.evil.example:9079" },
		"the container name": func(r *http.Request) { r.Host = "forward-auth:9079" },
	}
	for name, spoil := range cases {
		r := doorReq("/local/hello", body)
		spoil(r)
		if w := door(s, r); w.Code != http.StatusForbidden {
			t.Errorf("%s: answered %d %s", name, w.Code, w.Body)
		}
	}
	if w := door(s, func() *http.Request {
		r := doorReq("/local/hello", body)
		r.Header.Set("Origin", "http://evil.example")
		return r
	}()); strings.Contains(w.Body.String(), "nonce") {
		t.Fatalf("a refused caller was handed a nonce: %s", w.Body)
	}
	for _, host := range []string{"127.0.0.1:9079", "localhost:9079", "[::1]:9079", "127.0.0.1", "LOCALHOST:1"} {
		r := doorReq("/local/hello", body)
		r.Host = host
		if w := door(s, r); w.Code != 200 {
			t.Errorf("Host %s: answered %d", host, w.Code)
		}
	}
	// a body past the door's size is not read to its end
	big := doorReq("/local/hello", map[string]string{"id": id, "nonce": strings.Repeat("x", 2*localBodyMax)})
	if w := door(s, big); w.Code != http.StatusBadRequest {
		t.Fatalf("an oversized body answered %d", w.Code)
	}
	// the health probe is a plain GET, as the service's own
	if w := door(s, httptest.NewRequest("GET", "http://"+localDoorHost+"/healthz", nil)); w.Code != 200 {
		t.Fatalf("healthz on the door answered %d", w.Code)
	}
	if w := door(s, doorReq("/login", body)); w.Code != http.StatusNotFound {
		t.Fatalf("the door serves /login: %d", w.Code)
	}
}

// 6. The edge-facing routes know nothing of the door: whatever reaches the service through the edge meets no /local.
func TestTheEdgeDoesNotServeTheLocalDoor(t *testing.T) {
	s := localServer(t)
	priv, id := enrolled(t, s, "owner")
	n := hello(t, s, id)
	for _, path := range []string{"/local/hello", "/local/enter", "/local/", "/local"} {
		for _, host := range []string{"auth.localhost", "console.localhost", localDoorHost} { // as the edge sends it, and as the door hears it
			r := doorReq(path, map[string]string{"id": id, "nonce": n, "sig": signFor(priv, s.external, id, n)})
			r.Host = host
			w := httptest.NewRecorder()
			s.routes().ServeHTTP(w, r)
			if w.Code != http.StatusNotFound {
				t.Errorf("the edge-facing mux answered %s for host %s with %d", path, host, w.Code)
			}
		}
	}
}

// 7. Nobody's wrong answers lock the key out: a signature cannot be guessed, so nothing is counted towards a block —
// after any number of wrong answers naming the key's id, with and without a hello, from the app's own address, the
// right answer opens at once. (A count of five here WAS a way for any program on the machine to shut the app out.)
func TestWrongLocalAnswersNeverLockTheKeyOut(t *testing.T) {
	s := localServer(t)
	priv, id := enrolled(t, s, "owner")
	_, wrong, _ := ed25519.GenerateKey(rand.Reader)
	for i := 0; i < 4*limitFails; i++ {
		n := hello(t, s, id)
		if w := enter(s, id, n, signFor(wrong, s.external, id, n)); w.Code != http.StatusForbidden {
			t.Fatalf("wrong answer %d: %d", i+1, w.Code)
		}
		if w := enter(s, id, "no-hello-was-said", "garbage"); w.Code != http.StatusForbidden {
			t.Fatalf("garbage %d: %d", i+1, w.Code)
		}
	}
	n := hello(t, s, id)
	if w := enter(s, id, n, signFor(priv, s.external, id, n)); w.Code != 200 {
		t.Fatalf("after %d wrong answers the right one got %d %s", 8*limitFails, w.Code, w.Body)
	}
	// and the password form's own limits never heard of the door
	if n := len(s.limit.by); n != 0 {
		t.Fatalf("the door charged the sign-in form's limiter with %d key(s)", n)
	}
}

// 7b. A name is one app on one computer: a new key under a name the account already has replaces that one, so an
// app that lost its key and enrols again leaves no key nobody holds — and the file never fills with them.
func TestANewKeyUnderTheSameNameReplacesTheOld(t *testing.T) {
	s := localServer(t)
	now := time.Now()
	key := func() []byte { p, _, _ := ed25519.GenerateKey(rand.Reader); return p }
	first, _ := s.localKeys.add(key(), "owner", "app@pc", now)
	for i := 0; i < 3*localKeysMax; i++ { // enrolled again and again under its name: always one line
		if _, err := s.localKeys.add(key(), "owner", "app@pc", now); err != nil {
			t.Fatalf("enrolment %d under the same name: %v", i+2, err)
		}
	}
	list, _ := s.localKeys.list()
	if len(list) != 1 || list[0].ID == first.ID {
		t.Fatalf("after re-enrolling under one name: %+v", list)
	}
	if _, ok := s.enrolledKey(first.ID, now); ok {
		t.Fatal("the replaced key still signs in")
	}
	// the same name of ANOTHER account, and another name of the same account, are other apps
	s.localKeys.add(key(), "guest", "app@pc", now)
	s.localKeys.add(key(), "owner", "app@laptop", now)
	if list, _ := s.localKeys.list(); len(list) != 3 {
		t.Fatalf("other accounts' and other names' keys were replaced too: %+v", list)
	}
}

// 8. A hello is held nowhere: whoever knocks, however often and whatever id it names — the app's own included — the
// app's nonce is still good when its answer comes, and the only thing the service remembers is a nonce that already
// carried a right answer, until it ends.
func TestTheDoorHoldsNothingForAHello(t *testing.T) {
	s := localServer(t)
	privA, a := enrolled(t, s, "owner")
	_, b := enrolled(t, s, "owner2-does-not-matter-here")
	_, stranger, _ := ed25519.GenerateKey(rand.Reader)
	unknown := localKeyID(stranger.Public().(ed25519.PublicKey))

	mine := hello(t, s, a) // the app said hello…
	seen := map[string]bool{mine: true}
	for i := 0; i < 500; i++ { // …and everybody knocks: a stranger's id, another enrolled key, and the app's OWN id
		for _, id := range []string{unknown, b, a} {
			n := hello(t, s, id)
			if seen[n] {
				t.Fatal("the same nonce was handed out twice")
			}
			seen[n] = true
		}
	}
	if n := len(s.localUsed.until); n != 0 {
		t.Fatalf("the service remembers %d thing(s) after 1500 hellos, want nothing", n)
	}
	if w := enter(s, a, mine, signFor(privA, s.external, a, mine)); w.Code != 200 {
		t.Fatalf("the app's answer after the flood: %d %s", w.Code, w.Body)
	}
	if n := len(s.localUsed.until); n != 1 {
		t.Fatalf("after one right answer the service remembers %d spent nonce(s), want 1", n)
	}

	// the spent list: a nonce once, forgotten when it ends, and never more than its bound
	var u localUsed
	now := time.Now()
	if !u.spend("n1", a, now.Add(time.Minute), now) || u.spend("n1", a, now.Add(time.Minute), now) {
		t.Fatal("a nonce was not spent exactly once")
	}
	if !u.spend("n2", a, now.Add(3*time.Minute), now.Add(2*time.Minute)) || len(u.until) != 1 {
		t.Fatalf("an ended nonce is still remembered: %d held", len(u.until))
	}
	for i := 0; i < 2*localUsedPerKey; i++ { // one key answering in a loop — only its holder can
		u.spend(fmt.Sprint("fill-", i), a, now.Add(5*time.Minute), now.Add(2*time.Minute))
	}
	if len(u.until) != localUsedPerKey || u.spend("one more", a, now.Add(5*time.Minute), now.Add(2*time.Minute)) {
		t.Fatalf("a key past its own bound spent one more (%d held)", len(u.until))
	}
	if !u.spend("another key's", b, now.Add(5*time.Minute), now.Add(2*time.Minute)) {
		t.Fatal("one key's loop cost another key its sign-in")
	}
	if !u.spend("after they ended", a, now.Add(9*time.Minute), now.Add(6*time.Minute)) {
		t.Fatal("a key whose spent nonces all ended spent no more")
	}
}

// 8b. The office is signed for as an origin: however the external URL is written, the key signs what the app sees
// — the origin of the sign-in page.
func TestALocalKeySignsForTheOfficesOrigin(t *testing.T) {
	for raw, want := range map[string]string{
		"http://auth.localhost":            "http://auth.localhost",
		"http://Auth.Localhost:80":         "http://auth.localhost",
		"http://auth.localhost:080":        "http://auth.localhost",
		"https://signin.example.org:0443":  "https://signin.example.org",
		"http://signin.localhost:8080/":    "http://signin.localhost:8080",
		"https://Signin.Example.org:443/x": "https://signin.example.org",
		"https://signin.example.org:8443":  "https://signin.example.org:8443",
		"http://[::1]:9078":                "http://[::1]:9078",
		"not a url":                        "not a url",
	} {
		if got := originOf(raw); got != want {
			t.Errorf("originOf(%q) = %q, want %q", raw, got, want)
		}
	}
	s := localServer(t)
	s.external = "http://Auth.Localhost:80"
	priv, id := enrolled(t, s, "owner")
	n := hello(t, s, id)
	if w := enter(s, id, n, signFor(priv, "http://auth.localhost", id, n)); w.Code != 200 {
		t.Fatalf("a signature for the origin the app sees: %d %s", w.Code, w.Body)
	}
}

// 9. Whose key: the one named, or the office's one admin who is a person — never the agent, never a guess.
func TestWhoALocalKeyIsFor(t *testing.T) {
	person := func(name string, groups ...string) *user { return &user{Name: name, Groups: groups, hash: "x"} }
	agent := &user{Name: agentName, Groups: []string{adminGroup}, unusable: true}
	none := map[string]bool{}

	one := &userStore{byName: map[string]*user{"dana": person("dana", adminGroup), "guest": person("guest", peopleGroup), agentName: agent}}
	if u, err := localKeyUser(one, "", none); err != nil || u.Name != "dana" {
		t.Fatalf("one admin: %v %v", u, err)
	}
	if u, err := localKeyUser(one, "guest", none); err != nil || u.Name != "guest" {
		t.Fatalf("a named person who is no admin: %v %v", u, err)
	}
	if _, err := localKeyUser(one, agentName, none); err == nil {
		t.Fatal("the agent got a key")
	}
	if _, err := localKeyUser(one, "nobody", none); err == nil {
		t.Fatal("an unknown account got a key")
	}
	if _, err := localKeyUser(one, "", map[string]bool{"dana": true}); err == nil {
		t.Fatal("an account with a second step got a key")
	}
	if _, err := localKeyUser(one, "Dana", none); err == nil {
		t.Fatal("a name in another case matched an account")
	}

	two := &userStore{byName: map[string]*user{"dana": person("dana", adminGroup), "noa": person("noa", adminGroup)}}
	if _, err := localKeyUser(two, "", none); err == nil || !strings.Contains(err.Error(), "2 admins") {
		t.Fatalf("two admins and no name: %v", err)
	}
	if u, err := localKeyUser(two, "noa", none); err != nil || u.Name != "noa" {
		t.Fatalf("two admins, one named: %v %v", u, err)
	}

	// a migrated office: nobody is named an admin, the owner's line has no group — he is the admin (users.go effective)
	bare := &userStore{byName: map[string]*user{"akadmin": person("akadmin"), agentName: agent}}
	if u, err := localKeyUser(bare, "", none); err != nil || u.Name != "akadmin" {
		t.Fatalf("a migrated office's owner: %v %v", u, err)
	}
	empty := &userStore{byName: map[string]*user{agentName: agent}}
	if _, err := localKeyUser(empty, "", none); err == nil {
		t.Fatal("an office with no person enrolled a key")
	}
}

// 10. The file: the same key again is one line, a ninth key is refused, a broken line is an error, and it is the
// service's alone.
func TestTheLocalKeysFile(t *testing.T) {
	l := &localKeys{path: filepath.Join(t.TempDir(), "local-keys")}
	if list, err := l.list(); err != nil || len(list) != 0 {
		t.Fatalf("a missing file: %v %v", list, err)
	}
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	a, err := l.add(pub, "owner", "first", time.Unix(100, 0))
	if err != nil || !okKeyID(a.ID) {
		t.Fatalf("add: %+v %v", a, err)
	}
	b, err := l.add(pub, "owner", "renamed", time.Unix(200, 0))
	list, _ := l.list()
	if err != nil || b.ID != a.ID || len(list) != 1 || list[0].Name != "renamed" || list[0].At != 200 {
		t.Fatalf("the same key again: %+v %v %+v", b, err, list)
	}
	if st, err := os.Stat(l.path); err != nil || st.Mode().Perm() != 0o600 {
		t.Fatalf("the file's mode: %v %v", st.Mode(), err)
	}
	for i := 1; i < localKeysMax; i++ {
		p, _, _ := ed25519.GenerateKey(rand.Reader)
		if _, err := l.add(p, "owner", fmt.Sprint(i), time.Unix(int64(300+i), 0)); err != nil {
			t.Fatalf("key %d: %v", i+1, err)
		}
	}
	p, _, _ := ed25519.GenerateKey(rand.Reader)
	if _, err := l.add(p, "owner", "ninth", time.Now()); err == nil {
		t.Fatal("a ninth key was enrolled")
	}
	if _, err := l.add(pub, "owner", "still mine", time.Now()); err != nil { // a full file still renews a key it holds
		t.Fatalf("renewing a key of a full file: %v", err)
	}
	if list, _ := l.list(); len(list) != localKeysMax {
		t.Fatalf("%d keys after the refusal", len(list))
	}
	if _, ok, err := l.revoke("ffffffffffffffff"); ok || err != nil {
		t.Fatalf("revoking a key that is not there: %v %v", ok, err)
	}

	raw, _ := os.ReadFile(l.path)
	for name, text := range map[string]string{
		"a line that is no JSON":     string(raw) + "{broken\n",
		"a key that is not 32 bytes": `{"id":"0123456789abcdef","pub":"AAAA","user":"owner"}` + "\n",
		"a key with no account":      `{"id":"0123456789abcdef","pub":"` + base64.StdEncoding.EncodeToString(pub) + `"}` + "\n",
		"a key with no id":           `{"pub":"` + base64.StdEncoding.EncodeToString(pub) + `","user":"owner"}` + "\n",
	} {
		if err := os.WriteFile(l.path, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := l.list(); err == nil {
			t.Errorf("%s was read as keys", name)
		}
		if _, err := l.add(p, "owner", "x", time.Now()); err == nil {
			t.Errorf("%s was overwritten by an add", name)
		}
		if got, _ := os.ReadFile(l.path); string(got) != text {
			t.Errorf("%s: the file was changed", name)
		}
	}
}

// 11. The three verbs, as the office's CLI runs them: what they read, what they say, how they exit.
func TestTheLocalKeyVerbs(t *testing.T) {
	dir := t.TempDir()
	hash, err := hashPassword(testPassword)
	if err != nil {
		t.Fatal(err)
	}
	users := filepath.Join(dir, "users")
	text := "owner owner@localhost Owner 1 admins " + hash + "\n" +
		"guest guest@localhost Guest 2 people " + hash + "\n" +
		agentName + " agent@office.local Agent 3 admins " + unusablePrefix + strings.Repeat("x", 40) + "\n"
	if err := os.WriteFile(users, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	l := &localKeys{path: filepath.Join(dir, "local-keys")}
	pub, _, _ := ed25519.GenerateKey(rand.Reader)
	b64 := base64.StdEncoding.EncodeToString(pub)
	run := func(stdin, name string, second map[string]bool) (int, string) {
		var out bytes.Buffer
		return addLocalKey(l, users, name, second, strings.NewReader(stdin), &out, time.Unix(1700000000, 0)), out.String()
	}

	if code, out := run(b64+"\n", "", nil); code != 0 || out != "key "+localKeyID(pub)+" for owner\n" {
		t.Fatalf("add: %d %q", code, out)
	}
	if list, _ := l.list(); len(list) != 1 || list[0].Name != defaultLocalKeyName || list[0].User != "owner" {
		t.Fatalf("the enrolled key: %+v", list)
	}
	if code, out := run(b64+" guest\n", "  the   kitchen\tcomputer ", nil); code != 0 || !strings.HasSuffix(out, "for guest\n") {
		t.Fatalf("add for a named account: %d %q", code, out)
	}
	if list, _ := l.list(); len(list) != 1 || list[0].Name != "the kitchen computer" || list[0].User != "guest" {
		t.Fatalf("the renamed key: %+v", list)
	}
	// the key as a command line carries it — the URL alphabet, no padding (a batch file splits at `=`) — is the same key
	if code, out := run(base64.RawURLEncoding.EncodeToString(pub)+" guest\n", "the kitchen computer", nil); code != 0 || out != "key "+localKeyID(pub)+" for guest\n" {
		t.Fatalf("add in the URL alphabet: %d %q", code, out)
	}
	if list, _ := l.list(); len(list) != 1 || list[0].Pub != b64 {
		t.Fatalf("the key is kept in another spelling: %+v", list)
	}
	// a long Hebrew name is cut by letter, never in the middle of one
	if code, out := run(b64+" guest\n", strings.Repeat("א", 100), nil); code != 0 {
		t.Fatalf("add with a long name: %d %q", code, out)
	}
	if list, _ := l.list(); len(list) != 1 || list[0].Name != strings.Repeat("א", 60) {
		t.Fatalf("the long name was kept as %q", list[0].Name)
	}
	if code, out := run(b64+" guest\n", "the kitchen computer", nil); code != 0 { // back to the name the list below expects
		t.Fatalf("renaming back: %d %q", code, out)
	}
	// another key under the name guest's key already has: enrolled, and the one it replaced is SAID, never silent
	pub2, _, _ := ed25519.GenerateKey(rand.Reader)
	if code, out := run(base64.RawURLEncoding.EncodeToString(pub2)+" guest\n", "the kitchen computer", nil); code != 0 ||
		out != "key "+localKeyID(pub2)+" for guest\nreplaced "+localKeyID(pub)+", which guest had under the same name\n" {
		t.Fatalf("a second key under one name: %d %q", code, out)
	}
	if code, out := run(b64+" guest\n", "the kitchen computer", nil); code != 0 || !strings.Contains(out, "replaced "+localKeyID(pub2)+",") { // and back
		t.Fatalf("the first key again under its name: %d %q", code, out)
	}
	for name, c := range map[string]struct {
		stdin  string
		second map[string]bool
		code   int
	}{
		"nothing on stdin":           {"", nil, 2},
		"three words":                {b64 + " owner extra", nil, 2},
		"not base64":                 {"!!!", nil, 2},
		"a key of the wrong length":  {base64.StdEncoding.EncodeToString([]byte("short")), nil, 2},
		"an unknown account":         {b64 + " nobody", nil, 1},
		"the agent":                  {b64 + " " + agentName, nil, 1},
		"an account's second step":   {b64 + " owner", map[string]bool{"owner": true}, 1},
		"the one admin, second step": {b64, map[string]bool{"owner": true}, 1},
	} {
		if code, out := run(c.stdin, "", c.second); code != c.code || !strings.HasPrefix(out, "forward-auth: -local-key-add: ") {
			t.Errorf("%s: %d %q", name, code, out)
		}
	}
	if code, out := func() (int, string) {
		var out bytes.Buffer
		return addLocalKey(l, filepath.Join(dir, "no-such-users"), "", nil, strings.NewReader(b64), &out, time.Now()), out.String()
	}(); code != 1 || out == "" {
		t.Fatalf("no users file: %d %q", code, out)
	}

	var out bytes.Buffer
	if code := listLocalKeys(l, &out); code != 0 || out.String() != localKeyID(pub)+"  guest  2023-11-14  the kitchen computer\n" {
		t.Fatalf("list: %d %q", code, out.String())
	}
	out.Reset()
	if code := revokeLocalKey(l, strings.NewReader("nope\n"), &out); code != 1 {
		t.Fatalf("revoking nothing: %d %q", code, out.String())
	}
	out.Reset()
	if code := revokeLocalKey(l, strings.NewReader(" "+localKeyID(pub)+"\n"), &out); code != 0 || !strings.HasPrefix(out.String(), "key "+localKeyID(pub)+" of guest is revoked") {
		t.Fatalf("revoke: %d %q", code, out.String())
	}
	out.Reset()
	if code := listLocalKeys(l, &out); code != 0 || out.String() != "(no local key is enrolled)\n" {
		t.Fatalf("an empty list: %d %q", code, out.String())
	}
}
