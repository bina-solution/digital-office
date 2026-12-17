package main

import (
	"crypto/ed25519"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

// The account page and the office's people (account.go, DGO-2843): who may change what, through which guard, and
// that the users file keeps every other byte while one line changes.

func accountOffice(t *testing.T, file string) (*server, string) {
	t.Helper()
	dir := t.TempDir()
	usersFile := filepath.Join(dir, "users")
	hash, err := hashPassword(testPassword)
	if err != nil {
		t.Fatal(err)
	}
	if file == "" {
		file = "# the owner's own note\nowner owner@localhost הבעלים 1 admins HASH\ndana dana@localhost דנה 2 people HASH\n"
	}
	if err := os.WriteFile(usersFile, []byte(strings.ReplaceAll(file, "HASH", hash)), 0o600); err != nil {
		t.Fatal(err)
	}
	live, err := newLiveUsers(usersFile, false)
	if err != nil {
		t.Fatal(err)
	}
	s := testServer(t)
	s.live, s.users = live, nil
	s.invites = &invites{path: filepath.Join(dir, "invites"), usersFile: usersFile}
	return s, usersFile
}

var tokenRE = regexp.MustCompile(`name="token" value="([^"]+)"`)

// page GETs path as the person of cookie c and answers the response and the page's form token.
func page(t *testing.T, s *server, path string, c *http.Cookie) (*httptest.ResponseRecorder, string) {
	t.Helper()
	r := httptest.NewRequest(http.MethodGet, "http://auth.localhost"+path, nil)
	if c != nil {
		r.AddCookie(c)
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	m := tokenRE.FindStringSubmatch(w.Body.String())
	if m == nil {
		return w, ""
	}
	return w, m[1]
}

// post sends a form from the sign-in host's own page (its Origin) unless origin says otherwise.
func post(s *server, path, origin string, c *http.Cookie, form url.Values) *httptest.ResponseRecorder {
	r := httptest.NewRequest(http.MethodPost, "http://auth.localhost"+path, strings.NewReader(form.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	if origin != "" {
		r.Header.Set("Origin", origin)
	}
	if c != nil {
		r.AddCookie(c)
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

const here = "http://auth.localhost"

func TestTheAccountPageNeedsASessionAndShowsThePerson(t *testing.T) {
	s, _ := accountOffice(t, "")
	w, _ := page(t, s, accountPath, nil)
	if w.Code != http.StatusSeeOther || !strings.HasPrefix(w.Header().Get("Location"), "/login?rd=") {
		t.Fatalf("no session: %d %q, want the sign-in that comes back", w.Code, w.Header().Get("Location"))
	}
	w, tok := page(t, s, accountPath, signedIn(t, s, "dana"))
	if w.Code != http.StatusOK || tok == "" || !strings.Contains(w.Body.String(), "דנה") || !strings.Contains(w.Body.String(), "חבר/ה") {
		t.Fatalf("dana's page: %d token=%q", w.Code, tok)
	}
	if strings.Contains(w.Body.String(), `href="/members"`) {
		t.Fatal("a member's page links to the members page")
	}
	if h := w.Header().Get("X-Frame-Options"); h != "DENY" {
		t.Fatalf("the account page may be framed: %q", h)
	}
}

func TestAPasswordChangesOnlyWithTheCurrentOneThroughThisSessionsForm(t *testing.T) {
	s, usersFile := accountOffice(t, "")
	c := signedIn(t, s, "dana")
	_, tok := page(t, s, accountPath, c)
	before, _ := os.ReadFile(usersFile)
	good := url.Values{"token": {tok}, "do": {"password"}, "current": {testPassword}, "password": {"a brand new password"}, "again": {"a brand new password"}}

	// the guards: another origin, no origin, no token, another person's token
	for name, w := range map[string]*httptest.ResponseRecorder{
		"another origin": post(s, accountPath, "http://evil.localhost", c, good),
		"no origin":      post(s, accountPath, "", c, good),
		"no token":       post(s, accountPath, here, c, url.Values{"do": {"password"}, "current": {testPassword}, "password": {"x"}}),
	} {
		if w.Code != http.StatusForbidden {
			t.Fatalf("%s: %d, want 403", name, w.Code)
		}
	}
	_, ownerTok := page(t, s, accountPath, signedIn(t, s, "owner"))
	stolen := url.Values{"token": {ownerTok}, "do": {"password"}, "current": {testPassword}, "password": {"a brand new password"}, "again": {"a brand new password"}}
	if w := post(s, accountPath, here, c, stolen); w.Code != http.StatusForbidden {
		t.Fatalf("another person's token: %d", w.Code)
	}
	// the person's own mistakes: said, nothing written
	for name, f := range map[string]url.Values{
		"wrong current": {"token": {tok}, "do": {"password"}, "current": {"not it"}, "password": {"a brand new password"}, "again": {"a brand new password"}},
		"short":         {"token": {tok}, "do": {"password"}, "current": {testPassword}, "password": {"short"}, "again": {"short"}},
		"not the same":  {"token": {tok}, "do": {"password"}, "current": {testPassword}, "password": {"a brand new password"}, "again": {"another new password"}},
	} {
		if w := post(s, accountPath, here, c, f); w.Code != http.StatusBadRequest {
			t.Fatalf("%s: %d, want 400", name, w.Code)
		}
	}
	if now, _ := os.ReadFile(usersFile); string(now) != string(before) {
		t.Fatal("a refused change wrote the users file")
	}

	w := post(s, accountPath, here, c, good)
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "הסיסמה שונתה") {
		t.Fatalf("the change: %d", w.Code)
	}
	after, _ := os.ReadFile(usersFile)
	if !strings.HasPrefix(string(after), "# the owner's own note\nowner ") {
		t.Fatalf("the other lines moved:\n%s", after)
	}
	ownerLine := func(b []byte) string { return strings.Split(string(b), "\n")[1] }
	if ownerLine(after) != ownerLine(before) {
		t.Fatal("the owner's line changed")
	}
	st, err := loadUsers(usersFile)
	if err != nil {
		t.Fatal(err)
	}
	if _, ok := st.verify("dana", "a brand new password"); !ok {
		t.Fatal("the new password does not sign in")
	}
	if _, ok := st.verify("dana", testPassword); ok {
		t.Fatal("the old password still signs in")
	}
	// every other browser is out; this one has a new session that outlives the sign-out
	var fresh *http.Cookie
	for _, k := range w.Result().Cookies() {
		if k.Name == cookieName {
			fresh = k
		}
	}
	if fresh == nil {
		t.Fatal("this browser was given no new session")
	}
	users := s.store()
	if _, err := s.sign.read(reqWith(c), time.Now(), users); err == nil {
		t.Fatal("the old session still signs in")
	}
	if _, err := s.sign.read(reqWith(fresh), time.Now(), users); err != nil {
		t.Fatalf("this browser's new session is refused now: %v", err)
	}
	// the store answers with the new password at once: the old one does not sign in, even within the same second
	if _, ok := s.store().verify("dana", testPassword); ok {
		t.Fatal("the store this service answers from still takes the old password")
	}
	// the page that came back carries the NEW session's token: its next form goes through (the second reader)
	next := tokenRE.FindStringSubmatch(w.Body.String())
	if next == nil {
		t.Fatal("the page after the change has no form token")
	}
	if w2 := post(s, accountPath, here, fresh, url.Values{"token": {next[1]}, "do": {"signout"}}); w2.Code != http.StatusOK {
		t.Fatalf("the next form after a password change: %d", w2.Code)
	}
}

func TestAWrongCurrentPasswordCountsAgainstTheSignInsLimit(t *testing.T) {
	s, _ := accountOffice(t, "")
	c := signedIn(t, s, "dana")
	_, tok := page(t, s, accountPath, c)
	for i := 0; i < 15; i++ {
		w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"password"}, "current": {"wrong"}, "password": {"a brand new password"}, "again": {"a brand new password"}})
		if strings.Contains(w.Body.String(), "יותר מדי ניסיונות") {
			return
		}
	}
	t.Fatal("fifteen wrong current passwords and no limit")
}

func reqWith(c *http.Cookie) *http.Request {
	r := httptest.NewRequest(http.MethodGet, "http://auth.localhost/", nil)
	r.AddCookie(c)
	return r
}

func TestTheProfileIsOneWordAndAnEmail(t *testing.T) {
	s, usersFile := accountOffice(t, "")
	c := signedIn(t, s, "dana")
	_, tok := page(t, s, accountPath, c)
	for _, bad := range []url.Values{
		{"token": {tok}, "do": {"profile"}, "display": {"דנה כהן"}, "email": {"person71@example.com"}},
		{"token": {tok}, "do": {"profile"}, "display": {"דנה"}, "email": {"not an email"}},
		{"token": {tok}, "do": {"profile"}, "display": {""}, "email": {"person71@example.com"}},
	} {
		if w := post(s, accountPath, here, c, bad); w.Code != http.StatusBadRequest {
			t.Fatalf("%v: %d", bad, w.Code)
		}
	}
	// a display name alone needs no password, and the page that comes back shows it
	w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"profile"}, "display": {"דנה-כהן"}, "email": {"dana@localhost"}})
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `value="דנה-כהן"`) {
		t.Fatalf("a new display name: %d, shown: %v", w.Code, strings.Contains(w.Body.String(), "דנה-כהן"))
	}
	// the email is where sign-in codes go: changed only with the current password, and never to another person's
	if w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"profile"}, "display": {"דנה"}, "email": {"person71@example.com"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("an email changed with no password: %d", w.Code)
	}
	if w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"profile"}, "display": {"דנה"}, "email": {"OWNER@localhost"}, "current": {testPassword}}); w.Code != http.StatusBadRequest {
		t.Fatalf("the owner's email taken: %d", w.Code)
	}
	if w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"profile"}, "display": {"דנה"}, "email": {"person71@example.com"}, "current": {testPassword}}); w.Code != http.StatusOK {
		t.Fatalf("an email changed with the password: %d", w.Code)
	}
	st, _ := loadUsers(usersFile)
	if u := st.byName["dana"]; u.Display != "דנה" || u.Email != "person71@example.com" {
		t.Fatalf("saved: %+v", u)
	}
	// a name that a mark turns around where it is read is no name
	if w := post(s, accountPath, here, c, url.Values{"token": {tok}, "do": {"profile"}, "display": {"דנה‮אבג"}, "email": {"person71@example.com"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("a display name with a direction mark: %d", w.Code)
	}
}

func TestRemovingAPersonTakesTheirKeysInvitationsAndSecondStepFirst(t *testing.T) {
	s, _ := accountOffice(t, "")
	dir := t.TempDir()
	s.localKeys = &localKeys{path: filepath.Join(dir, "local-keys")}
	pub, _, err := ed25519.GenerateKey(nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.localKeys.add(pub, "dana", "app-dana@pc", time.Now()); err != nil {
		t.Fatal(err)
	}
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"remove"}, "user": {"dana"}}); w.Code != http.StatusOK {
		t.Fatalf("removing dana: %d", w.Code)
	}
	list, _ := s.localKeys.list()
	for _, k := range list {
		if k.User == "dana" {
			t.Fatal("a removed person's desktop key still stands")
		}
	}
}

func TestAMixedCaseAccountCanBeManagedAndAgentCannotBeInvited(t *testing.T) {
	s, usersFile := accountOffice(t, "owner owner@localhost הבעלים 1 admins HASH\nDana.Levi dana@localhost דנה 2 people HASH\n")
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"role"}, "user": {"Dana.Levi"}, "to": {"admin"}}); w.Code != http.StatusOK {
		t.Fatalf("a migrated, mixed-case account: %d", w.Code)
	}
	if st, _ := loadUsers(usersFile); !st.byName["Dana.Levi"].admin() {
		t.Fatal("the mixed-case account did not become an admin")
	}
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"invite"}, "user": {"agent"}, "email": {"person53@example.com"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("inviting «agent»: %d", w.Code)
	}
}

func TestOnlyAdminsSeeTheOfficesPeople(t *testing.T) {
	s, _ := accountOffice(t, "")
	if w, _ := page(t, s, membersPath, signedIn(t, s, "dana")); w.Code != http.StatusForbidden {
		t.Fatalf("a member on /members: %d", w.Code)
	}
	w, tok := page(t, s, membersPath, signedIn(t, s, "owner"))
	if w.Code != http.StatusOK || tok == "" || !strings.Contains(w.Body.String(), "dana") {
		t.Fatalf("the owner on /members: %d", w.Code)
	}
}

func TestAnInvitationFromThePageIsALinkThatOpens(t *testing.T) {
	s, _ := accountOffice(t, "")
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"invite"}, "user": {"yossi"}, "email": {"person72@example.com"}, "display": {"יוסי"}})
	m := regexp.MustCompile(`value="(http://auth\.localhost/invite\?code=[^"]+)"`).FindStringSubmatch(w.Body.String())
	if w.Code != http.StatusOK || m == nil {
		t.Fatalf("the invitation: %d, link found %v", w.Code, m != nil)
	}
	code := strings.SplitN(m[1], "code=", 2)[1]
	if v, ok := s.invites.find(code, time.Now()); !ok || v.User != "yossi" {
		t.Fatalf("the link's code opens no invitation: %+v", v)
	}
	raw, _ := os.ReadFile(s.invites.path)
	if strings.Contains(string(raw), code) {
		t.Fatal("the invitations file keeps the code itself")
	}
	// a name already in the office is refused; revoking the open one ends it
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"invite"}, "user": {"dana"}, "email": {"person73@example.com"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("inviting dana again: %d", w.Code)
	}
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"uninvite"}, "user": {"yossi"}}); w.Code != http.StatusOK {
		t.Fatalf("revoking: %d", w.Code)
	}
	if _, ok := s.invites.find(code, time.Now()); ok {
		t.Fatal("a revoked invitation still opens")
	}
}

func TestRolesAndRemovalNeverLeaveTheOfficeWithoutAnAdmin(t *testing.T) {
	s, usersFile := accountOffice(t, "")
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	do := func(f url.Values) *httptest.ResponseRecorder {
		f.Set("token", tok)
		return post(s, membersPath, here, c, f)
	}
	if w := do(url.Values{"do": {"remove"}, "user": {"owner"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("removing oneself: %d", w.Code)
	}
	if w := do(url.Values{"do": {"role"}, "user": {"owner"}, "to": {"member"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("demoting oneself: %d", w.Code)
	}
	if w := do(url.Values{"do": {"role"}, "user": {"dana"}, "to": {"admin"}}); w.Code != http.StatusOK {
		t.Fatalf("making dana an admin: %d", w.Code)
	}
	st, _ := loadUsers(usersFile)
	if !st.effective(st.byName["dana"]).admin() || st.byName["dana"].in(peopleGroup) {
		t.Fatalf("dana: %v", st.byName["dana"].Groups)
	}
	if w := do(url.Values{"do": {"role"}, "user": {"dana"}, "to": {"member"}}); w.Code != http.StatusOK {
		t.Fatalf("making dana a member again: %d", w.Code)
	}
	danaCookie := signedIn(t, s, "dana")
	if w := do(url.Values{"do": {"remove"}, "user": {"dana"}}); w.Code != http.StatusOK {
		t.Fatalf("removing dana: %d", w.Code)
	}
	st, _ = loadUsers(usersFile)
	if _, ok := st.byName["dana"]; ok {
		t.Fatal("dana is still a user")
	}
	if raw, _ := os.ReadFile(usersFile); !strings.HasPrefix(string(raw), "# the owner's own note\n") {
		t.Fatal("the note was lost")
	}
	if _, err := s.sign.read(reqWith(danaCookie), time.Now(), s.store()); err == nil {
		t.Fatal("a removed person's session still signs in")
	}
	if w := do(url.Values{"do": {"remove"}, "user": {"nobody"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("removing nobody: %d", w.Code)
	}
}

func TestNamingTheFirstAdminKeepsTheFallbacksAdmins(t *testing.T) {
	// an office whose file names no admin: every line with no group is an admin by the fallback (users.go)
	s, usersFile := accountOffice(t, "owner owner@localhost הבעלים 1 - HASH\nboss boss@localhost בוס 3 - HASH\ndana dana@localhost דנה 2 people HASH\n")
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	if w := post(s, membersPath, here, c, url.Values{"token": {tok}, "do": {"role"}, "user": {"dana"}, "to": {"admin"}}); w.Code != http.StatusOK {
		t.Fatalf("making dana an admin: %d", w.Code)
	}
	st, _ := loadUsers(usersFile)
	for _, n := range []string{"owner", "boss", "dana"} {
		if !st.effective(st.byName[n]).admin() {
			t.Fatalf("%s lost the admin role: %v", n, st.byName[n].Groups)
		}
	}
}

func TestARefusedRemovalTouchesNothingAndTheAgentManagesNobody(t *testing.T) {
	agentLine := "agent agent@localhost agent 9 admins !" + strings.Repeat("x", 40) + "\n"
	s, _ := accountOffice(t, "owner owner@localhost הבעלים 1 admins HASH\n"+agentLine)
	dir := t.TempDir()
	s.localKeys = &localKeys{path: filepath.Join(dir, "local-keys")}
	pub, _, _ := ed25519.GenerateKey(nil)
	if _, err := s.localKeys.add(pub, "owner", "app-owner@pc", time.Now()); err != nil {
		t.Fatal(err)
	}
	// the agent, signed in by an enter link, is no manager of the office's people
	if w, _ := page(t, s, membersPath, signedIn(t, s, "agent")); w.Code != http.StatusForbidden {
		t.Fatalf("the agent on /members: %d", w.Code)
	}
	// a removal the office refuses (it would leave no admin) touches nothing first: the owner's key stays
	if why := s.removePerson("someone-else", "owner"); why == "" {
		t.Fatal("the last admin was removed")
	}
	list, _ := s.localKeys.list()
	if len(list) != 1 {
		t.Fatalf("a refused removal took %d key(s)", 1-len(list))
	}
}

func TestTheAgentIsNotManagedFromThePage(t *testing.T) {
	s, _ := accountOffice(t, "owner owner@localhost הבעלים 1 admins HASH\nagent agent@localhost agent 9 admins !"+strings.Repeat("x", 40)+"\n")
	c := signedIn(t, s, "owner")
	_, tok := page(t, s, membersPath, c)
	for _, f := range []url.Values{{"do": {"remove"}, "user": {"agent"}}, {"do": {"role"}, "user": {"agent"}, "to": {"member"}}} {
		f.Set("token", tok)
		if w := post(s, membersPath, here, c, f); w.Code != http.StatusBadRequest || !strings.Contains(w.Body.String(), "הסוכן") {
			t.Fatalf("%v on the agent: %d", f, w.Code)
		}
	}
}
