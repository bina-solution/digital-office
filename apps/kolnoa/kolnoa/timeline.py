"""kolnoa/timeline.py — ONE CSS timeline in absolute seconds, the method of data/x4157 and data/x4198 (lib.py):
every movement is an @keyframes block whose percentages are computed from absolute times, so the recorder can pause
every animation at t and take the frame. Nothing here knows about a film.

    tl = Timeline()
    style = tl.A(tl.K([(1.0, "opacity:0"), (1.5, "opacity:1")]))     # -> "animation:k1 0.500s linear 1.000s both"
    tl.css()                                                          # every @keyframes, for the page's <style>
"""

EB = "cubic-bezier(.34,1.4,.64,1)"
EIO = "cubic-bezier(.65,0,.35,1)"
EO = "cubic-bezier(.2,.8,.2,1)"
EI = "cubic-bezier(.6,0,.9,.5)"
LIN = "linear"


class Timeline:
    def __init__(self, prefix="k"):
        self.frames = []
        self.n = 0
        self.prefix = prefix

    def K(self, pts, name=None):
        """absolute-time keyframes: pts = [(t, 'css'), ...]; a segment's easing goes in its start point: 'css|easing'"""
        if not pts:
            raise ValueError("K() needs at least one point")
        self.n += 1
        name = name or f"{self.prefix}{self.n}"
        pts = sorted(pts, key=lambda p: p[0])
        t0, t1 = pts[0][0], pts[-1][0]
        d = max(t1 - t0, 0.001)
        body = ""
        for t, p in pts:
            ease = "cubic-bezier(.3,.7,.3,1)"
            if "|" in p:
                p, ease = p.split("|")
            body += f"{(t - t0) / d * 100:.3f}%{{{p};animation-timing-function:{ease}}}"
        self.frames.append(f"@keyframes {name}{{{body}}}")
        return f"{name} {d:.3f}s linear {t0:.3f}s both"  # a negative delay starts mid-way: still exact

    @staticmethod
    def A(*anims):
        anims = [a for a in anims if a]
        return ("animation:" + ",".join(anims) + ";") if anims else ""

    # ── the common movements ──────────────────────────────────────────────────────────────────────
    def window(self, a, b=None, fade=0.3):
        """visible from a to b, with a cross-fade of `fade` seconds on each side; hidden (not painted) outside"""
        pts = [(min(0, a - fade - .02), "opacity:0;visibility:hidden|step-end"), (a - fade - .01, "opacity:0;visibility:visible"),
               (a, "opacity:1;visibility:visible")]
        if b is not None:
            pts += [(b, "opacity:1;visibility:visible"), (b + fade, "opacity:0;visibility:visible|step-end"),
                    (b + fade + .01, "opacity:0;visibility:hidden")]
        return self.K(pts)

    def pop(self, a, b=None, s0=0.6, dy=0, dur=.4):
        pts = [(a, f"opacity:0;transform:translateY({dy}px) scale({s0})|{EO}"), (a + dur, "opacity:1;transform:none")]
        if b is not None:
            pts += [(b, f"opacity:1;transform:none|{EI}"), (b + .25, "opacity:0;transform:scale(.9)")]
        return self.K(pts)

    def rise(self, a, b=None, dy=40, dur=.5):
        pts = [(a, f"opacity:0;transform:translateY({dy}px)|{EO}"), (a + dur, "opacity:1;transform:none")]
        if b is not None:
            pts += [(b, f"opacity:1;transform:none|{EI}"), (b + .3, f"opacity:0;transform:translateY({-dy / 2}px)")]
        return self.K(pts)

    def move(self, pts, ease=EIO):
        """pts = [(t, x, y, scale)] — a camera or a cut-out sliding across"""
        return self.K([(t, f"transform:translate({x}px,{y}px) scale({s})|{ease}") for (t, x, y, s) in pts])

    def turn(self, pts, ease=EIO):
        """pts = [(t, degrees)] — an arm, a head, a sign swinging"""
        return self.K([(t, f"transform:rotate({d}deg)|{ease}") for (t, d) in pts])

    def wobble(self, a, b, deg=4, period=.5):
        """a phone ringing, a sleeper breathing: a small rotation back and forth from a to b"""
        pts, t, s = [(a, "transform:rotate(0deg)")], a, 1
        while t + period / 2 < b:
            t += period / 2
            pts.append((t, f"transform:rotate({deg * s}deg)|{EIO}"))
            s = -s
        pts.append((b, "transform:rotate(0deg)"))
        return self.K(pts)

    def css(self):
        return "\n".join(self.frames)
