#!/usr/bin/env python3
"""Whose turn it is at the agent's door when the door refuses (DGO-4003).

One message that the door refuses again and again held the whole group behind it: 9 hours over 49 rounds (msg 3321).
Counting its refusals and sending it to the back was no answer — a door that refuses EVERYBODY for an hour refuses good
messages as often, and the one at the head was blamed for whoever stood behind it (the second reader: four hours of
good messages set apart, one after another, for the last of them).

So nobody is blamed by a count. When a hand-over of several is refused, they are asked one at a time, at once: the
first, then the next. Nobody goes in: it is the door, and they all wait together, in their order. Somebody goes in:
those refused alone beside him are suspects — the door may just have come back — and the whole line is offered again.
Refused again with a suspect in it, it is he: he stands apart (`behind` on the item), and the rest are offered at once
without him.

Two lines, and each has its own clock (relay_group: `next_try` and `apart_at`). Those apart are asked alone, in turn,
at their own pauses, whatever the line does: one of them may be good, set apart for somebody who still stands in the
line. While the two shared one clock, each held the other's (the third reading: five faults of one cause). Nothing is
ever dropped here."""

ASKED_ALONE = 2            # of those refused together, how many are asked alone before the pause: the first and another


class Turns:
    """The two lines' memory, in this process only: a restart keeps who stands apart (on the item), and asks them all
    at once."""

    def __init__(self):
        self.asked, self.asks = {}, 0          # those apart: when each was last asked, by count
        self.clear()

    def clear(self) -> None:
        self.tried = set()     # refused alone since something last went in
        self.suspects = set()  # …and before that: somebody else went in right after them
        self.left = 0          # how many more are asked alone before the pause
        self.spared = False    # one who came during this pause was already asked inside it

    @staticmethod
    def line(items: list) -> list:
        """Those who wait together: everyone but the ones that stand apart."""
        return [i for i in items if not i.get("behind")]

    @staticmethod
    def apart(items: list) -> list:
        return [i for i in items if i.get("behind")]

    def pick(self, items: list, together) -> list:
        """What the line offers now. `together(items)`: how many of them one hand-over carries."""
        rest, self.spared = self.line(items), False     # its turn came: the pause is over
        if self.left:
            return [next((i for i in rest if i["eid"] not in self.tried), rest[0])]
        return together(rest)

    def pick_apart(self, items: list) -> list:
        """Whose turn it is among those apart: the one asked longest ago."""
        self.asks += 1
        self.asked = {i["eid"]: self.asked.get(i["eid"], 0) for i in self.apart(items)}
        one = min(self.apart(items), key=lambda i: self.asked[i["eid"]])
        self.asked[one["eid"]] = self.asks
        return [one]

    def refused(self, items: list, batch: list) -> tuple:
        """The door refused what the line offered, and not because its session is busy (that says nothing of anybody:
        it is not said here) → (whether the line is offered again at once, those it set apart)."""
        out = [i for i in batch if i["eid"] in self.suspects]
        self.suspects = set()
        if out:
            for i in out:
                i["behind"] = True
            self.left = 0
            return True, out
        waiting = {i["eid"] for i in self.line(items)}
        self.tried &= waiting
        if not self.left and self.tried >= waiting:
            self.tried = set()                          # everyone had a turn: again from the first
        if len(batch) > 1:
            self.left = ASKED_ALONE
        else:
            self.tried.add(batch[0]["eid"])
            self.left = self.left - 1 if self.left else (ASKED_ALONE - 1 if len(waiting) > 1 else 0)
        if self.tried >= waiting:
            self.left = 0
        return self.left > 0, []

    def took(self, items: list, batch: list) -> None:
        """The door took `batch`: they leave `items` by name, never by place."""
        gone, tried = {i["eid"] for i in batch}, self.tried
        items[:] = [i for i in items if i["eid"] not in gone]
        self.clear()
        self.suspects = {i["eid"] for i in self.line(items)} & tried

    def came(self, items: list, one: dict) -> bool:
        """`one` joined the line while its pause runs → whether he is asked alone inside it. Everyone before him was
        refused alone, and he is who can tell whether it is they or the door — once in a pause: a door that refuses
        is not asked again for each one who comes."""
        if self.spared or self.left or any(i["eid"] not in self.tried for i in self.line(items) if i is not one):
            return False
        self.spared = True
        return True

    def changed(self, item: dict) -> bool:
        """His words were edited while he waits, and what was refused was the words he had → whether the line is
        offered again at once."""
        asked = bool(item.pop("behind", None)) or item["eid"] in self.tried
        self.tried.discard(item["eid"])
        self.suspects.discard(item["eid"])
        return asked
