#!/usr/bin/env python3
"""apps/community — the proof a person sees: at the phone profile, sign up a new member, open «כללי», send a message.

    python3 phone_signup.py <base url> <out dir> [--resolve host:ip]

The phone profile is the office's own (scripts/ui-coverage/view-profiles.yaml, «mobile»: 390×844, ×3, touch, the
Pixel 7 user agent). Shots: <out>/01-welcome.png, 02-register.png, 03-home.png, 04-room.png, 05-message.png (fail.png when a
step does not come). Prints the new member's id and exits 0 only when the message is in the room's timeline, nothing
covers the room (no toast, no pop-up), a message's words have at least 200px and no reader's avatar covers them. Each
run signs up a NEW member (qa_<time>); its password is random and never printed. Once the proof is taken the member
redacts its message and deactivates itself, so the public community keeps no trace of the run (--keep leaves them).
Run where Playwright and Chromium are (the browser42 image has both), e.g.
    docker run --rm --network traefik-network -v "$PWD/apps/community/qa:/qa:ro" -v "$PWD/ci-artifacts/community:/out" \
      --entrypoint python3 mydgo-browser42-task-runner:latest -I /qa/phone_signup.py http://community.localhost /out \
      --resolve community.localhost:<the edge's address>
"""
import argparse
import secrets
import sys
import time

from playwright.sync_api import sync_playwright

PHONE = {
    "viewport": {"width": 390, "height": 844}, "device_scale_factor": 3, "is_mobile": True, "has_touch": True,
    "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/134.0.6998.35 Mobile Safari/537.36",
    "locale": "he-IL",
}


def clean(page, step, who=""):
    """What a member sees on a phone (DGO-2591): no toast or pop-up over the room, a message's words in a column a
    person reads (the newest message, or the newest that names `who`), and no reader's avatar over any words. A phone
    has no pointer, so the mouse that clicked leaves the timeline before the shot (Element shows a message's action
    bar under it). Returns the message's width in CSS pixels."""
    page.mouse.move(360, 700)          # the empty middle of the space bar, at the phone's end
    page.wait_for_timeout(800)
    # The one toast that is wanted: after a member's first message Element offers to notify on a reply — what brings a
    # member back. It is known by the words the community gave it (web/office/translations.json).
    seen = page.evaluate("""(who) => {
        const shown = e => e.getClientRects().length > 0;
        const over = [...document.querySelectorAll('.mx_Toast_toast, .mx_Dialog, [role=dialog], [role=alertdialog]')]
            .filter(shown).map(e => e.innerText.replace(/\\s+/g, ' ').slice(0, 80))
            .filter(t => !t.includes('קבלו התראה כשעונים לכם'));
        const bodies = [...document.querySelectorAll('.mx_EventTile_body')].filter(shown);
        const body = bodies.filter(b => b.innerText.includes(who)).pop();
        const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
        const covered = [...document.querySelectorAll('.mx_ReadReceiptGroup')].filter(shown)
            .filter(r => bodies.some(b => [...b.getClientRects()].some(l => hit(r.getBoundingClientRect(), l)))).length;
        return {over, covered, width: body ? Math.round(body.getBoundingClientRect().width) : null};
    }""", who)
    if seen["over"]:
        raise RuntimeError(f"{step}: something covers the room on a phone: {seen['over']}")
    if seen["width"] is None:
        raise RuntimeError(f"{step}: no message{' of ' + who if who else ''} is shown in the room")
    if seen["width"] < 200:
        raise RuntimeError(f"{step}: a message has {seen['width']}px for its words — it wraps every few words on a phone")
    if seen["covered"]:
        raise RuntimeError(f"{step}: {seen['covered']} readers' avatars cover a message's words")
    return seen["width"]


def flow(page, base, out, user, password, message):
    # The address as a person opens it — no deep link, the case where Element sends a phone to its mobile guide.
    page.goto(base + "/", wait_until="domcontentloaded")
    page.locator(".mx_WelcomePage_body h1").wait_for(timeout=60000)
    if "mobile_guide" in page.url:
        raise RuntimeError(f"a phone was sent to Element's mobile guide: {page.url}")
    page.wait_for_timeout(1500)
    print("dir:", page.evaluate("document.documentElement.dir"), "lang:", page.evaluate("document.documentElement.lang"))
    page.screenshot(path=f"{out}/01-welcome.png")

    page.locator(".mx_WelcomePage_body a[href=\"#/register\"]").click()
    page.locator("#mx_RegistrationForm_username").wait_for(timeout=60000)
    page.fill("#mx_RegistrationForm_username", user)
    page.fill("#mx_RegistrationForm_password", password)
    page.fill("#mx_RegistrationForm_passwordConfirm", password)
    page.wait_for_timeout(800)
    page.screenshot(path=f"{out}/02-register.png")
    page.locator(".mx_Login_submit, form input[type=submit], form button[type=submit]").first.click()

    # Signed up: the server has joined the member to the community's rooms (auto_join_rooms). On a phone Element folds
    # its room list away, so the member enters «כללי» from the home page (home.html), as a person would.
    lobby = page.locator('.mx_HomePage_body a[href^="#/room/%23lobby"]')
    lobby.wait_for(timeout=120000)
    page.wait_for_timeout(2000)
    page.screenshot(path=f"{out}/03-home.png")
    lobby.click()
    composer = page.locator(".mx_BasicMessageComposer_input, [contenteditable=true][role=textbox]").first
    composer.wait_for(timeout=60000)
    page.wait_for_timeout(1500)
    clean(page, "the room")
    page.screenshot(path=f"{out}/04-room.png")

    composer.click()
    composer.type(message)
    page.keyboard.press("Enter")
    page.locator(".mx_EventTile_body, .mx_EventTile .mx_MTextBody").filter(has_text=user).first.wait_for(timeout=60000)
    page.wait_for_timeout(2500)
    width = clean(page, "the message", user)
    page.screenshot(path=f"{out}/05-message.png")
    print(f"member: @{user} · message sent and shown in «כללי»: {message} · nothing over the room · "
          f"a message's words have {width}px of the phone's 390")
    return 0


def leave_no_trace(page, user, password, message):
    """The community is public: once the shots are taken, the run's member redacts its own message and deactivates its
    own account (it leaves the rooms), from inside the page so a --resolve run reaches the same address. Older runs'
    members are the office admin's to remove: ./dgo community tidy."""
    return page.evaluate("""async ({user, password, message}) => {
        const api = location.origin + '/_matrix/client/v3';
        const call = async (method, path, body, token) => {
            const r = await fetch(api + path, {method, signal: AbortSignal.timeout(20000),
                body: body === undefined ? undefined : JSON.stringify(body),
                headers: {'Content-Type': 'application/json', ...(token ? {Authorization: 'Bearer ' + token} : {})}});
            return [r.status, await r.json().catch(() => ({}))];
        };
        const id = {type: 'm.id.user', user};
        const [signed, login] = await call('POST', '/login', {type: 'm.login.password', identifier: id, password});
        if (signed !== 200) return 'no member to remove (' + signed + ')';
        const t = login.access_token, server = login.user_id.split(':').slice(1).join(':');
        const tile = [...document.querySelectorAll('[data-event-id]')].filter(e => e.innerText.includes(message)).pop();
        let redacted = false;
        if (!tile) redacted = 'none sent';
        else {
            const [, room] = await call('GET', '/directory/room/' + encodeURIComponent('#lobby:' + server), undefined, t);
            const [r] = await call('PUT', '/rooms/' + encodeURIComponent(room.room_id) + '/redact/' +
                encodeURIComponent(tile.dataset.eventId) + '/qa' + Date.now(), {reason: 'QA test'}, t);
            redacted = r === 200;
        }
        let [d, body] = await call('POST', '/account/deactivate', {}, t);
        if (d === 401) [d] = await call('POST', '/account/deactivate', {auth: {type: 'm.login.password', identifier: id, password, session: body.session}}, t);
        return 'its message ' + (redacted === 'none sent' ? 'never sent' : redacted ? 'redacted' : 'NOT redacted') + ' · its account ' + (d === 200 ? 'deactivated' : 'NOT deactivated (' + d + ')');
    }""", {"user": user, "password": password, "message": message})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("out")
    ap.add_argument("--resolve", help="host:ip — reach the host at this address (a run inside the office's network)")
    ap.add_argument("--keep", action="store_true", help="leave the run's member and its message in the community")
    a = ap.parse_args()
    user = "qa_" + time.strftime("%m%d%H%M%S")
    password = secrets.token_urlsafe(18)
    message = f"שלום מהבדיקה של DGO-2591 — {user}"
    args = ["--no-sandbox"]
    if a.resolve:
        host, ip = a.resolve.rsplit(":", 1)
        args.append(f"--host-resolver-rules=MAP {host} {ip}")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/chromium", args=args)
        page = b.new_context(**PHONE).new_page()
        try:
            return flow(page, a.base.rstrip("/"), a.out, user, password, message)
        except Exception:
            page.screenshot(path=f"{a.out}/fail.png")
            print("failed at", page.url, "— the screen is in fail.png", file=sys.stderr)
            raise
        finally:
            if not a.keep:
                try:
                    done = leave_no_trace(page, user, password, message)
                    print(f"clean-up of @{user}: {done}" + (" — ./dgo community tidy removes the rest" if "NOT" in done else ""),
                          file=sys.stderr if "NOT" in done else sys.stdout)
                except Exception as e:
                    print(f"@{user} is still in the community ({e}) — ./dgo community tidy removes it", file=sys.stderr)
            b.close()


if __name__ == "__main__":
    sys.exit(main())
