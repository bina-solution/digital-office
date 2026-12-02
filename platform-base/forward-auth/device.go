package main

// device.go — an approved device, and the door code (0.4, v040-107).
//
// Without these the address gate (access.go) shuts the owner out on day one: his first address may be a
// mobile carrier's, and it changes. So a browser that signed in here once — the first-run setup, an
// accepted invitation, a sign-in from an approved address — carries an APPROVED DEVICE cookie, and the
// gate lets it see the sign-in page from any address. And whoever is locked out anyway (a new phone, a
// new network, no approved device) asks the office's machine for a DOOR CODE:
//
//	dgo forward-auth door-code        → https://signin.<domain>/door?code=K7Q2M4XT  (15 minutes, once)
//
// Opening it approves that browser as a device and leads to the sign-in page. The code is printed only on
// the office's own machine (docker exec into this container), so it proves the person holds the machine.
//
// THE COOKIE (`dgo_device`) says nothing but «approved here, then»: a random id, when, and an HMAC under a
// key derived from FORWARD_AUTH_SECRET (never the session's own key, so neither cookie can stand for the
// other). It is no identity — a signed-in person still needs a session for every app. 400 days. Rotating
// the secret forgets every device; the security app's list can forget the ones issued before a time
// (access.json `devices_since`, access.go).
//
// THE CODES live in FORWARD_AUTH_DOOR_FILE (data/forward-auth/state/door): one JSON line per live code,
// its sha256 and its end — never the code. At most doorLive at once (a new one drops the oldest).

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base32"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	deviceCookie    = "dgo_device"
	deviceTTL       = 400 * 24 * time.Hour
	doorTTL         = 15 * time.Minute
	doorLive        = 5
	defaultDoorFile = "/etc/forward-auth/door"
	// the kept sign-outs (session.go, v040-122): one time per person, in the same state folder
	defaultSignoutFile = "/etc/forward-auth/signouts"
)

func (s *server) deviceKey() []byte {
	m := hmac.New(sha256.New, s.sign.key)
	m.Write([]byte("dgo-device v1"))
	return m.Sum(nil)
}

func (s *server) deviceMAC(payload string) string {
	m := hmac.New(sha256.New, s.deviceKey())
	m.Write([]byte(payload))
	return base64.RawURLEncoding.EncodeToString(m.Sum(nil))
}

// setDevice marks this browser an approved device — where there is an address gate to pass (an office with
// no FORWARD_AUTH_ACCESS_FILE has none, and sets one cookie on a sign-in, as before 0.4).
func (s *server) setDevice(w http.ResponseWriter, now time.Time) {
	if s.access == nil {
		return
	}
	id := make([]byte, 12)
	if _, err := rand.Read(id); err != nil {
		return // no randomness: no device mark — the person still signs in; nothing is weakened
	}
	payload := base64.RawURLEncoding.EncodeToString(id) + "." + strconv.FormatInt(now.Unix(), 10)
	http.SetCookie(w, &http.Cookie{
		Name: deviceCookie, Value: payload + "." + s.deviceMAC(payload),
		Path: "/", Domain: s.cookieDomain, Expires: now.Add(deviceTTL),
		HttpOnly: true, Secure: s.secureCookie, SameSite: http.SameSiteLaxMode,
	})
}

// deviceAt is when this request's approved-device cookie was issued, or false.
func (s *server) deviceAt(r *http.Request, now time.Time) (time.Time, bool) {
	c, err := r.Cookie(deviceCookie)
	if err != nil {
		return time.Time{}, false
	}
	parts := strings.Split(c.Value, ".")
	if len(parts) != 3 || !hmac.Equal([]byte(s.deviceMAC(parts[0]+"."+parts[1])), []byte(parts[2])) {
		return time.Time{}, false
	}
	sec, err := strconv.ParseInt(parts[1], 10, 64)
	if err != nil {
		return time.Time{}, false
	}
	at := time.Unix(sec, 0)
	if now.Before(at.Add(-time.Minute)) || now.After(at.Add(deviceTTL)) {
		return time.Time{}, false
	}
	return at, true
}

// ── door codes ─────────────────────────────────────────────────────────────────────────────────────

type doorCode struct {
	Hash  string `json:"h"`
	Until int64  `json:"until"`
}

type doorCodes struct{ path string }

func (d *doorCodes) locked(fn func() error) error {
	f, err := os.OpenFile(d.path+".lock", os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return err
	}
	defer f.Close()
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX); err != nil {
		return err
	}
	defer syscall.Flock(int(f.Fd()), syscall.LOCK_UN) //nolint:errcheck
	return fn()
}

// live is the file's codes still running at now (a line that does not parse is dropped: a code is cheap).
func (d *doorCodes) live(now time.Time) ([]doorCode, error) {
	raw, err := os.ReadFile(d.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []doorCode
	for _, line := range strings.Split(string(raw), "\n") {
		var c doorCode
		if json.Unmarshal([]byte(strings.TrimSpace(line)), &c) == nil && c.Hash != "" && c.Until > now.Unix() {
			out = append(out, c)
		}
	}
	return out, nil
}

func (d *doorCodes) write(list []doorCode) error {
	var b strings.Builder
	for _, c := range list {
		j, _ := json.Marshal(c)
		b.Write(j)
		b.WriteByte('\n')
	}
	return replaceFile(d.path, []byte(b.String()))
}

// mint makes a code: 8 characters of base32 (40 bits, 15 minutes, once, at most doorLive live).
func (d *doorCodes) mint(now time.Time) (string, error) {
	raw := make([]byte, 5)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	code := base32.StdEncoding.EncodeToString(raw) // 5 bytes → exactly 8 characters, no padding
	err := d.locked(func() error {
		list, err := d.live(now)
		if err != nil {
			return err
		}
		list = append(list, doorCode{Hash: codeHash(code), Until: now.Add(doorTTL).Unix()})
		if len(list) > doorLive {
			list = list[len(list)-doorLive:]
		}
		return d.write(list)
	})
	return code, err
}

// spend is true once for a live code: it is removed as it is used.
func (d *doorCodes) spend(code string, now time.Time) bool {
	code = strings.ToUpper(strings.TrimSpace(code))
	if len(code) != 8 {
		return false
	}
	h := codeHash(code)
	ok := false
	_ = d.locked(func() error {
		list, err := d.live(now)
		if err != nil {
			return err
		}
		keep := list[:0]
		for _, c := range list {
			if !ok && hmac.Equal([]byte(c.Hash), []byte(h)) {
				ok = true
				continue
			}
			keep = append(keep, c)
		}
		if !ok {
			return nil
		}
		if err := d.write(keep); err != nil {
			ok = false // a code that could not be struck off is not spent: refused, not good for 15 minutes more
			return err
		}
		return nil
	})
	return ok
}

// mintDoorCode is `forward-auth -door-code`: one code, printed with the address that spends it.
func mintDoorCode(d *doorCodes, external string, out io.Writer, now time.Time) int {
	code, err := d.mint(now)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -door-code: %v\n", err)
		return 1
	}
	fmt.Fprintf(out, "%s/door?code=%s\n", strings.TrimRight(external, "/"), code)
	fmt.Fprintf(out, "(15 minutes, once: opening it approves that browser and leads to the sign-in page)\n")
	return 0
}

// door is GET /door?code=…: a live code approves this browser as a device and leads to the sign-in page.
// Opening the link spends nothing: it shows a card with one press, «אשר את הדפדפן הזה» (the same link with
// go=1), and the press spends the code — a chat's link preview or a mail scanner fetches the link it was
// given, not the links on that page, and must not spend the code before its person does (the third reader).
// Wrong codes are limited per address, before the check: at 40 bits a code needs the limit (unlike the
// first-run code's 192). A wrong one meets the gate's card.
func (s *server) door(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if s.doors == nil || r.Method == http.MethodHead {
		notFound(w, r)
		return
	}
	code := strings.ToUpper(strings.TrimSpace(r.URL.Query().Get("code")))
	if r.URL.Query().Get("go") != "1" {
		renderProblem(w, http.StatusOK, problem{
			Title: "קוד דלת ללשכה", Sub: "אישור הדפדפן הזה",
			Text: "הקישור הזה מאשר את הדפדפן שפותח אותו לראות את דף הכניסה של הלשכה מכל כתובת. " +
				"הוא עובד פעם אחת, ל-15 דקות. אחרי האישור נכנסים עם השם והסיסמה כרגיל.",
			Action: s.external + "/door?go=1&code=" + url.QueryEscape(code), ActionText: "אשר את הדפדפן הזה",
			Base: s.external,
		})
		return
	}
	now := time.Now()
	keys := []string{"door-ip:" + clientKey(clientIP(r))}
	if left := s.limit.begin(now, keys...); left > 0 {
		w.Header().Set("Retry-After", fmt.Sprint(int(left/time.Second)+1))
		s.refuseAddress(w)
		return
	}
	ok := s.doors.spend(code, now)
	s.limit.end(now, ok, keys...)
	if !ok {
		log.Printf("forward-auth: door code refused: ip=%q", clientIP(r))
		s.refuseAddress(w)
		return
	}
	log.Printf("forward-auth: door code used, device approved: ip=%q", clientIP(r))
	s.setDevice(w, now)
	w.Header().Set("Cache-Control", "no-store")
	http.Redirect(w, r, s.external+"/login", http.StatusFound)
}
