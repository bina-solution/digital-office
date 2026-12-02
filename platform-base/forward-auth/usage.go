package main

// usage.go — the office's use by person (0.4, v040-117). The edge's own log names no user (its user field is
// `-`), and this service logged sign-ins, not use; so «who used which app, how much» was not measured. Now each
// request this service lets through for a signed-in person writes, at most once per calendar minute per person
// and host:
//
//	forward-auth: use: user="galit" host="mail.example.org"
//
// The security app reads it back (netparse.forward_auth_use → its use_min table): a line is a minute in which the
// person's browser asked that app for something — a screen that polls counts while it is open. The host without its
// port, never the path, never the address (nobody reads it, and it is a person's).

import (
	"log"
	"net"
	"strings"
	"sync"
	"time"
)

const useKeep = 20000 // (person, host) pairs remembered before the memory is emptied

type useNotes struct {
	mu   sync.Mutex
	last map[string]int64 // the calendar minute (unix minutes) of the last line, per person and host
}

// note writes the use line once per calendar minute per person and host.
func (u *useNotes) note(user, host string, now time.Time) {
	host = strings.ToLower(strings.TrimSpace(host))
	if h, _, err := net.SplitHostPort(host); err == nil {
		host = h
	}
	if user == "" || host == "" {
		return
	}
	key, minute := user+"\x00"+host, now.Unix()/60
	u.mu.Lock()
	if u.last == nil || len(u.last) >= useKeep {
		u.last = map[string]int64{}
	}
	if u.last[key] == minute {
		u.mu.Unlock()
		return
	}
	u.last[key] = minute
	u.mu.Unlock()
	log.Printf("forward-auth: use: user=%q host=%q", user, host)
}
