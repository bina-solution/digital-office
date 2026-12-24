// Package tunnel is a pair's tunnel inside this process, for an office that has no kernel WireGuard and no tun
// device to give it: the phone (DGO-2687 S3, DGO-3686).
//
// Every other office runs a pair as a kernel interface (wg<slot>, dgo-net) with a carrier beside it that moves
// the interface's datagrams over TCP or over the host's HTTPS door (apps/dgo-extend/carrier). Here both live in
// the core: WireGuard is wireguard-go, its interface is a network stack in user space (gVisor's netstack), and
// its datagrams are framed on the pair's door exactly as a carrier frames them (carrier/wire). The host's side
// is therefore unchanged and nothing new crosses the wire.
//
// NOT A VPN. Android's VpnService would route the phone's own traffic, ask the person for a system permission
// and show a key icon for as long as it runs. Nothing of the phone's is routed here: only the core's own dials
// (an app of the herd) and listeners (what this office gives) use the stack, and only the pair's other side is
// on it — the peer's AllowedIPs is its one address, as net.py renders it for every pair.
package tunnel

import (
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.zx2c4.com/wireguard/device"
	"golang.zx2c4.com/wireguard/tun/netstack"

	"github.com/bina-solution/digital-office/apps/dgo-extend/carrier/wire"
)

// MTU is the interface's, the one wg-quick gives a kernel pair: both ends then offer the same TCP segment size.
const MTU = 1420

// keepalive is WireGuard's PersistentKeepalive of the side that dials (net.py): the host's carrier forgets a
// pair it has not heard for 35 s, and a joiner behind NAT is reachable only while it speaks.
const keepalive = 25

// freshFor is how long a handshake says the tunnel is up. WireGuard makes a new one every two minutes while
// anything moves, and with the keepalive something always does; past three, the keys of the last one are dead.
const freshFor = 180 * time.Second

// Config is one pair, as the join wrote it (join.Joiner.Records).
type Config struct {
	Private []byte // this office's WireGuard private key, 32 bytes
	Peer    []byte // the other office's WireGuard public key, 32 bytes
	Slot    int    // the pair's /24 is 10.79.<slot>.0
	Side    int    // this office's address in it: 1 the host, 2 the joiner
	Door    string // wss://<link host>/carry — where the pair's datagrams are carried
	Logf    func(string, ...any)
	// Connect opens the pair's carried connection, already proved; nil dials Door. A test gives its own.
	Connect func(context.Context) (net.Conn, error)
}

// Tunnel is a pair that is up: an address on its /24, a way to dial the other side and to listen for it.
type Tunnel struct {
	c          Config
	self, peer netip.Addr
	dev        *device.Device
	stack      *netstack.Net
	bind       *bind
	cancel     context.CancelFunc
	done       chan struct{}

	mu     sync.Mutex
	closed bool
	sess   *session
	since  time.Time
	err    string
}

// Up brings the pair up and starts carrying it. It returns at once: the door is dialed, and dialed again for
// as long as the tunnel stands, behind it — Status says where that is.
func Up(c Config) (*Tunnel, error) {
	if len(c.Private) != 32 || len(c.Peer) != 32 {
		return nil, errors.New("a pair's WireGuard keys are 32 bytes each")
	}
	if c.Slot < 1 || c.Slot > 254 || (c.Side != 1 && c.Side != 2) {
		return nil, fmt.Errorf("slot %d side %d is no address of a pair (10.79.<1-254>.<1|2>)", c.Slot, c.Side)
	}
	if c.Logf == nil {
		c.Logf = func(string, ...any) {}
	}
	if c.Connect == nil {
		keys, err := wire.NewKeys(c.Private)
		if err != nil {
			return nil, err
		}
		door, peer := c.Door, c.Peer
		c.Connect = func(ctx context.Context) (net.Conn, error) {
			conn, err := wire.DialWS(ctx, door, dialTimeout)
			if err != nil {
				return nil, err
			}
			// a tunnel that is closed does not wait for a door that holds the handshake: Close ends the context
			stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
			err = wire.DialHandshake(conn, keys, peer, 0)
			if !stop() {
				return nil, ctx.Err()
			}
			if err != nil {
				_ = conn.Close()
				return nil, fmt.Errorf("%s answered but does not hold this pair (%v)", door, err)
			}
			return conn, nil
		}
	}
	t := &Tunnel{c: c, done: make(chan struct{}),
		self: netip.AddrFrom4([4]byte{10, 79, byte(c.Slot), byte(c.Side)}),
		peer: netip.AddrFrom4([4]byte{10, 79, byte(c.Slot), byte(3 - c.Side)})}
	iface, stack, err := netstack.CreateNetTUN([]netip.Addr{t.self}, nil, MTU)
	if err != nil {
		return nil, fmt.Errorf("the tunnel's network stack: %w", err)
	}
	t.stack, t.bind = stack, newBind(t.send)
	t.dev = device.NewDevice(iface, t.bind, &device.Logger{
		Verbosef: func(string, ...any) {},
		Errorf:   func(f string, a ...any) { c.Logf("tunnel %s: "+f, append([]any{t.self}, a...)...) },
	})
	// The endpoint is a word, not an address: this bind has one way out, the door (bind.ParseEndpoint).
	conf := fmt.Sprintf("private_key=%s\npublic_key=%s\nendpoint=door\nallowed_ip=%s/32\npersistent_keepalive_interval=%d\n",
		hex.EncodeToString(c.Private), hex.EncodeToString(c.Peer), t.peer, keepalive)
	if err := t.dev.IpcSet(conf); err != nil {
		t.dev.Close()
		return nil, fmt.Errorf("the tunnel's keys: %w", err)
	}
	if err := t.dev.Up(); err != nil {
		t.dev.Close()
		return nil, fmt.Errorf("the tunnel did not come up: %w", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	t.cancel = cancel
	go t.carry(ctx)
	return t, nil
}

// Self is this office's address on the pair, and Peer the other side's.
func (t *Tunnel) Self() netip.Addr { return t.self }
func (t *Tunnel) Peer() netip.Addr { return t.peer }

// DialContext opens a TCP connection through the tunnel to host:port — the other side's address, the only one
// that answers on it.
func (t *Tunnel) DialContext(ctx context.Context, _, addr string) (net.Conn, error) {
	to, err := netip.ParseAddrPort(addr)
	if err != nil {
		return nil, fmt.Errorf("%s is not an address on the tunnel: %w", addr, err)
	}
	c, err := t.stack.DialContextTCPAddrPort(ctx, to)
	if err != nil {
		return nil, err // never the stack's nil pointer inside a net.Conn: a caller that asks «is there one» would be told yes
	}
	return c, nil
}

// Listen takes TCP connections on this office's tunnel address. Whatever arrives came from the pair's other
// side: WireGuard dropped everything else before the stack saw it.
func (t *Tunnel) Listen(port int) (net.Listener, error) {
	if port < 1 || port > 65535 {
		return nil, fmt.Errorf("%d is not a port", port)
	}
	return t.stack.ListenTCPAddrPort(netip.AddrPortFrom(t.self, uint16(port)))
}

// Close takes the pair down: the door's connection, the interface and its stack.
func (t *Tunnel) Close() {
	t.mu.Lock()
	if t.closed {
		t.mu.Unlock()
		return
	}
	t.closed = true
	s := t.sess
	t.mu.Unlock()
	t.cancel()
	if s != nil {
		s.close()
	}
	<-t.done
	t.dev.Close()
}

// Status is where the pair stands, read now.
type Status struct {
	Self      string  `json:"self"`
	Peer      string  `json:"peer"`
	Door      string  `json:"door,omitempty"`
	Carried   bool    `json:"carried"`             // the door holds the pair's connection
	Since     int64   `json:"since,omitempty"`     // …since then (unix seconds)
	RTT       float64 `json:"rtt_ms,omitempty"`    // the door's last answer to a ping
	Error     string  `json:"error,omitempty"`     // why the door does not hold it
	Handshake int64   `json:"handshake,omitempty"` // WireGuard's last handshake with the other side (unix seconds)
	Up        bool    `json:"up"`                  // carried, and a handshake younger than three minutes
	Rx        uint64  `json:"rx"`
	Tx        uint64  `json:"tx"`
}

// Status reads the door's connection and WireGuard's own counters. Up is the only word that means the other
// side answers: a record on disk, or a connection to the door, is not a tunnel.
func (t *Tunnel) Status() Status {
	st := Status{Self: t.self.String(), Peer: t.peer.String(), Door: t.c.Door}
	t.mu.Lock()
	if t.sess != nil {
		st.Carried, st.Since = true, t.since.Unix()
		st.RTT = float64(t.sess.rtt.Load()) / 1e6
	}
	st.Error = t.err
	t.mu.Unlock()
	if doc, err := t.dev.IpcGet(); err == nil {
		for _, line := range strings.Split(doc, "\n") {
			k, v, _ := strings.Cut(line, "=")
			n, _ := strconv.ParseUint(v, 10, 64)
			switch k {
			case "last_handshake_time_sec":
				st.Handshake = int64(n)
			case "rx_bytes":
				st.Rx = n
			case "tx_bytes":
				st.Tx = n
			}
		}
	}
	st.Up = st.Carried && st.Handshake > 0 && time.Since(time.Unix(st.Handshake, 0)) < freshFor
	return st
}
