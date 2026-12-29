package machine

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"
)

// ProxyEnv names the app's loopback proxy, with its token: http://dgo:<token>@127.0.0.1:<port>. In the
// environment, never on the command line.
const ProxyEnv = "DGO_MACHINE_PROXY"

// Exit statuses: 0 done; 3 refused (the last event says why); 4 cancelled (a SIGTERM: whoever asked wants it
// no more); 2 the command line.
const (
	ExitRefused   = 3
	ExitCancelled = 4
)

const usage = `dgo be-child machine fetch  --url U --list SHA --dir D --disk P --unpacker Z --room N [--step F]
dgo be-child machine boot   --url U --list SHA --dir D --boot B
dgo be-child machine unpack --disk P --unpacker Z --room N [--step F]   (the .xz on stdin)
  the network: through the proxy $` + ProxyEnv + `; the progress: one line of JSON an event on stdout`

// Main is `dgo be-child machine`.
func Main(_ string, args []string, stderr io.Writer) int {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	return run(ctx, args, os.Stdin, os.Stdout, stderr, os.Getenv(ProxyEnv))
}

func run(ctx context.Context, args []string, stdin io.Reader, stdout, stderr io.Writer, proxy string) int {
	if len(args) == 0 {
		fmt.Fprintln(stderr, usage)
		return 2
	}
	verb := args[0]
	fs := flag.NewFlagSet("machine "+verb, flag.ContinueOnError)
	fs.SetOutput(stderr)
	u := fs.String("url", "", "where the list and the pieces are (https)")
	list := fs.String("list", "", "the SHA-256 of the machine's list")
	dir := fs.String("dir", "", "where the list and the pieces are kept")
	disk := fs.String("disk", "", "the machine's disk (written as its .part)")
	unpacker := fs.String("unpacker", "", "the APK's libzstd-cli.so")
	room := fs.Int64("room", 0, "free bytes asked beyond what is fetched")
	step := fs.String("step", "", "the wizard's step file (run/machine-step)")
	boot := fs.String("boot", "", "where the kernel and the initrd go")
	xz := fs.Int64("size", 0, "unpack: how long the .xz on stdin is, for its percent")
	if err := fs.Parse(args[1:]); err != nil {
		return 2
	}
	rep := &Report{Events: stdout, Step: *step}
	missing := func(names ...string) bool {
		for _, n := range names {
			if fs.Lookup(n).Value.String() == "" || fs.Lookup(n).Value.String() == "0" {
				fmt.Fprintf(stderr, "machine %s: --%s is needed\n%s\n", verb, n, usage)
				return true
			}
		}
		return false
	}
	var err error
	what := "the machine could not be fetched or unpacked"
	switch verb {
	case "fetch", "boot":
		if verb == "fetch" && missing("url", "list", "dir", "disk", "unpacker", "room") ||
			verb == "boot" && missing("url", "list", "dir", "boot") {
			return 2
		}
		f := &Fetcher{URL: strings.TrimRight(*u, "/"), List: *list, Dir: *dir, Room: *room, Unpacker: *unpacker,
			Disk: *disk, Report: rep}
		if verb == "boot" {
			what = "the machine's AVF kernel was not fetched"
		}
		if f.Client, f.Net, err = viaProxy(proxy, runtime.GOOS); err == nil {
			if verb == "fetch" {
				err = f.Fetch(ctx)
			} else {
				err = f.Boot(ctx, *boot)
			}
		}
	case "unpack":
		if missing("disk", "unpacker", "room") {
			return 2
		}
		what = "the machine could not be unpacked"
		// the APK's machine: what it unpacks to is beside the disk; nothing is fetched. A cut unpack's .part
		// first: it would count against the room
		os.Remove(*disk + ".part")
		var free int64
		if free, err = Free(filepath.Dir(*disk)); err == nil && free < *room {
			err = NoRoom(free, *room)
		}
		if err == nil {
			rep.Stage("unpack", *xz)
			from := time.Now()
			if err = Unpack(ctx, stdin, *unpacker, *disk, rep); err == nil {
				rep.Took("unpack", time.Since(from))
			}
		}
	default:
		fmt.Fprintln(stderr, usage)
		return 2
	}
	if err == nil {
		return 0
	}
	if ctx.Err() != nil {
		return ExitCancelled
	}
	var r *Refused
	if !errors.As(err, &r) {
		r = Failed(what, err)
	}
	rep.Refused(r)
	fmt.Fprintln(stderr, "machine:", r.Words)
	return ExitRefused
}

// roots are the certificates a fetch trusts: nil, the system's (a test's own server sets its own).
var roots *x509.CertPool

// Client is the fetch's HTTP client: through proxy (nil: none), never compressed, its redirects followed only
// to https (a release asset's own host) — never cleartext.
func Client(proxy *url.URL) *http.Client {
	tr := &http.Transport{
		DialContext:           (&net.Dialer{Timeout: 20 * time.Second}).DialContext,
		TLSHandshakeTimeout:   20 * time.Second,
		ResponseHeaderTimeout: time.Minute,
		DisableCompression:    true,
		TLSClientConfig:       &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots},
		MaxIdleConnsPerHost:   2,
	}
	if proxy != nil {
		tr.Proxy = http.ProxyURL(proxy)
	}
	return &http.Client{Transport: tr, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if req.URL.Scheme != "https" {
			return fmt.Errorf("redirected to %s: not https", req.URL.Redacted())
		}
		if len(via) >= 10 {
			return errors.New("redirected ten times")
		}
		return nil
	}}
}

// viaProxy is the client through the app's proxy, and its question «which network now» (GET /network on the
// proxy itself: {"network": "unmetered"|"metered"|"none"}). With no proxy (a computer, not a phone): the
// network as it is, said to be unmetered — never on a phone, where the only way out is the app's proxy (the
// phone's default network may be its data plan).
func viaProxy(proxy, goos string) (*http.Client, func(context.Context) (string, error), error) {
	if proxy == "" && goos == "android" {
		return nil, nil, fmt.Errorf("no way out: on a phone the fetch goes only through the app's proxy ($%s)", ProxyEnv)
	}
	if proxy == "" {
		return Client(nil), nil, nil
	}
	pu, err := url.Parse(proxy)
	if err != nil || pu.Scheme != "http" || pu.Host == "" {
		return nil, nil, fmt.Errorf("$%s is no http://…@host:port proxy", ProxyEnv)
	}
	ask := &http.Client{Transport: &http.Transport{Proxy: nil}, Timeout: 10 * time.Second}
	state := pu.Scheme + "://" + pu.Host + "/network"
	netNow := func(ctx context.Context) (string, error) {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, state, nil)
		if err != nil {
			return "", err
		}
		if pu.User != nil {
			pw, _ := pu.User.Password()
			req.SetBasicAuth(pu.User.Username(), pw)
		}
		resp, err := ask.Do(req)
		if err != nil {
			return "", err
		}
		defer resp.Body.Close()
		var v struct {
			Network string `json:"network"`
		}
		if resp.StatusCode != http.StatusOK {
			return "", fmt.Errorf("the proxy answered HTTP %d", resp.StatusCode)
		}
		if err := json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&v); err != nil {
			return "", err
		}
		return v.Network, nil
	}
	return Client(pu), netNow, nil
}
