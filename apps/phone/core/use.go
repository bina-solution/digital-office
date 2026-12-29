package phone

import (
	"net"
	"net/url"
	"regexp"
	"strings"
	"unicode/utf8"
)

// The phone's apps, each with what it can be ASKED — «play this», «go there» — in one act, with no tap on its
// screen (DGO-4433). An act is the app's own public door: an Android intent it answers, addressed to its package.
// This table is the one declaration: the API lists it (GET /api/use), the CLI and the screen read it from there,
// and an app is added by adding its row. An app with no row is still opened, seen and tapped like any other.

// act is one thing an app can be asked. How is what the bridge starts: `view` an address (URI, where {q} is the
// words, escaped), `play` Android's own «play from search», `search` the app's own search, `media` a player's key (URI
// names it) — which takes no words and brings no screen: whatever plays on the phone hears it.
type act struct {
	How  string `json:"-"`
	URI  string `json:"-"`
	He   string `json:"he"`
	En   string `json:"en"`
	Bare bool   `json:"bare,omitempty"` // takes no words
}

type usable struct {
	ID      string         `json:"id"`
	Package string         `json:"package"`
	He      string         `json:"he"`
	En      string         `json:"en"`
	Icon    string         `json:"icon"` // one of the console's own (bina-icons)
	Acts    map[string]act `json:"acts"`
}

var uses = []usable{
	{"waze", "com.waze", "וויז", "Waze", "globe", map[string]act{
		"go":     {"view", "https://waze.com/ul?q={q}&navigate=yes", "ניווט אל יעד", "navigate to a place", false},
		"search": {"view", "https://waze.com/ul?q={q}", "חיפוש מקום", "find a place", false},
	}},
	{"maps", "com.google.android.apps.maps", "מפות", "Maps", "globe", map[string]act{
		"go":     {"view", "google.navigation:q={q}", "ניווט אל יעד", "navigate to a place", false},
		"search": {"view", "geo:0,0?q={q}", "חיפוש מקום", "find a place", false},
	}},
	{"youtube", "com.google.android.youtube", "יוטיוב", "YouTube", "video", map[string]act{
		"play":   {"view", "https://www.youtube.com/watch?v={id}", "ניגון לפי קישור", "play a video by its address or id", false},
		"search": {"search", "", "חיפוש סרטון", "search for a video", false},
	}},
	{"music", "com.google.android.apps.youtube.music", "מיוזיק", "YT Music", "video", map[string]act{
		"play":     {"play", "", "ניגון שיר", "play a song by its name", false},
		"video":    {"view", "https://music.youtube.com/watch?v={id}", "ניגון לפי קישור", "play a song by its address or id", false},
		"search":   {"view", "https://music.youtube.com/search?q={q}", "חיפוש שיר", "search for a song", false},
		"pause":    {"media", "pause", "עצירה", "pause", true},
		"resume":   {"media", "play", "המשך", "resume", true},
		"next":     {"media", "next", "השיר הבא", "next song", true},
		"previous": {"media", "previous", "השיר הקודם", "previous song", true},
	}},
	{"chrome", "com.android.chrome", "דפדפן", "Chrome", "browser", map[string]act{
		"go":     {"view", "{url}", "פתיחת כתובת", "open an address", false},
		"search": {"view", "https://www.google.com/search?q={q}", "חיפוש בגוגל", "search Google", false},
	}},
	{"ramilevy", "com.superup.ramilevy", "רמי לוי", "Rami Levy", "phone", map[string]act{}},
	{"sms", "com.samsung.android.messaging", "הודעות", "Messages", "message", map[string]act{}},
}

// askOf is one act as the bridge takes it, or false: no such app or act, or words that are not what it takes.
func askOf(app, name, q string) (map[string]any, bool) {
	q = strings.TrimSpace(q)
	if !utf8.ValidString(q) || utf8.RuneCountInString(q) > 500 || strings.ContainsAny(q, "\r\n\x00") {
		return nil, false
	}
	for _, u := range uses {
		if u.ID != app {
			continue
		}
		a, ok := u.Acts[name]
		if !ok {
			return nil, false
		}
		if a.Bare != (q == "") {
			return nil, false
		}
		req := map[string]any{"op": "app.ask", "package": u.Package, "how": a.How}
		if a.Bare {
			req["key"] = a.URI
			return req, true
		}
		if a.How != "view" {
			req["q"] = q
			return req, true
		}
		uri := a.URI
		switch {
		case strings.Contains(uri, "{id}"):
			id := videoID(q)
			if id == "" {
				return nil, false
			}
			uri = strings.ReplaceAll(uri, "{id}", id)
		case uri == "{url}":
			// http(s) alone — a file:, an intent: or a javascript: address is not a page — and never the phone itself:
			// the office that lives in it answers there, and no other office drives that one (PhoneControl.ownScreen)
			at, err := address(q)
			if err != nil || (at.Scheme != "https" && at.Scheme != "http") || at.Host == "" || itself(at.Hostname()) {
				return nil, false
			}
			uri = at.String()
		default:
			if p := placeRe.FindStringSubmatch(q); p != nil && app == "waze" {
				// a point is Waze's `ll`; as `q` it would be looked for as words
				uri, q = strings.Replace(uri, "?q=", "?ll=", 1), p[1]+","+p[2]
			}
			// %20, not +: a geo: or a navigation address is no form, and shows a + as itself
			uri = strings.ReplaceAll(uri, "{q}", strings.ReplaceAll(url.QueryEscape(q), "+", "%20"))
		}
		req["uri"] = uri
		return req, true
	}
	return nil, false
}

// address is a web address as a person writes it, with or without its https://.
func address(q string) (*url.URL, error) {
	if !schemeRe.MatchString(q) {
		q = "https://" + q
	}
	return url.Parse(q)
}

var schemeRe = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9+.-]*://`)

// itself says whether a host is the phone's own: a loopback address in any spelling a browser takes, or *.localhost.
func itself(host string) bool {
	host = strings.ToLower(strings.TrimSuffix(host, "."))
	if host == "localhost" || strings.HasSuffix(host, ".localhost") {
		return true
	}
	if ip := net.ParseIP(host); ip != nil {
		return ip.IsLoopback() || ip.IsUnspecified()
	}
	// «127.1», «2130706433», «0x7f.1»: no name ends in a number, and a browser reads these as an address
	last := host[strings.LastIndex(host, ".")+1:]
	return last == "" || (last[0] >= '0' && last[0] <= '9')
}

// videoID is the id of a YouTube video, from itself or from any of its addresses, or "".
func videoID(q string) string {
	if at, err := address(q); err == nil && strings.Contains(at.Host, ".") {
		switch host := strings.TrimPrefix(strings.TrimPrefix(at.Host, "www."), "m."); host {
		case "youtu.be":
			q = strings.Trim(at.Path, "/")
		case "youtube.com", "music.youtube.com":
			q = at.Query().Get("v")
			for _, kind := range []string{"/shorts/", "/live/", "/embed/"} {
				if rest, ok := strings.CutPrefix(at.Path, kind); ok {
					q = strings.Trim(rest, "/")
				}
			}
		default:
			return ""
		}
	}
	if len(q) != 11 || strings.Trim(q, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") != "" {
		return ""
	}
	return q
}
