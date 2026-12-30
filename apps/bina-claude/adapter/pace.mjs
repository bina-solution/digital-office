// The pace of what the door reads in the background: by the time it takes, not by bytes alone (DGO-3360).
//
// The costs' tally and the index of writes read the transcripts on, a few MB a tick, a tick a second. 4 MB is 0.15 s of
// the event loop on a quiet HP. On 2026-12-29, at a load of 100 and a tenth of a core for this door, one tick took
// seconds, the next was due before it ended, and nobody else was answered: /v1/health timed out at 28 s for twenty
// minutes after a restart, the container was «unhealthy», and the DGO's model could not be read.
//
// So a tick aims at AIM_MS: one that took longer reads less next time, down to LEAST; and the next one rests REST times
// what this one took, so the background never holds more than a fifth of the loop, however slow the machine.
const AIM_MS = 250, REST = 4, LEAST = 64 << 10;

/** `most` bytes a tick on a machine that can. The answer runs `tick(bytes)`, or returns false while it rests. */
export function pacer(most, { aim = AIM_MS, rest = REST, least = LEAST, now = Date.now } = {}) {
  let bytes = most, next = 0;
  return (tick) => {
    const from = now();
    if (from < next) return false;
    tick(bytes);
    const end = now(), took = Math.max(1, end - from);
    bytes = Math.round(Math.min(most, bytes * 2, Math.max(least, bytes * aim / took)));
    next = end + rest * took;
    return true;
  };
}
