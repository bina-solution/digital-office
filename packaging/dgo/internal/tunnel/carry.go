package tunnel

// carry.go — the pair's connection to its door, and WireGuard's way onto it.
//
// What a carrier does between a kernel interface's UDP socket and the door (carrier/carry.go), this does between
// wireguard-go and the door, with no socket in between: the device's Bind IS the carried connection. The frames,
// the ping every ten seconds and the silence that ends a connection are the carrier's, because the other end is
// one.
//
// A DATAGRAM NEVER WAITS. WireGuard is built for a path that drops packets and sends again what matters. A
// datagram that finds no connection, or a connection whose queue is full, is dropped.

import (
	"bufio"
	"context"
	"encoding/binary"
	"errors"
	"net"
	"net/netip"
	"sync"
	"sync/atomic"
	"time"

	"golang.zx2c4.com/wireguard/conn"

	"github.com/bina-solution/digital-office/apps/dgo-extend/carrier/wire"
)

var (
	pingEvery   = 10 * time.Second
	deadAfter   = 35 * time.Second // the carrier's: three pings and then some
	dialTimeout = 20 * time.Second // a proxy, TLS and the upgrade, on a phone's network
	minWait     = 2 * time.Second
	maxWait     = time.Minute
	settled     = 30 * time.Second // a connection that lasted this long was a connection: the next wait starts over
	queue       = 512
)

// session is one connection to the door, proved for this pair.
type session struct {
	conn   net.Conn
	out    chan []byte
	done   chan struct{}
	once   sync.Once
	lastRx atomic.Int64
	rtt    atomic.Int64 // nanoseconds
}

func newSession(c net.Conn) *session {
	s := &session{conn: c, out: make(chan []byte, queue), done: make(chan struct{})}
	s.lastRx.Store(time.Now().UnixNano())
	if tc := wire.TCPOf(c); tc != nil {
		_ = tc.SetNoDelay(true)
		_ = tc.SetKeepAlive(true)
		_ = tc.SetKeepAlivePeriod(15 * time.Second)
	}
	return s
}

func (s *session) close() {
	s.once.Do(func() {
		close(s.done)
		_ = s.conn.Close()
	})
}

// send queues one frame and says whether it was queued.
func (s *session) send(kind byte, payload []byte) bool {
	f := wire.AppendFrame(make([]byte, 0, wire.FrameHeadLen+len(payload)), kind, payload)
	select {
	case <-s.done:
		return false
	default:
	}
	select {
	case s.out <- f:
		return true
	default:
		return false
	}
}

func (s *session) writeLoop() {
	w := bufio.NewWriterSize(s.conn, 64<<10)
	for {
		select {
		case <-s.done:
			return
		case f := <-s.out:
			// The deadline is each frame's own: a burst that keeps the queue full for longer than one timeout — a
			// screenshot leaving on a slow uplink — is a door that works, not one that stopped taking bytes.
			_ = s.conn.SetWriteDeadline(time.Now().Add(wire.WriteTimeout))
			_, _ = w.Write(f)
			for more := true; more; { // whatever else is queued leaves with it: one flush a burst
				select {
				case g := <-s.out:
					_ = s.conn.SetWriteDeadline(time.Now().Add(wire.WriteTimeout))
					_, _ = w.Write(g)
				default:
					more = false
				}
			}
			_ = s.conn.SetWriteDeadline(time.Now().Add(wire.WriteTimeout))
			if err := w.Flush(); err != nil {
				s.close()
				return
			}
		}
	}
}

// readLoop hands every datagram the door carries here to deliver, until the connection ends.
func (s *session) readLoop(deliver func([]byte)) {
	r := bufio.NewReaderSize(s.conn, 64<<10)
	buf := make([]byte, wire.MaxDatagram)
	for {
		kind, p, err := wire.ReadFrame(r, buf)
		if err != nil {
			s.close()
			return
		}
		s.lastRx.Store(time.Now().UnixNano())
		switch kind {
		case wire.FrameData:
			deliver(p)
		case wire.FramePing:
			s.send(wire.FramePong, p)
		case wire.FramePong:
			if len(p) == 8 {
				s.rtt.Store(time.Now().UnixNano() - int64(binary.BigEndian.Uint64(p)))
			}
		}
	}
}

func (s *session) keepalive() {
	t := time.NewTicker(pingEvery)
	defer t.Stop()
	for {
		select {
		case <-s.done:
			return
		case <-t.C:
			if time.Since(time.Unix(0, s.lastRx.Load())) > deadAfter {
				s.close()
				return
			}
			var b [8]byte
			binary.BigEndian.PutUint64(b[:], uint64(time.Now().UnixNano()))
			s.send(wire.FramePing, b[:])
		}
	}
}

// carry keeps the pair on its door for as long as the tunnel stands: dial, pump until the connection ends,
// wait, dial again. The wait doubles while the door does not hold the pair and starts over once it did.
func (t *Tunnel) carry(ctx context.Context) {
	defer close(t.done)
	wait := minWait
	for ctx.Err() == nil {
		c, err := t.c.Connect(ctx)
		if err == nil {
			s := newSession(c)
			if !t.attach(s) {
				s.close()
				return
			}
			t.c.Logf("tunnel %s: carried by %s", t.self, c.RemoteAddr())
			go s.writeLoop()
			go s.keepalive()
			began := time.Now()
			s.readLoop(t.bind.deliver)
			if time.Since(began) >= settled {
				wait = minWait
			}
			err = errors.New("the door's connection ended")
		}
		if ctx.Err() != nil {
			return
		}
		t.detach(err)
		select {
		case <-ctx.Done():
			return
		case <-time.After(wait):
		}
		if wait *= 2; wait > maxWait {
			wait = maxWait
		}
	}
}

func (t *Tunnel) attach(s *session) bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.closed {
		return false
	}
	t.sess, t.since, t.err = s, time.Now(), ""
	return true
}

func (t *Tunnel) detach(err error) {
	t.mu.Lock()
	was := t.err
	t.sess, t.err = nil, err.Error()
	t.mu.Unlock()
	if was != err.Error() { // a door that stays shut is said once, not at every dial
		t.c.Logf("tunnel %s: not carried — %v", t.self, err)
	}
}

// send is the device's way out: one datagram onto the door's connection, or dropped.
func (t *Tunnel) send(d []byte) bool {
	t.mu.Lock()
	s := t.sess
	t.mu.Unlock()
	return s != nil && s.send(wire.FrameData, d)
}

// bind is wireguard-go's socket, with the door where the UDP socket would be.
type bind struct {
	mu     sync.Mutex
	closed chan struct{} // non-nil while open; closing it ends that opening's receive
	in     chan []byte
	out    func([]byte) bool
}

func newBind(out func([]byte) bool) *bind { return &bind{in: make(chan []byte, queue), out: out} }

// deliver takes one datagram off the door. The buffer is the reader's, so it is copied.
func (b *bind) deliver(d []byte) {
	select {
	case b.in <- append([]byte(nil), d...):
	default:
	}
}

func (b *bind) Open(port uint16) ([]conn.ReceiveFunc, uint16, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.closed != nil {
		return nil, 0, conn.ErrBindAlreadyOpen
	}
	closed := make(chan struct{})
	b.closed = closed
	receive := func(packets [][]byte, sizes []int, eps []conn.Endpoint) (int, error) {
		select {
		case <-closed:
			return 0, net.ErrClosed
		case d := <-b.in:
			sizes[0], eps[0] = copy(packets[0], d), theDoor
			return 1, nil
		}
	}
	return []conn.ReceiveFunc{receive}, port, nil
}

func (b *bind) Close() error {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.closed != nil {
		close(b.closed)
		b.closed = nil
	}
	return nil
}

func (b *bind) SetMark(uint32) error { return nil }

func (b *bind) Send(bufs [][]byte, _ conn.Endpoint) error {
	for _, d := range bufs {
		b.out(d)
	}
	return nil
}

func (b *bind) ParseEndpoint(string) (conn.Endpoint, error) { return theDoor, nil }

func (b *bind) BatchSize() int { return 1 }

// door is the one endpoint there is. WireGuard keeps an endpoint to know where a peer was last heard from and
// to bind a cookie to a sender; here both are the door, always.
type door struct{}

var (
	theDoor      conn.Endpoint = door{}
	doorAddr                   = netip.AddrPortFrom(netip.AddrFrom4([4]byte{127, 0, 0, 1}), 1)
	doorBytes, _               = doorAddr.MarshalBinary()
)

func (door) ClearSrc()           {}
func (door) SrcToString() string { return "" }
func (door) DstToString() string { return "door" }
func (door) DstToBytes() []byte  { return doorBytes }
func (door) DstIP() netip.Addr   { return doorAddr.Addr() }
func (door) SrcIP() netip.Addr   { return netip.Addr{} }
