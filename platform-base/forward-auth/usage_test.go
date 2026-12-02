package main

import (
	"strings"
	"testing"
	"time"
)

// A signed-in person's use is said once per calendar minute per host (usage.go, v040-117): the host without its
// port, never the path, never the address.
func TestUseIsSaidOncePerCalendarMinutePerPersonAndHost(t *testing.T) {
	s := testServer(t)
	cookie := signedIn(t, s, "owner")
	out := logs(func() {
		for i := 0; i < 3; i++ {
			serve(s, from(fwdReq("GET", "mail.localhost", "/message/secret-id-"+string(rune('a'+i)), cookie), "203.0.113.9"))
		}
		serve(s, fwdReq("GET", "drive.localhost:8443", "/", cookie))
		serve(s, fwdReq("GET", "drive.localhost", "/", nil)) // nobody signed in: no use
	})
	if n := strings.Count(out, `forward-auth: use: user="owner" host="mail.localhost"`); n > 2 || n < 1 {
		t.Errorf("three requests to one host at once: %d use lines, want 1 (2 only across a minute's edge); log:\n%s", n, out)
	}
	if n := strings.Count(out, `use: user="owner" host="drive.localhost"`); n != 1 {
		t.Errorf("another host, its port dropped: %d use lines, want 1; log:\n%s", n, out)
	}
	if strings.Contains(out, "secret-id") || strings.Contains(out, "203.0.113.9") || strings.Contains(out, ":8443") {
		t.Errorf("the path, the address or the port is written; log:\n%s", out)
	}
	// calendar minutes: 12:00:10 and 12:00:50 are one; 12:01:05 is the next
	var u useNotes
	base := time.Date(2026, 11, 25, 12, 0, 10, 0, time.UTC)
	said := logs(func() {
		u.note("owner", "mail.localhost", base)
		u.note("owner", "mail.localhost", base.Add(40*time.Second))
		u.note("owner", "mail.localhost", base.Add(55*time.Second))
		u.note("owner", "mail.localhost", base.Add(95*time.Second))
	})
	if n := strings.Count(said, "use:"); n != 2 {
		t.Errorf("12:00:10, :50, 12:01:05, 12:01:45: %d lines, want 2 (one per calendar minute)", n)
	}
}
