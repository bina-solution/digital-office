// node --test packaging/desktop/test/place.test.mjs — where the app's window is (src/place.js): a place is kept and
// used only while a person could see the window there and take hold of it; anything else opens centred on the screen.
// The first case is the one measured on the HP on 2026-12-03: the window at the point Windows keeps minimised ones.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const P = require('../src/place.js');

const HP = { x: 0, y: 0, width: 1536, height: 864 };            // the HP's screen at 125%
const SIDE = { x: 1536, y: 0, width: 1920, height: 1040 };      // a second screen to its right
const SIZE = { width: 1280, height: 820 };

test('the place measured on the HP — the minimised point, as a normal window — is no place for a window', () => {
  const kept = { x: -25600, y: -25600, width: 721, height: 480 };
  assert.equal(P.reachable(kept, [HP]), false);
  assert.deepEqual(P.place(kept, [HP], HP, SIZE), { x: 128, y: 22, width: 1280, height: 820 });
  assert.equal(P.reachable({ x: -32000, y: -32000, width: 901, height: 600 }, [HP, SIDE]), false);
});

test('a window a person can see and take hold of stays where it was put', () => {
  for (const b of [
    { x: 128, y: 22, width: 1280, height: 820 },                 // in the middle
    { x: 0, y: 0, width: 1536, height: 864 },                    // the whole work area
    { x: -600, y: 100, width: 800, height: 600 },                // half off the left edge: 200 px of its title bar are there
    { x: 1400, y: 300, width: 900, height: 500 },                // hanging off the right edge
    { x: 200, y: 800, width: 900, height: 600 },                 // most of it below the screen, its title bar on it
    { x: 1700, y: 50, width: 1000, height: 700 },                // on the second screen
    { x: 1500, y: 10, width: 400, height: 300 },                 // across both
  ]) {
    assert.equal(P.reachable(b, [HP, SIDE]), true, JSON.stringify(b));
    const at = P.place(b, [HP, SIDE], HP, SIZE);
    assert.deepEqual({ x: at.x, y: at.y }, { x: b.x, y: b.y }, JSON.stringify(b));
  }
});

test('a window nobody could reach opens centred on the main screen', () => {
  for (const [why, b] of Object.entries({
    'left of every screen': { x: -3000, y: 100, width: 1280, height: 820 },
    'only a sliver of it on the screen': { x: -1200, y: 100, width: 1280, height: 820 },
    'above the screen (its title bar out of reach)': { x: 100, y: -400, width: 1280, height: 820 },
    'below the screen': { x: 100, y: 850, width: 1280, height: 820 },
    'on a screen that is gone': { x: 1700, y: 50, width: 1000, height: 700 },
    'no size': { x: 100, y: 100, width: 0, height: 0 },
    'not numbers': { x: null, y: 'a', width: 800, height: 600 },
    'nothing kept': null,
  })) {
    assert.equal(P.reachable(b, [HP]), false, why);
    assert.deepEqual(P.place(b, [HP], HP, SIZE), { x: 128, y: 22, width: 1280, height: 820 }, why);
  }
});

test('a window is never larger than the screen it is on, and a small screen gets a window that fits', () => {
  const small = { x: 0, y: 0, width: 1024, height: 600 };
  assert.deepEqual(P.place(null, [small], small, SIZE), { x: 0, y: 0, width: 1024, height: 600 });
  assert.deepEqual(P.place({ x: 10, y: 10, width: 3000, height: 2000 }, [HP], HP, SIZE), { x: 10, y: 10, width: 1536, height: 864 });
  // kept on the second screen: cut to THAT screen's size, not the main one's
  assert.deepEqual(P.place({ x: 1600, y: 0, width: 2500, height: 1500 }, [HP, SIDE], HP, SIZE), { x: 1600, y: 0, width: 1920, height: 1040 });
  assert.deepEqual(P.centred(SIDE, SIZE), { x: 1856, y: 110, width: 1280, height: 820 });
});

test('with no screen told, the size alone is given and the system places the window', () => {
  assert.deepEqual(P.place({ x: 5, y: 5, width: 10, height: 10 }, [], null, SIZE), { width: 1280, height: 820 });
  assert.equal(P.reachable({ x: 5, y: 5, width: 10, height: 10 }, []), false);
  assert.equal(P.reachable({ x: 5, y: 5, width: 10, height: 10 }, null), false);
});
