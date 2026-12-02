package main

import (
	"net"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// The client behind trusted intermediaries (limit.go clientIP, v040-113): with none trusted, the last hop as before;
// with a trusted one in front of the edge, the hop before it; a forged hop written by the client changes nothing.
func TestTheClientBehindTrustedIntermediaries(t *testing.T) {
	defer func(saved []*net.IPNet) { trustedProxies = saved }(trustedProxies)
	req := func(xff string) string {
		r := httptest.NewRequest("GET", "/", nil)
		r.Header.Set("X-Forwarded-For", xff)
		return clientIP(r)
	}
	trustedProxies = nil
	for xff, want := range map[string]string{
		"198.51.100.7":                          "198.51.100.7",
		"203.0.113.7, 198.51.100.7":             "198.51.100.7", // none trusted: the last hop, as before 0.4
		"203.0.113.7, 198.51.100.7, 192.0.2.10": "192.0.2.10",
	} {
		if got := req(xff); got != want {
			t.Errorf("no trusted intermediaries, XFF %q: %q, want %q", xff, got, want)
		}
	}
	trustedProxies, _ = parseNets([]string{"192.0.2.0/24", "2001:db8:aa::/48"})
	for xff, want := range map[string]string{
		"198.51.100.7, 192.0.2.10":               "198.51.100.7", // the proxy vouches for the client
		"203.0.113.66, 198.51.100.7, 192.0.2.10": "198.51.100.7", // a hop the client wrote is left of its real one
		"192.0.2.99, 198.51.100.7, 192.0.2.10":   "198.51.100.7", // a client that writes a trusted address gains nothing
		"198.51.100.7, 192.0.2.10, 192.0.2.11":   "198.51.100.7", // two trusted hops
		"2001:db8:99::1, 2001:db8:aa::5":         "2001:db8:99::1",
		"192.0.2.10":                             "192.0.2.10",   // only a trusted hop: it is the client
		"198.51.100.7":                           "198.51.100.7", // straight to the edge
		"198.51.100.7, 192.0.2.10:443":           "198.51.100.7", // a trusted proxy written with its port is still known
		"198.51.100.7, [2001:db8:aa::5]:443":     "198.51.100.7",
	} {
		if got := req(xff); got != want {
			t.Errorf("trusted 192.0.2.0/24, XFF %q: %q, want %q", xff, got, want)
		}
	}
}

// A hop in any form a proxy writes is read as its address, said one way; a hop that is NO address is unknownClient
// — never the edge's own private address, which the gate would pass (reader 7 of round 5, 2026-11-25).
func TestAHopIsReadAsAnAddressOrFailsClosed(t *testing.T) {
	defer func(saved []*net.IPNet) { trustedProxies = saved }(trustedProxies)
	req := func(lines ...string) string {
		r := httptest.NewRequest("GET", "/", nil)
		for _, l := range lines {
			r.Header.Add("X-Forwarded-For", l)
		}
		return clientIP(r)
	}
	for _, trusted := range [][]string{nil, {"192.0.2.0/24"}} {
		trustedProxies, _ = parseNets(trusted)
		for xff, want := range map[string]string{
			"198.51.100.7:51234":  "198.51.100.7", // a port: one client, one limit — not one per connection
			"[2001:db8::1]:443":   "2001:db8::1",
			"[2001:db8::1]":       "2001:db8::1",
			"fe80::1%eth0":        "fe80::1",
			"2001:DB8::1":         "2001:db8::1",
			"::ffff:198.51.100.7": "198.51.100.7",
			"unknown":             unknownClient,
			"198.51.100.7, ":      unknownClient, // an empty last hop
			"093.184.216.001":     unknownClient, // leading zeros are not an address
		} {
			if got := req(xff); got != want {
				t.Errorf("trusted %v, XFF %q: %q, want %q", trusted, xff, got, want)
			}
		}
	}
	trustedProxies, _ = parseNets([]string{"192.0.2.0/24"})
	for xff, want := range map[string]string{
		", 192.0.2.10":        unknownClient, // an empty hop behind a trusted one: not the edge's own address
		"unknown, 192.0.2.10": unknownClient,
	} {
		if got := req(xff); got != want {
			t.Errorf("trusted 192.0.2.0/24, XFF %q: %q, want %q", xff, got, want)
		}
	}
	// every line of the header is read: the first line alone is one the client wrote
	trustedProxies = nil
	if got := req("203.0.113.66", "198.51.100.7"); got != "198.51.100.7" {
		t.Errorf("two X-Forwarded-For lines: %q, want the last hop of the last line", got)
	}
	// no header: the socket's peer
	if got := clientIP(httptest.NewRequest("GET", "/", nil)); got != "192.0.2.1" {
		t.Errorf("no X-Forwarded-For: %q, want httptest's peer 192.0.2.1", got)
	}
	// the gate refuses an unknown client in enforce, and does not pass it as a private address
	path := filepath.Join(t.TempDir(), "access.json")
	if err := os.WriteFile(path, []byte(listDoc("enforce", time.Now().Add(time.Hour), "")), 0o644); err != nil {
		t.Fatal(err)
	}
	if v := newAccessGate(path).judge(unknownClient, time.Now()); v != "refuse" {
		t.Errorf("the gate in enforce, an unknown client: %q, want refuse", v)
	}
}

// EDGE_TRUSTED_PROXIES refuses a range that would trust every hop (main.go via trustedNets).
func TestTrustingEveryoneIsRefused(t *testing.T) {
	nets, bad := trustedNets("0.0.0.0/0, ::/0, 10.0.0.0/7, 2000::/15, ::ffff:0:0/96, ::ffff:10.0.0.0/100, " +
		"192.0.2.0/24, 2001:db8:aa::/48, 198.51.100.9, ::ffff:192.0.2.0/120, junk")
	var got []string
	for _, n := range nets {
		got = append(got, n.String())
	}
	want := []string{"192.0.2.0/24", "2001:db8:aa::/48", "198.51.100.9/32", "192.0.2.0/24"}
	if len(got) != len(want) || bad != 7 {
		t.Fatalf("trustedNets: kept %v, skipped %d — want %v and 7 (an IPv4-mapped /96 is 0.0.0.0/0)", got, bad, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Errorf("trustedNets: kept %v, want %v", got, want)
			break
		}
	}
}
