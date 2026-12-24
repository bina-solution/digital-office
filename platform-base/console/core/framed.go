package console

import (
	"bytes"
	"net/http"
	"regexp"
	"strings"
)

// framed is what the computers' console does to the answer of a container app before its frame shows it (app.py
// app_proxy), for an app this process runs itself: its page is told where it is mounted, so an address of its own
// (`/a/calculator/expr/6÷2`) finds its files and reads itself; its own root-absolute links stay inside its mount; and
// no page or script of it is shown from a stale copy. The app is the same app on both, and knows nothing of either.
type framed struct {
	http.ResponseWriter
	base string // "/a/<alias>/"
	page *bytes.Buffer
	code int
}

func (f *framed) WriteHeader(code int) {
	if f.code != 0 {
		return
	}
	if code < 200 && code != http.StatusSwitchingProtocols { // said on the way: the answer itself is still to come
		f.ResponseWriter.WriteHeader(code)
		return
	}
	f.code = code
	h := f.Header()
	kind := h.Get("Content-Type")
	switch {
	case strings.Contains(kind, "text/html"):
		f.page = &bytes.Buffer{}
		h.Del("Content-Length")
		h.Set("Cache-Control", "no-cache, no-store, must-revalidate")
		return // sent by done, whole: the page is changed at its start
	case (strings.Contains(kind, "javascript") || strings.Contains(kind, "text/css")) && h.Get("Cache-Control") == "":
		h.Set("Cache-Control", "no-cache")
	}
	f.ResponseWriter.WriteHeader(code)
}

func (f *framed) Write(b []byte) (int, error) {
	if f.code == 0 {
		if f.Header().Get("Content-Type") == "" {
			f.Header().Set("Content-Type", http.DetectContentType(b))
		}
		f.WriteHeader(http.StatusOK)
	}
	if f.page != nil {
		return f.page.Write(b)
	}
	return f.ResponseWriter.Write(b)
}

// Flush lets an app's event stream through as it is written; a page waits for its end.
func (f *framed) Flush() {
	if f.page == nil {
		_ = http.NewResponseController(f.ResponseWriter).Flush()
	}
}

// Unwrap keeps what the writer underneath can do: a socket of an app's stays one.
func (f *framed) Unwrap() http.ResponseWriter { return f.ResponseWriter }

func (f *framed) done() {
	if f.page != nil {
		f.ResponseWriter.WriteHeader(f.code)
		_, _ = f.ResponseWriter.Write([]byte(injectBase(rewriteAbs(f.page.String(), f.base), f.base)))
	}
}

var (
	rootLink = regexp.MustCompile(`(?:href|src|action)=["']/`)
	htmlOpen = regexp.MustCompile(`(?i)<html[^>]*>`)
)

// rewriteAbs is app.py's _rewrite_abs for an app of this office: href="/x" is the app's own /x, and stays inside its
// mount; another host's (//), another app's (/a/…) and the console's own (/#/…) are left as they are.
func rewriteAbs(html, base string) string {
	var out strings.Builder
	at := 0
	for _, m := range rootLink.FindAllStringIndex(html, -1) {
		rest := html[m[1]:]
		if strings.HasPrefix(rest, "/") || strings.HasPrefix(rest, "a/") || strings.HasPrefix(rest, "#/") {
			continue
		}
		out.WriteString(html[at:m[1]-1] + base)
		at = m[1]
	}
	return out.String() + html[at:]
}

// injectBase is app.py's _inject_base: <base> at the start of the head, unless the page has one.
func injectBase(html, base string) string {
	low := lowerASCII(html)
	if strings.Contains(low, "<base ") {
		return html
	}
	tag := `<base href="` + base + `">`
	for _, anchor := range []string{"<head>", "</title>", `<meta charset="utf-8">`} {
		if i := strings.Index(low, anchor); i >= 0 {
			i += len(anchor)
			return html[:i] + tag + html[i:]
		}
	}
	if m := htmlOpen.FindStringIndex(html); m != nil {
		return html[:m[1]] + tag + html[m[1]:]
	}
	return tag + html
}

// lowerASCII keeps every byte where it is: strings.ToLower may change a letter's length.
func lowerASCII(s string) string {
	b := []byte(s)
	for i, c := range b {
		if 'A' <= c && c <= 'Z' {
			b[i] = c + 'a' - 'A'
		}
	}
	return string(b)
}
