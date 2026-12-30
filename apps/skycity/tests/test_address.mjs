// A neighbour's card and the sheet of our own house, with a page of paper: node tests/test_address.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "address-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
class El {                                                    // as much of an element as address.js asks for
  constructor(tag) { Object.assign(this, { tag, kids: [], dataset: {}, on: {}, attrs: {}, textContent: "", hidden: false, disabled: false, open: false, writes: 0 }); }
  append(...k) { this.kids.push(...k.filter((x) => x !== "")); } replaceChildren(...k) { this.writes++; this.kids = k.filter((x) => x !== ""); } setAttribute(k, v) { this.attrs[k] = v; } addEventListener(k, f) { this.on[k] = f; }
  showModal() { this.open = true; } close() { this.open = false; }
  all(f, out = []) { for (const k of this.kids) if (k instanceof El) { if (f(k)) out.push(k); k.all(f, out); } return out; }
  querySelectorAll(q) { assert.equal(q, "button:not(.x)"); return this.all((e) => e.tag === "button" && e.className !== "x"); }
  text() { return [this.textContent, ...this.kids.map((k) => (k instanceof El ? k.text() : k))].join(" "); }
}
const page = {}, head = new El("head"), body = new El("body"); globalThis.document = { createElement: (t) => new El(t), getElementById: (id) => (page[id] ||= new El("div")), head, body };
globalThis.location = new URL("https://skycity.old.console.example.co.il/#/street");
const said = [], answers = []; globalThis.fetch = async (url, o) => { said.push([url, o.method || "GET", o.body && JSON.parse(o.body), o.headers]); const [code, d] = answers.shift(); return { ok: code < 400, status: code, json: async () => d }; };
try {
  for (const f of ["kit", "street", "address"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { address, refusal, standing, seen, doorOf, way } = await import(join(dir, "address.mjs")), { number, consoleOf } = await import(join(dir, "street.mjs")), T = (he) => he, E = (he, en) => en, N = String;

  // ── an address, and a door ──
  assert.deepEqual([number(1, T), number(1, E), number(0, T), number(null, E)], ["שדרות ענן 1", "1 Cloud Boulevard", "שדרות ענן", "Cloud Boulevard"], "a DGO with no number says no number");
  const door = (u) => { const l = new URL(u), { base, here } = consoleOf(l); return doorOf(l, base, here); };
  assert.deepEqual(["https://skycity.old.console.example.co.il/", "https://console.example.co.il/a/skycity.old/", "https://console.example.co.il/a/skycity/", "http://console.example.co.il/a/skycity/", "https://console.localhost/a/skycity/", "http://console.localhost:8080/a/skycity/", "http://10.0.0.7/a/skycity/", "https://skycity.example.co.il/"].map(door),
    ["console.example.co.il/skycity.old", "console.example.co.il/skycity.old", "console.example.co.il/skycity", "", "", "", "", ""], "a door is a console on the internet");
  assert.deepEqual(way("console.example.co.il/skycity.old"), { host: "console.example.co.il", href: "https://console.example.co.il/go/skycity.old" }); for (const bad of ["", null, "javascript:alert(1)", "https://a.example/x", "a.example", "a.example/x?y", "a.example/../x"]) assert.equal(way(bad), null, bad);

  // ── another's house ──
  const house = { id: "exw", plot: 3, no: 12, he: "EXW", en: "EXW", up: true, door: "", apps: [{ id: "exw:0", name: "יומן", name_en: "Calendar" }] }, open = { ...house, door: "console.exw.example/skycity" };
  assert.equal(seen(house, T, N).facts, "שדרות ענן 12 · יישום אחד", "its own number, not the plot it was given in this world"); assert.equal(seen({ ...house, apps: [] }, T, N).facts, "שדרות ענן 12");
  assert.equal(new Set([house, open, { ...house, up: false }].map((n) => seen(n, T, N).words)).size, 3); assert.ok(seen(open, T, N).words.includes("console.exw.example"), "he reads whose door it is before he opens it");
  const A = address({ T, N, ROOT: "/", CONSOLE: "https://console.example.co.il", HERE: ".old", state: (n) => (n.up ? "up" : "down") }), box = () => page["card-apps"], links = () => box().kids.filter((k) => k.tag === "a");
  A.card(house); assert.equal(links().length, 0, "from outside: nothing of it opens"); assert.deepEqual(box().kids.map((k) => k.textContent), ["יומן"]); assert.equal(page["card-name"].textContent, "EXW"); assert.ok(page.talk.hidden && page["card-open"].hidden && page["card-tour"].hidden);
  A.card(open); assert.deepEqual(links().map((a) => [a.href, a.target, a.rel]), [["https://console.exw.example/go/skycity", "_blank", "noopener noreferrer"]]); const writes = box().writes; A.card({ ...open }); assert.equal(box().writes, writes, "the door was taken from under his finger");
  A.card({ ...open, up: false }); assert.equal(links().length, 0, "nobody is there to open");

  // ── our own ──
  const front = [{ he: "יומן", en: "Calendar" }, { he: "דואר", en: "Mail" }], none = { ok: true, name: "בינה פתרונות", reached: true, lost: false, id: null, apps: [], door: "", published: false, open: false, plot: null, front, street: [{ id: "exw", plot: 2, he: "EXW", en: "EXW", up: false }] }, mine = { ...none, id: "bina", he: "בינה פתרונות", en: "BINA", apps: ["דואר"], published: true };
  answers.push([500, {}]); await A.open(); const sheet = body.kids[0]; assert.ok(sheet.open && sheet.text().includes("לנסות שוב"), "it did not open, and he is told");
  const rest = () => new Promise((r) => setTimeout(r, 5)), fields = () => sheet.all((e) => e.tag === "input"), button = (w) => sheet.all((e) => e.tag === "button" && e.textContent === w)[0], send = async () => { sheet.all((e) => e.tag === "form")[0].onsubmit({ preventDefault() {} }); await rest(); };
  answers.push([200, none]); await A.open(); assert.deepEqual(fields().map((i) => (i.type === "checkbox" ? i.checked : i.value)), ["בינה פתרונות", "", "", false], "the name is offered, and no door unasked"); assert.deepEqual(front.map((a) => button(a.he).attrs["aria-pressed"]), [false, false], "an app's name goes out unasked");
  assert.ok(sheet.text().includes(standing(none, T)) && sheet.text().includes("console.example.co.il") && sheet.text().includes("2 · EXW · לא עונה עכשיו"));
  fields()[2].value = " bina "; button("דואר").onclick(); button("יומן").onclick(); button("יומן").onclick(); answers.push([409, { ok: false, detail: "this name is taken", code: 409 }]); await send();
  assert.deepEqual(said.at(-1).slice(0, 3), ["/api/street", "POST", { act: "publish", id: "bina", he: "בינה פתרונות", en: "", apps: ["דואר"], door: "" }]); assert.equal(said.at(-1)[3]["Content-Type"], "application/json"); assert.ok(sheet.text().includes(refusal(409, T)), "why it was refused"); assert.ok(!button("לפרסם ברחוב").disabled, "he can try again"); assert.equal(fields()[2].value, " bina ", "what he wrote is still there");
  fields()[3].checked = true; answers.push([200, mine]); await send(); assert.equal(said.at(-1)[2].door, "console.example.co.il/skycity.old"); assert.ok(sheet.text().includes("מנהל הרשת")); assert.equal(fields().length, 3, "an account that was made is not named again"); assert.ok(button("להוריד מהרחוב") && !button("למחוק את החשבון"), "taken off first, and deleted after");
  answers.push([200, { ...mine, open: true, plot: 1 }]); await A.open(); assert.ok(sheet.text().includes("שדרות ענן 1."));
  answers.push([200, { ...mine, published: false }]); button("להוריד מהרחוב").onclick(); await rest(); assert.deepEqual(said.at(-1)[2], { act: "hide" }); assert.ok(button("למחוק את החשבון"));
  // the network threw our account away: he is told, and the way out is on the sheet
  answers.push([200, mine]); await A.open(); answers.push([502, { ok: false, detail: "this key opens nothing here", code: 401 }]); await send(); assert.ok(sheet.text().includes(refusal(401, T))); assert.ok(button("למחוק את החשבון") && !button("להוריד מהרחוב") && !button("לשמור")); answers.push([200, none]); button("למחוק את החשבון").onclick(); await rest(); assert.deepEqual(said.at(-1)[2], { act: "leave" }); assert.ok(button("לפרסם ברחוב"));
  const lines = [none, { ...mine, published: false }, { ...mine, reached: false }, { ...mine, lost: true }, mine, { ...mine, open: true, plot: 1 }].map((s) => standing(s, T)); assert.equal(new Set(lines).size, 6);
  assert.equal(new Set([400, 401, 409, 429, 503, 0].map((c) => refusal(c, T))).size, 6); assert.equal(refusal(502, E), refusal(0, E)); assert.equal(body.kids.length, 1, "one sheet, however many times it is opened"); assert.equal(sheet.attrs["aria-labelledby"], "address-t");
  console.log("ok  address");
} finally { rmSync(dir, { recursive: true, force: true }); }
