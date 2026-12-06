"""Screen-reactive lighting: capture the screen and turn it into lamp colours.

Capture goes through the xdg-desktop-portal ScreenCast API (works on KDE and
GNOME Wayland; the user picks a monitor once and the choice is remembered
with a restore token). The compositor is asked for at most `fps` frames per
second as DMA-BUF GPU buffers, VA-API scales each frame to 256x144 NV12 on
the GPU, and only that small image is copied to the CPU (NV12 rather than
RGBA because radeonsi's VA RGBA output puts the channels in the wrong
order), where numpy averages
one screen region per lamp. Measured on a 360 Hz monitor with a Radeon
RX 7800 XT: 50 fps at about 1% of one CPU core.

Fallbacks, tried in order if a pipeline won't start: VA-API on any buffers
(extra frames dropped at the source), then CPU scaling.

Everything runs on GStreamer's streaming thread; on_colors(colors) is called
from there with one (r, g, b) per lamp id.
"""
import math
import os
import time

import numpy as np

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
SMALL = (256, 144)     # size of the image handed to numpy
MODES = ("va-dmabuf", "va", "cpu")
MAX_FPS = 50           # what the compositor is asked for; fps limits below
SOURCE_MONITOR = 1
CURSOR_HIDDEN = 1
PERSIST_PERMANENT = 2


class LampSampler:
    """Maps a small RGBA frame to one colour per lamp.

    Uses a summed-area table, so each lamp's region average is four lookups
    and black-bar detection reuses the same table (~0.3 ms per 256x144
    frame).
    """

    def __init__(self, positions, depth=0.18, saturation=1.25,
                 smoothing=0.35, black_bars=True):
        xs = [p[0] for p in positions]
        ys = [p[1] for p in positions]
        sx = max(1, max(xs) - min(xs))
        sy = max(1, max(ys) - min(ys))
        # lamp positions stretched to the screen's edges
        self.u = np.array([(x - min(xs)) / sx for x in xs])
        self.v = np.array([(y - min(ys)) / sy for y in ys])
        self.depth = depth
        self.saturation = saturation
        self.smoothing = smoothing
        self.black_bars = black_bars
        self._boxes = {}
        self._prev = None
        self._crop = (0, 0, 0, 0)
        self._pending = None
        self._votes = 0

    def configure(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        if "depth" in kw:
            self._boxes.clear()

    def _boxes_for(self, w, h, crop):
        key = (w, h, crop)
        b = self._boxes.get(key)
        if b is not None:
            return b
        t, bot, l, r = crop
        cw, ch = w - l - r, h - t - bot
        d = self.depth
        x0 = l + np.floor(np.clip(self.u - d, 0, 1) * cw).astype(np.intp)
        x1 = l + np.ceil(np.clip(self.u + d, 0, 1) * cw).astype(np.intp)
        y0 = t + np.floor(np.clip(self.v - d, 0, 1) * ch).astype(np.intp)
        y1 = t + np.ceil(np.clip(self.v + d, 0, 1) * ch).astype(np.intp)
        x1 = np.maximum(x1, x0 + 1)
        y1 = np.maximum(y1, y0 + 1)
        area = ((x1 - x0) * (y1 - y0)).astype(np.float32)[:, None]
        b = (y0, y1, x0, x1, area)
        if len(self._boxes) > 64:
            self._boxes.clear()
        self._boxes[key] = b
        return b

    def _detect_bars(self, sat, w, h):
        """Letterbox/pillarbox crop (top, bottom, left, right) in pixels."""
        rows = (sat[1:, w] - sat[:-1, w]).sum(axis=1) / (3 * w)
        cols = (sat[h, 1:] - sat[h, :-1]).sum(axis=1) / (3 * h)
        lit_r, lit_c = rows > 6, cols > 6
        if not lit_r.any() or not lit_c.any():
            return self._crop          # fully black frame: keep last crop
        crop = []
        for lit, size in ((lit_r, h), (lit_r[::-1], h), (lit_c, w),
                          (lit_c[::-1], w)):
            px = int(np.argmax(lit))
            crop.append(px if 0.03 * size <= px <= 0.35 * size else 0)
        return tuple(crop)

    def process(self, frame, w, h, dt):
        rgb = frame.reshape(h, w, 4)[:, :, :3]
        sat = np.zeros((h + 1, w + 1, 3), np.int32)
        np.cumsum(rgb, axis=0, dtype=np.int32, out=sat[1:, 1:])
        np.cumsum(sat[1:, 1:], axis=1, out=sat[1:, 1:])
        if self.black_bars:
            crop = self._detect_bars(sat, w, h)
            if crop != self._crop:
                # switch only once the new crop has held for ~0.3 s
                if crop == self._pending:
                    self._votes += 1
                else:
                    self._pending, self._votes = crop, 1
                if self._votes >= 15:
                    self._crop, self._votes = crop, 0
            else:
                self._votes = 0
            crop = self._crop
        else:
            crop = (0, 0, 0, 0)
        y0, y1, x0, x1, area = self._boxes_for(w, h, crop)
        cols = (sat[y1, x1] - sat[y0, x1] - sat[y1, x0] + sat[y0, x0]) / area
        if self.saturation != 1.0:
            g = cols.mean(axis=1, keepdims=True)
            cols = g + (cols - g) * self.saturation
        np.clip(cols, 0, 255, out=cols)
        if self._prev is not None and self.smoothing > 0:
            # frame-rate independent exponential smoothing (50 Hz baseline)
            a = 1.0 - self.smoothing ** max(dt * 50.0, 0.0)
            cols = self._prev + (cols - self._prev) * a
        self._prev = cols
        return [tuple(row) for row in cols.round().astype(np.int64).tolist()]


class ScreenCapture:
    def __init__(self, on_frame, fps=50, restore_token=None, on_token=None,
                 on_error=None, on_started=None):
        """on_frame(rgba_bytes, width, height, pts_seconds), streaming thread.
        on_token, on_error, on_started run on the GLib main loop."""
        Gst.init(None)
        self.on_frame = on_frame
        self.fps = fps
        self.restore_token = restore_token
        self.on_token = on_token
        self.on_error = on_error
        self.on_started = on_started
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.sender = self.bus.get_unique_name()[1:].replace(".", "_")
        self.session = None
        self.pipeline = None
        self.fd = None
        self._subs = []
        self._n = 0
        self.stopped = False
        self.gpu = None
        self.mode = None
        self._retried = False

    # ---------- portal ----------

    def _token(self):
        self._n += 1
        return f"ambiglow{os.getpid()}_{self._n}"

    def _request(self, method, args, opts, handler):
        """Call a portal method that answers through a Request object."""
        token = self._token()
        path = (f"/org/freedesktop/portal/desktop/request/{self.sender}/"
                f"{token}")
        opts = dict(opts, handle_token=GLib.Variant("s", token))

        def on_response(_c, _s, _p, _i, _sig, params):
            self.bus.signal_unsubscribe(sub)
            self._subs.remove(sub)
            code, results = params.unpack()
            if self.stopped:
                return
            if code == 2 and self.restore_token and not self._retried:
                # a stale or already-used restore token: ask again once
                self._retried = True
                self.restore_token = None
                self._close_session()
                self.start()
                return
            if code != 0:
                self._fail("Screen capture was cancelled." if code == 1
                           else "The screen capture portal refused.")
                return
            handler(results)

        sub = self.bus.signal_subscribe(
            PORTAL, "org.freedesktop.portal.Request", "Response", path, None,
            Gio.DBusSignalFlags.NO_MATCH_RULE, on_response)
        self._subs.append(sub)
        sig, vals = args
        variant = GLib.Variant(f"({sig}a{{sv}})", (*vals, opts))

        def done(conn, res):
            try:
                conn.call_finish(res)
            except GLib.Error as e:
                self._fail(f"Screen capture portal error: {e.message}")
        self.bus.call(PORTAL, PORTAL_PATH, SCREENCAST, method, variant, None,
                      Gio.DBusCallFlags.NONE, -1, None, done)

    def start(self):
        self._request("CreateSession", ("", ()), {
            "session_handle_token": GLib.Variant("s", self._token())},
            self._created)

    def _created(self, results):
        self.session = results["session_handle"]
        opts = {
            "types": GLib.Variant("u", SOURCE_MONITOR),
            "multiple": GLib.Variant("b", False),
            "cursor_mode": GLib.Variant("u", CURSOR_HIDDEN),
            "persist_mode": GLib.Variant("u", PERSIST_PERMANENT),
        }
        if self.restore_token:
            opts["restore_token"] = GLib.Variant("s", self.restore_token)
        self._request("SelectSources", ("o", (self.session,)), opts,
                      lambda _r: self._request(
                          "Start", ("os", (self.session, "")), {},
                          self._started))

    def _started(self, results):
        streams = results.get("streams") or []
        if not streams:
            self._fail("No screen was shared.")
            return
        token = results.get("restore_token")
        if token and self.on_token:
            self.restore_token = token
            self.on_token(token)
        node, props = streams[0]
        size = props.get("size") or (2560, 1440)

        def got_fd(conn, res):
            try:
                ret, fds = conn.call_with_unix_fd_list_finish(res)
                self.fd = fds.get(ret.unpack()[0])
            except GLib.Error as e:
                self._fail(f"Couldn't open the screen stream: {e.message}")
                return
            self._build_pipeline(node, size)

        self.bus.call_with_unix_fd_list(
            PORTAL, PORTAL_PATH, SCREENCAST, "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (self.session, {})), None,
            Gio.DBusCallFlags.NONE, -1, None, None, got_fd)

    # ---------- pipeline ----------

    def _describe(self, node, mode):
        # pipewiresrc takes ownership of the fd it's given, so hand it a dup
        src = (f"pipewiresrc name=src fd={os.dup(self.fd)} path={node} "
               "do-timestamp=true keepalive-time=1000 ! ")
        w, h = SMALL
        sink = (f"video/x-raw,format=RGBA,width={w},height={h} ! "
                "appsink name=sink emit-signals=true max-buffers=1 drop=true "
                "sync=false")
        va = (f"vapostproc ! video/x-raw,format=NV12,width={w},height={h} ! "
              "videoconvert ! ")
        if mode == "va-dmabuf":
            return (src + f"video/x-raw(memory:DMABuf),max-framerate="
                    f"{MAX_FPS}/1 ! " + va + sink)
        if mode == "va":
            return src + va + sink
        return src + "videoscale ! videoconvert ! " + sink

    def _build_pipeline(self, node, size, modes=MODES):
        for i, mode in enumerate(modes):
            try:
                pipeline = Gst.parse_launch(self._describe(node, mode))
            except GLib.Error:
                continue
            if pipeline.set_state(Gst.State.PLAYING) == \
                    Gst.StateChangeReturn.FAILURE:
                pipeline.set_state(Gst.State.NULL)
                continue
            self.pipeline, self.mode = pipeline, mode
            self.gpu = mode != "cpu"
            self._last_pass = 0.0
            pad = pipeline.get_by_name("src").get_static_pad("src")
            pad.add_probe(Gst.PadProbeType.BUFFER, self._rate_limit)
            pipeline.get_by_name("sink").connect("new-sample",
                                                 self._on_sample)
            bus = pipeline.get_bus()
            bus.add_signal_watch()
            bus.connect("message::error", self._on_bus_error, node, size,
                        modes[i + 1:])
            if self.on_started:
                self.on_started(mode)
            return
        self._fail("Couldn't start screen capture (no working GStreamer "
                   "pipeline; is gst-plugin-pipewire installed?)")

    def _rate_limit(self, _pad, _info):
        """Drop frames beyond self.fps right at the source. This is how the
        update rate is set (it can change live), and a safety net when the
        compositor ignores the requested max framerate."""
        now = time.monotonic()
        if now - self._last_pass < 0.95 / self.fps:
            return Gst.PadProbeReturn.DROP
        self._last_pass = now
        return Gst.PadProbeReturn.OK

    def _on_bus_error(self, _bus, msg, node, size, remaining):
        err = msg.parse_error()[0].message if msg else "failed"
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
        if remaining and not self.stopped:
            GLib.idle_add(lambda: self._build_pipeline(node, size,
                                                       remaining) and False)
            return
        self._fail(f"Screen capture stopped: {err}")

    def _on_sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.EOS
        s = sample.get_caps().get_structure(0)
        w, h = s.get_value("width"), s.get_value("height")
        buf = sample.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if ok:
            try:
                data = np.frombuffer(info.data, np.uint8)
                if data.size >= w * h * 4:
                    self.on_frame(data[:w * h * 4], w, h,
                                  buf.pts / Gst.SECOND
                                  if buf.pts != Gst.CLOCK_TIME_NONE else None)
            finally:
                buf.unmap(info)
        return Gst.FlowReturn.OK

    # ---------- teardown ----------

    def _fail(self, message):
        self.stop()
        if self.on_error:
            self.on_error(message)

    def _close_session(self):
        if self.session:
            self.bus.call(PORTAL, self.session,
                          "org.freedesktop.portal.Session", "Close", None,
                          None, Gio.DBusCallFlags.NONE, -1, None, None)
            self.session = None

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        for sub in self._subs:
            self.bus.signal_unsubscribe(sub)
        self._subs.clear()
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
        self._close_session()
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
