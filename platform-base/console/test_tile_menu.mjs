// A long press on an app's tile (static/tile-menu.js, DGO-4754): what it offers, and when a hold is a hold.
//   node platform-base/console/test_tile_menu.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const src = readFileSync(new URL("./static/tile-menu.js", import.meta.url), "utf8");
const box = { Math, Object, String, encodeURIComponent };
box.globalThis = box;
vm.runInNewContext(src, box);
const { moveOf, hold, HOLD_MS, SLOP } = box.TILE_MENU;
const plain = (o) => JSON.parse(JSON.stringify(o));

const APPS = { id: "apps" };
const far = (over) => ({ id: "azaria-calendar.hp-laptop", remote: { office: "hp-laptop", module_id: "azaria-calendar", herd: true, ...over } });

test("an app of this DGO is moved in this DGO's apps screen, by its tile's id", () => {
  assert.deepEqual(plain(moveOf({ id: "newsflow" }, [APPS])), { href: "#/m/apps/?app=newsflow&do=move" });
});
test("a person with no apps screen is offered no move, and the apps screen does not move itself", () => {
  assert.deepEqual(plain(moveOf({ id: "newsflow" }, [])), {});
  assert.deepEqual(plain(moveOf({ id: "newsflow" }, [{ ...APPS, remote: { office: "x" } }])), {});
  assert.deepEqual(plain(moveOf(APPS, [APPS])), {});
});
test("another computer's app is moved from that computer's own console, never over the link", () => {
  assert.deepEqual(plain(moveOf(far({ console: "console.hp.example" }), [APPS])),
    { href: "https://console.hp.example/go/apps?app=azaria-calendar&do=move" });
  assert.deepEqual(plain(moveOf(far(), [APPS])), { why: "no-console" });
  assert.deepEqual(plain(moveOf({ id: "a.client", remote: { office: "client" } }, [APPS])), {});
});

function held() {
  const calls = []; let job = null;
  const h = hold({ fire: (a) => calls.push(a), later: (f, ms) => { assert.equal(ms, HOLD_MS); job = f; return 1; }, cancel: () => { job = null; } });
  return { h, calls, due: () => job && job() };
}
test("a hold fires once, for the tile it began on", () => {
  const { h, calls, due } = held();
  h.down(10, 10, "tile"); h.move(10 + SLOP, 10); due();
  assert.deepEqual(calls, ["tile"]);
});
test("a finger that moved, or lifted, was a scroll or a tap", () => {
  const a = held(); a.h.down(10, 10, "t"); a.h.move(10, 11 + SLOP); a.due(); assert.deepEqual(a.calls, []);
  const b = held(); b.h.down(10, 10, "t"); b.h.stop(); b.due(); assert.deepEqual(b.calls, []);
});
test("the page loads it before app.js", () => {
  const html = readFileSync(new URL("./static/index.html", import.meta.url), "utf8");
  assert.ok(html.indexOf('src="/tile-menu.js"') > 0 && html.indexOf('src="/tile-menu.js"') < html.indexOf('src="/app.js"'));
});
