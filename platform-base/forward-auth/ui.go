package main

// ui.go — what the sign-in app shows a person: THE card, on the logo wall, in the office's palette (DGO-1501).
//
// Until 2026-11-09 these pages were the browser's default type on a blank page, on the reasoning that a
// service which cannot read the palette must not invent a second one. It reads the palette now the way
// every other screen of the office does — a kept copy: ui/page.css carries the palette and THE card,
// stamped from platform-base/bina-ui by gate G27; ui/bina-wall.svg is a copy of bina-ui/brand/bina-wall.svg
// the same gate keeps byte-identical; ui/pages.html carries the office's mark the same way. All three are
// embedded, so the image stays one binary and a page never waits on another service. Nothing in ui/ names
// a colour: the wall is shapes, painted through a mask with the palette's tokens.

import (
	"bytes"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"html"
	"html/template"
	"io"
	"net/http"
	"os"
	"strings"
)

//go:embed ui/page.css ui/bina-wall.svg ui/pages.html ui/return.js ui/reveal.js ui/account.js ui/og-he.jpg ui/og-en.jpg
var uiFiles embed.FS

var (
	pageCSS = uiFile("ui/page.css")
	wallSVG = uiFile("ui/bina-wall.svg")
	// the sign-in form's one script: a deep link's `#…` put back on the return-to (ui/return.js, DGO-569) — a
	// file of this host's, never inline, so the page can still be held to `script-src 'self'`
	returnJS = uiFile("ui/return.js")
	// every password field's eye: shown, hidden again (ui/reveal.js, msg 1980) — a file of this host's, like return.js
	revealJS = uiFile("ui/reveal.js")
	// the account and members pages' script (ui/account.js, DGO-2843): the invitation link selected, a removal asked
	accountJS = uiFile("ui/account.js")
	// the picture a shared link shows (og:image, DGO-3221; the owner chose it, msg 7986): 1200×630, the size every chat
	// draws across the message's whole width, in the office's language — a link to the office in a chat opens here, at
	// the sign-in page. Drawn by digital-office/sim/build-link-preview-mock.py from link-preview-mock.src.html.
	cardHe = uiFile("ui/og-he.jpg")
	cardEn = uiFile("ui/og-en.jpg")
	// The stylesheet's address carries its own hash: it is cached for a day, and a binary with a new
	// sheet asks for a new address instead of being served yesterday's. The scripts the same way.
	pageCSSVersion   = version(pageCSS)
	returnJSVersion  = version(returnJS)
	revealJSVersion  = version(revealJS)
	accountJSVersion = version(accountJS)
	cardHeVersion    = version(cardHe)
	cardEnVersion    = version(cardEn)
	pages            = template.Must(template.New("pages").
				Funcs(template.FuncMap{
			"css":     func() string { return pageCSSVersion },
			"js":      func() string { return returnJSVersion },
			"reveal":  func() string { return revealJSVersion },
			"account": func() string { return accountJSVersion },
			// this app's public address (FORWARD_AUTH_EXTERNAL_URL): a link preview's image must be absolute
			"site": func() string { return strings.TrimRight(os.Getenv("FORWARD_AUTH_EXTERNAL_URL"), "/") },
			"card": func() string {
				if officeLang() == sourceLang {
					return "og-he.jpg?v=" + cardHeVersion
				}
				return "og-en.jpg?v=" + cardEnVersion
			},
			"head": func(title, base string) pageHead { return pageHead{Title: title, Base: base} },
			// a page whose link is sent in a chat and says there what it is (the guest's, guest.go)
			"shared": func(title, says string) pageHead { return pageHead{Title: title, Share: title, Says: says} },
			// a page that holds more than a form — the account, the office's people (account.go): the wide card
			"wide": func(title string) pageHead { return pageHead{Title: title, Wide: true} },
		}).
		ParseFS(uiFiles, "ui/pages.html"))
)

// pageHead is what the top of every page needs: its title, and where this app's own files are — nothing
// (this host) on a page answered here, the sign-in host's address on one answered on another host.
type pageHead struct {
	Title, Base string
	Wide        bool
	Share, Says string // the title and the line of this link's preview; empty: the office's own
}

func version(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:6]) }

func uiFile(name string) []byte {
	b, err := uiFiles.ReadFile(name)
	if err != nil {
		panic("forward-auth: " + name + " is not embedded: " + err.Error())
	}
	return b
}

// renderPage writes one page with the headers every page here carries. This is the one screen an
// anonymous caller reaches: nobody may frame it, and no shared proxy may keep it.
func renderPage(w http.ResponseWriter, status int, name string, data any) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("X-Frame-Options", "DENY")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	writePage(w, pages, name, data)
}

// writePage renders a page whole and writes it in the office's language (lang.go): said once, as one text, so a
// phrase is never split across two writes.
func writePage(w io.Writer, set *template.Template, name string, data any) {
	var b bytes.Buffer
	_ = set.ExecuteTemplate(&b, name, data)
	_, _ = w.Write(speak(b.Bytes()))
}

// renderFramedSignIn is what a FRAME gets where the sign-in form would be (handlers.go login): no form, no field — one
// sentence and one link that opens the very same sign-in as the whole page (target=_top). It may be framed, being only
// a link to this office's own sign-in; nothing on it can be typed into or clicked into acting. DGO-2623.
func renderFramedSignIn(w http.ResponseWriter, signIn string) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(speak([]byte(`<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">` +
		`<meta name="viewport" content="width=device-width,initial-scale=1"><title>כניסה</title>` +
		`<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;` +
		`font-family:system-ui,sans-serif;background:#f3f5f7;color:#1f2a17}main{max-width:22rem;padding:1.5rem;text-align:center}` +
		`a{display:inline-block;margin-top:1rem;padding:.75rem 1.5rem;border-radius:.6rem;background:#475734;color:#fff;` +
		`text-decoration:none;font-weight:600}</style></head><body><main>` +
		`<p>כדי לפתוח את המסך הזה צריך להיכנס שוב ללשכה.</p>` +
		`<a href="` + html.EscapeString(signIn) + `" target="_top">כניסה</a></main></body></html>`)))
}

// problem is a failure a person can meet on this app, said as the office says one: what it is (Title),
// which case of it (Sub), what to do (Text), and at most one way on (Action, ActionText). Never the
// engine's sentence, never English, never the address that was refused. Base is where this app's files
// are when the page is answered on another host (see pageHead).
type problem struct {
	Title, Sub, Text   string
	Action, ActionText string
	Base               string
	Post               bool // the action is a button that POSTs (no field), not a link: a scanner following links writes nothing
}

// renderProblem is the card with no field on it, so nothing on it can be typed into by a page that
// frames it — and a refusal traefik hands to an app's host is often shown INSIDE the console's frame,
// where a page that may not be framed is a blank box. Never kept by a shared proxy all the same.
func renderProblem(w http.ResponseWriter, status int, p problem) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	writePage(w, pages, "problem", p)
}

// notFound is an address on this app that is no page: the card, with the way to the sign-in page.
func notFound(w http.ResponseWriter, _ *http.Request) {
	renderProblem(w, http.StatusNotFound, problem{
		Title: "הדף הזה לא קיים", Sub: "כניסה ללשכה",
		Text:   "בכתובת הזאת אין דף של הלשכה. הכניסה נמצאת בדף הכניסה.",
		Action: "/login", ActionText: "לדף הכניסה",
	})
}

// serveUI answers the files the pages ask for. They are public — the sign-in page is shown to
// anybody, and its look is no secret — and an image here is only ever an image: it may run nothing.
func serveUI(w http.ResponseWriter, r *http.Request) {
	var body []byte
	switch r.URL.Path {
	case "/ui/page.css":
		body = pageCSS
		w.Header().Set("Content-Type", "text/css; charset=utf-8")
	case "/ui/return.js":
		body = returnJS
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	case "/ui/reveal.js":
		body = revealJS
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	case "/ui/account.js":
		body = accountJS
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	case "/ui/og-he.jpg":
		body = cardHe
		w.Header().Set("Content-Type", "image/jpeg")
	case "/ui/og-en.jpg":
		body = cardEn
		w.Header().Set("Content-Type", "image/jpeg")
	case "/bina-wall.svg":
		body = wallSVG
		w.Header().Set("Content-Type", "image/svg+xml")
		w.Header().Set("Content-Security-Policy", "default-src 'none'")
		// A mask image is fetched in CORS mode: the refusal card on an app's host asks for it from here.
		// It is the same public picture for everybody, and no credentials go with it.
		w.Header().Set("Access-Control-Allow-Origin", "*")
	default:
		notFound(w, r)
		return
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Cache-Control", "public, max-age=86400")
	_, _ = w.Write(body)
}
