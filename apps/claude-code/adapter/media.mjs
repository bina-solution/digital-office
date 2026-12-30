// media.mjs — a picture, a sound or a video that a step of a conversation opened, for the app that shows him at work
// (Sky City's cubes on a desk: DGO-4662, DGO-4639). The file may be in this container alone — what a session draws is in its
// /tmp — so it is this app that hands it over. `key` is the step's own id: the path is the step's and never the caller's.
import { open, realpath } from "node:fs/promises";
import { constants } from "node:fs";
import path from "node:path";

const PLAYS = { mp4: "video/mp4", m4v: "video/mp4", mov: "video/mp4", webm: "video/webm", mp3: "audio/mpeg", m4a: "audio/mp4", ogg: "audio/ogg", oga: "audio/ogg", opus: "audio/ogg", wav: "audio/wav" };
const PICTURE = /^(png|jpe?g|webp|gif)$/, MOST = 40 * 1024 * 1024;

// what the bytes are, and not what the name says
function pictureType(b) {
  if (b.subarray(0, 4).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47]))) return "image/png";
  if (b.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))) return "image/jpeg";
  if (b.toString("latin1", 0, 4) === "RIFF" && b.toString("latin1", 8, 12) === "WEBP") return "image/webp";
  return /^GIF8[79]a$/.test(b.toString("latin1", 0, 6)) ? "image/gif" : null;
}

// → { type, bytes }, or null: no such step, a file that is none of the three, too large, or gone
export async function mediaOf(events, key) {
  const step = (events || []).findLast((e) => e.type === "tool.call" && e.id === key), said = step && (step.args?.file_path || step.args?.path);
  if (typeof said !== "string" || !path.isAbsolute(said)) return null;
  let fh = null;
  try {
    const file = await realpath(said), ext = path.extname(file).slice(1).toLowerCase();      // the file itself: a link has any name it likes
    if (!PLAYS[ext] && !PICTURE.test(ext)) return null;
    fh = await open(file, constants.O_RDONLY | constants.O_NONBLOCK | constants.O_NOFOLLOW);  // a pipe with nobody at its other end does not hold the door
    const is = await fh.stat();
    if (!is.isFile() || !is.size || is.size > MOST) return null;
    const bytes = await fh.readFile(), type = PICTURE.test(ext) ? pictureType(bytes) : PLAYS[ext];
    return type ? { type, bytes } : null;
  } catch { return null; }                                 // moved, deleted, or not his to read
  finally { await fh?.close(); }
}
