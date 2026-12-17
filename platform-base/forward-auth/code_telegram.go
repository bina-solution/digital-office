package main

// code_telegram.go — the Telegram road of signing in with a code (code.go; the owner's msg 1980, DGO-2632).
//
// WHY: «התחברות עם קוד במייל או בטלגרם». The same six digits, the same store and limits as the mailed code; another way
// to the person: the office's bot writes the code to the account's own Telegram chat.
//
// WHERE THE CHAT COMES FROM — this service's own store, never another app's records (the second reader): the file
// `telegram` beside the codes, «name chat_id» a line, written only from the office's shell (`dgo forward-auth
// telegram <user> <id>`, -telegram-link) — the same hands as the users file and the invitations. A chat taken from a
// record other services may write («ישויות», whose token n8n flows and document imports hold) would let any of them
// send the owner's code to their own Telegram. The id is a number: a phone or a @username can change hands, an id
// cannot. The person's Telegram as the office knows it is the entity's `telegram` field — the id linked here is that
// one, entered there beside the phone.
//
// THE SENDER is the telegram app's (apps/telegram/signin_code.py), contributed by that app (app.json `contributes.env`:
// FORWARD_AUTH_CODE_TELEGRAM): {chat_id, code} in a POST body inside the office's network, and the bot writes one fixed
// sentence. A base service names no app (G9): without the telegram app the value is empty and the road stays shut.
// What answers to that name on the office's network sees every Telegram code in clear — the telegram container is part
// of the front door here, as the mail relay is on the mail road.
//
// OFF UNTIL THE OFFICE SAYS ON: FORWARD_AUTH_CODE_TELEGRAM_ON=on (forward-auth's compose, empty by default). The front
// door of every office gains a road only where someone chose it.

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

// linksPath is the Telegram links file beside the codes file (/etc/forward-auth/telegram).
func linksPath(codeFile string) string { return filepath.Join(filepath.Dir(codeFile), "telegram") }

// withTelegram keeps the telegram app's sender when the office's setting says on ("on", "1", "true", "yes").
func (m *mailCodes) withTelegram(url, setting string) *mailCodes {
	switch strings.ToLower(strings.TrimSpace(setting)) {
	case "on", "1", "true", "yes":
		m.tg = strings.TrimSpace(url)
	}
	return m
}

// botName is the bot's @name the card names, as last asked of the telegram app; a stale name (ten minutes; fifteen
// seconds after a failure — the telegram app may start after this service) is asked again OFF the request, so a
// telegram app that hangs never holds the sign-in page. "" until it answers — the card then says «the office's bot»
// without a link.
func (m *mailCodes) botName() string {
	if !m.tgOn() {
		return ""
	}
	m.botMu.Lock()
	defer m.botMu.Unlock()
	keep := 10 * time.Minute
	if m.bot == "" {
		keep = 15 * time.Second
	}
	if !m.botBusy && (m.botAt.IsZero() || time.Since(m.botAt) >= keep) {
		m.botBusy = true
		go m.refreshBot()
	}
	return m.bot
}

// refreshBot asks the telegram app the bot's @name and keeps it (botName starts it; main warms it at the start).
func (m *mailCodes) refreshBot() {
	name := m.tgAsk(m.tg)
	m.botMu.Lock()
	m.bot, m.botAt, m.botBusy = name, time.Now(), false
	m.botMu.Unlock()
}

// tgSendHTTP hands a code to the telegram app in a POST body inside the office's network — never in a URL. Its refusal
// is returned with any copy of the code taken out, so no log line can carry it.
func tgSendHTTP(url string, chat int64, code string) error {
	body, _ := json.Marshal(map[string]any{"chat_id": chat, "code": code})
	ctx, cancel := context.WithTimeout(context.Background(), mailCodeSendTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusOK {
		return nil
	}
	var d struct {
		Detail any `json:"detail"`
	}
	_ = json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&d)
	return fmt.Errorf("the telegram app answered %d: %s", resp.StatusCode,
		strings.ReplaceAll(fmt.Sprint(d.Detail), code, "······"))
}

// tgBotHTTP is the bot's @name from the telegram app's GET; "" when it does not say.
func tgBotHTTP(url string) string {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return ""
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return ""
	}
	defer resp.Body.Close()
	var d struct {
		Bot string `json:"bot"`
	}
	if resp.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(resp.Body, 4096)).Decode(&d) != nil {
		return ""
	}
	return okBotName(d.Bot)
}

// okBotName is a Telegram username as Telegram allows one (5–32 of letters, digits, _), else "": it goes into a link.
func okBotName(s string) string {
	if len(s) < 5 || len(s) > 32 {
		return ""
	}
	for _, r := range s {
		if !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9' || r == '_') {
			return ""
		}
	}
	return s
}

// tgLinks is each account's Telegram chat for the code road: «name chat_id uid» a line. The uid is the account's as the
// users file says it when the link was made: a name removed and invited again is a new account with a new uid
// (invite.go mints one), and the old person's chat is not its chat (the second reader's second round).
type tgLinks struct{ path string }

type tgLink struct {
	ID  int64
	UID string
}

// maxChatID is the largest id a Telegram user has room for (52 bits, Telegram's own bound for user ids).
const maxChatID = 1<<52 - 1

// okChatID is a Telegram user's id: a positive number, as Telegram writes it (no sign, no leading zero), in its bound.
func okChatID(s string) (int64, bool) {
	if s == "" || s[0] == '0' || len(s) > 16 {
		return 0, false
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			return 0, false
		}
	}
	n, err := strconv.ParseInt(s, 10, 64)
	return n, err == nil && n > 0 && n <= maxChatID
}

// all is the file's links (a line that does not parse is dropped).
func (l *tgLinks) all() (map[string]tgLink, error) {
	raw, err := os.ReadFile(l.path)
	if errors.Is(err, os.ErrNotExist) {
		return map[string]tgLink{}, nil
	}
	if err != nil {
		return nil, err
	}
	out := map[string]tgLink{}
	sc := bufio.NewScanner(bytes.NewReader(raw))
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) == 3 {
			if id, ok := okChatID(f[1]); ok {
				out[f[0]] = tgLink{ID: id, UID: f[2]}
			}
		}
	}
	return out, nil
}

// chat is the account's linked chat while the account is the one it was linked for (its uid), else 0 — and 0 when the
// file cannot be read: no code goes anywhere guessed.
func (l *tgLinks) chat(name, uid string) int64 {
	if l == nil || uid == "" {
		return 0
	}
	all, err := l.all()
	if err != nil {
		return 0
	}
	if k, ok := all[name]; ok && k.UID == uid {
		return k.ID
	}
	return 0
}

// set links name (of uid) to id, or unlinks it with id 0 — the whole file rewritten under its lock.
func (l *tgLinks) set(name, uid string, id int64) error {
	return flocked(l.path+".lock", func() error {
		all, err := l.all()
		if err != nil {
			return err
		}
		if id == 0 {
			delete(all, name)
		} else {
			all[name] = tgLink{ID: id, UID: uid}
		}
		names := make([]string, 0, len(all))
		for n := range all {
			names = append(names, n)
		}
		sort.Strings(names)
		var b strings.Builder
		for _, n := range names {
			fmt.Fprintf(&b, "%s %d %s\n", n, all[n].ID, all[n].UID)
		}
		return replaceFile(l.path, []byte(b.String()))
	})
}

// linkTelegram is -telegram-link: «user chat_id» on stdin (chat_id `-` unlinks), the user one of the users file's
// accounts that signs in. It prints what the file now says for that account.
func linkTelegram(l *tgLinks, usersFile string, in io.Reader, out io.Writer) int {
	line, _ := bufio.NewReader(in).ReadString('\n')
	f := strings.Fields(line)
	if len(f) != 2 {
		fmt.Fprintln(out, "forward-auth: -telegram-link: want «user telegram-user-id» (or «user -» to unlink)")
		return 2
	}
	users, err := loadUsers(usersFile)
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -telegram-link: the users file: %v\n", err)
		return 1
	}
	u := users.byName[f[0]]
	if u == nil || u.unusable || u.UID == "" {
		fmt.Fprintf(out, "forward-auth: -telegram-link: %q is not an account that signs in here\n", f[0])
		return 1
	}
	var id int64
	if f[1] != "-" {
		var ok bool
		if id, ok = okChatID(f[1]); !ok {
			fmt.Fprintf(out, "forward-auth: -telegram-link: %q is not a Telegram user id (a positive number — not a phone, not a @name)\n", f[1])
			return 2
		}
	}
	if err := l.set(u.Name, u.UID, id); err != nil {
		fmt.Fprintf(out, "forward-auth: -telegram-link: %v\n", err)
		return 1
	}
	if id == 0 {
		fmt.Fprintf(out, "%s: no Telegram\n", u.Name)
	} else {
		fmt.Fprintf(out, "%s: Telegram %d\n", u.Name, id)
	}
	return 0
}

// listTelegram is -telegram-links: every account's linked chat, one a line.
func listTelegram(l *tgLinks, out io.Writer) int {
	all, err := l.all()
	if err != nil {
		fmt.Fprintf(out, "forward-auth: -telegram-links: %v\n", err)
		return 1
	}
	names := make([]string, 0, len(all))
	for n := range all {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		fmt.Fprintf(out, "%s %d\n", n, all[n].ID)
	}
	return 0
}
