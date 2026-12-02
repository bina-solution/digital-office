package main

import (
	"net/http/httptest"
	"net/url"
	"testing"
)

// A mount the route stripped before this middleware comes back in the return-to (DGO-1765): the console's hand-off
// link /a/browser42/handoff/<slug> was sent to sign in with rd=…/handoff/<slug>, and the person came back to a path
// the console does not serve. Only clean path segments are put back; anything else leaves the address as it was.
func TestStrippedMountComesBackInTheReturnTo(t *testing.T) {
	s := testServer(t)
	rd := func(prefix string) string {
		r := fwdReq("GET", "console.localhost", "/handoff/google-account", nil)
		if prefix != "" {
			r.Header.Set("X-Forwarded-Prefix", prefix)
		}
		w := httptest.NewRecorder()
		s.forwardAuth(w, r)
		loc, err := url.Parse(w.Header().Get("Location"))
		if err != nil {
			t.Fatalf("Location is not a URL: %v", err)
		}
		return loc.Query().Get("rd")
	}
	cases := []struct{ prefix, want string }{
		{"", "http://console.localhost/handoff/google-account"},
		{"/a/browser42", "http://console.localhost/a/browser42/handoff/google-account"},
		{"/a/browser42/", "http://console.localhost/a/browser42/handoff/google-account"},
		{"/a/browser42.hp-laptop", "http://console.localhost/a/browser42.hp-laptop/handoff/google-account"},
		// never a way out of the path: these are ignored, the address stays as traefik handed it
		{"//evil.example", "http://console.localhost/handoff/google-account"},
		{"/a/../x", "http://console.localhost/handoff/google-account"},
		{"/a/b,/c", "http://console.localhost/handoff/google-account"},
		{`/a\evil`, "http://console.localhost/handoff/google-account"},
		{"a/browser42", "http://console.localhost/handoff/google-account"},
	}
	for _, c := range cases {
		if got := rd(c.prefix); got != c.want {
			t.Errorf("X-Forwarded-Prefix %q: rd = %q, want %q", c.prefix, got, c.want)
		}
	}
}
