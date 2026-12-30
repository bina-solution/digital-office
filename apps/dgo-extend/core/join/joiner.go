package join

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	inviteContext = "dgo-join/1\n" // join_api.SIG_CONTEXT
	invitePrefix  = "DGOJOIN1:"
	// the joiner's clock, join_api.py's: how often it asks how its request stands, and how long it rests
	pollEvery   = 5 * time.Second
	retryEvery  = 30 * time.Second
	retryCap    = 900 * time.Second
	refusedRest = 900 * time.Second
	// IdentityFile and StoreFile are the joiner's two files in its directory, both 0600.
	IdentityFile = "identity.json"
	StoreFile    = "join.json"
)

var (
	hostRE = regexp.MustCompile(`^[a-z0-9]([a-z0-9.\-]{0,251}[a-z0-9])?$`) // join_api.HOST_RE
	ridRE  = regexp.MustCompile(`^[0-9a-f]{16}$`)
)

// Declaration is what this office joins, read as join_api.parse_declaration reads it: DGO_JOIN is a door's
// https address (a person approves the request there) or an invite (DGOJOIN1:…, joins with nobody), with
// DGO_JOIN_PIN (the host's fingerprint or Ed25519 key) and DGO_JOIN_DIRECTION (use|serve|both).
type Declaration struct {
	Hub       string // https://host[:port]
	Pin       string
	Direction string
	invite    *invite
}

type invite struct{ id, key, office, label string }

// ParseDeclaration reads the declaration from env; nil and no error when there is none.
func ParseDeclaration(env func(string) string) (*Declaration, error) {
	raw := strings.Join(strings.Fields(env("DGO_JOIN")), "")
	if raw == "" {
		return nil, nil
	}
	if !strings.HasPrefix(raw, invitePrefix) {
		raw = strings.ToLower(raw) // an address, as join_api lowercases it; an invite's base64 keeps its case
	}
	d := &Declaration{Direction: strings.ToLower(strings.TrimSpace(env("DGO_JOIN_DIRECTION"))), Pin: strings.TrimSpace(env("DGO_JOIN_PIN"))}
	if d.Direction == "" {
		d.Direction = "both"
	}
	if d.Direction != "use" && d.Direction != "serve" && d.Direction != "both" {
		return nil, errors.New("DGO_JOIN_DIRECTION is use, serve or both")
	}
	if strings.HasPrefix(raw, invitePrefix) {
		return parseInvite(raw[len(invitePrefix):], d.Direction)
	}
	if !strings.Contains(raw, "://") {
		raw = "https://" + raw
	}
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || !hostRE.MatchString(u.Hostname()) {
		return nil, errors.New("DGO_JOIN is an invite (DGOJOIN1:…) or the https address of an office's link door")
	}
	if d.Pin != "" && !fpRE.MatchString(strings.ToUpper(d.Pin)) && !keyRE.MatchString(d.Pin) {
		return nil, errors.New("DGO_JOIN_PIN is the office's fingerprint (XXXX-XXXX-XXXX-XXXX) or its Ed25519 key")
	}
	d.Hub = "https://" + u.Host
	return d, nil
}

func parseInvite(body, direction string) (*Declaration, error) {
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimRight(body, "="))
	var doc struct {
		V                                int
		Hub, ID, Key, Pin, Office, Label string
	}
	if err != nil || json.Unmarshal(raw, &doc) != nil || doc.V != 1 {
		return nil, errors.New("the invite is not readable (or was cut on the way)")
	}
	u, err := url.Parse(doc.Hub)
	if err != nil || u.Scheme != "https" || !hostRE.MatchString(u.Hostname()) || (u.Path != "" && u.Path != "/") {
		return nil, errors.New("the invite's office address is not https://<host>")
	}
	if !ridRE.MatchString(doc.ID) || !keyRE.MatchString(doc.Key) || !keyRE.MatchString(doc.Pin) {
		return nil, errors.New("the invite's id or keys are not valid")
	}
	if doc.Office != "" && !officeRE.MatchString(doc.Office) {
		return nil, errors.New("the invite's office id is not valid")
	}
	return &Declaration{Hub: "https://" + u.Host, Pin: doc.Pin, Direction: direction,
		invite: &invite{id: doc.ID, key: doc.Key, office: doc.Office, label: truncate(doc.Label, 60)}}, nil
}

// door is the address a pair made through this declaration rides (join_api._door_of).
func (d *Declaration) door() string {
	u, _ := url.Parse(d.Hub)
	return "wss://" + u.Hostname() + "/carry"
}

// Config is the joiner's office and where it keeps its state.
type Config struct {
	Office string // this office's id (pairing.OFFICE_RE)
	// Adopt lets an invite name this office. A phone is «phone» until a herd says which phone it is: the host
	// mints the invite for an office by name, and a phone has no place to type one. The first invite's name is the
	// office's own from then on, kept with the store. A later one, from another host, names this office in THAT
	// pair alone (NameTo): each host picks a name of its own, and what the others already know it by never changes
	// (DGO-4040: a phone that had joined one DGO refused every other's invite).
	Adopt      bool
	Label      string // its name, as the host's screen shows the request
	Dir        string // identity.json and join.json, 0600
	Decl       *Declaration
	DeclaredBy string // "app" (built into the phone's app) or "env"
	// Alive says whether the pair with that office carries now. A code from an office this one already holds joins
	// it again only where the pair is dead — the other side may have removed it; nil: never.
	Alive   func(peer string) bool
	Invalid string // why the declaration could not be read: said on the screen, and nothing is asked
	Client  *http.Client
	Now     func() time.Time
	Logf    func(string, ...any)
}

// Joiner is join_api.Joiner for an office whose only records are the ones its joins wrote.
type Joiner struct {
	c  Config
	id *Identity
	// mu is held for a whole pass, the hub's answers included (up to the client's 30 s); what the screen reads —
	// the last state — has a lock of its own, so a hub that does not answer never stalls «הרחבת הלשכה»
	mu        sync.Mutex
	lastMu    sync.Mutex
	nameMu    sync.RWMutex // c.Office, which an invite may name once (Config.Adopt)
	live      *pending
	last      map[string]any
	restUntil time.Time
	fails     int
	force     bool
}

type pending struct {
	rid, poll string
	offer     *Offer
	expires   int64
}

// New reads (or mints) the office's identity and the joiner's store. The loop starts with Run.
func New(c Config) (*Joiner, error) {
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.Logf == nil {
		c.Logf = func(string, ...any) {}
	}
	if c.Client == nil {
		c.Client = &http.Client{Timeout: 30 * time.Second}
	}
	if !officeRE.MatchString(c.Office) {
		return nil, fmt.Errorf("the office id %q cannot join (pairing.OFFICE_RE)", c.Office)
	}
	id, err := LoadOrMint(filepath.Join(c.Dir, IdentityFile))
	if err != nil {
		return nil, err
	}
	j := &Joiner{c: c, id: id, last: map[string]any{"state": "off"}}
	st, err := j.load()
	if err != nil {
		return nil, err
	}
	if c.Adopt && officeRE.MatchString(st.Office) {
		j.c.Office = st.Office // the name its first invite gave it
	}
	return j, nil
}

// office is this office's id, now.
func (j *Joiner) office() string {
	j.nameMu.RLock()
	defer j.nameMu.RUnlock()
	return j.c.Office
}

// Identity is the office's public identity — what the host's screen shows beside the request.
func (j *Joiner) Identity() Public { return j.id.Public() }

// Office is this office's id, as its offers name it, and Label what its screens call it.
func (j *Joiner) Office() string { return j.office() }
func (j *Joiner) Label() string  { return j.c.Label }

// NameTo is this office's id as that linked office knows it: the name the pair was made under.
func (j *Joiner) NameTo(peer string) string {
	st, err := j.load()
	if err == nil {
		links, _ := st.Records[peer]["links"].([]any)
		if len(links) > 0 {
			if l, _ := links[0].(map[string]any); officeRE.MatchString(str(l["office"])) {
				return str(l["office"])
			}
		}
	}
	return j.office()
}

// nameFor is the id this office asks to join under: the invite's own, where an invite may name it (Config.Adopt).
func (j *Joiner) nameFor(d *Declaration) string {
	if j.c.Adopt && d.invite != nil && d.invite.office != "" {
		return d.invite.office
	}
	return j.office()
}

// Forget ends a pair on this side (pair_api.unpair): the record, its token and its row — and the code it was made
// with, or the next pass would join it again. The other office removes its own side there. A pair the app itself
// declares is not the screen's to end.
func (j *Joiner) Forget(peer string) (int, error) {
	j.mu.Lock()
	defer j.mu.Unlock()
	st, err := j.load()
	if err != nil {
		return http.StatusInternalServerError, err
	}
	if st.Records[peer] == nil {
		return http.StatusNotFound, errors.New("אין כאן לשכה מצומדת בשם הזה")
	}
	row, _ := st.Joined[peer].(map[string]any)
	door := str(row["door"])
	if j.c.Decl != nil && j.c.Decl.door() == door {
		return http.StatusConflict, errors.New("יישום הלשכה בטלפון מצהיר על החיבור הזה, ולכן הוא לא מוסר מכאן")
	}
	key, _ := st.Records[peer]["identity"].(map[string]any)
	delete(st.Records, peer)
	delete(st.Tokens, peer)
	delete(st.Joined, peer)
	if st.Declared != nil {
		if d, _ := j.decl(); d == nil || d.door() == door || d.Pin != "" && d.Pin == str(key["ed25519"]) { // its code, by any of its doors
			st.Declared = nil
		}
	}
	if err := j.save(st); err != nil {
		return http.StatusInternalServerError, err
	}
	j.live, j.restUntil, j.fails, j.force = nil, time.Time{}, 0, false
	if st.Declared == nil && j.c.Decl == nil {
		j.say("off", nil)
	}
	j.c.Logf("dgo join: the pair with %s was removed from this office", peer)
	return http.StatusOK, nil
}

// TunnelKey is the WireGuard private key the pairs were made with, for the tunnel that runs in this process
// (core/tunnel). It is handed to nothing else: no route answers it and no file but the identity's holds it.
func (j *Joiner) TunnelKey() []byte { return j.id.WG.Bytes() }

// SignAct is the proof that THIS office asked a linked office's app-management to change something there (DGO-4811):
// the value of link.ActHeader, signed with the office's own Ed25519 key. from is this office's id as the other side
// knows it, to the office asked, path the request's path at that office's app-management, body the request's. What is
// signed is the whole act — who, whom, when, once (the nonce), what — so an office in the middle that hands the
// request on (the herd's hub) can neither make one nor change one. Checked by platform-base/app-management/
// signed_act.py against the key the herd's file holds for this office.
func (j *Joiner) SignAct(from, to, method, path string, body []byte) string {
	raw := make([]byte, 16)
	if _, err := rand.Read(raw); err != nil {
		return ""
	}
	nonce, ts := hex.EncodeToString(raw), strconv.FormatInt(time.Now().Unix(), 10)
	sum := sha256.Sum256(body)
	msg := strings.Join([]string{"dgo-act/1", from, to, ts, nonce, method, path, hex.EncodeToString(sum[:])}, "\n")
	return strings.Join([]string{"v1", from, to, ts, nonce,
		base64.StdEncoding.EncodeToString(ed25519.Sign(j.id.Ed25519, []byte(msg)))}, " ")
}

// Run is the loop: one Step every pollEvery until ctx ends.
func (j *Joiner) Run(ctx context.Context) {
	t := time.NewTicker(pollEvery)
	defer t.Stop()
	for {
		j.Step(ctx)
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		}
	}
}

// Step is one pass of the loop (join_api.Joiner.step) — what Run runs and a test drives.
func (j *Joiner) Step(ctx context.Context) map[string]any {
	j.mu.Lock()
	defer j.mu.Unlock()
	if j.c.Invalid != "" {
		return j.say("invalid", map[string]any{"error": j.c.Invalid})
	}
	d, _ := j.decl()
	if d == nil {
		j.live = nil
		return j.say("off", nil)
	}
	if peer := j.holdsLink(d); peer != "" && !j.force {
		j.live = nil
		return j.say("joined", map[string]any{"hub": d.Hub, "peer": peer})
	}
	if j.c.Now().Before(j.restUntil) {
		return j.last
	}
	var out map[string]any
	var err *refusal
	if j.live != nil {
		out, err = j.wait(ctx, d)
	} else {
		out, err = j.ask(ctx, d)
	}
	if err == nil {
		j.fails = 0
		return out
	}
	j.live = nil
	j.fails++
	rest := retryEvery << min(j.fails-1, 10)
	if rest > retryCap {
		rest = retryCap
	}
	if err.status == http.StatusForbidden { // a host that SAID no is not asked every half minute
		rest = refusedRest
	}
	j.restUntil = j.c.Now().Add(rest)
	j.c.Logf("dgo join: %s: %s", d.Hub, err.msg)
	return j.say("failed", map[string]any{"hub": d.Hub, "error": err.msg})
}

// Again is `dgo link join again`: ask on the next pass even though a record of the host is here, and
// forget a refusal. The record stays until a new grant replaces it.
func (j *Joiner) Again() map[string]any {
	j.mu.Lock()
	defer j.mu.Unlock()
	j.live, j.restUntil, j.force, j.fails = nil, time.Time{}, true, 0
	return j.say("asking", map[string]any{"note": "ביקשתי להצטרף מחדש"})
}

// Status is join_api.Joiner.status: the last state, this office's id and fingerprint, what it joined
// (never a token), and where the declaration comes from.
func (j *Joiner) Status() map[string]any {
	out := map[string]any{}
	j.lastMu.Lock()
	for k, v := range j.last {
		out[k] = v
	}
	j.lastMu.Unlock()
	out["fingerprint"] = j.id.Public().Fingerprint
	out["office"] = j.office()
	st, _ := j.load()
	out["joined"] = st.Joined
	_, by := j.decl()
	if j.c.Invalid != "" {
		by = j.c.DeclaredBy
	}
	out["declared_by"] = by
	if by == "screen" && st.Declared != nil { // the host it names — never the code itself: it holds the invite's key
		out["code"] = map[string]any{"hub": st.Declared.Hub, "label": st.Declared.Label, "direction": st.Declared.Direction, "at": st.Declared.At}
	}
	return out
}

// decl is what this office joins and who declared it: the app's declaration, or else a code a person gave on
// this office's screen (Take) — the app's wins, as the .env's does in join_api.Joiner._cfg.
func (j *Joiner) decl() (*Declaration, string) {
	if j.c.Decl != nil {
		return j.c.Decl, j.c.DeclaredBy
	}
	st, err := j.load()
	if err != nil || st.Declared == nil {
		return nil, ""
	}
	d, err := ParseDeclaration(func(k string) string {
		return map[string]string{"DGO_JOIN": st.Declared.Text, "DGO_JOIN_DIRECTION": st.Declared.Direction}[k]
	})
	if err != nil {
		return nil, ""
	}
	return d, "screen"
}

// Take is «one code» (join_api.Joiner.take): an invite (DGOJOIN1:) pasted or scanned on THIS office's screen
// starts the join at once — read and checked whole, kept in the store (0600) so a restart carries it on, then
// one pass runs while the person waits and the loop carries it from there. A declaration of the app stands
// first, and a code given while it stands would never be used, so it is refused in words. The status code is
// the HTTP answer the screen reads.
func (j *Joiner) Take(ctx context.Context, text, direction string) (map[string]any, int, error) {
	raw := strings.Join(strings.Fields(text), "")
	if j.c.Decl != nil || j.c.Invalid != "" {
		return nil, http.StatusConflict, errors.New("יישום הלשכה בטלפון כבר מצהיר על הצטרפות, וההצהרה שלו קובעת — קוד מהמסך לא ישמש כל עוד היא שם")
	}
	if raw == "" {
		return nil, http.StatusBadRequest, errors.New("לא הודבק קוד")
	}
	if !strings.HasPrefix(raw, invitePrefix) {
		return nil, http.StatusBadRequest, errors.New("זה אינו קוד הזמנה — הזמנה מתחילה ב-" + invitePrefix +
			". קוד שמתחיל ב-DGOPAIR1: הוא הצעת צימוד: מדביקים אותו במסך של הלשכה השנייה")
	}
	direction = strings.ToLower(strings.TrimSpace(direction))
	if direction == "" {
		direction = "both"
	}
	d, err := ParseDeclaration(func(k string) string {
		return map[string]string{"DGO_JOIN": raw, "DGO_JOIN_DIRECTION": direction}[k]
	})
	if err != nil {
		return nil, http.StatusBadRequest, err
	}
	if d.Pin == j.id.Public().Ed25519 {
		return nil, http.StatusConflict, errors.New("זו הזמנה של הלשכה הזאת עצמה — מדביקים אותה במסך של הלשכה שמצטרפת")
	}
	j.mu.Lock()
	st, err := j.load()
	named := ""
	if was := j.office(); err == nil && d.invite.office != "" && d.invite.office != was {
		// the invite is for an office by name, and it is not this one's — unless a host may name this one
		// (Config.Adopt): the first to do so says which office it is, a later one only what it is called there
		if !j.c.Adopt {
			j.mu.Unlock()
			return nil, http.StatusConflict, fmt.Errorf("ההזמנה היא ללשכה %s, והלשכה הזאת היא %s — בקשו מהלשכה המזמינה הזמנה לכל לשכה, או הזמנה בשם של הלשכה הזאת",
				d.invite.office, was)
		}
		if len(st.Records) == 0 {
			named, st.Office = d.invite.office, d.invite.office
		}
	}
	if err == nil {
		st.Declared = &taken{Text: raw, Direction: direction, Hub: d.Hub, Label: d.invite.label, At: j.c.Now().Unix()}
		err = j.save(st)
	}
	if err == nil && named != "" {
		j.nameMu.Lock()
		j.c.Office = named
		j.nameMu.Unlock()
	}
	j.live, j.restUntil, j.fails, j.force = nil, time.Time{}, 0, false
	if held := j.holdsLink(d); held != "" && j.c.Alive != nil && !j.c.Alive(held) {
		j.force = true
	}
	j.mu.Unlock()
	if err != nil {
		return nil, http.StatusInternalServerError, err
	}
	if named != "" {
		j.c.Logf("dgo join: the invite names this office %s, and it has joined nothing: that is its id from now on", named)
	}
	j.c.Logf("dgo join: a join code was given on the screen: %s (%s)", d.Hub, direction)
	j.Step(ctx)
	return j.Status(), http.StatusOK, nil
}

// Drop stops joining by the screen's code (join_api.Joiner.drop_code). A link it already wrote stays.
func (j *Joiner) Drop() map[string]any {
	j.mu.Lock()
	if st, err := j.load(); err == nil && st.Declared != nil {
		st.Declared = nil
		_ = j.save(st)
	}
	if j.c.Decl == nil {
		j.live = nil
		j.say("off", nil)
	}
	j.mu.Unlock()
	return j.Status()
}

// Records are the paired records the joins wrote, each as pair_api.offer_confirm writes it, with its link
// token — what the tunnel (S3) will carry. Read from the store, which is the truth.
func (j *Joiner) Records() (map[string]map[string]any, map[string]string, error) {
	st, err := j.load()
	return st.Records, st.Tokens, err
}

type refusal struct {
	status int
	msg    string
}

func (j *Joiner) ask(ctx context.Context, d *Declaration) (map[string]any, *refusal) {
	office := j.nameFor(d)
	if d.invite != nil && d.invite.office != "" && d.invite.office != office {
		return nil, &refusal{409, fmt.Sprintf("the invite is for the office %s, and this office is %s", d.invite.office, office)}
	}
	st, err := j.load()
	if err != nil {
		return nil, &refusal{500, err.Error()}
	}
	o, err := NewOffer(office, j.c.Label, d.Direction, usedSlots(st), j.id, j.c.Now())
	if err != nil {
		return nil, &refusal{400, err.Error()}
	}
	body := map[string]any{"v": 1, "offer": o.Text, "proof": j.id.Proof(o.Text)}
	if d.invite != nil {
		seed, _ := base64.StdEncoding.DecodeString(d.invite.key)
		msg := inviteContext + d.invite.id + "\n" + o.Text
		body["invite"] = d.invite.id
		body["sig"] = base64.StdEncoding.EncodeToString(ed25519.Sign(ed25519.NewKeyFromSeed(seed), []byte(msg)))
	}
	code, doc, rerr := j.http(ctx, http.MethodPost, d.Hub+"/join", body, "")
	if rerr != nil {
		return nil, rerr
	}
	if code != http.StatusOK {
		return nil, &refusal{code, fmt.Sprintf("%s refused: %s", d.Hub, orCode(doc, code))}
	}
	switch str(doc["state"]) {
	case "approved":
		return j.complete(d, o, str(doc["reply"]))
	case "pending":
		rid := str(doc["request"])
		if !ridRE.MatchString(rid) {
			break
		}
		exp := o.ExpiresAt
		if n, ok := doc["expires_at"].(json.Number); ok {
			if v, err := n.Int64(); err == nil && v < exp {
				exp = v
			}
		}
		j.live = &pending{rid: rid, poll: str(doc["poll"]), offer: o, expires: exp}
		note := "ממתין לאישור במסך של הלשכה — השוו את טביעת האצבע"
		if d.Pin == "" {
			note += ". אין DGO_JOIN_PIN: כל לשכה שעונה בכתובת הזאת תתקבל"
		}
		return j.say("waiting", map[string]any{"hub": d.Hub, "request": rid, "note": note}), nil
	}
	return nil, &refusal{502, fmt.Sprintf("%s answered something unknown", d.Hub)}
}

func (j *Joiner) wait(ctx context.Context, d *Declaration) (map[string]any, *refusal) {
	p := j.live
	if j.c.Now().Unix() > p.expires {
		j.live = nil
		return j.ask(ctx, d) // the offer ran out: a fresh one, the same request row on the host
	}
	code, doc, err := j.http(ctx, http.MethodGet, d.Hub+"/join/"+p.rid, nil, p.poll)
	if err != nil {
		return j.last, nil // the path blinked: the request still stands
	}
	if code == http.StatusNotFound {
		j.live = nil // the host no longer holds it (restarted): ask again
		return j.ask(ctx, d)
	}
	if code != http.StatusOK {
		return j.last, nil // a 429, a 502: the approval is not lost over it
	}
	switch str(doc["state"]) {
	case "approved":
		return j.complete(d, p.offer, str(doc["reply"]))
	case "refused":
		j.live = nil
		j.restUntil = j.c.Now().Add(refusedRest)
		return j.say("refused", map[string]any{"hub": d.Hub, "note": "הלשכה דחתה את הבקשה"}), nil
	}
	return j.last, nil
}

func (j *Joiner) complete(d *Declaration, o *Offer, text string) (map[string]any, *refusal) {
	r, err := o.OpenReply(text, d.Pin, j.c.Now())
	if err != nil {
		status := 502
		if errors.Is(err, ErrPin) { // another office answered at that address: rest as after a refusal
			status = 403
		}
		return nil, &refusal{status, err.Error()}
	}
	g := r.Grant
	label := g.Label
	if label == "" {
		label = g.Host
	}
	t := g.Tunnel
	record := map[string]any{"id": g.Host, "label": truncate(label, 60), "kind": "paired", "pair_id": o.ID,
		"identity": r.Host,
		"tunnel": map[string]any{"slot": t["slot"], "side": 2, "role": "joiner", "dial": t["dial"],
			"endpoint": t["endpoint"], "port": t["port"], "transport": t["transport"], "door": t["door"]},
		"links":     []map[string]any{{"office": o.Office, "direction": g.Direction}},
		"paired_at": j.c.Now().Unix()}
	st, lerr := j.load()
	if lerr != nil {
		return nil, &refusal{500, lerr.Error()}
	}
	// Replaced only when there is none, or one a join through THIS door wrote (join_api._complete): an invite
	// from another door whose grant names a host this phone holds never takes that host's keys and token.
	if _, held := st.Records[g.Host]; held {
		if row, _ := st.Joined[g.Host].(map[string]any); str(row["door"]) != d.door() {
			return nil, &refusal{http.StatusConflict, fmt.Sprintf("this phone already holds %s through another door (%s) — that record is not replaced",
				g.Host, str(row["door"]))}
		}
	}
	if old := st.Records[g.Host]; old != nil { // made again: the day it was first made stands (link.first)
		if record["since"] = old["since"]; old["since"] == nil {
			record["since"] = old["paired_at"]
		}
	}
	st.Records[g.Host] = record
	st.Tokens[g.Host] = g.Token
	st.Joined[g.Host] = map[string]any{"hub": d.Hub, "at": j.c.Now().Unix(), "pair_id": o.ID, "door": d.door()}
	if err := j.save(st); err != nil {
		return nil, &refusal{500, err.Error()}
	}
	j.force, j.live = false, nil
	j.c.Logf("dgo join: joined %s through %s", g.Host, d.Hub)
	return j.say("joined", map[string]any{"hub": d.Hub, "peer": g.Host}), nil
}

// holdsLink is the office a join through this declaration's door already wrote — read from the store.
func (j *Joiner) holdsLink(d *Declaration) string {
	st, err := j.load()
	if err != nil {
		return ""
	}
	for host, row := range st.Joined {
		if r, ok := row.(map[string]any); ok && str(r["door"]) == d.door() && st.Records[host] != nil {
			return host
		}
	}
	return ""
}

func (j *Joiner) say(state string, facts map[string]any) map[string]any {
	last := map[string]any{"state": state, "at": j.c.Now().Unix()}
	for k, v := range facts {
		last[k] = v
	}
	j.lastMu.Lock()
	j.last = last
	j.lastMu.Unlock()
	return last
}

func (j *Joiner) http(ctx context.Context, method, u string, body any, poll string) (int, map[string]any, *refusal) {
	var rd io.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, u, rd)
	if err != nil {
		return 0, nil, &refusal{502, err.Error()}
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if poll != "" {
		req.Header.Set("X-Dgo-Poll", poll)
	}
	resp, err := j.c.Client.Do(req)
	if err != nil {
		return 0, nil, &refusal{502, fmt.Sprintf("the office does not answer at %s: %v", u, err)}
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	doc := map[string]any{}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if dec.Decode(&doc) != nil {
		doc = map[string]any{"error": truncate(string(raw), 300)}
	}
	return resp.StatusCode, doc, nil
}

type store struct {
	Joined   map[string]any            `json:"joined"`
	Records  map[string]map[string]any `json:"records"`
	Tokens   map[string]string         `json:"tokens"`
	Declared *taken                    `json:"declared,omitempty"` // the code a person gave on the screen
	Office   string                    `json:"office,omitempty"`   // the name its first invite gave this office (Config.Adopt)
}

type taken struct {
	Text      string `json:"text"`
	Direction string `json:"direction"`
	Hub       string `json:"hub"`
	Label     string `json:"label"`
	At        int64  `json:"at"`
}

func (j *Joiner) load() (store, error) {
	st := store{Joined: map[string]any{}, Records: map[string]map[string]any{}, Tokens: map[string]string{}}
	raw, err := os.ReadFile(filepath.Join(j.c.Dir, StoreFile))
	if errors.Is(err, os.ErrNotExist) {
		return st, nil
	}
	if err != nil {
		return st, err
	}
	if err := json.Unmarshal(raw, &st); err != nil {
		return st, fmt.Errorf("the join's store is not readable: %w", err)
	}
	if st.Joined == nil {
		st.Joined = map[string]any{}
	}
	if st.Records == nil {
		st.Records = map[string]map[string]any{}
	}
	if st.Tokens == nil {
		st.Tokens = map[string]string{}
	}
	return st, nil
}

func (j *Joiner) save(st store) error {
	b, err := json.MarshalIndent(st, "", " ")
	if err != nil {
		return err
	}
	return writePrivate(filepath.Join(j.c.Dir, StoreFile), b)
}

// usedSlots are the pair slots this phone's records hold (pair_api._taken_slots, for an office whose only
// records are its joins'): a host never gives a second pair one of them.
func usedSlots(st store) []int {
	out := []int{}
	for _, r := range st.Records {
		t, _ := r["tunnel"].(map[string]any)
		if n, ok := t["slot"].(float64); ok && n == float64(int(n)) {
			out = append(out, int(n))
		}
	}
	sort.Ints(out)
	return out
}

func orCode(doc map[string]any, code int) string {
	if e := str(doc["error"]); e != "" {
		return e
	}
	return fmt.Sprint(code)
}

func truncate(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n])
	}
	return s
}
