package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// A sign-out survives a restart (v040-122, issues/a-sign-out-is-forgotten-when-forward-auth-restarts-…): the cookie
// it ended stays refused by a service started afresh on the same state folder; the file keeps the session life it
// was written for, drops what is too old or dated ahead of this clock, merges another writer's entries, and is never
// overwritten when it cannot be read.
func TestASignOutIsKeptAcrossARestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "signouts")
	s := testServer(t)
	s.sign.path = path
	old := signedIn(t, s, "owner")
	if w := serve(s, with(httptest.NewRequest("POST", "/logout", nil), old)); w.Code >= 500 { // GET only asks
		t.Fatalf("sign-out answered %d", w.Code)
	}
	raw, err := os.ReadFile(path)
	var f signoutFile
	if err != nil || json.Unmarshal(raw, &f) != nil || f.Signouts["owner"] == 0 || f.TTL != int64(s.sign.ttl/time.Second) {
		t.Fatalf("the sign-out was not kept with its session life: %s (%v)", raw, err)
	}
	// a new process: the same secret, the same folder, nothing in memory
	s2 := testServer(t)
	s2.sign.path = path
	s2.sign.loadSignouts(time.Now())
	if w := serve(s2, fwdReq("GET", "computers.localhost", "/", old)); w.Code == http.StatusOK {
		t.Fatal("after a restart the cookie the sign-out ended is accepted again")
	}
	time.Sleep(1100 * time.Millisecond) // a sign-in in the second of the sign-out is refused with it
	fresh := signedIn(t, s2, "owner")
	if w := serve(s2, fwdReq("GET", "computers.localhost", "/", fresh)); w.Code != http.StatusOK {
		t.Errorf("a sign-in after the sign-out: %d, want 200", w.Code)
	}
	// the entry is held while a session of the LONGER life could still carry an old cookie, then dropped
	s3 := testServer(t)
	s3.sign.ttl = s.sign.ttl / 2 // the life was shortened between runs: the file's own life still counts
	s3.sign.path = path
	s3.sign.loadSignouts(time.Now().Add(s.sign.ttl * 3 / 4))
	if s3.sign.revokedBefore("owner").IsZero() {
		t.Error("a shorter session life after a restart dropped a sign-out its old cookies still need")
	}
	s3.sign.loadSignouts(time.Now().Add(2 * s.sign.ttl))
	if !s3.sign.revokedBefore("owner").IsZero() {
		t.Error("a sign-out older than any session's life is still held")
	}
	// another writer's entry is merged, not lost; a time far ahead of this clock is not loaded
	ahead, _ := json.Marshal(signoutFile{TTL: f.TTL, Signouts: map[string]int64{"galit": time.Now().Unix(),
		"skewed": time.Now().Add(time.Hour).Unix(), "owner": f.Signouts["owner"]}})
	if err := os.WriteFile(path, ahead, 0o600); err != nil {
		t.Fatal(err)
	}
	s4 := testServer(t)
	s4.sign.path = path
	s4.sign.loadSignouts(time.Now())
	if !s4.sign.revokedBefore("skewed").IsZero() || s4.sign.revokedBefore("galit").IsZero() {
		t.Error("a sign-out dated an hour ahead was loaded, or a good one was not")
	}
	s4.sign.revoke("dana", time.Now())
	raw, _ = os.ReadFile(path)
	_ = json.Unmarshal(raw, &f)
	if f.Signouts["galit"] == 0 || f.Signouts["dana"] == 0 || f.Signouts["owner"] == 0 {
		t.Errorf("a new sign-out lost the entries already kept: %s", raw)
	}
	// a file that cannot be parsed: said, nothing loaded, and NOT overwritten by the next sign-out (in force in memory)
	if err := os.WriteFile(path, []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	s5 := testServer(t)
	s5.sign.path = path
	out := logs(func() {
		s5.sign.loadSignouts(time.Now())
		s5.sign.revoke("owner", time.Now())
	})
	raw, _ = os.ReadFile(path)
	if string(raw) != "{" || out == "" {
		t.Errorf("an unreadable sign-outs file was overwritten (%q) or not said (%q)", raw, out)
	}
	if s5.sign.revokedBefore("owner").IsZero() {
		t.Error("a sign-out that could not be kept is not in force in memory")
	}
}
