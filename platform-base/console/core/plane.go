package console

import (
	"context"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"strings"
)

// planePrefix is app-management's door in the shell, as app.py's app_proxy serves /a/<name>/.
const planePrefix = "/a/app-management/"

// newPlane is the door to the control plane where it is a socket of this office's own — the phone's
// native core (DGO-1090: APP_MANAGEMENT_URL=unix:<path>), with no console container to proxy through:
// the shell's own page — the install wizard, the apps screen — reaches app-management's API at
// /a/app-management/<sub> as app.py's app_proxy hands it on (the prefix off, the query verbatim,
// X-Forwarded-Prefix). The control plane answers a request addressed to localhost by no page but its
// own (serve.outsider), so this door speaks for the shell's page: it lets through only a request whose
// page is the shell's (Origin this host, or none; Sec-Fetch-Site same-origin, none, or absent) and
// hands it on as the local caller it then is, its Content-Type kept for the control plane's own check of
// writes a page could send without asking (a client's X-DGO-* never reaches here: the edge removes it).
func newPlane(path string, logf func(string, ...any)) http.Handler {
	t := http.DefaultTransport.(*http.Transport).Clone()
	t.Proxy = nil
	t.DisableCompression = true
	t.DialContext = func(ctx context.Context, _, _ string) (net.Conn, error) {
		var d net.Dialer
		return d.DialContext(ctx, "unix", path)
	}
	to := &url.URL{Scheme: "http", Host: "localhost"}
	proxy := &httputil.ReverseProxy{
		Transport: t,
		Rewrite: func(pr *httputil.ProxyRequest) {
			pr.SetURL(to)
			pr.Out.Host = "localhost"
			pr.Out.URL.Path = "/" + strings.TrimPrefix(pr.In.URL.Path, planePrefix)
			pr.Out.URL.RawPath = ""
			pr.Out.URL.RawQuery = pr.In.URL.RawQuery
			for _, h := range []string{"Origin", "Referer", "Sec-Fetch-Site", "Sec-Fetch-Mode", "Sec-Fetch-Dest", "Sec-Fetch-User"} {
				pr.Out.Header.Del(h)
			}
			pr.Out.Header.Set("X-Forwarded-Prefix", strings.TrimSuffix(planePrefix, "/"))
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			logf("dgo console: %s %s: the control plane did not answer: %v", r.Method, r.URL.Path, err)
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusBadGateway)
			_, _ = w.Write([]byte(`{"app":"app-management","error":"app_unreachable"}` + "\n"))
		},
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !shellsPage(r) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusForbidden)
			_, _ = w.Write([]byte(`{"error":"the control plane answers no page but the shell's"}` + "\n"))
			return
		}
		proxy.ServeHTTP(w, r)
	})
}

// planeRequest is a request for that door: under its prefix, by a path that is its own spelling — no
// `.` or `..` segment and no encoded slash, which app.py's werkzeug would read its own way (those stay
// the container's).
func planeRequest(r *http.Request) bool {
	return ownSpelling(r, planePrefix)
}

// ownSpelling is a request under prefix whose path is its own spelling: no `.` or `..` segment and no
// encoded slash, which an app's server would read its own way.
func ownSpelling(r *http.Request, prefix string) bool {
	p := r.URL.Path
	if !strings.HasPrefix(p, prefix) || strings.Contains(strings.ToLower(r.URL.EscapedPath()), "%2f") {
		return false
	}
	for _, seg := range strings.Split(p, "/") {
		if seg == "." || seg == ".." {
			return false
		}
	}
	return true
}

// doorOf is the app a request is for when this office answers that app in its own process — the phone's
// core, whose apps have no container to proxy to (Config.Doors, DGO-1328) — and the handler, or "" and nil.
// The app's handler sees what the console container's app_proxy hands an app: the request at "/" + the
// rest of the path, the query verbatim, X-Forwarded-Prefix /a/<id>; the shell's own page only, as at the
// control plane's door, and a path of its own spelling only (anything else is the container's, which on a
// phone is Absent's page).
func (s *Server) doorOf(r *http.Request) (string, http.Handler) {
	rest, ok := strings.CutPrefix(r.URL.Path, "/a/")
	if !ok {
		return "", nil
	}
	id, _, ok := strings.Cut(rest, "/")
	h := s.doors[id]
	if h == nil && s.linkedPlane(id, rest) {
		if h = s.linked(id); h != nil {
			h = dataOnly(h)
		}
	}
	if !ok || h == nil || !ownSpelling(r, "/a/"+id+"/") {
		return "", nil
	}
	return id, h
}

// linkedPlane is a request for the API of a linked office's app-management. Its API alone: a page of another office
// served here would run on this console's own origin.
func (s *Server) linkedPlane(id, rest string) bool {
	return s.linked != nil && strings.HasPrefix(id, "app-management.") && strings.HasPrefix(rest, id+"/api/")
}

// dataOnly is another office's answer on this console's origin: read by the screen that asked, never a page here — it is
// not guessed to be one, and opened by itself it runs nothing.
func dataOnly(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { h.ServeHTTP(&data{ResponseWriter: w}, r) })
}

type data struct{ http.ResponseWriter }

func (d *data) WriteHeader(code int) {
	d.Header().Set("Content-Security-Policy", "default-src 'none'; sandbox")
	d.Header().Set("X-Content-Type-Options", "nosniff")
	d.ResponseWriter.WriteHeader(code)
}

func (d *data) Write(b []byte) (int, error) {
	d.Header().Set("Content-Security-Policy", "default-src 'none'; sandbox")
	d.Header().Set("X-Content-Type-Options", "nosniff")
	return d.ResponseWriter.Write(b)
}

func (d *data) Unwrap() http.ResponseWriter { return d.ResponseWriter }

// throughDoor hands r to an app answered in this process (doorOf), as newPlane hands one to the control plane.
func throughDoor(id string, h http.Handler, w http.ResponseWriter, r *http.Request) {
	why := ""
	switch {
	case !shellsPage(r):
		why = "this app answers no page but the shell's"
	case pageCouldSend(r):
		why = "this app takes a change as JSON — any page could send this one"
	}
	if why != "" {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusForbidden)
		_, _ = w.Write([]byte(`{"error":"` + why + `"}` + "\n"))
		return
	}
	prefix := "/a/" + id
	out := r.Clone(r.Context())
	out.URL.Path = strings.TrimPrefix(r.URL.Path, prefix)
	out.URL.RawPath = ""
	out.RequestURI = ""
	for _, k := range []string{"Origin", "Referer", "Sec-Fetch-Site", "Sec-Fetch-Mode", "Sec-Fetch-User"} {
		out.Header.Del(k)
	}
	out.Header.Set("X-Forwarded-Prefix", prefix)
	in := &mounted{ResponseWriter: w, prefix: prefix}
	if _, apps := h.(switched); !apps {
		h.ServeHTTP(in, out) // a screen of the core's own, written for this door
		return
	}
	out.Header.Del("Accept-Encoding") // its page is read here
	f := &framed{ResponseWriter: in, base: prefix + "/"}
	h.ServeHTTP(f, out)
	f.done()
}

// mounted keeps a redirect of an app answered in process inside its mount, as app_proxy does for a container app
// (console/app.py _rewrite_location): the app answers in its own paths, the prefix taken off, so its Location —
// "/connect", or the absolute path net/http makes of a relative "connect" — names a page of the console, not of the
// app, until it is mounted back under /a/<id>/. Without it the phone's «הרחבת הלשכה», for a phone that waits for an
// invite, sent the person to the console's own /connect: the shell with «אין מסכים זמינים», never the pairing
// screen (msg 7409). A Location already under the mount, or that names a host, is the app's own and stays.
type mounted struct {
	http.ResponseWriter
	prefix string
}

func (m *mounted) WriteHeader(code int) {
	if code >= 300 && code < 400 {
		if loc := m.Header().Get("Location"); loc != "" {
			m.Header().Set("Location", mountedAt(loc, m.prefix))
		}
	}
	m.ResponseWriter.WriteHeader(code)
}

// Flush and Unwrap keep what the writer underneath can do: a door's app that streams still streams.
func (m *mounted) Flush() {
	if f, ok := m.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

func (m *mounted) Unwrap() http.ResponseWriter { return m.ResponseWriter }

// mountedAt is loc under prefix when it is a path of the app's own (no scheme, no host, rooted, not already under
// the mount), its query and fragment as they were; any other loc unchanged.
func mountedAt(loc, prefix string) string {
	u, err := url.Parse(loc)
	if err != nil || u.Scheme != "" || u.Host != "" || !strings.HasPrefix(loc, "/") || strings.HasPrefix(loc, "//") {
		return loc
	}
	if u.Path == prefix || strings.HasPrefix(u.Path, prefix+"/") {
		return loc
	}
	return prefix + loc
}

// pageCouldSend is a write any page could send without asking first, for the browser that names neither
// its Origin nor its Sec-Fetch-Site (serve.formable's rule, which the control plane runs behind its door —
// a door's app has no such guard of its own once the door drops those headers): a POST, the one write
// method a form or a no-cors fetch can send, with no Content-Type or a form's own (form-urlencoded,
// multipart, text/plain). The apps' screens send their writes as JSON; serve.formable's X-DGO-Request way
// out is not one here, the console having removed a client's X-DGO-* before any door.
func pageCouldSend(r *http.Request) bool {
	if !strings.EqualFold(r.Method, http.MethodPost) {
		return false
	}
	mt, _, _ := strings.Cut(strings.Join(r.Header.Values("Content-Type"), ","), ";")
	switch strings.ToLower(strings.TrimSpace(mt)) {
	case "", "application/x-www-form-urlencoded", "multipart/form-data", "text/plain":
		return true
	}
	return false
}

// shellsPage is a request the shell's own page sent, as the browser names its page: an Origin of this
// host (http or https) or none, and a Sec-Fetch-Site of same-origin or none, or none at all.
func shellsPage(r *http.Request) bool {
	if o := r.Header.Get("Origin"); o != "" && !strings.EqualFold(o, "http://"+r.Host) && !strings.EqualFold(o, "https://"+r.Host) {
		return false
	}
	switch r.Header.Get("Sec-Fetch-Site") {
	case "", "same-origin", "none":
		return true
	}
	return false
}
