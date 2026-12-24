package phone

// names.go — the phone's own name servers, for a core Android gives no resolv.conf.
//
// The core is Go with no libc under it (CGO_ENABLED=0, or the netgo tag). Its resolver reads /etc/resolv.conf;
// Android has none, so every lookup went to 127.0.0.1:53, where nothing listens: the core could serve the
// phone's own pages and reach nothing by name — not the hub's door to join by, not the door a pair is carried
// on (DGO-3686; the join of DGO-2687 had never run on a device). Android keeps the servers per network and
// gives them to an app (LinkProperties), so the app is asked: the answer is the network the phone is on NOW,
// its private DNS and its VPN included, and no server of anybody else's is ever assumed.

import (
	"context"
	"errors"
	"net"
	"sync"
	"time"
)

// namesFor is how long an answer of the app is used: a lookup is several questions in a row, and a phone that
// changed networks is asked again within a few seconds.
const namesFor = 5 * time.Second

// namePort is DNS's; a test's name server listens elsewhere.
var namePort = "53"

// Resolver looks names up at the name servers the app at socket reports. Install it as net.DefaultResolver on a
// machine with no /etc/resolv.conf; anywhere else Go's own is right.
func Resolver(socket string) *net.Resolver {
	var (
		mu    sync.Mutex
		known []string
		at    time.Time
	)
	servers := func(ctx context.Context) ([]string, error) {
		mu.Lock()
		defer mu.Unlock()
		if len(known) > 0 && time.Since(at) < namesFor {
			return known, nil
		}
		asked, cancel := context.WithTimeout(ctx, 3*time.Second)
		defer cancel()
		out, _, err := askApp(asked, socket, map[string]any{"op": "net.dns"})
		if err != nil {
			return nil, err
		}
		var got []string
		list, _ := out["servers"].([]any)
		for _, v := range list {
			if s, _ := v.(string); s != "" && len(got) < 8 {
				got = append(got, s)
			}
		}
		if len(got) == 0 {
			return nil, errors.New("the phone is on no network: it names no name server")
		}
		known, at = got, time.Now()
		return got, nil
	}
	// A server that did not answer is passed over for a while. A datagram «dial» never fails, so trying the list
	// in its order on every call sent every try of a lookup to a first server that is dead — a phone on such a
	// network could look nothing up while its other apps worked (the second reader, 2026-12-18). Go tries
	// again by itself; the next try then starts at a server that has not just failed.
	failed := map[string]time.Time{}
	mark := func(server string, bad bool) {
		mu.Lock()
		defer mu.Unlock()
		if bad {
			failed[server] = time.Now()
		} else {
			delete(failed, server)
		}
	}
	return &net.Resolver{PreferGo: true, Dial: func(ctx context.Context, network, asks string) (net.Conn, error) {
		list, err := servers(ctx)
		if err != nil {
			return nil, err
		}
		mu.Lock()
		var order, later []string
		for _, s := range list {
			if at, bad := failed[s]; bad && time.Since(at) < passOver {
				later = append(later, s)
			} else {
				order = append(order, s)
			}
		}
		mu.Unlock()
		order = append(order, later...)
		// A server that ANSWERS «I cannot» (SERVFAIL, REFUSED) fails no read, so it is never marked; Go then asks
		// its own next server. With no resolv.conf Go's servers are the loopback's two: the second, «::1», is
		// that next ask — it starts at this list's second server (the second reader, 2026-12-18).
		if host, _, herr := net.SplitHostPort(asks); herr == nil && host == "::1" && len(order) > 1 {
			order = append(order[1:], order[0])
		}
		var d net.Dialer
		for _, s := range order {
			c, derr := d.DialContext(ctx, network, net.JoinHostPort(s, namePort))
			if derr != nil {
				mark(s, true)
				err = derr
				continue
			}
			if u, ok := c.(*net.UDPConn); ok {
				return &asked{UDPConn: u, heard: func(ok bool) { mark(s, !ok) }}, nil
			}
			return c, nil
		}
		return nil, err
	}}
}

// passOver is how long a name server that did not answer is tried last.
const passOver = 2 * time.Minute

// asked is a question's datagram socket that says whether its server answered. It stays a packet connection —
// Go's resolver frames a question by that — and only its Read is watched: an error there is a server that
// refused or let the question's time run out.
type asked struct {
	*net.UDPConn
	heard func(ok bool)
}

func (a *asked) Read(b []byte) (int, error) {
	n, err := a.UDPConn.Read(b)
	a.heard(err == nil)
	return n, err
}
