"""Map the monitor's physically scattered lamps onto a 1D path for effects.

The Evnia's lamp ids don't follow the light's shape: ids jump between the
left and right edge bars, the top row and the centre column. Effects render
a 1D strip; a layout decides which physical lamp shows which strip position.
"""
import math

# Lamp positions (x, y) in micrometres as reported by the 27M2N8500, used for
# the preview when the monitor isn't connected.
EVNIA_27M2N8500 = [
    (54937, 70220), (554372, 70220), (54614, 254576), (554508, 254576),
    (54614, 115118), (554508, 115118), (54614, 208082), (554508, 208082),
    (54614, 161597), (554508, 161597), (103043, 70220), (506266, 70220),
    (152879, 70220), (456426, 70220), (284655, 285508), (202636, 70220),
    (406672, 70220), (284655, 75047), (252373, 70220), (356933, 70220),
    (284655, 271228), (284655, 89326), (284655, 256948), (284655, 103606),
    (284655, 243576), (284655, 119011), (284655, 229131), (284655, 133456),
    (284655, 214686), (284655, 147901),
]
DEFAULT_BOUNDS = (609310, 357700)

LAYOUTS = {
    "around": "Around the edge",
    "horizontal": "Left to right",
    "vertical": "Top to bottom",
    "mirror": "Mirrored from centre",
    "id": "Lamp order",
}


def read_positions(la):
    """[(x, y)] for every lamp of a connected LampArray.

    The 27M2N8500's firmware stops accepting colour updates on a connection
    after its lamp attributes have been read, so for that model the known
    positions are used without asking. Other models are queried, and then
    the connection is reopened and autonomous mode toggled, which made the
    27M2N8500 accept updates again in testing.
    """
    if la.count == len(EVNIA_27M2N8500):
        return list(EVNIA_27M2N8500)
    out = []
    for i in range(la.count):
        lamp = la.lamp(i)
        out.append((lamp["x_um"], lamp["y_um"]))
    la.reopen()
    la.autonomous(True)
    return out


def order(positions, mode="around"):
    """Lamp ids sorted along the layout's path (strip index -> lamp id)."""
    ids = list(range(len(positions)))
    if not positions or mode == "id":
        return ids
    xs = [p[0] for p in positions]
    ys = [p[1] for p in positions]
    cx = (min(xs) + max(xs)) / 2
    span = max(1, max(xs) - min(xs), max(ys) - min(ys))
    if mode == "horizontal":
        return sorted(ids, key=lambda i: (round(xs[i] / span, 3), ys[i]))
    if mode == "vertical":
        return sorted(ids, key=lambda i: (round(ys[i] / span, 3), xs[i]))
    if mode == "mirror":
        return sorted(ids, key=lambda i: (round(abs(xs[i] - cx) / span, 3),
                                          ys[i], xs[i]))
    # around: sweep an angle from a point below the bottom centre, so the
    # left edge runs bottom->top, the top row left->right, the right edge
    # top->bottom, and a centre column falls in the middle, top first.
    # Lamps away from the side edges are projected onto the top line, so a
    # centre column shares one angle and is walked top to bottom.
    oy = max(ys) + span * 0.5
    top, x0, x1 = min(ys), min(xs), max(xs)
    edge = (x1 - x0) * 0.05

    def key(i):
        on_edge = xs[i] - x0 <= edge or x1 - xs[i] <= edge
        y = ys[i] if on_edge else top
        a = math.atan2(oy - y, xs[i] - cx)  # pi at left, 0 at right
        return (-round(a, 4), ys[i])
    return sorted(ids, key=key)


def place(strip, path):
    """Put strip colours onto lamps: strip[k] goes to lamp path[k]."""
    out = [(0, 0, 0)] * len(path)
    for k, lamp_id in enumerate(path):
        out[lamp_id] = strip[k]
    return out
