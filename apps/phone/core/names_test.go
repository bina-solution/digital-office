package phone

import (
	"context"
	"net"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// nameServer answers every A question with 10.1.2.3 and every other question with no record: enough of DNS
// for a lookup to end.
func nameServer(t *testing.T) string {
	t.Helper()
	pc, err := net.ListenPacket("udp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { pc.Close() })
	go func() {
		buf := make([]byte, 1500)
		for {
			n, from, err := pc.ReadFrom(buf)
			if err != nil {
				return
			}
			q := buf[:n]
			if n < 17 {
				continue
			}
			end := 12
			for end < n && q[end] != 0 {
				end += int(q[end]) + 1
			}
			end += 5 // the name's last byte, its type and its class
			if end > n {
				continue
			}
			a := append([]byte(nil), q[:end]...)
			a[2], a[3] = 0x81, 0x80 // an answer, recursion available, no error
			a[6], a[7], a[8], a[9], a[10], a[11] = 0, 0, 0, 0, 0, 0
			if q[end-4] == 0 && q[end-3] == 1 { // type A
				a[7] = 1
				a = append(a, 0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 10, 1, 2, 3)
			}
			_, _ = pc.WriteTo(a, from)
		}
	}()
	_, port, _ := net.SplitHostPort(pc.LocalAddr().String())
	return port
}

func TestANameIsLookedUpAtTheServersTheAppNames(t *testing.T) {
	old := namePort
	namePort = nameServer(t)
	t.Cleanup(func() { namePort = old })
	a, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) {
		if req["op"] != "net.dns" {
			t.Errorf("the app was asked %v", req)
		}
		return map[string]any{"ok": true, "servers": []any{"127.0.0.1"}}, nil
	})
	r := Resolver(sock)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	for _, name := range []string{"link.office.example", "console.office.example"} {
		got, err := r.LookupHost(ctx, name)
		if err != nil || len(got) != 1 || got[0] != "10.1.2.3" {
			t.Fatalf("%s: %v, %v", name, got, err)
		}
	}
	if n := a.count(); n != 1 {
		t.Fatalf("the app was asked %d times for two lookups in a row — its answer holds a few seconds", n)
	}
}

// The network's first name server does not answer (127.0.0.2 here: nothing listens there): the second does. A
// datagram dial never fails, so starting at the first server on every try asked the dead one every time. Go
// tries a lookup again by itself — on this machine's own settings, whatever they are — and the next try, and
// the next lookup, start at the server that has not just failed.
func TestANameServerThatDoesNotAnswerIsPassedOver(t *testing.T) {
	old := namePort
	namePort = nameServer(t)
	t.Cleanup(func() { namePort = old })
	_, sock := newApp(t, func(map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "servers": []any{"127.0.0.2", "127.0.0.1"}}, nil
	})
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	r := Resolver(sock)
	// the first lookup may spend all its tries finding out (a machine whose resolver tries once); the second
	// must not ask the dead server first
	_, _ = r.LookupHost(ctx, "link.office.example")
	began := time.Now()
	got, err := r.LookupHost(ctx, "console.office.example")
	if err != nil || len(got) != 1 || got[0] != "10.1.2.3" {
		t.Fatalf("the second name server was not asked: %v, %v", got, err)
	}
	if took := time.Since(began); took > 3*time.Second {
		t.Fatalf("the lookup took %v: the server that does not answer was asked first again", took)
	}
}

// A name server that answers «I cannot» fails no read, so nothing marks it: Go moves on to its own second
// server — with no resolv.conf that is the loopback's «::1» — and that ask starts at the phone's second one.
func TestGosSecondAskStartsAtTheSecondNameServer(t *testing.T) {
	old := namePort
	namePort = nameServer(t)
	t.Cleanup(func() { namePort = old })
	_, sock := newApp(t, func(map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "servers": []any{"127.0.0.1", "127.0.0.3"}}, nil
	})
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	r := Resolver(sock)
	for asks, want := range map[string]string{"127.0.0.1:53": "127.0.0.1", "[::1]:53": "127.0.0.3", "192.0.2.1:53": "127.0.0.1"} {
		c, err := r.Dial(ctx, "udp", asks)
		if err != nil {
			t.Fatalf("asked as %s: %v", asks, err)
		}
		host, _, _ := net.SplitHostPort(c.RemoteAddr().String())
		c.Close()
		if host != want {
			t.Fatalf("asked as %s, the phone's server was %s, want %s", asks, host, want)
		}
	}
}

func TestAPhoneOnNoNetworkSaysSo(t *testing.T) {
	_, sock := newApp(t, func(map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "servers": []any{}}, nil
	})
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if _, err := Resolver(sock).LookupHost(ctx, "link.office.example"); err == nil || !strings.Contains(err.Error(), "no network") {
		t.Fatalf("no name server, and the lookup said: %v", err)
	}
	if _, err := Resolver(filepath.Join(t.TempDir(), "no.sock")).LookupHost(ctx, "link.office.example"); err == nil {
		t.Fatal("no app to ask, and a name was found")
	}
}
