package main

// code.go — signing in with a one-time code mailed to the account's own address (DGO-2632).
//
// WHY: the owner, 2026-11-26 (group msg 1980): «כמו הסטאנדארט בעולם … התחברות עם קוד במייל או בטלגרם». A person
// whose account holds an address signs in without a password: the address the office already knows receives six
// digits, and the browser that types them is signed in. Nobody's password is typed by anyone for it (the accounts of
// msg 1980 — his, Adel's, Examplen's — sign in this way or choose their own).
//
// THE SHAPE (the door code's, device.go, with a mailbox in the middle):
//
//	GET  /code            the card asks for the user name or the email
//	POST /code            (no `code` field) finds the account by its name or its email, mints six digits, keeps ONLY
//	                      sha256(account|code) with its end and the tries left, and mails the digits to the
//	                      account's OWN address — never to one typed here. The answer is the same card whether or
//	                      not an account matched, and the mail goes out after the answer, so neither the page nor
//	                      its time tells a stranger which names and addresses are accounts here.
//	POST /code            (with `code`) spends a live code of that account, then signs the browser in exactly as the
//	                      password form does: the session, the approved device, the way back (sendBack).
//
// LIMITS: ten minutes a code, five wrong tries (each wrong one costs every live code of that account a try), at most
// three live per account; per account, one mail a minute, six an hour, and none for the rest of the hour after three
// codes burned by wrong guesses (the account's hour: mailCodeKeep); per address, five asks before a block that grows
// (its own limiter); and the sign-in's own limiter (per address, and per name and address) in front of the code.
//
// WHERE THE MAIL GOES OUT: the relay the mail app contributes (apps/mail/app.json `contributes.env.forward-auth`:
// FORWARD_AUTH_CODE_SMTP + FORWARD_AUTH_CODE_FROM) — the office's own mail server, which relays for the containers of
// its network (PERMIT_DOCKER). A base service names no app (G9): without the mail app the two values are empty, and
// a sender the world cannot answer (no-reply@localhost, a laptop's office) keeps it off too. Off means no link on the
// sign-in card and /code answers 404.
//
// THE TELEGRAM ROAD (the owner's «או בטלגרם»; code_telegram.go): the same codes, the same store and limits, another
// way to the person — the account's own Telegram chat, held in this service's own store beside the codes, and the
// office's bot writes it. Either road on = the card's link and /code; the password form never changes.

import (
	"crypto/hmac"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"math/big"
	"mime"
	"net"
	"net/http"
	"net/smtp"
	"os"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	mailCodeTTL         = 10 * time.Minute // (handoff.go's codeTTL is another code's)
	mailCodeTries       = 5
	mailCodeLive        = 3                // per account
	mailCodeResend      = time.Minute      // per account: a mailbox is not a target to fill
	mailCodeSendTimeout = 20 * time.Second // the whole SMTP conversation
	defaultCodeFile     = "/etc/forward-auth/codes"
	// AN ACCOUNT'S HOUR (the second reader): a code whose tries are used up is not gone — it stays in the file for
	// mailCodeKeep with its tries at 0, so neither the minute between mails nor these caps can be stepped around by
	// burning codes. An account gets at most mailCodeHourMints mails an hour, and after mailCodeHourBurned codes
	// burned by wrong guesses it gets none until the hour has passed: at most 15 wrong guesses an hour against an
	// account, from any number of addresses (6 digits: ~1 in 67,000 a day). The price, chosen: a stranger who
	// burns a person's codes stops that person's codes for the hour — the password still works.
	mailCodeKeep       = time.Hour
	mailCodeHourMints  = 6
	mailCodeHourBurned = 3
)

type mailCode struct {
	User  string `json:"u"`
	Hash  string `json:"h"`
	Made  int64  `json:"made"`
	Until int64  `json:"until"`
	Tries int    `json:"tries"`
}

func (c mailCode) live(now time.Time) bool { return c.Until > now.Unix() && c.Tries > 0 }

type mailCodes struct {
	path  string
	relay string // host:port of the office's mail server, inside the office's network
	from  string
	// send is smtpSend; a test hands its own. It runs after the answer (sending), waited for by wg in a test.
	send func(relay, from, to, subject, body string) error
	wg   sync.WaitGroup
	// asks counts the requests for a code per address — every one is counted, as the password form counts a
	// failure: five, then a minute, growing to an hour. Its own limiter: asking never touches the password's.
	asks *limiter
	// THE TELEGRAM ROAD (code_telegram.go). tg is the telegram app's sender, kept only when the office switched the
	// road on (withTelegram); empty = no Telegram. links is each account's chat, beside this file. tgSend hands the
	// app a code (tgSendHTTP); tgAsk asks it the bot's @name for the card (tgBotHTTP), off the request (botName).
	tg      string
	links   *tgLinks
	tgSend  func(url string, chat int64, code string) error
	tgAsk   func(url string) string
	botMu   sync.Mutex
	bot     string
	botAt   time.Time
	botBusy bool
}

func newMailCodes(path, relay, from string) *mailCodes {
	return &mailCodes{path: path, relay: strings.TrimSpace(relay), from: strings.TrimSpace(from), send: smtpSend,
		asks: newLimiter(), links: &tgLinks{path: linksPath(path)}, tgSend: tgSendHTTP, tgAsk: tgBotHTTP}
}

// mailOn: a relay, and a sender address a mailbox out there can be sent from.
func (m *mailCodes) mailOn() bool { return m != nil && m.relay != "" && mailable(m.from) }

// tgOn: the telegram app's sender, and the office's yes for it.
func (m *mailCodes) tgOn() bool { return m != nil && m.tg != "" }

// on: either road — the card's link and /code.
func (m *mailCodes) on() bool { return m.mailOn() || m.tgOn() }

// mailable is an address mail can reach: a domain with a dot that is not one of the names kept for no one
// (localhost, .local, .invalid, .test, .example, example.com/net/org) — the placeholders accounts carry
// (`owner@localhost`, `agent@office.local`, `ci@example.com`).
func mailable(addr string) bool {
	at := strings.LastIndex(addr, "@")
	if at < 1 || at == len(addr)-1 || strings.ContainsAny(addr, " \t\r\n<>,;") {
		return false
	}
	dom := strings.ToLower(strings.TrimSuffix(addr[at+1:], "."))
	if !strings.Contains(dom, ".") {
		return false
	}
	for _, kept := range []string{".localhost", ".local", ".invalid", ".test", ".example"} {
		if strings.HasSuffix(dom, kept) {
			return false
		}
	}
	switch dom {
	case "example.com", "example.net", "example.org":
		return false
	}
	return true
}

func (m *mailCodes) locked(fn func() error) error {
	f, err := os.OpenFile(m.path+".lock", os.O_CREATE|os.O_RDWR, 0o600)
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

// hour is the file's codes made within mailCodeKeep of now — running, spent by wrong tries, or pushed out — the
// history every count reads (a line that does not parse is dropped). Which of them still sign in is mailCode.live.
func (m *mailCodes) hour(now time.Time) ([]mailCode, error) {
	raw, err := os.ReadFile(m.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var out []mailCode
	for _, line := range strings.Split(string(raw), "\n") {
		var c mailCode
		if json.Unmarshal([]byte(strings.TrimSpace(line)), &c) == nil && c.Hash != "" && c.User != "" &&
			now.Unix()-c.Made < int64(mailCodeKeep/time.Second) {
			out = append(out, c)
		}
	}
	return out, nil
}

func (m *mailCodes) write(list []mailCode) error {
	var b strings.Builder
	for _, c := range list {
		j, _ := json.Marshal(c)
		b.Write(j)
		b.WriteByte('\n')
	}
	return replaceFile(m.path, []byte(b.String()))
}

var (
	errCodeTooSoon = errors.New("a code was mailed to this account less than a minute ago")
	errCodeHour    = errors.New("this account's codes are stopped for the hour (too many mailed, or burned by wrong guesses)")
)

// mint makes six digits for user and keeps their hash. errCodeTooSoon when the account's newest code is under a
// minute old, errCodeHour when its hour is used up (mailCodeKeep): nothing is minted, and nothing is mailed.
func (m *mailCodes) mint(user string, now time.Time) (string, error) {
	n, err := rand.Int(rand.Reader, big.NewInt(1_000_000))
	if err != nil {
		return "", err
	}
	code := fmt.Sprintf("%06d", n.Int64())
	err = m.locked(func() error {
		list, err := m.hour(now)
		if err != nil {
			return err
		}
		var running []int
		mints, burned := 0, 0
		for i, c := range list {
			if c.User != user {
				continue
			}
			if now.Unix()-c.Made < int64(mailCodeResend/time.Second) {
				return errCodeTooSoon
			}
			mints++
			if c.Tries <= 0 {
				burned++
			}
			if c.live(now) {
				running = append(running, i)
			}
		}
		if mints >= mailCodeHourMints || burned >= mailCodeHourBurned {
			return errCodeHour
		}
		for len(running) >= mailCodeLive { // the account's oldest running code ends — ended, not burned
			list[running[0]].Until = now.Unix()
			running = running[1:]
		}
		list = append(list, mailCode{User: user, Hash: codeHash(user + "|" + code), Made: now.Unix(),
			Until: now.Add(mailCodeTTL).Unix(), Tries: mailCodeTries})
		return m.write(list)
	})
	if err != nil {
		return "", err
	}
	return code, nil
}

// spend is true once for a live code of user: it is struck off as it is used. A wrong code costs every live
// code of that account one try; a code that could not be struck off is not spent.
func (m *mailCodes) spend(user, code string, now time.Time) bool {
	code = strings.Map(func(r rune) rune {
		if r >= '0' && r <= '9' {
			return r
		}
		return -1
	}, code)
	if user == "" || len(code) != 6 {
		return false
	}
	h := codeHash(user + "|" + code)
	ok := false
	_ = m.locked(func() error {
		list, err := m.hour(now)
		if err != nil {
			return err
		}
		keep := list[:0]
		for _, c := range list {
			if c.User == user && c.live(now) && !ok && hmac.Equal([]byte(c.Hash), []byte(h)) {
				ok = true
				continue // a spent code leaves the file: it was used, not burned
			}
			keep = append(keep, c)
		}
		if !ok {
			for i := range keep {
				if keep[i].User == user && keep[i].live(now) {
					keep[i].Tries-- // a burned code stays for the hour, at 0 (mint counts it)
				}
			}
		}
		if err := m.write(keep); err != nil {
			ok = false
			return err
		}
		return nil
	})
	return ok
}

// smtpSend is one message through the office's own relay: plain SMTP inside the office's network (the mail server
// offers no STARTTLS to its compose network, apps/mail/docker-compose.yml), no login (it relays for its network).
func smtpSend(relay, from, to, subject, body string) error {
	conn, err := net.DialTimeout("tcp", relay, mailCodeSendTimeout)
	if err != nil {
		return err
	}
	_ = conn.SetDeadline(time.Now().Add(mailCodeSendTimeout))
	host, _, _ := net.SplitHostPort(relay)
	c, err := smtp.NewClient(conn, host)
	if err != nil {
		conn.Close()
		return err
	}
	defer c.Close()
	if err := c.Hello(from[strings.LastIndex(from, "@")+1:]); err != nil { // a full domain name: a strict HELO check passes
		return err
	}
	if err := c.Mail(from); err != nil {
		return err
	}
	if err := c.Rcpt(to); err != nil {
		return err
	}
	w, err := c.Data()
	if err != nil {
		return err
	}
	dom := from[strings.LastIndex(from, "@")+1:]
	id := make([]byte, 12)
	_, _ = rand.Read(id)
	enc := base64.StdEncoding.EncodeToString([]byte(body))
	var b strings.Builder
	b.WriteString("From: " + mime.BEncoding.Encode("utf-8", say("הלשכה הדיגיטלית")) + " <" + from + ">\r\n")
	b.WriteString("To: <" + to + ">\r\n")
	b.WriteString("Subject: " + mime.BEncoding.Encode("utf-8", subject) + "\r\n")
	b.WriteString("Date: " + time.Now().UTC().Format(time.RFC1123Z) + "\r\n")
	b.WriteString("Message-ID: <" + base64.RawURLEncoding.EncodeToString(id) + "@" + dom + ">\r\n")
	b.WriteString("Auto-Submitted: auto-generated\r\nMIME-Version: 1.0\r\n")
	b.WriteString("Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n\r\n")
	for len(enc) > 76 {
		b.WriteString(enc[:76] + "\r\n")
		enc = enc[76:]
	}
	b.WriteString(enc + "\r\n")
	if _, err := w.Write([]byte(b.String())); err != nil {
		return err
	}
	if err := w.Close(); err != nil {
		return err
	}
	return c.Quit()
}

// account is the user a typed name or address stands for: the name as it is, the name in any case, or the ONE
// account whose email it is — and, for the mail road, only an account with an address mail can reach (the Telegram
// road asks the account's link after the answer; spending asks no road: only an account sent a code holds one). nil
// otherwise.
func (s *server) codeAccount(typed, via string) *user {
	typed = strings.TrimSpace(typed)
	if typed == "" || len(typed) > 254 {
		return nil
	}
	users := s.store()
	u := users.byName[typed]
	if u == nil {
		var hit *user
		for _, x := range users.byName {
			if strings.EqualFold(x.Name, typed) || strings.EqualFold(x.Email, typed) {
				if hit != nil && hit != x {
					return nil // two accounts answer to it: neither is guessed
				}
				hit = x
			}
		}
		u = hit
	}
	// an account with no usable password (users.go `unusable`: a migrated service account) is refused here as the
	// password form refuses it — a code is another way into an account that signs in, never a way into one that does not
	if u == nil || u.unusable || via == "mail" && !mailable(u.Email) {
		return nil
	}
	return u
}

type codeForm struct {
	ReturnTo string
	State    string
	User     string // what the person typed — carried to the second step as typed, never the account it found
	Sent     bool
	Error    string
	Via      string // "mail" or "telegram": the road the person chose (the card's button), carried to «שליחה שוב»
	MailOn   bool
	TgOn     bool
	Bot      string // the bot's @name, for «פתחו את הבוט ולחצו Start»
}

// card fills what the card shows from the roads that are on — never from whether an account matched.
func (s *server) card(f codeForm) codeForm {
	f.MailOn, f.TgOn = s.codes.mailOn(), s.codes.tgOn()
	if f.TgOn {
		f.Bot = s.codes.botName()
	}
	return f
}

// road is the road a code goes by: the one asked for when it is on, else the one that is.
func (s *server) road(asked string) string {
	if asked == "telegram" && s.codes.tgOn() || !s.codes.mailOn() {
		return "telegram"
	}
	return "mail"
}

func (s *server) codeHandler(w http.ResponseWriter, r *http.Request) {
	if !s.codes.on() {
		notFound(w, r)
		return
	}
	if !s.accessOK(w, r) {
		return
	}
	switch r.Method {
	case http.MethodGet, http.MethodHead:
		rd := r.URL.Query().Get("rd")
		if !s.okReturnTo(rd) {
			rd = ""
		}
		st := r.URL.Query().Get(stateParam)
		if !okState(st) {
			st = ""
		}
		renderPage(w, http.StatusOK, "code", s.card(codeForm{ReturnTo: rd, State: st}))
	case http.MethodPost:
		s.doCode(w, r)
	default:
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
	}
}

func (s *server) doCode(w http.ResponseWriter, r *http.Request) {
	if err := r.ParseForm(); err != nil {
		renderPage(w, http.StatusBadRequest, "code", s.card(codeForm{Error: "הבקשה לא נקראה."}))
		return
	}
	f := codeForm{ReturnTo: r.PostFormValue("rd"), State: r.PostFormValue(stateParam),
		User: strings.TrimSpace(r.PostFormValue("user")), Via: s.road(r.PostFormValue("via"))}
	f = s.card(f)
	if !s.okReturnTo(f.ReturnTo) {
		f.ReturnTo = ""
	}
	if !okState(f.State) {
		f.State = ""
	}
	now := time.Now()
	keys := limitKeys(f.User, r)
	if left := s.limit.begin(now, keys...); left > 0 {
		secs := int(left/time.Second) + 1
		w.Header().Set("Retry-After", strconv.Itoa(secs))
		f.Sent, f.Error = r.PostFormValue("code") != "", "יותר מדי ניסיונות. נסו שוב בעוד "+strconv.Itoa(secs)+" שניות."
		renderPage(w, http.StatusTooManyRequests, "code", f)
		return
	}
	ok, judged := false, true
	defer func() {
		if judged {
			s.limit.end(time.Now(), ok, keys...)
		} else {
			s.limit.release(keys...)
		}
	}()
	// the first step: a code to the account's own address or Telegram, and the same card whatever was found
	if r.PostFormValue("code") == "" {
		u := s.codeAccount(f.User, f.Via)
		judged = false // asking for a code is not a sign-in either way (limit.go release); the minute is mint's
		// …but every ask is counted per address on its own limiter: one address cannot mail every account
		ask := "ask:" + clientKey(clientIP(r))
		if left := s.codes.asks.begin(now, ask); left > 0 {
			secs := int(left/time.Second) + 1
			w.Header().Set("Retry-After", strconv.Itoa(secs))
			f.Error = "יותר מדי בקשות לקוד. נסו שוב בעוד " + strconv.Itoa(secs) + " שניות."
			renderPage(w, http.StatusTooManyRequests, "code", f)
			return
		}
		s.codes.asks.end(now, false, ask)
		f.Sent = true
		if u != nil {
			// minted AND mailed after the answer: before it, a matched account and a stranger do the same work
			// (none), so neither the page nor its time says whether an account matched
			to, name, uid, ip, via := u.Email, u.Name, u.UID, clientIP(r), f.Via
			s.codes.wg.Add(1)
			go func() {
				defer s.codes.wg.Done()
				var chat int64
				if via == "telegram" {
					// the account's own chat, from this service's own store (code_telegram.go) — never from what was
					// typed, never from another app's records; none linked, nothing is minted
					if chat = s.codes.links.chat(name, uid); chat == 0 {
						log.Printf("forward-auth: sign-in code not sent, no Telegram is linked to the account: user=%q ip=%q", name, ip)
						return
					}
				}
				code, err := s.codes.mint(name, now)
				switch {
				case errors.Is(err, errCodeTooSoon):
					log.Printf("forward-auth: sign-in code not sent, one went out under a minute ago: user=%q ip=%q", name, ip)
					return
				case errors.Is(err, errCodeHour):
					log.Printf("forward-auth: sign-in code not sent, the account's hour is used up: user=%q ip=%q", name, ip)
					return
				case err != nil:
					log.Printf("forward-auth: sign-in code not kept: %v", err)
					return
				}
				if via == "telegram" {
					if err := s.codes.tgSend(s.codes.tg, chat, code); err != nil {
						log.Printf("forward-auth: sign-in code not sent by Telegram: user=%q: %v", name, err)
						return
					}
					log.Printf("forward-auth: sign-in code sent by Telegram: user=%q ip=%q", name, ip)
					return
				}
				err = s.codes.send(s.codes.relay, s.codes.from, to, say("קוד כניסה ללשכה: ")+code,
					say("קוד הכניסה שלך ללשכה: ")+code+say("\n\nהוא תקף 10 דקות, לכניסה אחת.\n"+
						"אם לא ביקשת קוד, אפשר להתעלם מההודעה — בלי הקוד אי אפשר להיכנס.\n"))
				if err != nil {
					log.Printf("forward-auth: sign-in code not mailed: user=%q: %v", name, err)
					return
				}
				log.Printf("forward-auth: sign-in code mailed: user=%q ip=%q", name, ip)
			}()
		}
		renderPage(w, http.StatusOK, "code", f)
		return
	}

	// the second step: the code
	u := s.codeAccount(f.User, "")
	if u == nil || !s.codes.spend(u.Name, r.PostFormValue("code"), now) {
		log.Printf("forward-auth: sign-in by code failed: user=%q ip=%q", s.logName(f.User), clientIP(r))
		f.Sent, f.Error = true, "הקוד שגוי או שפג תוקפו."
		renderPage(w, http.StatusUnauthorized, "code", f)
		return
	}
	ok = true
	if secondStep[strings.ToLower(u.Name)] {
		// a code is the first step, as a password is: an account with a second step goes on to it (second.go) — and
		// with no book to ask, nobody named there is signed in on a code alone
		if s.secondBook == nil {
			secondUnavailable(w, errors.New("an account with a second step, and no second-step file"))
			return
		}
		// …and only to a step that is set up: a code and a first enrolment would be ONE factor — whoever holds the
		// mailbox or the Telegram would enrol their own authenticator (the second reader's second round). The step is
		// set up after the password, as it always was.
		on, err := s.secondBook.enrolled(u.Name)
		if err != nil {
			secondUnavailable(w, err)
			return
		}
		if !on {
			log.Printf("forward-auth: code accepted, the second step is not set up — the password first: user=%q ip=%q", u.Name, clientIP(r))
			f.Sent, f.Error = false, "לחשבון הזה יש שלב שני שעוד לא הוגדר. היכנסו פעם אחת עם הסיסמה כדי להגדיר אותו."
			renderPage(w, http.StatusForbidden, "code", f)
			return
		}
		s.stepAfter(w, r, s.secondBook, u, f.ReturnTo, f.State, now, "code accepted")
		return
	}
	log.Printf("forward-auth: signed in by code: user=%q ip=%q", u.Name, clientIP(r))
	s.sign.set(w, u.Name, s.secureCookie, s.cookieDomain)
	s.setDevice(w, time.Now())
	rd := f.ReturnTo
	if rd == "" {
		rd = s.external + "/"
	}
	s.sendBack(w, r, u.Name, rd, f.State)
}
