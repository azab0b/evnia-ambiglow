"""Lighting effects for the Evnia Ambiglow strip (pure Python, stdlib only).

Every effect is a class with metadata (id, name, category, description,
params) so front-ends can build their controls generically:

    fx = create("aurora", n=40, params={"speed": 0.5})
    colors = fx.render(t, dt)        # list of n (r, g, b) tuples, 0-255

Conventions
- Lamps form a 1D strip, lamp 0 is one end; position = i / (n - 1).
- render() returns colors at full brightness; the caller applies brightness.
- Animation advances by ``dt`` (seconds since the previous frame), scaled by
  the effect's "speed" parameter, so it is frame-rate independent and a live
  speed change (see Effect.update) does not make the animation jump. ``t`` is
  the caller's clock and is informational only.
- Static effects (animated = False) can be rendered once.

The ideas behind the effects come from common RGB ecosystems (WLED, FastLED
demos, Philips Hue/Ambilight, Corsair iCUE, Razer Chroma, Nanoleaf, Windows
Dynamic Lighting); all implementations here are original.
"""
from __future__ import annotations

import colorsys
import math
import random
from dataclasses import dataclass

TAU = 2 * math.pi
CATEGORIES = ("Classic", "Ambient", "Nature", "Energetic", "Scenes")
DIRECTIONS = ("forward", "reverse", "outward", "inward")


@dataclass
class Param:
    key: str
    label: str
    kind: str            # "color" | "float" | "int" | "choice" | "palette"
    default: object      # color = "#rrggbb" string; palette = palette name
    min: float = 0
    max: float = 1
    step: float = 0.1
    choices: tuple = ()  # for "choice"


# --------------------------------------------------------------- palettes

PALETTES: dict[str, list[str]] = {
    # general purpose (used by effects)
    "rainbow": ["#ff0000", "#ff8000", "#ffff00", "#00ff00", "#00ffff",
                "#0000ff", "#8000ff", "#ff00ff"],
    "party": ["#ff0066", "#ff6a00", "#ffd000", "#00e676", "#00a2ff",
              "#7c3cff"],
    "heat": ["#000000", "#330000", "#990000", "#ff3300", "#ff8800",
             "#ffdd44", "#ffffcc"],
    "daybreak": ["#000000", "#1a0010", "#600010", "#c02000", "#ff6000",
                 "#ffa040", "#ffd8a0", "#fff4e0"],
    # scenes (also usable by every palette-driven effect)
    "sunset": ["#2a0845", "#6a1b5f", "#c0244e", "#ff5e3a", "#ff9a3c",
               "#ffd166"],
    "golden-hour": ["#ff6a2a", "#ff9a3c", "#ffc46b", "#ffe2a8"],
    "ocean": ["#001a4d", "#003c8f", "#0066b8", "#0096c7", "#30c5d8",
              "#a0f0ff"],
    "tropical": ["#00c9a7", "#00b4d8", "#ffd166", "#ff7b54"],
    "aurora": ["#00ff88", "#00e0a0", "#00a8c8", "#3a5cff", "#9040ff"],
    "nebula": ["#3a0070", "#7a1fc0", "#d0208a", "#3050d0", "#00a8d0"],
    "midnight": ["#020a3a", "#0a2a80", "#3a10b0", "#7a2ae0"],
    "cyberpunk": ["#ff00a0", "#b000ff", "#4010ff", "#00e5ff"],
    "synthwave": ["#2a0c6a", "#7a0dbd", "#ff2a6d", "#ff7f50", "#ffd319"],
    "vaporwave": ["#ff71ce", "#b967ff", "#01cdfe", "#05ffa1", "#fffb96"],
    "neon": ["#ff0055", "#ffee00", "#00ffcc", "#9d00ff"],
    "forest": ["#0b3d12", "#1f6a1c", "#3c9a2a", "#8fc23a", "#e0d070"],
    "emerald": ["#004a32", "#00805a", "#00c896", "#7affd4"],
    "candle-warm": ["#ff5a00", "#ff7e1a", "#ffa54a", "#ff7010"],
    "ice": ["#e8fbff", "#a8e6ff", "#5ac8fa", "#1e78ff", "#b0e0ff"],
    "lava": ["#300000", "#600000", "#b81000", "#ff4000", "#ff9000",
             "#ffd040"],
    "desert": ["#a03c18", "#d06a2a", "#eaa25a", "#f4cc8c", "#c0603a"],
    "autumn": ["#8a1f0b", "#c8391b", "#ec701a", "#f4a83b", "#9a6012"],
    "cherry-blossom": ["#ff8fab", "#ffb7c5", "#ffe0e9", "#ffb0c8",
                       "#e86a92"],
    "lavender": ["#6a4c93", "#9d7fd6", "#c8a2ff", "#e6d6ff"],
    "rose-gold": ["#b76e79", "#e8a798", "#f6c6b0", "#d4867a"],
    "pastel": ["#ffb3c6", "#a0d8ff", "#b8f0a8", "#fff1a0", "#d8b0ff"],
}

_LUTS: dict = {}


def register_palette(name, stops):
    """Add or replace a palette (list of "#rrggbb")."""
    PALETTES[name] = list(stops)
    for key in [k for k in _LUTS if k[0] == name]:
        del _LUTS[key]


def palette_lut(name, cyclic=True):
    """256-entry list of int (r, g, b). Cyclic LUTs wrap last->first."""
    key = (name, cyclic)
    lut = _LUTS.get(key)
    if lut is None:
        stops = [rgb(s) for s in PALETTES[name]] or [(0, 0, 0)]
        if len(stops) == 1:
            stops = stops * 2
        m = len(stops)
        lut = []
        for i in range(256):
            if cyclic:
                x = i / 256 * m
                j = int(x)
                a, b = stops[j % m], stops[(j + 1) % m]
            else:
                x = i / 255 * (m - 1)
                j = min(int(x), m - 2)
                a, b = stops[j], stops[j + 1]
            f = x - j
            lut.append(tuple(int(a[c] + (b[c] - a[c]) * f + 0.5)
                             for c in range(3)))
        _LUTS[key] = lut
    return lut


# ----------------------------------------------------------------- colors

_NAMED = {
    "red": "ff0000", "green": "00ff00", "blue": "0000ff", "white": "ffffff",
    "warm": "ff8c3c", "purple": "8000ff", "cyan": "00ffff",
    "magenta": "ff00ff", "yellow": "ffc800", "orange": "ff5000",
    "pink": "ff6090", "off": "000000", "black": "000000",
}


def rgb(s):
    """'#rrggbb' / 'rrggbb' / color name / (r, g, b) -> (r, g, b) ints."""
    if isinstance(s, (tuple, list)):
        return tuple(max(0, min(255, int(c))) for c in s[:3])
    s = str(s).strip().lstrip("#")
    s = _NAMED.get(s.lower(), s)
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise ValueError(f"bad color: {s!r}")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def hexstr(c):
    return "#%02x%02x%02x" % tuple(c)


def _c(x):
    return 0 if x <= 0 else 255 if x >= 255 else int(x + 0.5)


def _px(r, g, b):
    return (_c(r), _c(g), _c(b))


def _mix(a, b, f):
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f,
            a[2] + (b[2] - a[2]) * f)


def _out(R, G, B):
    return [(_c(r), _c(g), _c(b)) for r, g, b in zip(R, G, B)]


HUE = [tuple(v * 255 for v in colorsys.hsv_to_rgb(i / 1024, 1, 1))
       for i in range(1024)]


def _hue(h, s=1.0):
    r, g, b = HUE[int(h * 1024) & 1023]
    w = 255 * (1 - s)
    return (r * s + w, g * s + w, b * s + w)


def _dirpos(pos, mode):
    if mode == "reverse":
        return [1 - x for x in pos]
    if mode == "outward":
        return [abs(2 * x - 1) for x in pos]
    if mode == "inward":
        return [1 - abs(2 * x - 1) for x in pos]
    return list(pos)


def _smooth(x):
    x = 0.0 if x < 0 else 1.0 if x > 1 else x
    return x * x * (3 - 2 * x)


def _hash(a, b, seed):
    h = (a * 374761393 + b * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) / 4294967295.0


def _span(n, a, b, soft=1.0):
    """Lamps covered by a head moving from lamp coord a to b: (i, cover)."""
    lo, hi = (a, b) if a <= b else (b, a)
    i0 = max(0, int(math.floor(lo - soft)))
    i1 = min(n - 1, int(math.ceil(hi + soft)))
    for i in range(i0, i1 + 1):
        d = lo - i if i < lo else (i - hi if i > hi else 0.0)
        v = 1.0 - d / soft
        if v > 0:
            yield i, v


def _poisson(rng, expected):
    k = int(expected)
    return k + (1 if rng.random() < expected - k else 0)


class _Noise:
    """Smooth value noise in 1D and 2D, values in [0, 1]."""

    def __init__(self, rng):
        self.v = [rng.random() for _ in range(256)]
        p = list(range(256))
        rng.shuffle(p)
        self.p = p + p

    def n1(self, x):
        xi = math.floor(x)
        f = x - xi
        i = xi & 255
        a = self.v[i]
        f = f * f * (3 - 2 * f)
        return a + (self.v[(i + 1) & 255] - a) * f

    def n2(self, x, y):
        xi = math.floor(x)
        yi = math.floor(y)
        fx = x - xi
        fy = y - yi
        xi &= 255
        yi &= 255
        p, v = self.p, self.v
        pa, pb = p[xi], p[xi + 1]
        aa, ab = v[p[pa + yi]], v[p[pa + yi + 1]]
        ba, bb = v[p[pb + yi]], v[p[pb + yi + 1]]
        fx = fx * fx * (3 - 2 * fx)
        fy = fy * fy * (3 - 2 * fy)
        top = aa + (ba - aa) * fx
        return top + (ab + (bb - ab) * fx - top) * fy


# ------------------------------------------------------------- base class

def _coerce(p, v):
    k = p.kind
    if k == "color":
        return hexstr(rgb(v))
    if k == "float":
        return max(p.min, min(p.max, float(v)))
    if k == "int":
        return int(max(p.min, min(p.max, round(float(v)))))
    if k == "choice":
        s = str(v).strip().lower()
        for c in p.choices:
            if c.lower() == s:
                return c
        raise ValueError(f"{p.key}: expected one of {', '.join(p.choices)}")
    if k == "palette":
        s = str(v).strip().lower()
        if s not in PALETTES:
            raise ValueError(f"{p.key}: unknown palette {v!r}")
        return s
    raise ValueError(f"unknown param kind {k!r}")


def normalize_params(cls, given=None):
    """Defaults filled, values coerced/clamped. Unknown keys are ignored."""
    given = given or {}
    return {p.key: _coerce(p, given.get(p.key, p.default))
            for p in cls.params}


class Effect:
    id = ""
    name = ""
    category = ""
    description = ""
    params: tuple = ()
    animated = True
    warmup = 0.0       # seconds simulated at creation (stateful effects)

    def __init__(self, n: int, params: dict | None = None, seed=None):
        n = int(n)
        if n < 1:
            raise ValueError("lamp count must be >= 1")
        self.n = n
        self.p = normalize_params(type(self), params)
        self.rng = random.Random(seed)
        self.noise = _Noise(self.rng)
        self.pos = [i / (n - 1) for i in range(n)] if n > 1 else [0.5]
        self.time = 0.0       # effect time, scaled by speed
        self.elapsed = 0.0    # wall time
        self.configure()
        self.reset()
        for _ in range(int(self.warmup * 30)):
            self.render(0.0, 1 / 30)

    def update(self, params: dict):
        """Change parameters live without restarting the animation."""
        self.p = normalize_params(type(self), {**self.p, **params})
        self.configure()

    def configure(self):
        """Derive cached values from self.p (called on init and update)."""

    def reset(self):
        """Initialise animation state."""

    def tick(self, dt):
        """Advance clocks; returns sanitized dt (0..0.25 s)."""
        dt = 0.0 if not dt or dt < 0 else min(float(dt), 0.25)
        self.elapsed += dt
        self.time += dt * self.p.get("speed", 1.0)
        return dt

    def render(self, t: float, dt: float) -> list[tuple[int, int, int]]:
        raise NotImplementedError


def SPEED(default=1.0, label="Speed"):
    return Param("speed", label, "float", default, 0.1, 5, 0.1)


def PAL(default):
    return Param("palette", "Palette", "palette", default)


def COLOR(default, key="color", label="Color"):
    return Param(key, label, "color", default)


DIRECTION = Param("direction", "Direction", "choice", "forward",
                  choices=DIRECTIONS)
REPEATS = Param("scale", "Repeats", "float", 1.0, 0.25, 4, 0.25)
LAYOUT = Param("layout", "Layout", "choice", "linear",
               choices=("linear", "reverse", "mirror", "mirror-inverted"))


def _layout_pos(pos, layout):
    if layout == "reverse":
        return [1 - x for x in pos]
    if layout == "mirror":
        return [1 - abs(2 * x - 1) for x in pos]
    if layout == "mirror-inverted":
        return [abs(2 * x - 1) for x in pos]
    return list(pos)


class _Trail(Effect):
    """Helper base: RGB float buffer with exponential fade."""

    def reset(self):
        n = self.n
        self.R, self.G, self.B = [0.0] * n, [0.0] * n, [0.0] * n

    def fade(self, k):
        R, G, B = self.R, self.G, self.B
        for i in range(self.n):
            R[i] *= k
            G[i] *= k
            B[i] *= k

    def put_max(self, i, c, v):
        r, g, b = c[0] * v, c[1] * v, c[2] * v
        if r > self.R[i]:
            self.R[i] = r
        if g > self.G[i]:
            self.G[i] = g
        if b > self.B[i]:
            self.B[i] = b

    def add(self, i, c, v):
        self.R[i] += c[0] * v
        self.G[i] += c[1] * v
        self.B[i] += c[2] * v


# ================================================================ Classic

class Solid(Effect):
    id = "solid"
    name = "Solid Color"
    category = "Classic"
    description = "One color on every lamp."
    params = (COLOR("#ff8c3c"),)
    animated = False

    def configure(self):
        self.c = rgb(self.p["color"])

    def render(self, t, dt):
        return [self.c] * self.n


class Gradient(Effect):
    id = "gradient"
    name = "Gradient"
    category = "Classic"
    description = "A static blend between two colors."
    params = (COLOR("#ff5000", "color1", "Start color"),
              COLOR("#8000ff", "color2", "End color"),
              Param("layout", "Layout", "choice", "linear",
                    choices=("linear", "mirror")))
    animated = False

    def configure(self):
        a, b = rgb(self.p["color1"]), rgb(self.p["color2"])
        xs = _layout_pos(self.pos, self.p["layout"])
        self.out = [_px(*_mix(a, b, x)) for x in xs]

    def render(self, t, dt):
        return list(self.out)


class PaletteGradient(Effect):
    id = "palette-gradient"
    name = "Palette Gradient"
    category = "Classic"
    description = "Any palette spread across the strip, static."
    params = (PAL("sunset"), LAYOUT)
    animated = False

    def configure(self):
        lut = palette_lut(self.p["palette"], cyclic=False)
        self.out = [lut[min(255, int(x * 255 + 0.5))]
                    for x in _layout_pos(self.pos, self.p["layout"])]

    def render(self, t, dt):
        return list(self.out)


class Rainbow(Effect):
    id = "rainbow"
    name = "Rainbow"
    category = "Classic"
    description = "The full spectrum scrolling along the strip."
    params = (SPEED(), REPEATS,
              Param("saturation", "Saturation", "float", 1.0, 0, 1, 0.05),
              DIRECTION)

    def configure(self):
        self.xs = _dirpos(self.pos, self.p["direction"])

    def render(self, t, dt):
        self.tick(dt)
        s = self.p["saturation"]
        w = 255 * (1 - s)
        sc = self.p["scale"] * 1024
        off = self.time * 0.1 * 1024
        out = []
        for x in self.xs:
            r, g, b = HUE[int(x * sc - off) & 1023]
            out.append((int(r * s + w), int(g * s + w), int(b * s + w)))
        return out


class Breathe(Effect):
    id = "breathe"
    name = "Breathe"
    category = "Classic"
    description = "Slowly pulses between two colors (black = fade out)."
    params = (COLOR("#ffffff"), COLOR("#000000", "color2", "Low color"),
              SPEED())

    def configure(self):
        self.a, self.b = rgb(self.p["color2"]), rgb(self.p["color"])

    def render(self, t, dt):
        self.tick(dt)
        lvl = _smooth((1 - math.cos(self.time * TAU / 4)) / 2)
        return [_px(*_mix(self.a, self.b, lvl))] * self.n


class ColorCycle(Effect):
    id = "color-cycle"
    name = "Color Cycle"
    category = "Classic"
    description = "The whole strip glides through the color wheel."
    params = (SPEED(),
              Param("saturation", "Saturation", "float", 1.0, 0, 1, 0.05))

    def render(self, t, dt):
        self.tick(dt)
        return [_px(*_hue(self.time * 0.05, self.p["saturation"]))] * self.n


class Wave(Effect):
    id = "wave"
    name = "Wave"
    category = "Classic"
    description = "Two colors rolling along the strip in soft waves."
    params = (COLOR("#00c8ff", "color1", "Color 1"),
              COLOR("#ff00c8", "color2", "Color 2"),
              SPEED(), DIRECTION)

    def configure(self):
        self.a, self.b = rgb(self.p["color1"]), rgb(self.p["color2"])
        self.xs = _dirpos(self.pos, self.p["direction"])

    def render(self, t, dt):
        self.tick(dt)
        ph = self.time * 0.3
        a, b, sin = self.a, self.b, math.sin
        return [_px(*_mix(a, b, 0.5 + 0.5 * sin(TAU * (x - ph))))
                for x in self.xs]


class PaletteFlow(Effect):
    id = "palette-flow"
    name = "Palette Flow"
    category = "Classic"
    description = "A palette scrolling continuously along the strip."
    params = (PAL("party"), SPEED(), REPEATS, DIRECTION)

    def configure(self):
        self.lut = palette_lut(self.p["palette"])
        self.xs = _dirpos(self.pos, self.p["direction"])

    def render(self, t, dt):
        self.tick(dt)
        sc = self.p["scale"] * 256
        off = self.time * 0.08 * 256
        lut = self.lut
        return [lut[int(x * sc - off) & 255] for x in self.xs]


class Scanner(_Trail):
    id = "scanner"
    name = "Scanner"
    category = "Classic"
    description = "A light sweeping back and forth with a fading tail."
    params = (COLOR("#ff1000"), SPEED(),
              Param("trail", "Trail", "float", 0.4, 0.05, 1, 0.05),
              Param("mode", "Mode", "choice", "bounce",
                    choices=("bounce", "loop", "dual")))

    def reset(self):
        super().reset()
        self.prev = None

    def heads(self):
        m = self.n - 1
        mode = self.p["mode"]
        if mode == "loop":
            return [((self.time * 0.4) % 1.0) * (m + 4) - 2]
        h = 1 - abs(1 - (self.time * 0.4) % 2.0)
        return [h * m, (1 - h) * m] if mode == "dual" else [h * m]

    def render(self, t, dt):
        dt = self.tick(dt)
        self.fade(math.exp(-dt * self.p["speed"] / (self.p["trail"] * 0.6)))
        heads = self.heads()
        prev = self.prev or heads
        c = rgb(self.p["color"])
        for a, b in zip(prev, heads):
            if abs(b - a) > self.n * 0.5:     # loop wrapped
                a = b
            for i, v in _span(self.n, a, b, 1.3):
                self.put_max(i, c, v)
        self.prev = heads
        return _out(self.R, self.G, self.B)


class TheaterChase(Effect):
    id = "theater-chase"
    name = "Theater Chase"
    category = "Classic"
    description = "Marquee lights marching along over a background color."
    params = (COLOR("#ffb000"), COLOR("#200040", "color2", "Background"),
              SPEED(), Param("spacing", "Spacing", "int", 3, 2, 8, 1))

    def configure(self):
        self.a, self.b = rgb(self.p["color2"]), rgb(self.p["color"])

    def render(self, t, dt):
        self.tick(dt)
        sp = self.p["spacing"]
        off = self.time * 4.0
        out = []
        for i in range(self.n):
            ph = (i - off) % sp
            d = min(ph, sp - ph)
            out.append(_px(*_mix(self.a, self.b, max(0.0, 1 - d))))
        return out


class ColorWipe(Effect):
    id = "color-wipe"
    name = "Color Wipe"
    category = "Classic"
    description = "Palette colors wipe over each other one after another."
    params = (PAL("party"), SPEED(),
              Param("origin", "Origin", "choice", "start",
                    choices=("start", "end", "center", "edges")))

    def configure(self):
        self.stops = [rgb(s) for s in PALETTES[self.p["palette"]]] or [(0,) * 3]
        o = self.p["origin"]
        self.xs = _dirpos(self.pos, {"start": "forward", "end": "reverse",
                                     "center": "outward",
                                     "edges": "inward"}[o])

    def render(self, t, dt):
        self.tick(dt)
        cyc = self.time / 2.5
        k = int(cyc)
        prog = _smooth(min(1.0, (cyc - k) / 0.7))
        st = self.stops
        a, b = st[k % len(st)], st[(k + 1) % len(st)]
        w = 0.12
        e = prog * (1 + w)
        return [_px(*_mix(a, b, max(0.0, min(1.0, (e - x) / w))))
                for x in self.xs]


class Dissolve(Effect):
    id = "dissolve"
    name = "Dissolve"
    category = "Classic"
    description = "Lamps switch to the next palette color in random order."
    params = (PAL("party"), SPEED())

    def configure(self):
        self.stops = [rgb(s) for s in PALETTES[self.p["palette"]]]

    def reset(self):
        n = self.n
        c0 = self.stops[0]
        self.old = [c0] * n
        self.new = [c0] * n
        self.ts = [-9.0] * n
        self.k = 0
        self.queue = []
        self.next_at = 0.0
        self.hold = 0.0

    def render(self, t, dt):
        self.tick(dt)
        now = self.time
        if not self.queue and now >= self.hold:
            self.k += 1
            self.queue = list(range(self.n))
            self.rng.shuffle(self.queue)
            self.next_at = now
        if self.queue:
            rate = self.n / 2.0          # whole strip in 2 s at speed 1
            while self.queue and now >= self.next_at:
                i = self.queue.pop()
                cur = self._color(i, now)
                self.old[i] = cur
                self.new[i] = self.stops[self.k % len(self.stops)]
                self.ts[i] = now
                self.next_at += 1 / rate
            if not self.queue:
                self.hold = now + 1.5
        return [_px(*self._color(i, now)) for i in range(self.n)]

    def _color(self, i, now):
        f = (now - self.ts[i]) / 0.35
        if f >= 1:
            return self.new[i]
        return _mix(self.old[i], self.new[i], _smooth(f))


# ================================================================ Ambient

class ColorClouds(Effect):
    id = "color-clouds"
    name = "Color Clouds"
    category = "Ambient"
    description = "Soft clouds of palette colors slowly morphing."
    params = (PAL("nebula"), SPEED(),
              Param("scale", "Cloud size", "float", 1.0, 0.25, 4, 0.25))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        sc = 2.5 / self.p["scale"]
        n2 = self.noise.n2
        lut = self.lut
        drift = st * 0.015
        out = []
        for x in self.pos:
            u = x * sc
            v = n2(u, st * 0.12) * 0.7 + n2(u * 2.1 + 17, st * 0.2) * 0.3
            c = lut[int((v * 1.6 + drift) * 256) & 255]
            b = 0.7 + 0.3 * n2(u * 1.3 + 50, st * 0.1)
            out.append((int(c[0] * b), int(c[1] * b), int(c[2] * b)))
        return out


class Plasma(Effect):
    id = "plasma"
    name = "Plasma"
    category = "Ambient"
    description = "Interfering sine waves make a flowing plasma of color."
    params = (PAL("vaporwave"), SPEED(), REPEATS)

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        k = TAU * self.p["scale"]
        sin = math.sin
        p1, p2 = st * 0.5, -st * 0.8 + 1.7
        p3 = sin(st * 0.23) * 3
        lut = self.lut
        off = st * 0.03
        return [lut[int(((sin(x * k + p1) + sin(x * k * 2.3 + p2)
                          + sin(x * k * 0.6 + p3)) / 6 + 0.5 + off)
                        * 256) & 255] for x in self.pos]


class SlowFade(Effect):
    id = "slow-fade"
    name = "Color Shift"
    category = "Ambient"
    description = "Gently fades through a palette, optionally as a gradient."
    params = (PAL("sunset"), SPEED(),
              Param("spread", "Spread", "float", 0.3, 0, 1, 0.05))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def render(self, t, dt):
        self.tick(dt)
        off = self.time * 0.025
        sp = self.p["spread"]
        lut = self.lut
        return [lut[int((off + x * sp) * 256) & 255] for x in self.pos]


class PaletteDrift(Effect):
    id = "palette-drift"
    name = "Palette Drift"
    category = "Ambient"
    description = "A palette gradient that slowly sways and breathes."
    params = (PAL("sunset"), SPEED(),
              Param("motion", "Motion", "float", 0.5, 0, 1, 0.05),
              LAYOUT)

    def configure(self):
        self.lut = palette_lut(self.p["palette"], cyclic=False)
        self.xs = _layout_pos(self.pos, self.p["layout"])

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        m = self.p["motion"]
        sway = m * 0.2 * math.sin(st * 0.25)
        n2, lut = self.noise.n2, self.lut
        out = []
        for x in self.xs:
            u = x + sway + m * 0.15 * (n2(x * 2, st * 0.1) - 0.5)
            c = lut[0 if u <= 0 else 255 if u >= 1 else int(u * 255)]
            b = 1 - m * 0.2 * n2(x * 3 + 40, st * 0.15)
            out.append((int(c[0] * b), int(c[1] * b), int(c[2] * b)))
        return out


class LavaLamp(Effect):
    id = "lava-lamp"
    name = "Lava Lamp"
    category = "Ambient"
    description = "Glowing blobs drift, merge and split like a lava lamp."
    params = (PAL("lava"), SPEED(),
              Param("blobs", "Blobs", "int", 3, 1, 8, 1))

    def configure(self):
        self.lut = palette_lut(self.p["palette"], cyclic=False)
        r = random.Random(7)
        self.blob = [(r.uniform(0.12, 0.3) * r.choice((-1, 1)),
                      r.uniform(0, TAU), r.uniform(0.07, 0.12),
                      r.uniform(0.2, 0.5)) for _ in range(self.p["blobs"])]

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        sin, exp = math.sin, math.exp
        bl = [(0.5 + 0.48 * sin(st * w + ph),
               1 / (r * (1 + 0.3 * sin(st * rw + ph))) ** 2)
              for w, ph, r, rw in self.blob]
        lut = self.lut
        out = []
        for x in self.pos:
            f = 0.0
            for c, ir2 in bl:
                d = x - c
                f += exp(-d * d * ir2)
            u = 0.25 + 0.6 * f
            out.append(lut[255 if u >= 1 else int(u * 255)])
        return out


class Spotlights(Effect):
    id = "spotlights"
    name = "Spotlights"
    category = "Ambient"
    description = "Soft colored spotlights gliding past each other."
    params = (PAL("party"), SPEED(),
              Param("count", "Spots", "int", 3, 1, 8, 1))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])
        r = random.Random(11)
        cnt = self.p["count"]
        self.spots = [(r.uniform(0.25, 0.55) * r.choice((-1, 1)),
                       j * TAU / cnt + r.uniform(0, 1), r.uniform(0.07, 0.13))
                      for j in range(cnt)]

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        n = self.n
        lut = self.lut
        bgs = [lut[int((x * 0.5 + st * 0.02) * 256) & 255] for x in self.pos]
        R = [c[0] * 0.1 for c in bgs]
        G = [c[1] * 0.1 for c in bgs]
        B = [c[2] * 0.1 for c in bgs]
        cnt = len(self.spots)
        for j, (w, ph, wd) in enumerate(self.spots):
            c = self.lut[int((j / cnt + st * 0.02) * 256) & 255]
            cx = 0.5 + 0.5 * math.sin(st * w + ph)
            inv = 1 / max(wd, 1.2 / max(1, n - 1))
            for i, x in enumerate(self.pos):
                d = abs(x - cx) * inv
                if d < 1:
                    v = (1 - d * d) ** 2
                    R[i] += c[0] * v
                    G[i] += c[1] * v
                    B[i] += c[2] * v
        return _out(R, G, B)


class Shimmer(Effect):
    id = "shimmer"
    name = "Shimmer"
    category = "Ambient"
    description = "A single color with a gentle living ripple of brightness."
    params = (COLOR("#ff8c3c"), SPEED(),
              Param("depth", "Depth", "float", 0.4, 0, 1, 0.05))

    def configure(self):
        self.c = rgb(self.p["color"])

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        d = self.p["depth"]
        n2 = self.noise.n2
        r, g, b = self.c
        out = []
        for x in self.pos:
            k = 1 - d * (n2(x * 4, st * 0.6) * 0.7
                         + n2(x * 9 + 30, st * 1.3) * 0.3)
            out.append((int(r * k), int(g * k), int(b * k)))
        return out


class Bokeh(Effect):
    id = "bokeh"
    name = "Bokeh"
    category = "Ambient"
    description = "Out-of-focus circles of light fading in and out."
    params = (PAL("pastel"), SPEED(),
              Param("density", "Density", "float", 0.5, 0.1, 1, 0.05))
    warmup = 4.0

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def reset(self):
        self.parts = []

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        rng = self.rng
        for _ in range(_poisson(rng, self.p["density"] * 2.5 * sdt)):
            if len(self.parts) < 24:
                self.parts.append([rng.random(), rng.uniform(0.04, 0.12),
                                   rng.choice(self.lut), 0.0,
                                   rng.uniform(2.5, 6), rng.uniform(-.02, .02)])
        n = self.n
        R, G, B = [0.0] * n, [0.0] * n, [0.0] * n
        minr = 1.5 / max(1, n - 1)
        keep = []
        for pt in self.parts:
            pt[3] += sdt
            pt[0] += pt[5] * sdt
            x0, rad, c, age, life, _ = pt
            if age >= life:
                continue
            keep.append(pt)
            amp = math.sin(math.pi * age / life) ** 2
            rad = max(rad, minr)
            lo = max(0, int((x0 - rad) * (n - 1)))
            hi = min(n - 1, int((x0 + rad) * (n - 1)) + 1)
            for i in range(lo, hi + 1):
                d = (self.pos[i] - x0) / rad
                if -1 < d < 1:
                    v = (1 - d * d) ** 2 * amp
                    R[i] += c[0] * v
                    G[i] += c[1] * v
                    B[i] += c[2] * v
        self.parts = keep
        return _out(R, G, B)


class TVSimulator(Effect):
    id = "tv-simulator"
    name = "TV Simulator"
    category = "Ambient"
    description = "Flickering light spill of a TV playing in the dark."
    params = (SPEED(),)

    def reset(self):
        self.cl = self.cr = self.tl = self.tr = (60.0, 80.0, 120.0)
        self.lvl = self.tlvl = 0.8
        self.scene_t = 0.0
        self.flick_t = 0.0

    def _color(self):
        r = self.rng
        h = r.choice((r.uniform(0.5, 0.7), r.random()))
        s = r.uniform(0.15, 0.8)
        v = r.uniform(0.35, 1.0)
        return tuple(c * 255 for c in colorsys.hsv_to_rgb(h, s, v))

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        self.scene_t -= sdt
        self.flick_t -= sdt
        cut = False
        if self.scene_t <= 0:
            self.scene_t = r.uniform(1.5, 7)
            self.tl, self.tr = self._color(), self._color()
            cut = r.random() < 0.7
        if self.flick_t <= 0:
            self.flick_t = r.uniform(0.08, 0.6)
            self.tlvl = r.uniform(0.45, 1.0)
            if r.random() < 0.25:     # camera pan: small color shift
                self.tl = _mix(self.tl, self._color(), 0.3)
        k = 1 if cut else 1 - math.exp(-sdt * 12)
        self.cl = _mix(self.cl, self.tl, k)
        self.cr = _mix(self.cr, self.tr, k)
        self.lvl += (self.tlvl - self.lvl) * (1 - math.exp(-sdt * 18))
        lv = self.lvl
        return [_px(*(c * lv for c in _mix(self.cl, self.cr, x)))
                for x in self.pos]


# ================================================================= Nature

class Fire(Effect):
    id = "fire"
    name = "Fire"
    category = "Nature"
    description = "Flickering flames licking up from the base."
    params = (PAL("heat"), SPEED(),
              Param("intensity", "Intensity", "float", 0.5, 0, 1, 0.05),
              Param("origin", "Origin", "choice", "both ends",
                    choices=("start", "end", "both ends", "center")))
    warmup = 2.0

    def configure(self):
        self.lut = palette_lut(self.p["palette"], cyclic=False)
        n, o = self.n, self.p["origin"]
        if o in ("start", "end"):
            m = n
            mp = list(range(n)) if o == "start" else list(range(n - 1, -1, -1))
        else:
            m = (n + 1) // 2
            if o == "both ends":
                mp = [min(i, n - 1 - i) for i in range(n)]
            else:
                c = (n - 1) / 2
                mp = [min(m - 1, int(abs(i - c))) for i in range(n)]
        if getattr(self, "m", None) != m:
            self.heat = [0.0] * m
        self.m, self.map = m, mp

    def reset(self):
        self.heat = [0.0] * self.m
        self.acc = 0.0

    def step(self):
        h, m, r = self.heat, self.m, self.rng
        it = self.p["intensity"]
        # cooling scaled so flame height is a fraction of the strip
        cool = (0.35 - 0.25 * it) * 14 / (m + 4)
        for i in range(m):
            h[i] = max(0.0, h[i] - r.random() * cool)
        for i in range(m - 1, 1, -1):
            h[i] = (h[i - 1] * 0.45 + h[i - 2] * 0.4 + h[i] * 0.15)
        if m > 1:
            h[1] = (h[0] * 0.6 + h[1] * 0.4)
        if r.random() < 0.45 + 0.5 * it:
            j = r.randrange(max(1, (m + 5) // 7))
            h[j] = min(1.0, h[j] + r.uniform(0.5, 0.9))

    def render(self, t, dt):
        dt = self.tick(dt)
        self.acc += dt * self.p["speed"]
        steps = 0
        while self.acc >= 1 / 45 and steps < 12:
            self.step()
            self.acc -= 1 / 45
            steps += 1
        self.acc = min(self.acc, 1 / 45)
        h, lut = self.heat, self.lut
        return [lut[min(255, int(h[j] * 235))] for j in self.map]


class Candle(Effect):
    id = "candle"
    name = "Candle"
    category = "Nature"
    description = "Warm candlelight with natural flicker and the odd draft."
    params = (COLOR("#ff8a2a"), SPEED(),
              Param("flicker", "Flicker", "float", 0.5, 0, 1, 0.05))

    def configure(self):
        self.c = rgb(self.p["color"])

    def reset(self):
        self.gust = 0.0
        self.gust_t = 0.0

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        st = self.time
        fl = self.p["flicker"]
        nz = self.noise
        r = self.rng
        if self.gust <= 0 and r.random() < 0.25 * sdt:
            self.gust_t = self.gust = r.uniform(0.4, 1.2)
        g = 0.0
        if self.gust > 0:
            self.gust -= sdt
            ph = 1 - self.gust / self.gust_t
            g = math.sin(math.pi * ph) * (0.5 + 0.5 * math.sin(st * 45))
        base = 1 - fl * (0.35 * nz.n1(st * 2.5) + 0.25 * nz.n1(st * 9 + 40)
                         + 0.35 * g)
        cr, cg, cb = self.c
        out = []
        for x in self.pos:
            L = base * (1 - fl * 0.25 * nz.n2(x * 3, st * 1.5))
            L = max(0.05, L)
            out.append(_px(cr * L, cg * L ** 1.4, cb * L ** 1.8))
        return out


class Ocean(Effect):
    id = "ocean"
    name = "Ocean"
    category = "Nature"
    description = "Layered rolling waves of blue with drifting whitecaps."
    params = (PAL("ocean"), SPEED())

    def configure(self):
        self.lut = palette_lut(self.p["palette"], cyclic=False)

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        sin = math.sin
        lut = self.lut
        waves = ((1.3, 0.11, 0.35, 0.0), (2.7, -0.17, 0.25, 1.3),
                 (0.6, 0.05, 0.3, 2.1), (4.9, 0.31, 0.1, 0.7))
        ph = [(TAU * f, TAU * s * st + o, a) for f, s, a, o in waves]
        swell = 0.85 + 0.15 * sin(st * 0.3)
        out = []
        for x in self.pos:
            s = 0.0
            for k, p, a in ph:
                s += a * sin(x * k - p)
            u = 0.45 + 0.42 * s * swell
            c = lut[0 if u <= 0 else 255 if u >= 1 else int(u * 255)]
            if s > 0.55:
                w = ((s - 0.55) / 0.45) ** 2 * 140
                out.append(_px(c[0] + w, c[1] + w, c[2] + w))
            else:
                out.append(c)
        return out


class Aurora(Effect):
    id = "aurora"
    name = "Aurora"
    category = "Nature"
    description = "Northern-light curtains rippling across a night sky."
    params = (PAL("aurora"), SPEED(),
              Param("contrast", "Contrast", "float", 0.7, 0, 1, 0.05))

    def configure(self):
        self.lut = palette_lut(self.p["palette"], cyclic=False)

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        n2, lut = self.noise.n2, self.lut
        ct = self.p["contrast"]
        out = []
        for x in self.pos:
            curtain = (n2(x * 3 + st * 0.05, st * 0.15) * 0.65
                       + n2(x * 9 + 13, st * 0.4) * 0.35)
            v = _smooth((curtain - 0.32) / 0.36)
            b = 1 - ct + ct * v
            u = n2(x * 1.3 + 100, st * 0.06) * 1.2 - 0.25 + (1 - v) * 0.15
            c = lut[0 if u <= 0 else 255 if u >= 1 else int(u * 255)]
            out.append((int(c[0] * b), int(c[1] * b), int(c[2] * b)))
        return out


class Rain(Effect):
    id = "rain"
    name = "Rain"
    category = "Nature"
    description = "Raindrops streaking along the strip over a stormy glow."
    params = (COLOR("#4f8cff"), SPEED(),
              Param("density", "Density", "float", 0.5, 0.1, 1, 0.05),
              Param("direction", "Direction", "choice", "forward",
                    choices=("forward", "reverse")))
    warmup = 2.0

    def configure(self):
        self.c = rgb(self.p["color"])

    def reset(self):
        self.drops = []

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        for _ in range(_poisson(r, self.p["density"] * 4 * sdt)):
            self.drops.append([-0.05, r.uniform(0.5, 1.1),
                               r.uniform(0.06, 0.16), r.uniform(0.5, 1)])
        n = self.n
        c = self.c
        R = [c[0] * 0.06] * n
        G = [c[1] * 0.06] * n
        B = [c[2] * 0.06] * n
        rev = self.p["direction"] == "reverse"
        m = max(1, n - 1)
        keep = []
        for d in self.drops:
            d[0] += d[1] * sdt
            p, _, tail, a = d
            if p - tail > 1.05:
                continue
            keep.append(d)
            lo = max(0, int((p - tail) * m))
            hi = min(n - 1, int(p * m) + 1)
            for i in range(lo, hi + 1):
                x = i / m
                k = (p - x) / tail
                if -1 / (tail * m) < k < 1:
                    v = (1 - max(0.0, k)) ** 2 * a
                    if k < 0:               # anti-aliased head
                        v = a * (1 + k * tail * m)
                    j = n - 1 - i if rev else i
                    R[j] += c[0] * v
                    G[j] += c[1] * v
                    B[j] += c[2] * v + 60 * v
        self.drops = keep
        return _out(R, G, B)


class Lightning(Effect):
    id = "lightning"
    name = "Lightning Storm"
    category = "Nature"
    description = "A dark stormy sky lit by sudden lightning strikes."
    params = (COLOR("#d0dcff"), COLOR("#080c22", "background", "Sky"),
              SPEED(label="Frequency"))

    def configure(self):
        self.c = rgb(self.p["color"])
        self.bg = rgb(self.p["background"])

    def reset(self):
        self.wait = 0.5
        self.flashes = []     # [start, dur, amp]
        self.clock = 0.0
        self.c0 = 0.5
        self.w = 0.3
        self.glow = 0.0

    def render(self, t, dt):
        dt = self.tick(dt)
        r = self.rng
        self.clock += dt
        self.wait -= dt * self.p["speed"]
        if self.wait <= 0:
            self.wait = r.expovariate(1 / 3.5) + 0.4
            self.c0, self.w = r.random(), r.uniform(0.2, 0.7)
            s = self.clock
            for _ in range(r.randint(1, 4)):
                self.flashes.append([s, r.uniform(0.04, 0.1),
                                     r.uniform(0.5, 1.0)])
                s += r.uniform(0.06, 0.2)
        amp = 0.0
        keep = []
        for f in self.flashes:
            age = self.clock - f[0]
            if age > f[1] + 0.4:
                continue
            keep.append(f)
            if age >= 0:
                a = f[2] if age < f[1] else f[2] * math.exp(-(age - f[1]) / .06)
                amp = max(amp, a)
        self.flashes = keep
        self.glow = max(amp * 0.25, self.glow * math.exp(-dt / 0.6))
        bg, c = self.bg, self.c
        out = []
        for x in self.pos:
            d = abs(x - self.c0) / self.w
            prof = (1 - d * d) if d < 1 else 0.0
            v = amp * prof + self.glow
            nb = 1 + 0.4 * self.noise.n2(x * 3, self.clock * 0.2)
            out.append(_px(bg[0] * nb + c[0] * v, bg[1] * nb + c[1] * v,
                           bg[2] * nb + c[2] * v))
        return out


class Twinkle(Effect):
    id = "twinkle"
    name = "Twinkle"
    category = "Nature"
    description = "Fairy lights twinkling gently on and off."
    params = (PAL("candle-warm"), SPEED(),
              Param("density", "Density", "float", 0.5, 0.1, 1, 0.05),
              Param("background", "Background", "float", 0.05, 0, 0.3, 0.01))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def reset(self):
        r = self.rng
        self.seed = r.randrange(1 << 30)
        self.lamp = [(1 / r.uniform(1.5, 4.0), r.random())
                     for _ in range(self.n)]

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        dens = self.p["density"]
        bg = self.p["background"]
        lut, seed = self.lut, self.seed
        out = []
        for i, (rate, ph) in enumerate(self.lamp):
            u = st * rate + ph
            cyc = int(u)
            f = u - cyc
            h = _hash(i, cyc, seed)
            c = lut[int(_hash(i, cyc, seed + 1) * 255)]
            if h < dens:
                v = f / 0.25 if f < 0.25 else ((1 - f) / 0.75) ** 2
                v = _smooth(v)
            else:
                v = 0.0
            v = bg + (1 - bg) * v
            out.append((int(c[0] * v), int(c[1] * v), int(c[2] * v)))
        return out


class Fireflies(Effect):
    id = "fireflies"
    name = "Fireflies"
    category = "Nature"
    description = "Fireflies wandering and glowing on a summer night."
    params = (COLOR("#c8ff3c"), COLOR("#010601", "background", "Night"),
              SPEED(), Param("count", "Fireflies", "int", 6, 1, 20, 1))
    warmup = 3.0

    def configure(self):
        self.c = rgb(self.p["color"])
        self.bg = rgb(self.p["background"])
        r = self.rng
        cur = getattr(self, "flies", [])
        while len(cur) < self.p["count"]:
            cur.append([r.random(), 0.0, 0.0, r.uniform(0, 3), 1.0])
        self.flies = cur[:self.p["count"]]

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        n = self.n
        R, G, B = ([float(self.bg[0])] * n, [float(self.bg[1])] * n,
                   [float(self.bg[2])] * n)
        width = max(1.2, 0.025 * n)
        for f in self.flies:
            # random-walk velocity, damped; reflect at the ends
            f[1] += r.gauss(0, 0.06) * math.sqrt(sdt) if sdt else 0
            f[1] *= math.exp(-sdt * 0.8)
            f[0] += f[1] * sdt
            if f[0] < 0 or f[0] > 1:
                f[0] = min(1.0, max(0.0, f[0]))
                f[1] = -f[1]
            f[2] += sdt
            if f[2] >= f[3]:             # start a new glow
                f[2] = -r.uniform(0.8, 1.6)
                f[4] = -f[2]
                f[3] = r.uniform(0.8, 3.5)
            if f[2] < 0:
                a = math.sin(math.pi * (1 + f[2] / f[4])) ** 2
                cx = f[0] * (n - 1)
                lo, hi = max(0, int(cx - width)), min(n - 1, int(cx + width) + 1)
                for i in range(lo, hi + 1):
                    d = abs(i - cx) / width
                    if d < 1:
                        v = a * (1 - d * d)
                        R[i] += self.c[0] * v
                        G[i] += self.c[1] * v
                        B[i] += self.c[2] * v
        return _out(R, G, B)


class Snowfall(Effect):
    id = "snowfall"
    name = "Snowfall"
    category = "Nature"
    description = "Snowflakes drifting and glinting over a cold winter sky."
    params = (COLOR("#0a1838", "background", "Sky"), SPEED(),
              Param("density", "Density", "float", 0.5, 0.1, 1, 0.05))
    warmup = 4.0

    def configure(self):
        self.bg = rgb(self.p["background"])

    def reset(self):
        self.flakes = []

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        n = self.n
        for _ in range(_poisson(r, self.p["density"] * (2 + n * 0.08) * sdt)):
            self.flakes.append([r.random(), r.uniform(0.01, 0.04),
                                0.0, r.uniform(3, 7), r.uniform(0.5, 1),
                                r.uniform(0, TAU)])
        bg = self.bg
        R, G, B = ([float(bg[0])] * n, [float(bg[1])] * n, [float(bg[2])] * n)
        keep = []
        m = max(1, n - 1)
        for f in self.flakes:
            f[2] += sdt
            f[0] += f[1] * sdt
            if f[2] >= f[3] or f[0] > 1.02:
                continue
            keep.append(f)
            a = f[4] * math.sin(math.pi * f[2] / f[3])
            a *= 0.75 + 0.25 * math.sin(f[5] + f[2] * 5)
            cx = (f[0] + 0.01 * math.sin(f[5] + f[2] * 1.5)) * m
            for i, v in _span(n, cx, cx, 1.2):
                k = v * a
                R[i] += 235 * k
                G[i] += 245 * k
                B[i] += 255 * k
        self.flakes = keep
        return _out(R, G, B)


class Sunrise(Effect):
    id = "sunrise"
    name = "Sunrise"
    category = "Nature"
    description = "A slow sunrise (or sunset) glow from night to daylight."
    params = (Param("duration", "Duration (min)", "float", 10, 0.5, 60, 0.5),
              Param("mode", "Mode", "choice", "sunrise",
                    choices=("sunrise", "sunset")))

    def configure(self):
        self.lut = palette_lut("daybreak", cyclic=False)

    def render(self, t, dt):
        self.tick(dt)
        p = min(1.0, self.elapsed / (self.p["duration"] * 60))
        if self.p["mode"] == "sunset":
            p = 1 - p
        lut = self.lut
        out = []
        for x in self.pos:
            u = p * 1.3 - 0.3 * abs(2 * x - 1)
            out.append(lut[0 if u <= 0 else 255 if u >= 1 else int(u * 255)])
        return out


# ============================================================== Energetic

class Confetti(_Trail):
    id = "confetti"
    name = "Confetti"
    category = "Energetic"
    description = "Random speckles of palette colors popping and fading."
    params = (PAL("party"), SPEED(),
              Param("fade", "Fade time", "float", 0.5, 0.1, 1, 0.05))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        self.fade(math.exp(-sdt / (0.15 + self.p["fade"] * 1.2)))
        r = self.rng
        for _ in range(_poisson(r, (1.5 + self.n * 0.35) * sdt)):
            i = r.randrange(self.n)
            c = self.lut[r.randrange(256)]
            self.R[i], self.G[i], self.B[i] = map(float, c)
        return _out(self.R, self.G, self.B)


class Juggle(_Trail):
    id = "juggle"
    name = "Juggle"
    category = "Energetic"
    description = "Colored dots weaving back and forth with glowing trails."
    params = (PAL("rainbow"), SPEED(),
              Param("count", "Dots", "int", 5, 1, 8, 1),
              Param("trail", "Trail", "float", 0.4, 0.05, 1, 0.05))

    def reset(self):
        super().reset()
        self.prev = None

    def render(self, t, dt):
        dt = self.tick(dt)
        st = self.time
        self.fade(math.exp(-dt * self.p["speed"] / (self.p["trail"] * 0.5)))
        lut = palette_lut(self.p["palette"])
        cnt = self.p["count"]
        m = self.n - 1
        heads = [(0.5 + 0.5 * math.sin(st * (0.6 + j * 0.21) + j * 1.7)) * m
                 for j in range(cnt)]
        prev = self.prev if self.prev and len(self.prev) == cnt else heads
        for j, (a, b) in enumerate(zip(prev, heads)):
            c = lut[int((j / cnt + st * 0.02) * 256) & 255]
            for i, v in _span(self.n, a, b):
                self.put_max(i, c, v)
        self.prev = heads
        return _out(self.R, self.G, self.B)


class BeatPulse(Effect):
    id = "bpm"
    name = "Beat Pulse"
    category = "Energetic"
    description = "Palette stripes pulsing to a steady beat."
    params = (PAL("party"), Param("bpm", "BPM", "int", 120, 60, 180, 1))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def render(self, t, dt):
        self.tick(dt)
        beats = self.elapsed * self.p["bpm"] / 60
        lut = self.lut
        exp = math.exp
        out = []
        for x in self.pos:
            b = beats - abs(2 * x - 1) * 0.35
            f = b - math.floor(b)
            v = 0.3 + 0.7 * exp(-f * 4)
            c = lut[int((x * 1.5 + beats * 0.1) * 256) & 255]
            out.append((int(c[0] * v), int(c[1] * v), int(c[2] * v)))
        return out


class Sinelon(_Trail):
    id = "sinelon"
    name = "Sinelon"
    category = "Energetic"
    description = "A single dot swinging like a pendulum, slowly changing hue."
    params = (PAL("rainbow"), SPEED(),
              Param("trail", "Trail", "float", 0.5, 0.05, 1, 0.05))

    def reset(self):
        super().reset()
        self.prev = None

    def render(self, t, dt):
        dt = self.tick(dt)
        st = self.time
        self.fade(math.exp(-dt * self.p["speed"] / (self.p["trail"] * 0.6)))
        h = (0.5 + 0.5 * math.sin(st * 1.4)) * (self.n - 1)
        c = palette_lut(self.p["palette"])[int(st * 0.04 * 256) & 255]
        for i, v in _span(self.n, self.prev if self.prev is not None else h,
                          h):
            self.put_max(i, c, v)
        self.prev = h
        return _out(self.R, self.G, self.B)


class Meteor(Effect):
    id = "meteor"
    name = "Meteor"
    category = "Energetic"
    description = "A meteor shooting along the strip leaving a sparkling trail."
    params = (COLOR("#60a0ff"), SPEED(),
              Param("trail", "Trail", "float", 0.5, 0.1, 1, 0.05))

    def configure(self):
        self.c = rgb(self.p["color"])

    def reset(self):
        self.lvl = [0.0] * self.n
        self.prev = None

    def render(self, t, dt):
        dt = self.tick(dt)
        n = self.n
        sdt = dt * self.p["speed"]
        tau = 0.1 + self.p["trail"] * 0.7
        r = self.rng
        lvl = self.lvl
        for i in range(n):
            if lvl[i] > 0.003:
                lvl[i] *= math.exp(-sdt / tau * r.uniform(0.3, 1.7))
        span = n + n * 0.6 + 4               # run + pause before restart
        h = (self.time * (n / 1.4)) % span - 2
        if self.prev is not None and h >= self.prev:
            for i, v in _span(n, self.prev, h, 1.5):
                lvl[i] = max(lvl[i], v)
        self.prev = h
        c = self.c
        out = []
        for i in range(n):
            v = lvl[i]
            w = max(0.0, 1 - abs(i - h)) * 0.6      # white-hot core
            out.append(_px(c[0] * v + (255 - c[0]) * w,
                           c[1] * v + (255 - c[1]) * w,
                           c[2] * v + (255 - c[2]) * w))
        return out


class Fireworks(_Trail):
    id = "fireworks"
    name = "Fireworks"
    category = "Energetic"
    description = "Rockets launch and burst into showers of colored sparks."
    params = (PAL("party"), SPEED(),
              Param("density", "Launches", "float", 0.5, 0.1, 1, 0.05))
    warmup = 1.5

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def reset(self):
        super().reset()
        self.rockets = []
        self.sparks = []

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        n, m = self.n, max(1, self.n - 1)
        self.fade(math.exp(-sdt / 0.08))
        if r.random() < self.p["density"] * 1.6 * sdt and len(self.rockets) < 3:
            start = r.choice((0.0, 1.0))
            self.rockets.append([start, r.uniform(0.25, 0.75), 0.0,
                                 r.uniform(0.5, 0.9)])
        keep = []
        for rk in self.rockets:
            f0 = min(1.0, rk[2] / rk[3])
            rk[2] += sdt
            f = min(1.0, rk[2] / rk[3])
            e = 1 - (1 - f) ** 2
            p = rk[0] + (rk[1] - rk[0]) * e
            p0 = rk[0] + (rk[1] - rk[0]) * (1 - (1 - f0) ** 2)
            for i, v in _span(n, p0 * m, p * m, 1.0):
                self.put_max(i, (255, 160, 60), v * 0.6)
            if f >= 1:
                c = self.lut[r.randrange(256)]
                for _ in range(r.randint(10, 22)):
                    sc = (255, 255, 255) if r.random() < 0.2 else c
                    self.sparks.append([p, r.uniform(-0.5, 0.5), 0.0,
                                        r.uniform(0.7, 1.6), sc])
                self.sparks.append([p, 0.0, 0.0, 0.25, (255, 255, 255)])
            else:
                keep.append(rk)
        self.rockets = keep
        keep = []
        drag = math.exp(-sdt * 2.2)
        for s in self.sparks:
            s[2] += sdt
            if s[2] >= s[3]:
                continue
            keep.append(s)
            s[1] *= drag
            s[0] += s[1] * sdt
            a = (1 - s[2] / s[3]) ** 2
            if s[2] > s[3] * 0.6 and r.random() < 0.4:
                a *= 0.3                    # crackle as it dies
            x = s[0] * m
            for i, v in _span(n, x, x, 1.0):
                self.put_max(i, s[4], v * a)
        self.sparks = keep
        return _out(self.R, self.G, self.B)


class BouncingBalls(_Trail):
    id = "bouncing-balls"
    name = "Bouncing Balls"
    category = "Energetic"
    description = "Balls bouncing under gravity from one end of the strip."
    params = (PAL("party"), SPEED(),
              Param("count", "Balls", "int", 3, 1, 6, 1))

    def configure(self):
        self.lut = palette_lut(self.p["palette"])
        r = self.rng
        cur = getattr(self, "balls", [])
        while len(cur) < self.p["count"]:
            cur.append([0.0, math.sqrt(2 * 2.5 * r.uniform(0.5, 1.0)),
                        r.random()])
        self.balls = cur[:self.p["count"]]

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        g = 2.5
        r = self.rng
        n, m = self.n, max(1, self.n - 1)
        self.fade(math.exp(-sdt / 0.06))
        steps = max(1, int(sdt / 0.01) + 1)
        h_dt = sdt / steps
        cnt = len(self.balls)
        for j, b in enumerate(self.balls):
            x0 = min(1.0, b[0]) * m
            for _ in range(steps):
                b[1] -= g * h_dt
                b[0] += b[1] * h_dt
                if b[0] < 0:
                    b[0] = -b[0]
                    b[1] = -b[1] * 0.86
                    if b[1] < 0.6:
                        b[1] = math.sqrt(2 * g * r.uniform(0.55, 1.0))
            c = self.lut[int((j / cnt + b[2] * 0.15) * 256) & 255]
            x = min(1.0, b[0]) * m
            if abs(x - x0) > m * 0.3:
                x0 = x
            for i, v in _span(n, x0, x, 1.3):
                self.put_max(i, c, v)
        return _out(self.R, self.G, self.B)


class Ripple(Effect):
    id = "ripple"
    name = "Ripples"
    category = "Energetic"
    description = "Drops land at random spots and send out colored rings."
    params = (PAL("party"), SPEED(),
              Param("density", "Density", "float", 0.5, 0.1, 1, 0.05))
    warmup = 1.5

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def reset(self):
        self.rip = []

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        r = self.rng
        for _ in range(_poisson(r, self.p["density"] * 1.6 * sdt)):
            if len(self.rip) < 10:
                self.rip.append([r.random(), 0.0, r.uniform(1.2, 2.2),
                                 self.lut[r.randrange(256)]])
        n = self.n
        R, G, B = [0.0] * n, [0.0] * n, [0.0] * n
        w = max(0.03, 1.2 / max(1, n - 1))
        keep = []
        for rp in self.rip:
            rp[1] += sdt
            c0, age, life, c = rp
            if age >= life:
                continue
            keep.append(rp)
            rad = age * 0.3
            a = (1 - age / life) ** 1.5
            for i, x in enumerate(self.pos):
                d = (abs(x - c0) - rad) / w
                if -2.5 < d < 2.5:
                    v = math.exp(-d * d) * a
                    if age < 0.15:
                        v = max(v, (1 - age / 0.15) *
                                max(0.0, 1 - abs(x - c0) / w / 2))
                    R[i] += c[0] * v
                    G[i] += c[1] * v
                    B[i] += c[2] * v
        self.rip = keep
        return _out(R, G, B)


class Pride(Effect):
    id = "pride"
    name = "Pride"
    category = "Energetic"
    description = "Ever-changing rainbow with rolling waves of brightness."
    params = (SPEED(),)

    def render(self, t, dt):
        self.tick(dt)
        st = self.time
        sin = math.sin
        base = st * 0.04
        spread = 0.35 + 0.3 * sin(st * 0.13)
        freq = 1.5 + sin(st * 0.07)
        sat = 0.88 + 0.12 * sin(st * 0.11)
        ph = st * 0.5
        out = []
        for x in self.pos:
            r, g, b = _hue(base + x * spread, sat)
            v = 0.6 + 0.4 * sin(TAU * (x * freq - ph))
            out.append(_px(r * v, g * v, b * v))
        return out


class Sparkle(Effect):
    id = "sparkle"
    name = "Sparkle"
    category = "Energetic"
    description = "A base color with glittering sparkles popping on top."
    params = (COLOR("#2a1890"), COLOR("#ffffff", "color2", "Sparkle"),
              SPEED(), Param("density", "Density", "float", 0.4, 0.05, 1,
                             0.05))

    def configure(self):
        self.a, self.b = rgb(self.p["color"]), rgb(self.p["color2"])

    def reset(self):
        self.lvl = [0.0] * self.n

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        k = math.exp(-sdt / 0.09)
        lvl = self.lvl
        for i in range(self.n):
            lvl[i] *= k
        r = self.rng
        for _ in range(_poisson(r, self.p["density"] * (1 + self.n * 0.4)
                                * sdt)):
            lvl[r.randrange(self.n)] = 1.0
        a, b = self.a, self.b
        return [_px(*_mix(a, b, v)) for v in lvl]


class Heartbeat(Effect):
    id = "heartbeat"
    name = "Heartbeat"
    category = "Energetic"
    description = "A lub-dub double pulse spreading from the center."
    params = (COLOR("#ff1030"), Param("bpm", "BPM", "int", 70, 40, 160, 1),
              Param("background", "Background", "float", 0.1, 0, 0.5, 0.01))

    def configure(self):
        self.c = rgb(self.p["color"])

    def render(self, t, dt):
        self.tick(dt)
        beats = self.elapsed * self.p["bpm"] / 60
        bg = self.p["background"]
        exp = math.exp
        r, g, b = self.c
        out = []
        for x in self.pos:
            u = beats - abs(2 * x - 1) * 0.06
            f = u - math.floor(u)
            e = max(exp(-((f - 0.04) / 0.05) ** 2),
                    0.65 * exp(-((f - 0.25) / 0.06) ** 2))
            v = bg + (1 - bg) * e
            out.append((int(r * v), int(g * v), int(b * v)))
        return out


class Stacker(Effect):
    id = "stacker"
    name = "Stacker"
    category = "Energetic"
    description = "Colored blocks slide in and stack up until the strip is full."
    params = (PAL("party"), SPEED())

    def configure(self):
        self.lut = palette_lut(self.p["palette"])

    def reset(self):
        self.stack = []     # colors, lamp n-1 first
        self.block = None
        self.clear = -1.0

    def _new_block(self):
        r = self.rng
        ln = max(1, round(self.n * r.uniform(0.03, 0.09)))
        self.block = [-float(ln), ln, self.lut[r.randrange(256)]]

    def render(self, t, dt):
        dt = self.tick(dt)
        sdt = dt * self.p["speed"]
        n = self.n
        fade = 1.0
        if self.clear >= 0:
            self.clear += sdt
            fade = max(0.0, 1 - self.clear / 0.8)
            if self.clear >= 1.0:
                self.reset()
        elif self.block is None:
            self._new_block()
        out = [(0.0, 0.0, 0.0)] * n
        for k, c in enumerate(self.stack):
            out[n - 1 - k] = c
        if self.block and self.clear < 0:
            bl = self.block
            bl[0] += sdt * (n / 1.6 + 4)
            top = n - len(self.stack)       # first free index from the end
            if bl[0] + bl[1] >= top:
                for _ in range(min(bl[1], top)):
                    self.stack.append(bl[2])
                self.block = None
                if len(self.stack) >= n:
                    self.clear = 0.0
                for k, c in enumerate(self.stack[:n]):
                    out[n - 1 - k] = c
            else:
                p = bl[0]
                for i in range(max(0, int(p) - 1),
                               min(n, int(p + bl[1]) + 2)):
                    cov = max(0.0, min(i + 1, p + bl[1]) - max(i, p))
                    if cov > 0:
                        c = bl[2]
                        out[i] = (c[0] * cov, c[1] * cov, c[2] * cov)
        return [_px(c[0] * fade, c[1] * fade, c[2] * fade) for c in out]


# ================================================================= Scenes

class _Scene(Effect):
    category = "Scenes"
    animated = False
    palette = ""
    params = (LAYOUT,)

    def configure(self):
        lut = palette_lut(self.palette, cyclic=False)
        self.out = [lut[min(255, int(x * 255 + 0.5))]
                    for x in _layout_pos(self.pos, self.p["layout"])]

    def render(self, t, dt):
        return list(self.out)


SCENES = (
    ("sunset", "Sunset", "Dusky violet through crimson into gold."),
    ("golden-hour", "Golden Hour", "Warm amber light of late afternoon."),
    ("ocean", "Ocean", "Deep sea blue rising to bright surf."),
    ("tropical", "Tropical", "Turquoise lagoon meeting a mango sky."),
    ("aurora", "Aurora", "Polar green fading into violet."),
    ("nebula", "Nebula", "Cosmic purple, magenta and blue."),
    ("midnight", "Midnight", "Deep navy into electric indigo."),
    ("cyberpunk", "Cyberpunk", "Hot pink and violet against neon cyan."),
    ("synthwave", "Synthwave", "Retro purple, pink and sunset yellow."),
    ("vaporwave", "Vaporwave", "Pastel pink, violet, cyan and mint."),
    ("neon", "Neon", "Punchy neon sign colors."),
    ("forest", "Forest", "Deep greens with a touch of sunlight."),
    ("emerald", "Emerald", "Rich jewel greens to aqua."),
    ("candle-warm", "Candle Warm", "Cozy, deep warm orange glow."),
    ("ice", "Ice", "Frosty whites and glacier blues."),
    ("lava", "Lava", "Smouldering dark red to molten yellow."),
    ("desert", "Desert", "Sandstone, terracotta and dune gold."),
    ("autumn", "Autumn", "Maple red, pumpkin and amber leaves."),
    ("cherry-blossom", "Cherry Blossom", "Soft sakura pinks."),
    ("lavender", "Lavender", "Calm purple lavender fields."),
    ("rose-gold", "Rose Gold", "Muted rose and warm peach."),
    ("pastel", "Pastel", "Soft candy colors."),
)

for _pid, _title, _desc in SCENES:
    _cls = type("Scene_" + _pid.replace("-", "_"), (_Scene,), dict(
        id="scene-" + _pid, name=_title, description=_desc, palette=_pid))
    globals()[_cls.__name__] = _cls


# --------------------------------------------------------------- registry

def _all_subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _all_subclasses(sub)


def _build_registry():
    found = [c for c in _all_subclasses(Effect) if c.id]
    order = {c: i for i, c in enumerate(CATEGORIES)}
    found.sort(key=lambda c: (order.get(c.category, 99), c.name.lower()))
    reg = {}
    for c in found:
        if c.id in reg:
            raise RuntimeError(f"duplicate effect id {c.id}")
        reg[c.id] = c
    return reg


EFFECTS: dict[str, type[Effect]] = _build_registry()


def by_category():
    """{category: [effect classes]} in display order."""
    out = {}
    for c in EFFECTS.values():
        out.setdefault(c.category, []).append(c)
    return out


def create(effect_id, n, params=None, seed=None) -> Effect:
    try:
        cls = EFFECTS[effect_id]
    except KeyError:
        raise ValueError(f"unknown effect {effect_id!r}") from None
    return cls(n, params or {}, seed=seed)
