package main

// localkey.go — the app on the office's own computer opens the office without a password (DGO-2793).
//
// WHY: the owner, 2026-12-03, at the app's sign-in page on the computer the office runs on: «אתה לא אמור לשנות את
// שער הכניסה פשוט אולי להוסיף כניסה עם מפתח כזה מקומי ואז בהתקנה אנחנו שומרים את המפתח הזה ואז לא צריך את השם
// משתמש והסיסמא». Whoever holds that computer's OS account already holds the office (the CLI runs as root on its
// store); asking the same person for a password in the office's own app guards nothing. The gate itself is not
// changed: this is a door BESIDE it.
//
// THE SHAPE:
//
//   - THE KEY is a signing pair (Ed25519). The app makes it and keeps the private half in the OS user's own store;
//     this service keeps the PUBLIC half only, in FORWARD_AUTH_LOCAL_KEYS_FILE — a file with nothing worth
//     stealing in it. The key never travels.
//   - ENROLMENT is an act on the office's own machine: `forward-auth -local-key-add` (`dgo forward-auth local-key
//     add`, a `dc run` of this image on the service's own store), for ONE named account — a named credential of
//     that person, never an identity of its own. Nothing that arrives over the network enrols a key.
//   - THE DOOR is a second listener (FORWARD_AUTH_LOCAL_LISTEN), published on the machine's loopback only and never
//     routed by the edge:
//     POST /local/hello {"id"}                → {"nonce","until"}      (60 seconds, once)
//     POST /local/enter {"id","nonce","sig"}  → {"user","cookie":{…}}  sig = Ed25519 over localKeyMessage
//     The answer is this service's ORDINARY session (session.go) for the key's account, handed to the app as JSON
//     to put in its own cookie store — the same cookie the form sets, the same 14 days, the same sign-out.
//   - NOT A BROWSER'S DOOR: POST + JSON only, and a request carrying Origin, Referer or Sec-Fetch-Site, or a Host
//     that is not this machine's loopback, is refused before anything is read (a web page open on the same
//     computer can reach 127.0.0.1; it cannot make such a request, and it holds no key).
//   - A SECOND STEP IS NOT PASSED: an account named in FORWARD_AUTH_SECOND_STEP gets no key and is refused at the
//     door (the owner's open decision, DGO-2793; refusing is the reading that weakens nothing).
//   - ONE LINE PER USE in this office's log, and a refusal with its reason once a minute per address; the caller
//     hears one refusal for every reason. Wrong answers are NOT counted towards a block: a signature cannot be
//     guessed, and a block would only let anyone on the machine lock the real key out (localEnter).
//
// WHO ELSE REACHES THE DOOR: the office's other containers, on the office network. They hold no key, so they get a
// nonce and a refusal. Revoking a key (`-local-key-revoke`) is in force at the next request: the file is read at
// every enter. A session a key already opened ends as every session does — the person's sign-out, or its 14 days.

import (
	"crypto/ed25519"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	defaultLocalKeysFile = "/etc/forward-auth/local-keys"
	localKeysMax         = 8                // enrolled keys; a ninth is refused, never an older one dropped
	localNonceTTL        = 60 * time.Second // a hello's nonce
	localUsedPerKey      = 128              // nonces remembered as spent at once for one key (each for a minute at most)
	localBodyMax         = 4 << 10          // a request's JSON
	defaultLocalKeyName  = "the app on this computer"
)

// localKey is one enrolled key: its id (the first 16 hex of the public half's SHA-256), the public half, the
// account it signs in, what the person called it, and when it was enrolled.
type localKey struct {
	ID   string `json:"id"`
	Pub  string `json:"pub"` // base64 (standard), 32 bytes
	User string `json:"user"`
	Name string `json:"name"`
	At   int64  `json:"at"`
}

func (k localKey) public() (ed25519.PublicKey, bool) {
	raw, err := base64.StdEncoding.DecodeString(k.Pub)
	if err != nil || len(raw) != ed25519.PublicKeySize {
		return nil, false
	}
	return ed25519.PublicKey(raw), true
}

// decode64 reads base64 in either alphabet, padded or not: a key handed over on a command line is written in the
// URL alphabet with no `=` (a batch file splits its arguments at `=`), a signature in JSON in the standard one.
func decode64(s string) ([]byte, error) {
	s = strings.TrimRight(strings.NewReplacer("-", "+", "_", "/").Replace(strings.TrimSpace(s)), "=")
	return base64.RawStdEncoding.DecodeString(s)
}

func localKeyID(pub []byte) string {
	h := sha256.Sum256(pub)
	return hex.EncodeToString(h[:8])
}

// localKeyMessage is what a key signs: this door's purpose and version, the office it is for (so a signature made
// for one office opens no other), the key's own id and the nonce this service just handed out. The office is said
// as an ORIGIN — scheme, host in lower case, the port unless it is the scheme's own — because that is how the app
// knows it: the origin of the sign-in page its window stands at (the second reader: an external URL written with
// a capital, a trailing path or `:80` would otherwise refuse every key for ever).
func localKeyMessage(external, id, nonce string) []byte {
	return []byte("dgo-local-key v1\n" + originOf(external) + "\n" + id + "\n" + nonce)
}

// originOf is a URL's origin as a browser says it; a string that is no absolute http(s) URL is returned as it is.
func originOf(raw string) string {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" || (u.Scheme != "http" && u.Scheme != "https") {
		return raw
	}
	host, port := strings.ToLower(u.Hostname()), u.Port()
	if n, err := strconv.Atoi(port); err == nil {
		port = strconv.Itoa(n) // `:080` is port 80
	}
	if strings.Contains(host, ":") {
		host = "[" + host + "]"
	}
	if port == "" || (u.Scheme == "http" && port == "80") || (u.Scheme == "https" && port == "443") {
		return u.Scheme + "://" + host
	}
	return u.Scheme + "://" + host + ":" + port
}

// localKeys is the file of enrolled keys: one JSON line per key.
type localKeys struct{ path string }

// list is the file's keys. A missing file is none; a line that does not parse is an error — a key is a credential,
// and a file half-read would silently drop one.
func (l *localKeys) list() ([]localKey, error) {
	raw, err := os.ReadFile(l.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []localKey
	for i, line := range strings.Split(string(raw), "\n") {
		if line = strings.TrimSpace(line); line == "" {
			continue
		}
		var k localKey
		if err := json.Unmarshal([]byte(line), &k); err != nil {
			return nil, fmt.Errorf("%s: line %d: %v", l.path, i+1, err)
		}
		if _, ok := k.public(); !ok || k.ID == "" || k.User == "" {
			return nil, fmt.Errorf("%s: line %d is not a key", l.path, i+1)
		}
		out = append(out, k)
	}
	return out, nil
}

func (l *localKeys) write(list []localKey) error {
	var b strings.Builder
	for _, k := range list {
		j, err := json.Marshal(k)
		if err != nil {
			return err
		}
		b.Write(j)
		b.WriteByte('\n')
	}
	return replaceFile(l.path, []byte(b.String()))
}

// localNoKey stands in for the public half of an id nobody enrolled, so that such an answer costs the same
// signature check as any other (localKeyHolder). It is a key made at start whose private half is dropped at once:
// nobody can sign for it. (Thirty-two zero bytes would not do — they decode to a point of small order, for which a
// «valid» signature can be written by anyone; the second reader.) Nothing checked against it is accepted anyway.
var localNoKey = func() ed25519.PublicKey {
	pub, _, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return make(ed25519.PublicKey, ed25519.PublicKeySize) // no randomness at start: still a key's length, never a panic
	}
	return pub
}()

// enrol keeps a public key for an account, and says which keys it replaced. The same key again is the same line,
// renewed (its account and name as given now). A key under a name the account already has REPLACES that one: a
// name is one app on one computer, and an app that lost its key (a new install, a store that no longer opens it, a
// run that ended before it kept the key) enrols again under its name — without this each of those left a key
// nobody holds, and the ninth enrolment was refused for good (the second reader). Never another account's key. A
// ninth NAME is refused: dropping the oldest would silently lock out the app that holds it.
func (l *localKeys) enrol(pub []byte, user, name string, now time.Time) (localKey, []localKey, error) {
	k := localKey{ID: localKeyID(pub), Pub: base64.StdEncoding.EncodeToString(pub), User: user, Name: name, At: now.Unix()}
	var replaced []localKey
	err := flocked(l.path+".lock", func() error {
		list, err := l.list()
		if err != nil {
			return err
		}
		keep := list[:0]
		replaced = nil
		for _, old := range list {
			switch {
			case old.ID == k.ID: // the same key, renewed
			case old.User == k.User && old.Name == k.Name:
				replaced = append(replaced, old)
			default:
				keep = append(keep, old)
			}
		}
		if len(keep) >= localKeysMax {
			return fmt.Errorf("%d keys are enrolled already; revoke one first (-local-keys lists them)", len(keep))
		}
		return l.write(append(keep, k))
	})
	if err != nil {
		return k, nil, err
	}
	return k, replaced, nil
}

// add is enrol for a caller that does not ask what was replaced.
func (l *localKeys) add(pub []byte, user, name string, now time.Time) (localKey, error) {
	k, _, err := l.enrol(pub, user, name, now)
	return k, err
}

// revoke removes the key with this id; false when there is none.
func (l *localKeys) revoke(id string) (localKey, bool, error) {
	var gone localKey
	found := false
	err := flocked(l.path+".lock", func() error {
		list, err := l.list()
		if err != nil {
			return err
		}
		keep := list[:0]
		for _, k := range list {
			if !found && k.ID == id {
				gone, found = k, true
				continue
			}
			keep = append(keep, k)
		}
		if !found {
			return nil
		}
		return l.write(keep)
	})
	if err != nil {
		return localKey{}, false, err
	}
	return gone, found, nil
}

// localKeyUser is the account a key is enrolled for: the one asked for, or — with none named — the office's one
// admin who is a person. An account with no password (the agent's, a service account), one that signs in with a
// second step, or an office with several admins and no name given: refused, in words.
func localKeyUser(store *userStore, asked string, second map[string]bool) (*user, error) {
	usable := func(u *user) error {
		switch {
		case u.unusable:
			return fmt.Errorf("%q has no password: it is not a person's account, and gets no key", u.Name)
		case second[strings.ToLower(u.Name)]:
			return fmt.Errorf("%q signs in with a second step, and a local key does not pass it", u.Name)
		}
		return nil
	}
	if asked != "" {
		u, ok := store.byName[asked]
		if !ok {
			return nil, fmt.Errorf("no account %q in this office", asked)
		}
		return u, usable(u)
	}
	var admins []*user
	for _, u := range store.byName {
		if store.effective(u).admin() && !u.unusable {
			admins = append(admins, u)
		}
	}
	if len(admins) != 1 {
		return nil, fmt.Errorf("this office has %d admins who are people: name the account the key signs in", len(admins))
	}
	return admins[0], usable(admins[0])
}

// addLocalKey is `forward-auth -local-key-add`: one line on stdin, «<public key, base64> [account]», enrolled and
// said back as «key <id> for <account>».
func addLocalKey(l *localKeys, usersFile, name string, second map[string]bool, in io.Reader, out io.Writer, now time.Time) int {
	raw, _ := io.ReadAll(io.LimitReader(in, localBodyMax))
	f := strings.Fields(string(raw))
	if len(f) < 1 || len(f) > 2 {
		fmt.Fprintf(out, "forward-auth: -local-key-add: stdin is «<public key, base64> [account]»\n")
		return 2
	}
	pub, err := decode64(f[0])
	if err != nil || len(pub) != ed25519.PublicKeySize {
		fmt.Fprintf(out, "forward-auth: -local-key-add: not an Ed25519 public key (32 bytes, base64)\n")
		return 2
	}
	store, err := loadUsers(usersFile)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -local-key-add: %v\n", err)
		return 1
	}
	asked := ""
	if len(f) == 2 {
		asked = f[1]
	}
	u, err := localKeyUser(store, asked, second)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -local-key-add: %v\n", err)
		return 1
	}
	if name = strings.Join(strings.Fields(name), " "); name == "" {
		name = defaultLocalKeyName
	}
	if r := []rune(name); len(r) > 60 { // by letter, never in the middle of one
		name = string(r[:60])
	}
	k, replaced, err := l.enrol(pub, u.Name, name, now)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -local-key-add: %v\n", err)
		return 1
	}
	fmt.Fprintf(out, "key %s for %s\n", k.ID, k.User)
	for _, old := range replaced { // said, never silent: a second enrolment under one name ends the first
		fmt.Fprintf(out, "replaced %s, which %s had under the same name\n", old.ID, old.User)
	}
	return 0
}

// listLocalKeys is `forward-auth -local-keys`: every enrolled key — id, account, the day it was enrolled, its name.
func listLocalKeys(l *localKeys, out io.Writer) int {
	list, err := l.list()
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -local-keys: %v\n", err)
		return 1
	}
	sort.Slice(list, func(i, j int) bool { return list[i].At < list[j].At })
	for _, k := range list {
		fmt.Fprintf(out, "%s  %s  %s  %s\n", k.ID, k.User, time.Unix(k.At, 0).UTC().Format("2006-01-02"), k.Name)
	}
	if len(list) == 0 {
		fmt.Fprintf(out, "(no local key is enrolled)\n")
	}
	return 0
}

// revokeLocalKey is `forward-auth -local-key-revoke`: the id on stdin.
func revokeLocalKey(l *localKeys, in io.Reader, out io.Writer) int {
	raw, _ := io.ReadAll(io.LimitReader(in, 256))
	id := strings.TrimSpace(string(raw))
	k, ok, err := l.revoke(id)
	switch {
	case err != nil:
		fmt.Fprintf(out, "forward-auth: -local-key-revoke: %v\n", err)
		return 1
	case !ok:
		fmt.Fprintf(out, "forward-auth: -local-key-revoke: no key %q\n", id)
		return 1
	}
	fmt.Fprintf(out, "key %s of %s is revoked; a session it already opened ends at %s's sign-out or at its own end\n", k.ID, k.User, k.User)
	return 0
}

// ── the door ───────────────────────────────────────────────────────────────────────────────────────

// THE NONCES ARE HELD NOWHERE. A nonce is 32 bytes — when it ends (8), random (8), and 16 bytes of HMAC-SHA256,
// under a key of this service's own, over the id it was made for and those sixteen — so the service checks one it
// is handed back without having kept it. A hello therefore costs no memory and touches no state: nobody's knocking
// can push the app's nonce out between its hello and its answer, however many hellos it sends and whatever id it
// names (a table of nonces, however bounded, was a way to do exactly that — the second reader, twice), and a
// restart loses nothing. ONCE ONLY is kept the other way round: a nonce that carried a RIGHT answer is remembered
// until it ends (localUsed), so that answer cannot be played again; only the key's holder can add to that list.

// localNonceKey is the nonces' own key, derived from the session secret and never the session's own key.
func (s *server) localNonceKey() []byte {
	m := hmac.New(sha256.New, s.sign.key)
	m.Write([]byte("dgo-local-nonce v1"))
	return m.Sum(nil)
}

func (s *server) localNonceMAC(id string, head []byte) []byte {
	m := hmac.New(sha256.New, s.localNonceKey())
	m.Write([]byte(id))
	m.Write([]byte{0})
	m.Write(head)
	return m.Sum(nil)[:16]
}

// newLocalNonce makes a nonce for this id, good for a minute.
func (s *server) newLocalNonce(id string, now time.Time) (string, time.Time, error) {
	until := now.Add(localNonceTTL).Truncate(time.Second)
	raw := make([]byte, 32)
	binary.BigEndian.PutUint64(raw[:8], uint64(until.Unix()))
	if _, err := rand.Read(raw[8:16]); err != nil {
		return "", time.Time{}, err
	}
	copy(raw[16:], s.localNonceMAC(id, raw[:16]))
	return base64.RawURLEncoding.EncodeToString(raw), until, nil
}

// localNonceLive is when a nonce ends, and whether it is one this service made for this id that has not ended.
// A nonce has ONE spelling: exactly 43 letters of the URL alphabet with no spare bits set (the decoder alone would
// take a line break inside it, or a last letter written another way — the same bytes under another string, and the
// spent list is kept by the string).
func (s *server) localNonceLive(nonce, id string, now time.Time) (time.Time, bool) {
	if len(nonce) != 43 {
		return time.Time{}, false
	}
	raw, err := base64.RawURLEncoding.Strict().DecodeString(nonce)
	if err != nil || len(raw) != 32 || !hmac.Equal(raw[16:], s.localNonceMAC(id, raw[:16])) {
		return time.Time{}, false
	}
	until := time.Unix(int64(binary.BigEndian.Uint64(raw[:8])), 0)
	return until, now.Before(until)
}

// localUsed is the nonces that already carried a right answer, each until it ends.
type localUsed struct {
	mu    sync.Mutex
	until map[string]localSpent
}

type localSpent struct {
	id    string
	until time.Time
}

// spend is true the first time a nonce is spent. The bound is each key's OWN (localUsedPerKey live ones): a key
// that answers in a loop — only its holder can — fills its own share and costs no other key its sign-in.
func (u *localUsed) spend(nonce, id string, until, now time.Time) bool {
	u.mu.Lock()
	defer u.mu.Unlock()
	if u.until == nil {
		u.until = map[string]localSpent{}
	}
	mine := 0
	for k, v := range u.until {
		switch {
		case !now.Before(v.until):
			delete(u.until, k)
		case v.id == id:
			mine++
		}
	}
	if _, spent := u.until[nonce]; spent || mine >= localUsedPerKey {
		return false
	}
	u.until[nonce] = localSpent{id: id, until: until}
	return true
}

// localDoor is the second listener's routes: nothing of the edge-facing mux is here, and nothing of this is there.
func (s *server) localDoor() http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("/local/hello", s.localHello)
	m.HandleFunc("/local/enter", s.localEnter)
	m.HandleFunc("/healthz", s.healthz)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/healthz" && r.Method == http.MethodGet {
			m.ServeHTTP(w, r)
			return
		}
		if why := notLocalCall(r); why != "" {
			// one line a minute per address and reason (refusal.go): a page or a container knocking in a loop
			// costs it nothing, and must not fill this office's log
			if ip := peerIP(r); refused.allow(clientKey(ip)+" local "+why, time.Now()) {
				log.Printf("forward-auth: local key refused: reason=%s ip=%q", why, ip)
			}
			localRefused(w, http.StatusForbidden)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, localBodyMax)
		m.ServeHTTP(w, r)
	})
}

// notLocalCall says why a request is not the app's own call ("" = it is): the door answers a program on this
// machine that says so, never a page in a browser.
func notLocalCall(r *http.Request) string {
	host := r.Host
	if h, _, err := net.SplitHostPort(host); err == nil {
		host = h
	}
	switch strings.ToLower(strings.Trim(host, "[]")) {
	case "127.0.0.1", "localhost", "::1":
	default:
		return "host"
	}
	switch {
	case r.Method != http.MethodPost:
		return "method"
	case r.Header.Get("Origin") != "" || r.Header.Get("Referer") != "" || r.Header.Get("Sec-Fetch-Site") != "":
		return "browser"
	case !strings.HasPrefix(strings.ToLower(r.Header.Get("Content-Type")), "application/json"):
		return "content-type"
	}
	return ""
}

// peerIP is the socket's peer. The door has no proxy in front of it, so no forwarded header is read here.
func peerIP(r *http.Request) string {
	if host, _, err := net.SplitHostPort(r.RemoteAddr); err == nil {
		return host
	}
	return r.RemoteAddr
}

func localRefused(w http.ResponseWriter, status int) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_, _ = w.Write([]byte(`{"error":"refused"}` + "\n"))
}

func localAnswer(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_ = json.NewEncoder(w).Encode(v)
}

// okKeyID is an id as localKeyID writes one; anything else never reaches the nonces or the log.
func okKeyID(id string) bool {
	if len(id) != 16 {
		return false
	}
	_, err := hex.DecodeString(id)
	return err == nil && id == strings.ToLower(id)
}

type localAsk struct {
	ID    string `json:"id"`
	Nonce string `json:"nonce"`
	Sig   string `json:"sig"`
}

// enrolledKey is the enrolled key with this id. A keys file that does not read enrols nobody, and says so in the
// log once a minute — not once per knock.
func (s *server) enrolledKey(id string, now time.Time) (localKey, bool) {
	if s.localKeys == nil {
		return localKey{}, false
	}
	list, err := s.localKeys.list()
	if err != nil {
		if refused.allow("local keys unread", now) {
			log.Printf("forward-auth: the local keys were not read (%v): no key signs in until they are", err)
		}
		return localKey{}, false
	}
	for _, k := range list {
		if k.ID == id {
			return k, true
		}
	}
	return localKey{}, false
}

// localHello is POST /local/hello {"id"}: a nonce for that id. An id nobody enrolled gets one exactly as an
// enrolled one does — nothing is looked up and nothing is kept, so a hello says nothing about which keys exist.
func (s *server) localHello(w http.ResponseWriter, r *http.Request) {
	var ask localAsk
	if json.NewDecoder(r.Body).Decode(&ask) != nil || !okKeyID(ask.ID) {
		localRefused(w, http.StatusBadRequest)
		return
	}
	nonce, until, err := s.newLocalNonce(ask.ID, time.Now())
	if err != nil {
		localRefused(w, http.StatusServiceUnavailable)
		return
	}
	localAnswer(w, map[string]any{"nonce": nonce, "until": until.Unix()})
}

// localEnter is POST /local/enter {"id","nonce","sig"}: the key's signature over localKeyMessage opens this
// service's ordinary session for the key's account.
//
// NO ATTEMPT LIMIT, on purpose (the second reader): a signature cannot be guessed, so a count of wrong answers
// protects nothing — and it WAS a way to lock the real key out: five wrong answers naming its id (an id is no
// secret: it is in the list and the log), or five from the one address every program on this machine shares
// behind the published port. A right answer always opens; a wrong one costs one signature check, and is logged
// once a minute per address and reason.
func (s *server) localEnter(w http.ResponseWriter, r *http.Request) {
	var ask localAsk
	if json.NewDecoder(r.Body).Decode(&ask) != nil || !okKeyID(ask.ID) {
		localRefused(w, http.StatusBadRequest)
		return
	}
	now := time.Now()
	ip := peerIP(r)
	u, why := s.localKeyHolder(ask, now)
	if why != "" {
		if refused.allow(clientKey(ip)+" local "+why, now) {
			log.Printf("forward-auth: local key refused: reason=%s key=%q ip=%q", why, ask.ID, ip)
		}
		localRefused(w, http.StatusForbidden)
		return
	}
	tok, exp := s.sign.issue(u.Name, now)
	log.Printf("forward-auth: signed in by the local key: user=%q key=%q ip=%q", u.Name, ask.ID, ip)
	localAnswer(w, map[string]any{
		"user": u.Name,
		"cookie": map[string]any{
			"name": cookieName, "value": tok, "url": s.external, "domain": s.cookieDomain,
			"secure": s.secureCookie, "expires": exp.Unix(),
		},
	})
}

// localKeyHolder is the account an answer signs in, or why it does not (for this office's own log only).
func (s *server) localKeyHolder(ask localAsk, now time.Time) (*user, string) {
	if s.localKeys == nil {
		return nil, "off"
	}
	// The same work whatever is wrong — the file read, the nonce's own check, one signature check (against a key
	// nobody holds when the id is not enrolled) — so how long a refusal takes says nothing about which keys exist.
	k, known := s.enrolledKey(ask.ID, now)
	pub := localNoKey
	if known {
		pub, _ = k.public() // list() refused a line whose key does not parse
	}
	until, live := s.localNonceLive(ask.Nonce, ask.ID, now)
	sig, err := decode64(ask.Sig)
	signed := err == nil && len(sig) == ed25519.SignatureSize && ed25519.Verify(pub, localKeyMessage(s.external, ask.ID, ask.Nonce), sig)
	switch {
	case !known: // first, whatever the check against the stand-in key said
		return nil, "unknown-key"
	case !live:
		return nil, "nonce"
	case !signed:
		return nil, "bad-signature"
	}
	// struck off only now, by its right answer: nobody else's knocking spends the key's nonce
	if !s.localUsed.spend(ask.Nonce, ask.ID, until, now) {
		return nil, "nonce-used"
	}
	u, ok := s.store().byName[k.User]
	switch {
	case !ok:
		return nil, "unknown-account"
	case u.unusable:
		return nil, "no-password-account"
	case secondStep[strings.ToLower(u.Name)]:
		return nil, "second-step"
	}
	return u, ""
}
