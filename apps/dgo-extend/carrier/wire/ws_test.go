package wire

// The websocket, as tests: frames cross both ways intact (masked one way, plain the other, control
// frames answered), an unmasked client frame is refused, and a proxy that refuses is said so. (Moved
// from the carrier's ws_test.go with the code, DGO-2687.)

import (
	"bufio"
	"bytes"
	"context"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"
)

func wsPair() (*Conn, *Conn) {
	a, b := net.Pipe()
	return &Conn{Conn: a, r: bufio.NewReader(a), client: true},
		&Conn{Conn: b, r: bufio.NewReader(b), client: false}
}

func TestWebsocketFramesCrossBothWays(t *testing.T) {
	client, server := wsPair()
	defer client.Close()
	defer server.Close()
	for _, size := range []int{1, 125, 126, 4000, 65535, 65536, 70000} {
		want := bytes.Repeat([]byte{byte(size)}, size)
		for _, dir := range []struct {
			from, to *Conn
			name     string
		}{{client, server, "client→server"}, {server, client, "server→client"}} {
			go func(w *Conn) { _, _ = w.Write(want) }(dir.from)
			got := make([]byte, size)
			if _, err := io.ReadFull(dir.to, got); err != nil {
				t.Fatalf("%s %d bytes: %v", dir.name, size, err)
			}
			if !bytes.Equal(got, want) {
				t.Fatalf("%s %d bytes arrived changed", dir.name, size)
			}
		}
	}
}

func TestAPingIsAnsweredAndAnUnmaskedClientFrameRefused(t *testing.T) {
	a, b := net.Pipe()
	client := &Conn{Conn: a, r: bufio.NewReader(a), client: true}
	defer client.Close()
	defer b.Close()
	// The server side, written by hand: a ping, then data.
	go func() { _, _ = b.Write([]byte{0x80 | opPing, 2, 'h', 'i', 0x80 | opBinary, 3, 'a', 'b', 'c'}) }()
	pong := make(chan []byte, 1)
	go func() {
		head := make([]byte, 2+4+2) // fin|pong, masked|2, key, payload
		_, _ = io.ReadFull(b, head)
		pong <- head
	}()
	got := make([]byte, 3)
	if _, err := io.ReadFull(client, got); err != nil || string(got) != "abc" {
		t.Fatalf("the data after a ping: %q %v", got, err)
	}
	h := <-pong
	if h[0] != 0x80|opPong || h[1] != 0x80|2 {
		t.Fatalf("the ping was not answered with a masked pong: % x", h)
	}
	if p := []byte{h[6] ^ h[2], h[7] ^ h[3]}; string(p) != "hi" {
		t.Fatalf("the pong did not carry the ping's payload: %q", p)
	}

	c, d := net.Pipe()
	server := &Conn{Conn: d, r: bufio.NewReader(d), client: false}
	defer server.Close()
	go func() { _, _ = c.Write([]byte{0x80 | opBinary, 1, 'x'}); c.Close() }()
	if _, err := server.Read(make([]byte, 1)); err == nil {
		t.Fatal("a server accepted an unmasked frame from a client")
	}
}

func TestADialThroughAProxyThatRefusesSaysSo(t *testing.T) {
	ln, _ := net.Listen("tcp", "127.0.0.1:0")
	defer ln.Close()
	go func() {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		defer c.Close()
		_, _ = http.ReadRequest(bufio.NewReader(c))
		_, _ = io.WriteString(c, "HTTP/1.1 403 Forbidden\r\n\r\n")
	}()
	old := ProxyFor
	ProxyFor = func(*url.URL) (*url.URL, error) { return &url.URL{Scheme: "http", Host: ln.Addr().String()}, nil }
	defer func() { ProxyFor = old }()
	_, err := DialWS(context.Background(), "wss://link.example.org/carry", 3*time.Second)
	if err == nil || !strings.Contains(err.Error(), "403") {
		t.Fatalf("a refusing proxy: %v", err)
	}
}
