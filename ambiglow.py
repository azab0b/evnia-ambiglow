"""Philips Evnia Ambiglow over HID LampArray (usage page 0x59) via hidraw.

Shared by the CLI (evnia-ambiglow) and the GUI (evnia-ambiglow-gui).
"""
import colorsys
import fcntl
import glob
import math
import os
import struct
import threading
import time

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
        self._last = None

    def fill(self, rgb, intensity=255):
        r, g, b = rgb
        self.set(R_RANGE, struct.pack("<BHH4B", UPDATE_COMPLETE, 0,
                                      self.count - 1, r, g, b, intensity))
        self._last = None

    def frame(self, colors, intensity=255, force=False):
        """colors: list of (r, g, b), one per lamp id, or one per strip
        position when self.path is set.

        Only lamps whose colour changed since the last frame are sent, packed
        8 to a report (each report costs ~3 ms on the 12 Mbit/s bus). The
        last report carries the update-complete flag. Returns the number of
        reports sent.
        """
        if self.path:
            placed = [(0, 0, 0)] * len(self.path)
            for k, lamp_id in enumerate(self.path):
                placed[lamp_id] = colors[k]
            colors = placed
        colors = [tuple(c) for c in colors]
        last = getattr(self, "_last", None)
        if force or last is None or len(last) != len(colors):
            changed = list(range(len(colors)))
        else:
            changed = [i for i, c in enumerate(colors) if c != last[i]]
        self._last = colors
        for start in range(0, len(changed), MULTI_MAX):
            ids = changed[start:start + MULTI_MAX]
            final = start + MULTI_MAX >= len(changed)
            rgbi = b"".join(bytes((*colors[i], intensity)) for i in ids)
            payload = (bytes([len(ids), UPDATE_COMPLETE if final else 0])
                       + struct.pack("<8H", *(ids + [0] * (MULTI_MAX - len(ids))))
                       + rgbi)
            self.set(R_MULTI, payload)
        return (len(changed) + MULTI_MAX - 1) // MULTI_MAX


class FrameSender:
    """Writes to the device on its own thread so callers never block.

    Frames are coalesced: only the newest pending frame is sent, at most once
    per the device's minimum update interval. Control calls (autonomous mode,
    fills) run in order before the next frame. on_error(exc) is called from
    the sender thread if the device goes away.
    """

    def __init__(self, la, on_error=None):
        self.la = la
        self.on_error = on_error
        self._cv = threading.Condition()
        self._frame = None
        self._calls = []
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="ambiglow-sender")
        self._thread.start()

    def frame(self, colors):
        with self._cv:
            self._frame = list(colors)
            self._cv.notify()

    def call(self, fn):
        """Run fn(la) on the sender thread, in order; drops a pending frame."""
        with self._cv:
            self._frame = None
            self._calls.append(fn)
            self._cv.notify()

    def close(self, timeout=1.0):
        with self._cv:
            self._stop = True
            self._cv.notify()
        self._thread.join(timeout)
        self.la.close()

    def _run(self):
        next_ok = 0.0
        while True:
            with self._cv:
                while not (self._stop or self._calls or self._frame):
                    self._cv.wait()
                if self._stop:
                    return
                calls, self._calls = self._calls, []
                frame = None
                if not calls:
                    wait = next_ok - time.monotonic()
                    if wait > 0:
                        self._cv.wait(wait)
                        continue
                    frame, self._frame = self._frame, None
            try:
                for fn in calls:
                    fn(self.la)
                if frame is not None:
                    next_ok = time.monotonic() + self.la.min_interval
                    self.la.frame(frame)
            except OSError as e:
                if self.on_error:
                    self.on_error(e)
                return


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
