package main

// Sign-in links for the office's own agent (DGO-2623).
//
// WHY: the owner, 2026-11-27 — after an agent said, again, that it could not open the screens it builds because they are
// behind his sign-in: «Make sure there is a clear way to pass the login by creating a link that dosent require a password
// … i dont want to hear you say again i cant login to the system you are developing», «Make sure its cristal clear». An
// agent never types his password, and must still see every screen exactly as a person does — inside the console and on
// each app's own host — to prove a link works before it hands it out.
//
// THE SHAPE (the door code's, device.go, with a sign-in at the end): `forward-auth -enter-link` runs on the office's own
// machine (`dgo forward-auth enter-link`, a `dc run` of this image on the service's own store), makes sure the users
// file has the agent — `agent`, an admin of the office, with a hash nothing can match, so no password can ever sign it
// in — mints a one-time code of 160 bits, keeps ONLY its SHA-256 with an expiry (15 minutes) and prints the link
// `<external>/enter?go=1&code=<code>[&rd=<url>]` to whoever ran it. Opening it spends the code and signs THAT browser
// in as `agent` (the session cookie and the device, exactly as the form does), then goes to rd. Every sign-in by a link
// is one log line naming the agent; the agent's actions are the agent's, never the owner's. At most 5 live codes.
//
// WHO CAN MINT: whoever can run the service's own binary on its own store — the office's machine, which already holds
// every key. Nothing that arrives over the network can mint one.

import (
	"crypto/hmac"
	"crypto/rand"
	"encoding/base32"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"syscall"
	"time"
)

const (
	enterTTL         = 15 * time.Minute
	enterLive        = 5
	defaultEnterFile = "/etc/forward-auth/enter"
	agentName        = "agent"
)

type enterCode struct {
	Hash  string `json:"h"`
	User  string `json:"u"`
	Until int64  `json:"until"`
}

type enterCodes struct{ path string }

func flocked(lockPath string, fn func() error) error {
	f, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o600)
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

func (e *enterCodes) live(now time.Time) ([]enterCode, error) {
	raw, err := os.ReadFile(e.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []enterCode
	for _, line := range strings.Split(string(raw), "\n") {
		var c enterCode
		if json.Unmarshal([]byte(strings.TrimSpace(line)), &c) == nil && c.Hash != "" && c.User != "" && c.Until > now.Unix() {
			out = append(out, c)
		}
	}
	return out, nil
}

func (e *enterCodes) write(list []enterCode) error {
	var b strings.Builder
	for _, c := range list {
		j, _ := json.Marshal(c)
		b.Write(j)
		b.WriteByte('\n')
	}
	return replaceFile(e.path, []byte(b.String()))
}

// mint makes a code: 32 characters of base32 (160 bits, 15 minutes, once, at most enterLive live).
func (e *enterCodes) mint(user string, now time.Time) (string, error) {
	raw := make([]byte, 20)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	code := base32.StdEncoding.EncodeToString(raw)
	err := flocked(e.path+".lock", func() error {
		list, err := e.live(now)
		if err != nil {
			return err
		}
		list = append(list, enterCode{Hash: codeHash(code), User: user, Until: now.Add(enterTTL).Unix()})
		if len(list) > enterLive {
			list = list[len(list)-enterLive:]
		}
		return e.write(list)
	})
	return code, err
}

// spend is (the user, true) once for a live code: it is struck off as it is used.
func (e *enterCodes) spend(code string, now time.Time) (string, bool) {
	code = strings.ToUpper(strings.TrimSpace(code))
	if len(code) != 32 {
		return "", false
	}
	h := codeHash(code)
	who := ""
	_ = flocked(e.path+".lock", func() error {
		list, err := e.live(now)
		if err != nil {
			return err
		}
		keep := list[:0]
		for _, c := range list {
			if who == "" && hmac.Equal([]byte(c.Hash), []byte(h)) {
				who = c.User
				continue
			}
			keep = append(keep, c)
		}
		if who == "" {
			return nil
		}
		if err := e.write(keep); err != nil {
			who = "" // a code that could not be struck off is not spent: refused
			return err
		}
		return nil
	})
	return who, who != ""
}

// ensureAgent gives the users file the agent's line when it has none — an admin of the office whose hash nothing can
// match (unusablePrefix), so the form can never sign it in. Under the invitations' lock, the users file's other writer.
func ensureAgent(usersFile, invitesFile string) error {
	return flocked(invitesFile+".lock", func() error {
		raw, err := os.ReadFile(usersFile)
		if err != nil {
			return err
		}
		for _, line := range strings.Split(string(raw), "\n") {
			if f := strings.Fields(line); len(f) > 0 && f[0] == agentName {
				return nil
			}
		}
		text := string(raw)
		if text != "" && !strings.HasSuffix(text, "\n") {
			text += "\n"
		}
		text += fmt.Sprintf("%s agent@office.local סוכן-הלשכה agent-%s admins %s%s\n",
			agentName, randomToken(8), unusablePrefix, randomToken(30))
		return replaceFile(usersFile, []byte(text))
	})
}

// mintEnterLink is `forward-auth -enter-link`: the agent made sure of, one code, printed as the link that spends it.
func mintEnterLink(e *enterCodes, usersFile, invitesFile, external, rd string, out io.Writer, now time.Time) int {
	if err := ensureAgent(usersFile, invitesFile); err != nil {
		fmt.Fprintf(out, "forward-auth: -enter-link: the agent's line: %v\n", err)
		return 1
	}
	code, err := e.mint(agentName, now)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -enter-link: %v\n", err)
		return 1
	}
	link := strings.TrimRight(external, "/") + "/enter?go=1&code=" + code
	if rd != "" {
		link += "&rd=" + url.QueryEscape(rd)
	}
	fmt.Fprintf(out, "%s\n", link)
	fmt.Fprintf(out, "(15 minutes, once: opening it signs that browser in as %q, the office's agent)\n", agentName)
	return 0
}

// enter is GET /enter?go=1&code=…[&rd=…]: a live code signs this browser in as the agent it was minted for. Without
// go=1 it only shows a card with one press (a chat's link preview fetches the link it is given, never the press).
// Wrong codes are limited per address, before the check, like the door's.
func (s *server) enter(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		w.Header().Set("Allow", "GET")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if s.enters == nil {
		notFound(w, r)
		return
	}
	q := r.URL.Query()
	rd := q.Get("rd")
	if !s.okReturnTo(rd) {
		rd = s.external + "/"
	}
	if q.Get("go") != "1" {
		renderProblem(w, http.StatusOK, problem{
			Title: "קישור כניסה של סוכן הלשכה", Sub: "כניסה בלי סיסמה, פעם אחת",
			Text:       "הקישור הזה מכניס את הדפדפן שפותח אותו כסוכן הלשכה. הוא עובד פעם אחת, ל-15 דקות.",
			Action:     s.external + "/enter?go=1&code=" + url.QueryEscape(q.Get("code")) + "&rd=" + url.QueryEscape(rd),
			ActionText: "כניסה", Base: s.external,
		})
		return
	}
	now := time.Now()
	keys := []string{"enter-ip:" + clientKey(clientIP(r))}
	if left := s.limit.begin(now, keys...); left > 0 {
		w.Header().Set("Retry-After", fmt.Sprint(int(left/time.Second)+1))
		s.refuseAddress(w)
		return
	}
	who, ok := s.enters.spend(q.Get("code"), now)
	u := s.store().byName[who]
	ok = ok && u != nil
	s.limit.end(now, ok, keys...)
	if !ok {
		log.Printf("forward-auth: sign-in link refused: ip=%q", clientIP(r))
		s.refuseAddress(w)
		return
	}
	log.Printf("forward-auth: signed in by a sign-in link: user=%q ip=%q", u.Name, clientIP(r))
	s.sign.set(w, u.Name, s.secureCookie, s.cookieDomain)
	s.setDevice(w, now)
	w.Header().Set("Cache-Control", "no-store")
	http.Redirect(w, r, rd, http.StatusFound)
}
