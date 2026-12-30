#!/bin/sh
# customize.sh — the node-side changes that let stock dsh live behind the platform's SSO edge.
#
# Written against @deepseek-ai/dsh 0.2.2-rc.3 (EXU-64). Every edit asserts its anchor occurs EXACTLY
# once, so a harness version bump that moves the code fails the image build loudly instead of
# shipping an app the console cannot open — and first looks for its own result, so a second run over
# the same tree says "already applied" instead of patching twice. 0.2.x ships its browser halves minified (`client.browser.js`)
# and renames their locals per build, so an anchor in a minified file names only what the minifier
# keeps (exported names, property names, string literals) — never a local function name.
set -eu
ROOT="${1:-.}"
CONN="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-client-connection/lib/index.js' | head -1)"
[ -n "$CONN" ] || { echo "customize: dsh-client-connection not found under $ROOT" >&2; exit 1; }

# ── who is signed in: the edge, and the office's own adapter ──────────────────────────────────
# Stock dsh authenticates a browser with a per-process launch token exchanged once on GET /?token=…
# for a signed cookie (`BrowserAuth.authenticate`, which every check — the index, /api, the operator
# credential — goes through). Behind the platform edge every request already carries the identity
# the office's sign-in established (X-authentik-username, added by Traefik's forwardAuth) — the same
# header every embedded first-party app trusts, because none of them has a login of its own. When
# DSH_TRUST_PROXY_AUTH_HEADER names that header, a request carrying it is a signed-in BROWSER; and the
# office's agent.v1 adapter (apps/azaria/adapter), which calls the harness on loopback with the action
# token entrypoint.sh minted into the volume, is one too — compared in constant time with the
# harness's own comparator. Without the env vars nothing changes. The Host/Origin trust fence
# (trustedHosts) stays as shipped: an authority it refuses is still refused. Owner-approved 2026-09-17.
node - "$CONN" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\tauthenticate(request, secure) {\n\t\tconst authority = requestAudience(request.headers, secure);'
const patched = anchor + '\n' +
  '\t\t// azaria customization: the edge\'s sign-in, or the office adapter\'s token, is a browser session.\n' +
  '\t\tconst binaToken = process.env.BINA_DS_API_TOKEN;\n' +
  '\t\tconst binaAuthz = header(request.headers, "authorization");\n' +
  '\t\tconst binaEdge = process.env.DSH_TRUST_PROXY_AUTH_HEADER;\n' +
  '\t\tconst binaByToken = binaToken !== undefined && binaToken.length >= 32 && binaAuthz !== undefined && binaAuthz.startsWith("Bearer ") && tokenMatches(binaAuthz.slice(7), binaToken);\n' +
  '\t\tconst binaByEdge = binaEdge !== undefined && binaEdge !== "" && header(request.headers, binaEdge.toLowerCase()) !== undefined;\n' +
  '\t\tif (authority !== void 0 && (binaByToken || binaByEdge)) {\n' +
  '\t\t\tconst binaNow = Date.now();\n' +
  '\t\t\treturn { version: COOKIE_PAYLOAD_VERSION, authority, issuedAt: binaNow, expiresAt: binaNow + this.maxAgeMilliseconds };\n' +
  '\t\t}'
const s = fs.readFileSync(file, 'utf8')
if (s.includes('const binaByEdge')) { console.log('customize: already applied (edge + adapter sign-in) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: authenticate anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (edge + adapter sign-in) ' + file)
JS

# ── who may say who is signed in ──────────────────────────────────────────────────────────────
# The port is on the office's shared network, so any app's container could send the identity header above and was let in
# as the signed-in person (DGO-4354; measured 2026-12-29 from another app's container: 401 without it, 200 with
# «nobody»). It is kept only from the peers of DSH_TRUST_PROXY_AUTH_PEERS — the edge, the console and the link proxy, the
# rule the app's other screen already keeps (adapter/ui.mjs peerAllowed) — and from this container itself; with no peers
# declared (a stand-alone run) it is kept from anyone, as before. Anyone else's is taken off the request at the HTTP
# server, before every check of the harness: the page, the API and the live socket at once (the page's check is given a
# request with no address, so it could not ask). A server's listeners run at once, one after another, so the names are
# resolved beside them: every 10 s, and when a stranger comes at most every 3 s (a recreated edge is known again at its
# next request); a name whose lookup fails for a moment keeps its last answer for five minutes at most, and none once DNS says it is gone.
WEBSERVER="$(find "$ROOT/node_modules/.pnpm" -path '*/dsh-host-webserver@*/node_modules/@deepseek-ai/dsh-host-webserver/lib/index.js' | head -1)"
[ -n "$WEBSERVER" ] || WEBSERVER="$(find "$ROOT/node_modules/.pnpm" -path '*/@deepseek-ai+dsh-host-webserver@*/node_modules/@deepseek-ai/dsh-host-webserver/lib/index.js' | head -1)"
[ -n "$WEBSERVER" ] || { echo "customize: dsh-host-webserver not found under $ROOT" >&2; exit 1; }
node - "$WEBSERVER" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\t\tthis.server.on("upgrade", (req, socket, head) => {\n'
const patched = '\t\t\t// azaria customization: the identity header is kept only from the office\'s edge.\n' +
  '\t\t\tthis.server.prependListener("request", binaEdgeOnly);\n\t\t\tthis.server.prependListener("upgrade", binaEdgeOnly);\n' + anchor
const rule = `
import { lookup as binaLookup } from "node:dns/promises";
import { networkInterfaces as binaInterfaces } from "node:os";
// azaria customization: who may say who is signed in (DGO-4354; apps/azaria/harness/customize.sh).
const binaEdgeOnly = (() => {
	const header = (process.env.DSH_TRUST_PROXY_AUTH_HEADER || "").toLowerCase();
	const names = (process.env.DSH_TRUST_PROXY_AUTH_PEERS || "").split(",").map((x) => x.trim()).filter(Boolean);
	if (header === "") return () => {};
	if (names.length === 0) { console.warn("[azaria] DSH_TRUST_PROXY_AUTH_PEERS is empty: the sign-in header is believed from anyone"); return () => {}; }
	const known = new Map();
	let at = 0, pending = false, said = 0;
	const refresh = () => {
		if (pending) return;
		pending = true;
		Promise.all(names.map(async (name) => {
			try { known.set(name, { at: Date.now(), list: (await binaLookup(name, { all: true })).map((a) => a.address) }); }
			catch (e) { if (e?.code === "ENOTFOUND" || Date.now() - (known.get(name)?.at ?? 0) > 300000) known.delete(name); }
		})).then(() => { at = Date.now(); pending = false; });
	};
	refresh();
	setInterval(refresh, 10000).unref();
	const ours = (ip) => ip.startsWith("127.") || ip === "::1" || [...known.values()].some((k) => k.list.includes(ip))
		|| Object.values(binaInterfaces()).some((rows) => rows?.some((a) => a.address === ip));
	return (req) => {
		if (req.headers[header] === undefined) return;
		const ip = String(req.socket.remoteAddress ?? "").replace(/^::ffff:/, "");
		if (ours(ip)) return;
		delete req.headers[header];
		if (Date.now() - at > 3000) refresh();
		if (Date.now() - said > 60000) { said = Date.now(); console.warn("[azaria] sign-in header refused: " + (ip || "no address") + " is not the office's edge"); }
	};
})();
`
const s = fs.readFileSync(file, 'utf8')
if (s.includes('binaEdgeOnly')) { console.log('customize: already applied (who may say who is signed in) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: upgrade anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, () => patched) + rule)
console.log('customize: patched (who may say who is signed in) ' + file)
JS

# ── the page "owns the host" behind the edge ──────────────────────────────────────────────────
# Stock dsh keeps the operator's settings (the Models page: providers, keys, catalog) readable
# and writable only from a LOOPBACK page — a remote browser gets a memory-only settings scope and
# the Models page fails with "settings are unavailable in this browser". The page authority here is
# the console or azaria.<domain>, never loopback, but it is reached only through the office's sign-in:
# the person looking at it IS the operator. So, under the same env switch as the sign-in above, the
# host injects one page global and the browser half counts it as "owns the host" — the very hook the
# harness reserves for shells that assemble their own transport (ClientTransportHooks.ownsHost).
node - "$CONN" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\twebCtx.on("webserver/index-inject", (table) => {\n\t\t\ttable.push({\n\t\t\t\tkind: "global",\n\t\t\t\tname: "__DSH_CONNECTION_RECOVERY__",\n\t\t\t\tvalue: recovery\n\t\t\t});'
const patched = anchor + '\n\t\t\t// azaria customization: behind the SSO edge the page is the operator\'s own surface.\n\t\t\tif (process.env.DSH_TRUST_PROXY_AUTH_HEADER) table.push({ kind: "global", name: "__DSH_PAGE_OWNS_HOST__", value: true });'
const s = fs.readFileSync(file, 'utf8')
if (s.includes('name: "__DSH_PAGE_OWNS_HOST__"')) { console.log('customize: already applied (page-owns-host row) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: index-inject anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (page-owns-host row) ' + file)
JS
CLIENT="$(dirname "$CONN")/client.browser.js"
[ -f "$CLIENT" ] || { echo "customize: $CLIENT not found" >&2; exit 1; }
node - "$CLIENT" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = 'isLoopback:transport?.ownsHost===true||'
const patched = 'isLoopback:transport?.ownsHost===true||globalThis.__DSH_PAGE_OWNS_HOST__===true||'
const s = fs.readFileSync(file, 'utf8')
if (s.includes('globalThis.__DSH_PAGE_OWNS_HOST__===true')) { console.log('customize: already applied (page-owns-host) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: isLoopback anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (page-owns-host) ' + file)
JS

# ── the app's own bundles load from under the console's path prefix ───────────────────────────
# The console frames this app under `/a/bina/` and injects `<base href="/a/bina/">`, and the
# platform's contract for an embedded app is relative URLs (platform-base/console/app.py). The
# harness keeps its boot manifest in a global (`__DSH_BOOT__`) whose every entry addresses its
# bundle at the ROOT — `/plugins/??@scope/pkg/client.js,…&rev=<hash>` — and a root-absolute URL
# IGNORES `<base>`: the console's own SPA fallback answered 200 `text/html` for a `<script>`, and the
# page reported "Failed to load plugins" (measured 2026-10-11, `ui-map`, the bina tile). So the load
# hook resolves the URL against the page's own base PATH — `/` when the harness IS the origin
# (azaria.<domain>, bina.<domain>), where this is a no-op.
HOSTBUNDLE="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-client-modules/lib/client.js' | head -1)"
[ -n "$HOSTBUNDLE" ] || { echo "customize: dsh-client-modules client.js not found under $ROOT" >&2; exit 1; }
node - "$HOSTBUNDLE" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = 'defaultLoadBundle=url=>new Promise((resolve,reject)=>{const el=document.createElement(`script`);el.async=true;el.src=url;'
const mounted = '(u=>{try{const p=new URL(document.baseURI||document.location.href).pathname.replace(/\\/+$/,"");return p!==""&&u.startsWith("/")&&!u.startsWith("//")?p+u:u}catch{return u}})(url)'
const patched = anchor.replace('el.src=url;', 'el.src=' + mounted + ';')
const s = fs.readFileSync(file, 'utf8')
if (s.includes('el.src=' + mounted + ';')) { console.log('customize: already applied (prefixed bundle urls) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: defaultLoadBundle anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (prefixed bundle urls) ' + file)
JS

# ── the copy button copies from inside a frame ────────────────────────────────────────────────
# The owner, 2026-10-09 14:50, with the tooltip „העתקה" showing under a message: «העתקה לא עובד».
# The window was HIS office's agent framed by ANOTHER office's console — cross-origin BY DESIGN — and
# in a cross-origin frame the async Clipboard API is denied by default (Permissions Policy
# `clipboard-write` allows `self`); the stock helper answered that refusal with `catch{return!1}` —
# no fallback, no message, and the button simply did nothing. The legacy path copies inside the same
# user gesture, which the policy does not gate, so the early return goes and the legacy path becomes
# the fallback it was written to be. The helper's NAME is the minifier's and changes per build, so it
# is matched by its body, and the body must occur exactly once.
FRONT="$(find "$ROOT/node_modules/.pnpm" -path '*dsh-web-frontend/dist/assets/index-*.js' | head -1)"
[ -n "$FRONT" ] || { echo "customize: dsh-web-frontend dist bundle not found under $ROOT" >&2; exit 1; }
node - "$FRONT" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const re = /(async function [A-Za-z0-9_$]+\(([A-Za-z_$][A-Za-z0-9_$]*)\)\{if\(navigator\.clipboard\?\.writeText\)try\{return await navigator\.clipboard\.writeText\(\2\),!0\}catch\{)return!1(\})/g
const s = fs.readFileSync(file, 'utf8')
if (!/navigator\.clipboard\.writeText\([A-Za-z_$][A-Za-z0-9_$]*\),!0\}catch\{return!1\}/.test(s) && /navigator\.clipboard\.writeText\([A-Za-z_$][A-Za-z0-9_$]*\),!0\}catch\{\}/.test(s)) { console.log('customize: already applied (clipboard fallback) ' + file); process.exit(0) }
const count = [...s.matchAll(re)].length
if (count !== 1) { console.error(`customize: writeClipboard anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(re, '$1$3'))
console.log('customize: patched (clipboard fallback) ' + file)
JS

# ── a failed DeepSeek call says why ───────────────────────────────────────────────────────────
# DGO-2758: the owner's turn failed with «DeepSeek Messages transport failed» ×5 and nothing else. The
# adapter turns ANY error that is not its own into that sentence and keeps the real one only as `cause`,
# which no session event, retry record or log carries — here it was the office vault's 500 (an I/O error
# on C:), found only in another container's log. The sentence now ends with the cause's own message and
# code («…: vault: deepseek-key could not be read — … (HTTP 500)», «…: fetch failed — ECONNRESET»): the
# code stays TRANSPORT, so the retry policy is unchanged. No key reaches it: the vault's refusals name the
# connection, never its value.
LLMDS="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-llm-deepseek/lib/index.js' | head -1)"
[ -n "$LLMDS" ] || { echo "customize: dsh-llm-deepseek not found under $ROOT" >&2; exit 1; }
node - "$LLMDS" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = 'throw new LlmError("DeepSeek Messages transport failed", "TRANSPORT", { cause: error });'
const patched = 'throw new LlmError("DeepSeek Messages transport failed" + ((why) => why ? ": " + why.slice(0, 300) : "")([error?.message, error?.cause?.code ?? error?.cause?.message].filter(Boolean).join(" — ")), "TRANSPORT", { cause: error });'
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (transport cause) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: transport-failed anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (transport cause) ' + file)
JS

# ── a step that called tools without thinking is sent with an empty thinking block ──────────────
# DGO-2758: the office's first step of a DeepSeek turn runs without reasoning (plugins/first-words), so the
# words come before any thinking; the steps after it think again. DeepSeek refuses a request in thinking mode
# whose history holds an assistant step with a tool call and no thinking block — HTTP 400 «The
# `content[].thinking` in the thinking mode must be passed back to the API» (measured on the HP, 2026-11-30)
# — and the same request with an empty thinking block first in that step is accepted, with thinking on and
# off alike (measured: four cases). The same refusal waits for anyone who turns a conversation's thinking on
# after a step without it, so the adapter now adds that block to such a step, and to no other.
node - "$LLMDS" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = 'const content = message.role === "assistant" ? assistant(message, options.model, onReplayDegrade) : '
const patched = 'const content = message.role === "assistant" ? ((b) => b.some((x) => x.type === "tool_use") && !b.some((x) => x.type === "thinking") ? [{ type: "thinking", thinking: "" }, ...b] : b)(assistant(message, options.model, onReplayDegrade)) : '
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (empty thinking for a bare tool step) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: assistant-content anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (empty thinking for a bare tool step) ' + file)
JS

# ── a step that can only speak: its request says «no tool now» ────────────────────────────────
# DGO-4540 (msg 8944): a reminder to say a word to the person was passed over, up to 26 commands. The step that
# `talk-between` orders is sent with `tool_choice: none` — DeepSeek's Messages API supports it in full — with the tools
# still declared, and the step after it is an ordinary one. The plugin is asked as the request is built, so what is sent
# and what the plugin remembers of it are one answer. Without the plugin the hook is absent and nothing changes.
node - "$LLMDS" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\t...options.tools === void 0 ? {} : { tools: options.tools.map((tool) => ({'
const patched = '\t\t// azaria customization (DGO-4540): plugins/talk-between says when a step may only speak.\n' +
  '\t\t...options.tools !== void 0 && globalThis[Symbol.for("bina.talk-between")]?.(options) === true ? { tool_choice: { type: "none" } } : {},\n' + anchor
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (a step that can only speak) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: request-tools anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, () => patched))
console.log('customize: patched (a step that can only speak) ' + file)
JS

# ── a file the agent creates gets the mode git and every shell give it ──────────────────────────────────
# DGO-3331 (the owner's msg 4676: Examplen's office «stopped working in the group»): stock dsh stages every write in a
# file it opens and forces 0600 (`writeFileAtomic`), and gives the result another mode only when it was handed one —
# the old file's on a replace, the source's on a move — so EVERY file Azaria's file tool creates is 0600 whatever
# the umask (what she writes from the shell already got the umask's mode).
# Where the checkout is root's and Azaria runs as root (Examplen's office), the Claude app's ordinary user
# (apps/bina-claude/desktop/40-root-traverse) could not read them: a 0600 mode empties the ACL's mask. On Examplen's
# office 16 tracked files were root 600 (apps/draw, apps/voice, info-center, the office's plan, all created by
# Azaria), the catalog failed to load in the Claude app, and its lanes ended their turns with msgs 73, 95 and 109
# open for days (measured 2026-12-13). A new file's staging file is now opened 0666 and not forced, so the kernel
# gives it what it gives git and a shell's `>`: the umask's mode (0644 under 022), or in a folder with a default ACL
# the ACL's — read AND write for the app's user, which an explicit 0644 would cut to read (DGO-3331's second
# reader). The staging folder stays 0700, so the content is private until it is published (renamed or linked into place); a replace and a
# move keep the mode they are handed, as before. Like a shell's `>`, a file Azaria creates that must be private is
# made so explicitly (chmod 600), as the office's keys and tokens already are.
FSLOCAL="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-fs-local/lib/index.js' | head -1)"
[ -n "$FSLOCAL" ] || { echo "customize: dsh-fs-local not found under $ROOT" >&2; exit 1; }
node - "$FSLOCAL" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\thandle = await open(tempPath, "wx", 384);\n\t\tawait handle.chmod(384);'
const patched = '\t\thandle = await open(tempPath, "wx", mode === void 0 ? 438 : 384);\n\t\tif (mode !== void 0) await handle.chmod(384);'
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (new file mode as the kernel gives it) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: staged-file mode anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (new file mode as the kernel gives it) ' + file)
JS

# ── a Windows file written whole stays a Windows file ─────────────────────────────────────────
# An edit gives a file back the line ends it had (restoreLineEndings); a whole-file write published the model's text as
# it came, and a model writes `\n`: a .cmd or .bat Azaria rewrote was left with Unix line ends, which cmd.exe misreads
# (measured 2026-12-28, tools/test_own_hands.mjs; DGO-4617). The write asks the file it replaces, as the edit does. Text
# that brings `\r\n` of its own is written as given, and so is a new file; one that cannot be read as text has no line ends.
node - "$FSLOCAL" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\t\tconst existing = await this.writeTarget(target, expected);\n'
const patched = anchor + '\t\t\tif (existing !== null && content.includes("\\n") && !content.includes("\\r\\n")) content = restoreLineEndings(content, await readForEdit(target.targetKey, target.displayPath, signal).then((r) => r.lineEndings, () => "LF"));\n'
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (a whole write keeps the line ends) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: writeText anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (a whole write keeps the line ends) ' + file)
JS

# ── a model that always thinks: no request with thinking "disabled" ────────────────────────────
# Owner msg 4992 (DGO-3506): choosing GLM-5.3 in Azaria and writing a message failed with Z.ai's
# INVALID_REQUEST 400, code 1210 — "This model always engages in thinking and cannot be disabled;
# please use low, high, or max". The provider row declares the levels it offers (low/high/max, no
# off), so the harness's model has thinkingLevelMap.off = null, and getSupportedThinkingLevels
# already leaves "off" out. But when no effort was chosen — no reasoningEffort on the request and no
# `reasoning` default on the provider — resolveReasoningLevel(undefined) stays undefined, pi-ai's
# zai thinkingFormat branch then sends `thinking: {type: "disabled"}`, and a model that cannot stop
# thinking refuses the whole request. Other thinking formats in pi-ai guard exactly this with
# `model.thinkingLevelMap?.off !== null`; the zai branch does not.
# Fix at the seam, generically: a model that does not offer "off" and was given no effort runs at
# the LOWEST level it supports (low), never with thinking disabled. A model that can turn thinking
# off, or that was given a level, is dispatched exactly as before.
LLMPI="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-llm-pi-ai/lib/index.js' | head -1)"
[ -n "$LLMPI" ] || { echo "customize: dsh-llm-pi-ai not found under $ROOT" >&2; exit 1; }
node - "$LLMPI" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\t\tconst reasoning = resolveReasoningLevel(model, options.reasoningEffort ?? profile.reasoning);'
const patched = '\t\t\tconst binaLevels = getSupportedThinkingLevels(model);\n' +
  '\t\t\tconst binaChosen = options.reasoningEffort ?? profile.reasoning;\n' +
  '\t\t\t// azaria customization: a model that cannot disable thinking gets its lowest level, not "disabled".\n' +
  '\t\t\tconst reasoning = resolveReasoningLevel(model, binaChosen ?? (binaLevels.includes("off") ? void 0 : binaLevels[0]));'
const s = fs.readFileSync(file, 'utf8')
if (s.includes('const binaChosen = options.reasoningEffort')) { console.log('customize: already applied (lowest thinking level for an always-thinking model) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: reasoning anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, patched))
console.log('customize: patched (lowest thinking level for an always-thinking model) ' + file)
JS

# ── the same provider's eyes: a picture on a model that takes none is read by one that does ────────
# DGO-3644 (msgs 5740/5748/5763): on glm-5.3, declared `input: [text]`, the owner's screenshot hit read_image →
# IMAGE_UNSUPPORTED_MODEL, and the session moved the work to Gemini — though glm-5.4 and glm-5.3-flash, the same
# provider's models, read that picture correctly (measured 2026-12-18). Stock dsh refuses a picture on such a route
# in three places: the prompt's admission (session-controller, «does not support image input»), the read_image tool
# (tool-fs), and the dispatch, which swaps every image of the history for a placeholder line (dsh-llm). Each now
# asks the office's reader (plugins/image-reader) first: the two gates let the picture in when the reader says the
# same provider has a model that reads it, and the dispatch hands its messages to the reader, which puts that
# model's reading where each image was. Only a route that DECLARES its input without `image` is asked about — one
# that declares nothing goes on as shipped. Without the plugin mounted (or BINA_IMAGE_READER_DISABLED=1) the hook
# is absent and all three behave exactly as shipped; a reader that fails leaves the harness's placeholder.
FSTOOL="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-tool-fs/lib/index.js' | head -1)"
LLMCORE="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-llm/lib/index.js' | head -1)"
SESSCTL="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-api-session-controller/lib/index.js' | head -1)"
for f in "$FSTOOL" "$LLMCORE" "$SESSCTL"; do [ -n "$f" ] || { echo "customize: a file of the image reader's seams is missing under $ROOT" >&2; exit 1; }; done
node - "$FSTOOL" "$LLMCORE" "$SESSCTL" <<'JS'
const fs = require('node:fs')
const [fsTool, llmCore, sessCtl] = process.argv.slice(2)
const HOOK = 'globalThis[Symbol.for("bina.image-reader")]'
const seams = [
  { file: fsTool, what: 'read_image asks the reader',
    anchor: '\tif (active.inputModalities === void 0 || !active.inputModalities.includes("image")) throw new ImageInputError(',
    patched: '\t// azaria customization (DGO-3644): the same provider\'s model that sees reads it (plugins/image-reader).\n' +
      `\tif (active.inputModalities !== void 0 && !active.inputModalities.includes("image") && ${HOOK} !== void 0 && await ${HOOK}.reads(provider, model)) return;\n` +
      '\tif (active.inputModalities === void 0 || !active.inputModalities.includes("image")) throw new ImageInputError(' },
  { file: llmCore, what: 'the dispatch puts the reading where the image was',
    anchor: 'if (modelInfo.inputModalities !== void 0 && !modelInfo.inputModalities.includes("image") && projectedMessages.some((message) => contentHasImage(message.content))) projectedMessages = projectImagesForTextModel(projectedMessages);',
    patched: 'if (modelInfo.inputModalities !== void 0 && !modelInfo.inputModalities.includes("image") && projectedMessages.some((message) => contentHasImage(message.content))) {\n' +
      '\t\t\t\t\t// azaria customization (DGO-3644): each image the same provider\'s model that sees could read becomes its reading.\n' +
      `\t\t\t\t\tif (${HOOK} !== void 0) try { projectedMessages = await ${HOOK}.project(projectedMessages, { provider: resolvedOptions.provider, model: resolvedOptions.model, signal: resolvedOptions.signal }); } catch {}\n` +
      '\t\t\t\t\tprojectedMessages = projectImagesForTextModel(projectedMessages);\n' +
      '\t\t\t\t}' },
  { file: sessCtl, what: 'a prompt with a picture asks the reader',
    anchor: 'if (model.inputModalities !== void 0 && !model.inputModalities.includes("image")) throw new RemoteError("session/attachment-invalid", ',
    patched: `if (model.inputModalities !== void 0 && !model.inputModalities.includes("image") && !(${HOOK} !== void 0 && await ${HOOK}.reads(current.provider, current.model))) throw new RemoteError("session/attachment-invalid", ` },
]
for (const { file, what, anchor, patched } of seams) {
  const s = fs.readFileSync(file, 'utf8')
  if (s.includes(patched)) { console.log(`customize: already applied (${what}) ${file}`); continue }
  const count = s.split(anchor).length - 1
  if (count !== 1) { console.error(`customize: image-reader anchor (${what}) matched ${count} times in ${file}`); process.exit(1) }
  fs.writeFileSync(file, s.replace(anchor, patched))
  console.log(`customize: patched (${what}) ${file}`)
}
// Each seam awaits, so it must sit in an async function: a release that moves an anchor into a plain one would
// make the module a SyntaxError at import — every session down, not one feature. The build refuses it here.
for (const { file, what } of seams) {
  try { require('node:child_process').execFileSync(process.execPath, ['--check', file], { stdio: 'pipe' }) } catch (error) {
    console.error(`customize: after the image-reader seam (${what}) ${file} does not parse:\n${String(error.stderr ?? error.message)}`)
    process.exit(1)
  }
}
JS

# A helper that failed says why (DGO-4608). The harness tells a parent only «failed before it finished»: the error is
# seen by the observer that marks the failure and dropped there. Its own notice already has a place for a reason
# (`diagnostic`, cut to the harness's own size), so the error's message is kept and handed to it.
SUBAGENT="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-subagent/lib/index.js' | head -1)"
[ -n "$SUBAGENT" ] || { echo "customize: dsh-subagent is missing under $ROOT" >&2; exit 1; }
node - "$SUBAGENT" <<'JS'
const fs = require('node:fs')
const file = process.argv[2]
let s = fs.readFileSync(file, 'utf8')
const seams = [
  ['the reason is kept',
    '\tchild.ctx.on("agent/error", ({ agent }) => {\n\t\tif (agent !== child) return;\n\t\tactivation.failureAt = child.session.seq;\n',
    '\tchild.ctx.on("agent/error", ({ agent, error }) => {\n\t\tif (agent !== child) return;\n\t\tactivation.failureWhy = failureMessage(error); // azaria customization (DGO-4608)\n\t\tactivation.failureAt = child.session.seq;\n'],
  ['the reason is told',
    '\t\t\tstopReason: "error"\n\t\t};\n\t}\n\treturn {\n\t\toutput,\n\t\tstopReason\n\t};\n}\n',
    '\t\t\tstopReason: "error"\n\t\t};\n\t}\n\treturn {\n\t\toutput,\n\t\tstopReason,\n\t\t...stopReason === "error" && activation.failureWhy ? { diagnostic: limitSubagentDiagnostic(activation.failureWhy) } : {}\n\t};\n}\n'],
]
for (const [what, anchor, patched] of seams) {
  if (s.includes(patched)) { console.log(`customize: already applied (${what}) ${file}`); continue }
  const count = s.split(anchor).length - 1
  if (count !== 1) { console.error(`customize: helper-failure anchor (${what}) matched ${count} times in ${file}`); process.exit(1) }
  s = s.replace(anchor, () => patched)
  console.log(`customize: patched (${what}) ${file}`)
}
fs.writeFileSync(file, s)
JS

# ── a model with a big window and no compaction row of its own ──────────────────────────────────
# DGO-4607. `modelPolicies` matches an exact provider/model, and a cloud route offers whatever its provider's catalog
# ships (tools/cloud-routes.mjs), so most big models have no row and got the global's numbers, which are made for a local
# route of 2k–32k: the first condensation at 0.8 of the window (800,000 of Claude's million, where the owner asked for
# 250,000, msg 3698), and a summary cut at 1,024 tokens, which a thinking model spends before its first word — the
# condensation then fails. The window is known where the budget is computed, so the rule is there, once for every model:
# from 100,000 tokens up, without a row: condensed at 0.45 of the window, at least 90,000 (GLM's number, DGO-3663) and at
# most 250,000 with 120,000 kept (the owner's) — earlier when the answer's reservation and the summary leave less room; a
# summary of up to 32,768 tokens (16,384 under 180,000), and never more than the model can write: pi-ai sends the number
# it is given (gpt-4-turbo writes 4,096 and refuses a request for more), so its adapter cuts a condensation's to the
# model's own. A row, a small window, and a window the reservation nearly fills go on as shipped.
# tools/test_compaction_windows.mjs § 5.
COMPACT="$(find "$ROOT/node_modules/.pnpm" -path '*/node_modules/@deepseek-ai/dsh-compaction-basic/lib/index.js' | head -1)"
[ -n "$COMPACT" ] || { echo "customize: dsh-compaction-basic is missing under $ROOT" >&2; exit 1; }
node - "$COMPACT" <<'JS'
const fs = require('node:fs')
const file = process.argv[2]
let s = fs.readFileSync(file, 'utf8')
const rule = `/** azaria customization (DGO-4607): the policy of a model with a big window and no row of its own. */
function bigWindowPolicy(config, policy, contextWindow, reserved) {
	const { provider, model } = policy.target;
	if (!(contextWindow >= 1e5) || config.modelPolicies.some((row) => row.provider === provider && row.model === model)) return policy;
	const summary = contextWindow >= 18e4 ? 32768 : 16384;
	const threshold = Math.floor(Math.min(25e4, Math.max(9e4, contextWindow * .45), contextWindow - reserved - summary));
	if (!(threshold >= 4e4)) return policy;
	const { retainRatio, ...rest } = policy;
	return deepFreeze({
		...rest,
		thresholdRatio: threshold / contextWindow,
		headroomTokens: summary,
		retainTokens: Math.floor(Math.min(threshold * .25, 2e4) + Math.max(0, threshold - 15e4)),
		maxTokens: summary
	});
}
`
const before = '/** Choose an explicit retention form or inherit the already-resolved fallback. */\n'
const seams = [
  ['a big window: the rule', before, rule + before],
  ['a big window: when to condense',
    'const spec = resolveCompactSpec(policy, info.context.contextWindow, reservedCompletionTokens(header, info.defaultMaxTokens));',
    'const reserved = reservedCompletionTokens(header, info.defaultMaxTokens), spec = resolveCompactSpec(bigWindowPolicy(this.config, policy, info.context.contextWindow, reserved), info.context.contextWindow, reserved);'],
  ['a big window: the summary\'s size',
    '\t\tconst config = target === void 0 ? this.config : resolveTargetPolicy(this.config, target);\n\t\treturn summarizeWithLlm(',
    '\t\tlet config = target === void 0 ? this.config : resolveTargetPolicy(this.config, target);\n\t\tif (target !== void 0) {\n\t\t\tconst info = await this.ctx.llm.resolveModelInfo(target.provider, target.model, signal).catch(() => void 0);\n\t\t\tif (info?.context !== void 0) config = bigWindowPolicy(this.config, config, info.context.contextWindow, info.defaultMaxTokens ?? 0);\n\t\t}\n\t\treturn summarizeWithLlm('],
]
for (const [what, anchor, patched] of seams) {
  if (s.includes(patched)) { console.log(`customize: already applied (${what}) ${file}`); continue }
  const count = s.split(anchor).length - 1
  if (count !== 1) { console.error(`customize: compaction anchor (${what}) matched ${count} times in ${file}`); process.exit(1) }
  s = s.replace(anchor, () => patched)
  console.log(`customize: patched (${what}) ${file}`)
}
fs.writeFileSync(file, s)
JS
node - "$LLMPI" <<'JS'
const fs = require('node:fs')
const [file] = process.argv.slice(2)
const anchor = '\t\t\t\t\t...options.maxTokens === void 0 ? {} : { maxTokens: options.maxTokens },\n'
const patched = '\t\t\t\t\t// azaria customization (DGO-4607): a summary is not asked for in more tokens than the model writes.\n' +
  '\t\t\t\t\t...options.maxTokens === void 0 ? {} : { maxTokens: options.purpose === "compaction" && model.maxTokens > 0 ? Math.min(options.maxTokens, model.maxTokens) : options.maxTokens },\n'
const s = fs.readFileSync(file, 'utf8')
if (s.includes(patched)) { console.log('customize: already applied (a summary the model can write) ' + file); process.exit(0) }
const count = s.split(anchor).length - 1
if (count !== 1) { console.error(`customize: request-cap anchor matched ${count} times in ${file}`); process.exit(1) }
fs.writeFileSync(file, s.replace(anchor, () => patched))
console.log('customize: patched (a summary the model can write) ' + file)
JS

# The interface's language is no longer patched here: 0.2.x made the active language the `locale`
# row's own config, so the office's Hebrew default is DECLARED in harness/profile/cordis.patch.yml.
