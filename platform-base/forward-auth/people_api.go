package main

import (
	"encoding/json"
	"log"
	"net/http"
	"strings"
	"time"
)

// THE SETUP'S ACCOUNTS STEP (the owner, msg 6127, DGO-3804: «בהקמה צריך גם להיות החלק שבו מגדירים את החשבונות בלשכה»).
//
// The install wizard is a page of the console, and the DGO's people are written here only. So the console hands the
// person's own request on: GET /api/people answers who is in the DGO, POST invites one — through the very functions
// /members uses (inviteFromPage, mailInvite), so a name is checked, a link is made and a mail is sent in one place.
//
// WHO: the caller's own session cookie, an admin's, a person's — never the DGO's agent (members' rule).
// FROM WHERE: the DGO's own network only. A request that crossed the edge or a link's door is refused (viaEdge), so no
// page in a browser can post here with somebody's cookie: the one road is the console's door, which takes JSON from its
// own origin (console/app.py, setup_people).

const peopleAPIPath = "/api/people"

type personJSON struct {
	Name    string `json:"name"`
	Display string `json:"display"`
	Email   string `json:"email"`
	Role    string `json:"role"` // admin | member | agent
	Me      bool   `json:"me"`
}

type peopleAnswer struct {
	People  []personJSON `json:"people"`
	Invites []inviteJSON `json:"invites"`
	Link    string       `json:"link,omitempty"`   // the invitation just made, once
	Mailed  bool         `json:"mailed,omitempty"` // …and the DGO's mail server took it
}

func peopleSay(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (s *server) peopleAPI(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	refuse := func(status int, why string) { peopleSay(w, status, map[string]string{"error": say(why)}) }
	if viaEdge(r) {
		http.Error(w, "the DGO's people are read on its own network only", http.StatusForbidden)
		return
	}
	users := s.store()
	sess, err := s.sessionIn(r, users)
	if err != nil {
		http.Error(w, "no session", http.StatusUnauthorized)
		return
	}
	if !users.effective(sess.User).admin() || sess.User.agent() {
		refuse(http.StatusForbidden, "רק מי שמנהל את הלשכה רואה את חבריה ומזמין אנשים חדשים.")
		return
	}
	switch r.Method {
	case http.MethodGet, http.MethodHead:
		peopleSay(w, http.StatusOK, s.peopleNow(sess, time.Now()))
	case http.MethodPost:
		var in struct{ User, Email, Display string }
		if json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096)).Decode(&in) != nil {
			http.Error(w, "want a JSON object: user, email, display", http.StatusBadRequest)
			return
		}
		who, email, display := strings.ToLower(strings.TrimSpace(in.User)), strings.TrimSpace(in.Email), strings.TrimSpace(in.Display)
		link, why := s.inviteFromPage(who, email, display, time.Now())
		if why != "" {
			refuse(http.StatusBadRequest, why)
			return
		}
		if display == "" {
			display = who
		}
		mailed := s.mailInvite(sess.User, display, email, link)
		log.Printf("forward-auth: setup: %q invited %q (mailed: %v)", sess.User.Name, who, mailed)
		a := s.peopleNow(sess, time.Now())
		a.Link, a.Mailed = link, mailed
		peopleSay(w, http.StatusOK, a)
	default:
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
	}
}

// peopleNow is the accounts as «חשבונות» reads them, without the ways in: the setup shows who is here, no more.
func (s *server) peopleNow(sess *session, now time.Time) peopleAnswer {
	all := s.accountsNow(now)
	a := peopleAnswer{People: []personJSON{}, Invites: all.Invites}
	for _, u := range all.Accounts {
		if !u.Usable && u.Role != "agent" {
			continue // a migrated service account is nobody the person setting up the DGO knows
		}
		a.People = append(a.People, personJSON{Name: u.Name, Display: u.Display, Email: u.Email, Role: u.Role,
			Me: u.Name == sess.User.Name})
	}
	return a
}
