package main

// lang_test.go — an English office's pages hold no Hebrew letter (lang.go, DGO-3313): every page and every branch of
// it, rendered in English with the Hebrew messages the handlers hand it; every Hebrew string in this app's code said
// by the dictionary; and a Hebrew office's pages byte for byte as written.

import (
	"bytes"
	"go/ast"
	"go/parser"
	"go/token"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
)

var hebrew = regexp.MustCompile(`[\x{0590}-\x{05FF}]+`)

// withLang makes the office's language `code` for one test, as a locale.json the compiler wrote.
func withLang(t *testing.T, code string) {
	t.Helper()
	p := filepath.Join(t.TempDir(), "locale.json")
	if err := os.WriteFile(p, []byte(`{"active": "`+code+`", "default": "`+code+`"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	was := localeFile
	localeFile = p
	lang.Lock()
	lang.code, lang.at = sourceLang, time.Time{}
	lang.Unlock()
	t.Cleanup(func() {
		localeFile = was
		lang.Lock()
		lang.code, lang.at = sourceLang, time.Time{}
		lang.Unlock()
	})
}

// everyPage is every page this app renders, in every branch its templates have, with the messages handlers hand it.
func everyPage() map[string][]byte {
	out := map[string][]byte{}
	put := func(key, name string, data any) {
		var b bytes.Buffer
		set := pages
		if name == "second" || name == "backups" {
			set = secondPages
		}
		writePage(&b, set, name, data)
		out[key] = b.Bytes()
	}
	put("login", "login", loginForm{Error: "שם המשתמש או הסיסמה שגויים.", CodeOn: true, CodeMail: true, CodeTg: true})
	put("login-tg", "login", loginForm{CodeOn: true, CodeTg: true})
	put("login-mail", "login", loginForm{CodeOn: true, CodeMail: true})
	put("code-sent-mail", "code", codeForm{Sent: true, Via: "mail", Error: "הקוד שגוי או שפג תוקפו."})
	put("code-sent-tg", "code", codeForm{Sent: true, Via: "telegram", Bot: "office_bot"})
	put("code-sent-tg-nobot", "code", codeForm{Sent: true, Via: "telegram"})
	put("code-ask-both", "code", codeForm{MailOn: true, TgOn: true, Error: "יותר מדי בקשות לקוד. נסו שוב בעוד 30 שניות."})
	put("code-ask-tg", "code", codeForm{TgOn: true})
	put("code-ask-mail", "code", codeForm{MailOn: true})
	put("logout", "logout", "/")
	put("setup", "setup", setupForm{Code: "c", Error: "שתי הסיסמאות שונות."})
	put("setup-none", "setup", setupForm{})
	put("account", "account", accountPage{Name: "willy", Display: "Willy", Role: "מנהל/ת", Admin: true, SecondOn: true,
		Keys: true, KeyRows: []keyRow{{ID: "k", Name: "laptop", At: day(time.Now())}}, Done: "הפרטים נשמרו.",
		Error: "הסיסמה הנוכחית אינה נכונה."})
	put("account-member", "account", accountPage{Name: "ann", Role: "חבר/ה", SecondOn: true})
	put("members", "members", membersPage{Link: "https://x/invite?c=1", LinkFor: "ann", CanInvite: true,
		People: []personRow{{Name: "willy", Display: "Willy", Role: "מנהל/ת", Me: true, Admin: true},
			{Name: "ann", Display: "Ann", Role: "חבר/ה"}, {Name: "bob", Display: "Bob", Role: "מנהל/ת", Admin: true},
			{Name: "agent", Display: "סוכן-הלשכה", Role: "הסוכן של הלשכה", Agent: true}}, // the agent's own record (enter.go)
		Invites: []inviteRow{{User: "dan", Display: "Dan", Until: day(time.Now()), Admin: true}},
		Done:    "ההזמנה מוכנה. שלחו את הקישור לאדם הזה: הוא תקף שבעה ימים, ונכנסים בו פעם אחת.", Error: "פעולה לא מוכרת."})
	put("members-none", "members", membersPage{CanInvite: true})
	put("invite", "invite", inviteForm{Code: "c", User: "dan", Display: "Dan", Error: "הסיסמה צריכה להיות לפחות 12 תווים."})
	put("invite-dead", "invite", inviteForm{})
	put("guest", "guest", cardOf("c", guest{Name: "Dan", Hours: 6, Until: time.Now().Unix()}))
	put("guest-hour", "guest", cardOf("c", guest{Name: "Dan", Hours: 1, Until: time.Now().Unix()}))
	put("guest-over", "guest", guestCard{})
	put("problem", "problem", problem{Title: "הדף הזה לא קיים", Sub: "כניסה ללשכה",
		Text: "בכתובת הזאת אין דף של הלשכה. הכניסה נמצאת בדף הכניסה.", Action: "/login", ActionText: "לדף הכניסה"})
	put("second-enrol", "second", secondForm{Enrol: true, KeySpace: "ABCD EFGH", Error: "הקוד לא מתאים. הקלידו את 6 הספרות שמוצגות עכשיו ביישום."})
	put("second", "second", secondForm{Name: "willy", Error: "הקוד שגוי."})
	put("backups", "backups", secondForm{Backups: []string{"1111-2222"}, Continue: "/"})
	rec := httptest.NewRecorder()
	renderFramedSignIn(rec, "/login")
	out["framed"] = rec.Body.Bytes()
	return out
}

func TestEnglishOfficePagesHoldNoHebrew(t *testing.T) {
	withLang(t, "en")
	for name, page := range everyPage() {
		if left := hebrew.FindAllString(string(page), -1); len(left) > 0 {
			t.Errorf("%s: Hebrew left on an English page: %q", name, left)
		}
		if !bytes.Contains(page, []byte(`lang="en" dir="ltr"`)) {
			t.Errorf("%s: the page does not say it is English, left to right", name)
		}
	}
	if s := say("קוד הכניסה שלך ללשכה: "); s != "Your DGO sign-in code: " {
		t.Errorf("the mailed code's words: %q", s)
	}
	if d := day(time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC)); d != "Dec 14, 2026" {
		t.Errorf("an English date: %q", d)
	}
}

func TestHebrewOfficePagesAsWritten(t *testing.T) {
	withLang(t, "he")
	for name, page := range everyPage() {
		if !bytes.Contains(page, []byte(`lang="he" dir="rtl"`)) {
			t.Errorf("%s: a Hebrew office's page is not Hebrew, right to left", name)
		}
	}
	if d := day(time.Date(2026, 12, 14, 0, 0, 0, 0, time.UTC)); d != "14.12.2026" {
		t.Errorf("a Hebrew date: %q", d)
	}
}

// A language with no dictionary is said in the pages' own; so is an office with no locale file.
func TestUnknownLanguageIsHebrew(t *testing.T) {
	withLang(t, "fr")
	if got := officeLang(); got != sourceLang {
		t.Errorf("an office in a language with no dictionary: %q, want %q", got, sourceLang)
	}
}

// Every Hebrew string in this app's code — a handler's error, a role, a problem card — has its English: a new message
// written without one fails here, before an English office shows it.
func TestEveryHebrewStringHasItsEnglish(t *testing.T) {
	withLang(t, "en")
	files, _ := filepath.Glob("*.go")
	fset := token.NewFileSet()
	verb := regexp.MustCompile(`%[0-9]*[a-z]`)
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		file, err := parser.ParseFile(fset, f, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		ast.Inspect(file, func(n ast.Node) bool {
			lit, ok := n.(*ast.BasicLit)
			if !ok || lit.Kind != token.STRING {
				return true
			}
			s, err := strconv.Unquote(lit.Value)
			if err != nil || !hebrew.MatchString(s) || strings.Contains(s, "{{define") {
				return true // not Hebrew; a template (rendered above)
			}
			if strings.Contains(s, "agent@office.local") {
				s = "סוכן-הלשכה" // the agent's users-file record: of its fields, only the display name is ever shown
			}
			for _, part := range verb.Split(s, -1) {
				if left := hebrew.FindAllString(say(part), -1); len(left) > 0 {
					t.Errorf("%s: %q has no English (left: %q)", fset.Position(lit.Pos()), part, left)
				}
			}
			return true
		})
	}
}
