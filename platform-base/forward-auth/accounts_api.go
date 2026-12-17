package main

import (
	"crypto/subtle"
	"encoding/json"
	"net/http"
	"sort"
	"strings"
	"time"
)

// THE OFFICE'S ACCOUNTS, READ BY «חשבונות» (msg 1980, DGO-2632). The owner: an account is only the office's user name,
// its link to an entity and its permissions — and the person's details live in «ישויות». The accounts app
// (apps/accounts) keeps the link; the user name, the role and the ways in stay HERE, in the one users file this
// service writes. So the app reads them here, and never a copy: GET /api/accounts answers the accounts, the live
// invitations and which roads of signing in each one has.
//
// WHY A TOKEN AND NOT THE PERSON'S SESSION: the screen is opened from a linked office too (the owner's phone reaches
// the HP's apps through the hub's door, DGO-2135), where there is no session of this office to forward. So the
// caller is the app, proved by its token — FORWARD_AUTH_ACCOUNTS_TOKEN, which the accounts app contributes from its
// own ACCOUNTS_API_TOKEN (minted per office, scripts/env-secrets.py). No token set: the door is not there (404).
//
// WHAT IT NEVER SAYS: a password's hash, a code, a session, a chat id — the roads are yes/no. And it answers only on
// the office's own network: a request that came through the edge (traefik writes X-Forwarded-*) is refused whatever it
// carries, so the public sign-in host never lists the office's people. Read only: every change is still /members, the
// shell's invitations (invite.go) and the Telegram links (code_telegram.go).

const accountsAPIPath = "/api/accounts"

type accountRoads struct {
	Mail     bool `json:"mail"`
	Telegram bool `json:"telegram"`
}

type accountRow struct {
	Name    string       `json:"name"`
	Display string       `json:"display"`
	Email   string       `json:"email"`
	UID     string       `json:"uid"`
	Role    string       `json:"role"`   // admin | member | agent
	Usable  bool         `json:"usable"` // signs in with a password (an unusable line is a migrated service account)
	Codes   accountRoads `json:"codes"`  // a code reaches it by that road today
}

type inviteJSON struct {
	User    string `json:"user"`
	Email   string `json:"email"`
	Display string `json:"display"`
	Until   string `json:"until"` // 2006-01-02
	Admin   bool   `json:"admin"`
}

type accountsAnswer struct {
	Roads    accountRoads `json:"roads"` // the office's code roads that are on
	Accounts []accountRow `json:"accounts"`
	Invites  []inviteJSON `json:"invites"`
}

// viaEdge reports whether the request passed the edge or a link's door: traefik writes X-Forwarded-* on every request
// it forwards, and the link door stamps its own (the same set connections' _RELAYED_BY refuses).
func viaEdge(r *http.Request) bool {
	for _, h := range []string{"X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-Ip",
		"X-Dgo-Office", "X-Dgo-Identity", "X-Dgo-From"} {
		if r.Header.Get(h) != "" {
			return true
		}
	}
	return false
}

func (s *server) accountsAPI(w http.ResponseWriter, r *http.Request) {
	if len(s.accountsToken) == 0 {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	if viaEdge(r) {
		http.Error(w, "the office's accounts are read on its own network only", http.StatusForbidden)
		return
	}
	got := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	if got == "" || subtle.ConstantTimeCompare([]byte(got), s.accountsToken) != 1 {
		http.Error(w, "the office's accounts are read with the accounts app's token", http.StatusUnauthorized)
		return
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	_ = json.NewEncoder(w).Encode(s.accountsNow(time.Now()))
}

func (s *server) accountsNow(now time.Time) accountsAnswer {
	users := s.store()
	a := accountsAnswer{Roads: accountRoads{Mail: s.codes.mailOn(), Telegram: s.codes.tgOn()},
		Accounts: []accountRow{}, Invites: []inviteJSON{}}
	for _, u := range users.byName {
		role := "member"
		switch {
		case u.agent():
			role = "agent"
		case users.effective(u).admin():
			role = "admin"
		}
		row := accountRow{Name: u.Name, Display: u.Display, Email: u.Email, UID: u.UID, Role: role, Usable: !u.unusable}
		// the same tests each code road makes before it sends: an account that cannot sign in gets no code
		// (code.go), and a Telegram code goes only to a chat linked for this uid (code_telegram.go)
		if !u.unusable {
			row.Codes.Mail = a.Roads.Mail && mailable(u.Email)
			row.Codes.Telegram = a.Roads.Telegram && s.codes.links.chat(u.Name, u.UID) != 0
		}
		a.Accounts = append(a.Accounts, row)
	}
	sort.Slice(a.Accounts, func(i, j int) bool { return a.Accounts[i].Name < a.Accounts[j].Name })
	if s.invites != nil {
		if list, err := s.invites.read(); err == nil {
			for _, v := range liveInvites(list, now) {
				a.Invites = append(a.Invites, inviteJSON{User: v.User, Email: v.Email, Display: v.Display,
					Until: time.Unix(v.Expires, 0).Format("2006-01-02"), Admin: v.Admin})
			}
		}
	}
	return a
}
