package wire

// The wire as its spec says it, byte for byte (DGO-2687 S3): the handshake's three messages, a frame, and a
// websocket frame each way — computed here from the spec in wire.go's and ws.go's comments, independently of
// their code, from fixed keys. It was written against the carrier's own copy first and passed there, then
// moved with the code into this package (which the phone's core imports too): a refactor that changes one
// byte on the wire fails it.

import (
	"bufio"
	"bytes"
	"crypto/ecdh"
	"crypto/hmac"
	"crypto/sha256"
	"io"
	"net"
	"sync"
	"testing"
)

// recorder keeps every byte its side wrote.
type recorder struct {
	net.Conn
	mu  sync.Mutex
	out bytes.Buffer
}

func (r *recorder) Write(p []byte) (int, error) {
	r.mu.Lock()
	r.out.Write(p)
	r.mu.Unlock()
	return r.Conn.Write(p)
}

func (r *recorder) wrote() []byte {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]byte(nil), r.out.Bytes()...)
}

func specKey(t *testing.T, seed string) (*ecdh.PrivateKey, []byte) {
	t.Helper()
	s := sha256.Sum256([]byte(seed))
	priv, err := ecdh.X25519().NewPrivateKey(s[:])
	if err != nil {
		t.Fatal(err)
	}
	return priv, priv.PublicKey().Bytes()
}

func specMAC(key []byte, parts ...[]byte) []byte {
	m := hmac.New(sha256.New, key)
	for _, p := range parts {
		m.Write(p)
	}
	return m.Sum(nil)
}

func TestTheHandshakeIsTheSpecByteForByte(t *testing.T) {
	dPriv, dPub := specKey(t, "the dialing office")
	aPriv, aPub := specKey(t, "the accepting office")
	dk, err := NewKeys(dPriv.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	ak, err := NewKeys(aPriv.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	p1, p2 := net.Pipe()
	dc, ac := &recorder{Conn: p1}, &recorder{Conn: p2}
	done := make(chan error, 1)
	go func() { done <- DialHandshake(dc, dk, aPub, 0) }()
	peer, err := AcceptHandshake(ac, ak, func(tag [32]byte) []byte { return dPub })
	if err != nil || !bytes.Equal(peer, dPub) {
		t.Fatalf("accept: %v", err)
	}
	if err := <-done; err != nil {
		t.Fatalf("dial: %v", err)
	}

	// tag = SHA-256("dgo-carry/1 tag\0" | dialer key | acceptor key)
	tag := sha256.Sum256(append(append([]byte("dgo-carry/1 tag\x00"), dPub...), aPub...))
	// k = HMAC(X25519 agreement, "dgo-carry/1 key\0" | tag)
	pk, _ := ecdh.X25519().NewPublicKey(aPub)
	shared, _ := dPriv.ECDH(pk)
	k := specMAC(shared, []byte("dgo-carry/1 key\x00"), tag[:])

	d, a := dc.wrote(), ac.wrote()
	// dialer → acceptor: "DGOCARR1" | tag | nonce_d (32), then HMAC(k, "dialer\0" | nonce_d | nonce_a)
	if len(d) != 8+32+32+32 || string(d[:8]) != "DGOCARR1" || !bytes.Equal(d[8:40], tag[:]) {
		t.Fatalf("the dialer's hello is not the spec's: % x", d)
	}
	nd := d[40:72]
	// acceptor → dialer: "DGOCARR1" | nonce_a (32) | HMAC(k, "acceptor\0" | nonce_d | nonce_a)
	if len(a) != 8+32+32 || string(a[:8]) != "DGOCARR1" {
		t.Fatalf("the acceptor's reply is not the spec's: % x", a)
	}
	na := a[8:40]
	if !bytes.Equal(a[40:], specMAC(k, []byte("acceptor\x00"), nd, na)) {
		t.Fatal("the acceptor's proof is not HMAC(k, \"acceptor\\0\" | nonce_d | nonce_a)")
	}
	if !bytes.Equal(d[72:], specMAC(k, []byte("dialer\x00"), nd, na)) {
		t.Fatal("the dialer's proof is not HMAC(k, \"dialer\\0\" | nonce_d | nonce_a)")
	}
}

func TestAFrameIsTheSpecByteForByte(t *testing.T) {
	// type | length (2 bytes, big-endian) | payload — DATA 1, PING 2, PONG 3
	for _, c := range []struct {
		kind byte
		p    []byte
		want []byte
	}{
		{FrameData, []byte("wg"), []byte{1, 0, 2, 'w', 'g'}},
		{FramePing, []byte{9}, []byte{2, 0, 1, 9}},
		{FramePong, nil, []byte{3, 0, 0}},
		{FrameData, bytes.Repeat([]byte{7}, 300), append([]byte{1, 1, 44}, bytes.Repeat([]byte{7}, 300)...)},
	} {
		if got := AppendFrame(nil, c.kind, c.p); !bytes.Equal(got, c.want) {
			t.Fatalf("frame %d of %d bytes: % x", c.kind, len(c.p), got)
		}
	}
}

func TestAWebsocketFrameIsTheSpecByteForByte(t *testing.T) {
	// a server's binary frame: FIN|binary (0x82), its length unmasked (§5.2)
	for _, c := range []struct {
		n    int
		head []byte
	}{{3, []byte{0x82, 3}}, {200, []byte{0x82, 126, 0, 200}}, {70000, []byte{0x82, 127, 0, 0, 0, 0, 0, 1, 0x11, 0x70}}} {
		p := bytes.Repeat([]byte{'x'}, c.n)
		a, b := net.Pipe()
		server := &Conn{Conn: a, r: bufio.NewReader(a), client: false}
		go func() { _, _ = server.Write(p) }()
		got := make([]byte, len(c.head)+c.n)
		if _, err := io.ReadFull(b, got); err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(got[:len(c.head)], c.head) || !bytes.Equal(got[len(c.head):], p) {
			t.Fatalf("a server's frame of %d bytes: % x…", c.n, got[:len(c.head)])
		}
		a.Close()
		b.Close()
	}
	// a client's: the mask bit, a 4-byte key, the payload XORed with it (§5.3)
	a, b := net.Pipe()
	defer a.Close()
	defer b.Close()
	client := &Conn{Conn: a, r: bufio.NewReader(a), client: true}
	go func() { _, _ = client.Write([]byte("abc")) }()
	got := make([]byte, 2+4+3)
	if _, err := io.ReadFull(b, got); err != nil {
		t.Fatal(err)
	}
	if got[0] != 0x82 || got[1] != 0x80|3 {
		t.Fatalf("a client's frame head: % x", got[:2])
	}
	for i := 0; i < 3; i++ {
		got[6+i] ^= got[2+i&3]
	}
	if string(got[6:]) != "abc" {
		t.Fatalf("a client's payload unmasked: %q", got[6:])
	}
}
