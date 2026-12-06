"""Philips Evnia Ambiglow over HID LampArray (usage page 0x59) via hidraw.

Shared by the CLI (evnia-ambiglow) and the GUI (evnia-ambiglow-gui).
"""
import colorsys
import fcntl
import glob
import math
import os
import struct

VID, PID = 0x0CF2, 0xB207

# Feature report IDs (from the device's report descriptor)
R_ARRAY_ATTR = 1   # LampArrayAttributesReport
R_LAMP_REQ = 2     # LampAttributesRequestReport
R_LAMP_RESP = 3    # LampAttributesResponseReport
R_MULTI = 4        # LampMultiUpdateReport (8 lamps)
R_RANGE = 5        # LampRangeUpdateReport
R_CONTROL = 6      # LampArrayControlReport (autonomous mode)

SIZES = {R_ARRAY_ATTR: 23, R_LAMP_REQ: 3, R_LAMP_RESP: 29,
         R_MULTI: 51, R_RANGE: 10, R_CONTROL: 2}
UPDATE_COMPLETE = 0x01
MULTI_MAX = 8

NAMED_COLORS = {
    "red": "ff0000", "green": "00ff00", "blue": "0000ff", "white": "ffffff",
    "warm": "ff8c3c", "purple": "8000ff", "cyan": "00ffff",
    "magenta": "ff00ff", "yellow": "ffc800", "orange": "ff5000",
    "off": "000000", "black": "000000",
}


class DeviceError(Exception):
    pass


def _ioc(nr, size):
    return (3 << 30) | (size << 16) | (ord("H") << 8) | nr


def find_hidraw():
    want = f"HID_ID=0003:{VID:08X}:{PID:08X}"
    for path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(path, "device/uevent")) as f:
                if want in f.read():
                    return "/dev/" + os.path.basename(path)
        except OSError:
            pass
    return None


class LampArray:
    def __init__(self, dev=None):
        dev = dev or find_hidraw()
        if not dev:
            raise DeviceError("Evnia lighting controller (0cf2:b207) not found.")
        try:
            self.fd = os.open(dev, os.O_RDWR)
        except PermissionError:
            raise DeviceError(f"No permission for {dev}. Install the udev "
                              "rule (see README) and replug/reboot.")
        self.dev = dev
        self.path = None  # optional strip index -> lamp id map (lamplayout)
        a = self.attributes()
        self.count = a["lamp_count"]
        self.min_interval = a["min_update_interval_us"] / 1e6

    def close(self):
        os.close(self.fd)

    def reopen(self):
        os.close(self.fd)
        self.fd = os.open(self.dev, os.O_RDWR)

    def get(self, rid):
        buf = bytearray(SIZES[rid])
        buf[0] = rid
        fcntl.ioctl(self.fd, _ioc(0x07, len(buf)), buf)
        return bytes(buf)

    def set(self, rid, payload):
        buf = bytearray(SIZES[rid])
        buf[0] = rid
        buf[1:1 + len(payload)] = payload
        fcntl.ioctl(self.fd, _ioc(0x06, len(buf)), buf)

    def attributes(self):
        d = self.get(R_ARRAY_ATTR)
        cnt, w, h, depth, kind, interval = struct.unpack_from("<H5I", d, 1)
        return dict(lamp_count=cnt, width_um=w, height_um=h, depth_um=depth,
                    kind=kind, min_update_interval_us=interval)

    def lamp(self, lamp_id):
        self.set(R_LAMP_REQ, struct.pack("<H", lamp_id))
        d = self.get(R_LAMP_RESP)
        lid, x, y, z, latency, purposes = struct.unpack_from("<H5I", d, 1)
        r, g, b, i, prog, binding = d[23:29]
        return dict(id=lid, x_um=x, y_um=y, z_um=z, latency_us=latency,
                    purposes=purposes, levels=(r, g, b, i),
                    programmable=bool(prog), input_binding=binding)

    def autonomous(self, on):
        self.set(R_CONTROL, bytes([1 if on else 0]))

    def fill(self, rgb, intensity=255):
        r, g, b = rgb
        self.set(R_RANGE, struct.pack("<BHH4B", UPDATE_COMPLETE, 0,
                                      self.count - 1, r, g, b, intensity))

    def frame(self, colors, intensity=255):
        """colors: list of (r, g, b), one per lamp id, or one per strip
        position when self.path is set."""
        if self.path:
            placed = [(0, 0, 0)] * len(self.path)
            for k, lamp_id in enumerate(self.path):
                placed[lamp_id] = colors[k]
            colors = placed
        n = len(colors)
        for start in range(0, n, MULTI_MAX):
            chunk = colors[start:start + MULTI_MAX]
            last = start + MULTI_MAX >= n
            ids = list(range(start, start + len(chunk)))
            ids += [0] * (MULTI_MAX - len(ids))
            rgbi = b"".join(bytes((r, g, b, intensity)) for r, g, b in chunk)
            payload = (bytes([len(chunk), UPDATE_COMPLETE if last else 0])
                       + struct.pack("<8H", *ids) + rgbi)
            self.set(R_MULTI, payload)


# --- colors and effects (pure functions, used by CLI, GUI and preview) ---

def parse_color(s):
    s = s.strip().lstrip("#")
    s = NAMED_COLORS.get(s.lower(), s)
    if len(s) != 6:
        raise ValueError(f"bad color: {s}")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def to_hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def scale(rgb, k):
    return tuple(max(0, min(255, round(c * k))) for c in rgb)


def gradient(colors, n, k=1.0):
    cs = list(colors) if len(colors) > 1 else list(colors) * 2
    out = []
    for i in range(n):
        t = i / max(1, n - 1) * (len(cs) - 1)
        j = min(int(t), len(cs) - 2)
        f = t - j
        out.append(scale(tuple(cs[j][c] * (1 - f) + cs[j + 1][c] * f
                               for c in range(3)), k))
    return out


def rainbow(n, t, speed=1.0, k=1.0):
    return [scale([v * 255 for v in colorsys.hsv_to_rgb(
        (i / n + t * 0.1 * speed) % 1, 1, 1)], k) for i in range(n)]


def breathe(color, n, t, speed=1.0, k=1.0):
    lvl = (1 - math.cos(t * speed * 2)) / 2
    return [scale(color, k * lvl)] * n
