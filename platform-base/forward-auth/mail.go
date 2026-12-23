// mail.go — the office's mail as a premium product's (DGO-3813, msg 6190: «ההזמנה וקוד ובכללי במייל מגיע כמו ממוצר
// פרימיום ... עזריה נגיד עושה שלום»). Every mail this service sends — the sign-in code (code.go), an invitation from the
// members' page (account.go) — is one card, ui/mail.html, and the plain-text twin a reader with no HTML gets.
// owner_link.py fills the same card for `dgo forward-auth invite` and the owner's first link, by the same three rules
// (mail.html's comment).
//
// THE SHAPE is the owner's reference, Claude's own sign-in mail (msg 6191): the brand's chip, one big white square, a
// title, one line, one button. The chip is the office's mark, ui/dgo-mark.png: the official 512 px mark
// (digital-office/brand/logo-2026-12/png/official-512.png) at 72 px with the tile's 22% corners. The square is Azaria
// rising from the mark and waving, ui/azaria-hello.gif: logo.py's «hello» loop, light, 320 px, played once
// (write_gif("hello", …, px=320, fps=15, light=True, once=True)).
//
// THE COLOURS are the palette's own values, read from the stamped tokens of ui/page.css (G27): a mail client reads no
// CSS variable, and neither this file nor mail.html names a colour (G82).
//
// THE SENDER is «עזריה · הלשכה הדיגיטלית» <no-reply@MAIL_DOMAIN>: Azaria is who writes to a person on the office's
// behalf.
package main

import (
	"bytes"
	"crypto/rand"
	"embed"
	"encoding/base64"
	"html"
	"io"
	"mime"
	"mime/multipart"
	"net/textproto"
	"regexp"
	"strings"
	"sync"
	"time"
)

//go:embed ui/mail.html ui/azaria-hello.gif ui/dgo-mark.png
var mailFiles embed.FS

// mailImages are the card's two inline images, by the Content-ID mail.html names them with.
var mailImages = []struct{ id, file, typ, name string }{
	{"dgo-mark", "ui/dgo-mark.png", "image/png", "dgo.png"},
	{"azaria-hello", "ui/azaria-hello.gif", "image/gif", "azaria.gif"},
}

// mailMsg is one mail: its subject, the card's words, and the plain text a reader with no HTML gets — every word the
// card says, with the link or the code.
type mailMsg struct {
	Subject string
	Text    string
	Card    mailCard
}

// mailCard is what the card says: a title, one line, and a Code (the code block) or a Link (its one Button); a card has
// one or the other. Whatever else a mail must say goes in its Lead or its plain text: the card says nothing more.
type mailCard struct {
	Preheader    string // the line an inbox shows beside the subject
	Title, Lead  string
	Code         string
	Link, Button string
}

var (
	mailBlock   = regexp.MustCompile(`(?s)<!--(code|link)-->(.*?)<!--/(?:code|link)-->`)
	mailComment = regexp.MustCompile(`(?s)<!--.*?-->[ \t]*\n?`)
	mailSlot    = regexp.MustCompile(`\{\{\.([A-Za-z]+)\}\}`)
	paletteVar  = regexp.MustCompile(`--([a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})\b`)
)

// palette is the light palette by token name, from the tokens stamped into page.css: a name's first value is the
// light one (the dark block comes after it).
var palette = sync.OnceValue(func() map[string]string {
	css, _ := uiFiles.ReadFile("ui/page.css")
	out := map[string]string{}
	for _, m := range paletteVar.FindAllStringSubmatch(string(css), -1) {
		if _, ok := out[m[1]]; !ok {
			out[m[1]] = m[2]
		}
	}
	return out
})

// officeDomain is the office's own domain (FORWARD_AUTH_OFFICE_DOMAIN = MAIL_DOMAIN, which is DEPLOYMENT_DOMAIN unless
// the office set another): Azaria's address (enter.go). main sets it.
var officeDomain = ""

// html is the card, filled: its blocks kept or dropped, its comments gone, every value escaped, and the whole in the
// office's language (speak turns <html lang dir> and every phrase, the template's own included).
func (c mailCard) html(subject string) string {
	raw, _ := mailFiles.ReadFile("ui/mail.html")
	page := mailBlock.ReplaceAllStringFunc(string(raw), func(b string) string {
		m := mailBlock.FindStringSubmatch(b)
		if m[1] == "code" && c.Code != "" || m[1] == "link" && c.Link != "" {
			return m[2]
		}
		return ""
	})
	page = mailComment.ReplaceAllString(page, "")
	p := palette()
	vals := map[string]string{
		"Subject": subject, "Preheader": c.Preheader, "Title": c.Title, "Lead": c.Lead, "Code": c.Code,
		"Link": c.Link, "Button": c.Button,
		"Bg": p["bg"], "Surface": p["surface"], "Line": p["line"], "Ink": p["ink"],
		"Tile": p["mark-tile"], "Glyph": p["mark-glyph"],
	}
	page = mailSlot.ReplaceAllStringFunc(page, func(s string) string {
		return html.EscapeString(vals[mailSlot.FindStringSubmatch(s)[1]])
	})
	return string(speak([]byte(page)))
}

// sender is the From's name: Azaria, of the digital office, in the office's language.
func sender() string { return say("עזריה") + " · " + say("הלשכה הדיגיטלית") }

// bytes is the whole message: headers, then multipart/alternative — the text, then multipart/related (the card, and
// its two images by their Content-IDs: inline images are the ones every mail client shows without asking).
func (m mailMsg) bytes(from, to string, now time.Time) []byte {
	var body bytes.Buffer
	alt := multipart.NewWriter(&body)
	tp, _ := alt.CreatePart(textproto.MIMEHeader{"Content-Type": {"text/plain; charset=utf-8"},
		"Content-Transfer-Encoding": {"base64"}})
	writeBase64(tp, []byte(m.Text))
	var rel bytes.Buffer
	rw := multipart.NewWriter(&rel)
	hp, _ := rw.CreatePart(textproto.MIMEHeader{"Content-Type": {"text/html; charset=utf-8"},
		"Content-Transfer-Encoding": {"base64"}})
	writeBase64(hp, []byte(m.Card.html(m.Subject)))
	for _, im := range mailImages {
		data, _ := mailFiles.ReadFile(im.file)
		ip, _ := rw.CreatePart(textproto.MIMEHeader{"Content-Type": {im.typ}, "Content-Transfer-Encoding": {"base64"},
			"Content-Id": {"<" + im.id + ">"}, "Content-Disposition": {`inline; filename="` + im.name + `"`}})
		writeBase64(ip, data)
	}
	_ = rw.Close()
	rp, _ := alt.CreatePart(textproto.MIMEHeader{"Content-Type": {`multipart/related; type="text/html"; boundary="` +
		rw.Boundary() + `"`}})
	_, _ = rp.Write(rel.Bytes())
	_ = alt.Close()

	dom := from[strings.LastIndex(from, "@")+1:]
	id := make([]byte, 12)
	_, _ = rand.Read(id)
	var b bytes.Buffer
	b.WriteString("From: " + mime.BEncoding.Encode("utf-8", sender()) + " <" + from + ">\r\n")
	b.WriteString("To: <" + to + ">\r\n")
	b.WriteString("Subject: " + mime.BEncoding.Encode("utf-8", m.Subject) + "\r\n")
	b.WriteString("Date: " + now.UTC().Format(time.RFC1123Z) + "\r\n")
	b.WriteString("Message-ID: <" + base64.RawURLEncoding.EncodeToString(id) + "@" + dom + ">\r\n")
	b.WriteString("Auto-Submitted: auto-generated\r\nMIME-Version: 1.0\r\n")
	b.WriteString(`Content-Type: multipart/alternative; boundary="` + alt.Boundary() + "\"\r\n\r\n")
	b.Write(body.Bytes())
	return b.Bytes()
}

// writeBase64 is a part's body in base64, 76 characters a line.
func writeBase64(w io.Writer, data []byte) {
	enc := base64.StdEncoding.EncodeToString(data)
	for len(enc) > 76 {
		_, _ = io.WriteString(w, enc[:76]+"\r\n")
		enc = enc[76:]
	}
	_, _ = io.WriteString(w, enc+"\r\n")
}
