// prompt.mjs — what the model of «עזריה ברגע» reads, and the one letter it answers (DGO-4571).
//
// A small model is slow to WRITE and quick to READ (the HP's card: 5–7 tokens a second out, 100–120 in), so it is never
// asked to write: the reader has already named the few acts the sentence may mean, the model says which one by its
// letter, and the inputs are cut out of the person's own sentence by the reader (read.mjs, `as`). It cannot make anything up.
export const LETTERS = "ABCDEFGHIJ";
export const HEAD = "A person speaks to an assistant on their phone, in Hebrew. Which one act do they ask for right now?\n";

/** The acts named by letter, «none» always last, and the sentence. */
export function promptOf(said, cards) {
  const lines = cards.map((c, i) => `${LETTERS[i]}. ${c.en || c.title || c.id} (${c.he})`);
  return `${HEAD}${lines.join("\n")}\n${LETTERS[cards.length]}. none of these: only talk, a question of knowledge, or a longer job\nThey said: "${said}"\nThe letter:`;
}
/** Only one of those letters can be answered. */
export const grammarOf = (cards) => `root ::= " "? [A-${LETTERS[cards.length]}]`;
export const actOfLetter = (text, cards) => { const i = LETTERS.indexOf(String(text).trim()[0] || "?"); return i < 0 ? "" : i === cards.length ? "none" : cards[i].id; };
