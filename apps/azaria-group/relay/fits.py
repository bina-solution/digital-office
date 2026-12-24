#!/usr/bin/env python3
"""What fits the door: how much of a person's message one text to the Claude app may carry, and how a longer one is said
(DGO-4003).

The door (bina-claude's adapter: TEXT_MOST, TEXT_LINES_MOST — measured, the app's own reach) refuses a text of more than
8,000 characters or 100 lines, and a refused text is his message not answered: 2,700 characters of his own were enough,
with the brief around them. Telegram carries 4,096. What does not fit is never dropped in silence: the text gives the
beginning, says how long the whole is, and names the one command that prints all of it — the desk keeps every message
whole."""

DOOR_MOST = 8000           # test_quote holds both against the door's own file
DOOR_LINES = 100
FRAME = 170                # the «goes on» note's own words
LEAST = 200


def units(text: str) -> int:
    """A text's length as the door counts it (JavaScript's: UTF-16 units; an emoji is two)."""
    return len(str(text).encode("utf-16-le", "surrogatepass")) // 2


def head(text: str, most: int) -> str:
    """The text's beginning in `most` units, up to the end of a word."""
    if units(text) <= most:
        return text
    kept = text[:most]
    while units(kept) > most:                       # an emoji is two of the door's and one of ours
        kept = kept[:len(kept) - max(1, (units(kept) - most) // 2)]
    at = max(kept.rfind(" "), kept.rfind("\n"))
    return (kept[:at] if at > len(kept) // 2 else kept).rstrip()


def own_words(text: str, msg, room: int, lines: int) -> str:
    """His words as one text carries them: whole when they fit `room` units and `lines` lines; else their beginning and
    how the rest is read."""
    rows = text.splitlines()                        # every break a reader of the brief counts, not «\\n» alone
    if units(text) <= room and len(rows) <= lines:
        return text
    kept = head("\n".join(rows[:max(1, lines)]), max(LEAST, room - FRAME)).rstrip()
    return kept + "… [his message goes on: these are %d of its %d characters%s]" % (
        len(kept), len(text), "; read all of it before you answer: `./dgo telegram desk show %s`" % msg
        if msg is not None else "")
