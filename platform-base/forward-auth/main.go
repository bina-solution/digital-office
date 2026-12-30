// forward-auth — the office's identity service, as one Go binary.
//
// It replaces authentik in layers 1–2: 1132 MB and 4 containers become one static binary that does
// the one job the estate actually uses (forward-auth) and nothing else. DESIGN AND MIGRATION:
// context/private/docs/core-go-forward-auth.md, which also states what authentik does here that this does NOT.
//
// Build (release):  go build -trimpath -ldflags "-s -w" . && go test ./...
// Cross-compile for every OS from one host: GOOS=windows|darwin|linux GOARCH=amd64|arm64 go build .
// That property is not free — it is why the module is stdlib-only and the build is CGO_ENABLED=0.
package main

import (
	"bufio"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

func main() {
	hashOnly := flag.Bool("hash", false, "read a password on stdin and print the users-file entry, then exit")
	healthAt := flag.String("health", "", "GET this URL and exit 0 iff it answers 2xx, then exit (for a HEALTHCHECK on a scratch image)")
	firstRunOnly := flag.Bool("first-run", false, "read a first-run code on stdin; while there is no users file, keep its sha256 as the setup file (setup.go), then exit")
	inviteOnly := flag.Bool("invite", false, "read «user email [display]» on stdin; keep an invitation's sha256 and print its one-time code (invite.go), then exit")
	inviteAdmin := flag.Bool("invite-admin", false, "with -invite: the person joins admins, not people — the lines that are admins only by the fallback are named admins in the same write (invite.go)")
	invitesOnly := flag.Bool("invites", false, "print the live invitations — user, email, display, expiry; never a code (invite.go), then exit")
	revokeOnly := flag.Bool("revoke-invite", false, "read a user name on stdin and drop its invitation (invite.go), then exit")
	importOnly := flag.Bool("import-users", false, "read a users file on stdin and keep it as the users file where there is none yet (setup.go), then exit")
	doorOnly := flag.Bool("door-code", false, "print a one-time link that approves the browser opening it as a device (device.go), then exit")
	enterOnly := flag.Bool("enter-link", false, "print a one-time link that signs the browser opening it in as the office's agent (enter.go), then exit")
	enterRd := flag.String("enter-rd", "", "with -enter-link: where the signed-in browser goes (an address of this office)")
	guestOnly := flag.Bool("guest-link", false, "print a one-time link that lets one person in for some hours with everything one account may do (guest.go), then exit")
	guestFor := flag.String("guest-for", "", "with -guest-link: the person's name, as the card greets them")
	guestAs := flag.String("guest-as", "", "with -guest-link: the account of the users file they act as")
	guestHours := flag.Int("guest-hours", 6, "with -guest-link: the hours until the link and the sign-in end")
	guestOffset := flag.Int("guest-offset", 0, "with -guest-link: the office's seconds east of UTC, for the hour on the card")
	guestList := flag.Bool("guests", false, "print the guests whose hour has not come; never a code (guest.go), then exit")
	guestRevoke := flag.String("guest-revoke", "", "end this guest now: the link and every session it made (guest.go), then exit")
	secondReset := flag.String("second-reset", "", "forget this account's second step (a lost phone); it enrols again at its next sign-in (second.go), then exit")
	localAdd := flag.Bool("local-key-add", false, "read «public key (base64) [account]» on stdin and enrol it as a key of the app on this computer (localkey.go), then exit")
	localName := flag.String("local-key-name", "", "with -local-key-add: what the key is called in the list")
	localList := flag.Bool("local-keys", false, "print the enrolled local keys — id, account, day, name (localkey.go), then exit")
	localRevoke := flag.Bool("local-key-revoke", false, "read a local key's id on stdin and revoke it (localkey.go), then exit")
	tgLink := flag.Bool("telegram-link", false, "read «user telegram-user-id» (or «user -») on stdin and link (unlink) the account's sign-in code to that Telegram chat (code_telegram.go), then exit")
	tgList := flag.Bool("telegram-links", false, "print every account's linked Telegram chat (code_telegram.go), then exit")
	flag.Parse()
	officeDomain = env("FORWARD_AUTH_OFFICE_DOMAIN", "") // Azaria's address (mail.go, enter.go)
	if *tgLink || *tgList {
		l := &tgLinks{path: linksPath(env("FORWARD_AUTH_CODE_FILE", defaultCodeFile))}
		if *tgList {
			os.Exit(listTelegram(l, os.Stdout))
		}
		os.Exit(linkTelegram(l, env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), os.Stdin, os.Stdout))
	}
	if *localAdd || *localList || *localRevoke {
		lk := &localKeys{path: env("FORWARD_AUTH_LOCAL_KEYS_FILE", defaultLocalKeysFile)}
		switch {
		case *localAdd:
			os.Exit(addLocalKey(lk, env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), *localName,
				secondAccounts(env("FORWARD_AUTH_SECOND_STEP", "")), os.Stdin, os.Stdout, time.Now()))
		case *localList:
			os.Exit(listLocalKeys(lk, os.Stdout))
		default:
			os.Exit(revokeLocalKey(lk, os.Stdin, os.Stdout))
		}
	}
	if *secondReset != "" {
		os.Exit(resetSecond(env("FORWARD_AUTH_SECOND_FILE", defaultSecondFile), *secondReset))
	}
	if *enterOnly {
		os.Exit(mintEnterLink(&enterCodes{path: env("FORWARD_AUTH_ENTER_FILE", defaultEnterFile)},
			env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), env("FORWARD_AUTH_INVITES_FILE", defaultInvitesFile),
			env("FORWARD_AUTH_EXTERNAL_URL", ""), *enterRd, os.Stdout, time.Now()))
	}

	if *guestOnly || *guestList || *guestRevoke != "" {
		gs := &guests{path: env("FORWARD_AUTH_GUESTS_FILE", defaultGuestsFile)}
		switch {
		case *guestOnly:
			os.Exit(mintGuest(gs, env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), env("FORWARD_AUTH_EXTERNAL_URL", ""),
				*guestFor, *guestAs, *guestHours, *guestOffset, os.Stdout, time.Now()))
		case *guestList:
			os.Exit(listGuests(gs, os.Stdout, time.Now()))
		default:
			os.Exit(revokeGuest(gs, *guestRevoke, os.Stdout, time.Now()))
		}
	}

	if *doorOnly {
		os.Exit(mintDoorCode(&doorCodes{path: env("FORWARD_AUTH_DOOR_FILE", defaultDoorFile)},
			env("FORWARD_AUTH_EXTERNAL_URL", ""), os.Stdout, time.Now()))
	}

	if *firstRunOnly {
		os.Exit(writeFirstRun(env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), env("FORWARD_AUTH_SETUP_FILE", defaultSetupFile),
			os.Stdin, os.Stdout))
	}
	if *inviteOnly || *invitesOnly || *revokeOnly {
		iv := &invites{path: env("FORWARD_AUTH_INVITES_FILE", defaultInvitesFile), usersFile: env("FORWARD_AUTH_USERS_FILE", defaultUsersFile)}
		switch {
		case *inviteOnly:
			os.Exit(mintInvite(iv, os.Stdin, os.Stdout, time.Now(), *inviteAdmin))
		case *invitesOnly:
			os.Exit(listInvites(iv, os.Stdout, time.Now()))
		default:
			os.Exit(revokeInvite(iv, os.Stdin, os.Stdout, time.Now()))
		}
	}
	if *importOnly {
		os.Exit(importUsers(env("FORWARD_AUTH_USERS_FILE", defaultUsersFile), os.Stdin, os.Stdout))
	}

	if *hashOnly {
		line, err := bufio.NewReader(os.Stdin).ReadString('\n')
		if err != nil && line == "" {
			log.Fatalf("forward-auth: -hash: nothing on stdin: %v", err)
		}
		h, err := hashPassword(strings.TrimRight(line, "\r\n"))
		if err != nil {
			log.Fatalf("forward-auth: -hash: %v", err)
		}
		fmt.Println(h)
		return
	}

	if *healthAt != "" {
		c := &http.Client{Timeout: 5 * time.Second}
		resp, err := c.Get(*healthAt)
		if err != nil {
			log.Fatalf("forward-auth: -health: %v", err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode < 200 || resp.StatusCode > 299 {
			log.Fatalf("forward-auth: -health: %s answered %d", *healthAt, resp.StatusCode)
		}
		return
	}

	cfg, err := configFromEnv()
	if err != nil {
		// Refuse to start, loudly. WHY this is fatal rather than a warning with defaults: the one
		// value it complains about is the cookie signing key. A service that starts without one
		// signs every session with an empty key, and then anybody on the office network can mint a
		// cookie naming the owner. There is no safe default for a secret.
		log.Fatalf("forward-auth: %v", err)
	}
	// The agent's line is Azaria's (enter.go, DGO-3813): an office whose line still says «agent agent@office.local
	// סוכן-הלשכה» has it rewritten here, before the file is read; a file with no such line is left as it is.
	if _, err := os.Stat(cfg.usersFile); err == nil {
		if name, wrote, err := ensureAgent(cfg.usersFile, env("FORWARD_AUTH_INVITES_FILE", defaultInvitesFile), false); err != nil {
			log.Printf("forward-auth: the agent's line was not brought up to date: %v", err)
		} else if wrote {
			log.Printf("forward-auth: the agent's line is Azaria's now: %s %s %s", name, agentEmail(), agentShown())
		}
	}
	// A fresh office has no users file yet, only a first-run code (setup.go); every other office has
	// its file, and a missing one is still fatal — the message says which of the two is absent.
	firstRun, err := loadSetup(cfg.usersFile, cfg.setupFile)
	if err != nil {
		log.Fatalf("forward-auth: %v", err)
	}
	live, err := newLiveUsers(cfg.usersFile, firstRun.pending())
	if err != nil {
		log.Fatalf("forward-auth: %v", err)
	}
	users := live.cur
	if firstRun.pending() {
		log.Printf("forward-auth: no owner yet — first-run setup is open at %s/setup with the code the office printed", cfg.external)
	}

	s := &server{
		users:        users,
		live:         live,
		firstRun:     firstRun,
		invites:      &invites{path: env("FORWARD_AUTH_INVITES_FILE", defaultInvitesFile), usersFile: cfg.usersFile},
		handoff:      newHandoff([]byte(cfg.secret)),
		limit:        newLimiter(),
		sign:         &signer{key: []byte(cfg.secret), ttl: cfg.sessionTTL, path: env("FORWARD_AUTH_SIGNOUT_FILE", defaultSignoutFile)},
		external:     cfg.external,
		consoleHost:  cfg.consoleHost,
		secureCookie: strings.HasPrefix(cfg.external, "https://"),
		cookieDomain: cfg.cookieDomain,
		underDomain:  cfg.underDomain,
		suffixes:     cfg.suffixes,
		legacy:       cfg.legacySessions,
		legacyKey:    legacySigningKey(cfg.legacySecretKey),
		edgeToken:    []byte(cfg.edgeToken),
		// «חשבונות» reads the accounts here (accounts_api.go); unset = the door is not there
		accountsToken: []byte(cfg.accountsToken),
		// the address gate (access.go, v040-106): the security app's list; unset = no gate
		access: newAccessGate(env("FORWARD_AUTH_ACCESS_FILE", "")),
		doors:  &doorCodes{path: env("FORWARD_AUTH_DOOR_FILE", defaultDoorFile)},
		enters: &enterCodes{path: env("FORWARD_AUTH_ENTER_FILE", defaultEnterFile)},
		guests: &guests{path: env("FORWARD_AUTH_GUESTS_FILE", defaultGuestsFile)},
		// signing in with a code (code.go): the relay and sender the mail app contributes, empty = off; the sender the
		// telegram app contributes, kept only where the office's setting says on (off by default)
		codes: newMailCodes(env("FORWARD_AUTH_CODE_FILE", defaultCodeFile),
			env("FORWARD_AUTH_CODE_SMTP", ""), env("FORWARD_AUTH_CODE_FROM", "")).
			withTelegram(env("FORWARD_AUTH_CODE_TELEGRAM", ""), env("FORWARD_AUTH_CODE_TELEGRAM_ON", "")),
	}
	go s.access.keepReading(accessBeat, nil) // for as long as it runs: a quiet DGO's gate is heard too (access.go)
	if s.codes.mailOn() {
		log.Printf("forward-auth: sign-in by a mailed code: on, through %s as %s", s.codes.relay, s.codes.from)
	} else {
		log.Printf("forward-auth: sign-in by a mailed code: off (no relay, or a sender the world cannot answer)")
	}
	if s.codes.tgOn() {
		log.Printf("forward-auth: sign-in by a code on Telegram: on, through %s, to the chats linked in %s", s.codes.tg, s.codes.links.path)
		s.codes.botName() // asked now, off the first request
	} else {
		log.Printf("forward-auth: sign-in by a code on Telegram: off (FORWARD_AUTH_CODE_TELEGRAM_ON is not on, or no telegram app)")
	}
	if len(s.accountsToken) > 0 {
		log.Printf("forward-auth: the accounts are read at %s by the accounts app's token, on the office's network only", accountsAPIPath)
	}
	s.sign.loadSignouts(time.Now()) // sign-outs kept from before this start (v040-122)
	// the trusted intermediaries in front of the edge (limit.go clientIP, v040-113): empty — none — by default
	if raw := strings.TrimSpace(env("FORWARD_AUTH_TRUSTED_PROXIES", "")); raw != "" {
		nets, bad := trustedNets(raw)
		trustedProxies = nets
		log.Printf("forward-auth: %d trusted intermediaries in front of the edge (%d entries skipped)", len(nets), bad)
	}
	legacyNote := "authentik cookies NOT accepted"
	if s.legacy != nil {
		legacyNote = fmt.Sprintf("accepting %d live authentik session(s) until %s",
			len(s.legacy.bySID), s.legacy.latest.UTC().Format(time.RFC3339))
	}
	log.Printf("forward-auth: listening on %s · %d user(s) · %s · cookies %s · return-to bounded to %s · %s",
		cfg.listen, len(users.byName), cfg.external,
		map[bool]string{true: "Secure", false: "plain (http edge)"}[s.secureCookie],
		strings.Join(cfg.suffixes, " "), legacyNote)
	// One line, at boot, about the password family — the number the window watches fall to zero.
	// It names no user and no hash: `users.legacy` is a count and nothing else.
	if users.legacy > 0 {
		log.Printf("forward-auth: %d of %d user(s) authenticate from an authentik %s hash, verified as-is; "+
			"the credential plane re-writes them in this service's own family when it next writes the file",
			users.legacy, len(users.byName), legacyScheme)
	}
	// Who opens the office's admins' apps (DGO-1755, users.go: effective). Counts only, no name.
	if !users.namesAdmin() {
		bare := 0
		for _, u := range users.byName {
			if len(u.Groups) == 0 {
				bare++
			}
		}
		log.Printf("forward-auth: the users file names no admin (group %s) besides the agent's own line: the %d account(s) whose line has no group "+
			"count as admins of this office; name the admins in the file to end this", adminGroup, bare)
	}

	// The second step for the accounts FORWARD_AUTH_SECOND_STEP names (second.go, EXU-46 harvested from Exampleu's
	// office): in front of the routes, /login's POST for those names and /second; with none named, the sign-in is
	// exactly as before.
	secondStep = secondAccounts(env("FORWARD_AUTH_SECOND_STEP", ""))
	if len(secondStep) > 0 {
		log.Printf("forward-auth: a second step at sign-in for %d account(s)", len(secondStep))
	}
	s.secondBook = newSecondBook(env("FORWARD_AUTH_SECOND_FILE", defaultSecondFile))
	handler := s.withSecondStep(s.routes(), s.secondBook, secondStep)
	srv := &http.Server{
		Addr:              cfg.listen,
		Handler:           handler,
		ReadHeaderTimeout: 10 * time.Second, // a slow-loris header is the cheapest way to hold a worker
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       90 * time.Second,
	}
	ln, err := listen(cfg.listen)
	if err != nil {
		log.Fatalf("forward-auth: %v", err)
	}
	// The local-key door (localkey.go, DGO-2793): a second listener, published on the machine's loopback only and
	// never routed by the edge. Unset — the default — and there is no such door. One that is asked for and cannot
	// open is fatal: an app that was promised the door would otherwise meet a refused connection for ever.
	if at := env("FORWARD_AUTH_LOCAL_LISTEN", ""); at != "" {
		s.localKeys = &localKeys{path: env("FORWARD_AUTH_LOCAL_KEYS_FILE", defaultLocalKeysFile)}
		lln, err := listen(at)
		if err != nil {
			log.Fatalf("forward-auth: the local-key door: %v", err)
		}
		enrolled, err := s.localKeys.list()
		if err != nil {
			log.Printf("forward-auth: the local-key door: the keys were not read (%v): no key signs in until they are", err)
		}
		log.Printf("forward-auth: the local-key door: listening on %s · %d key(s)", at, len(enrolled))
		lsrv := &http.Server{
			Handler:           s.localDoor(),
			ReadHeaderTimeout: 10 * time.Second,
			ReadTimeout:       15 * time.Second,
			WriteTimeout:      15 * time.Second,
			IdleTimeout:       30 * time.Second,
		}
		go func() { log.Fatal(lsrv.Serve(lln)) }()
	}
	log.Fatal(srv.Serve(ln))
}

// listen opens FORWARD_AUTH_LISTEN: a TCP address (":9078", as the container is given it), or
// "unix:<absolute path>" — the phone's native core (DGO-1090), where loopback is shared by every app on
// the phone and a socket in the app's own directory is reached by this app alone. A socket left by a
// process that died — its connect refused — is replaced; one that answers, or fails any other way (a
// full backlog, another owner's), is not, and anything else at that path is never removed; the new
// socket is its owner's alone. One process starts it (the app's service): two starting at the same
// moment could both find the old socket dead.
func listen(addr string) (net.Listener, error) {
	path, isUnix := strings.CutPrefix(addr, "unix:")
	if !isUnix {
		return net.Listen("tcp", addr)
	}
	if !filepath.IsAbs(path) {
		return nil, fmt.Errorf("FORWARD_AUTH_LISTEN=%s: a socket's path is absolute", addr)
	}
	if len(path) > 107 { // sun_path's 108 bytes, its NUL aside: longer fails only as bind's "invalid argument"
		return nil, fmt.Errorf("FORWARD_AUTH_LISTEN=%s: %d bytes, and a socket's path is at most 107", addr, len(path))
	}
	if st, err := os.Lstat(path); err == nil {
		if st.Mode()&os.ModeSocket == 0 {
			return nil, fmt.Errorf("FORWARD_AUTH_LISTEN=%s: %s is there and is not a socket", addr, path)
		}
		c, err := net.DialTimeout("unix", path, time.Second)
		if err == nil {
			c.Close()
			return nil, fmt.Errorf("FORWARD_AUTH_LISTEN=%s: another process answers on it", addr)
		}
		if !errors.Is(err, syscall.ECONNREFUSED) {
			return nil, fmt.Errorf("FORWARD_AUTH_LISTEN=%s: %v — not taken over", addr, err)
		}
		if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
			return nil, err
		}
	}
	ln, err := net.Listen("unix", path)
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0o600); err != nil {
		ln.Close()
		return nil, err
	}
	return ln, nil
}

// ── configuration ────────────────────────────────────────────────────────────────────────────────
//
// Everything comes from the environment, because that is how this platform passes a fact to a
// container (`app.json` → `.generated/`). The one file there is, the users file, must load at boot,
// and is re-read when it changes (live.go).

type config struct {
	listen       string
	external     string
	consoleHost  string // FORWARD_AUTH_CONSOLE_HOST: the console as the edge serves it (account.go consoleURL)
	cookieDomain string
	underDomain  string
	secret       string
	usersFile    string
	setupFile    string
	sessionTTL   time.Duration
	suffixes     []string
	// The migration pair. BOTH or NEITHER: a snapshot with no key cannot verify a cookie (and would
	// only be a place to relax the signature later), and a key with no snapshot would accept a
	// signature over a session authentik may already have retired. Off is the default and is a
	// complete, working service — it simply challenges a browser holding authentik's cookie, and the
	// person signs in again with the password that still verifies.
	legacySecretKey  string
	legacySessions   *legacySessions
	legacySessionsAt string
	edgeToken        string // FORWARD_AUTH_EDGE_TOKEN: the phone's native core's (handlers.go fromCore)
	accountsToken    string // FORWARD_AUTH_ACCOUNTS_TOKEN: the accounts app's, for GET /api/accounts (accounts_api.go)
}

const (
	defaultListen    = ":9000"
	defaultUsersFile = "/etc/forward-auth/users"
	defaultSetupFile = "/etc/forward-auth/setup"
	// 14 days, authentik's own session length (review finding F3): traefik cannot carry a Set-Cookie
	// on a 2xx, so there is no sliding renewal, and 12 h asked the owner for his password twice a day.
	defaultSession = 14 * 24 * time.Hour
	// A signing key shorter than the hash it feeds is the weak link in an otherwise sound cookie.
	minSecretLen = 32
)

func configFromEnv() (*config, error) {
	c := &config{
		listen:       env("FORWARD_AUTH_LISTEN", defaultListen),
		external:     strings.TrimRight(env("FORWARD_AUTH_EXTERNAL_URL", ""), "/"),
		consoleHost:  strings.TrimSpace(env("FORWARD_AUTH_CONSOLE_HOST", "")),
		cookieDomain: env("FORWARD_AUTH_COOKIE_DOMAIN", ""),
		underDomain:  env("FORWARD_AUTH_SESSION_UNDER", ""),
		secret:       env("FORWARD_AUTH_SECRET", ""),
		usersFile:    env("FORWARD_AUTH_USERS_FILE", defaultUsersFile),
		setupFile:    env("FORWARD_AUTH_SETUP_FILE", defaultSetupFile),
		sessionTTL:   defaultSession,
	}

	var missing []string
	if c.external == "" {
		missing = append(missing, "FORWARD_AUTH_EXTERNAL_URL")
	}
	if c.secret == "" {
		missing = append(missing, "FORWARD_AUTH_SECRET")
	}
	// A return-to that is not bounded is an open redirect, and the bound is a deployment fact (which
	// hosts this office serves), not something this program can infer from a request it is trying to
	// authenticate. So it is required, and there is no default.
	hosts := env("FORWARD_AUTH_ALLOWED_HOSTS", "")
	if strings.TrimSpace(hosts) == "" {
		missing = append(missing, "FORWARD_AUTH_ALLOWED_HOSTS")
	}
	if len(missing) > 0 {
		return nil, fmt.Errorf("refusing to start without %s", strings.Join(missing, ", "))
	}
	if len(c.secret) < minSecretLen {
		return nil, fmt.Errorf("FORWARD_AUTH_SECRET is %d bytes; a cookie signing key needs at least %d", len(c.secret), minSecretLen)
	}
	// the phone's machine, behind its native core (fromCore): a token as strong as a signing key, or none
	if c.edgeToken = env("FORWARD_AUTH_EDGE_TOKEN", ""); c.edgeToken != "" && len(c.edgeToken) < minSecretLen {
		return nil, fmt.Errorf("FORWARD_AUTH_EDGE_TOKEN is %d bytes; it needs at least %d", len(c.edgeToken), minSecretLen)
	}
	// the accounts app's (accounts_api.go): a token as strong as a signing key, or none — and none closes no sign-in, so
	// a short one is said and left off rather than refusing to start
	if c.accountsToken = env("FORWARD_AUTH_ACCOUNTS_TOKEN", ""); c.accountsToken != "" && len(c.accountsToken) < minSecretLen {
		log.Printf("forward-auth: FORWARD_AUTH_ACCOUNTS_TOKEN is %d bytes, under %d: the accounts door stays closed", len(c.accountsToken), minSecretLen)
		c.accountsToken = ""
	}
	if !strings.HasPrefix(c.external, "http://") && !strings.HasPrefix(c.external, "https://") {
		return nil, errors.New("FORWARD_AUTH_EXTERNAL_URL must be an absolute http(s) URL, e.g. http://auth.localhost")
	}
	for _, h := range strings.Split(hosts, ",") {
		if h = strings.TrimSpace(h); h != "" {
			c.suffixes = append(c.suffixes, h)
		}
	}
	if ttl := env("FORWARD_AUTH_SESSION_TTL", ""); ttl != "" {
		d, err := time.ParseDuration(ttl)
		if err != nil || d <= 0 {
			return nil, fmt.Errorf("FORWARD_AUTH_SESSION_TTL %q is not a positive duration", ttl)
		}
		c.sessionTTL = d
	}

	// The migration pair, both-or-neither, and the file must LOAD: a snapshot configured but
	// unreadable is a service that silently refuses every pre-swap session, which is the one failure
	// this whole file exists to prevent.
	c.legacySecretKey = env("FORWARD_AUTH_LEGACY_SECRET", "")
	c.legacySessionsAt = env("FORWARD_AUTH_LEGACY_SESSIONS", "")
	switch {
	case c.legacySecretKey == "" && c.legacySessionsAt == "":
		// Off. Nothing to do: this is the steady state after step 7.
	case c.legacySecretKey == "" || c.legacySessionsAt == "":
		return nil, errors.New("FORWARD_AUTH_LEGACY_SECRET and FORWARD_AUTH_LEGACY_SESSIONS must be set together " +
			"(the first verifies authentik's cookie, the second says which of its sessions are still live)")
	default:
		ls, err := loadLegacySessions(c.legacySessionsAt)
		if err != nil {
			return nil, fmt.Errorf("FORWARD_AUTH_LEGACY_SESSIONS: %w", err)
		}
		c.legacySessions = ls
	}
	return c, nil
}

func env(name, fallback string) string {
	if v, ok := os.LookupEnv(name); ok {
		return v
	}
	return fallback
}
