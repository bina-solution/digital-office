package main

import (
	"bytes"
	"encoding/json"
	"log"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// The Telegram road of signing in with a code (code_telegram.go, DGO-2632, msg 1980): off until the office says on,
// the chat from this service's own store, the same store and limits as the mailed code, the code handed to the
// telegram app and never logged. The real handler and the real files on disk; only the telegram app is caught (or
// stood in for by an HTTP server).

type caughtTelegram struct {
	mu   sync.Mutex
	url  []string
	chat []int64
	code []string
}

func (c *caughtTelegram) send(url string, chat int64, code string) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.url, c.chat, c.code = append(c.url, url), append(c.chat, chat), append(c.code, code)
	return nil
}

func (c *caughtTelegram) count() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return len(c.code)
}

func (c *caughtTelegram) last() (string, int64, string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if len(c.code) == 0 {
		return "", 0, ""
	}
	n := len(c.code) - 1
	return c.url[n], c.chat[n], c.code[n]
}

const (
	tgSender  = "http://telegram:8984/api/signin-code"
	ownerChat = int64(123456789)
)

// tgServer is codeServer with the Telegram road on (and the mail road too when mail is true), the owner's account
// linked to ownerChat, and the bot's name already asked.
func tgServer(t *testing.T, mail bool) (*server, *caughtMail, *caughtTelegram) {
	t.Helper()
	s, m := codeServer(t)
	if !mail {
		s.codes.relay = ""
	}
	tg := &caughtTelegram{}
	s.codes.withTelegram(tgSender, "on")
	s.codes.tgSend = tg.send
	s.codes.tgAsk = func(string) string { return "BinaTestBot" }
	s.codes.refreshBot()
	linkTo(t, s, "owner", ownerChat)
	return s, m, tg
}

// linkTo links the account (as the users file says it now: its uid) to chat, as `dgo forward-auth telegram` does.
func linkTo(t *testing.T, s *server, name string, chat int64) {
	t.Helper()
	u := s.store().byName[name]
	if u == nil {
		t.Fatalf("no account %q", name)
	}
	if err := s.codes.links.set(name, u.UID, chat); err != nil {
		t.Fatal(err)
	}
}

func getPage(s *server, path string) *httptest.ResponseRecorder {
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, httptest.NewRequest("GET", path, nil))
	return w
}

func TestTheTelegramRoadIsOffUntilTheOfficeSaysOn(t *testing.T) {
	for _, setting := range []string{"", "off", "no", "0", "false", "maybe"} {
		s := testServer(t)
		s.codes = newMailCodes(filepath.Join(t.TempDir(), "codes"), "", "").withTelegram(tgSender, setting)
		if s.codes.tgOn() {
			t.Errorf("setting %q: the Telegram road is on", setting)
		}
		if w := getPage(s, "/code"); w.Code != http.StatusNotFound {
			t.Errorf("setting %q: /code = %d, want 404", setting, w.Code)
		}
		if strings.Contains(getPage(s, "/login").Body.String(), `href="/code`) {
			t.Errorf("setting %q: the sign-in card offers a code", setting)
		}
	}
	for _, setting := range []string{"on", "ON", " 1 ", "true", "yes"} {
		if !newMailCodes(filepath.Join(t.TempDir(), "codes"), "", "").withTelegram(tgSender, setting).tgOn() {
			t.Errorf("setting %q: the Telegram road is off", setting)
		}
	}
	// on, but no telegram app contributed its sender: off
	if newMailCodes(filepath.Join(t.TempDir(), "codes"), "", "").withTelegram("", "on").tgOn() {
		t.Errorf("the Telegram road is on with no sender")
	}
	// the mail road on and Telegram not chosen: the cards are the mail cards as they were — no Telegram anywhere
	s, _ := codeServer(t)
	s.codes.withTelegram(tgSender, "")
	login, code := getPage(s, "/login").Body.String(), getPage(s, "/code").Body.String()
	if !strings.Contains(login, "כניסה עם קוד במייל<") || strings.Contains(login+code, "טלגרם") {
		t.Errorf("with Telegram off the cards speak of it:\n%s\n%s", login, code)
	}
}

func TestATelegramCodeGoesToTheAccountsOwnChatAndSignsIn(t *testing.T) {
	s, mail, tg := tgServer(t, false)
	if login := getPage(s, "/login").Body.String(); !strings.Contains(login, "כניסה עם קוד בטלגרם<") {
		t.Fatalf("the sign-in card does not offer the Telegram code:\n%s", login)
	}
	card := getPage(s, "/code").Body.String()
	for _, want := range []string{"שלחו לי קוד בטלגרם", `name="via" value="telegram"`} {
		if !strings.Contains(card, want) {
			t.Fatalf("the code card lacks %q:\n%s", want, card)
		}
	}
	w := postCode(s, url.Values{"user": {at("Owner", "Bina-Solutions.co.il")}, "via": {"telegram"}, "rd": {"http://console.localhost/x"}})
	s.codes.wg.Wait()
	body := w.Body.String()
	if w.Code != http.StatusOK || !strings.Contains(body, `autocomplete="one-time-code"`) {
		t.Fatalf("asking for a code: %d, no code field", w.Code)
	}
	// the card names the bot, because a bot writes only to someone who pressed Start
	if !strings.Contains(body, `href="https://t.me/BinaTestBot"`) || !strings.Contains(body, "Start") {
		t.Fatalf("the sent card does not name the bot:\n%s", body)
	}
	to, chat, code := tg.last()
	if to != tgSender || chat != ownerChat || !sixDigits.MatchString(code) {
		t.Fatalf("handed (%q, %d, %q), want the sender, the owner's linked chat and six digits", to, chat, code)
	}
	if mailTo, _ := mail.last(); mailTo != "" {
		t.Fatalf("a Telegram code was also mailed to %q", mailTo)
	}
	if raw, _ := os.ReadFile(s.codes.path); strings.Contains(string(raw), code) {
		t.Fatalf("the code file holds the code itself: %s", raw)
	}
	w = postCode(s, url.Values{"user": {"owner"}, "code": {code}, "rd": {"http://console.localhost/x"}})
	if w.Code != http.StatusSeeOther || w.Header().Get("Location") != "http://console.localhost/x" || !signsIn(w) {
		t.Fatalf("the right code: %d to %q, want 303 to the return-to with a session", w.Code, w.Header().Get("Location"))
	}
	// once
	if w = postCode(s, url.Values{"user": {"owner"}, "code": {code}}); w.Code != http.StatusUnauthorized {
		t.Fatalf("the same code again: %d, want 401", w.Code)
	}
}

// The chat is the account's link in this service's own store, nothing else: an account with no link gets nothing (and
// no code is minted for it), nor does a name that is another account now (invited again: a new uid); an account whose
// address is a placeholder signs in by Telegram once it is linked.
func TestTheChatIsTheAccountsLinkAndNothingElse(t *testing.T) {
	s, _, tg := tgServer(t, false)
	linkTo(t, s, "owner", 0)
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	if raw, _ := os.ReadFile(s.codes.path); tg.count() != 0 || len(bytes.TrimSpace(raw)) != 0 {
		t.Fatalf("an account with no link: %d sent, codes file %q", tg.count(), raw)
	}
	linkTo(t, s, "owner", ownerChat)
	s.store().byName["owner"].UID = "a-new-account-of-the-same-name"
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	if tg.count() != 0 {
		t.Fatalf("a name invited again got the old person's chat: %d sent", tg.count())
	}
	linkTo(t, s, "agent", 987654321) // agent@office.local: no address mail can reach
	postCode(s, url.Values{"user": {"agent"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	if _, chat, code := tg.last(); chat != 987654321 || code == "" {
		t.Fatalf("a linked account with a placeholder address: sent to %d", chat)
	}
}

func TestBothRoadsOnTheCardOffersBothAndEachGoesItsWay(t *testing.T) {
	s, mail, tg := tgServer(t, true)
	if login := getPage(s, "/login").Body.String(); !strings.Contains(login, "כניסה עם קוד במייל / בטלגרם<") {
		t.Fatalf("the sign-in card does not name both roads:\n%s", login)
	}
	card := getPage(s, "/code").Body.String()
	if !strings.Contains(card, `name="via" value="telegram"`) || !strings.Contains(card, `name="via" value="mail"`) {
		t.Fatalf("the code card does not offer both roads:\n%s", card)
	}
	postCode(s, url.Values{"user": {"owner"}, "via": {"mail"}})
	s.codes.wg.Wait()
	if to, _ := mail.last(); to != at("owner", "bina-solutions.co.il") || tg.count() != 0 {
		t.Fatalf("the mail road: mailed to %q, %d by Telegram", to, tg.count())
	}
	// the account's minute is one for both roads: Telegram right after the mail sends nothing
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	if tg.count() != 0 || len(mail.to) != 1 {
		t.Fatalf("a second road within the minute sent again: %d by Telegram, %d mailed", tg.count(), len(mail.to))
	}
	// a road nobody offers is the default one: mail, while mail is on
	if s.road("") != "mail" || s.road("fax") != "mail" || s.road("telegram") != "telegram" {
		t.Fatalf("road: %q %q %q", s.road(""), s.road("fax"), s.road("telegram"))
	}
}

func TestTheTelegramCardIsTheSameWhetherOrNotAnAccountMatched(t *testing.T) {
	s, _, tg := tgServer(t, false)
	strip := func(b, typed string) string { return strings.ReplaceAll(b, typed, "") }
	known := postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	none := postCode(s, url.Values{"user": {"nobody"}, "via": {"telegram"}})
	unlinked := postCode(s, url.Values{"user": {"agent"}, "via": {"telegram"}}) // an account, but no Telegram linked
	s.codes.wg.Wait()
	if known.Code != none.Code || known.Code != unlinked.Code {
		t.Fatalf("statuses %d / %d / %d", known.Code, none.Code, unlinked.Code)
	}
	a, b, c := strip(known.Body.String(), "owner"), strip(none.Body.String(), "nobody"), strip(unlinked.Body.String(), "agent")
	if a != b || a != c {
		t.Fatalf("the card differs between a matched account and none")
	}
	if tg.count() != 1 {
		t.Fatalf("handed to Telegram %d times, want once (only the linked account)", tg.count())
	}
}

func TestATelegramCodeIsBurnedByWrongTriesAndEndsInTenMinutes(t *testing.T) {
	s, _, tg := tgServer(t, false)
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	_, _, code := tg.last()
	wrong := "000000"
	if code == wrong {
		wrong = "111111"
	}
	for i := 0; i < mailCodeTries; i++ {
		if w := postCode(s, url.Values{"user": {"owner"}, "code": {wrong}}); w.Code != http.StatusUnauthorized {
			t.Fatalf("wrong try %d: %d, want 401", i+1, w.Code)
		}
	}
	// the sign-in limiter now holds this address (429); past it, the code itself is burned
	if w := postCode(s, url.Values{"user": {"owner"}, "code": {code}}); w.Code != http.StatusTooManyRequests {
		t.Fatalf("the right code after %d wrong ones from one address: %d, want 429", mailCodeTries, w.Code)
	}
	s.limit = newLimiter()
	if w := postCode(s, url.Values{"user": {"owner"}, "code": {code}}); w.Code != http.StatusUnauthorized {
		t.Fatalf("a burned code: %d, want 401", w.Code)
	}

	// ten minutes: the file says when a code ends; past it, the right code is refused
	s, _, tg = tgServer(t, false)
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	_, _, code = tg.last()
	raw, err := os.ReadFile(s.codes.path)
	if err != nil {
		t.Fatal(err)
	}
	var c mailCode
	if err := json.Unmarshal(bytes.TrimSpace(raw), &c); err != nil {
		t.Fatalf("the code file: %v (%s)", err, raw)
	}
	c.Until = time.Now().Add(-time.Second).Unix()
	if err := s.codes.write([]mailCode{c}); err != nil {
		t.Fatal(err)
	}
	if w := postCode(s, url.Values{"user": {"owner"}, "code": {code}}); w.Code != http.StatusUnauthorized {
		t.Fatalf("a code past its ten minutes: %d, want 401", w.Code)
	}
}

func TestOneAddressCannotAskTelegramWithoutEnd(t *testing.T) {
	s, _, tg := tgServer(t, false)
	for i := 0; i < limitFails; i++ {
		if w := postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}}); w.Code != http.StatusOK {
			t.Fatalf("ask %d: %d", i+1, w.Code)
		}
	}
	if w := postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}}); w.Code != http.StatusTooManyRequests {
		t.Fatalf("ask %d from one address: %d, want 429", limitFails+1, w.Code)
	}
	s.codes.wg.Wait()
	if tg.count() != 1 {
		t.Fatalf("%d asks in a minute reached Telegram %d times, want once", limitFails+1, tg.count())
	}
}

// The real sender against a stand-in telegram app that answers with the code in its refusal: no log line, and no
// error, carries it — and the code travels in a POST body, never a URL.
func TestTheTelegramCodeIsNeverLogged(t *testing.T) {
	type got struct {
		method, uri, ctype string
		chat               float64
		code               string
	}
	var mu sync.Mutex
	var asked []got
	stand := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var b map[string]any
		_ = json.NewDecoder(r.Body).Decode(&b)
		chat, _ := b["chat_id"].(float64)
		code, _ := b["code"].(string)
		mu.Lock()
		asked = append(asked, got{r.Method, r.URL.String(), r.Header.Get("Content-Type"), chat, code})
		mu.Unlock()
		w.WriteHeader(http.StatusConflict)
		_ = json.NewEncoder(w).Encode(map[string]string{"detail": "Telegram did not take " + code})
	}))
	defer stand.Close()
	s, _, _ := tgServer(t, false)
	s.codes.tg, s.codes.tgSend = stand.URL+"/api/signin-code", tgSendHTTP
	var buf bytes.Buffer
	log.SetOutput(&buf)
	defer log.SetOutput(os.Stderr)
	postCode(s, url.Values{"user": {"owner"}, "via": {"telegram"}})
	s.codes.wg.Wait()
	mu.Lock()
	defer mu.Unlock()
	if len(asked) != 1 {
		t.Fatalf("the stand-in was asked %d times, want once", len(asked))
	}
	a := asked[0]
	if a.method != "POST" || strings.Contains(a.uri, a.code) || a.ctype != "application/json" ||
		int64(a.chat) != ownerChat || !sixDigits.MatchString(a.code) {
		t.Fatalf("the stand-in got %+v", a)
	}
	if !strings.Contains(buf.String(), "not sent by Telegram") || strings.Contains(buf.String(), a.code) {
		t.Fatalf("the log, with the code %s:\n%s", a.code, buf.String())
	}
}

// The bot's name is asked off the request: a telegram app that hangs never holds the sign-in page, and the card then
// says where the code comes from without a link.
func TestTheBotsNameNeverHoldsThePage(t *testing.T) {
	release := make(chan struct{})
	asked := 0
	var mu sync.Mutex
	stand := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		asked++
		mu.Unlock()
		<-release
		_ = json.NewEncoder(w).Encode(map[string]any{"ok": true, "bot": "BinaSolutionsAgentBot"})
	}))
	defer stand.Close()
	s, _, _ := tgServer(t, false)
	s.codes.tg, s.codes.tgAsk, s.codes.bot, s.codes.botAt = stand.URL, tgBotHTTP, "", time.Time{}
	start := time.Now()
	getPage(s, "/code")
	body := postCode(s, url.Values{"user": {"nobody"}, "via": {"telegram"}}).Body.String()
	if took := time.Since(start); took > 3*time.Second { // the ask's own timeout is 5 s: held, the cards would take it
		t.Fatalf("two cards took %s while the telegram app hung", took)
	}
	if !strings.Contains(body, "של הלשכה") || strings.Contains(body, "t.me/") {
		t.Fatalf("the card without a bot name:\n%s", body)
	}
	close(release)
	for i := 0; i < 100 && s.codes.botName() != "BinaSolutionsAgentBot"; i++ {
		time.Sleep(20 * time.Millisecond)
	}
	mu.Lock()
	defer mu.Unlock()
	if s.codes.botName() != "BinaSolutionsAgentBot" || asked != 1 {
		t.Fatalf("the bot's name %q, asked %d times (want once)", s.codes.botName(), asked)
	}
	for _, bad := range []string{`x" onclick="y`, "abc", "a-b-c-d-e", strings.Repeat("a", 33), "שלום_בוט"} {
		if okBotName(bad) != "" {
			t.Errorf("okBotName(%q) kept it", bad)
		}
	}
}

func TestTheTelegramLinkIsWrittenFromTheShellOnly(t *testing.T) {
	s, _, usersFile := inviteOffice(t)
	uid := s.store().byName["owner"].UID
	l := &tgLinks{path: filepath.Join(t.TempDir(), "telegram")}
	link := func(line string) (int, string) {
		var out bytes.Buffer
		rc := linkTelegram(l, usersFile, strings.NewReader(line+"\n"), &out)
		return rc, strings.TrimSpace(out.String())
	}
	if rc, out := link("owner 123456789"); rc != 0 || out != "owner: Telegram 123456789" || l.chat("owner", uid) != 123456789 {
		t.Fatalf("link: %d %q, chat %d", rc, out, l.chat("owner", uid))
	}
	if raw, _ := os.ReadFile(l.path); string(raw) != "owner 123456789 "+uid+"\n" {
		t.Fatalf("the file: %q", raw)
	}
	for _, bad := range []string{"owner +972500000001", "owner @owner", "owner 0500000001", "owner -5", "owner 12a",
		"owner 4503599627370496", "nobody 123456789", "owner", "owner 1 2"} {
		if rc, _ := link(bad); rc == 0 {
			t.Errorf("%q was linked", bad)
		}
	}
	if l.chat("owner", uid) != 123456789 || l.chat("nobody", uid) != 0 || l.chat("owner", "another-uid") != 0 {
		t.Fatalf("a refused link changed the file, or another account of the name has the chat")
	}
	var out bytes.Buffer
	if listTelegram(l, &out); out.String() != "owner 123456789\n" {
		t.Fatalf("list: %q", out.String())
	}
	if rc, out := link("owner -"); rc != 0 || out != "owner: no Telegram" || l.chat("owner", uid) != 0 {
		t.Fatalf("unlink: %d %q, chat %d", rc, out, l.chat("owner", uid))
	}
}

// A code is a FIRST step, as a password is: an account with a second step (FORWARD_AUTH_SECOND_STEP) goes on to it
// after the right code — a step cookie and the step's card, never a session. Only to a step that is set up: before its
// enrolment (which follows the password) a code alone neither signs in nor enrols. And with no second-step file to
// ask, nobody it names is signed in on a code.
func TestARightCodeLeadsToTheSecondStep(t *testing.T) {
	s, h, secondFile := stepServer(t)
	s.secondBook = newSecondBook(secondFile)
	tg := &caughtTelegram{}
	fresh := func() {
		s.codes = newMailCodes(filepath.Join(t.TempDir(), "codes"), "", "").withTelegram(tgSender, "on")
		s.codes.tgSend, s.codes.tgAsk = tg.send, func(string) string { return "" }
		linkTo(t, s, "owner", ownerChat)
		s.limit = newLimiter()
	}
	ask := func() string {
		stepPost(h, "/code", url.Values{"user": {"owner"}, "via": {"telegram"}}, nil)
		s.codes.wg.Wait()
		_, _, code := tg.last()
		if code == "" {
			t.Fatal("no code was handed to Telegram")
		}
		return code
	}
	fresh()
	w := stepPost(h, "/code", url.Values{"user": {"owner"}, "code": {ask()}}, nil)
	if c := stepCookies(w); w.Code != http.StatusForbidden || c[stepCookie] != nil || signsIn(w) ||
		strings.Contains(w.Body.String(), "otpauth://") {
		t.Fatalf("a right code before the step is set up: %d, step cookie %v, signed in %t; want 403 and nothing",
			w.Code, c[stepCookie] != nil, signsIn(w))
	}
	key, _ := stepEnrol(t, h) // the password, then the enrolment — as it always was
	fresh()
	w = stepPost(h, "/code", url.Values{"user": {"owner"}, "code": {ask()}}, nil)
	c := stepCookies(w)
	if w.Code != http.StatusOK || c[stepCookie] == nil || signsIn(w) || strings.Contains(w.Body.String(), "otpauth://") {
		t.Fatalf("the right code for an enrolled account: %d, step cookie %v, signed in %t; want the step's card",
			w.Code, c[stepCookie] != nil, signsIn(w))
	}
	if w = stepPost(h, "/second", url.Values{"code": {totpAt(key, 1)}}, c[stepCookie]); !signsIn(w) {
		t.Fatalf("the second step after a code did not sign in: %d", w.Code)
	}
	// no book: refused, not signed in
	s.secondBook = nil
	fresh()
	if w = stepPost(h, "/code", url.Values{"user": {"owner"}, "code": {ask()}}, nil); w.Code != http.StatusInternalServerError || signsIn(w) {
		t.Fatalf("a named account with no second-step file: %d, signed in %t; want 500 and no session", w.Code, signsIn(w))
	}
}
