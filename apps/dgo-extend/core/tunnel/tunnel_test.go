package tunnel

import (
	"context"
	"crypto/ecdh"
	"crypto/rand"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/carrier/wire"
)

func TestMain(m *testing.M) {
	minWait = 50 * time.Millisecond // a test does not wait two seconds for a redial
	m.Run()
}

func keypair(t *testing.T) (private, public []byte) {
	t.Helper()
	k, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return k.Bytes(), k.PublicKey().Bytes()
}

// pairDoor is a host office's door as its carrier answers it (carrier/door.go): a websocket upgrade, the pair
// proved by its two keys, and the connection handed to the host's side of the pair.
type pairDoor struct {
	*httptest.Server
	accepted chan net.Conn
	mu       sync.Mutex
	held     []net.Conn
}

func newDoor(t *testing.T, hostPrivate, hostPublic, joinerPublic []byte) *pairDoor {
	t.Helper()
	keys, err := wire.NewKeys(hostPrivate)
	if err != nil {
		t.Fatal(err)
	}
	d := &pairDoor{accepted: make(chan net.Conn, 8)}
	want := wire.PairTag(joinerPublic, hostPublic)
	d.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := wire.AcceptWS(w, r, r.RemoteAddr)
		if err != nil {
			return
		}
		if _, err := wire.AcceptHandshake(c, keys, func(tag [wire.TagLen]byte) []byte {
			if tag == want {
				return joinerPublic
			}
			return nil
		}); err != nil {
			_ = c.Close()
			return
		}
		d.mu.Lock()
		d.held = append(d.held, c)
		d.mu.Unlock()
		d.accepted <- c
	}))
	t.Cleanup(d.Close)
	return d
}

func (d *pairDoor) address() string { return "ws" + strings.TrimPrefix(d.URL, "http") + "/carry" }

// take is the host's side of the pair: whatever the door accepted for it.
func (d *pairDoor) take(ctx context.Context) (net.Conn, error) {
	select {
	case c := <-d.accepted:
		return c, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

func up(t *testing.T, c Config) *Tunnel {
	t.Helper()
	c.Logf = t.Logf
	tun, err := Up(c)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(tun.Close)
	return tun
}

func serve(t *testing.T, tun *Tunnel, port int, says string) {
	t.Helper()
	ln, err := tun.Listen(port)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = io.WriteString(w, says) })}
	go func() { _ = srv.Serve(ln) }()
	t.Cleanup(func() { _ = srv.Close() })
}

func get(tun *Tunnel, url string, within time.Duration) (string, error) {
	c := &http.Client{Transport: &http.Transport{DialContext: tun.DialContext, DisableKeepAlives: true}, Timeout: within}
	res, err := c.Get(url)
	if err != nil {
		return "", err
	}
	defer res.Body.Close()
	body, err := io.ReadAll(res.Body)
	return string(body), err
}

func mustGet(t *testing.T, tun *Tunnel, url, want string) {
	t.Helper()
	got, err := get(tun, url, 30*time.Second)
	if err != nil || got != want {
		t.Fatalf("GET %s through %s: %q, %v — want %q", url, tun.Self(), got, err, want)
	}
}

func eventually(t *testing.T, within time.Duration, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(within); time.Now().Before(end); time.Sleep(20 * time.Millisecond) {
		if ok() {
			return
		}
	}
	t.Fatalf("not within %s: %s", within, what)
}

// A joiner (the phone) and its host, each with WireGuard and a stack in the test's process, the pair carried
// by the host's door: an app of the host is read from the phone, and the phone's own app from the host.
func TestAPairIsCarriedBothWays(t *testing.T) {
	hostPrivate, hostPublic := keypair(t)
	joinerPrivate, joinerPublic := keypair(t)
	d := newDoor(t, hostPrivate, hostPublic, joinerPublic)
	host := up(t, Config{Private: hostPrivate, Peer: joinerPublic, Slot: 7, Side: 1, Connect: d.take})
	phone := up(t, Config{Private: joinerPrivate, Peer: hostPublic, Slot: 7, Side: 2, Door: d.address()})
	if host.Self().String() != "10.79.7.1" || phone.Self().String() != "10.79.7.2" || phone.Peer() != host.Self() {
		t.Fatalf("addresses: host %s, phone %s peer %s", host.Self(), phone.Self(), phone.Peer())
	}
	if st := phone.Status(); st.Up {
		t.Fatalf("up before a handshake: %+v", st)
	}

	serve(t, host, 8983, "the host's catalog")
	mustGet(t, phone, "http://10.79.7.1:8983/api/link/catalog", "the host's catalog")
	serve(t, phone, 8990, "the phone's own app")
	mustGet(t, host, "http://10.79.7.2:8990/api/status", "the phone's own app")

	st := phone.Status()
	if !st.Up || !st.Carried || st.Handshake == 0 || st.Rx == 0 || st.Tx == 0 || st.Error != "" || st.Door != d.address() {
		t.Fatalf("the phone's status after traffic both ways: %+v", st)
	}
	eventually(t, 5*time.Second, "the host's side says up too", func() bool { return host.Status().Up })
}

// The door's connection ends — the phone changed networks, the host's carrier restarted — and the pair is
// carried again without anybody asking: the same keys, the same addresses, the next request answered.
func TestAConnectionThatEndsIsDialedAgain(t *testing.T) {
	hostPrivate, hostPublic := keypair(t)
	joinerPrivate, joinerPublic := keypair(t)
	d := newDoor(t, hostPrivate, hostPublic, joinerPublic)
	host := up(t, Config{Private: hostPrivate, Peer: joinerPublic, Slot: 9, Side: 1, Connect: d.take})
	phone := up(t, Config{Private: joinerPrivate, Peer: hostPublic, Slot: 9, Side: 2, Door: d.address()})
	serve(t, host, 8983, "first")
	mustGet(t, phone, "http://10.79.9.1:8983/", "first")
	since := phone.Status().Since

	d.mu.Lock()
	for _, c := range d.held {
		_ = c.Close()
	}
	n := len(d.held)
	d.mu.Unlock()
	eventually(t, 10*time.Second, "the door accepted the pair again", func() bool {
		d.mu.Lock()
		defer d.mu.Unlock()
		return len(d.held) > n
	})
	mustGet(t, phone, "http://10.79.9.1:8983/", "first")
	if st := phone.Status(); !st.Up || st.Since < since {
		t.Fatalf("after the redial: %+v", st)
	}
}

// Another office's key at the same door: the door does not hold that pair, nothing is carried, and the status
// says why — it never says up.
func TestAKeyTheDoorDoesNotHoldIsNotCarried(t *testing.T) {
	hostPrivate, hostPublic := keypair(t)
	_, joinerPublic := keypair(t)
	strangerPrivate, _ := keypair(t)
	d := newDoor(t, hostPrivate, hostPublic, joinerPublic)
	host := up(t, Config{Private: hostPrivate, Peer: joinerPublic, Slot: 3, Side: 1, Connect: d.take})
	serve(t, host, 8983, "the host's catalog")
	stranger := up(t, Config{Private: strangerPrivate, Peer: hostPublic, Slot: 3, Side: 2, Door: d.address()})
	eventually(t, 10*time.Second, "the refusal is in the status", func() bool {
		return strings.Contains(stranger.Status().Error, "does not hold this pair")
	})
	if got, err := get(stranger, "http://10.79.3.1:8983/", 1500*time.Millisecond); err == nil {
		t.Fatalf("a stranger read the host: %q", got)
	}
	if st := stranger.Status(); st.Up || st.Carried || st.Handshake != 0 {
		t.Fatalf("a pair the door refused: %+v", st)
	}
}

// A door that is not there: the tunnel stands, says so, and is closed without waiting for anything.
func TestADoorThatDoesNotAnswer(t *testing.T) {
	private, _ := keypair(t)
	_, peer := keypair(t)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	gone := "ws://" + ln.Addr().String() + "/carry"
	_ = ln.Close()
	tun, err := Up(Config{Private: private, Peer: peer, Slot: 5, Side: 2, Door: gone})
	if err != nil {
		t.Fatal(err)
	}
	eventually(t, 10*time.Second, "the failed dial is in the status", func() bool { return tun.Status().Error != "" })
	closed := make(chan struct{})
	go func() { tun.Close(); tun.Close(); close(closed) }()
	select {
	case <-closed:
	case <-time.After(10 * time.Second):
		t.Fatal("Close waited on a door that does not answer")
	}
}

func TestWhatIsNotAPairIsRefused(t *testing.T) {
	private, public := keypair(t)
	for name, c := range map[string]Config{
		"a short private key": {Private: private[:31], Peer: public, Slot: 2, Side: 2, Door: "wss://x/carry"},
		"no peer key":         {Private: private, Slot: 2, Side: 2, Door: "wss://x/carry"},
		"slot 0":              {Private: private, Peer: public, Slot: 0, Side: 2, Door: "wss://x/carry"},
		"slot 255":            {Private: private, Peer: public, Slot: 255, Side: 2, Door: "wss://x/carry"},
		"side 3":              {Private: private, Peer: public, Slot: 2, Side: 3, Door: "wss://x/carry"},
	} {
		if tun, err := Up(c); err == nil {
			tun.Close()
			t.Errorf("%s: a tunnel came up", name)
		}
	}
}
