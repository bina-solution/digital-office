package main

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Invitations (invite.go, DGO-1751): the owner brings a person in; the person chooses their own password.

// inviteOffice is an office with its owner, a live users file on disk, and the invitations beside it.
func inviteOffice(t *testing.T) (*server, *invites, string) {
	t.Helper()
	dir := t.TempDir()
	usersFile := filepath.Join(dir, "users")
	hash, err := hashPassword(testPassword)
	if err != nil {
		t.Fatal(err)
	}
	owner := "# the owner's own note\nowner owner@localhost הבעלים 1 admins " + hash + "\n"
	if err := os.WriteFile(usersFile, []byte(owner), 0o600); err != nil {
		t.Fatal(err)
	}
	live, err := newLiveUsers(usersFile, false)
	if err != nil {
		t.Fatal(err)
	}
	iv := &invites{path: filepath.Join(dir, "invites"), usersFile: usersFile}
	s := testServer(t)
	s.live, s.users, s.invites = live, nil, iv
	return s, iv, usersFile
}

func mint(t *testing.T, iv *invites, line string, now time.Time) (string, int) {
	t.Helper()
	var out bytes.Buffer
	rc := mintInvite(iv, strings.NewReader(line+"\n"), &out, now, false)
	return strings.TrimSpace(out.String()), rc
}

// acceptInvite presses the invitation's form with a good password and answers the response's code.
func acceptInvite(t *testing.T, s *server, code, pw string) int {
	t.Helper()
	v := url.Values{"code": {code}, "password": {pw}, "again": {pw}}
	r := httptest.NewRequest("POST", "/invite", strings.NewReader(v.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w.Code
}

// An invitation minted with -invite-admin makes the person an admin (msg 1980, DGO-2632). On an office whose file
// names no admin — vps1's: the owner's line is `-` and the agent's own line does not count — the owner is an admin
// only by users.go's fallback, which the first `admins` line ends: the same write names him, and nobody loses it.
func TestAnAdminInvitationKeepsTheOwnerAnAdminWhereHeWasOneByTheFallback(t *testing.T) {
	s, iv, usersFile := inviteOffice(t)
	hash, _ := hashPassword(testPassword)
	fallback := "# the owner's own note\nowner owner@localhost הבעלים 1 - " + hash + "\n" +
		"agent agent@localhost agent 2 admins !" + strings.Repeat("x", 40) + "\n" +
		"svc svc@localhost svc 3 - !" + strings.Repeat("y", 40) + "\n"
	if err := os.WriteFile(usersFile, []byte(fallback), 0o600); err != nil {
		t.Fatal(err)
	}
	before, _ := loadUsers(usersFile)
	if before.namesAdmin() || !before.effective(before.byName["owner"]).admin() {
		t.Fatal("the fixture must be an office whose owner is an admin only by the fallback")
	}
	var out bytes.Buffer
	if rc := mintInvite(iv, strings.NewReader("examplen examplen@example.com דוגמה\n"), &out, time.Now(), true); rc != 0 {
		t.Fatalf("-invite -invite-admin = %d", rc)
	}
	const pw = "a passphrase long enough"
	if code := acceptInvite(t, s, strings.TrimSpace(out.String()), pw); code != http.StatusSeeOther {
		t.Fatalf("accepting the admin invitation = %d, want 303", code)
	}
	st, err := loadUsers(usersFile)
	if err != nil {
		t.Fatalf("the users file does not load: %v", err)
	}
	if !st.effective(st.byName["examplen"]).admin() || strings.Join(st.byName["examplen"].Groups, ",") != adminGroup {
		t.Fatalf("the invited person: %+v, want the group admins", st.byName["examplen"])
	}
	if !st.effective(st.byName["owner"]).admin() || strings.Join(st.byName["owner"].Groups, ",") != adminGroup {
		t.Fatal("the owner stopped being an admin: the fallback ended and his line was not named")
	}
	if _, ok := st.verify("owner", testPassword); !ok {
		t.Fatal("the owner can no longer sign in")
	}
	if g := strings.Join(st.byName["svc"].Groups, ","); g != adminGroup {
		t.Fatalf("a group-less line is named by /members' own rule (account.go: named), got %q", g)
	}
	raw, _ := os.ReadFile(usersFile)
	want := "# the owner's own note\nowner owner@localhost הבעלים 1 admins " + hash + "\n" +
		"agent agent@localhost agent 2 admins !" + strings.Repeat("x", 40) + "\n"
	if !strings.HasPrefix(string(raw), want) {
		t.Fatalf("only the owner's group may change, every other byte stays:\n%s", raw)
	}
}

// The person's group is the invitation's, read under the lock: a member's invitation pressed with a line that says
// `admins` still makes a member (the second reader of DGO-2632). An admin invitation on a users file that does not
// load is refused and stays unspent; `-invites` tells an admin's invitation from a member's.
func TestTheGroupIsTheInvitationsAndAnAdminInvitationNeedsAFileThatLoads(t *testing.T) {
	_, iv, usersFile := inviteOffice(t)
	now := time.Now()
	code, rc := mint(t, iv, "galit galit@example.com רות", now)
	if rc != 0 {
		t.Fatalf("-invite = %d", rc)
	}
	hash, _ := hashPassword("a passphrase long enough")
	if _, err := iv.accept(code, "galit galit@example.com רות 9 admins "+hash, now); err != nil {
		t.Fatalf("accept: %v", err)
	}
	st, _ := loadUsers(usersFile)
	if g := strings.Join(st.byName["galit"].Groups, ","); g != peopleGroup {
		t.Fatalf("a member's invitation made %q, want people", g)
	}

	var out bytes.Buffer
	if rc := mintInvite(iv, strings.NewReader("examplen examplen@example.com דוגמה\n"), &out, now, true); rc != 0 {
		t.Fatalf("-invite -invite-admin = %d", rc)
	}
	var list bytes.Buffer
	if listInvites(iv, &list, now); !strings.HasSuffix(strings.TrimSpace(list.String()), " admin") {
		t.Fatalf("-invites must mark an admin's invitation: %q", list.String())
	}
	if err := os.WriteFile(usersFile, []byte("owner owner@localhost five fields\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := iv.accept(strings.TrimSpace(out.String()), "examplen examplen@example.com דוגמה 9 - "+hash, now); err == nil {
		t.Fatal("an admin invitation was accepted on a users file that does not load")
	}
	if left, _ := iv.read(); len(liveInvites(left, now)) != 1 {
		t.Fatalf("a refused acceptance must leave the invitation unspent: %+v", left)
	}
}

// Where the file already names an admin, an admin invitation adds the person's line and changes no other byte; a
// plain invitation on a fallback office still adds `people` and leaves the owner's `-` (and his fallback) alone.
func TestAnAdminInvitationChangesNoOtherLineWhereTheFileNamesAnAdmin(t *testing.T) {
	s, iv, usersFile := inviteOffice(t)
	before, _ := os.ReadFile(usersFile)
	var out bytes.Buffer
	if rc := mintInvite(iv, strings.NewReader("adel adel@example.com אדל\n"), &out, time.Now(), true); rc != 0 {
		t.Fatalf("-invite -invite-admin = %d", rc)
	}
	if code := acceptInvite(t, s, strings.TrimSpace(out.String()), "a passphrase long enough"); code != http.StatusSeeOther {
		t.Fatalf("accepting = %d, want 303", code)
	}
	after, _ := os.ReadFile(usersFile)
	if !bytes.HasPrefix(after, before) {
		t.Fatal("the users file must keep every byte it had")
	}
	st, _ := loadUsers(usersFile)
	if strings.Join(st.byName["adel"].Groups, ",") != adminGroup {
		t.Fatalf("the invited person: %+v, want the group admins", st.byName["adel"])
	}

	s2, iv2, usersFile2 := inviteOffice(t)
	hash, _ := hashPassword(testPassword)
	fallback := "owner owner@localhost הבעלים 1 - " + hash + "\n"
	if err := os.WriteFile(usersFile2, []byte(fallback), 0o600); err != nil {
		t.Fatal(err)
	}
	code, rc := mint(t, iv2, "galit galit@example.com רות", time.Now())
	if rc != 0 || acceptInvite(t, s2, code, "a passphrase long enough") != http.StatusSeeOther {
		t.Fatal("a plain invitation on a fallback office did not go through")
	}
	raw, _ := os.ReadFile(usersFile2)
	if !strings.HasPrefix(string(raw), fallback) {
		t.Fatal("a plain invitation must not touch the owner's line")
	}
	st2, _ := loadUsers(usersFile2)
	if strings.Join(st2.byName["galit"].Groups, ",") != peopleGroup || !st2.effective(st2.byName["owner"]).admin() {
		t.Fatal("a plain invitation: the person is people and the owner stays an admin by the fallback")
	}
}

func TestAnInvitationKeepsOnlyItsHashAndThePersonChoosesTheirPassword(t *testing.T) {
	s, iv, usersFile := inviteOffice(t)
	before, _ := os.ReadFile(usersFile)
	code, rc := mint(t, iv, "galit galit@example.com רות", time.Now())
	if rc != 0 || len(code) < 32 {
		t.Fatalf("-invite = %d, code %q; want 0 and a code of 32+ characters", rc, code)
	}
	raw, _ := os.ReadFile(iv.path)
	if strings.Contains(string(raw), code) || !strings.Contains(string(raw), codeHash(code)) {
		t.Fatal("the invitations file must hold the code's sha256, never the code")
	}
	if fi, _ := os.Stat(iv.path); fi.Mode().Perm() != 0o600 {
		t.Fatalf("the invitations file is %v, want 0600", fi.Mode().Perm())
	}

	get := func(target string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, httptest.NewRequest("GET", target, nil))
		return w
	}
	post := func(v url.Values) *httptest.ResponseRecorder {
		r := httptest.NewRequest("POST", "/invite", strings.NewReader(v.Encode()))
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, r)
		return w
	}
	const pw = "a passphrase long enough"

	for _, target := range []string{"/invite", "/invite?code=wrong"} {
		if w := get(target); w.Code != http.StatusOK || strings.Contains(w.Body.String(), `name="password"`) {
			t.Fatalf("%s = %d with a form; want the page that says the link is not valid", target, w.Code)
		}
	}
	w := get("/invite?code=" + url.QueryEscape(code))
	if !strings.Contains(w.Body.String(), `name="password"`) || !strings.Contains(w.Body.String(), "רות") {
		t.Fatal("the right code does not show the form with the person's name")
	}
	if w.Header().Get("Referrer-Policy") != "no-referrer" || w.Header().Get("X-Frame-Options") != "DENY" {
		t.Fatal("the page carrying the code must send no Referer and must not be framed")
	}
	if w := post(url.Values{"code": {"wrong"}, "password": {pw}, "again": {pw}}); w.Code != http.StatusForbidden {
		t.Fatalf("a wrong code = %d, want 403", w.Code)
	}
	if w := post(url.Values{"code": {code}, "password": {"short"}, "again": {"short"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("a short password = %d, want 400", w.Code)
	}
	if w := post(url.Values{"code": {code}, "password": {pw}, "again": {pw + "x"}}); w.Code != http.StatusBadRequest {
		t.Fatalf("two different passwords = %d, want 400", w.Code)
	}
	// a user name sent in the form is ignored: the invitation names the person, not the browser
	w = post(url.Values{"code": {code}, "user": {"owner"}, "password": {pw}, "again": {pw}})
	if w.Code != http.StatusSeeOther {
		t.Fatalf("the right code and a good password = %d, want 303", w.Code)
	}
	var cookie *http.Cookie
	for _, c := range w.Result().Cookies() {
		if c.Value != "" {
			cookie = c
		}
	}
	if cookie == nil {
		t.Fatal("an accepted invitation must sign the person in")
	}
	who := httptest.NewRequest("GET", "/whoami", nil)
	who.AddCookie(cookie)
	ww := httptest.NewRecorder()
	s.routes().ServeHTTP(ww, who)
	if !strings.Contains(ww.Body.String(), `"username":"galit"`) {
		t.Fatalf("the cookie an invitation sets must name the invited person: /whoami = %d %s", ww.Code, ww.Body.String())
	}
	after, _ := os.ReadFile(usersFile)
	if !bytes.HasPrefix(after, before) {
		t.Fatal("the users file must keep every byte it had, the owner's note included")
	}
	st, err := loadUsers(usersFile)
	if err != nil {
		t.Fatalf("the users file does not load after an invitation: %v", err)
	}
	u, ok := st.byName["galit"]
	if !ok || u.Email != "galit@example.com" || u.Display != "רות" || strings.Join(u.Groups, ",") != peopleGroup {
		t.Fatalf("the invited person's line: %+v, want galit, her email and display, and the group people (DGO-1755)", u)
	}
	if _, ok := st.verify("galit", pw); !ok {
		t.Fatal("the invited person cannot sign in with the password they chose")
	}
	if _, ok := st.verify("owner", testPassword); !ok {
		t.Fatal("the owner can no longer sign in")
	}
	if fi, _ := os.Stat(usersFile); fi.Mode().Perm() != 0o600 {
		t.Fatalf("the users file is %v after the invitation, want 0600", fi.Mode().Perm())
	}
	// spent: the same link again shows no form, and a second press is refused
	if w := get("/invite?code=" + url.QueryEscape(code)); strings.Contains(w.Body.String(), `name="password"`) {
		t.Fatal("a spent invitation still shows the form")
	}
	if w := post(url.Values{"code": {code}, "password": {pw}, "again": {pw}}); w.Code == http.StatusSeeOther {
		t.Fatal("a spent invitation was accepted twice")
	}
	if list, _ := iv.read(); len(list) != 0 {
		t.Fatalf("the spent invitation is still in the file: %+v", list)
	}
}

func TestMintingRefusesWhatWouldBreakTheUsersFile(t *testing.T) {
	_, iv, _ := inviteOffice(t)
	now := time.Now()
	for _, line := range []string{
		"owner owner2@example.com",        // already a user
		"Galit Cohen galit@example.com",   // a two-word name reads as a name and an «email» with no @
		"galit not-an-email",              // no @
		"galit ga\x1blit@example.com",     // a control character would reach the header and --list
		"galit galit@example.com\x00",     // …and so would a NUL
		"galit galit@example.com רות כהן", // a display of two words splits the users-file line
		"galit galit@example.com רות כהן", // a no-break space is a space to strings.Fields
		"",                                // nothing
		"g/alit galit@example.com",        // not a user name
	} {
		if code, rc := mint(t, iv, line, now); rc == 0 {
			t.Fatalf("-invite %q = 0 (code %q); want a refusal", line, code)
		}
	}
	if list, _ := iv.read(); len(list) != 0 {
		t.Fatalf("a refused invitation was kept: %+v", list)
	}
	// no owner yet: the first-run link comes first
	noOwner := &invites{path: filepath.Join(t.TempDir(), "invites"), usersFile: filepath.Join(t.TempDir(), "users")}
	if _, rc := mint(t, noOwner, "galit galit@example.com", now); rc == 0 {
		t.Fatal("an office with no owner minted an invitation")
	}
}

func TestAnInvitationExpiresAndANewOneReplacesTheOld(t *testing.T) {
	s, iv, _ := inviteOffice(t)
	past := time.Now().Add(-inviteTTL - time.Minute)
	old, rc := mint(t, iv, "moshe moshe@example.com משה", past)
	if rc != 0 {
		t.Fatal("minting failed")
	}
	if _, ok := iv.find(old, time.Now()); ok {
		t.Fatal("an invitation older than its TTL still opens")
	}
	first, _ := mint(t, iv, "moshe moshe@example.com משה", time.Now())
	second, _ := mint(t, iv, "moshe moshe@example.com משה", time.Now())
	if _, ok := iv.find(first, time.Now()); ok {
		t.Fatal("a second invitation for the same person must replace the first")
	}
	if _, ok := iv.find(second, time.Now()); !ok {
		t.Fatal("the newest invitation does not open")
	}
	if list, _ := iv.read(); len(list) != 1 {
		t.Fatalf("want one live invitation for moshe, have %d", len(list))
	}
	var out bytes.Buffer
	if rc := listInvites(iv, &out, time.Now()); rc != 0 || !strings.HasPrefix(out.String(), "moshe moshe@example.com משה ") ||
		strings.Contains(out.String(), second) {
		t.Fatalf("-invites = %d %q; want moshe's line and never a code", rc, out.String())
	}
	out.Reset()
	if rc := revokeInvite(iv, strings.NewReader("moshe\n"), &out, time.Now()); rc != 0 || strings.TrimSpace(out.String()) != "revoked" {
		t.Fatalf("-revoke-invite = %d %q", rc, out.String())
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/invite?code="+url.QueryEscape(second), nil))
	if strings.Contains(w.Body.String(), `name="password"`) {
		t.Fatal("a revoked invitation still shows the form")
	}
}

func TestWrongInvitationCodesAreLimitedPerAddress(t *testing.T) {
	s, iv, _ := inviteOffice(t)
	code, _ := mint(t, iv, "dana dana@example.com דנה", time.Now())
	limited := false
	for i := 0; i < 40 && !limited; i++ {
		r := httptest.NewRequest("POST", "/invite", strings.NewReader(url.Values{"code": {"guess"}}.Encode()))
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, r)
		limited = w.Code == http.StatusTooManyRequests
	}
	if !limited {
		t.Fatal("forty wrong codes from one address were never limited")
	}
	// the right code still goes through from that address: a limit never locks the invited person out
	const pw = "a passphrase long enough"
	r := httptest.NewRequest("POST", "/invite", strings.NewReader(url.Values{"code": {code}, "password": {pw}, "again": {pw}}.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	if w.Code != http.StatusSeeOther {
		t.Fatalf("the right code after the limit = %d, want 303", w.Code)
	}
}

func TestAnInvitationNeverOverwritesAUserAddedSinceItWasMade(t *testing.T) {
	s, iv, usersFile := inviteOffice(t)
	code, _ := mint(t, iv, "galit galit@example.com רות", time.Now())
	// someone with the same name became a user after the invitation was made (a restore, a second link)
	hash, _ := hashPassword(testPassword)
	f, _ := os.OpenFile(usersFile, os.O_APPEND|os.O_WRONLY, 0o600)
	_, _ = f.WriteString("galit other@example.com אחרת 9 - " + hash + "\n")
	f.Close()
	before, _ := os.ReadFile(usersFile)
	const pw = "a passphrase long enough"
	r := httptest.NewRequest("POST", "/invite", strings.NewReader(url.Values{"code": {code}, "password": {pw}, "again": {pw}}.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	if w.Code == http.StatusSeeOther {
		t.Fatal("an invitation was accepted over an existing user of the same name")
	}
	after, _ := os.ReadFile(usersFile)
	if !bytes.Equal(before, after) {
		t.Fatal("a refused acceptance changed the users file")
	}
}

// accept re-checks UNDER THE LOCK — a page shown before another tab spent the link must not add the person twice,
// and an acceptance whose spend was cut after the users file was in place is spent at the link's next use.
func TestAcceptRechecksUnderTheLock(t *testing.T) {
	_, iv, usersFile := inviteOffice(t)
	now := time.Now()
	hash, _ := hashPassword("a passphrase long enough")
	line := func(u string) string { return u + " " + u + "@example.com " + u + " 7 - " + hash }

	if _, err := iv.accept("no-such-code", line("ghost"), now); err != errInviteGone {
		t.Fatalf("accept of a code that is not there = %v, want errInviteGone", err)
	}
	code, _ := mint(t, iv, "galit galit@example.com רות", now)
	if _, err := iv.accept(code, line("galit"), now); err != nil {
		t.Fatalf("the first accept: %v", err)
	}
	before, _ := os.ReadFile(usersFile)
	if _, err := iv.accept(code, line("galit"), now); err != errInviteGone {
		t.Fatalf("a second accept of the same code = %v, want errInviteGone (no second line)", err)
	}
	if after, _ := os.ReadFile(usersFile); !bytes.Equal(before, after) {
		t.Fatal("a second accept changed the users file")
	}

	// the half state: the person is a user and the invitation is still listed (its spend was cut)
	code2, _ := mint(t, iv, "moshe moshe@example.com משה", now)
	f, _ := os.OpenFile(usersFile, os.O_APPEND|os.O_WRONLY, 0o600)
	_, _ = f.WriteString(line("moshe") + "\n")
	f.Close()
	if _, err := iv.accept(code2, line("moshe"), now); err != errInviteGone {
		t.Fatalf("accept for a person who is already a user = %v, want errInviteGone", err)
	}
	if _, ok := iv.find(code2, now); ok {
		t.Fatal("the half-spent invitation is still live after its next use")
	}
	if st, err := loadUsers(usersFile); err != nil || len(st.byName) != 3 {
		t.Fatalf("the users file after the half state: %v, %d users (want owner, galit, moshe)", err, len(st.byName))
	}
}

func TestNoInvitationsConfiguredMeansNoPage(t *testing.T) {
	s := testServer(t)
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/invite?code=x", nil))
	if w.Code != http.StatusNotFound {
		t.Fatalf("/invite with no invitations configured = %d, want 404", w.Code)
	}
}
