package main

// A wait at the hub is not an error (DGO-2247), as tests: the door pings a side that waits and lets it go with
// the websocket's ordinary close, which the side reads as such; a side that is gone is let go, never joined; a
// side may ask for a longer wait, within bounds; a pair whose peer is measured absent asks for longer and longer
// waits — and is met the moment its peer comes back; and a carrier that asks still reads an older door right.

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/carrier/wire"
)

// frames reads a server's frames off a dialed websocket until its close frame: the pings that came first (each
// answered on the way), then the close's code and reason. The frames themselves are the wire package's to read
// (wire/ws.go); here they are what it heard.
func frames(t *testing.T, ws *wire.Conn) (pings int, code uint16, why string) {
	t.Helper()
	n, err := ws.Read(make([]byte, 1))
	if n > 0 {
		t.Fatalf("nothing but pings comes before a wait's end: %d bytes of data", n)
	}
	if err != io.EOF {
		t.Fatalf("the door ends a wait with a close frame, not a broken connection: %v", err)
	}
	code, why = ws.ClosedBy()
	if code == 0 {
		t.Fatal("a close frame that says no code")
	}
	return int(ws.Pings()), code, why
}

func TestAWaitAtTheHubIsPingedAndEndsAsAnOrdinaryEnd(t *testing.T) {
	ping := parkPingEvery
	parkPingEvery = 150 * time.Millisecond
	t.Cleanup(func() { parkPingEvery = ping })
	hp, mac := newOffice(t), newOffice(t)
	tag := relayTag(hp, mac)
	hub, relay := hubDoor(t, tag)
	ask := relay + "?tag=" + tag + "&side=dial&park="

	// The first asks for a long wait: with the second's 2 s, a machine busy building let it go before the second had
	// dialed, and there was nobody to replace (seen in an image's build, 2026-12-30).
	first, err := wire.DialWS(context.Background(), ask+"30", relayDialTimeout)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	// …and it waits there already: a dial returns before the hub has the side, so the two could come in the other order.
	waitFor(t, "the first side to wait at the hub", func() bool { return hub.state(t).Relay.Waiting == 1 })
	began := time.Now()                                                         // before the dial: the door's wait cannot begin earlier
	second, err := wire.DialWS(context.Background(), ask+"2", relayDialTimeout) // twice the test's parkFor
	if err != nil {
		t.Fatal(err)
	}
	defer second.Close()
	_ = first.SetReadDeadline(time.Now().Add(10 * time.Second))
	if _, code, why := frames(t, first.(*wire.Conn)); code != closeReplaced {
		t.Fatalf("the side a newer one replaced is told so (%d), not left to guess: %d %q", closeReplaced, code, why)
	}

	_ = second.SetReadDeadline(time.Now().Add(10 * time.Second))
	pings, code, why := frames(t, second.(*wire.Conn))
	waited := time.Since(began)
	if code != closeNobodyCame || why != errNobodyCame.Error() {
		t.Fatalf("a wait nobody joined ends with the ordinary close (1000, %q): %d %q", errNobodyCame, code, why)
	}
	if waited < 2*parkFor || waited > 2*parkFor+3*time.Second {
		t.Fatalf("the door holds the wait the side asked for (2 s): %s", waited)
	}
	if pings < 5 {
		t.Fatalf("a side that waits is pinged every parkPingEvery: %d pings in %s", pings, waited)
	}
	if st := hub.state(t).Relay; st == nil || st.Waiting != 0 {
		t.Fatalf("nobody waits after the wait ended: %+v", st)
	}
}

func TestASideThatIsGoneIsLetGoAndNeverJoined(t *testing.T) {
	ping := parkPingEvery
	parkPingEvery = 100 * time.Millisecond
	t.Cleanup(func() { parkPingEvery = ping })
	hp, mac := newOffice(t), newOffice(t)
	tag := relayTag(hp, mac)
	hub, relay := hubDoor(t, tag)
	c, err := wire.DialWS(context.Background(), relay+"?tag="+tag+"&side=dial&park=30", relayDialTimeout)
	if err != nil {
		t.Fatal(err)
	}
	waitFor(t, "the side to wait at the hub", func() bool { return hub.state(t).Relay.Waiting == 1 })
	_ = c.Close() // its network dropped it: the hub is told nothing, only its pings can no longer be written
	began := time.Now()
	waitFor(t, "the side that is gone to be let go", func() bool { return hub.state(t).Relay.Waiting == 0 })
	if took := time.Since(began); took > 5*time.Second {
		t.Fatalf("a side that is gone is let go by its pings, not at the end of its 30 s wait: %s", took)
	}
}

func TestTheDoorHoldsWhatASideAsksWithinItsBounds(t *testing.T) {
	for q, want := range map[string]time.Duration{
		"":           parkFor, // every carrier before DGO-2247
		"park=":      parkFor,
		"park=abc":   parkFor,
		"park=0":     parkFor, // never shorter than the ordinary wait
		"park=-5":    parkFor,
		"park=3":     3 * time.Second,
		"park=99999": maxParkFor,
	} {
		r := httptest.NewRequest(http.MethodGet, "/relay?tag=00&side=dial&"+q, nil)
		if got := parkOf(r); got != want {
			t.Errorf("%q: the door holds %s, want %s", q, got, want)
		}
	}
}

// The HP waits at the hub for a MacBook that is away: each wait that ends with nobody doubles the next, up to
// maxParkFor, and `link status` says so. The MacBook comes back: met at once, mid-wait, and the next absence is
// measured from the ordinary wait again.
func TestAPairWhosePeerIsAwayWaitsLongerAndIsMetTheMomentItComes(t *testing.T) {
	most := maxParkFor
	maxParkFor = 4 * parkFor
	t.Cleanup(func() { maxParkFor = most })
	hp, mac, hpPair, macPair := awayPair(t, "", fmt.Sprintf("127.0.0.1:%d", freeTCP(t)))
	_, relay := hubDoor(t, relayTag(hp, mac))
	hpPair.FallbackRelay, macPair.FallbackRelay = relay, relay
	hp.plan(t, "", hpPair)
	mac.plan(t, "", macPair)
	hp.start(t) // the MacBook is away: off the network

	var seen []int64
	waitFor(t, "the waits to grow to maxParkFor", func() bool {
		st := hp.state(t).Pairs["wg5"]
		if n := len(seen); st.ParkS != 0 && (n == 0 || seen[n-1] != st.ParkS) {
			seen = append(seen, st.ParkS)
		}
		return st.ParkS == int64(maxParkFor/time.Second)
	})
	if fmt.Sprint(seen) != "[2 4]" {
		t.Fatalf("each wait that ended with nobody doubles the next, up to maxParkFor (2 s, then 4 s): %v", seen)
	}

	time.Sleep(parkFor) // well inside the HP's 4 s wait
	mac.start(t)
	came := time.Now()
	waitFor(t, "the pair up through the hub", func() bool {
		st := hp.state(t).Pairs["wg5"]
		return st.State == "up" && st.Relayed
	})
	if took := time.Since(came); took > 2*parkFor {
		t.Fatalf("the MacBook is met the moment it comes, not when the HP's long wait ends: %s", took)
	}
	waitFor(t, "Mac → HP", func() bool { return crosses(t, mac, hp, "back from the café") })
	if st := hp.state(t).Pairs["wg5"]; st.ParkS != 0 {
		t.Fatalf("a pair that is up asks no long wait: %+v", st)
	}
	hp.c.mu.Lock()
	p := hp.c.pairs["wg5"]
	hp.c.mu.Unlock()
	p.mu.Lock()
	park := p.park
	p.mu.Unlock()
	if park != 0 {
		t.Fatalf("the peer came: its next absence is measured from the ordinary wait, not %s", park)
	}
}

// vps1 may run an older door than the carriers that wait there. It ends every wait the same way — wire.Conn's Close,
// close 1000 with no reason — whether nobody came (after parkFor) or it let the side go at once (replaced, full).
// A carrier that asks for a longer wait reads the first as the wait that ended and the second as a door that let
// it go, by how long it was held, as before: never a let-go read as «nobody came», redialed at once.
func TestACarrierThatAsksForALongWaitReadsAnOlderDoorRight(t *testing.T) {
	asked := make(chan string, 16)
	var hold atomic.Int64
	hold.Store(int64(parkFor))
	old := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case asked <- r.URL.Query().Get("park"):
		default:
		}
		c, err := wire.AcceptWS(w, r, "198.51.100.9")
		if err != nil {
			return
		}
		time.Sleep(time.Duration(hold.Load())) // the door before DGO-2247: parkFor whatever is asked, or at once
		_ = c.Close()
	}))
	t.Cleanup(old.Close)
	_, mac, _, macPair := awayPair(t, "", "") // the Mac's side: it only waits to be met, so its error is the relay's alone
	macPair.FallbackRelay = "ws" + strings.TrimPrefix(old.URL, "http") + "/relay"
	mac.plan(t, "", macPair)
	mac.start(t)
	waitFor(t, "the carrier to ask the older door for a longer wait", func() bool {
		select {
		case p := <-asked:
			return p == "4"
		default:
			return false
		}
	})
	if st := mac.state(t).Pairs["wg5"]; st.Error != "relay: "+errNobodyCame.Error() {
		t.Fatalf("an older door's end of a wait is still the wait that ended, not a door that let it go: %q", st.Error)
	}

	hold.Store(0) // the older door now lets the side go at once: another connection took its place, or it is full
	waitFor(t, "a quick let-go to read as one", func() bool {
		return strings.Contains(mac.state(t).Pairs["wg5"].Error, "let this side go after")
	})
}

// The path of a side that waits dies without a word — the laptop slept, its network changed — while the door
// still holds the stale half. A door that pings has said so; the side that hears no ping for three of them comes
// again at once (a newer connection of its side replaces the stale one), instead of sitting out its long wait.
func TestASideWhosePathDiesWhileItWaitsComesAgainAtOnce(t *testing.T) {
	ping := parkPingEvery
	parkPingEvery = 100 * time.Millisecond
	t.Cleanup(func() { parkPingEvery = ping })
	came := make(chan time.Time, 16)
	dead := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case came <- time.Now():
		default:
		}
		c, err := wire.AcceptWS(w, r, "198.51.100.9")
		if err != nil {
			return
		}
		_ = c.(*wire.Conn).Ping()     // a door that pings…
		_, _ = io.Copy(io.Discard, c) // …and then nothing reaches the side: its path is gone
	}))
	t.Cleanup(dead.Close)
	_, mac, _, macPair := awayPair(t, "", "")
	macPair.FallbackRelay = "ws" + strings.TrimPrefix(dead.URL, "http") + "/relay"
	mac.plan(t, "", macPair)
	mac.start(t)
	var first time.Time
	select {
	case first = <-came:
	case <-time.After(5 * time.Second):
		t.Fatal("the side never came to the door")
	}
	select {
	case again := <-came:
		if took := again.Sub(first); took > 2*time.Second {
			t.Fatalf("the side comes again soon after three silent pings, not at its wait's end: %s", took)
		}
	case <-time.After(parkFor + relayDialTimeout):
		t.Fatal("the side sat out its whole wait on a path that died")
	}
	waitFor(t, "the pair to say its path went silent", func() bool {
		return strings.Contains(mac.state(t).Pairs["wg5"].Error, "went silent")
	})
}
