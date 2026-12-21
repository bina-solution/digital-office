package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

// GET /api/accounts — «חשבונות» reads the office's accounts here (accounts_api.go, msg 1980, DGO-2632).

const accountsTestToken = "accounts-token-0123456789abcdef0123456789abcdef"

// accountsServer is tgServer (both roads on, the owner linked to ownerChat) with the accounts door open, a member
// who has no chat, a migrated service account, the office's agent, and one live invitation.
func accountsServer(t *testing.T) *server {
	t.Helper()
	s, _, _ := tgServer(t, true)
	s.accountsToken = []byte(accountsTestToken)
	s.users.byName["agent"].unusable = true
	s.users.byName["dana"] = &user{Name: "dana", Email: at("dana", "bina-solutions.co.il"), Display: "דנה", UID: "3",
		Groups: []string{"people"}, hash: "x"}
	s.users.byName["svc"] = &user{Name: "svc", Email: "svc@example.com", UID: "4", unusable: true, hash: unusablePrefix + "x"}
	dir := t.TempDir()
	s.invites = &invites{path: filepath.Join(dir, "invites"), usersFile: filepath.Join(dir, "users")}
	if err := s.invites.write([]invite{
		{Hash: codeHash("A"), User: "examplen", Email: "examplen@example.org", Display: "דוגמה", Expires: time.Now().Add(72 * time.Hour).Unix(), Admin: true},
		{Hash: codeHash("B"), User: "old", Email: "old@example.org", Display: "old", Expires: time.Now().Add(-time.Hour).Unix()},
	}); err != nil {
		t.Fatal(err)
	}
	return s
}

func askAccounts(s *server, method, token string, edge bool) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, accountsAPIPath, nil)
	if token != "" {
		r.Header.Set("Authorization", "Bearer "+token)
	}
	if edge {
		r.Header.Set("X-Forwarded-For", "203.0.113.9")
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func TestTheAccountsDoorIsNotThereWithoutItsToken(t *testing.T) {
	s := accountsServer(t)
	s.accountsToken = nil
	if w := askAccounts(s, "GET", accountsTestToken, false); w.Code != http.StatusNotFound {
		t.Fatalf("no token set: %d, want 404", w.Code)
	}
}

func TestTheAccountsAreReadWithTheTokenOnTheOfficesNetworkOnly(t *testing.T) {
	s := accountsServer(t)
	for _, tc := range []struct {
		name, method, token string
		edge                bool
		want                int
	}{
		{"no token", "GET", "", false, http.StatusUnauthorized},
		{"a wrong token", "GET", "accounts-token-0123456789abcdef0123456789abcdeX", false, http.StatusUnauthorized},
		{"the session key is not the token", "GET", testSecret, false, http.StatusUnauthorized},
		{"through the edge, right token", "GET", accountsTestToken, true, http.StatusForbidden},
		{"a write", "POST", accountsTestToken, false, http.StatusMethodNotAllowed},
		{"the read", "GET", accountsTestToken, false, http.StatusOK},
	} {
		w := askAccounts(s, tc.method, tc.token, tc.edge)
		if w.Code != tc.want {
			t.Errorf("%s: %d, want %d", tc.name, w.Code, tc.want)
		}
		if tc.want != http.StatusOK && strings.Contains(w.Body.String(), "owner") {
			t.Errorf("%s: a refusal names an account: %q", tc.name, w.Body.String())
		}
	}
}

func TestTheAccountsAnswerSaysRolesAndRoadsAndNeverASecret(t *testing.T) {
	s := accountsServer(t)
	w := askAccounts(s, "GET", accountsTestToken, false)
	if w.Code != http.StatusOK {
		t.Fatalf("%d: %s", w.Code, w.Body.String())
	}
	body := w.Body.String()
	for _, secret := range []string{s.users.byName["owner"].hash, strconv.FormatInt(ownerChat, 10), codeHash("A"), unusablePrefix} {
		if strings.Contains(body, secret) {
			t.Fatalf("the answer carries a secret (%q): %s", secret, body)
		}
	}
	var a accountsAnswer
	if err := json.Unmarshal(w.Body.Bytes(), &a); err != nil {
		t.Fatal(err)
	}
	if !a.Roads.Mail || !a.Roads.Telegram {
		t.Errorf("roads = %+v, want both on", a.Roads)
	}
	got := map[string]accountRow{}
	var names []string
	for _, r := range a.Accounts {
		got[r.Name] = r
		names = append(names, r.Name)
	}
	if strings.Join(names, ",") != "agent,dana,owner,svc" {
		t.Errorf("accounts = %v, want every line of the file, by name", names)
	}
	for name, want := range map[string]accountRow{
		// the owner: an admin, a password, a mail code to a real address, a Telegram code to the linked chat
		"owner": {Role: "admin", Usable: true, Codes: accountRoads{Mail: true, Telegram: true}},
		// a member: a mail code, no chat linked
		"dana": {Role: "member", Usable: true, Codes: accountRoads{Mail: true}},
		// a migrated service account and the agent: no way in by any road
		"svc":   {Role: "member", Usable: false},
		"agent": {Role: "agent", Usable: false},
	} {
		r := got[name]
		if r.Role != want.Role || r.Usable != want.Usable || r.Codes != want.Codes {
			t.Errorf("%s = role %s usable %v codes %+v; want role %s usable %v codes %+v",
				name, r.Role, r.Usable, r.Codes, want.Role, want.Usable, want.Codes)
		}
	}
	if len(a.Invites) != 1 || a.Invites[0].User != "examplen" || !a.Invites[0].Admin || a.Invites[0].Email != "examplen@example.org" {
		t.Errorf("invites = %+v, want only the live one, examplen, as an admin", a.Invites)
	}
}

// A chat linked for an account that was removed and invited again (a new uid) is not that account's road.
func TestATelegramLinkForAnotherUIDIsNoRoad(t *testing.T) {
	s := accountsServer(t)
	s.users.byName["owner"].UID = "99"
	var a accountsAnswer
	_ = json.Unmarshal(askAccounts(s, "GET", accountsTestToken, false).Body.Bytes(), &a)
	for _, r := range a.Accounts {
		if r.Name == "owner" && r.Codes.Telegram {
			t.Fatal("the owner's old link counted for a new account of the same name")
		}
	}
}

// With the office's roads off, no account has a code road, whatever its address or link.
func TestNoRoadIsSaidWhereTheOfficeHasItOff(t *testing.T) {
	s := accountsServer(t)
	s.codes.relay, s.codes.tg = "", ""
	var a accountsAnswer
	_ = json.Unmarshal(askAccounts(s, "GET", accountsTestToken, false).Body.Bytes(), &a)
	for _, r := range a.Accounts {
		if r.Codes.Mail || r.Codes.Telegram {
			t.Errorf("%s has a road with the office's roads off: %+v", r.Name, r.Codes)
		}
	}
}

// The link's door stamps its own headers: a request it carried is not the office's own network either.
func TestTheAccountsAreNotReadThroughALinksDoor(t *testing.T) {
	s := accountsServer(t)
	for _, h := range []string{"X-DGO-Office", "X-Dgo-Identity", "X-DGO-From"} {
		r := httptest.NewRequest("GET", accountsAPIPath, nil)
		r.Header.Set("Authorization", "Bearer "+accountsTestToken)
		r.Header.Set(h, "vps1")
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, r)
		if w.Code != http.StatusForbidden {
			t.Errorf("%s: %d, want 403", h, w.Code)
		}
	}
}

// The mail road needs no uid (code.go sends to any usable account with a real address); the Telegram road does.
func TestTheMailRoadIsSaidForAnAccountWithNoUID(t *testing.T) {
	s := accountsServer(t)
	s.users.byName["dana"].UID = ""
	var a accountsAnswer
	_ = json.Unmarshal(askAccounts(s, "GET", accountsTestToken, false).Body.Bytes(), &a)
	for _, r := range a.Accounts {
		if r.Name == "dana" && (!r.Codes.Mail || r.Codes.Telegram) {
			t.Errorf("dana with no uid: %+v, want mail only", r.Codes)
		}
	}
}
