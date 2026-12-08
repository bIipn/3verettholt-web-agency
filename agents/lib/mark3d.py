"""The 3D mark at the top of a demo, as data: the shapes agents/logo3d/logo3d.js extrudes in the browser.

Two sources, both worked out here at build time with nothing but the standard library (the box has no font or
image libraries, on purpose):

  from_svg(path)       the business's OWN logo, from its vector file — every filled path, rect, circle and polygon,
                       curves flattened, each filled by its own fill-rule, white cut out of the ink under it, one
                       colour painted on another standing proud of it. Exact, never traced by eye. Refused
                       (MarkError says why) when it cannot be extruded honestly: live text, an embedded picture
                       (also one laid in through a pattern), hairlines only, more detail than a phone should draw —
                       or anything this cannot reproduce exactly as a browser paints it: a length in em, a broken
                       path, a painted stroke, a part that is partly see-through, a shape that a clip-path, a mask,
                       a frame or the artboard cuts through, a white shape lying across the edge of the one under
                       it. Whatever is wrong with a file, it ends as a MarkError: never a guess, never another
                       exception. from_bytes(data, name) is the same for bytes not yet on disk.
  seal(name, face)     no vector logo (most small businesses): a round seal with their initials, set in the display
                       face of the page's type pair (outlines in agents/logo3d/glyphs.json). It is OUR design
                       element, never called their logo.

A mark is {"kind", "label", "w", "h", "bevel", "shapes": [{"o": [x, y, …], "h": [[x, y, …]], "d": depth, "c": "#hex"}]}
in units, y up, centred on 0,0. A logo's shape that is painted on another colour also carries "lv", the level it
stands on (its depth already holds it; flat_svg reads it, to_json leaves it out), and such a mark carries "note":
one line for the run log on how the spec keeps stacked colours apart. flat_svg() draws the same shapes flat — what
the page shows until the 3D one has drawn its first frame, and for good where WebGL is missing.
"""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

LOGO3D = Path(__file__).resolve().parent.parent / "logo3d"
RUNTIME = ("logo3d.js", "three.module.min.js")       # what deploy stages into <site>/3d/
MATERIALS = ("steel", "gold", "glass", "matte")
# the display face of each type pair (build_demo.FONTS) → its outlines in glyphs.json, and the material that suits
FACE = {"fraunces-karla": "fraunces", "cormorant-worksans": "cormorant", "playfair-sourcesans": "playfair",
        "dmserif-dmsans": "dmserif", "baskerville-manrope": "baskerville", "oswald-inter": "oswald"}
MATERIAL_FOR = {"fraunces-karla": "gold", "cormorant-worksans": "gold", "playfair-sourcesans": "gold",
                "dmserif-dmsans": "glass", "baskerville-manrope": "steel", "oswald-inter": "steel"}
MAX_SVG_BYTES = 600_000
MAX_POINTS = 6000
MAX_SHAPES = 150
# what reading ONE file may cost, counted while the work is done (the two caps above are only known at the end):
MAX_VISITS = 100_000              # elements walked, every <use> followed (a 600 KB file holds fewer elements)
MAX_RAW_POINTS = 300_000          # points collected before anything is simplified
MAX_STEPS = 20_000_000            # everything else, together: simplifying, the self-crossing search, nesting, and
                                  # every attribute and style read again each time a <use> draws its element
MAX_DEPTH = 200                   # groups and references inside one another
MAX_SECONDS = 15                  # a backstop behind the steps, never what decides: no file that reaches it was charged
                                  # for all it made this do (the steps are the same on every build; a clock is not)
# what one piece of that work costs in steps, set so that a step takes about a tenth of a microsecond on any path
# (measured): MAX_STEPS is then about two seconds of work whatever a file is built to make this do, and the same
# file is accepted or refused the same way on every build — no clock decides it
STEP_COST = {"point": 4,          # a point of an outline walked once (inside(), simplifying, searching for a crossing)
             "pair": 4,           # two edges looked at together while outlines are swept for where they meet
             "edge": 12,          # an edge set out for that sweep
             "met": 40,           # where two edges meet, noted
             "far": 15,           # how far a point is from an edge
             "rule": 10,          # a declaration of a stylesheet rule offered to an element it matches
             "visit": 150,        # an element walked: its style settled, merged with what is handed down, placed
             "frame": 12}         # a frame (artboard, nested <svg>, box clip) a shape is checked against
LOGO_W, LOGO_H = 10.0, 6.4        # the box a logo is scaled into (the seal is 8.6 across)


class MarkError(ValueError):
    """This logo cannot be made into a 3D mark; the message says why, in words the run log can repeat."""


class NotSVG(MarkError):
    """…because the file is not an SVG drawing at all (a web page, a broken or oversized file, an encoding this does
    not read): there is nothing in it worth keeping. fetch_images.py saves nothing for these."""


class _Cost:
    """What reading one file has cost so far. Each count is checked as it grows, so a small file built to be
    expensive (a <use> of a <use> of a <use> …, one jagged 500 KB outline) is refused in a second or two instead
    of after minutes — and a real logo never comes near any of them (of 7,590 sample icons and logos the costliest
    used 11.2 million steps, the costliest one that was read 7.8 million). Whatever is added to the reading that loops — over
    points more than once, or over anything once per element walked — has to spend() here too, at its STEP_COST."""

    def __init__(self, name: str = "it"):
        self.name, self.visits, self.raw, self.steps, self.kept = name, 0, 0, MAX_STEPS, 0
        self.began, self.check = time.monotonic(), MAX_STEPS

    def _over(self, what: str) -> "MarkError":
        return MarkError(f"{self.name} is too detailed to extrude well ({what}) — an illustration, not a mark of solid shapes")

    def visit(self, el, handed=()):
        """One element walked — each time a <use> draws it again — with the text it carries and the style handed
        down to it, which are read again each time."""
        self.visits += 1
        if self.visits > MAX_VISITS:
            raise self._over(f"over {MAX_VISITS:,} elements once every <use> is followed")
        if isinstance(el.tag, str):                       # (a comment has no tag and nothing to read)
            self.spend(STEP_COST["visit"] + 2 * (len(el.tag) + len(el.text or "") + len(el.attrib) + sum(map(len, el.attrib.values())))
                       + len(handed))

    def points(self, n: int):
        self.raw += n
        if self.raw > MAX_RAW_POINTS:
            raise self._over(f"over {MAX_RAW_POINTS:,} points before any are simplified away")

    def spend(self, n: int):
        self.steps -= n
        if self.steps < 0:
            raise self._over("more to work through than any logo holds: outlines too many or too jagged, or parts drawn over and over")
        if self.steps < self.check:      # the clock: a backstop only, far behind the steps (which decide)
            self.check = self.steps - 250_000
            if time.monotonic() - self.began > MAX_SECONDS:
                raise self._over(f"over {MAX_SECONDS} seconds of work")

    def keep(self, loops):
        """Points that will be in the mark: MAX_POINTS as a running total, before the expensive steps."""
        self.kept += sum(len(l) for l in loops)
        if self.kept > MAX_POINTS:
            raise self._over(f"over {MAX_POINTS:,} points; at most {MAX_SHAPES} shapes and {MAX_POINTS:,} points")

    def shapes(self, n: int):
        if n > MAX_SHAPES:
            raise self._over(f"over {MAX_SHAPES} shapes; at most {MAX_SHAPES} shapes and {MAX_POINTS:,} points")


# ── polygons ──────────────────────────────────────────────────────────────────
def area(p) -> float:
    return sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2


def _spread(p) -> float:
    """At most how much a loop paints, however it winds: the triangles fanned out from its first point cover every
    point it goes round. Never less than |area| (equal for a convex loop); 0 for one whose points lie on one line."""
    if len(p) < 3:
        return 0.0
    x0, y0 = p[0]
    return sum(abs((p[i][0] - x0) * (p[i + 1][1] - y0) - (p[i + 1][0] - x0) * (p[i][1] - y0)) for i in range(1, len(p) - 1)) / 2


def _span(p) -> float:
    """How far across a loop's box is (its diagonal)."""
    xs, ys = [q[0] for q in p], [q[1] for q in p]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys)) if p else 0.0


def perimeter(p) -> float:
    return sum(math.dist(p[i], p[(i + 1) % len(p)]) for i in range(len(p)))


def inside(pt, p) -> bool:
    x, y = pt
    hit = False
    for i in range(len(p)):
        (x1, y1), (x2, y2) = p[i], p[(i + 1) % len(p)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def crosses_itself(p, cost: "_Cost | None" = None) -> bool:
    """Does this closed loop cross itself (two non-neighbouring edges properly intersect)? A loop of any size is
    searched: its edges are taken in order along the axis they are shorter on, so an edge is only compared with
    the few that overlap it there — a 6,000-point outline takes a fraction of a second, not the n² of all pairs."""
    n = len(p)
    if n < 4:
        return False
    lo = [[min(p[i][k], p[(i + 1) % n][k]) for i in range(n)] for k in (0, 1)]
    hi = [[max(p[i][k], p[(i + 1) % n][k]) for i in range(n)] for k in (0, 1)]
    crowd = [sum(h - l for l, h in zip(lo[k], hi[k])) / max(1e-12, max(hi[k]) - min(lo[k])) for k in (0, 1)]
    k = 0 if crowd[0] <= crowd[1] else 1                  # the axis along which fewer edges overlap
    (la, ha), (lb, hb) = (lo[k], hi[k]), (lo[1 - k], hi[1 - k])
    order = sorted(range(n), key=la.__getitem__)

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for q, i in enumerate(order):
        a, b, reach = p[i], p[(i + 1) % n], ha[i]
        r = q + 1
        while r < n and la[order[r]] <= reach:
            j = order[r]
            r += 1
            if abs(i - j) in (1, n - 1) or hb[i] < lb[j] or hb[j] < lb[i]:
                continue                                  # neighbours (across the seam too), or apart on the other axis
            c, d = p[j], p[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < -1e-12 and side(c, d, a) * side(c, d, b) < -1e-12:
                return True
        if cost is not None:
            cost.spend(STEP_COST["pair"] * (r - q))
    return False


def _rdp(pts, eps, cost=None):
    if len(pts) < 3:
        return list(pts)
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if cost is not None:
            cost.spend(STEP_COST["point"] * (b - a))
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy)
        best, idx = 0.0, -1
        for i in range(a + 1, b):
            d = abs(dy * (pts[i][0] - x1) - dx * (pts[i][1] - y1)) / n if n > 1e-12 else math.dist(pts[i], pts[a])
            if d > best:
                best, idx = d, i
        if best > eps and idx > 0:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def simplify(loop, eps, cost=None):
    """A closed loop with the points a tolerance of `eps` can spare removed (never fewer than three)."""
    p = [loop[0]]
    for q in loop[1:]:
        if math.dist(q, p[-1]) > 1e-9:
            p.append(q)
    if len(p) > 1 and math.dist(p[0], p[-1]) <= 1e-9:
        p.pop()
    if len(p) < 4:
        return p
    far = max(range(len(p)), key=lambda i: math.dist(p[i], p[0]))
    out = _rdp(p[:far + 1], eps, cost)[:-1] + _rdp(p[far:] + [p[0]], eps, cost)[:-1]
    return out if len(out) >= 3 else p


def nest(loops, cost=None):
    """Loops → [(outer, [holes])]: a loop inside an odd number of the others is a hole of the smallest one round it."""
    order = sorted(range(len(loops)), key=lambda i: -abs(area(loops[i])))
    box = [(min(q[0] for q in l), max(q[0] for q in l), min(q[1] for q in l), max(q[1] for q in l)) for l in loops]
    parent, depth = {}, {}
    for n, i in enumerate(order):
        probe = _probe(loops[i], cost)
        par = None
        for q in range(n - 1, -1, -1):                  # smallest larger loop first
            j = order[q]
            x0, x1, y0, y1 = box[j]
            if not (x0 <= probe[0] <= x1 and y0 <= probe[1] <= y1):
                continue                                # outside its box is outside it: no need to walk its edges
            if cost is not None:
                cost.spend(STEP_COST["point"] * len(loops[j]))
            if inside(probe, loops[j]):
                par = j
                break
        parent[i], depth[i] = par, (0 if par is None else depth[par] + 1)
    shapes = {i: (loops[i], []) for i in order if depth[i] % 2 == 0}
    for i in order:
        if depth[i] % 2 == 1 and parent[i] in shapes:
            shapes[parent[i]][1].append(loops[i])
    return [shapes[i] for i in order if i in shapes]


def _probe(loop, cost=None):
    """A point just inside the loop (a vertex sits ON the boundary, where 'inside' cannot be trusted)."""
    n = len(loop)
    for i in range(n):
        a, b, c = loop[i - 1], loop[i], loop[(i + 1) % n]
        m = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
        p = (b[0] + (m[0] - b[0]) * 1e-3, b[1] + (m[1] - b[1]) * 1e-3)
        if cost is not None:
            cost.spend(STEP_COST["point"] * n)
        if inside(p, loop):
            return p
    return loop[0]


TOUCH = 1e-7                      # outlines that come this near one another (in the mark's units) touch
_OFF = TOUCH / 4                  # how far off an outline its two sides are probed: nearer than anything it does not touch


def _contacts(loops, cost: "_Cost | None" = None, hot: "dict | None" = None) -> dict:
    """Which of these outlines meet one another → {(i, j): 2 where an edge of loop i runs THROUGH an edge of loop j,
    1 where the two only touch (a shared corner, a shared stretch of edge)} for i < j. Two outlines that are not in
    it are apart everywhere — so one is wholly inside the other or wholly outside it, and one point decides which.
    `hot`, when given, is filled with where each loop meets another: {loop: {edge number: [how far along it, 0 to
    1, …]}} (edge q runs from point q to point q + 1) — so that what is true along an edge can be asked piece by
    piece. One sweep over every edge, along the axis they crowd least (as crosses_itself)."""
    ea, eb, el, eln, eq = [], [], [], [], []
    for i, p in enumerate(loops):
        for q in range(len(p)):
            a, b = p[q], p[(q + 1) % len(p)]
            ea.append(a), eb.append(b), el.append(i), eln.append(math.dist(a, b)), eq.append(q)
    n, out = len(ea), {}
    if n < 2 or len(loops) < 2:
        return out
    if cost is not None:
        cost.spend(STEP_COST["edge"] * n)                # (the lists and the sort below)

    def met(loop, q, a, b, c, d, sc, sd, ln):
        """Where along the edge a→b the segment c→d meets it (sc, sd: which side of a→b its two ends lie, times ln)."""
        if cost is not None:
            cost.spend(STEP_COST["met"])
        ts = hot.setdefault(loop, {}).setdefault(q, [])
        along = lambda p: ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / (ln * ln)  # noqa: E731
        if (sc > 0) != (sd > 0) and sc != sd:            # it runs across the edge's line: there
            u = sc / (sc - sd)
            ts.append(along((c[0] + u * (d[0] - c[0]), c[1] + u * (d[1] - c[1]))))
        for p, side in ((c, sc), (d, sd)):               # an end of it lies on the edge's line: there
            if abs(side) <= TOUCH * ln:
                ts.append(along(p))
    lo = [[min(ea[i][k], eb[i][k]) for i in range(n)] for k in (0, 1)]
    hi = [[max(ea[i][k], eb[i][k]) for i in range(n)] for k in (0, 1)]
    crowd = [sum(h - l for l, h in zip(lo[k], hi[k])) / max(1e-12, max(hi[k]) - min(lo[k])) for k in (0, 1)]
    k = 0 if crowd[0] <= crowd[1] else 1
    (la, ha), (lb, hb) = (lo[k], hi[k]), (lo[1 - k], hi[1 - k])
    order = sorted(range(n), key=la.__getitem__)
    for q, i in enumerate(order):
        a, b, li, reach, top, low, t1 = ea[i], eb[i], el[i], ha[i] + TOUCH, hb[i] + TOUCH, lb[i] - TOUCH, TOUCH * eln[i]
        r = q + 1
        while r < n and la[order[r]] <= reach:
            j = order[r]
            r += 1
            lj = el[j]
            if lj == li or top < lb[j] or hb[j] < low:
                continue
            key = (li, lj) if li < lj else (lj, li)
            if hot is None and out.get(key) == 2:
                continue
            c, d = ea[j], eb[j]
            s1 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            s2 = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])
            if (s1 > t1 and s2 > t1) or (s1 < -t1 and s2 < -t1):
                continue                                  # the other edge lies clear to one side of this one
            t2 = TOUCH * eln[j]
            s3 = (d[0] - c[0]) * (a[1] - c[1]) - (d[1] - c[1]) * (a[0] - c[0])
            s4 = (d[0] - c[0]) * (b[1] - c[1]) - (d[1] - c[1]) * (b[0] - c[0])
            if (s3 > t2 and s4 > t2) or (s3 < -t2 and s4 < -t2):
                continue
            through = (((s1 > t1 and s2 < -t1) or (s1 < -t1 and s2 > t1)) and ((s3 > t2 and s4 < -t2) or (s3 < -t2 and s4 > t2)))
            if through or out.get(key) != 2:
                out[key] = 2 if through else 1
            if hot is not None:
                met(li, eq[i], a, b, c, d, s1, s2, eln[i])
                met(lj, eq[j], c, d, a, b, s3, s4, eln[j])
        if cost is not None:
            cost.spend(STEP_COST["pair"] * (r - q))
    return out


def _sides(p, cost: "_Cost | None" = None, avoid=()):
    """Two points a hair off the loop, either side of one of its corners → (just inside it, just outside it), or None
    for a loop with no corner to stand at. Nearer the loop than any outline that does not touch it, so what is true
    at them is true along the whole of that side. `avoid` = the edges at which another outline meets this one
    (_contacts' hot): a corner on one of them is no place to stand — the other outline is right there."""
    n = len(p)
    for sharp in (0.2, 0.0):                              # a square corner first: off a needle's tip is nowhere safe
        for i in range(n):
            if avoid and (i in avoid or (i - 1) % n in avoid):
                continue
            a, b, c = p[i - 1], p[i], p[(i + 1) % n]
            mx, my = (a[0] + c[0]) / 2 - b[0], (a[1] + c[1]) / 2 - b[1]
            d, e, f = math.hypot(mx, my), math.dist(a, b), math.dist(c, b)
            if d < 8 * _OFF or e < 8 * _OFF or f < 8 * _OFF:
                continue
            ux, uy = mx / d, my / d
            if abs(ux * (a[1] - b[1]) - uy * (a[0] - b[0])) < sharp * e or abs(ux * (c[1] - b[1]) - uy * (c[0] - b[0])) < sharp * f:
                continue
            pin, pout = (b[0] + ux * _OFF, b[1] + uy * _OFF), (b[0] - ux * _OFF, b[1] - uy * _OFF)
            if cost is not None:
                cost.spend(STEP_COST["point"] * 2 * n)
            if inside(pin, p) and not inside(pout, p):
                return pin, pout
    return None


def _beside(p, others, cost: "_Cost | None" = None):
    """_sides for a loop that meets other outlines at every corner (squares set corner to corner): the two points
    are taken off the middle of an edge instead — the place along the loop farthest from all of `others`. None when
    there is no such place (another outline lies along all of it)."""
    def far(pt, q):                                       # how far a point is from a loop's nearest edge
        best = math.inf
        for i in range(len(q)):
            (ax, ay), (bx, by) = q[i - 1], q[i]
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / (dx * dx + dy * dy or 1.0)))
            best = min(best, math.hypot(pt[0] - ax - t * dx, pt[1] - ay - t * dy))
        return best

    n = len(p)
    if cost is not None:
        cost.spend(STEP_COST["far"] * 3 * n * sum(len(q) for q in others) + STEP_COST["point"] * 2 * n)
    spots = [(p[i - 1], p[i], (p[i - 1][0] + (p[i][0] - p[i - 1][0]) * t, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * t))
             for i in range(n) for t in (0.5, 0.25, 0.75)]
    reach = [[far(m, q) for _, _, m in spots] for q in others]
    reach = [r for r in reach if max(r) >= 64 * _OFF]     # (the same outline drawn again lies along all of it: no help)
    best, at = max(((min((r[k] for r in reach), default=math.inf), k) for k in range(len(spots))), default=(0.0, 0))
    if best < 64 * _OFF:
        return None
    a, b, m = spots[at]
    e = math.dist(a, b)
    nx, ny = (b[1] - a[1]) / e * _OFF, (a[0] - b[0]) / e * _OFF
    u, v = (m[0] + nx, m[1] + ny), (m[0] - nx, m[1] - ny)
    return (u, v) if inside(u, p) and not inside(v, p) else (v, u) if inside(v, p) and not inside(u, p) else None


def _circle(r, n=96):
    return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _flat(loop, nd):
    return [round(v, nd) for pt in loop for v in pt]


# ── the seal ──────────────────────────────────────────────────────────────────
_STOP = {"the", "and", "of", "at", "a", "an", "llc", "inc", "co", "company", "ltd", "by", "for", "on", "in", "to", "s"}
_LEADS = {"by", "for", "on", "in", "to", "at", "of"}    # small words that are part of a name when it opens with one
# Letters the seal never sets BY ITSELF: a net for the obvious, not a promise that nothing slips through (the run log
# prints the letters; hero.mark.initials sets any others, and what is set there is never screened).
_UNFORTUNATE = frozenset(
    "ARS ASS BAD BAH BUM COK CON CUM CUN DIC DIE DIK DIM DOA DTF DUD DUI DUM EWW FAG FAP FAT FCK FKU FUC FUK FUQ FUX GAG "
    "HAG HIV HOE HOR HPV ICK ILL JAP JEW KKK KUM LIE MAD MEH NAG NAH NIG PEE PIG PIS PMS POO POX PUS RAT RIP ROT SAD SAG "
    "SEX SIN SOB STD STI SUK SUX TIT UGH UTI VAG WOE WOP WTF WTH YUK ZIT BJ BM BO BS FK FU HO NO SS VD S&M T&A "
    "FFS FML KYS POS STF GAY GOD SHT JIZ DIX XXX".split())
_APOSTROPHES = str.maketrans("’‘`´ʼʻʽ", "'''''''")
_GLYPHS: dict | None = None


def glyphs() -> dict:
    global _GLYPHS
    if _GLYPHS is None:
        _GLYPHS = json.loads((LOGO3D / "glyphs.json").read_text())["fonts"]
    return _GLYPHS


# Letters NFKD leaves whole: without this a name lost them ('Phở Đức' was set PU, 'Straße' became two words).
_FOLD = str.maketrans({"Đ": "D", "đ": "d", "Ð": "D", "ð": "d", "Ø": "O", "ø": "o", "Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe",
                       "Ł": "L", "ł": "l", "Þ": "TH", "þ": "th", "ß": "ss", "ẞ": "SS", "ı": "i"})
_PARTICLES = {"de", "del", "du", "da", "di"}            # Casa de la Luna → CL: left out in mid-name, with the article after it
_ARTICLES = {"la", "las", "los", "le", "l", "el"}


def _ascii(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "").translate(_FOLD)) if not unicodedata.combining(c))


def _unset_letters(name: str) -> str:
    """Letters of the name no face of the seal carries (another script): the seal is set from the rest."""
    return "".join(dict.fromkeys(c for c in _ascii(name).translate(_APOSTROPHES)
                                 if c.isalpha() and not c.isascii() and unicodedata.category(c) != "Lm"))


# Two or three capitals that open a name are its letters (RKJ Ranch, JR Plumbing) — unless they are simply a word
# written large (BIG Burger Bar, HOT Yoga, RED Barn), which is one word of the name like any other.
_PLAIN_WORDS = frozenset(
    "AM AN AS AT BE BY DO GO HI IF IN IS ME MY NO OF OH ON OR SO TO UP WE "
    "ACE ACT ADD AGE AID AIM AIR ALE ALL AND ANT ANY APE ARC ARE ARK ARM ART ASH ASK ATE AXE BAD BAG BAN BAR BAT BAY BED BEE "
    "BET BIG BIN BIT BOW BOX BOY BUD BUG BUN BUS BUY CAB CAN CAP CAR CAT COD COG COT COW COY CRY CUB CUE CUP CUT DAB DAD DAM "
    "DAY DEN DEW DIG DIM DIP DOE DOG DOT DRY DUB DUE DUG DUO DYE EAR EAT EEL EGG ELF ELK ELM END ERA EVE EYE FAB FAD FAN FAR "
    "FAT FED FEE FEW FIG FIN FIR FIT FIX FLY FOG FOR FOX FRY FUN FUR GAL GAP GAS GAY GEM GET GIG GIN GOD GOT GUM GUN GUT GUY "
    "GYM HAM HAS HAT HAY HEN HER HEY HID HIM HIP HIS HIT HOG HOP HOT HOW HUB HUE HUG HUT ICE ICY INK INN ION IVY JAB JAM JAR "
    "JAW JAY JET JIG JOB JOG JOY JUG KEG KEY KID KIN KIT LAB LAD LAP LAW LAY LEG LET LID LIP LIT LOG LOT LOW MAD MAN MAP MAT "
    "MAX MAY MEN MET MIX MOB MOM MOP MUD MUG NAP NET NEW NIL NOD NOR NOT NOW NUT OAK OAR OAT ODD OFF OIL OLD ONE ORE OUR OUT "
    "OWL OWN PAD PAL PAN PAR PAT PAW PAY PEA PEG PEN PEP PET PIE PIG PIN PIT POD POP POT PRO PUB PUG PUP PUT RAG RAM RAN RAT "
    "RAW RAY RED RIB RID RIG RIM RIP ROB ROD ROW RUB RUG RUM RUN RYE SAD SAP SAT SAW SAY SEA SEE SET SEW SHE SHY SIP SIR SIT "
    "SIX SKI SKY SLY SOD SON SOW SOY SPA SPY SUB SUM SUN TAB TAG TAN TAP TAR TAX TEA TEN THE TIE TIN TIP TOE TON TOO TOP TOW "
    "TOY TRY TUB TUG TWO URN USE VAN VAT VET VIA VOW WAR WAS WAX WAY WEB WED WET WHO WHY WIG WIN WIT WOK WON WOO WOW YAK YAM "
    "YAP YES YET YEW YOU YUM ZAP ZEN ZIP ZOO".split())


def _letters_and_numbers(name: str) -> tuple[str, list, str]:
    """(the letters a name gives before anything is screened, the numbers of the name that did not fit beside them,
    the capitals the name opens with when they were passed over because they read as something unfortunate).
    Small words are left out ('The Lilewtim Apple' → LA) — but never one that is plainly part of the name: a single
    letter glued to its neighbour ('A&W', 'A-1', 'A.J.', 'A+'), a word either side of an & ('In & Out'), a hyphenated
    one ('Co-Op'), an 'A' no noun follows ('A to Z'), a word that carried an accent ('Quán Ăn Ngon': Ăn is no
    article). An apostrophe inside a word joins it (O'Brien, Ka'ena, Hawaiʻi are one word each); a number is set
    whole or not at all."""
    name = str(name or "")[:200]                        # a seal reads three words; a junk name is not read to its end
    marked = {_ascii(t).lower() for t in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", name)) if not t.isascii()}
    raw = re.sub(r"'[A-Za-z]{1,2}\b", "", _ascii(name).translate(_APOSTROPHES))        # Karen's → Karen
    glued = False
    if len(re.findall(r"[A-Za-z0-9]+", raw)) == 1:      # a name written as ONE word may hold two: HujtApcap, PujsarKurf —
        glued = re.match(r"\W*[A-Z]{2,3}(?=[A-Z][a-z])", raw) is not None              # or initials and a word: JVEdloswoucz
        raw = re.sub(r"(?<=[A-Z]{2})(?=[A-Z][a-z])", " ", raw)

        def two_words(m):                               # never McDonald, DeLuca, VanMeter, iHop: one name each
            parts = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(0)).split()
            if len(parts) > 1 and (len(parts[0]) == 1 or parts[0].lower() in ("mc", "mac", "de", "del", "di", "la", "le", "van", "von", "st")):
                parts[:2] = [parts[0] + parts[1]]
            return " ".join(parts)
        raw = re.sub(r"[A-Za-z]+", two_words, raw)
    raw = re.sub(r"(?<=[A-Za-z])'(?=[A-Za-z])", "", raw)                               # O'Brien, Ka'ena: one word
    raw = re.sub(r"(?<=\d)[-/](?=\d)", "", raw)                                        # 24/7, 1-800: one number
    raw = re.sub(r"(?i)(?<=[\s-])(?:and|n)(?=[\s-])", "&", raw)                        # Rock and Roll, Bjuud n Gbol, Rock-N-Roll

    def one_word(m):                                    # Hiw-ba-ciiif, Co-op: syllables of one word, not three words
        rest = m.group(0).split("-")[1:]
        return m.group(0).replace("-", "") if any(len(r) <= 3 and r not in _STOP for r in rest) else m.group(0)
    raw = re.sub(r"[A-Za-z]+(?:-[a-z]+)+(?![A-Za-z0-9-])", one_word, raw)
    found = list(re.finditer(r"[A-Za-z0-9]+", raw))
    words = [m.group(0) for m in found]
    gaps = [raw[a.end():b.start()] for a, b in zip(found, found[1:])]                  # what stands between two words
    if not words:
        return "", [], ""
    tail = raw[found[-1].end():]

    def amp(gap):
        return "&" in gap or "+" in gap

    def around(i):
        return (gaps[i - 1] if i else ""), (gaps[i] if i < len(gaps) else tail)

    def particle(i):                                    # de, du, del: small, written small, and never the word a name opens with
        before, after = around(i)
        return (i > 0 and words[i] in _PARTICLES and words[i] not in marked
                and not (amp(before) or amp(after) or "-" in (before, after)))

    def part_of_the_name(i):
        w, (before, after) = words[i].lower(), around(i)
        nxt = words[i + 1].lower() if i + 1 < len(words) else ""
        if w in ("the", "and"):
            return False
        if w in marked:
            return True                                             # Ăn, Só: a word of theirs that only looks like one of ours
        glued = bool((before and not before[-1].isspace()) or (after and not after[0].isspace()))
        if (amp(before) or amp(after) or "-" in (before, after)) and not (words[i] in ("a", "an") and nxt and not glued and not amp(after)):
            return True                                             # In & Out — but 'a Spoon and a Spatula' is still an article
        if w == "an":
            return not nxt or (i > 0 and words[i - 1].lower() == "the")     # Phở An, The An Family: no article there
        if len(w) > 1:
            return i == 0 and w in _LEADS                           # By the Gkemus, In Stitches, On Point: the name opens with it
        if glued:
            return True                                             # A.J., A/C, Type-A: glued, so a letter of the name
        if w == "s":
            return i == 0 or words[i] == "S"                        # Bar S Ranch; a small s is a possessive that lost its mark
        if i > 0 and words[i] == "A":
            return True                                             # Lazy A Ranch, Rent A Center: a capital in mid-name is a letter of it
        return not nxt or nxt in _STOP or nxt.isdigit() or nxt == "plus" or (i > 0 and words[i - 1].lower() == "the")

    def left_out(i):
        w = words[i].lower()
        if w in _STOP:
            return not part_of_the_name(i)
        return particle(i) or (i > 1 and w in _ARTICLES and w not in marked and particle(i - 1))   # Casa de la Luna, Casa de La Luna

    keep = [i for i in range(len(words)) if not left_out(i)] or list(range(len(words)))
    i = keep[0]
    first, nxt, gap = words[i], (words[i + 1] if i + 1 < len(words) else ""), (gaps[i] if i < len(gaps) else "")
    ordinal = re.compile(r"\d+(?:st|nd|rd|th)", re.I)
    if first.isdigit() and 2 <= len(first) <= 3:
        return first, [], ""                                        # 218 Honey: a number that fits is set whole
    if len(first) <= 3 and re.search(r"\d", first) and re.search(r"[A-Za-z]", first) and not ordinal.fullmatch(first):
        return first.upper(), [], ""                                # A1 Auto Repair, 2D Acres, 4X4 Outfitters, H2O Spa
    passed = ""
    if (re.fullmatch(r"[A-Z]{2,3}", first) and (len(words) == 1 or re.search(r"[a-z]", raw)) and first not in _PLAIN_WORDS
            and not (gap and not gap[0].isspace() and amp(gap))):
        if first not in _UNFORTUNATE:                               # RKJ Ranch, JR Plumbing, ABC: capitals that open a name are its letters
            return ((first + nxt[:1]).upper()[:3] if glued and nxt else first), [], ""       # JVEdloswoucz is JVE
        passed = first                                              # PMS Plumbing: the words' own initials instead, and said so
    if len(first) == 1 and first.isalpha() and gap.strip() in ("-", "") and nxt.isdigit() and len(nxt) <= 2 and (gap == "-" or i == 0):
        return (first + nxt).upper(), [], ""                        # A-1, K-9, and the spaced spellings: A 1, A - 1

    def joins(g, a="", b=""):                           # an &, a + that stands between the two (A+ Plumbing is A-plus), or
        return "&" in g or re.fullmatch(r"\s+\+\s+", g) is not None or (g == "+" and len(a) > 1 and len(b) > 1)    # Salt+Stone

    if len(first) == 1 and len(nxt) == 1 and joins(gap):
        return f"{first}&{nxt}".upper(), [], passed                 # A&W Tree Farm: the pair is the name's own initials
    if len(keep) == 2 and joins(raw[found[keep[0]].end():found[keep[1]].start()], words[keep[0]], words[keep[1]]):
        return f"{words[keep[0]][0]}&{words[keep[1]][0]}".upper(), [], passed   # Smith & Jones, Salt + Stone
    out, unset = "", []
    for k in keep:                                                  # a number is set whole or left out, never cut to its
        if len(out) >= 3:                                           # first digit: Pwuzajvh 31 Farm → P31, Farm 484 → F
            break
        w = words[k]
        if not re.search(r"\d", w):
            out += w[0]
            continue
        if ordinal.fullmatch(w) or re.fullmatch(r"\d+[A-Za-z]{2,}", w):
            units = [re.match(r"\d+", w).group(0)]                  # 3rd Street, 24hr Fitness: the number
        elif len(w) <= 3:
            units = [w]                                             # Highway 2A, Unit 7B, Bar 5x5: one unit, whole or not at all
        else:
            units = re.findall(r"[A-Za-z]+|\d+", w)                 # Route66, Studio54, Fit4Life: the word's letter and its number
        for u in units:
            if len(out) >= 3:
                break
            if u.isalpha() and len(units) > 1:
                out += u[0]
            elif len(u) == 1 or (len(units) == 1 and not u.isdigit() and len(out) + len(u) <= 3) or (u.isdigit() and len(out) + len(u) <= 3):
                out += u
            else:
                unset.append(u)
    return (out or "".join(words[k][0] for k in keep[:3])).upper(), (unset if out else []), passed


def _letters(name: str) -> str:
    return _letters_and_numbers(name)[0]


def _screened(letters: str) -> str:
    """Letters that spell something unfortunate lose their last one; if that reads no better, only the first stays."""
    if letters not in _UNFORTUNATE:
        return letters
    shorter = letters[:-1].rstrip("&")
    return shorter if shorter and shorter not in _UNFORTUNATE else letters[:1]


def initials(name: str) -> str:
    """'Hethah Family Farm' → HFF · 'The Lilewtim Apple' → LA · 'Smith & Jones' → S&J · 'A&W Tree Farm' → A&W ·
    'A-1 Auto' → A1 · '218 Honey' → 218 · 'Muwgpi' → M. The seal's own choice, so it is screened: 'Watkins Tree
    Farm' → WT (initials_note says when that happened). Letters given in the spec go to seal(text=…) untouched."""
    return _screened(_letters(name))


def initials_note(name: str) -> str:
    """One plain sentence when initials(name) is not the letters the name gives (they read as a word), else ''.
    For the run log: the builder prints it, with how to set other letters (hero.mark.initials)."""
    natural, unset, passed = _letters_and_numbers(name)
    chosen = _screened(natural)
    if chosen != natural:
        return f"the seal's letters would read {natural} — set as {chosen} instead"
    if passed:
        return f"the name opens with {passed} — set as {chosen} from its words instead"
    if unset:
        return f"the name's number ({', '.join(unset)}) does not fit beside its letters in the seal — set as {chosen} without it"
    other = _unset_letters(name)
    if other:
        return (f"the name has letters the seal's faces do not carry ({other[:6]}) — "
                + (f"set as {chosen} from the rest of it" if chosen else "nothing is left to set"))
    return ""


def seal(name: str, face: str = "fraunces", text: str | None = None) -> dict:
    """The round seal: two rings and the initials. `text` overrides the initials (1–3 of A–Z, 0–9, &) and is set
    exactly as given; without it the mark carries "note" when initials() had to step back from a word."""
    fonts = glyphs()
    font = fonts.get(face) or fonts["fraunces"]
    t = re.sub(r"[^A-Z0-9&]", "", _ascii(text if text else initials(name)).upper())[:3]
    if not t:
        raise MarkError(f"no letter or digit in {name!r} to set in the seal")
    cap = font["cap"]
    placed, x = [], 0.0
    for ch in t:
        g = font["glyphs"][ch]
        gx = [px for c in g["c"] for px, _ in c]
        x -= min(0.0, min(gx))                       # an outline that starts left of its origin does not reach back
        placed.append((g, x))
        x += max(g["w"], max(gx)) + 0.03             # nor does one that runs past its advance touch the next letter
    per = [[[(px + ox, py) for px, py in c] for c in g["c"]] for g, ox in placed]      # each letter's own loops
    xs = [p[0] for gl in per for l in gl for p in l]
    cx, cy = (min(xs) + max(xs)) / 2, cap / 2
    per = [[[(px - cx, py - cy) for px, py in l] for l in gl] for gl in per]
    reach = max(math.hypot(px, py) for gl in per for l in gl for px, py in l)
    k = min(3.02 / reach, 3.7 / cap)                 # inside the inner ring, and never taller than it can carry
    per = [[simplify([(px * k, py * k) for px, py in l], 0.012) for l in gl] for gl in per]
    shapes = [{"o": _flat(_circle(4.3), 2), "h": [_flat(_circle(3.9), 2)], "d": 0.55},
              {"o": _flat(_circle(3.66, 72), 2), "h": [_flat(_circle(3.56, 72), 2)], "d": 0.4}]
    for gl in per:                                   # nested letter by letter: one is never a hole of its neighbour
        for outer, holes in nest([l for l in gl if len(l) >= 3]):
            shapes.append({"o": _flat(outer, 2), "h": [_flat(h, 2) for h in holes], "d": 0.9})
    mark = {"kind": "seal", "label": t, "w": 8.6, "h": 8.6, "bevel": 0.035, "shapes": shapes}
    note = "" if text else initials_note(name)
    if note:
        mark["note"] = note
    return mark


# ── their own logo, from its vector file: reading it (the parse layer) ────────
_SKIP = {"defs", "clippath", "mask", "pattern", "symbol", "marker", "lineargradient", "radialgradient", "filter",
         "metadata", "title", "desc", "style", "script", "foreignobject", "animate", "set"}
_ANIMATED = frozenset(("animate", "set", "animatetransform", "animatemotion", "animatecolor", "discard"))   # (SMIL: refused)
# the colour names a browser knows (all 148 of them: 'darkblue' was drawn in the brand colour)
_NAMED = {k: "#" + v for k, v in (p.split(":") for p in (
    "aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4 "
    "black:000000 blanchedalmond:ffebcd blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 "
    "cadetblue:5f9ea0 chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc "
    "crimson:dc143c cyan:00ffff darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 "
    "darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b darkmagenta:8b008b darkolivegreen:556b2f "
    "darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a darkseagreen:8fbc8f "
    "darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f darkturquoise:00ced1 darkviolet:9400d3 "
    "deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222 "
    "floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700 "
    "goldenrod:daa520 gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 "
    "indianred:cd5c5c indigo:4b0082 ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 "
    "lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6 lightcoral:f08080 lightcyan:e0ffff "
    "lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3 lightpink:ffb6c1 "
    "lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899 lightslategrey:778899 "
    "lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 limegreen:32cd32 linen:faf0e6 magenta:ff00ff "
    "maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db "
    "mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc "
    "mediumvioletred:c71585 midnightblue:191970 mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 "
    "navajowhite:ffdead navy:000080 oldlace:fdf5e6 olive:808000 olivedrab:6b8e23 orange:ffa500 "
    "orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98 paleturquoise:afeeee "
    "palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd "
    "powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1 "
    "saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee sienna:a0522d "
    "silver:c0c0c0 skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090 snow:fffafa "
    "springgreen:00ff7f steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 "
    "turquoise:40e0d0 violet:ee82ee wheat:f5deb3 white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32 "
).split())}
# a number as a browser reads one in SVG: a digit after any decimal point ('80.' and '5.e1' are not numbers to it)
_NUM = re.compile(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|(" + _NUM.pattern + ")")
_SPACES = " \t\n\r\f"                                   # what SVG counts as space (not every Unicode space)
_FLOAT_MAX = 3.4028234663852886e38                       # a browser keeps SVG numbers as floats: past this one is no number
_I = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_XLINK = "{http://www.w3.org/1999/xlink}href"
_XHTML = "http://www.w3.org/1999/xhtml"
_SVGNS = "{http://www.w3.org/2000/svg}"


def _numbers(raw):
    """A list of numbers as a browser reads one (a viewBox, a transform's arguments, a polygon's points): each from
    the next by spaces, or by one comma with spaces either side, and nothing else anywhere. → [float], or None
    where a browser stops reading — a comma doubled, before the first number or after the last, '80.', a word."""
    s, at, n, out = str(raw), 0, len(str(raw)), []
    while at < n and s[at] in _SPACES:
        at += 1
    while at < n:
        m = _NUM.match(s, at)
        v = float(m.group()) if m else math.inf
        if not abs(v) <= _FLOAT_MAX:
            return None
        out.append(v)
        at = m.end()
        while at < n and s[at] in _SPACES:
            at += 1
        if at < n and s[at] == ",":
            at += 1
            while at < n and s[at] in _SPACES:
                at += 1
            if at >= n:
                return None
    return out


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""


def _mul(m, n):
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return (a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f)


def _apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def _inverse(m):
    """The matrix that undoes m, or None when m flattens everything onto a line (nothing of it can be seen)."""
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-18:
        return None
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


_TRANSFORM = re.compile(r"[ \t\n\r\f]*(,[ \t\n\r\f]*)?(matrix|translate|scale|rotate|skewX|skewY)[ \t\n\r\f]*\(([^()]*)\)")
_TAKES = {"matrix": (6,), "translate": (1, 2), "scale": (1, 2), "rotate": (1, 3), "skewX": (1,), "skewY": (1,)}


def _transform(s: str):
    """A transform attribute as one matrix. It is read whole or refused: a part skipped would move the shape (and
    one a browser cannot read, it ignores whole — '10,,20', '10.' — so that is refused too)."""
    m, s, at = _I, (s or "").strip(_SPACES), 0
    while at < len(s):
        hit = _TRANSFORM.match(s, at)
        v = _numbers(hit.group(3)) if hit and (at or not hit.group(1)) else None
        if v is None or len(v) not in _TAKES[hit.group(2)]:
            raise MarkError(f"it places a shape with a transform this cannot read ({s[:48]!r})")
        name, at = hit.group(2), hit.end()
        if name == "matrix":
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            a = math.radians(v[0])
            t = (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX":
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        else:
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        m = _mul(m, t)
    return m


def color(s) -> str | None:
    """'#abc' / '#aabbcc' / 'rgb(1,2,3)' / 'hsl(200,50%,40%)' / a colour name → '#aabbcc'; anything else (a
    gradient, currentColor, oklch(), a word) → None."""
    s = str(s or "").strip().lower()
    m = re.fullmatch(r"hsla?\(([^)]*)\)", s)
    if m:                                                # as a browser works it out (CSS Color 4), halves rounding up
        parts = [p for p in re.split(r"[,\s/]+", m.group(1).strip()) if p]
        hue = re.fullmatch(r"(" + _NUM.pattern + r")(deg|turn|rad|grad)?", parts[0]) if parts else None
        if len(parts) not in (3, 4) or not hue or not all(re.fullmatch(_NUM.pattern + "%", p) for p in parts[1:3]):
            return None
        h = float(hue.group(1)) * {None: 1, "deg": 1, "turn": 360, "rad": 180 / math.pi, "grad": 0.9}[hue.group(2)]
        sat, lig = (max(0.0, min(1.0, float(p[:-1]) / 100)) for p in parts[1:3])
        if not math.isfinite(h):
            return None

        def f(n):
            k = (n + h / 30) % 12
            return lig - sat * min(lig, 1 - lig) * max(-1.0, min(k - 3, 9 - k, 1.0))
        return "#" + "".join(f"{math.floor(f(n) * 255 + 0.5):02x}" for n in (0, 8, 4))
    if re.fullmatch(r"#[0-9a-f]{3}", s):
        return "#" + "".join(c * 2 for c in s[1:])
    if re.fullmatch(r"#[0-9a-f]{6}", s):
        return s
    if re.fullmatch(r"#[0-9a-f]{8}", s):
        return s[:7]
    if re.fullmatch(r"#[0-9a-f]{4}", s):
        return "#" + "".join(c * 2 for c in s[1:4])
    m = re.fullmatch(r"rgba?\(([^)]*)\)", s)
    if m:
        parts = [p.strip() for p in re.split(r"[,\s/]+", m.group(1).strip()) if p.strip()]
        try:
            rgb = [math.floor((float(p[:-1]) * 255 / 100 if p.endswith("%") else float(p)) + 0.5) for p in parts[:3]]
            if len(rgb) == 3 and len(parts) in (3, 4):   # halves round up, as a browser rounds them (30% is 77, not 76)
                return "#" + "".join(f"{max(0, min(255, v)):02x}" for v in rgb)
        except (ValueError, OverflowError):              # a word, a NaN, an infinity: no colour
            return None
    return _NAMED.get(s)


def _lum(hexc: str) -> float:
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _opacity(raw, default: float = 1.0) -> float:
    """An opacity as a number from 0 to 1 ('.5', '50%'); missing → `default`. One that is neither is a MarkError:
    read as opaque it would turn a faint shadow into a solid slab."""
    s = str(raw if raw is not None else "").strip()
    if not s:
        return default
    try:
        v = float(s[:-1]) / 100 if s.endswith("%") else float(s)
    except ValueError:
        v = math.nan
    if v != v:
        raise MarkError(f"it sets an opacity this cannot read ({s[:24]!r})")
    return max(0.0, min(1.0, v))


def _alpha(s) -> float:
    """How opaque a colour says it is: 1, unless it carries an alpha of its own — #rgba, #rrggbbaa, rgba(), rgb(… / a),
    'transparent'. color() gives the colour; this gives how much of it is there."""
    s = str(s or "").strip().lower()
    if s == "transparent":
        return 0.0
    if re.fullmatch(r"#[0-9a-f]{4}", s):
        return int(s[4] * 2, 16) / 255
    if re.fullmatch(r"#[0-9a-f]{8}", s):
        return int(s[7:9], 16) / 255
    m = re.fullmatch(r"(?:rgb|hsl)a?\(([^)]*)\)", s)
    parts = [p for p in re.split(r"[,\s/]+", m.group(1).strip()) if p] if m else []
    return _opacity(parts[3]) if len(parts) == 4 else 1.0


# ── what a file may say about its paint ──
# Every property a style or an attribute sets is in one of these lists, or the file is refused: what this READS
# (exactly — a value it cannot read exactly is refused where it is read), what is INERT in a drawing of filled
# shapes (it styles text, which is refused when it has words; a stroke's dashes, which only take from a stroke the
# stroke rules already weigh; the pointer; the renderer's hints; or it is no property a browser knows), and what
# changes nothing at one value (filter: none). Anything else can change the picture without this knowing how.
_INHERITED = frozenset(("fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linejoin",
                        "stroke-linecap", "stroke-miterlimit", "visibility", "color", "clip-rule"))
_CROPPING = frozenset(("clip-path", "-webkit-clip-path", "mask", "mask-image", "-webkit-mask", "-webkit-mask-image"))
_MOVING = frozenset(("transform", "rotate", "scale", "translate"))
_READ = _INHERITED | _CROPPING | _MOVING | frozenset((
    "opacity", "display", "overflow", "stop-color", "stop-opacity", "mask-type", "vector-effect", "transform-origin", "transform-box"))
_INERT = frozenset((
    "letter-spacing", "word-spacing", "line-height", "white-space", "writing-mode", "direction", "unicode-bidi",
    "dominant-baseline", "alignment-baseline", "baseline-shift", "glyph-orientation-vertical", "glyph-orientation-horizontal",
    "kerning", "inline-size", "shape-inside", "shape-subtract", "shape-padding", "shape-margin", "block-progression",
    "tab-size", "word-break", "overflow-wrap", "word-wrap", "hyphens", "line-break", "shape-rendering", "color-rendering",
    "image-rendering", "color-interpolation", "color-interpolation-filters", "buffered-rendering", "enable-background",
    "flood-color", "flood-opacity", "lighting-color", "cursor", "pointer-events", "user-select", "touch-action", "isolation",
    "paint-order", "stroke-dasharray", "stroke-dashoffset", "solid-color", "solid-opacity", "clip", "will-change", "speak",
    "caret-color", "content", "quotes", "counter-reset", "counter-increment", "orphans", "widows", "vertical-align",
    "list-style", "list-style-type", "list-style-position", "list-style-image", "page-break-before", "page-break-after",
    "page-break-inside", "break-before", "break-after", "break-inside", "resize", "scroll-behavior", "accent-color", "font",
    "filter-blend-mode", "filter-gaussianblur-deviation", "line-progression"))   # (the last three: old Inkscape's, no browser's)
_INERT_PREFIX = ("font-", "text-", "transition", "animation-", "--", "-inkscape-", "-sodipodi-", "-moz-", "-ms-", "-o-",
                 "-epub-", "-adobe-", "-illustrator-", "-sketch-", "-figma-")
_NEUTRAL = {"filter": ("none",), "mix-blend-mode": ("normal",), "marker": ("none",), "marker-start": ("none",),
            "marker-mid": ("none",), "marker-end": ("none",), "animation": ("none",), "animation-name": ("none",),
            "backdrop-filter": ("none",), "offset-path": ("none",), "outline": ("none", "0"), "outline-style": ("none",),
            "box-shadow": ("none",), "zoom": ("1", "normal", "100%")}
# the attributes a browser reads as a style (beneath every rule): the presentation attributes, less the geometry ones
_PRESENTATION = frozenset((
    "alignment-baseline", "baseline-shift", "clip", "clip-path", "clip-rule", "color", "color-interpolation",
    "color-interpolation-filters", "color-rendering", "cursor", "direction", "display", "dominant-baseline", "fill",
    "fill-opacity", "fill-rule", "filter", "flood-color", "flood-opacity", "font-family", "font-size", "font-size-adjust",
    "font-stretch", "font-style", "font-variant", "font-weight", "glyph-orientation-horizontal", "glyph-orientation-vertical",
    "image-rendering", "letter-spacing", "lighting-color", "marker-end", "marker-mid", "marker-start", "mask", "mask-type",
    "opacity", "overflow", "paint-order", "pointer-events", "shape-rendering", "stop-color", "stop-opacity", "stroke",
    "stroke-dasharray", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "stroke-opacity",
    "stroke-width", "text-anchor", "text-decoration", "text-rendering", "transform-origin", "unicode-bidi", "vector-effect",
    "visibility", "word-spacing", "writing-mode"))
_KEYWORDS = ("inherit", "initial", "unset")
_PROPERTY = re.compile(r"--[\w-]+|-?[A-Za-z_][\w-]*")


def _inert(k: str, v: str) -> bool:
    """Can this declaration change nothing a browser paints here?"""
    if k in _INERT or (k.startswith(_INERT_PREFIX) and k != "animation-name"):
        return True
    low = v.strip().lower()
    return k in _NEUTRAL and (low in _NEUTRAL[k] or low in _KEYWORDS)


def _valid(k: str, v: str) -> bool:
    """False for a value a browser drops as invalid: the declaration is then as if it were never written, and the one
    beneath it (a rule's, the attribute's, the parent's) holds — a negative stroke-width does not take the stroke away."""
    low = v.strip(_SPACES).lower()
    if low in _KEYWORDS:
        return True
    if not low:                                          # (fill="" is no fill: the parent's holds)
        return False
    if k in ("fill-rule", "clip-rule"):
        return low in ("nonzero", "evenodd")
    if k == "visibility":
        return low in ("visible", "hidden", "collapse")
    if k == "stroke-width":
        hit = _LENGTH.fullmatch(v)
        return not hit or float(hit.group(1)) >= 0       # (one this cannot read at all is refused where it is read)
    return True


def _decls(body: str):
    """A declaration block (a rule's, or a style="") → [(property, value, important)], split where a browser splits it
    — at a ';' that is not inside quotes or brackets. One a browser drops (no ':', no name, nothing after it) is left out."""
    body = "".join(part.partition("*/")[2] if n else part for n, part in enumerate(body.split("/*")))
    out, depth, quote, start = [], 0, "", 0

    def one(text):
        k, colon, v = text.partition(":")
        k = k.strip(_SPACES)
        k = k if k.startswith("--") else k.lower()
        hit = re.search(r"!\s*important\s*$", v, re.I)
        v = (v[:hit.start()] if hit else v).strip(_SPACES)
        if colon and v and _PROPERTY.fullmatch(k):
            out.append((k, v, bool(hit)))
    for at, ch in enumerate(body + ";"):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]" and depth:
            depth -= 1
        elif ch == ";" and not depth:
            one(body[start:at])
            start = at + 1
    if start < len(body):               # a bracket or a quote left open: a browser closes it where the text ends
        one(body[start:])
    return out


_AT_SKIP = frozenset(("keyframes", "-webkit-keyframes", "font-face", "page", "counter-style", "property",
                      "font-feature-values", "font-palette-values"))


def _rules(text: str):
    """A <style> block → [(selector, declarations, where)] in the order they are written: `where` is '' for a rule
    of its own, else what it stands inside — '@media', '@supports', … or 'nested' (inside another rule) — which
    decides by the screen, the reader's settings or the drawing whether a browser applies it at all. An @-statement
    (@import …;) comes as (statement, '', '@'). What a block of keyframes or fonts holds styles no shape at rest
    and is left out. No regex: it cannot backtrack. Where each block ends is found in one pass over the text, and
    blocks nested more than MAX_DEPTH deep are a MarkError (no stylesheet of a logo comes near that)."""
    text = "".join(part.partition("*/")[2] if n else part for n, part in enumerate(text.split("/*")))        # comments out
    text = text.replace("<!--", " ").replace("-->", " ")
    out: list = []
    ends, opened, quote = {}, [], ""                     # where each block that opens at a '{' ends
    for i, ch in enumerate(text):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "{":
            opened.append(i)
            if len(opened) > MAX_DEPTH:
                raise MarkError(f"it has a stylesheet that nests its rules more than {MAX_DEPTH} deep — not a logo file")
        elif ch == "}" and opened:
            ends[opened.pop()] = i

    def block(lo, hi, where):
        """Read the rules in text[lo:hi]; → the declarations that stand there itself (a rule's own, around any nested rule)."""
        own, at, start, quote = [], lo, lo, ""
        while at < hi:
            ch = text[at]
            if quote:
                quote = "" if ch == quote else quote
            elif ch in "\"'":
                quote = ch
            elif ch == ";":
                part = text[start:at].strip()
                (out.append((part, "", "@")) if part.startswith("@") else own.append(part))
                start = at + 1
            elif ch == "{":
                prelude, end = text[start:at].strip(), min(ends.get(at, len(text)), hi)
                if prelude.startswith("@"):
                    word = re.match(r"@([\w-]*)", prelude).group(1).lower()
                    if word not in _AT_SKIP:
                        block(at + 1, end, where or "@" + word)
                else:
                    out.append(None)
                    slot = len(out) - 1
                    out[slot] = (prelude, block(at + 1, end, "nested"), where)
                at = start = end + 1
                continue
            elif ch == "}":
                start = at + 1
            at += 1
        own.append(text[start:hi])
        return ";".join(own)

    block(0, len(text), "")
    return out


_COMPOUND = re.compile(r"(\*|[A-Za-z_][\w-]*)?((?:[.#]-?[A-Za-z_][\w-]*)*)")


def _selectors(text: str):
    """A selector list → [(tag or None, classes, ids)] for each, or None when any one of them is more than a tag, a
    class and an id together (a descendant, a pseudo-class, an attribute): a browser drops a whole list for one
    selector it cannot read, and this does not match those."""
    out = []
    for one in text.split(","):
        hit = _COMPOUND.fullmatch(one.strip(_SPACES))
        if not hit or not one.strip(_SPACES):
            return None
        parts = re.findall(r"[.#][^.#]+", hit.group(2))
        out.append((None if hit.group(1) in (None, "*") else hit.group(1), frozenset(p[1:] for p in parts if p[0] == "."),
                    frozenset(p[1:] for p in parts if p[0] == "#")))
    return out


def _sheet(root, name: str, cost: "_Cost | None" = None) -> dict:
    """Every <style> in the file → {key: [rule]}, key '*', a tag, '.class' or '#id' (the one a rule is filed under),
    rule = (tag, classes, ids, specificity, [(property, value, important, order)]). A rule this cannot apply exactly
    — its selector, or an @media / @supports / nested rule a browser may or may not apply — is a MarkError when it
    can change the picture, never left out as if it were not there."""
    sheet: dict = {}
    order = 0
    for el in root.iter():
        if not (isinstance(el.tag, str) and el.tag in (_SVGNS + "style", "{" + _XHTML + "}style")) or not el.text:
            continue
        if cost is not None:
            cost.spend(len(el.text))
        media = (el.get("media") or "").strip(_SPACES).lower()
        whole = "" if media in ("", "all", "screen") and (el.get("type") or "text/css").strip(_SPACES).lower() == "text/css" else "<style media/type>"
        for sel, body, where in _rules(el.text):
            if where == "@":
                word = re.match(r"@([\w-]*)", sel).group(1).lower()
                if word in ("import", "namespace"):
                    raise MarkError(f"{name} has a stylesheet that pulls in or renames another (@{word}) — how it paints "
                                    f"the shapes cannot be told exactly")
                continue
            decls = _decls(body)
            live = [k + ": " + v for k, v, _ in decls if not _inert(k, v)]
            where, picks = where or whole, _selectors(sel)
            if live and (where or picks is None):
                why = (f"a CSS selector this does not read ({sel.strip()[:40]!r})" if not where else
                       f"rules a browser applies only on some screens or settings ({where})" if where != "nested" else
                       f"CSS rules nested inside others ({sel.strip()[:40]!r})")
                raise MarkError(f"{name} styles its shapes through {why} — {live[0][:40]!r} may or may not hold, so the "
                                f"logo cannot be told exactly")
            if not live or picks is None or where:
                continue
            rows = []
            for k, v, imp in decls:
                rows.append((k, v, imp, order))
                order += 1
            for tag, classes, ids in picks:
                spec = (len(ids), len(classes), 1 if tag else 0)
                key = "#" + min(ids) if ids else "." + min(classes) if classes else tag or "*"
                sheet.setdefault(key, []).append((tag, classes, ids, spec, rows))
    return sheet


def _style(el, css: dict, cost: "_Cost | None" = None) -> dict:
    """What one element says about its own paint, settled as a browser's cascade settles it: its presentation
    attributes beneath everything, then the stylesheet's rules that match it — !important first, then the more
    specific, then the one written later — with its style="" above any rule (and its !important above theirs).
    A declaration a browser drops as invalid is dropped here. → {property: value} for what this READS; a property
    that can change the picture and is not read is a MarkError (see _READ). css = _sheet()."""
    won: dict = {}

    def offer(k, v, rank):
        if (k not in won or rank > won[k][0]) and _valid(k, v):
            won[k] = (rank, v)
    for k, v in el.attrib.items():
        if k in _PRESENTATION:
            offer(k, v, (False, -1, (0, 0, 0), 0))
    if css:
        tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
        classes = set((el.get("class") or "").split())
        eid = el.get("id")
        seen = set()
        for key in ["*", tag] + ["." + c for c in classes] + (["#" + eid] if eid else []):
            for rule in css.get(key, ()):
                rtag, rcls, rids, spec, rows = rule
                if id(rule) in seen or (rtag and rtag != tag) or not rcls <= classes or any(i != eid for i in rids):
                    continue
                seen.add(id(rule))
                if cost is not None:
                    cost.spend(STEP_COST["rule"] * len(rows))
                for k, v, imp, order in rows:
                    offer(k, v, (imp, 0, spec, order))
    for n, (k, v, imp) in enumerate(_decls(el.get("style") or "")):
        offer(k, v, (imp, 1, (0, 0, 0), n))
    st = {}
    for k, (_, v) in won.items():
        low = v.strip(_SPACES).lower()
        if k not in _READ:
            if not _inert(k, v):
                raise MarkError(f"it styles a part with {k}: {v.strip()[:40]} — what that does to the picture is not "
                                f"worked out here")
        elif low in ("revert", "revert-layer") or any(f in low for f in ("var(", "calc(", "attr(", "env(")):
            raise MarkError(f"it styles a part with {k}: {v.strip()[:40]} — a value worked out by the browser, not read here")
        elif low == "inherit" and k not in _INHERITED and k not in ("display", "visibility"):
            raise MarkError(f"it says {k}: inherit, which takes the value of the part around it — not read")
        elif low in ("initial", "unset") and k not in _INHERITED:
            continue                                     # (as if not set: what is not handed down starts afresh)
        else:
            st[k] = v
    return st


def _merge(handed: dict, own: dict) -> dict:
    """What an element paints with: what is handed down to it, with what it says itself laid over — 'inherit' and
    'unset' keep what is handed down (as does color: currentColor), 'initial' is the property's own default."""
    st = dict(handed)
    for k, v in own.items():
        low = v.strip(_SPACES).lower()
        if low in ("inherit", "unset") or (k == "color" and low == "currentcolor"):
            continue
        if low == "initial":
            st.pop(k, None)
        else:
            st[k] = v
    return st


_LENGTH = re.compile(r"[ \t\n\r\f]*(" + _NUM.pattern + r")(px|in|cm|mm|pt|pc|%)?[ \t\n\r\f]*", re.I)   # ('96 px' is no length)
_PER_UNIT = {"": 1.0, "px": 1.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4, "pt": 96 / 72, "pc": 16.0}


def _length(raw, ref=None, default=0.0):
    """An SVG length in user units, exactly: 10 · 10px · 80mm (96 to the inch) · 50% of `ref`, the size of the frame
    the shape is in. Missing → `default`. Anything it cannot work out exactly (em, calc(), a word; a % with
    nothing to take it of) is a MarkError — never the bare number in front of the unit."""
    if raw is None or not str(raw).strip():
        return default
    m = _LENGTH.fullmatch(str(raw))
    v = float(m.group(1)) if m else math.inf
    if not math.isfinite(v):
        raise MarkError(f"it sizes or places a shape with a length this cannot read exactly ({str(raw).strip()[:24]!r})")
    unit = (m.group(2) or "").lower()
    if unit != "%":
        return v * _PER_UNIT[unit]
    if ref is None:
        raise MarkError("it sizes or places a shape in % of a frame whose size the file does not give "
                        "(no viewBox, and no width and height in units, to take the % of)")
    return v * ref / 100


def _viewbox(el):
    """An element's viewBox as (x, y, w, h); None when it has none, or one a browser cannot read and so ignores
    ('0 0 100', a word, a negative size): the drawing is then placed by its width and height alone, as there.
    A size of 0 is a MarkError: a browser draws nothing of it."""
    raw = el.get("viewBox")
    v = _numbers(raw) if raw is not None else None
    if v is None or len(v) != 4 or v[2] < 0 or v[3] < 0:
        return None
    if v[2] == 0 or v[3] == 0:
        raise MarkError(f"it has a viewBox with no size ({raw.strip()[:40]!r}) — a browser draws nothing of it")
    return tuple(v)


def _outermost(root):
    """The outermost <svg> → (matrix, viewport, artboard). `viewport` is the (width, height) a % directly inside it
    is taken of: its viewBox, else its own width and height when they are in units, else None (a % is then refused,
    not guessed). `matrix` is the identity — moving or evenly scaling the whole drawing changes nothing — unless the
    file itself STRETCHES its viewBox: preserveAspectRatio="none" with a width and height of another shape.
    `artboard` is the frame the file itself shows and crops to (see _cropped), or None when it gives none: the
    viewBox — or, when the file has a width and height of another shape, all of that box, margins included."""
    vb = _viewbox(root)
    try:
        w, h = _length(root.get("width"), None, None), _length(root.get("height"), None, None)
    except MarkError:                                    # 100%, 1em: the page it sits in decides its size
        w = h = None
    if (w is not None and w <= 0) or (h is not None and h <= 0):
        raise MarkError("it has a width or height of 0 or less — a browser draws nothing of it")
    sized = w is not None and h is not None
    if not vb:
        return _I, ((w, h) if sized else None), ((_I, w, h, _I, "artboard") if sized else None)
    if (root.get("preserveAspectRatio") or "").split()[:1] == ["none"]:
        if not sized:
            raise MarkError("it is stretched to whatever box the page gives it (preserveAspectRatio none, and no width "
                            "and height in units) — the shape of their logo is not in the file")
        tall = (h * vb[2]) / (w * vb[3]) if w * vb[3] > 0 else 0.0
        if not 1e-6 < tall < 1e6:
            raise MarkError("it stretches its drawing out of all proportion (its width, height and viewBox do not go together)")
        out = (1.0, 0.0, 0.0, tall, vb[0], vb[1] * tall)                # the viewBox's own units → the stretched drawing
        return (1.0, 0.0, 0.0, tall, 0.0, 0.0), (vb[2], vb[3]), (_inverse(out), vb[2], vb[3], out, "artboard")
    if sized:
        fit = _fit(root, None, w, h)[0]                  # the drawing's units → the width x height box it is shown in
        back = _inverse(fit)
        if back is None:
            raise MarkError("it squeezes its drawing to nothing (its width, height and viewBox do not go together)")
        return _I, (vb[2], vb[3]), (fit, w, h, back, "artboard")
    out = (1.0, 0.0, 0.0, 1.0, vb[0], vb[1])
    return _I, (vb[2], vb[3]), (_inverse(out), vb[2], vb[3], out, "artboard")


def _fit(el, vp, w=None, h=None):
    """What a nested <svg>, or a <symbol> a <use> draws, does to its content → (matrix, viewport, frame):
    `matrix` fits its viewBox into its width x height as preserveAspectRatio says; `viewport` is what a % inside
    it is taken of; `frame` is the (width, height) a browser crops it to, each None when the file does not say.
    `vp` is the viewport around it. w and h, when given, are the <use>'s own and win over the element's."""
    pw, ph = vp or (None, None)
    w = _length(el.get("width"), pw, None) if w is None else w
    h = _length(el.get("height"), ph, None) if h is None else h
    w, h = (pw if w is None else w), (ph if h is None else h)       # no size given = 100% of the frame around it
    sized = w is not None and h is not None
    vb = _viewbox(el)
    if vb is None:
        return _I, ((w, h) if sized else None), (w, h)
    if not sized:
        raise MarkError("it places a part by a viewBox inside a frame whose size the file does not give — it cannot "
                        "be placed exactly")
    par = (el.get("preserveAspectRatio") or "xMidYMid").split()
    par = par[1:] if par[:1] == ["defer"] else par
    align = re.fullmatch(r"x(Min|Mid|Max)Y(Min|Mid|Max)", par[0]) if par else None
    if not par or len(par) > 2 or (par[0] != "none" and not align) or par[1:] not in ([], ["meet"], ["slice"]):
        raise MarkError(f"it fits a part into its frame in a way this cannot read (preserveAspectRatio "
                        f"{el.get('preserveAspectRatio')!r})")
    sx, sy, tx, ty = (w / vb[2] if vb[2] else 0.0), (h / vb[3] if vb[3] else 0.0), 0.0, 0.0
    if align:
        sx = sy = max(sx, sy) if par[1:] == ["slice"] else min(sx, sy)
        share = {"Min": 0.0, "Mid": 0.5, "Max": 1.0}
        tx, ty = (w - vb[2] * sx) * share[align.group(1)], (h - vb[3] * sy) * share[align.group(2)]
    return (sx, 0.0, 0.0, sy, tx - vb[0] * sx, ty - vb[1] * sy), (vb[2], vb[3]), (w, h)


_CROPS = {"frame": "it has a nested <svg> or <symbol> whose frame crops part of a shape (overflow is hidden there)",
          "clip": "part of it is cropped by a clipping path (a clip-path cuts through a shape)",
          "mask": "part of it is hidden by a mask (the mask's box cuts through a shape)",
          "artboard": "a shape runs off its artboard (the viewBox), where the file itself crops it"}


def _cropped(loops, frames, cost: "_Cost | None" = None, slack: "list | None" = None):
    """What the rectangular frames around a shape leave of it — the file's own artboard, nested <svg> / <symbol>
    frames, clip-paths and masks that are one plain box: all of it; nothing, when it lies wholly outside one (a
    browser draws none of it); or, for a shape that is itself an upright box in the frame, the part of the box
    inside (cut square: that is exact, however little is cut). Any other shape a frame cuts THROUGH is not cut here:
    without `slack` that is a MarkError; with it the shape is kept whole and (how far it runs over the frame across,
    how far up or down, in the outermost units, which kind of frame) is added to `slack` — the caller refuses it
    unless that is less than a pixel of the mark (see _mark). frames = ((matrix into the frame's own units, w, h,
    matrix back out, which kind), …)."""
    box = None                          # the shape's own box, in the units the loops are in
    if cost is not None:
        cost.spend(STEP_COST["frame"] * len(frames))     # one pass per frame for every shape: 200 nested frames
    for back, w, h, out, kind in frames:                  # round 30,000 <use> copies was 7 s nobody had counted
        own = None
        if back[1] == 0 and back[2] == 0:                # an upright frame (most are): the shape's box says where it lies
            if box is None:
                if cost is not None:
                    cost.spend(sum(len(l) for l in loops))
                xs, ys = zip(*[p for l in loops for p in l])
                box = (min(xs), max(xs), min(ys), max(ys))
            xa, xb, ya, yb = (back[0] * box[0] + back[4], back[0] * box[1] + back[4], back[3] * box[2] + back[5], back[3] * box[3] + back[5])
            x0, x1, y0, y1 = min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb)
        else:
            if cost is not None:
                cost.spend(6 * sum(len(l) for l in loops))
            own = [[_apply(back, p) for p in l] for l in loops]         # the shape in the frame's own units
            xs, ys = zip(*[p for l in own for p in l])
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        if x0 >= w or x1 <= 0 or y0 >= h or y1 <= 0:
            return []
        eps = 1e-9 * max(w, h, x1 - x0, y1 - y0)                     # (what is over the edge by no more than rounding is not)
        if x0 < -eps or x1 > w + eps or y0 < -eps or y1 > h + eps:
            own = own or [[_apply(back, p) for p in l] for l in loops]
            cut = [p for i, p in enumerate(own[0]) if math.dist(p, own[0][i - 1]) > eps] if len(own) == 1 else []
            if len(cut) == 4 and all(min(abs(p[0] - q[0]), abs(p[1] - q[1])) <= eps for p, q in zip(cut, cut[1:] + cut[:1])):
                loops, box = [[_apply(out, (min(max(px, 0.0), w), min(max(py, 0.0), h))) for px, py in cut]], None
                continue
            if slack is None:
                raise MarkError(_CROPS[kind] + " — the cut cannot be made exactly; their designer can crop or flatten the file")
            ox, oy = max(0.0, -x0, x1 - w), max(0.0, -y0, y1 - h)       # how far over, in the frame's units → the outermost
            ax, ay = ox * math.hypot(out[0], out[1]), oy * math.hypot(out[2], out[3])
            if out[1] or out[2]:                                        # (a turned frame: either may run either way)
                ax = ay = max(ax, ay)
            slack.append((ax, ay, kind))
    return loops


def _arc(p0, rx, ry, phi, large, sweep, p1, out):
    """SVG endpoint arc → points (the endpoint included)."""
    x1, y1 = p0
    x2, y2 = p1
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9 or (abs(x1 - x2) < 1e-12 and abs(y1 - y2) < 1e-12):
        out.append(p1)
        return
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    xp, yp = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = xp * xp / (rx * rx) + yp * yp / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    co = math.sqrt(max(0.0, num / den)) if den > 1e-18 else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * yp / ry, -co * ry * xp / rx
    cx, cy = cp * cxp - sp * cyp + (x1 + x2) / 2, sp * cxp + cp * cyp + (y1 + y2) / 2
    a1 = math.atan2((yp - cyp) / ry, (xp - cxp) / rx)
    a2 = math.atan2((-yp - cyp) / ry, (-xp - cxp) / rx)
    da = a2 - a1
    if sweep and da < 0:
        da += 2 * math.pi
    elif not sweep and da > 0:
        da -= 2 * math.pi
    n = max(2, int(abs(da) / (math.pi / 18)) + 1)
    for i in range(1, n + 1):
        a = a1 + da * i / n
        out.append((cx + rx * math.cos(a) * cp - ry * math.sin(a) * sp, cy + rx * math.cos(a) * sp + ry * math.sin(a) * cp))


def path_loops(d: str, cost: "_Cost | None" = None) -> list[list[tuple]]:
    """An SVG path's subpaths as point loops (every subpath is closed, as a fill closes it). Path data that is not
    wholly valid is a MarkError — a browser stops drawing at the first error, and half a path is not their logo."""
    d = "" if (d or "").strip().lower() == "none" else (d or "")
    if cost is not None:
        cost.spend(6 * len(d))                 # reading it costs this much whether or not it draws a point
    # read as a browser reads it: spaces anywhere; one comma after a number and nowhere else (not after a command
    # letter, not after Z, not before the first command, never two) — a browser stops drawing at any other
    toks, at, last = [], 0, ""          # last: "" at the start, "c" after a command letter, "n" after a number, "," after its comma
    while at < len(d):
        if d[at] in _SPACES:
            at += 1
            continue
        if d[at] == ",":
            if last != "n":
                raise MarkError("its path data has a comma where a browser stops drawing (after a command letter, a "
                                "second one, or before the first command)")
            last, at = ",", at + 1
            continue
        hit = _CMD.match(d, at)
        if not hit:
            raise MarkError("its path data has a character that belongs to no command")
        toks.append((hit.group(1), hit.group(2)))
        last, at = ("c" if hit.group(1) else "n"), hit.end()
    if toks and toks[0][0] not in ("M", "m"):
        raise MarkError("its path data does not begin with a move (M)" if toks[0][0] else
                        "its path data has numbers where a command belongs")
    loops, cur = [], []
    pos = start = (0.0, 0.0)
    ctrl, last, cmd, i = None, "", "", 0

    def nums(k):
        nonlocal i
        vals = []
        while len(vals) < k:
            if i >= len(toks) or toks[i][1] is None:
                raise MarkError("its path data ends in the middle of a command")
            vals.append(float(toks[i][1]))
            i += 1
        if not all(abs(v) <= _FLOAT_MAX for v in vals):
            raise MarkError("its path data has a number too large to be a coordinate")
        return vals

    def flag():
        # an arc's two flags are one digit each and need nothing after them: "a8 8 0 100-16" is flags 1 0, then 0 -16
        # (what SVGO 1.x and Heroicons write). The tokens above read the number 100 — so take the one digit that is
        # the flag and hand the rest back as the next number.
        nonlocal i
        if i >= len(toks) or toks[i][1] is None:
            raise MarkError("its path data ends in the middle of a command")
        t = toks[i][1]
        if t[0] not in "01" or (len(t) > 1 and not _NUM.fullmatch(t[1:])):
            raise MarkError("its path data has an arc flag that is not 0 or 1")
        if len(t) == 1:
            i += 1
        else:
            toks[i] = (None, t[1:])
        return t[0] == "1"

    def flush():
        nonlocal cur
        if len(cur) >= 3:
            loops.append(cur)
        cur = []

    while i < len(toks):
        if toks[i][0]:
            cmd = toks[i][0]
            i += 1
            if cmd in "Zz":
                flush()
                pos, ctrl, last = start, None, "Z"
                continue
        elif not cmd or cmd in "Zz":
            raise MarkError("its path data has numbers where a command belongs")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = pos if rel else (0.0, 0.0)
        if c == "M":
            x, y = nums(2)
            flush()
            pos = start = (x + ox, y + oy)
            cur = [pos]
            cmd = "l" if rel else "L"          # further pairs are line-tos
            ctrl, last = None, "M"
            continue
        if not cur:
            cur = [pos]
        had = len(cur)
        if c == "L":
            x, y = nums(2)
            pos = (x + ox, y + oy)
            cur.append(pos)
        elif c == "H":
            (x,) = nums(1)
            pos = (x + ox, pos[1])
            cur.append(pos)
        elif c == "V":
            (y,) = nums(1)
            pos = (pos[0], y + oy)
            cur.append(pos)
        elif c in "CS":
            if c == "C":
                x1, y1, x2, y2, x, y = nums(6)
                p1 = (x1 + ox, y1 + oy)
            else:
                x2, y2, x, y = nums(4)
                p1 = (2 * pos[0] - ctrl[0], 2 * pos[1] - ctrl[1]) if ctrl and last in "CS" else pos
            p2, p3 = (x2 + ox, y2 + oy), (x + ox, y + oy)
            for k in range(1, 17):
                t = k / 16
                a, b, cc, dd = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                cur.append((a * pos[0] + b * p1[0] + cc * p2[0] + dd * p3[0], a * pos[1] + b * p1[1] + cc * p2[1] + dd * p3[1]))
            pos, ctrl = p3, p2
        elif c in "QT":
            if c == "Q":
                x1, y1, x, y = nums(4)
                p1 = (x1 + ox, y1 + oy)
            else:
                x, y = nums(2)
                p1 = (2 * pos[0] - ctrl[0], 2 * pos[1] - ctrl[1]) if ctrl and last in "QT" else pos
            p2 = (x + ox, y + oy)
            for k in range(1, 13):
                t = k / 12
                cur.append(((1 - t) ** 2 * pos[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                            (1 - t) ** 2 * pos[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
            pos, ctrl = p2, p1
        elif c == "A":
            rx, ry, rot = nums(3)
            large, sweep = flag(), flag()
            x, y = nums(2)
            p1 = (x + ox, y + oy)
            try:
                _arc(pos, rx, ry, math.radians(rot), large, sweep, p1, cur)
            except (ArithmeticError, ValueError):         # radii no float can square: not an arc anyone drew
                raise MarkError("its path data has an arc too large to work out") from None
            pos = p1
        else:
            raise MarkError(f"its path data has a command this cannot read ({cmd})")
        if c not in "CSQT":
            ctrl = None
        last = c
        if cost is not None:
            cost.points(len(cur) - had)
    flush()
    return loops


def _element_loops(el, tag, vp=None, cost: "_Cost | None" = None) -> list[list[tuple]]:
    """One basic shape as point loops in its own user units. `vp` is the (width, height) a % in it is taken of."""
    if tag == "path":
        return path_loops(el.get("d") or "", cost)
    vw, vh = vp or (None, None)
    ref = {"x": vw, "width": vw, "cx": vw, "rx": vw, "y": vh, "height": vh, "cy": vh, "ry": vh,
           "r": math.sqrt((vw * vw + vh * vh) / 2) if vp else None}
    f = lambda k, default=0.0: _length(el.get(k), ref[k], default)  # noqa: E731
    # rx / ry left out: the other one's; as an attribute 'auto' is no length to a browser, and it draws a square corner
    corner = lambda k: 0.0 if (el.get(k) or "").strip().lower() == "auto" else f(k, -1.0)  # noqa: E731
    loops: list[list[tuple]] = []
    if tag == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        if w <= 0 or h <= 0:
            return []
        rx, ry = corner("rx"), corner("ry")
        rx, ry = (ry if rx < 0 else rx), (rx if ry < 0 else ry)
        rx, ry = max(0.0, min(rx, w / 2)), max(0.0, min(ry, h / 2))
        if rx <= 0 or ry <= 0:
            loops = [[(x, y), (x + w, y), (x + w, y + h), (x, y + h)]]
        else:
            pts = []
            for cx, cy, a0 in ((x + w - rx, y + ry, -90), (x + w - rx, y + h - ry, 0), (x + rx, y + h - ry, 90), (x + rx, y + ry, 180)):
                for k in range(7):
                    a = math.radians(a0 + 15 * k)
                    pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
            loops = [pts]
    elif tag in ("circle", "ellipse"):
        cx, cy = f("cx"), f("cy")
        rx, ry = (f("r"), f("r")) if tag == "circle" else (f("rx"), f("ry"))
        if rx <= 0 or ry <= 0:
            return []
        loops = [[(cx + rx * math.cos(2 * math.pi * k / 64), cy + ry * math.sin(2 * math.pi * k / 64)) for k in range(64)]]
    elif tag in ("polygon", "polyline"):
        v = _numbers(el.get("points") or "")
        if v is None or len(v) % 2:
            raise MarkError("it has a polygon whose points are not all numbers in pairs (a browser stops drawing it there)")
        pts = list(zip(v[0::2], v[1::2]))
        loops = [pts] if len(pts) >= 3 else []
    if cost is not None:
        cost.points(sum(len(l) for l in loops))
    return loops


def _text(data: bytes, name: str) -> str:
    """The file as text, decoded HERE as a browser decodes an SVG image — UTF-16 when it starts with that byte-order
    mark, else UTF-8, whatever its XML declaration says — and handed to the parser as text. So the rule against
    entity declarations reads the very characters the parser will. What a browser shows nothing of (UTF-32,
    UTF-16 with no byte-order mark, Latin-1 with an accent in it) is refused, never read some other way."""
    if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        raise NotSVG(f"{name} is saved as UTF-32 — a browser shows nothing of it; saved again as UTF-8 it is read")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    elif data[:2] in (b"<\x00", b"\x00<"):
        raise NotSVG(f"{name} is saved as UTF-16 with no byte-order mark — a browser shows nothing of it; saved again "
                     f"as UTF-8 it is read")
    else:
        enc = "utf-8-sig"
    try:
        return data.decode(enc).lstrip("\ufeff")
    except UnicodeError:
        raise NotSVG(f"{name} is not the {'UTF-16' if enc == 'utf-16' else 'UTF-8'} text a browser reads it as (whatever its first line says: "
                     f"Latin-1 or Windows text with an accent in it, or junk) — a browser shows nothing of it") from None


def _switched(el):
    """The one child of a <switch> a browser draws: the first that asks for nothing a browser lacks."""
    for ch in el:
        if _tag(ch) and _shown(ch):
            return [ch]
    return []


def _shown(el) -> bool:
    """SVG's conditional attributes: a part that needs an extension no browser has is not drawn (Illustrator hides
    its private data that way); one that depends on the reader's language cannot be decided here at all."""
    if el.get("systemLanguage") is not None:
        raise MarkError("it draws different things for readers in different languages (systemLanguage) — which one is "
                        "their logo cannot be decided here")
    need = el.get("requiredExtensions")
    return need is None or need.strip() == _XHTML


_SHAPES = ("path", "rect", "circle", "ellipse", "polygon", "polyline")


def _url(raw):
    """url(#id) and what follows it → (id, the rest), or None when it is no such reference. Read by hand, one pass:
    a pattern that can backtrack takes minutes over a url( followed by half a megabyte of spaces."""
    s = str(raw).strip(_SPACES)
    if s[:4].lower() != "url(":
        return None
    end = s.find(")", 4)
    if end < 0:
        return None
    inner = s[4:end].strip(_SPACES)
    if inner[:1] in ("'", '"'):
        if len(inner) < 2 or inner[-1] != inner[0]:
            return None
        inner = inner[1:-1].strip(_SPACES)
    ref = inner[1:]
    if inner[:1] != "#" or not ref or any(c in ref for c in "'\"()" + _SPACES):
        return None
    return ref, s[end + 1:]


def _unset(v) -> bool:
    return str(v if v is not None else "none").strip().lower() in ("none", "")


def _box4(loops):
    """One outline of four corners that is a parallelogram — a plain box, however it has been turned or sheared →
    the matrix that lays the unit square on it. None for anything else."""
    if len(loops) != 1:
        return None
    xs, ys = zip(*loops[0])
    eps = 1e-9 * (max(xs) - min(xs) + max(ys) - min(ys))
    q = [p for i, p in enumerate(loops[0]) if math.dist(p, loops[0][i - 1]) > eps]
    if len(q) != 4 or math.dist((q[0][0] + q[2][0], q[0][1] + q[2][1]), (q[1][0] + q[3][0], q[1][1] + q[3][1])) > eps:
        return None
    return (q[1][0] - q[0][0], q[1][1] - q[0][1], q[3][0] - q[0][0], q[3][1] - q[0][1], q[0][0], q[0][1])


def _elements(root, name: str, cost: _Cost):
    """The parse layer: every filled shape the file draws, as point loops in the outermost <svg>'s own units and in
    paint order — transforms, <use>, nested <svg> / <symbol> frames, units and percentages all worked out, exactly
    as a browser places them, or MarkError. → (elements, strokes): strokes = how many shapes are drawn with a
    painted stroke (never left out without a word: the caller refuses), elements = [{
      "loops"    its outlines, already cut to the artboard and to every frame, clip and mask that is a plain box
      "fill"     '#rrggbb', or for a gradient 'url(#its-id)': no one colour, but a paint of its own (two gradients
                 are two paints, and one on the other stands on it as one colour on another does)
      "tone"     the colour it is drawn in where the mark keeps each shape's own colour: its fill, or a gradient's
                 mean colour (never the brand colour: that is not theirs)
      "evenodd"  its fill-rule
      "clips"    the clip-paths round it that are NOT a plain box, each {"parts": [(loops, evenodd)]} in the same units
      "fat"      how far a stroke in its own colour reaches past its outline, in the same units (0 without one)}].
    What the shapes MEAN (plate, cut-outs, relief) is the caller's."""
    css = _sheet(root, name, cost)
    ids: dict[str, ET.Element] = {}
    parents: dict = {}
    for el in root.iter():
        if el.get("id"):
            ids.setdefault(el.get("id"), el)             # the first of a duplicated id is the one a browser uses
        for ch in el:
            parents[ch] = el
        if isinstance(el.tag, str) and el.tag[len(_SVGNS):].lower() in _ANIMATED and el.tag.startswith(_SVGNS):
            raise MarkError(f"{name} is animated (<{el.tag[len(_SVGNS):]}>) — a browser plays it, so which moment of it is "
                            f"their logo cannot be told; their designer's still file, or the seal")
    elements: list[dict] = []        # in paint order
    strokes = 0
    lettered: dict[int, tuple] = {}  # <text> elements already looked through for words (a <use> may draw one again)
    servers: dict[str, "tuple | None"] = {}   # paint servers already looked at: what a fill that points there paints
    kids: dict = {}                  # a gradient's <stop>s, and a mask's children, looked through once each
    shaped: dict = {}                # a shape's outlines in its own units, by (element, viewport): read once each
    painted: dict = {}               # fills and strokes already read, as written → what paint() made of them
    clipped: dict = {}               # clip-paths already worked out: (which, where) → a frame or {"parts": …}
    hues: dict = {}                  # the color property of an element where it stands in the file (see tree_color)
    tones: dict = {}                 # a gradient's paint → its mean colour

    def tree_color(el) -> str:
        """The color an element has where it stands in the file (what currentColor is on a gradient's stop or in a
        mask, whose colours come from where they are written, not from what they paint): its own, else its parents'."""
        path, at = [], el
        while at is not None and id(at) not in hues:
            path.append(at)
            at = parents.get(at)
        value = hues[id(at)] if at is not None else "#000000"
        for e in reversed(path):
            said = _style(e, css, cost).get("color", "").strip(_SPACES)
            if said and said.lower() not in ("inherit", "unset", "currentcolor"):
                value = "#000000" if said.lower() == "initial" else said
            hues[id(e)] = value
        return hues[id(el)]

    def ink(raw, colour: str):
        """paint() of a fill or stroke with currentColor in it read as the color given (the one the part has)."""
        raw = str(raw)
        if "currentcolor" in raw.lower():
            raw = re.sub("currentcolor", lambda _: colour.strip(_SPACES), raw, flags=re.I)
        return paint(raw)

    def worded(el, hidden=False) -> bool:
        """Does this <text> show words? (When it is hidden: only if something inside it may say it is visible again.)"""
        stack = [(el, False)]           # each element looked at once, from the inside out, however deep and however
        while stack:                    # often a <use> draws one of them again
            e, inner_done = stack.pop()
            if id(e) in lettered:
                continue
            if not inner_done:
                stack.append((e, True))
                stack.extend((ch, False) for ch in e if id(ch) not in lettered)
                continue
            cost.spend(4 + 4 * len(e))
            lettered[id(e)] = (bool((e.text or "").strip()) or any(lettered[id(ch)][0] or (ch.tail or "").strip() for ch in e),
                               any(ch.get("visibility") or ch.get("style") or ch.get("class") or lettered[id(ch)][1] for ch in e))
        return lettered[id(el)][0] and (not hidden or lettered[id(el)][1])

    def moved(own) -> bool:
        return bool(_MOVING & own.keys()) and any(not _unset(own.get(k)) for k in _MOVING)

    def server(ref: str):
        """What fill="url(#ref)" paints → None when ref is no paint server at all (a browser then uses the colour
        named after it, or nothing); else (how opaque its least and its most opaque stops are, its mean colour) —
        a gradient is a solid shape of no one colour. A pattern is a MarkError: a picture or a texture laid into a
        box is not a shape; so is a stop in a colour this cannot name."""
        if ref in servers:
            return servers[ref]
        el, stops, hops, found = ids.get(ref), None, 0, None
        while el is not None and hops < 8:               # a paint server may take what it lacks from another (href)
            cost.visit(el)
            tag = _tag(el) if el.tag.startswith(_SVGNS) else ""
            if tag == "pattern" and not hops:            # (a gradient takes nothing from a pattern it points at)
                raise MarkError(f"{name} paints a shape with a pattern (a picture or a texture laid into a box, as Figma "
                                f"and XD export a pasted image) — that is not a vector logo")
            if tag not in ("lineargradient", "radialgradient"):
                break
            if id(el) not in kids:                       # (its children are looked through once, however many point at it)
                cost.spend(2 * len(el))
                kids[id(el)] = [ch for ch in el if isinstance(ch.tag, str) and ch.tag == _SVGNS + "stop"]
            mine = kids[id(el)]
            if stops is None and mine:
                stops = [(_style(ch, css, cost), ch) for ch in mine]
            found, hops = 1.0, hops + 1
            nxt = (el.get("href") or el.get(_XLINK) or "").strip()
            el = ids.get(nxt[1:]) if nxt.startswith("#") else None
        if found is not None:
            got, at = [], 0.0
            for s, stop in stops or ():
                raw = str(s.get("stop-color", "#000000")).strip(_SPACES)
                raw = tree_color(stop) if raw.lower() == "currentcolor" else raw
                lit = 0.0 if raw.lower() == "transparent" else _alpha(raw)
                if lit > 0 and color(raw) is None:
                    raise MarkError(f"{name} has a gradient with a stop in a colour written in a form this does not read "
                                    f"({raw[:40]!r}) — its colour cannot be told exactly")
                try:
                    off = (stop.get("offset") or "0").strip(_SPACES)
                    off = float(off[:-1]) / 100 if off.endswith("%") else float(off)
                except ValueError:
                    off = 0.0
                at = max(at, min(1.0, off)) if off == off else at   # (stops never step back: a browser moves them up)
                got.append((at, color(raw) if lit > 0 else None, _opacity(s.get("stop-opacity")) * lit))
            opaque = [a for _, _, a in got]
            seen = [(o, c) for o, c, a in got if c]
            mean = None
            if seen:                                     # its colour where each shape keeps its own: the stops' mean,
                acc, total = [0.0, 0.0, 0.0], 0.0        # each stretch of the gradient weighed by its length
                pieces = ([(seen[0][0], seen[0][1], seen[0][1])] + [(b[0] - a[0], a[1], b[1]) for a, b in zip(seen, seen[1:])]
                          + [(1 - seen[-1][0], seen[-1][1], seen[-1][1])])
                for w, a, b in pieces:
                    for i, k in enumerate((1, 3, 5)):
                        acc[i] += w * (int(a[k:k + 2], 16) + int(b[k:k + 2], 16)) / 2
                    total += w
                mean = "#" + "".join(f"{round(v / total):02x}" for v in acc) if total > 0 else seen[0][1]
            found = (min(opaque), max(opaque), mean) if opaque else (0.0, 0.0, None)    # (no stops: it paints nothing)
        servers[ref] = found
        return found

    def paint(raw):
        """A fill or stroke as written (currentColor already read: see ink) → (paint, how opaque at least, how opaque
        at most): paint '#rrggbb', or 'url(#id)' for a gradient — the two differ for a gradient that fades. None
        when it paints nothing at all; a MarkError for a colour this cannot name (oklch(), color-mix(), a system
        colour, a word): its colour and how see-through it is would be guesses."""
        if raw in painted:
            return painted[raw]
        asked, raw = raw, str(raw).strip(_SPACES)
        hit = _url(raw)
        if hit:
            span = server(hit[0])
            if span is not None:
                key = "url(#" + hit[0] + ")"
                tones[key] = span[2]
                painted[asked] = (key, span[0], span[1]) if span[1] > 0 else None
                return painted[asked]
            raw = hit[1].strip(_SPACES) or "none"        # no such paint server: the colour named after it, or nothing
        opaque = 0.0 if raw.lower() in ("none", "transparent") else _alpha(raw)
        if opaque > 0 and color(raw) is None:
            raise MarkError(f"{name} paints a part in a colour written in a form this does not read ({raw[:40]!r}) — "
                            f"its colour, and how see-through it is, cannot be told exactly")
        painted[asked] = (color(raw), opaque, opaque) if opaque > 0 else None
        return painted[asked]

    def clip_parts(cp, m, vp):
        """A <clipPath> referenced where `m` leads to the outermost units → [(loops, evenodd)], one for each shape
        in it: what shows is what lies inside any of them. None for one measured in the box of what it clips
        (objectBoundingBox) that holds all of that box: it clips nothing. Any other such clip is a MarkError."""
        cost.visit(cp)
        own = _style(cp, css, cost)
        bad = f"{name} crops a part with a clipping path this cannot work out exactly"
        units = (cp.get("clipPathUnits") or "userSpaceOnUse").strip()
        if units not in ("userSpaceOnUse", "objectBoundingBox"):
            raise MarkError(bad + f" (clipPathUnits {units[:24]!r})")
        if not _unset(own.get("clip-path")) or not _unset(own.get("mask")) or moved(own):
            raise MarkError(bad + " (the clipping path is itself clipped or moved by a style)")
        if units == "objectBoundingBox":                 # in fractions of the box of what it clips
            parts = clip_parts_in(cp, own, _transform(cp.get("transform")), None, bad)
            loop = parts[0][0][0] if len(parts) == 1 and len(parts[0][0]) == 1 else []
            xs, ys = [p[0] for p in loop], [p[1] for p in loop]
            square = len(loop) == 4 and all(min(abs(p[0] - q[0]), abs(p[1] - q[1])) <= 1e-12 for p, q in zip(loop, loop[1:] + loop[:1]))
            if square and min(xs) <= 0 and min(ys) <= 0 and max(xs) >= 1 and max(ys) >= 1:
                return None
            raise MarkError(bad + " (it is measured in the box of whatever it clips)")
        return clip_parts_in(cp, own, _mul(m, _transform(cp.get("transform"))), vp, bad)

    def clip_parts_in(cp, own, m, vp, bad):
        """clip_parts once its units are settled: m leads from the clip's own units to where it is measured."""
        parts = []
        for ch in cp:
            cost.visit(ch)
            tag = _tag(ch) if ch.tag.startswith(_SVGNS) else ""      # (what is not SVG a browser leaves out)
            if not tag or tag in ("title", "desc", "metadata") or not _shown(ch):
                continue
            st = _merge(own, _style(ch, css, cost))
            cm = _mul(m, _transform(ch.get("transform")))
            if tag == "use":
                ref = (ch.get("href") or ch.get(_XLINK) or "").strip()
                target = ids.get(ref[1:]) if ref.startswith("#") else None
                if target is None:
                    continue
                cost.visit(target)
                cm = _mul(_mul(cm, (1, 0, 0, 1, _length(ch.get("x"), vp and vp[0]), _length(ch.get("y"), vp and vp[1]))),
                          _transform(target.get("transform")))
                st = _merge(st, _style(target, css, cost))
                ch, tag = target, (_tag(target) if target.tag.startswith(_SVGNS) else "")
            if st.get("display", "").strip() == "none" or st.get("visibility", "").strip() in ("hidden", "collapse"):
                continue
            if tag in ("text", "tspan", "textpath"):
                if worded(ch):
                    raise MarkError(bad + " (it clips to live text)")
                continue
            if tag == "line":
                continue
            if tag not in _SHAPES or not _unset(st.get("clip-path")) or not _unset(st.get("mask")) or moved(st):
                raise MarkError(bad)
            loops = [[_apply(cm, p) for p in l] for l in _element_loops(ch, tag, vp, cost)]
            loops = [l for l in loops if len(l) >= 3]
            if not all(abs(v) < 1e9 for l in loops for p in l for v in p):
                raise MarkError(bad)
            if loops:
                parts.append((loops, str(st.get("clip-rule", "nonzero")).strip().lower() == "evenodd"))
        return parts

    def mask_frames(mk, m, vp):
        """A <mask> that is one plain opaque box — Figma's wrapper round a frame — as the frames it crops to. Any
        other mask is a MarkError: what it lets through, and how much of it, is not worked out here."""
        cost.visit(mk)
        own = _style(mk, css, cost)
        bad = MarkError(f"{name} hides part of the drawing with a mask — what a mask lets through cannot be worked out "
                        f"exactly here (only one that is a plain opaque box is read); their designer can flatten it")
        if id(mk) not in kids:                           # (its children are looked through once, however often it is used)
            cost.spend(2 * len(mk))
            kids[id(mk)] = [ch for ch in mk if _tag(ch) and _tag(ch) not in ("title", "desc", "metadata") and ch.tag.startswith(_SVGNS)]
        inner = kids[id(mk)]
        if len(inner) != 1 or _tag(inner[0]) not in _SHAPES or (mk.get("maskContentUnits") or "userSpaceOnUse").strip() != "userSpaceOnUse":
            raise bad
        kid = inner[0]
        cost.visit(kid)
        mine = _style(kid, css, cost)
        st = _merge(own, mine)
        lit = ink(st.get("fill", "#000000"), tree_color(kid))
        hidden = st.get("display", "").strip() == "none" or st.get("visibility", "").strip() in ("hidden", "collapse")
        if (lit is None or hidden or moved(own) or moved(mine) or not all(_unset(mine.get(k)) for k in ("clip-path", "mask"))
                or ink(st.get("stroke", "none"), tree_color(kid)) is not None):
            raise bad
        opaque = _opacity(own.get("opacity")) * _opacity(mine.get("opacity")) * _opacity(st.get("fill-opacity")) * lit[1]   # (its least)
        by_alpha = str(own.get("mask-type", "luminance")).strip().lower() == "alpha"
        if opaque < 0.98 or not (by_alpha or (lit[0].startswith("#") and _lum(lit[0]) >= 0.999)):
            raise bad                                    # a grey box in a luminance mask dims everything under it
        box = _box4([[_apply(_mul(m, _transform(kid.get("transform"))), p) for p in l]
                     for l in _element_loops(kid, _tag(kid), vp, cost)])
        back = _inverse(box) if box else None
        if back is None:
            raise bad
        frames = ((back, 1.0, 1.0, box, "mask"),)
        if (mk.get("maskUnits") or "objectBoundingBox").strip() == "userSpaceOnUse":
            pw, ph = vp or (None, None)
            x, y = _length(mk.get("x") or "-10%", pw), _length(mk.get("y") or "-10%", ph)
            w, h = _length(mk.get("width") or "120%", pw), _length(mk.get("height") or "120%", ph)
            area_ = _mul(m, (w, 0.0, 0.0, h, x, y))
            if w <= 0 or h <= 0 or _inverse(area_) is None:
                raise bad
            frames += ((_inverse(area_), 1.0, 1.0, area_, "mask"),)
        else:                                            # in fractions of the box of what it masks: it must hold all of it
            def frac(key, default):
                raw = (mk.get(key) or "").strip()
                try:
                    return (float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)) if raw else default
                except ValueError:
                    raise bad from None
            x, y, w, h = frac("x", -0.1), frac("y", -0.1), frac("width", 1.2), frac("height", 1.2)
            if not (x <= 0 and y <= 0 and x + w >= 1 and y + h >= 1):
                raise bad
        return frames

    def crop(own, m, vp, frames, clips):
        """What an element's own clip-path and mask add to the frames and clips round everything inside it (neither
        is handed down as a style: each crops in the units of the element that names it)."""
        for key in ("clip-path", "-webkit-clip-path"):
            if _unset(own.get(key)):
                continue
            hit = _url(own[key])
            hit = hit if hit and not hit[1].strip(_SPACES) else None
            cp = ids.get(hit[0]) if hit else None
            if hit and (cp is None or (cp.tag.startswith(_SVGNS) and _tag(cp) != "clippath")):
                continue                                 # it points at no clipping path: a browser clips nothing
            if cp is None or _tag(cp) != "clippath":
                raise MarkError(f"{name} crops a part with a clipping path this cannot read ({str(own[key]).strip()[:40]!r})")
            if (id(cp), m, vp) not in clipped:           # (the same clip-path in the same place is worked out once)
                parts = clip_parts(cp, m, vp)
                box = _box4(parts[0][0]) if parts and len(parts) == 1 else None
                back = _inverse(box) if box else None    # one plain box: a frame, cut exactly where it can be (_cropped)
                clipped[(id(cp), m, vp)] = (None if parts is None else (back, 1.0, 1.0, box, "clip") if back is not None
                                            else {"parts": parts})
            got = clipped[(id(cp), m, vp)]
            if got is None:                              # (it holds the whole of what it clips: it clips nothing)
                continue
            if isinstance(got, tuple):
                frames = frames + (got,)
            elif not any(c is got for c in clips):       # (clipped twice to the same shape is clipped once)
                clips = clips + (got,)
        for key in ("mask", "mask-image", "-webkit-mask", "-webkit-mask-image"):
            if _unset(own.get(key)):
                continue
            hit = _url(own[key])
            hit = hit if hit and not hit[1].strip(_SPACES) else None
            mk = ids.get(hit[0]) if hit else None
            if hit and (mk is None or (mk.tag.startswith(_SVGNS) and _tag(mk) != "mask")):
                continue                                 # it points at no mask: a browser hides nothing
            if mk is None or _tag(mk) != "mask":
                raise MarkError(f"{name} hides part of the drawing with a mask this cannot read ({str(own[key]).strip()[:40]!r})")
            if ("mask", id(mk), m, vp) not in clipped:   # (the same mask in the same place is worked out once)
                clipped[("mask", id(mk), m, vp)] = mask_frames(mk, m, vp)
            frames = frames + clipped[("mask", id(mk), m, vp)]
        return frames, clips

    def enter(el, own, m, vp, frames, w=None, h=None):
        """Into a nested <svg>, or a <symbol> a <use> draws at w x h → (matrix, viewport, frames) for what is inside
        it, or None when it shows nothing (no width or height)."""
        if _tag(el) == "svg":
            m = _mul(m, (1, 0, 0, 1, _length(el.get("x"), vp and vp[0]), _length(el.get("y"), vp and vp[1])))
        elif any((el.get(k) or "").strip() for k in ("x", "y")) or (w is None and el.get("width")) or (h is None and el.get("height")):
            raise MarkError(f"{name} has a <symbol> with a position or size of its own — browsers do not agree on "
                            f"where that draws it")
        fit, inner, (fw, fh) = _fit(el, vp, w, h)
        if fw is not None and fh is not None:
            back = _inverse(m)
            if fw <= 0 or fh <= 0 or back is None:
                return None
            if str(own.get("overflow", "hidden")).strip().lower() not in ("visible", "auto"):
                frames = frames + ((back, fw, fh, m, "frame"),)      # a browser crops what is inside to this frame
        return _mul(m, fit), inner, frames

    def walk(el, m, inherited, vp, frames=(), chain=(), depth=0, used=None, alpha=1.0, clips=()):
        """Draw `el` and what is in it. m = the matrix to the outermost <svg>'s units · inherited = the style
        handed down · vp = (w, h) a % here is taken of, or None · frames = the plain boxes that crop it (the
        artboard, nested frames, box-shaped clips and masks) · chain = the <use> references being followed (a repeat
        is a loop) · used = the (width, height) of the <use> that draws `el`, each None when it gives none (a
        <symbol> is drawn only that way) · alpha = how opaque everything round it leaves it · clips = the clip-paths
        round it that are not a plain box."""
        nonlocal strokes
        cost.visit(el, inherited)
        if depth > MAX_DEPTH:
            raise MarkError(f"{name} nests its groups more than {MAX_DEPTH} deep — not a logo file")
        tag = _tag(el) if el.tag.startswith(_SVGNS) else ""       # (what is not SVG a browser leaves out, and all in it)
        drawn = tag not in _SKIP or (tag == "symbol" and used) or tag == "foreignobject"
        if not tag or not drawn or not _shown(el):
            return
        own = _style(el, css, cost)                      # what this element says itself: opacity, overflow, clip-path and
        st = _merge(inherited, own)                      # mask are its own and are not handed down as a style
        if st.get("display", "").strip() == "none":
            return
        hidden = st.get("visibility", "").strip() in ("hidden", "collapse")     # (handed down, and a child may undo it)
        if "opacity" in own:                             # an opacity multiplies what is inside it: a child cannot undo it
            alpha *= _opacity(own["opacity"])
            if alpha <= 0.02:
                return
        if moved(own):
            raise MarkError(f"{name} places a shape with a CSS transform (in a style) — only the transform attribute "
                            f"is read exactly")
        if el.get("transform") and (own.get("transform-origin") or str(own.get("transform-box", "view-box")).strip().lower() != "view-box"):
            raise MarkError(f"{name} turns a shape about a transform-origin (or a transform-box) — not read exactly")
        if tag != "symbol":                              # (a <symbol> has no transform of its own in any browser)
            m = _mul(m, _transform(el.get("transform")))
        if tag == "use":                                 # its x and y move it as its transform does — and so its clip-path
            m = _mul(m, (1, 0, 0, 1, _length(el.get("x"), vp and vp[0]), _length(el.get("y"), vp and vp[1])))   # and mask
        if el is root and any(not _unset(own.get(k)) for k in _CROPPING):
            raise MarkError(f"{name} clips or masks the whole drawing on its outermost <svg> — a browser does that in "
                            f"the pixels of the size the file is shown at, so what shows depends on that size")
        if _CROPPING & own.keys():
            frames, clips = crop(own, m, vp, frames, clips)
        if tag in ("text", "tspan", "textpath"):
            if worded(el, hidden):
                raise MarkError(f"{name} has live text — a logo's lettering has to be outlines (paths) to be extruded "
                                f"exactly; their designer's file, or the seal")
            return
        if tag == "image":
            if hidden:
                return
            raise MarkError(f"{name} has a picture embedded in it — that is a photo in an SVG wrapper, not a vector logo")
        if tag == "foreignobject":                       # (with no width or height a browser shows nothing of it)
            sized = _length(el.get("width"), vp and vp[0]) > 0 and _length(el.get("height"), vp and vp[1]) > 0
            if sized and not hidden and (len(el) or (el.text or "").strip()):
                raise MarkError(f"{name} shows web-page content inside the drawing (a foreignObject) — that cannot be "
                                f"extruded; their designer's file with everything as outlines, or the seal")
            return
        if tag == "use":
            ref = (el.get("href") or el.get(_XLINK) or "").strip()
            target = ids.get(ref[1:]) if ref.startswith("#") else None
            if target is None:
                return                                   # another file's shape, or none: a browser draws nothing here
            if ref in chain:
                raise MarkError(f"{name} has a shape that refers back to itself (<use> of {ref}) — not read")
            size = (None, None)                         # its width and height matter to a frame only
            if _tag(target) in ("symbol", "svg"):
                size = (_length(el.get("width"), vp and vp[0], None), _length(el.get("height"), vp and vp[1], None))
            walk(target, m, st, vp, frames, chain + (ref,), depth + 1, size, alpha, clips)
            return
        if tag in ("g", "svg", "a", "switch", "symbol"):
            if tag == "symbol" or (tag == "svg" and el is not root):     # a frame of its own, sized by the <use> if it says
                inner = enter(el, own, m, vp, frames, *(used or (None, None)))
                if inner is None:
                    return
                m, vp, frames = inner
            for ch in (_switched(el) if tag == "switch" else el):
                walk(ch, m, st, vp, frames, chain, depth + 1, None, alpha, clips)
            return
        if hidden or (tag != "line" and tag not in _SHAPES):
            return
        if any(not c["parts"] for c in clips):
            return                                       # a clip-path with nothing in it shows nothing of what it clips
        # what it is painted with: a fill, and a stroke — which is never dropped without a word (the caller refuses)
        hue = st.get("color", "#000000")                 # what currentColor is here (handed down like any colour)
        fill = ink(st.get("fill", "#000000"), hue) if tag != "line" else None
        shown = alpha * _opacity(st.get("fill-opacity")) if fill else 0.0
        faint, solid = (shown * fill[1], shown * fill[2]) if fill else (0.0, 0.0)      # at its most see-through, at its least
        line, wide = ink(st.get("stroke", "none"), hue), 0.0
        if line and alpha * _opacity(st.get("stroke-opacity")) * line[2] > 0.02:
            wide = _length(st.get("stroke-width"), vp and math.hypot(vp[0], vp[1]) / math.sqrt(2), 1.0)
        if tag == "line":
            vw, vh = vp or (None, None)
            loops = [[_apply(m, (_length(el.get("x1"), vw), _length(el.get("y1"), vh))),
                      _apply(m, (_length(el.get("x2"), vw), _length(el.get("y2"), vh)))]] if wide > 0 else []
        else:
            # (read once, however often a <use> draws it; its points are still counted each time)
            if (id(el), vp) not in shaped:
                shaped[(id(el), vp)] = _element_loops(el, tag, vp, cost)
            else:
                cost.points(sum(len(l) for l in shaped[(id(el), vp)]))
            loops = [[_apply(m, p) for p in l] for l in shaped[(id(el), vp)]]
            loops = [l for l in loops if len(l) >= 3]
        if not all(abs(v) < 1e9 for l in loops for p in l for v in p):       # an infinity or a NaN fails this too
            raise MarkError(f"{name} has a shape so far off or so large that it cannot be worked out exactly")
        cost.spend(sum(len(l) for l in loops))
        bare = [l for l in loops if _spread(l) > 1e-9 * _span(l) ** 2]        # an outline of no area paints nothing
        if solid <= 0.02 or not bare:                    # no fill to extrude: all there is of it is its stroke, if any
            if wide > 0:
                try:
                    strokes += bool(not loops or not frames or _cropped(loops, frames, cost))
                except MarkError:                        # (cut by a frame: still there, and still a stroke)
                    strokes += 1
            return
        if wide > 0 and len(bare) < len(loops):
            strokes += 1                                 # (its stroke still draws the outline that has no area: a line)
        over: list = []
        loops = _cropped(bare, frames, cost, over) if frames else bare
        if not loops:
            return
        if faint < 0.98:
            how = f"{faint:.0%}" if solid - faint < 0.005 else f"{faint:.0%} to {solid:.0%}"
            raise MarkError(f"{name} has a part that is partly see-through ({how} opaque — a shadow, a tint or a "
                            f"highlight): it cannot be extruded as a solid without changing how their logo looks; their "
                            f"designer can flatten the transparency")
        part = {"loops": loops, "fill": fill[0], "tone": tones.get(fill[0], fill[0]), "clips": clips, "fat": 0.0,
                "evenodd": str(st.get("fill-rule", "nonzero")).strip().lower() == "evenodd", "over": over}
        if wide > 0:
            if line[0] != fill[0] or str(own.get("vector-effect", "")).strip().lower() == "non-scaling-stroke":
                strokes += 1                             # a border in another colour (or another gradient) is a part of the logo
            else:                                        # in its own colour it only fattens the shape: by how much? At a corner
                join = str(st.get("stroke-linejoin", "miter")).strip().lower()           # a mitred join reaches out
                try:                                     # 1 / sin(half the corner) half-widths, up to its miter limit (past it
                    limit = float(st.get("stroke-miterlimit", 4))                        # the corner is cut off);
                except ValueError:                       # a square cap at an open end √2 half-widths
                    limit = math.nan
                if not 1 <= limit < 1e6:
                    raise MarkError(f"{name} has a stroke whose corners this cannot work out (stroke-miterlimit "
                                    f"{st.get('stroke-miterlimit')!r})")
                reach = math.sqrt(2) if str(st.get("stroke-linecap", "")).strip().lower() == "square" else 1.0
                if join in ("miter", "miter-clip", "arcs"):
                    cost.spend(sum(len(l) for l in loops))
                    for l in loops:
                        for i in range(len(l)):
                            (ax, ay), (bx, by), (cx, cy) = l[i - 2], l[i - 1], l[i]
                            u, v = math.hypot(ax - bx, ay - by), math.hypot(cx - bx, cy - by)
                            if u and v:
                                cos = max(-1.0, min(1.0, ((ax - bx) * (cx - bx) + (ay - by) * (cy - by)) / (u * v)))
                                half = math.sqrt((1 - cos) / 2)
                                if half > 0 and 1 / half <= limit:
                                    reach = max(reach, 1 / half)
                # (a corner's point is a speck of ink: it may reach twice as far as a side before it counts against FAT)
                part["fat"] = wide / 2 * max(1.0, reach / 2) * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
        elements.append(part)

    stretch, viewport, artboard = _outermost(root)
    walk(root, stretch, {}, viewport, (artboard,) if artboard else ())
    return elements, strokes


# ── their own logo: what the shapes mean, and the mark (the paint layer) ──────
def from_svg(path) -> dict:
    """The business's own vector logo as a mark, or MarkError saying why it cannot be one."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise MarkError(f"{path.name} cannot be read ({type(e).__name__})") from None
    return from_bytes(data, path.name)


def from_bytes(data: bytes, name: str = "logo.svg") -> dict:
    """from_svg for a file not (yet) on disk — fetch_images.py checks a download this way BEFORE it saves anything.
    Whatever is wrong with the file ends here as a MarkError that names it: never another exception."""
    try:
        return _mark(bytes(data), str(name))
    except MarkError as e:
        if str(e).startswith(name):
            raise
        raise type(e)(f"{name}: {e}") from None          # a refusal from deep in a path or a length names the file too
    except Exception as e:                               # noqa: BLE001  — a file nothing above foresaw is refused, not a crash
        raise MarkError(f"{name} could not be read ({type(e).__name__}) — not a file this can turn into a mark") from None


def _mark(data: bytes, name: str) -> dict:
    """The file's bytes → the mark. Reading the file is _elements() (the parse layer); what its shapes mean — the
    plate, the cut-outs, the relief, the caps — is here and in _paint(). `cost` counts the work: see _Cost."""
    if len(data) > MAX_SVG_BYTES:
        raise NotSVG(f"{name} is {len(data) // 1024} KB — over {MAX_SVG_BYTES // 1024} KB is a drawing, not a logo")
    text = _text(data, name)
    if "<!ENTITY" in text.upper():
        raise NotSVG(f"{name} declares XML entities — not read")
    try:
        root = ET.fromstring(text)                       # as text: the parser reads what was just checked, in no other encoding
    except ET.ParseError as e:
        raise NotSVG(f"{name} is not well-formed SVG ({e})") from None
    if _tag(root) != "svg":
        raise NotSVG(f"{name} is not an SVG file")
    if not root.tag.startswith(_SVGNS):
        raise NotSVG(f"{name} does not say it is SVG (no xmlns='http://www.w3.org/2000/svg' on its <svg>) — a browser "
                     f"shows nothing of it")
    if "<?xml-stylesheet" in text:
        raise MarkError(f"{name} pulls in a stylesheet of its own (<?xml-stylesheet?>) — how it paints the shapes is "
                        f"not in the drawing")
    cost = _Cost(name)
    elements, strokes = _elements(root, name, cost)
    if not elements:
        raise MarkError(f"{name} has no filled shape to extrude"
                        + (f" — its {strokes} line(s) are strokes; a logo drawn in outlines needs them expanded to shapes" if strokes else ""))
    if strokes:                         # never a logo with its ring, its rule or its border quietly left out
        raise MarkError(_STROKED.format(name=name, n=strokes))
    pts = [p for e in elements for l in e["loops"] for p in l]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    if x1 - x0 < 1e-9 or y1 - y0 < 1e-9:
        raise MarkError(f"{name} has no area")
    # a background plate (one rectangle the size of everything) is not part of the logo; what is drawn in its
    # colour on top of it is paper showing through, as is white on a logo with no plate
    plate = None
    if len(elements) > 1:
        e = elements[0]
        if (len(e["loops"]) == 1 and not e["clips"] and len(simplify(e["loops"][0], 1e-6, cost)) <= 5
                and any(o["fill"] != e["fill"] for o in elements[1:])):     # (all in its colour: one solid block, as drawn)
            if abs(area(e["loops"][0])) >= 0.96 * (x1 - x0) * (y1 - y0):
                plate = elements.pop(0)
    cut = plate["fill"] if plate and plate["fill"].startswith("#") else "#ffffff"
    paper = [e["fill"].startswith("#") and (e["fill"] == cut or (not plate and _lum(e["fill"]) >= 0.93)) for e in elements]   # (a gradient never is)
    if all(paper):                      # an all-white logo (made for a dark page): nothing is paper
        paper = [False] * len(elements)
    # The mark is scaled into the box of what it KEEPS — and what it keeps (a backing dropped, a part clipped away, a
    # speck too small to show) is only known once it has been read at a scale. So: read it in the box of everything,
    # then again in the box of what was kept, until the two agree (at once for most logos, the second time for the rest).
    pts = [p for e in elements for l in e["loops"] for p in l]
    box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))

    def overhang(b):
        """A shape left whole that a frame, a clip or the artboard cuts through (see _cropped) is kept only when what
        a browser cuts off is less than a pixel of the mark drawn 400 across, either way; any more is a MarkError."""
        px = max(b[2] - b[0], b[3] - b[1]) / 400
        for e in elements:
            for ax, ay, kind in e["over"]:
                if ax >= px or ay >= px:
                    raise MarkError(_CROPS[kind] + " — the cut cannot be made exactly; their designer can crop or flatten the file")
    overhang(box)                       # (in the box of everything first: what is kept is no larger, so this is early, not wrong)
    for _ in range(5):
        shapes, kept = _paint(elements, paper, plate is not None, box, name, cost)
        if kept is None or all(abs(a - b) <= 1e-9 * max(box[2] - box[0], box[3] - box[1]) for a, b in zip(kept, box)):
            break
        box = kept
    else:
        raise MarkError(f"{name} cannot be sized exactly — what is kept of it changes with the size it is read at")
    if not shapes:
        raise MarkError(f"{name} has nothing solid left once specks are dropped")
    overhang(box)                       # (and in the box of what is kept: that is the mark)
    w, h = box[2] - box[0], box[3] - box[1]
    k = min(LOGO_W / w, LOGO_H / h)
    n_pts = sum(len(s["_o"]) + sum(len(x) for x in s["_h"]) for s in shapes)
    if len(shapes) > MAX_SHAPES or n_pts > MAX_POINTS:
        raise MarkError(f"{name} is too detailed to extrude well ({len(shapes)} shapes, {n_pts} points; at most "
                        f"{MAX_SHAPES} and {MAX_POINTS}) — an illustration, not a mark of solid shapes")
    fill_area = sum(abs(area(s["_o"])) - sum(abs(area(x)) for x in s["_h"]) for s in shapes)
    if fill_area < 0.02 * (w * k) * (h * k):
        raise MarkError(f"{name} is hairlines only ({fill_area / (w * k * h * k):.1%} of its box is solid) — too thin to extrude")
    # how thick the thinnest shape is decides the bevel: a bevel wider than the stroke would turn it inside out
    thin = min(2 * abs(area(s["_o"])) / max(1e-9, perimeter(s["_o"]) + sum(perimeter(x) for x in s["_h"])) for s in shapes)
    size = max(w * k, h * k)
    depth = round(max(0.45, min(0.9, 0.085 * size)), 2)
    # A shape painted on one of another colour stands a step proud of it (its level: _paint) — lettering on a badge
    # reads as relief in one material, and a colour painted over another over the first again is on top, as drawn.
    # Besides that each colour, in the order it is first painted, stands a hair prouder than the one before, so two
    # colours never share a plane and flicker, even where they only brush. A very deep stack shares out one relief.
    top = max(s["lv"] for s in shapes)
    step = STEP if top <= 4 else 4 * STEP / top
    colours = len({s["c"] for s in shapes})            # (the hairs of all the colours together stay under 0.6 of a step)
    hair = min(0.012, 0.6 * step / max(10, colours - 1))
    proud: dict = {}
    out = []
    tones = {e["fill"]: e["tone"] for e in elements}    # a gradient is drawn in its mean colour where own colours are kept
    for s in shapes:
        tint = proud.setdefault(s["c"], len(proud))
        d = {"o": _flat(s["_o"], 3), "h": [_flat(x, 3) for x in s["_h"]], "d": round(depth + s["lv"] * step + tint * hair, 4)}
        if tones.get(s["c"]):
            d["c"] = tones[s["c"]]
        if s["lv"]:
            d["lv"] = s["lv"]           # for flat_svg (to_json leaves it out: the runtime reads the depth)
        if s["tn"]:
            d["tn"] = s["tn"]           # the stand-in's tone for it (see _paint; flat_svg reads it, to_json leaves it out)
        out.append(d)
    mark = {"kind": "logo", "label": name, "w": round(w * k, 3), "h": round(h * k, 3),
            "bevel": round(max(0.008, min(0.04, thin / 4)), 3), "shapes": out}
    if top:
        mark["note"] = (f"{len(proud)} colours, stacked {top + 1} deep: in one material they read as relief — "
                        f"\"material\": \"matte\" (or \"glass\") with \"colors\": \"own\" keeps their contrast")
    if not all(math.isfinite(v) for v in [mark["w"], mark["h"], mark["bevel"]] + [v for s in out for l in [s["o"]] + s["h"] for v in l]
               + [s["d"] for s in out]):
        raise MarkError(f"{name} does not work out to real numbers — not read")       # never a NaN in the page
    return mark


FAT = 0.02                        # a stroke in a shape's own colour may fatten it by this much a side (in the mark's units)
STEP = 0.2                        # how far a shape stands proud of the colour it is painted on
_STROKED = ("{name} draws {n} part(s) of the logo as strokes (outlines, rules, rings: lines with a width, not shapes) — only "
            "filled shapes are extruded, so the mark would be their logo with pieces missing or thinner; their designer "
            "can expand the strokes to shapes (Object → Expand, or Outline Stroke)")


def _paint(elements, paper, backed, box, name, cost):
    """One reading of what the file PAINTS, scaled into `box` (in the file's own units): every outline in the mark's
    units and simplified · which outlines touch or run through one another · each element's own shapes by its fill
    rule · what its clip-paths leave of them · then, in paint order, ink laid on ink and paper cut out of the ink
    under it · and the level each shape stands on. → (shapes, kept): shapes = [{"_o", "_h", "c", "lv"}] in paint
    order; kept = the box, in the file's units, of what they hold (None for nothing) — _mark reads again in that
    box until the two agree.

    Nothing here is guessed. Outlines that keep clear of one another are nested or apart, so one point a hair off an
    outline says what lies on that side of all of it, and every step below is exact. Where outlines touch, or one
    runs through another, the result is PROVED before it is used — a hair off both sides of every edge, what will be
    extruded is what the file paints — and what cannot be proved is a MarkError saying which rule it broke."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w < 1e-9 or h < 1e-9:
        raise MarkError(f"{name} has no area")
    k = min(LOGO_W / w, LOGO_H / h)
    if min(w, h) * k < 0.02:            # 500 times longer than it is wide: a rule, and a height that rounds to nothing
        raise MarkError(f"{name} is one hairline ({w * k:.3f} x {h * k:.3f} of the {LOGO_W:g} x {LOGO_H:g} box) — too thin to extrude")
    fat = sum(1 for e in elements if e["fat"] * k > FAT)
    if fat:                             # (the same refusal as any other stroke: the shape is not the one they drew)
        raise MarkError(_STROKED.format(name=name, n=fat))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    P, RAW, AR, BX, WHO = [], [], [], [], []    # every outline of this reading, by number: its points, the file's own,
    cost.kept = 0                               # its area, its box, and whose it is (element, is it paper or a clip)
    crossed = (f"{name} has an outline that crosses itself — overlapping strokes drawn as one path; "
               f"it would extrude inside out (their designer can merge the shapes: Pathfinder → Unite)")

    def fitted(r, eps=0.012):
        return simplify([((px - cx) * k, (cy - py) * k) for px, py in r], eps, cost)          # (y up)

    turned = (f"{name} has an outline that touches or runs back over itself, its parts wound opposite ways — what it "
              f"paints cannot be told exactly (their designer can merge the shapes: Pathfinder → Unite)")

    def boxed(l):                       # the area of a loop's box: no loop paints more
        xs, ys = [p[0] for p in l], [p[1] for p in l]
        return (max(xs) - min(xs)) * (max(ys) - min(ys))

    def touches(l):
        """Does a corner of this loop lie on another of its edges (where two of its parts meet, or it doubles back)?"""
        n = len(l)
        cost.spend(STEP_COST["far"] * n * n)
        tol = 1e-9 * _span(l)
        for i, p in enumerate(l):
            for j in range(n):
                if j == i or (j + 1) % n == i:
                    continue
                (ax, ay), (bx, by) = l[j], l[(j + 1) % n]
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy or 1.0)))
                if math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy) <= tol:
                    return True
        return False

    def scaled(raws, count, who):
        """Outlines of the file → (their numbers here, the ones too small to be shapes at this scale)."""
        got = [(r, fitted(r)) for r in raws]
        got = [(r, l, len(l) >= 3) for r, l in got]
        if count:                       # MAX_POINTS as a running total: refused before the expensive steps, not after
            cost.keep(l for _, l, real in got if real and abs(area(l)) >= 0.003)
        if any(real and crosses_itself(l, cost) for _, l, real in got):
            raise MarkError(crossed)
        ids, small = [], []
        for r, l, real in got:
            a = area(l) if real else 0.0
            if abs(a) < 0.003:          # a speck by what it PAINTS: its area, unless parts of it wound opposite ways cancel
                if real and _spread(l) >= 0.003 and boxed(l) >= 0.003 and touches(l):
                    raise MarkError(turned)
                small.append(r)
                continue
            ids.append(len(P))
            xs, ys = zip(*l)
            P.append(l), RAW.append(r), AR.append(a), BX.append((min(xs), max(xs), min(ys), max(ys))), WHO.append(who)
        return ids, small

    own, dust, clip_ids = [], [], {}
    for n, (e, pale) in enumerate(zip(elements, paper)):
        ids, small = scaled(e["loops"], not e["clips"], (n, pale))
        own.append(ids)
        if not pale and not e["clips"]:
            dust += small               # (too small to show, but part of the drawing: its box is theirs)
        for c in e["clips"]:
            if id(c) not in clip_ids:
                clip_ids[id(c)] = [(scaled(loops, False, (-1 - len(clip_ids), True))[0], evenodd) for loops, evenodd in c["parts"]]
    if sum(map(len, P)) > 4 * MAX_POINTS:
        raise cost._over(f"over {4 * MAX_POINTS:,} points with its clipping paths")
    # Which outlines touch or run through one another. Each was simplified on its own, so two that keep clear of
    # each other in the file — a rim or a gap finer than the tolerance — can come out running through each other:
    # those two are read again, finer, until they are as the file has them. (Only where it matters: within one
    # element, and between paper or a clip and what it cuts. Ink that overlaps other ink is simply laid on it.)
    real, finer, whole = set(), [0.003, 0.00075, 0.0], {}

    def unfitted(i):                    # outline i as the file has it: scaled, nothing simplified away
        if i not in whole:
            whole[i] = fitted(RAW[i], 0.0)
        return whole[i]

    while True:
        hot: dict = {}                  # outline → the edges of it at which it meets another
        meet = _contacts(P, cost, hot)
        again = set()
        for pair, v in meet.items() if finer else ():
            (a, pa), (b, pb) = WHO[pair[0]], WHO[pair[1]]
            if v == 2 and pair not in real and (a == b or pa != pb or a < 0 or b < 0):
                if 2 in _contacts([unfitted(pair[0]), unfitted(pair[1])], cost).values():
                    real.add(pair)      # they do run through each other, in the file itself
                else:
                    again.update(pair)
        if not again:
            break
        eps = finer.pop(0)
        for i in again:
            fine = fitted(RAW[i], eps)
            if not crosses_itself(fine, cost):          # (one that only crosses itself when read finer stays as it was)
                xs, ys = zip(*fine)
                P[i], AR[i], BX[i] = fine, area(fine), (min(xs), max(xs), min(ys), max(ys))
    near: dict = {}                     # outline → {an outline it meets: 1 they touch, 2 one runs through the other}
    for (i, j), v in meet.items():
        near.setdefault(i, {})[j] = v
        near.setdefault(j, {})[i] = v
    side: dict = {}

    def sides(i):
        """Outline i's two sides: a point just inside it and one just outside — at a corner no other outline meets;
        failing that off the middle of an edge, clear of them; failing that at any corner (the result is proved)."""
        if i not in side:
            got = _sides(P[i], cost, hot.get(i, ()))
            if got is None and i in hot:
                got = _beside(P[i], [P[j] for j in near.get(i, ())], cost) or _sides(P[i], cost)
            if got is None:
                raise MarkError(f"{name} has an outline too thin to tell its inside from its outside")
            side[i] = got
        return side[i]

    def holds(j, pt):
        b = BX[j]
        if pt[0] < b[0] or pt[0] > b[1] or pt[1] < b[2] or pt[1] > b[3]:
            return False
        cost.spend(STEP_COST["point"] * len(P[j]))
        return inside(pt, P[j])

    def within(pt, solids):
        cost.spend(2 * len(solids))
        for o, hs in solids:
            if holds(o, pt):
                cost.spend(2 * len(hs))
                if not any(holds(x, pt) for x in hs):
                    return True
        return False

    def worst(a, b):
        """How two sets of outlines meet at worst: 0 they keep clear, 1 they touch, 2 one runs through another."""
        top = 0
        for i in a:
            n = near.get(i)
            for j in (b if n else ()):
                if n.get(j, 0) > top:
                    top = n[j]
                    if top == 2:
                        return 2
        return top

    def around(ids):
        """Points a hair off both sides of every edge of these outlines — and where other outlines meet an edge, off
        the middle of every piece of it between two of them: whatever is true on one side of a piece is true along
        all of it, so these points see every face the outlines cut the plane into."""
        for i in ids:
            l, cuts = P[i], hot.get(i, {})
            cost.spend(8 * len(l))
            for q in range(len(l)):
                (ax, ay), (bx, by) = l[q], l[(q + 1) % len(l)]
                d = math.hypot(bx - ax, by - ay)
                if d < 1e-6:
                    continue
                if q in cuts:
                    at = sorted({0.0, 1.0} | {min(1.0, max(0.0, t)) for t in cuts[q]})
                    spots = [((u + v) / 2, (v - u) * d) for u, v in zip(at, at[1:]) if (v - u) * d > 1e-6]
                else:
                    spots = [(0.25, d / 2), (0.75, d / 2)] if d >= 0.016 else [(0.5, d)]
                for t, span in spots:
                    off = min(2e-3, span / 8)        # the hair: never more than an eighth of the piece
                    nx, ny = (by - ay) / d * off, (ax - bx) / d * off
                    mx, my = ax + (bx - ax) * t, ay + (by - ay) * t
                    yield (mx + nx, my + ny)
                    yield (mx - nx, my - ny)

    def faces(ids, count, rule=bool, step=None, through=None, whole=()):
        """Outlines and a rule saying where there is ink → the ink's shapes [(outer, [holes])], or None when a hole
        ends up in no shape. An outline is the edge of a shape where there is ink just inside it and none just
        outside, of a hole the other way round, and no edge at all where both sides agree. count(point, outline) is
        what rule() is asked about; step, where given, is by how much the count falls on leaving each outline (so a
        loop clear of the others is asked once). through = the outlines each one runs through (left out of its own
        count); whole = the loops that meet another: such a loop, inked inside, is kept whole as a shape of its
        own, whatever lies beyond it (the caller proves that the shapes, overlapping, paint the same)."""
        ids = sorted(ids, key=lambda i: -abs(AR[i]))
        mine = set(ids)
        outer, hole = [], []
        for i in ids:
            pin, pout = sides(i)
            n = count(pin, i)
            alone = step is not None and not any(j in mine for j in near.get(i, ()))
            a, b = rule(n), (rule(n - step[i]) if alone else rule(count(pout, i)))
            if a and (not b or i in whole):
                if not any(near.get(i, {}).get(j) and holds(j, pin) and not holds(j, pout) for j in outer):
                    outer.append(i)     # (not the twin of an edge already taken: the same outline drawn twice)
            elif b and not a:
                hole.append(i)
        shapes = {i: (i, []) for i in outer}
        for i in hole:                  # (largest first) a hole of every shape whose ink it lies in: of the one shape
            pin, pout = sides(i)        # round it — or, where shapes kept whole overlap there, of each of them
            hosts = [j for j in reversed(outer) if abs(AR[j]) > abs(AR[i]) and not (through and j in through[i])
                     and holds(j, pout) and holds(j, pin) and not any(holds(x, pout) for x in shapes[j][1])]
            if not hosts:
                return None
            for j in hosts:
                if not any(near.get(i, {}).get(x) and holds(x, pin) and not holds(x, pout) for x in shapes[j][1]):
                    shapes[j][1].append(i)
        for o, hs in shapes.values():   # a hole that meets another outline may touch it at a point, never lie along it:
            for x in hs:                # all round a hole there is its shape's ink (walls on one line cannot be extruded)
                if x in hot and any(not holds(x, pt) and not (holds(o, pt) and not any(holds(y, pt) for y in hs if y != x))
                                    for pt in around([x])):
                    return None
        return [shapes[i] for i in ids if i in shapes]

    def proved(ids, count, rule, solids):
        """Where outlines touch or run through one another: a hair off both sides of every edge, is what will be
        extruded what the rule paints? What will be extruded is read both ways it is used: as shapes with holes
        (inside an outline, in none of its holes) and as it is DRAWN (an outline and its holes together, even-odd).
        The two differ for a hole that is not wholly inside its shape, or lies in another hole — which three.js
        cannot extrude — so that is caught here too."""
        for pt in around(ids):
            ink = bool(rule(count(pt, None)))
            if ink != within(pt, solids) or ink != any((holds(o, pt) + sum(holds(x, pt) for x in hs)) % 2 == 1 for o, hs in solids):
                return False
        return True

    def region(ids, evenodd, what="path"):
        """One element's outlines, filled by its rule → its shapes. Even-odd: a loop inside an odd number of the
        others is a hole. Nonzero (SVG's default): what counts is the winding number either side of a loop, not how
        deep it is nested — 0 → not 0 is a shape's edge, not 0 → 0 a hole's, not 0 → not 0 ink on ink (no edge)."""
        if len(ids) < 2:
            return [(i, []) for i in ids]
        mine = set(ids)
        through = {i: {j for j, v in near.get(i, {}).items() if v == 2 and j in mine} for i in ids}
        met = [i for i in ids if any(j in mine for j in near.get(i, ()))]
        if evenodd:
            if any(through.values()):
                raise MarkError(f"{name} has outlines in one {what} that run through each other and are filled by the "
                                f"even-odd rule (where they overlap is a hole) — that cannot be extruded exactly; their "
                                f"designer can merge them (Pathfinder → Exclude, then Expand)")
            rule = lambda n: n % 2 == 1  # noqa: E731

            def count(pt, i):           # how many of its loops hold the point
                cost.spend(3 * len(ids))
                return sum(1 for j in ids if holds(j, pt))
            got = faces(ids, count, rule, dict.fromkeys(ids, 1))
        else:
            sign = {i: 1 if AR[i] > 0 else -1 for i in ids}
            rule = lambda n: n != 0  # noqa: E731

            def count(pt, i):           # the winding number there (for loop i: leaving out the loops it runs through)
                cost.spend(3 * len(ids))
                return sum(sign[j] for j in ids if not (i is not None and j in through[i]) and holds(j, pt))
            got = faces(ids, count, rule, sign, through, set(met))
        if any(through.values()):       # shapes kept whole overlap: every outline of the element is part of the proof
            met = ids
        if got is None or (met and not proved(met, count, rule, got)):
            raise MarkError(f"{name} has outlines in one {what} that overlap in a way that cannot be extruded exactly (one "
                            f"bites into another, or lies along its edge) — their designer can merge the shapes: Pathfinder → Unite")
        return got

    clip_shapes: dict = {}

    def cut_to(solids, c):
        """What one clip-path leaves of an element's shapes: all of a shape, none of it, or — where the clip lies
        wholly inside it — the clip's own shape. A clip that cuts THROUGH an outline is a MarkError."""
        if id(c) not in clip_shapes:
            clip_shapes[id(c)] = [s for ids, evenodd in clip_ids[id(c)] for s in region(ids, evenodd, "clipping path")]
        cl = clip_shapes[id(c)]
        edge = [x for o, hs in cl for x in [o] + hs]
        tangled = worst(edge, edge)     # 2: the clip's own shapes run through each other (it is their union)
        crops = MarkError(f"{name} has a part that a clipping path cuts through — the cut cannot be made exactly; their "
                          f"designer can flatten it (Pathfinder → Crop)")
        out = []
        for s in solids:
            mine = [s[0]] + s[1]
            meets = worst(mine, edge)
            if meets == 2:
                raise crops
            if tangled == 2:            # only what needs no union: wholly inside one of its shapes, or outside them all
                each = [faces(mine + [c1[0]] + c1[1], lambda pt, i, c1=c1: within(pt, [s]) and within(pt, [c1])) for c1 in cl]
                if any(g is not None and {(o, frozenset(hs)) for o, hs in g} == {(s[0], frozenset(s[1]))} for g in each):
                    out.append(s)
                elif not all(g == [] for g in each):
                    raise crops
                continue
            count = lambda pt, i: within(pt, [s]) and within(pt, cl)  # noqa: E731
            got = faces(mine + edge, count)
            if got is None or ((meets or tangled) and not proved(mine + edge, count, bool, got)):
                raise crops
            out += got
        return out

    def minus(parts, hole):
        """Shapes with one pale shape cut out of them → the new shapes; None when it takes nothing from them. A pale
        shape whose edge runs through theirs is a MarkError: the cut is not worked out here."""
        p, counters = hole
        b, cut, out, changed = BX[p], [p] + counters, [], False
        for s in parts:
            o, hs = s
            u = BX[o]
            if u[1] < b[0] or b[1] < u[0] or u[3] < b[2] or b[3] < u[2]:
                out.append(s)
                continue
            mine = [o] + hs
            cost.spend(4 * len(mine))
            meets = worst(mine, cut)
            if not meets:               # they keep clear of each other: a point beside each outline tells all
                on = within(sides(p)[0], [s])                                   # the pale shape lies on this one's ink
                under = any(within(sides(x)[0 if x == o else 1], [hole]) for x in mine)     # an edge of this one lies under it
                if not on and not under:
                    out.append(s)
                    continue
                if on and not under:    # wholly on its ink: a hole in it — and its counters stay, as islands of it
                    isles, mine_still = {c: [] for c in counters}, []
                    for x in hs:        # (a hole of this shape that lies inside a counter is now a hole of that island)
                        c = next((c for c in counters if holds(c, sides(x)[0])), None)
                        (mine_still if c is None else isles[c]).append(x)
                    out += [(o, mine_still + [p])] + [(c, isles[c]) for c in counters]
                    changed = True
                    continue
            count = lambda pt, i: within(pt, [s]) and not within(pt, [hole])  # noqa: E731
            got = None if meets == 2 else faces(mine + cut, count)
            if got is None or (meets and not proved(mine + cut, count, bool, got)):
                raise MarkError(f"{name} has a white (or background-coloured) shape that overlaps the edge of a coloured part "
                                f"under it (it crosses that edge, or lies along it) — it cannot be cut out of that part exactly "
                                f"(their designer can trim it: Pathfinder → Minus Front)")
            changed = changed or {(a, frozenset(x)) for a, x in got} != {(o, frozenset(hs))}
            out += got
        return out if changed else None

    # each element's own shapes: by its fill rule, then what its clip-paths leave of them
    shapes_of = []
    for e, ids in zip(elements, own):
        solids = region(ids, e["evenodd"])
        for c in e["clips"]:
            solids = cut_to(solids, c) if solids else solids
        if e["clips"]:
            cost.keep(P[x] for o, hs in solids for x in [o] + hs)
        shapes_of.append(solids)
    # in paint order: ink is laid down; paper (white — or the plate's colour) is cut out of all the ink under it
    inks = [o for solids, pale in zip(shapes_of, paper) if not pale for o, _ in solids]
    entries, papers = [], []            # entries: {"parts", "c", "pale"} · papers: (shape, colour) painted as paper so far
    for e, pale, solids in zip(elements, paper, shapes_of):
        if not pale:
            entries += [{"parts": [s], "c": e["fill"], "pale": False} for s in solids]
            cost.shapes(len(entries))   # (MAX_SHAPES as a running total, as MAX_POINTS is)
            continue
        for s in solids:
            took = False
            cost.spend(4 * len(entries))
            for en in entries:          # (a pale piece kept earlier is cut like any other — unless it is this very colour)
                left = None if not en["parts"] or (en["pale"] and en["c"] == e["fill"]) else minus(en["parts"], s)
                if left is not None:    # a cut-out: a hole in the shape under it — its counters stay, as islands of it
                    en["parts"], took = left, True
            pin = sides(s[0])[0]
            if took or backed or any(c == e["fill"] and within(pin, [p]) for p, c in papers):
                papers.append((s, e["fill"]))                       # (on the plate, or on white already there: unseen)
            elif inks and all(within(sides(o)[0], [s]) for o in inks):
                papers.append((s, e["fill"]))                       # a backing: everything else is drawn on it
            else:                       # beside the rest, on nothing: a piece of the logo (a white word for a dark header)
                entries.append({"parts": [s], "c": e["fill"], "pale": True})
    entries = [en for en in entries if en["parts"]]
    cost.shapes(sum(len(en["parts"]) for en in entries))

    def overlap(a, b):
        meets = worst(a["loops"], b["loops"])
        if meets == 2:
            return True
        for x, y in ((a, b), (b, a)):
            for o, hs in x["parts"]:    # a point of x's ink beside each of its outlines: is it in y's ink?
                if within(sides(o)[0], y["parts"]) or any(within(sides(i)[1], y["parts"]) for i in hs):
                    return True
        return bool(meets) and any(within(pt, a["parts"]) and within(pt, b["parts"]) for pt in around(a["loops"] + b["loops"]))

    # the level each shape stands on: one above the highest shape of ANOTHER colour it is painted over
    for n, en in enumerate(entries):
        en["loops"] = [x for o, hs in en["parts"] for x in [o] + hs]
        bs = [BX[o] for o, _ in en["parts"]]
        en["box"] = b = (min(v[0] for v in bs), max(v[1] for v in bs), min(v[2] for v in bs), max(v[3] for v in bs))
        en["lv"] = 0
        for t in entries[:n]:
            u = t["box"]
            if t["lv"] + (t["c"] != en["c"]) > en["lv"] and not (u[1] < b[0] or b[1] < u[0] or u[3] < b[2] or b[3] < u[2]) and overlap(en, t):
                en["lv"] = t["lv"] + (t["c"] != en["c"])
    # where two colours meet side by side on one level, the flat stand-in tells them apart as the relief cannot (see
    # flat_svg): each colour on a level takes the first turn none of the colours it meets there has taken, and every
    # (level, turn) its own tone — 0 for the first colour on the base, drawn in the material itself
    meets: dict = {}
    for n, en in enumerate(entries):
        b = en["box"]
        for t in entries[:n]:
            u = t["box"]
            if (t["lv"] == en["lv"] and t["c"] != en["c"] and not (u[1] < b[0] or b[1] < u[0] or u[3] < b[2] or b[3] < u[2])
                    and worst(en["loops"], t["loops"])):
                meets.setdefault((en["lv"], en["c"]), set()).add((t["lv"], t["c"]))
                meets.setdefault((t["lv"], t["c"]), set()).add((en["lv"], en["c"]))
        cost.spend(4 * n)
    turn: dict = {}
    for en in entries:
        key = (en["lv"], en["c"])
        if key not in turn:
            taken = {turn[o] for o in meets.get(key, ()) if o in turn}
            turn[key] = next(i for i in range(len(taken) + 1) if i not in taken)
    tone = {p: i for i, p in enumerate(sorted({(lv, turn[(lv, c)]) for lv, c in turn} | {(0, 0)}))}
    shapes = [{"_o": P[o], "_h": [P[x] for x in hs], "c": en["c"], "lv": en["lv"], "tn": tone[(en["lv"], turn[(en["lv"], en["c"])])]}
              for en in entries for o, hs in en["parts"]]
    pts = [p for en in entries for o, _ in en["parts"] for p in RAW[o]] + [p for r in dust for p in r]
    if not pts:
        return shapes, None
    return shapes, (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


# ── the flat stand-in ─────────────────────────────────────────────────────────
_GRAD = {"steel": ("#f1f3f6", "#aeb4bd", "#7f8690"), "gold": ("#ffe9a8", "#e3b34d", "#a8782a")}


def _path(s: dict) -> str:
    def one(flat):
        return "M" + "L".join(f"{flat[i]:g} {-flat[i + 1]:g}" for i in range(0, len(flat) - 1, 2)) + "Z"
    return one(s["o"]) + "".join(one(h) for h in s.get("h") or [])


def _mix(a: str, b: str, t: float) -> str:
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}" for i in (1, 3, 5))


def _tone(material: str, brand: str, level: int) -> str:
    """The stand-in's colour for a shape `level` steps above the base (1 and up): by turns a shade and a tint of the
    material, each turn further off — so lettering on a badge never melts into it, as the relief keeps them apart
    in 3D. (With the logo's own colours each shape has its colour and none of this is used.)"""
    turn = (level - 1) // 2
    if material in _GRAD:
        light, _, dark = _GRAD[material]
        return _mix(dark, "#000000", min(0.75, 0.3 + 0.2 * turn)) if level % 2 else _mix(light, "#ffffff", max(0.0, 0.5 - 0.25 * turn))
    base = color(brand) or "#888888"
    far, near = ("#000000", "#ffffff") if _lum(base) >= 0.25 else ("#ffffff", "#000000")       # away from the brand colour first
    return _mix(base, far if level % 2 else near, min(0.8, (0.45 if level % 2 else 0.4) + 0.15 * turn))


def flat_svg(mark: dict, material: str, brand: str, own_colors: bool = False, uid: str = "m3") -> str:
    """The mark drawn flat, in the material's colours — inline SVG (no file, no request). A shape that stands on
    another colour (its "lv") is drawn in a tone of its own, so the stand-in is never one blank silhouette."""
    w, h = mark["w"], mark["h"]
    pad = 0.25
    vb = f"{-(w / 2 + pad):g} {-(h / 2 + pad):g} {w + 2 * pad:g} {h + 2 * pad:g}"
    defs = ""
    if material in _GRAD:
        a, b, c = _GRAD[material]
        defs = (f'<defs><linearGradient id="{uid}" gradientUnits="userSpaceOnUse" x1="{-w / 2:g}" y1="{-h / 2:g}" '
                f'x2="{w / 6:g}" y2="{h / 2:g}"><stop offset="0" stop-color="{a}"/>'
                f'<stop offset=".55" stop-color="{b}"/><stop offset="1" stop-color="{c}"/></linearGradient></defs>')
        fill = f"url(#{uid})"
    else:
        fill = brand
    own = own_colors and material in ("matte", "glass")
    opacity = ' fill-opacity=".72"' if material == "glass" else ""
    def tint(s):
        if own:
            return ' fill="{}"'.format(s["c"]) if s.get("c") else ""
        k = s.get("tn", s.get("lv"))    # its level, or where two colours meet side by side on one, its own turn there
        return ' fill="{}"'.format(_tone(material, brand, k)) if k else ""

    body = "".join('<path d="{}"{}/>'.format(_path(s), tint(s)) for s in mark["shapes"])
    return (f'<svg viewBox="{vb}" aria-hidden="true" focusable="false" fill="{fill}" fill-rule="evenodd"{opacity}>'
            f'{defs}{body}</svg>')


def to_json(mark: dict) -> str:
    """The mark as compact JSON, safe inside a <script type="application/json">: w, h, bevel, and each shape's
    o, h, d and c — what the runtime reads, nothing else. Never '[[' or ']]': those are the spec's placeholder
    marks, and every check that hunts a forgotten placeholder would find one in the data."""
    keep = {k: mark[k] for k in ("w", "h", "bevel")}
    keep["shapes"] = [{k: s[k] for k in ("o", "h", "d", "c") if k in s} for s in mark["shapes"]]
    return json.dumps(keep, separators=(",", ":")).replace("</", "<\\/").replace("[[", "[ [").replace("]]", "] ]")
