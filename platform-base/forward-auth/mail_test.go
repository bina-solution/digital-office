package main

// mail_test.go — Azaria's own line (enter.go ensureAgent) and the card every mail is (mail.go), DGO-3813.

import (
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"io"
	"mime"
	"mime/multipart"
	"net/http"
	"net/mail"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func withOfficeDomain(t *testing.T, d string) {
	t.Helper()
	was := officeDomain
	officeDomain = d
	t.Cleanup(func() { officeDomain = was })
}

func usersText(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// Every office before DGO-3813 has «agent agent@office.local סוכן-הלשכה»; start rewrites it in place as Azaria's —
// uid, groups and hash kept — once, and the line still loads as the agent's.
func TestTheOldAgentLineBecomesAzarias(t *testing.T) {
	withOfficeDomain(t, "exampler.digital-office.co.il")
	dir := t.TempDir()
	path := filepath.Join(dir, "users")
	hash := unusablePrefix + strings.Repeat("x", 30)
	pw, err := hashPassword(testPassword)
	if err != nil {
		t.Fatal(err)
	}
	owner := "owner " + at("owner", "bina-solutions.co.il") + " owner 1 admins " + pw
	old := "# written by\n" + owner + "\nagent agent@office.local סוכן-הלשכה agent-AAAA admins " + hash + "\n"
	if err := os.WriteFile(path, []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}
	name, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), false)
	if err != nil || !wrote || name != "azaria" {
		t.Fatalf("ensureAgent: %q %v %v", name, wrote, err)
	}
	want := "# written by\n" + owner + "\n" +
		"azaria " + at("azaria", "exampler.digital-office.co.il") + " עזריה agent-AAAA admins " + hash + "\n"
	if got := usersText(t, path); got != want {
		t.Fatalf("the users file:\n%s\nwant:\n%s", got, want)
	}
	if _, wrote, _ := ensureAgent(path, filepath.Join(dir, "invites"), false); wrote {
		t.Fatal("a line that is already Azaria's was written again")
	}
	st, err := loadUsers(path)
	if err != nil {
		t.Fatal(err)
	}
	if a := st.byName["azaria"]; a == nil || !a.agent() || !a.admin() || a.UID != "agent-AAAA" {
		t.Fatalf("the rewritten line: %+v", a)
	}
}

// Azaria's address is written at("azaria", …) in this file, never whole: the public copy rewrites an address it reads in
// a file, and its forward-auth — whose image runs these tests as it builds — then looked for another (DGO-3520).
// An office on a machine with no domain says so: azaria@localhost, as the owner's own is owner@localhost.
func TestAzariaOnAMachineWithNoDomain(t *testing.T) {
	for _, d := range []string{"", "localhost", "office.local"} {
		withOfficeDomain(t, d)
		if got := agentEmail(); got != "azaria@localhost" {
			t.Fatalf("domain %q: %q", d, got)
		}
	}
	withOfficeDomain(t, "staging.digital-office.co.il")
	if got := agentEmail(); got != at("azaria", "staging.digital-office.co.il") {
		t.Fatalf("a server's office: %q", got)
	}
}

// A person the owner named azaria keeps the name and the line: the agent's old line keeps «agent», with Azaria's words.
func TestAPersonNamedAzariaKeepsTheName(t *testing.T) {
	withOfficeDomain(t, "x.digital-office.co.il")
	dir := t.TempDir()
	path := filepath.Join(dir, "users")
	person := "azaria person145@example.com עזריה 5 people PW"
	if err := os.WriteFile(path, []byte(person+"\nagent agent@office.local סוכן-הלשכה agent-1 admins !xx\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	name, _, err := ensureAgent(path, filepath.Join(dir, "invites"), false)
	if err != nil || name != "agent" {
		t.Fatalf("ensureAgent: %q %v", name, err)
	}
	got := usersText(t, path)
	if !strings.HasPrefix(got, person+"\n") || !strings.Contains(got, "\nagent "+at("azaria", "x.digital-office.co.il")+" עזריה agent-1 admins !xx\n") {
		t.Fatalf("the users file:\n%s", got)
	}
}

// An English office's agent is shown «Azaria», never a Hebrew word (msg 6296: Example shop' jobs screen said
// «Good afternoon, סוכן-הלשכה»): the old line is rewritten to it at start, and the enter link writes it so.
func TestAnEnglishOfficeShowsAzaria(t *testing.T) {
	withOfficeDomain(t, "x.digital-office.co.il")
	withLang(t, "en")
	dir := t.TempDir()
	path := filepath.Join(dir, "users")
	if err := os.WriteFile(path, []byte("agent agent@office.local סוכן-הלשכה agent-1 admins !xx\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), false); err != nil || !wrote {
		t.Fatalf("start: wrote=%v err=%v", wrote, err)
	}
	if got := usersText(t, path); got != "azaria "+at("azaria", "x.digital-office.co.il")+" Azaria agent-1 admins !xx\n" {
		t.Fatalf("the users file:\n%s", got)
	}
	fresh := filepath.Join(dir, "fresh")
	if err := os.WriteFile(fresh, []byte("owner owner@localhost owner 1 admins PW\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := ensureAgent(fresh, filepath.Join(dir, "invites"), true); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(usersText(t, fresh), "\nazaria "+at("azaria", "x.digital-office.co.il")+" Azaria agent-") {
		t.Fatalf("the enter link's line:\n%s", usersText(t, fresh))
	}
	withLang(t, "he") // the office's language changes back: the next start shows «עזריה» again
	if _, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), false); err != nil || !wrote ||
		usersText(t, path) != "azaria "+at("azaria", "x.digital-office.co.il")+" עזריה agent-1 admins !xx\n" {
		t.Fatalf("back in Hebrew: wrote=%v err=%v\n%s", wrote, err, usersText(t, path))
	}
}

// People named both azaria and agent: the enter link adds no second line by either name (loadUsers would refuse the
// duplicate, and the next start would stop).
func TestNoNameLeftForTheAgentAddsNoLine(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "users")
	pw, _ := hashPassword(testPassword)
	text := "azaria person145@example.com a 5 people " + pw + "\nagent person146@example.com b 6 people " + pw + "\n"
	if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), true); err == nil || wrote {
		t.Fatalf("a taken name: wrote=%v err=%v", wrote, err)
	}
	if usersText(t, path) != text {
		t.Fatal("the users file changed")
	}
}

// Start adds no line (a file before its owner is first-run's); the enter link does.
func TestOnlyTheEnterLinkAddsTheLine(t *testing.T) {
	withOfficeDomain(t, "x.digital-office.co.il")
	dir := t.TempDir()
	path := filepath.Join(dir, "users")
	if err := os.WriteFile(path, []byte("owner owner@localhost owner 1 admins PW\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), false); err != nil || wrote {
		t.Fatalf("start wrote a line: %v %v", wrote, err)
	}
	if _, wrote, err := ensureAgent(path, filepath.Join(dir, "invites"), true); err != nil || !wrote {
		t.Fatalf("the enter link: %v %v", wrote, err)
	}
	if !strings.Contains(usersText(t, path), "\nazaria "+at("azaria", "x.digital-office.co.il")+" עזריה agent-") {
		t.Fatalf("the users file:\n%s", usersText(t, path))
	}
}

// parts is the message's text, its card and its images by Content-ID with their types, read the way a mail client
// reads them.
func parts(t *testing.T, raw []byte) (hdr mail.Header, text, card string, imgs map[string][]byte, types map[string]string) {
	imgs, types = map[string][]byte{}, map[string]string{}
	t.Helper()
	msg, err := mail.ReadMessage(bytes.NewReader(raw))
	if err != nil {
		t.Fatal(err)
	}
	decode := func(p *multipart.Part) []byte {
		b, _ := io.ReadAll(p)
		if p.Header.Get("Content-Transfer-Encoding") != "base64" {
			return b
		}
		out, err := base64.StdEncoding.DecodeString(strings.NewReplacer("\r", "", "\n", "").Replace(string(b)))
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	mt, params, _ := mime.ParseMediaType(msg.Header.Get("Content-Type"))
	if mt != "multipart/alternative" {
		t.Fatalf("Content-Type %q", mt)
	}
	alt := multipart.NewReader(msg.Body, params["boundary"])
	for {
		p, err := alt.NextPart()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		pt, pp, _ := mime.ParseMediaType(p.Header.Get("Content-Type"))
		switch pt {
		case "text/plain":
			text = string(decode(p))
		case "multipart/related":
			rel := multipart.NewReader(p, pp["boundary"])
			for {
				q, err := rel.NextPart()
				if err == io.EOF {
					break
				}
				if err != nil {
					t.Fatal(err)
				}
				switch ct := q.Header.Get("Content-Type"); {
				case ct == "text/html; charset=utf-8":
					card = string(decode(q))
				case strings.HasPrefix(ct, "image/"):
					id := q.Header.Get("Content-Id")
					imgs[id], types[id] = decode(q), ct
				}
			}
		}
	}
	return msg.Header, text, card, imgs, types
}

func codeMail(code string) mailMsg {
	return mailMsg{Subject: say("קוד כניסה ללשכה: ") + code, Text: say("קוד הכניסה שלך ללשכה: ") + code,
		Card: mailCard{Title: say("קוד הכניסה שלך"), Lead: "lead", Code: code}}
}

func TestTheMailIsTheCardWithAzaria(t *testing.T) {
	raw := codeMail("482913").bytes(at("no-reply", "exampler.digital-office.co.il"), "person147@example.com", time.Now())
	hdr, text, card, imgs, types := parts(t, raw)
	if from, err := (&mime.WordDecoder{}).DecodeHeader(hdr.Get("From")); err != nil || !strings.HasPrefix(from, "עזריה · הלשכה הדיגיטלית <no-reply@") {
		t.Fatalf("From: %q %v", from, err)
	}
	if !strings.Contains(text, "482913") {
		t.Fatalf("the text part: %q", text)
	}
	// the card's two images (msg 6191's shape): the office's mark in the brand's chip, and Azaria waving in the square
	for id, want := range map[string]struct{ typ, magic string }{"<azaria-hello>": {"image/gif", "GIF89a"},
		"<dgo-mark>": {"image/png", "\x89PNG"}} {
		cid := `src="cid:` + strings.Trim(id, "<>") + `"`
		if !bytes.HasPrefix(imgs[id], []byte(want.magic)) || !strings.Contains(card, cid) || types[id] != want.typ {
			t.Fatalf("the image %s: %d bytes (%s), in the card %v", id, len(imgs[id]), types[id], strings.Contains(card, cid))
		}
	}
	// the square is 160 px, so Azaria is drawn at 320 (logo.py's light «hello», mail.go's comment)
	if g := imgs["<azaria-hello>"]; len(imgs) != 2 || len(g) < 10 || binary.LittleEndian.Uint16(g[6:8]) != 320 ||
		!strings.Contains(card, `width="160"`) {
		t.Fatalf("the card carries %d images; Azaria's is not the 320 px light wave", len(imgs))
	}
	// the direction stands on the outer table too: Gmail drops the html element's
	for _, want := range []string{"482913", palette()["bg"], palette()["ink"], palette()["line"], "הלשכה הדיגיטלית",
		`<html lang="he" dir="rtl">`, `<table lang="he" dir="rtl"`} {
		if want == "" || !strings.Contains(card, want) {
			t.Fatalf("the card lacks %q", want)
		}
	}
	// a code mail has no button, and nothing of the template's own machinery reaches the reader
	for _, not := range []string{"{{", "<!--", "<a "} {
		if strings.Contains(card, not) {
			t.Fatalf("the card holds %q", not)
		}
	}
}

func TestAnInvitationCardHasItsButtonAndEscapesWhatItIsGiven(t *testing.T) {
	c := mailCard{Title: "שלום <b>דוגמה</b>", Lead: "lead", Link: "https://signin.x.co/invite?code=A&b=1", Button: say("בחירת סיסמה וכניסה")}
	card := c.html("s")
	if strings.Contains(card, "<b>דוגמה</b>") || !strings.Contains(card, "&lt;b&gt;דוגמה&lt;/b&gt;") {
		t.Fatal("a value reached the card unescaped")
	}
	if !strings.Contains(card, `href="https://signin.x.co/invite?code=A&amp;b=1"`) || strings.Contains(card, "font-size:36px") ||
		!strings.Contains(card, "background:"+palette()["mark-tile"]) {
		t.Fatal("an invitation's card: its button, and no code block")
	}
}

func TestTheMailSpeaksTheOfficesLanguage(t *testing.T) {
	withLang(t, "en")
	for _, m := range []mailMsg{codeMail("482913"), {Subject: "s", Card: mailCard{Title: say("שלום ") + "Examplen",
		Lead: say("הוזמנת ללשכה הדיגיטלית מאת ") + "owner" + say(". בכפתור שלמטה בוחרים סיסמה ונכנסים. הקישור תקף שבעה ימים, לכניסה אחת."),
		Link: "https://x.co/invite", Button: say("בחירת סיסמה וכניסה")}}} {
		card := m.Card.html(m.Subject)
		if left := hebrew.FindAllString(card, -1); len(left) > 0 || !strings.Contains(card, `lang="en" dir="ltr"`) ||
			strings.Contains(card, `dir="rtl"`) {
			t.Fatalf("an English office's card still says %q, or runs right to left", left)
		}
	}
	if sender() != "Azaria · Digital Office" {
		t.Fatalf("the sender: %q", sender())
	}
}

// The members' page mails the invitation when the office can send, and says so only then.
func TestAnInvitationFromThePageIsMailed(t *testing.T) {
	s, _ := accountOffice(t, "")
	caught := &caughtMail{}
	s.codes = newMailCodes(filepath.Join(t.TempDir(), "codes"), "mailserver:25", at("no-reply", "exampler.digital-office.co.il"))
	s.codes.send = caught.send
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"invite"}, "user": {"examplen"}, "email": {at("examplen", "gmail.com")}, "display": {"דוגמה"}})
	to, body := caught.last()
	if w.Code != http.StatusOK || to != at("examplen", "gmail.com") || !strings.Contains(w.Body.String(), "ההזמנה יצאה במייל אל") {
		t.Fatalf("the invitation: %d, mailed to %q", w.Code, to)
	}
	if !strings.Contains(body, "/invite?code=") || !strings.Contains(body, "שלום דוגמה") || !strings.Contains(body, "מאת הבעלים") {
		t.Fatalf("the invitation's text: %q", body)
	}
	// the plain text has no button: it sends the reader to the link under it (the second reader)
	if !strings.Contains(body, "בקישור שלמטה") || strings.Contains(body, "בכפתור") {
		t.Fatalf("the invitation's plain text speaks of a button it does not have: %q", body)
	}
	// an address no mail can reach: the link only, and no «sent»
	w = post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"invite"}, "user": {"yossi"}, "email": {"yossi@localhost"}})
	if w.Code != http.StatusOK || strings.Contains(w.Body.String(), "ההזמנה יצאה במייל") || len(caught.to) != 1 {
		t.Fatalf("an unmailable address: %d, %d mails", w.Code, len(caught.to))
	}
}
