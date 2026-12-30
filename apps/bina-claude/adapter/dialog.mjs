// apps/bina-claude/adapter/dialog.mjs — a dialog that stands over the app is said (DGO-4341).
//
// 2026-12-25 10:00 the app's «Need more usage?» came up over its window and stood there 37 hours: 540 calls were
// refused under it, health said ok all along, and nobody was told. The drive (desktop/drive) notes the call that met a
// dialog, and while its note holds a time a call that acts asks the tree first, when it has the time for it: a dialog
// the tree knows is closed by its own «Close», any other is never pressed. Here that becomes what a caller and a
// person read:
//   health    not ok, by the dialog's name, while the note holds a time and no conversation has started since;
//   a notice  ONE row on the DGO's board for each dialog that stands, level error — the phones ring, the owner's group
//             says it — asked of the board once a call is refused under a dialog a call before it met, or once it
//             still stands SETTLE_MS after it was first met, and read once it is over. A dialog met once is no news:
//             one the drive knows is closed by the next call that gets to ask. And one the app raises again at the
//             next send is the same dialog: it is over only once it stayed gone SETTLE_MS.
// What is said is kept in the app's state folder, as the sign-in watch keeps its own (signin-watch.mjs): an adapter
// that starts again neither tells the same dialog twice nor forgets a row it has to read. The note holds when, never
// what: a dialog's name is in a refusal that names it, and the call that met it may answer something else, so health
// names none until such a refusal comes. A person is told only once an answer of the drive has found the note: one no
// answer follows — the adapter started again while its call was out, or the drive was run without the adapter — is
// health's alone. And only a call's look empties the note: a dialog a person closed, or one that went with the app
// when it started again, is said — and told, once its quarter of an hour is over — until a look finds it gone or a
// conversation starts (DGO-4723).
import fs from "node:fs";
import { APP_ID, TILE } from "./identity.mjs";
import { TILE_EN } from "./signin-watch.mjs";

// A quarter of an hour, both ways. A dialog that still stands that long after it was first met is told, though no
// call was refused under it since: a DGO may hand the app nothing for hours. And one is over only once it stayed gone
// that long: over at the first call that finds it gone, one the drive closes and the app raises again would never be
// met a second time — or would be a new row, and a ring, every few calls.
const SETTLE_MS = 15 * 60 * 1000;
// How long the board is left alone after it refused.
const RETRY_MS = 60 * 1000;

const iso = (ms) => new Date(ms).toISOString();
// a dialog's names in a sentence, when it has any
const named = (names) => (names.length ? ` («${names.join("», «")}»)` : "");

/** The dialogs a refusal of the drive names — none when it names none: the drive's own words, where a call met one
 *  (`covered_by`) and where one still stood before a start typed (`dialog_over`). A dialog with no name is one too. */
export function namesIn(j) {
  const m = /a dialog is up over the app \(«(.*?)»\)/.exec((j && !j.ok && j.error) || "");
  return m ? m[1].split("», «").filter(Boolean) : null;
}

// The notice's words: Hebrew, the DGO's language, and their English twin, by the app's tile and its DGO, as the sign-in
// watch's are — a DGO may hold several copies of the app, and a person several DGOs; the link is the tile, with no host
// (gate G95). A dialog's name is the app's own English, in a Hebrew line: the marks around it (U+200E) keep its two
// ends — a «?» as often as not — on the name's own side.
function words(names, office) {
  const many = names.length > 1;
  const he = names.map((n) => ` «\u200e${n}\u200e»`).join(","), en = names.map((n) => `"${n}"`).join(", ");
  return {
    title: `${many ? "חלונות קופצים" : "חלון קופץ"}${he} ${many ? "עומדים" : "עומד"} מעל «${TILE}»`,
    body: `כל עוד ${many ? "הם" : "הוא"} שם, היישום בלשכה ${office} לא פותח שיחות חדשות ולא מקבל הודעות. `
      + `לראות ולסגור: האריח «${TILE}» בקונסול.`,
    title_en: `${en ? `The dialog${many ? "s" : ""} ${en} stand${many ? "" : "s"}` : "A dialog stands"} over "${TILE_EN}"`,
    body_en: `While ${many ? "they are" : "it is"} there, the app in the DGO ${office} opens no new conversation and `
      + `takes no message. To see and close: the "${TILE_EN}" tile in the console.`,
    link: `/#/m/${APP_ID}`,
  };
}

/** Health's sentence for what `state()` gave. */
export const errorOf = (d) =>
  `a dialog stands over the app${named(d.names)}: a call last met it ${d.seen}, ` +
  "and no conversation has started since — the drive closes one it knows by itself, any other is closed by a person, in the app";

/**
 * `noteFile`: the drive's note; `stateFile`: where what is said is kept; `post(path, body)`: a POST to the DGO's board,
 * answering its JSON, or throwing with the board's `status`; `office`: the DGO's name, for the notice.
 * `met(verb, j, from)` takes every answer of the drive, and when its call began; `state()` is what health says: null,
 * or { names, since, seen } — `since` once an answer of the drive found it here. The container's own check asks
 * health at its interval (compose: half a minute, unless the DGO set another), so `state()` is the clock here too.
 */
export function createDialogs({ noteFile, stateFile, post, office, now = () => Date.now(), log = console.error }) {
  // What is kept. `said`: the dialog that stands, from the first answer of the drive that found it — { names, since,
  // asked, notice, gone }: `asked` once a person is to be told of it, `notice` its row on the board, once the board
  // gave it; `gone` when a call found it gone, until it is back or over. `started`: when a conversation last started.
  // `unread`: the rows of dialogs that are over, until the board has read each.
  let said = null, started = 0, unread = [];
  try {
    const kept = JSON.parse(fs.readFileSync(stateFile, "utf8")), d = kept.said;
    if (d && Array.isArray(d.names) && new Date(d.since).getTime() > 0) said = { ...d, notice: typeof d.notice === "number" ? d.notice : null };
    started = Number(kept.started) || 0;
    if (Array.isArray(kept.unread)) unread = kept.unread;
  } catch { /* nothing kept: none is said */ }
  const keep = () => {
    try { fs.writeFileSync(`${stateFile}.tmp`, JSON.stringify({ said, started, unread })); fs.renameSync(`${stateFile}.tmp`, stateFile); }
    catch (e) { log(`[bina-claude] the dialog over the app: what is said of it could not be kept (${e.message})`); }
  };
  // When a call last met a dialog, unless a conversation started since: nothing stood over the app when it did,
  // whatever the note holds — the drive empties its note only when a call's look finds the dialog gone, and a call
  // with no time for the look goes on without it. A start counts by its call's beginning, not its answer: it answers
  // minutes after its keys, and a dialog another call met meanwhile stands. A time no date holds is none.
  const metAt = () => {
    let at = 0;
    try { at = new Date(Math.round(JSON.parse(fs.readFileSync(noteFile, "utf8")).at * 1000)).getTime() || 0; } catch { /* no note: none was met */ }
    return at > started ? at : 0;
  };
  // The board is asked one thing at a time, and left alone RETRY_MS after it refused: what came due meanwhile is asked
  // once it answered, and what it did not take, by the first look after that.
  let asking = false, again = 0;
  async function ask(what, failed) {
    if (asking || now() < again) return;
    asking = true;
    try {
      await what();
    } catch (e) {
      again = now() + RETRY_MS;
      log(`[bina-claude] ${failed()} (${e.message}); the board is asked again in a minute`);
    } finally {
      asking = false;
    }
    owed();
  }
  // One notice for each dialog that stands, by when it began (`since`): asked again it is the same row, and a dialog
  // that stands after the last one was over is a row of its own, which rings (the board rings a row it has again only
  // after PUSH_REPEAT_MIN).
  const tell = (d) => ask(async () => {
    const names = d.names;
    const { id } = await post("/api/notifications", { source: APP_ID, source_id: `dialog-${d.since}`, level: "error", ...words(names, office) });
    if (typeof id !== "number") throw new Error("the board gave the notice no id");
    d.notice = id;
    log(`[bina-claude] the dialog over the app${named(names)} is on the board: notice ${id}`);
    if (said !== d) unread.push(id);              // over while the board was asked
    keep();
  }, () => `the notice of the dialog over the app${named(d.names)} failed`);
  // The rows of dialogs that are over are read on the board, the oldest first; one it no longer has (404) has nothing
  // left to read.
  const readOver = () => ask(async () => {
    while (unread.length) {
      await post(`/api/notifications/${unread[0]}/read`).catch((e) => { if (e.status !== 404) throw e; });
      unread.shift();
      keep();
    }
  }, () => `notice ${unread[0]}, of a dialog that is over, was not read on the board`);
  // Time passes, at every answer of the drive and every look of health. A dialog that still stands SETTLE_MS after
  // it was first met is told, though no call was refused under it since; one that stayed gone SETTLE_MS is over, and
  // its row, if the board gave one, is then to be read.
  function settle() {
    if (!said) return;
    if (!said.gone) {
      if (!said.asked && now() - said.since >= SETTLE_MS && metAt()) { said.asked = true; keep(); }
    } else if (now() - said.gone >= SETTLE_MS) {
      log(`[bina-claude] the dialog over the app${named(said.names)} is over: no call met it for a quarter of an hour`);
      if (said.notice !== null) unread.push(said.notice);
      said = null;
      keep();
    }
  }
  // What the board is still owed, at every answer of the drive and every look of health: the row of a dialog a person
  // is to be told of, while it is said and the board has not given it, and the reading of the rows of dialogs that are
  // over.
  function owed() {
    if (said && said.asked && said.notice === null) tell(said);
    if (unread.length) readOver();
  }
  return {
    met(verb, j, from) {
      // (a start is read before time passes: nothing stood when it began, however long it took to answer)
      if (verb === "new" && j && j.ok && from > started) { started = from; keep(); }
      settle();
      const names = namesIn(j);
      if (!said) {
        if (names || metAt()) {                     // refused under it — or noted by the drive, whatever this call answers
          said = { names: names || [], since: now(), notice: null };
          keep();
          log(`[bina-claude] a dialog stands over the app${named(said.names)}: health says so until a call finds it gone`);
        }
      } else if (names) {
        said.names = names;
        delete said.gone;                           // still there, or back: the same dialog
        // refused under one already said when its call began: the drive did not get rid of it. A call that began before
        // may be the one that met it — the answer of a call that waited for its line found the note first.
        if (from >= said.since) said.asked = true;
        keep();
      } else if (!!metAt() === !!said.gone) {       // found gone — or met again, by a call that named none
        if (said.gone) delete said.gone; else said.gone = now();
        keep();
      }
      owed();
    },
    state() {
      settle();
      owed();
      const at = metAt();
      return at ? { names: said ? said.names : [], ...(said ? { since: iso(said.since) } : {}), seen: iso(at) } : null;
    },
  };
}
