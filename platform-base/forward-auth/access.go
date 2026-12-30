package main

// access.go — the address gate (0.4, v040-106): «closed by default». Only an approved address, an approved
// device, a person who is signed in already, or a live first-run / invitation / door code sees the sign-in
// page; any other address on the internet is answered with a card that says the address is not approved,
// and offers to ask for it — no sign-in page, no form, no cookie.
//
// WHERE IT STANDS: on the sign-in host, at /login (both methods), /invite without a live code. An app's host
// does not judge by address: it holds no cookie of the sign-in host, so a person signed in THERE on a new
// address would be shut out of every app they had not opened yet (the second reader of v040-106). It sends
// every anonymous request to /login as before (the challenge), where a session there hands the person back
// with a code, and a stranger meets the card.
//
// THE LIST is the security app's (v040-105): it writes data/security/edge/access.json — the office's own
// addresses, the linked offices, whoever signed in within 30 days, what the owner allowed — and this
// service only reads it (FORWARD_AUTH_ACCESS_FILE). It is read again when the file changes (a new file:
// the security app replaces it by a rename), looked at once in accessReload.
//
//	{"v": 1, "mode": "observe" | "enforce", "nets": [...], "until": <unix>, "devices_since": <unix>}
//
// `until` is the list's own end: the security app rewrites it every few minutes, so a list that stops being
// rewritten (security stopped, or disabled with its data kept) ends — approvals for 24 hours must not stand
// for ever. No file, a file that is gone, or one past its end: NO GATE, as before 0.4, said once in the log.
// A file that does not parse leaves the last good list in force (until ITS end).
//
// THE MODES. `observe`: nobody is refused; an address that WOULD be is written to the log once in accessSay
// (the security app reads those lines). `enforce`: it is refused.
//
// WHO ALWAYS PASSES: an address that is not on the internet (private, loopback, link-local, the carrier/VPN
// range 100.64/10) — the office's own network, a laptop's VM, the link between offices; and a browser with
// an approved-device cookie issued after `devices_since` (device.go). The address is the LAST
// X-Forwarded-For hop (clientIP, limit.go): the one a client cannot write. KNOWN LIMIT: where the edge sees
// a client through docker's userland proxy (IPv6 to an IPv4-only bridge), a VM's NAT or another office's
// published door, the address is a private one and passes. Trusted intermediaries (v040-113) do NOT cure
// that: none of those writes the client's hop, so trusting them would let a client name its own address.
// What cures it is the real address reaching the edge — no userland proxy, a link that appends its peer.

import (
	"encoding/json"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
)

const (
	accessReload = 2 * time.Second  // how often the file is looked at
	accessBeat   = time.Minute      // … and with nobody asking: the heartbeat of a quiet DGO (keepReading)
	accessSay    = 10 * time.Minute // one log line per address in this long (a refusal, a would-refuse, a request)
	accessKeep   = 20000            // addresses remembered for accessSay before the memory is emptied
)

type accessDoc struct {
	V            int      `json:"v"`
	Mode         string   `json:"mode"`
	Nets         []string `json:"nets"`
	Until        int64    `json:"until"`
	DevicesSince int64    `json:"devices_since"`
}

type accessGate struct {
	path string

	mu      sync.Mutex
	checked time.Time
	seen    os.FileInfo
	loaded  bool
	mode    string // "observe", "enforce"
	nets    []*net.IPNet
	until   time.Time
	devices time.Time // a device cookie issued before this is not approved
	stale   bool      // said once: the list passed its end
	said    map[string]time.Time
	// missingSaid: «no list» was said (once, until a list appears)
	missingSaid bool
}

func newAccessGate(path string) *accessGate {
	if strings.TrimSpace(path) == "" {
		return nil
	}
	a := &accessGate{path: path, said: map[string]time.Time{}}
	a.mu.Lock()
	a.reloadLocked(time.Now())
	a.mu.Unlock()
	return a
}

// keepReading looks at the file with nobody asking, until stop closes. The list was read only when somebody came to the
// sign-in page, so a quiet DGO's gate said nothing for hours while its list was renewed every 10 minutes (examplen's,
// 2026-12-29: 140 minutes) — and the security app, which reads a load as the gate's heartbeat, called it not heard from.
func (a *accessGate) keepReading(every time.Duration, stop <-chan struct{}) {
	if a == nil {
		return
	}
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		select {
		case <-stop:
			return
		case now := <-t.C:
			a.mu.Lock()
			a.reloadLocked(now)
			a.mu.Unlock()
		}
	}
}

var cgnat = &net.IPNet{IP: net.IPv4(100, 64, 0, 0).To4(), Mask: net.CIDRMask(10, 32)}

// notOnTheInternet is an address the gate never judges.
func notOnTheInternet(ip net.IP) bool {
	return ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() || ip.IsUnspecified() || cgnat.Contains(ip)
}

// parseNets reads the list's entries: a CIDR, or a bare address (one host). What is neither is skipped
// and counted, never a reason to drop the whole list.
func parseNets(items []string) ([]*net.IPNet, int) {
	var out []*net.IPNet
	bad := 0
	for _, s := range items {
		s = strings.TrimSpace(s)
		if !strings.Contains(s, "/") {
			if ip := net.ParseIP(s); ip != nil {
				bits := 128
				if ip.To4() != nil {
					ip, bits = ip.To4(), 32
				}
				out = append(out, &net.IPNet{IP: ip, Mask: net.CIDRMask(bits, bits)})
				continue
			}
			bad++
			continue
		}
		if _, n, err := net.ParseCIDR(s); err == nil {
			out = append(out, n)
		} else {
			bad++
		}
	}
	return out, bad
}

// reloadLocked reads the file when it is another file, or the same one changed. Holding a.mu.
func (a *accessGate) reloadLocked(now time.Time) {
	a.checked = now
	fi, err := os.Stat(a.path)
	if err != nil {
		switch {
		case a.loaded:
			log.Printf("forward-auth: access: the list %s is gone (%v) — no address gate until it is back", a.path, err)
			a.loaded, a.seen = false, nil
		case !a.missingSaid:
			// said once from the start too: a mount or a permission that keeps the list away is no gate, and
			// must not be a silent one (the third reader)
			log.Printf("forward-auth: access: no list at %s (%v) — no address gate until the security app writes one", a.path, err)
		}
		a.missingSaid = true
		return
	}
	a.missingSaid = false
	if a.seen != nil && os.SameFile(a.seen, fi) && fi.Size() == a.seen.Size() && fi.ModTime().Equal(a.seen.ModTime()) {
		return
	}
	a.seen = fi
	raw, err := os.ReadFile(a.path)
	var doc accessDoc
	if err == nil {
		err = json.Unmarshal(raw, &doc)
	}
	if err == nil && doc.V != 1 {
		err = fmt.Errorf("version %d is not one this service reads", doc.V)
	}
	if err == nil && doc.Mode != "observe" && doc.Mode != "enforce" {
		err = fmt.Errorf("mode %q is neither observe nor enforce", doc.Mode)
	}
	if err == nil && doc.Until <= 0 {
		err = fmt.Errorf("the list carries no end (until)")
	}
	if err != nil {
		if a.loaded {
			log.Printf("forward-auth: access: the list did not load (%v); the previous one stays in force (mode %s, %d nets)", err, a.mode, len(a.nets))
		} else {
			log.Printf("forward-auth: access: the list did not load (%v); no address gate until it does", err)
		}
		return
	}
	nets, bad := parseNets(doc.Nets)
	// said on EVERY load — the security app renews the list every 10 minutes, so this line is the gate's heartbeat:
	// the security app reads it back as the proof the gate runs, in which mode (readiness to enforce, the account)
	log.Printf("forward-auth: access: mode %s, %d nets (%d entries skipped)", doc.Mode, len(nets), bad)
	a.mode, a.nets, a.loaded = doc.Mode, nets, true
	a.until, a.devices, a.stale = time.Unix(doc.Until, 0), time.Unix(doc.DevicesSince, 0), false
}

// judge is the gate's word on an address: "pass", "would" (observe mode: it would be refused) or "refuse".
func (a *accessGate) judge(addr string, now time.Time) string {
	if a == nil {
		return "pass"
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if now.Sub(a.checked) >= accessReload {
		a.reloadLocked(now)
	}
	if !a.loaded {
		return "pass"
	}
	if now.After(a.until) {
		if !a.stale {
			a.stale = true
			log.Printf("forward-auth: access: the list ended at %s and was not rewritten (is the security app running?) — no address gate until it is",
				a.until.UTC().Format(time.RFC3339))
		}
		return "pass"
	}
	ip := net.ParseIP(strings.TrimSpace(addr))
	if ip != nil && notOnTheInternet(ip) {
		return "pass"
	}
	if ip != nil {
		for _, n := range a.nets {
			if n.Contains(ip) {
				return "pass"
			}
		}
	}
	if a.mode == "observe" {
		return "would"
	}
	return "refuse"
}

// deviceApproved is a device cookie issued after the list's devices_since.
func (a *accessGate) deviceApproved(at time.Time) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	return !at.Before(a.devices)
}

// sayOnce reports whether a line about this key is due (once in accessSay).
func (a *accessGate) sayOnce(key string, now time.Time) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if t, ok := a.said[key]; ok && now.Sub(t) < accessSay {
		return false
	}
	if len(a.said) >= accessKeep {
		a.said = map[string]time.Time{}
	}
	a.said[key] = now
	return true
}

// sayKey is the address as the log's limit counts it: IPv4 itself, IPv6 by its /48 (one site — a /64 a key
// would let one site write 65,536 lines in accessSay).
func sayKey(ip string) string {
	if a := net.ParseIP(ip); a != nil && a.To4() == nil {
		return a.Mask(net.CIDRMask(48, 128)).String() + "/48"
	}
	return ip
}

// accessOK applies the gate to a request that would be shown a sign-in page. False when it answered the
// request itself with the refusal card.
func (s *server) accessOK(w http.ResponseWriter, r *http.Request) bool {
	if s.access == nil {
		return true
	}
	now := time.Now()
	ip := clientIP(r)
	verdict := s.access.judge(ip, now)
	if verdict == "pass" {
		return true
	}
	if at, ok := s.deviceAt(r, now); ok && s.access.deviceApproved(at) {
		return true // an approved device sees the sign-in page from any address (device.go)
	}
	host := r.Header.Get("X-Forwarded-Host")
	if host == "" {
		host = r.Host
	}
	if verdict == "would" {
		// the host is said, never the path: a path can carry a code or a token (v040-108)
		if s.access.sayOnce("would:"+sayKey(ip), now) {
			log.Printf("forward-auth: access would-refuse: ip=%q host=%q (observe mode)", ip, host)
		}
		return true
	}
	if s.access.sayOnce("refuse:"+sayKey(ip), now) {
		log.Printf("forward-auth: access refused: ip=%q host=%q", ip, host)
	}
	s.refuseAddress(w)
	return false
}

// refuseAddress is the card a stranger's address meets: 403, no field, no cookie, one way on — to ask, a
// button that POSTs (DGO-3653: as a link, scanners from datacenters followed it and the owner was asked about them).
func (s *server) refuseAddress(w http.ResponseWriter) {
	renderProblem(w, http.StatusForbidden, problem{
		Title: "הכתובת הזו אינה מאושרת ללשכה", Sub: "הלשכה פתוחה רק לכתובות ולמכשירים שאושרו",
		Text: "הלשכה הזאת סגורה כברירת מחדל: רק מי שבעל הלשכה אישר רואה את דף הכניסה. " +
			"אם אתם מהמשרד, בקשו אישור — בעל הלשכה יקבל הודעה ויוכל לאשר את הכתובת.",
		// relative: the press goes back to the host that showed the card, so it is same-origin under any of its names
		Action: "/access/request", ActionText: "בקש אישור", Post: true,
		Base: s.external,
	})
}

// accessRequest is «בקש אישור»: the address is written to the log once in accessSay — the security app
// turns that line into a notice to the owner with its answers (v040-108/115) — and the card says it was
// sent. An address the gate passes has nothing to ask: it goes to the sign-in page. Only the card's own
// button asks: a POST from this origin. A GET (a link followed by a scanner, an old bookmark) is shown the
// card and written nowhere, and so is a POST another site made (Sec-Fetch-Site/Origin not this one's).
func (s *server) accessRequest(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead && r.Method != http.MethodPost {
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	now := time.Now()
	ip := clientIP(r)
	// only an address the gate REFUSES has anything to ask: in observe mode nobody meets the card, and a
	// request there would be a notice to the owner about nothing (the third reader)
	if s.access == nil || s.access.judge(ip, now) != "refuse" {
		http.Redirect(w, r, s.external+"/login", http.StatusFound)
		return
	}
	if r.Method != http.MethodPost || !(r.Header.Get("Sec-Fetch-Site") == "same-origin" || s.sameOrigin(r)) {
		s.refuseAddress(w)
		return
	}
	if s.access.sayOnce("ask:"+sayKey(ip), now) {
		log.Printf("forward-auth: access request: ip=%q", ip)
	}
	renderProblem(w, http.StatusOK, problem{
		Title: "הבקשה נשלחה", Sub: "הכתובת שלכם מחכה לאישור",
		Text: "בעל הלשכה יקבל הודעה שמישהו מבקש להיכנס מהכתובת הזאת. אחרי שיאשר, פתחו שוב את הקישור שלכם.",
		Base: s.external,
	})
}
