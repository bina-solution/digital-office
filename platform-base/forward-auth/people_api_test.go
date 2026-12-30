package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

// /api/people — the install wizard's accounts step (people_api.go, msg 6127, DGO-3804).

func askPeople(s *server, method string, c *http.Cookie, body string, edge bool) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, "http://forward-auth:9078"+peopleAPIPath, strings.NewReader(body))
	r.Header.Set("Content-Type", "application/json")
	if c != nil {
		r.AddCookie(c)
	}
	if edge {
		r.Header.Set("X-Forwarded-For", "203.0.113.9")
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func TestTheSetupInvitesAPersonThroughTheMembersOwnRoad(t *testing.T) {
	s, _ := accountOffice(t, "")
	owner := signedIn(t, s, "owner")
	w := askPeople(s, "GET", owner, "", false)
	var a peopleAnswer
	if err := json.Unmarshal(w.Body.Bytes(), &a); err != nil || w.Code != http.StatusOK {
		t.Fatalf("GET: %d %v", w.Code, err)
	}
	if len(a.People) != 2 || a.Link != "" {
		t.Fatalf("the people: %+v", a)
	}
	for _, p := range a.People {
		if p.Me != (p.Name == "owner") {
			t.Fatalf("who is asking: %+v", p)
		}
	}
	w = askPeople(s, "POST", owner, `{"user":"Yossi","email":"`+at("yossi", "x.co")+`"}`, false)
	a = peopleAnswer{}
	if err := json.Unmarshal(w.Body.Bytes(), &a); err != nil || w.Code != http.StatusOK || a.Mailed {
		t.Fatalf("POST: %d %v %+v", w.Code, err, a)
	}
	_, code, ok := strings.Cut(a.Link, "/invite?code=")
	if !ok || len(a.Invites) != 1 || a.Invites[0].User != "yossi" || a.Invites[0].Admin {
		t.Fatalf("the invitation: %+v", a)
	}
	if v, ok := s.invites.find(code, time.Now()); !ok || v.User != "yossi" {
		t.Fatalf("the link opens no invitation: %+v", v)
	}
}

func TestTheSetupsPeopleAreRefusedToEveryoneElse(t *testing.T) {
	s, _ := accountOffice(t, "")
	owner, body := signedIn(t, s, "owner"), `{"user":"yossi","email":"`+at("yossi", "x.co")+`"}`
	for name, c := range map[string]struct {
		cookie *http.Cookie
		edge   bool
		body   string
		want   int
	}{
		"nobody signed in":         {nil, false, body, http.StatusUnauthorized},
		"a member":                 {signedIn(t, s, "dana"), false, body, http.StatusForbidden},
		"the owner, from the edge": {owner, true, body, http.StatusForbidden},
		"a name that is taken":     {owner, false, `{"user":"dana","email":"` + at("d", "x.co") + `"}`, http.StatusBadRequest},
		"no address":               {owner, false, `{"user":"yossi"}`, http.StatusBadRequest},
		"not JSON":                 {owner, false, "user=yossi", http.StatusBadRequest},
	} {
		if w := askPeople(s, "POST", c.cookie, c.body, c.edge); w.Code != c.want {
			t.Errorf("%s: %d, want %d", name, w.Code, c.want)
		}
	}
	if list, _ := s.invites.read(); len(list) != 0 {
		t.Fatalf("a refused request left an invitation: %+v", list)
	}
}
