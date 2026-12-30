/* test_move_link.mjs — a link that asks to move one app (`?app=<tile>&do=move`, the console's long press; DGO-4754).
 *
 *   node platform-base/app-management/test_move_link.mjs
 *
 * It runs the screen's own `placeable`, `askedApp` and `askMove`, cut out of static/app.js: the question is asked once,
 * only when both the list and the linked offices are known; what cannot be moved is said in a line; and an office of a
 * herd is offered the herd's own machines, never a client's office that gives its app-management for care.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const screen = readFileSync(new URL('./static/app.js', import.meta.url), 'utf8');
function cut(head) {
  const at = screen.indexOf('\n' + head);
  assert.ok(at >= 0, `static/app.js still declares «${head}»`);
  let i = screen.indexOf('{', at), depth = 0;
  for (; i < screen.length; i += 1) {
    if (screen[i] === '{') depth += 1;
    else if (screen[i] === '}' && (depth -= 1) === 0) break;
  }
  return screen.slice(at + 1, i + 1);
}
const askedLine = screen.match(/^const askedApp = .*;$/m)[0];

function page({ asked = 'news', apps, offices, loaded = true, at = 1 }) {
  const said = [], acted = [];
  const run = new Function('ASKED_APP', 'STATE', 'REMOTE', 'L', 'appName', 'copyOf', 'binaTell', 'act',
    `let askedMove = true;\n${askedLine}\n${cut('function placeable()')}\n${cut('function askMove()')}\nreturn { askMove, placeable };`);
  const STATE = { apps, loaded }, REMOTE = { offices, at, reason: '' };
  return { ...run(asked, STATE, REMOTE, (he) => he, (a) => a.name, () => null, (t) => said.push(t), (id, what) => acted.push([id, what])), said, acted, STATE, REMOTE };
}
const gives = (office, herd, over = {}) => ({ office, herd, off: false, apps: [{ alias: 'app-management', tile: true, off: false, hidden: false }], ...over });
const NEWS = { id: 'newsflow', name: 'זרימת חדשות', installed: true, enabled: true, launch: { module: 'news' } };
const DELL = gives('portable-ubuntu', true);

{ // asked once, and only when both halves are known
  const p = page({ apps: [NEWS], offices: [DELL], loaded: false, at: 0 });
  p.askMove(); assert.deepEqual(p.acted, []);
  p.STATE.loaded = true; p.askMove(); assert.deepEqual(p.acted, []);
  p.REMOTE.at = 1; p.askMove(); p.askMove();
  assert.deepEqual(p.acted, [['newsflow', 'move']]);          // by its tile's id, once
  assert.deepEqual(p.said, []);
}
{ // the app's own id wins over another app's tile of that name
  const p = page({ asked: 'newsflow', apps: [{ ...NEWS, id: 'other', launch: { module: 'newsflow' } }, NEWS], offices: [DELL] });
  p.askMove(); assert.deepEqual(p.acted, [['newsflow', 'move']]);
}
for (const [what, apps, offices] of [
  ['not installed here', [], [DELL]],
  ['part of every office', [{ ...NEWS, core: true }], [DELL]],
  ['no computer to move to', [NEWS], [gives('portable-ubuntu', true, { off: true })]],
]) {
  const p = page({ apps, offices });
  p.askMove();
  assert.equal(p.said.length, 1, what); assert.deepEqual(p.acted, [], what);
}
{ // a herd's office places on the herd's machines; an office of no herd on whoever gives it the apps screen, as before
  const names = (offices) => page({ apps: [], offices }).placeable().map((o) => o.office);
  assert.deepEqual(names([DELL, gives('a-client', false)]), ['portable-ubuntu']);
  assert.deepEqual(names([gives('vps1', true, { apps: [] }), gives('a-client', false)]), []);
  assert.deepEqual(names([gives('brother', false)]), ['brother']);
}
console.log('ok — a link that asks to move an app');
