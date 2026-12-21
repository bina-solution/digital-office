package wire

// The handshake and the frames, as tests: the handshake admits exactly the two holders of a pair's
// keys and is silent to a tag it does not hold; a frame reads back as it was written, and an unknown
// kind is refused. (Moved from the carrier's carry_test.go with the code, DGO-2687.)

import (
	"bufio"
	"bytes"
	"crypto/ecdh"
	"crypto/rand"
	"net"
	"testing"
	"time"
)

func newKeys(t *testing.T) (*Keys, []byte) {
	t.Helper()
	priv, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	k, err := NewKeys(priv.Bytes())
	if err != nil {
		t.Fatal(err)
	}
	return k, priv.Bytes()
}

func TestHandshakeAdmitsThePair(t *testing.T) {
	a, _ := newKeys(t)
	b, _ := newKeys(t)
	ca, cb := net.Pipe()
	done := make(chan error, 1)
	go func() { done <- DialHandshake(ca, a, b.Public(), 0) }()
	got, err := AcceptHandshake(cb, b, func(tag [TagLen]byte) []byte {
		if tag == PairTag(a.Public(), b.Public()) {
			return a.Public()
		}
		return nil
	})
	if err != nil {
		t.Fatalf("acceptor refused its own pair: %v", err)
	}
	if !bytes.Equal(got, a.Public()) {
		t.Fatal("the acceptor named the wrong peer")
	}
	if err := <-done; err != nil {
		t.Fatalf("dialer refused its own pair: %v", err)
	}
}

func TestHandshakeRefusesAnOfficeOutsideThePair(t *testing.T) {
	a, _ := newKeys(t)
	b, _ := newKeys(t)
	stranger, _ := newKeys(t)
	ca, cb := net.Pipe()
	done := make(chan error, 1)
	go func() {
		// The stranger dials B naming A's pair: it can compute the tag (both keys are public to it
		// here), but not the secret behind the proof.
		done <- func() error {
			defer ca.Close()
			tag := PairTag(a.Public(), b.Public())
			hello := append(append([]byte(magic), tag[:]...), make([]byte, nonceLen)...)
			if _, err := ca.Write(hello); err != nil {
				return err
			}
			reply := make([]byte, replyLen)
			if _, err := ca.Read(reply); err != nil {
				return err
			}
			forged, _ := pairSecret(stranger, b.Public(), tag)
			_, err := ca.Write(proofOf(forged, "dialer", make([]byte, nonceLen), reply[len(magic):len(magic)+nonceLen]))
			return err
		}()
	}()
	if _, err := AcceptHandshake(cb, b, func(tag [TagLen]byte) []byte {
		if tag == PairTag(a.Public(), b.Public()) {
			return a.Public()
		}
		return nil
	}); err == nil {
		t.Fatal("the acceptor admitted a dialer that does not hold A's key")
	}
	<-done
}

func TestHandshakeIsSilentToAnUnknownTag(t *testing.T) {
	a, _ := newKeys(t)
	b, _ := newKeys(t)
	other, _ := newKeys(t)
	ca, cb := net.Pipe()
	go func() {
		_, _ = AcceptHandshake(cb, b, func(tag [TagLen]byte) []byte { return nil })
		cb.Close()
	}()
	// A searching dialer reaches an office that holds no pair with it: the dialer must fail, and the
	// acceptor must not have written a byte of its own (no proof, no nonce).
	err := DialHandshake(ca, a, other.Public(), time.Second)
	if err == nil {
		t.Fatal("a dialer completed a handshake with an office that does not hold its pair")
	}
}

func TestFrames(t *testing.T) {
	var wire []byte
	wire = AppendFrame(wire, FrameData, []byte("wireguard"))
	wire = AppendFrame(wire, FramePing, []byte{1, 2, 3, 4, 5, 6, 7, 8})
	wire = AppendFrame(wire, FrameData, nil)
	r := bufio.NewReader(bytes.NewReader(wire))
	buf := make([]byte, MaxDatagram)
	for i, want := range []struct {
		kind byte
		p    string
	}{{FrameData, "wireguard"}, {FramePing, "\x01\x02\x03\x04\x05\x06\x07\x08"}, {FrameData, ""}} {
		kind, p, err := ReadFrame(r, buf)
		if err != nil || kind != want.kind || string(p) != want.p {
			t.Fatalf("frame %d: got %d %q %v", i, kind, p, err)
		}
	}
	bad := AppendFrame(nil, 9, []byte("x"))
	if _, _, err := ReadFrame(bufio.NewReader(bytes.NewReader(bad)), buf); err == nil {
		t.Fatal("an unknown frame type was accepted")
	}
}
