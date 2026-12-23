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
	// The office's agent is Azaria, by name, address and display (DGO-3813, msg 6190: «במקום "סוכן הלשכה" agent ו
	// agent@office.local זה צריך להיות עזריה, azaria ו person77@example.com»). Its line was
	// «agent agent@office.local סוכן-הלשכה» until then; ensureAgent rewrites such a line in place.
	agentName       = "azaria"
	agentLegacyName = "agent"
	agentDisplay    = "עזריה"
)

// agentShown is the name the agent's line shows (X-authentik-name, every app's «Good afternoon, …»), in the office's
// language: «עזריה» in a Hebrew office, «Azaria» in an English one (msg 6296: «good afternoon סוכן הלשכה ולא good
// afternoon azaria … וגם באנגלית זה צריך להיות באנגלית»). A change of language reaches the line at the next start.
func agentShown() string { return say(agentDisplay) }

// agentEmail is Azaria's address: azaria@ the office's own domain (officeDomain = MAIL_DOMAIN) when mail can reach it —
// an office on a server never gets a local placeholder; on a machine with no domain (a laptop's office: localhost),
// azaria@localhost, the placeholder that says so, as the owner's own is owner@localhost.
func agentEmail() string {
	if a := agentName + "@" + strings.TrimSpace(officeDomain); mailable(a) {
		return a
	}
	return agentName + "@localhost"
}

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

// ensureAgent keeps the users file's agent line Azaria's: an admin of the office whose hash nothing can match
// (unusablePrefix), so no form ever signs it in, named azaria, written azaria@<the office's domain>, shown «עזריה»
// in the office's language (agentShown: «Azaria» in an English office).
//
//   - A line that still says «agent agent@office.local סוכן-הלשכה» (every office before DGO-3813) is rewritten IN PLACE:
//     its uid, groups and hash are kept, so an app that keyed the agent by its uid keeps it. So is a line whose address
//     is stale (the office's domain changed).
//   - A PERSON's line named azaria (a usable hash) is never touched: the old line then keeps the name «agent».
//   - With create, a file with no agent line gets one (the enter link). Without it — at start (main) — nothing is added:
//     a file before its owner is first-run's (setup.go), and an office whose agent never signed in needs no line.
//
// Under the invitations' lock, the users file's other writer. It answers the agent line's name, and whether it wrote.
func ensureAgent(usersFile, invitesFile string, create bool) (string, bool, error) {
	name, wrote := agentName, false
	err := flocked(invitesFile+".lock", func() error {
		raw, err := os.ReadFile(usersFile)
		if err != nil {
			return err
		}
		lines := strings.Split(string(raw), "\n")
		at, personNamed := -1, false
		taken := map[string]bool{}
		for i, line := range lines {
			f := strings.Fields(line)
			if len(f) != 6 || strings.HasPrefix(f[0], "#") {
				continue
			}
			taken[f[0]] = true
			agentLine := strings.HasPrefix(f[5], unusablePrefix)
			switch {
			case f[0] == agentName && agentLine:
				at = i
			case f[0] == agentName:
				personNamed = true
			case f[0] == agentLegacyName && agentLine && at < 0:
				at = i
			}
		}
		if personNamed {
			name = agentLegacyName
		}
		if at >= 0 {
			f := strings.Fields(lines[at])
			want := strings.Join([]string{name, agentEmail(), agentShown(), f[3], f[4], f[5]}, " ")
			if strings.Join(f, " ") == want {
				return nil
			}
			lines[at] = want
			wrote = true
			return replaceFile(usersFile, []byte(strings.Join(lines, "\n")))
		}
		if !create {
			return nil
		}
		if taken[name] { // people named both azaria and agent: a second line by either name would stop the next start
			return fmt.Errorf("the names %q and %q are both people's: the office has no name to give its agent", agentName, agentLegacyName)
		}
		text := string(raw)
		if text != "" && !strings.HasSuffix(text, "\n") {
			text += "\n"
		}
		text += fmt.Sprintf("%s %s %s agent-%s admins %s%s\n",
			name, agentEmail(), agentShown(), randomToken(8), unusablePrefix, randomToken(30))
		wrote = true
		return replaceFile(usersFile, []byte(text))
	})
	return name, wrote, err
}

// mintEnterLink is `forward-auth -enter-link`: the agent made sure of, one code, printed as the link that spends it.
func mintEnterLink(e *enterCodes, usersFile, invitesFile, external, rd string, out io.Writer, now time.Time) int {
	agent, _, err := ensureAgent(usersFile, invitesFile, true)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -enter-link: the agent's line: %v\n", err)
		return 1
	}
	code, err := e.mint(agent, now)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -enter-link: %v\n", err)
		return 1
	}
	link := strings.TrimRight(external, "/") + "/enter?go=1&code=" + code
	if rd != "" {
		link += "&rd=" + url.QueryEscape(rd)
	}
	fmt.Fprintf(out, "%s\n", link)
	fmt.Fprintf(out, "(15 minutes, once: opening it signs that browser in as %q, Azaria, the office's agent)\n", agent)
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
			Title: "קישור כניסה של עזריה", Sub: "כניסה בלי סיסמה, פעם אחת",
			Text:       "הקישור הזה מכניס את הדפדפן שפותח אותו בתור עזריה. הוא עובד פעם אחת, ל-15 דקות.",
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
	ok = ok && u != nil && u.agent() // a code is minted for the agent's line only; a person by its name is not it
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
