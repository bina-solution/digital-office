package main

// refusal.go — why a browser that CARRIED a session cookie was sent to sign in (EXU-157, harvested from Exampleu's
// office, 2026-11-28).
//
// Exampleu, 27.11 08:47 UTC: the console, opened from the owner's own address, was sent to sign in, and nothing recorded could
// say whether that browser had no session (Telegram's in-app browser opening a link) or had one this gate refused (a
// session lost in a restart). Now the gate says it — in its OWN log only: the answer to the browser stays exactly
// what it was (session.go: one error for every reason, so an outsider learns nothing about a forgery). Never the
// cookie's value, never the name inside it; at most one line per address and reason a minute, so a page polling
// every few seconds cannot flood the log. A request with no cookie at all is a person not signed in: nothing to say.

import (
	"log"
	"net/http"
	"sync"
	"time"
)

const (
	refusalLogEvery = time.Minute
	refusalLogKeys  = 1000 // distinct (address, reason) lines a minute at most; past it, one «suppressed» line
)

type refusalLog struct {
	mu         sync.Mutex
	last       map[string]time.Time
	pruned     time.Time
	suppressed int
	saidAt     time.Time
}

var refused = &refusalLog{}

// allow says whether key may be logged at now, and remembers that it was. The map never holds more than
// refusalLogKeys fresh keys: an address rotating through an IPv6 /64 is ONE key (clientKey, as limit.go counts
// it), and a flood of distinct keys beyond the cap is counted and said once a minute, never logged line by line.
func (l *refusalLog) allow(key string, now time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.last == nil {
		l.last = map[string]time.Time{}
	}
	if t, ok := l.last[key]; ok && now.Sub(t) < refusalLogEvery {
		return false
	}
	if now.Sub(l.pruned) >= refusalLogEvery { // at most once a minute: forget what can no longer hold a line back
		for k, t := range l.last {
			if now.Sub(t) >= refusalLogEvery {
				delete(l.last, k)
			}
		}
		l.pruned = now
	}
	if len(l.last) >= refusalLogKeys {
		l.suppressed++
		if now.Sub(l.saidAt) >= refusalLogEvery {
			log.Printf("forward-auth: session refused: %d more refusals not logged this minute (too many addresses)", l.suppressed)
			l.suppressed, l.saidAt = 0, now
		}
		return false
	}
	l.last[key] = now
	return true
}

// noteRefusal logs why r's session cookie was refused, when r carried one. Called on the refusal path only, with
// the users snapshot the gate judged the cookie against.
func (s *server) noteRefusal(r *http.Request, users *userStore) {
	if _, err := r.Cookie(cookieName); err != nil {
		return
	}
	now := time.Now()
	_, why := s.sign.readWhy(r, now, users)
	if why == "" || why == refusedNoCookie {
		return
	}
	ip := clientIP(r)
	if !refused.allow(clientKey(ip)+" "+why, now) {
		return
	}
	host := r.Header.Get("X-Forwarded-Host")
	if len(host) > 100 {
		host = host[:100]
	}
	log.Printf("forward-auth: session refused: reason=%s host=%q ip=%q", why, host, ip)
}
