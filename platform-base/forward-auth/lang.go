package main

// lang.go — every page this app shows, in the office's language (DGO-3313, the owner msg 4658: «ללקוחות אמריקאים
// אסור שיופיע עברית בשום מקום»). The office has ONE language: `language:` in platform.state.yaml, compiled into the
// registry's locale.json (platform/manager/reconcile.py, DGO-971) — the file the console and every app read, mounted
// here read-only. Until now this app read nothing, so an English office's first screen, its sign-in, was Hebrew.
//
// The pages are written in Hebrew (ui/pages.html, second.go). For any other language, a finished page is said once
// through that language's dictionary, ui/lang/<code>.json — each Hebrew phrase as it is rendered, and its translation
// — so a message a handler hands the page (an error, a role, a problem card) is said in the page's language too,
// without every handler knowing about languages. The longest phrase wins where two start at one place. A phrase the
// dictionary lacks stays Hebrew, and both lang_test.go and `dgo lang crawl` read that red. A third language is one
// more file in ui/lang, plus its date in day(), the eye's words in reveal.js, and its dir here if right to left.

import (
	"embed"
	"encoding/json"
	"html"
	"os"
	"sort"
	"strings"
	"sync"
	"time"
)

//go:embed ui/lang/*.json
var langFiles embed.FS

// sourceLang is the language the pages are written in: said as they are, with no dictionary.
const sourceLang = "he"

// localeFile is the compiled locale.json (docker-compose.yml mounts the registry); unset, the office is Hebrew.
var localeFile = os.Getenv("FORWARD_AUTH_LOCALE_FILE")

var lang = struct {
	sync.Mutex
	code string    // the office's language as last read
	at   time.Time // when locale.json was last read: a change of language reaches the pages within langTTL
	says map[string]*strings.Replacer
}{code: sourceLang, says: map[string]*strings.Replacer{}}

const langTTL = 5 * time.Second

// officeLang is the office's language: locale.json's `active`, when it names a language this app has a dictionary
// for; otherwise the language the pages are written in. An unreadable file keeps what was read last.
func officeLang() string {
	lang.Lock()
	defer lang.Unlock()
	if localeFile == "" || time.Since(lang.at) < langTTL {
		return lang.code
	}
	lang.at = time.Now()
	b, err := os.ReadFile(localeFile)
	if err != nil {
		return lang.code
	}
	var doc struct {
		Active string `json:"active"`
	}
	if json.Unmarshal(b, &doc) != nil {
		return lang.code
	}
	code := strings.ToLower(strings.TrimSpace(doc.Active))
	if code != sourceLang && sayer(code) == nil {
		code = sourceLang // a language with no dictionary here is said in the pages' own
	}
	lang.code = code
	return code
}

// sayer is code's dictionary as one replacer, built once; nil when ui/lang has no file for it. Called under lang's lock.
func sayer(code string) *strings.Replacer {
	if r, ok := lang.says[code]; ok {
		return r
	}
	var r *strings.Replacer
	if b, err := langFiles.ReadFile("ui/lang/" + code + ".json"); err == nil {
		var dict map[string]string
		if json.Unmarshal(b, &dict) == nil {
			r = replacer(code, dict)
		}
	}
	lang.says[code] = r
	return r
}

// replacer turns a dictionary into one pass over a page: the <html> element's lang and dir, then every phrase,
// longest first (a Replacer tries its pairs in order at each place), each also as html/template escapes it inside
// a value it was handed («צ'אט» arrives as «צ&#39;אט»).
func replacer(code string, dict map[string]string) *strings.Replacer {
	he := make([]string, 0, len(dict))
	for k := range dict {
		he = append(he, k)
	}
	sort.Slice(he, func(i, j int) bool {
		if len(he[i]) != len(he[j]) {
			return len(he[i]) > len(he[j])
		}
		return he[i] < he[j]
	})
	dir := "ltr" // every language with a dictionary here is written left to right; Hebrew, the source, has none
	pairs := []string{`lang="he" dir="rtl"`, `lang="` + code + `" dir="` + dir + `"`}
	for _, k := range he {
		pairs = append(pairs, k, dict[k])
		if e := html.EscapeString(k); e != k {
			pairs = append(pairs, e, html.EscapeString(dict[k]))
		}
	}
	return strings.NewReplacer(pairs...)
}

// speak is a finished page in the office's language: as written for a Hebrew office, through the dictionary for another.
func speak(page []byte) []byte {
	code := officeLang()
	if code == sourceLang {
		return page
	}
	lang.Lock()
	r := sayer(code)
	lang.Unlock()
	if r == nil {
		return page
	}
	return []byte(r.Replace(string(page)))
}

// say is one text this app sends outside a page — the sign-in code's mail — in the office's language.
func say(text string) string { return string(speak([]byte(text))) }

// day is a date as the office's language writes it: 14.12.2026 in Hebrew, Dec 14, 2026 in English.
func day(t time.Time) string {
	if officeLang() == "en" {
		return t.Format("Jan 2, 2006")
	}
	return t.Format("02.01.2006")
}
