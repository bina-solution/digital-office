package main

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// The session is a SIGNED COOKIE and nothing else — no server-side store, no Redis, no database.
// WHY that is enough here: the cookie carries only two facts (who, and until when), this office runs
// ONE identity service, and a store that had to be asked "is this session still valid" would be the
// authentik-shaped thing we are removing. The cost is stated plainly in the design note: logout
// cannot reach other devices, and there is no server-side revocation — to end every session, rotate
// FORWARD_AUTH_SECRET and restart.

const cookieName = "dgo_session"

// errBadCookie is deliberately one error for every way a cookie can be wrong: absent, expired,
// tampered, unsigned, or minted by another office. Distinguishing them in the refusal would tell an
// unauthenticated caller which half of a forgery to work on.
var errBadCookie = errors.New("forward-auth: invalid session cookie")

type session struct {
	User *user
	Exp  time.Time
}

// signer mints and reads sessions. It holds exactly one secret, and the entire integrity of every
// session in the estate rests on that one value — which is why main() refuses to start without it.
type signer struct {
	key []byte
	ttl time.Duration
	// notBefore is sign-out: a person's sessions minted before it are refused (revoke). With the
	// per-host hand-off every app host holds its own cookie, and no single response can clear them
	// all. Kept in `path` (FORWARD_AUTH_SIGNOUT_FILE, the state folder) and read at start: a restart used to
	// forget it, and a device signed out because it was lost was signed in again after the next update
	// (0.4 v040-122, issues/a-sign-out-is-forgotten-…). An entry older than a session's life refuses nothing
	// any more and is dropped. Rotating FORWARD_AUTH_SECRET is still the way to end everything at once.
	mu        sync.Mutex
	notBefore map[string]time.Time
	path      string     // "" in a test that keeps it in memory
	writeMu   sync.Mutex // the file's writes, in order, outside mu
}

// signoutFile is the kept sign-outs: per person, the time before which their sessions are refused, and the session
// life they were kept for (a shorter life after a restart must not drop an entry its cookies still need).
type signoutFile struct {
	TTL      int64            `json:"ttl"`
	Signouts map[string]int64 `json:"signouts"`
}

// signoutSkew is how far ahead of this clock a kept sign-out may be: one further ahead was written by a clock that
// ran fast, and would refuse every new sign-in of that person until this clock caught up (the reader of v040-122).
const signoutSkew = 5 * time.Minute

// readSignouts reads the file: (entries, nil) — none for a missing file — or an error for one that cannot be read.
func readSignouts(path string) (signoutFile, error) {
	var f signoutFile
	raw, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return signoutFile{Signouts: map[string]int64{}}, nil
	}
	if err == nil {
		err = json.Unmarshal(raw, &f)
	}
	if f.Signouts == nil {
		f.Signouts = map[string]int64{}
	}
	return f, err
}

// keep is the entries still worth holding at now: younger than the longer of the two session lives, and not ahead
// of this clock by more than signoutSkew.
func keep(in map[string]int64, ttl time.Duration, now time.Time) map[string]time.Time {
	out := map[string]time.Time{}
	for name, at := range in {
		t := time.Unix(at, 0)
		if now.Sub(t) < ttl && t.Sub(now) <= signoutSkew {
			out[name] = t
		}
	}
	return out
}

// loadSignouts reads the kept sign-outs at start. A missing file is none. One that cannot be read or parsed is said,
// and NOT overwritten later (saveSignouts merges with it or leaves it): a restore that left it unreadable must not
// cost the sign-outs it holds.
func (s *signer) loadSignouts(now time.Time) {
	if s.path == "" {
		return
	}
	f, err := readSignouts(s.path)
	if err != nil {
		log.Printf("forward-auth: the sign-outs file %s was not read (%v): sign-outs before this start are not in force, and the file is left as it is", s.path, err)
		return
	}
	ttl := s.ttl
	if kept := time.Duration(f.TTL) * time.Second; kept > ttl {
		ttl = kept
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.notBefore = keep(f.Signouts, ttl, now)
}

// revoke refuses, from now on, every session of name minted before now — and in the same second: a
// cookie carries its time in whole seconds, and one minted in the second of the sign-out cannot be told
// from one minted just before it, so it is refused too (signing in again takes longer than that). The sign-out is
// in force at once; keeping it on disk happens outside the lock every request reads (a slow disk must not hold
// the office's sign-ins).
func (s *signer) revoke(name string, now time.Time) {
	s.mu.Lock()
	if s.notBefore == nil {
		s.notBefore = map[string]time.Time{}
	}
	s.notBefore[name] = now.Truncate(time.Second).Add(time.Second)
	snap := make(map[string]int64, len(s.notBefore))
	for n, t := range s.notBefore {
		snap[n] = t.Unix()
	}
	s.mu.Unlock()
	if s.path != "" {
		if err := s.saveSignouts(snap, now); err != nil {
			log.Printf("forward-auth: the sign-out of %q is in force but was not kept (%v): a restart would forget it", name, err)
		}
	}
}

// saveSignouts writes the sign-outs, merged with what the file holds (another process, or entries this one could
// not load), under the file's own lock, in order. A file that exists and cannot be read is not overwritten.
func (s *signer) saveSignouts(snap map[string]int64, now time.Time) error {
	s.writeMu.Lock()
	defer s.writeMu.Unlock()
	lf, err := os.OpenFile(s.path+".lock", os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return err
	}
	defer lf.Close()
	if err := lockFile(lf); err != nil {
		return err
	}
	defer unlockFile(lf)
	held, err := readSignouts(s.path)
	if err != nil {
		return fmt.Errorf("the file there cannot be read (%v), and is not overwritten", err)
	}
	for n, at := range snap {
		if at > held.Signouts[n] {
			held.Signouts[n] = at
		}
	}
	ttl := s.ttl
	if kept := time.Duration(held.TTL) * time.Second; kept > ttl {
		ttl = kept
	}
	out := signoutFile{TTL: int64(s.ttl / time.Second), Signouts: map[string]int64{}}
	for n, t := range keep(held.Signouts, ttl, now) {
		out.Signouts[n] = t.Unix()
	}
	data, err := json.Marshal(out)
	if err != nil {
		return err
	}
	return replaceFile(s.path, data)
}

func (s *signer) revokedBefore(name string) time.Time {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.notBefore[name]
}

// issue returns the cookie value and its expiry. The signed body is "<name>\n<unix expiry>",
// base64url-encoded as a whole; base64url has no '\n', so the split is unambiguous even for a name
// that contains one.
func (s *signer) issue(name string, now time.Time) (string, time.Time) {
	exp := now.Add(s.ttl)
	enc := base64.RawURLEncoding.EncodeToString([]byte(name + "\n" + strconv.FormatInt(exp.Unix(), 10)))
	return enc + "." + s.mac(enc), exp
}

func (s *signer) mac(enc string) string {
	m := hmac.New(sha256.New, s.key)
	m.Write([]byte(enc))
	return base64.RawURLEncoding.EncodeToString(m.Sum(nil))
}

// read validates the cookie and resolves it to a live account. Every refusal is the same error.
func (s *signer) read(r *http.Request, now time.Time, store *userStore) (*session, error) {
	sess, why := s.readWhy(r, now, store)
	if why != "" {
		return nil, errBadCookie
	}
	return sess, nil
}

// Why a cookie was refused (EXU-157, harvested from Exampleu's office). FOR THIS OFFICE'S OWN LOG ONLY
// (refusal.go): the answer to the browser stays one error for every reason (errBadCookie), so an outsider
// still learns nothing about a forgery.
const (
	refusedNoCookie  = "no-cookie"
	refusedMalformed = "malformed"
	refusedSignature = "bad-signature"
	refusedExpired   = "expired"
	refusedNoAccount = "unknown-account"
	refusedSignedOut = "signed-out"
	refusedLifetime  = "longer-than-a-session"
)

// readWhy is read, saying why a cookie was refused ("" = it was not). A browser may hold several of the name: a page
// on a host under this one can write its own with a longer path, which is sent first, and believing only the first
// would let that page lock its owner out (DGO-4040). The first this office signed is the session; none: the first's
// refusal.
func (s *signer) readWhy(r *http.Request, now time.Time, store *userStore) (*session, string) {
	first := refusedNoCookie
	for _, c := range r.Cookies() {
		if c.Name != cookieName {
			continue
		}
		sess, why := s.readOne(c.Value, now, store)
		if why == "" {
			return sess, ""
		}
		if first == refusedNoCookie {
			first = why
		}
	}
	return nil, first
}

func (s *signer) readOne(value string, now time.Time, store *userStore) (*session, string) {
	enc, sig, ok := strings.Cut(value, ".")
	if !ok {
		return nil, refusedMalformed
	}
	// hmac.Equal IS the constant-time comparison; a plain == on a MAC is a timing oracle that hands
	// out the correct signature one byte at a time.
	if !hmac.Equal([]byte(sig), []byte(s.mac(enc))) {
		return nil, refusedSignature
	}
	body, err := base64.RawURLEncoding.DecodeString(enc)
	if err != nil {
		return nil, refusedMalformed
	}
	name, expStr, ok := strings.Cut(string(body), "\n")
	if !ok {
		return nil, refusedMalformed
	}
	expUnix, err := strconv.ParseInt(expStr, 10, 64)
	if err != nil {
		return nil, refusedMalformed
	}
	exp := time.Unix(expUnix, 0)
	// A signature proves THIS office minted the cookie; it does not prove the account still exists.
	// Re-reading the store on every request is what makes deleting a line from the users file take
	// effect at once, instead of whenever that person's TTL happens to run out.
	u, ok := store.person(name)
	if !ok {
		return nil, refusedNoAccount
	}
	if !now.Before(exp) {
		return nil, refusedExpired
	}
	// A cookie that outlives a session made now was made under a longer lifetime (FORWARD_AUTH_SESSION_TTL was
	// lowered since): its minting second cannot be read from its expiry, so a sign-out could not be checked against
	// it (expiry less the new TTL lands AFTER the sign-out) — it is refused, and the person signs in again
	// (Exampleu's EXU-151, harvested with EXU-157). The slack is the sign-outs' own (signoutSkew): a clock stepped
	// back by less than that never signs out whoever signed in just before.
	if exp.After(now.Add(s.ttl + signoutSkew)) {
		return nil, refusedLifetime
	}
	// minted before this person last signed out: refused (revoke). The cookie carries its expiry, so
	// its minting second is the expiry less the TTL.
	if nb := s.revokedBefore(name); !nb.IsZero() && exp.Add(-s.ttl).Before(nb) {
		return nil, refusedSignedOut
	}
	return &session{User: u, Exp: exp}, ""
}

// set writes the cookie. `secure` is derived from the external URL and never hard-coded true: on a
// `.localhost` office the edge is plain HTTP, and a Secure cookie is simply never stored — the
// symptom is a login page that accepts the right password and then asks for it again, for ever.
func (s *signer) set(w http.ResponseWriter, name string, secure bool, domain string) time.Time {
	tok, exp := s.issue(name, time.Now())
	http.SetCookie(w, &http.Cookie{
		Name:     cookieName,
		Value:    tok,
		Path:     "/",
		Domain:   domain,
		Expires:  exp,
		HttpOnly: true, // no script has any business reading an identity cookie
		Secure:   secure,
		// Lax, not None: the cookie is not attached to a cross-site POST, which is what stops a
		// third-party page from making a signed-in browser act here.
		SameSite: http.SameSiteLaxMode,
	})
	return exp
}

// clear is logout, as far as a cookie-only session can be. It ends THIS browser's session only —
// see the design note's migration/rollback section for what that does and does not buy.
func (s *signer) clear(w http.ResponseWriter, secure bool, domain string) {
	http.SetCookie(w, &http.Cookie{
		Name: cookieName, Value: "", Path: "/", Domain: domain,
		MaxAge: -1, HttpOnly: true, Secure: secure, SameSite: http.SameSiteLaxMode,
	})
}
