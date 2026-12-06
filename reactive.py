"""Screen Sync: lamps follow what's on screen.

Registers a "screen-sync" entry at the front of effects.EFFECTS so the GUI
lists it like any other effect, but its colours come from ReactiveEngine
(screen capture) instead of render(). Importing this module is cheap: the
capture stack (GStreamer, numpy) loads only when an engine starts.
"""
import time

import effects as fx

MAX_HZ = 50  # the monitor's minimum update interval is 20 ms


class ScreenSync(fx.Effect):
    id = "screen-sync"
    name = "Screen Sync"
    category = "Reactive"
    description = ("Lights follow the picture on screen for games and films, "
                   "up to 50 times a second.")
    reactive = True
    animated = True
    params = (
        fx.Param("smoothing", "Smoothing", "float", 0.3, 0.0, 0.9, 0.05),
        fx.Param("saturation", "Colour boost", "float", 1.3, 0.5, 2.5, 0.05),
        fx.Param("depth", "Edge depth", "float", 0.18, 0.05, 0.5, 0.01),
        fx.Param("black_bars", "Ignore black bars", "choice", "on",
                 choices=("on", "off")),
        fx.Param("rate", "Update rate (Hz)", "int", MAX_HZ, 10, MAX_HZ, 5),
    )

    def render(self, t, dt):  # colours come from ReactiveEngine
        return [(0, 0, 0)] * self.n


fx.EFFECTS = {ScreenSync.id: ScreenSync, **fx.EFFECTS}


def is_reactive(effect_id):
    return getattr(fx.EFFECTS.get(effect_id), "reactive", False)


class ReactiveEngine:
    """Runs screen capture and calls on_colors(list of rgb per lamp id) from
    GStreamer's streaming thread. on_status/on_error/on_token run on the
    GLib main loop."""

    def __init__(self, positions, params, brightness, on_colors,
                 restore_token=None, on_token=None, on_error=None,
                 on_status=None):
        import screencapture
        self.brightness = brightness
        self.on_colors = on_colors
        self.on_status = on_status
        self.params = dict(params)
        self.sampler = screencapture.LampSampler(positions,
                                                 **self._sampler_args())
        self.capture = screencapture.ScreenCapture(
            self._frame, fps=int(self.params["rate"]),
            restore_token=restore_token, on_token=on_token,
            on_error=on_error, on_started=self._started)
        self._last = None
        self.mode = None
        self.frames = 0

    def _sampler_args(self):
        p = self.params
        return dict(depth=float(p["depth"]),
                    saturation=float(p["saturation"]),
                    smoothing=float(p["smoothing"]),
                    black_bars=p["black_bars"] == "on")

    def start(self):
        self.capture.start()

    def stop(self):
        self.capture.stop()

    def update(self, params):
        """Returns False if the change needs a restart (rate)."""
        old_rate = int(self.params["rate"])
        self.params.update(params)
        if int(self.params["rate"]) != old_rate:
            return False
        self.sampler.configure(**self._sampler_args())
        return True

    def _started(self, mode):
        self.mode = mode
        if self.on_status:
            self.on_status(mode)

    def _frame(self, data, w, h, _pts):
        now = time.monotonic()
        dt = 1 / MAX_HZ if self._last is None else now - self._last
        self._last = now
        cols = self.sampler.process(data, w, h, dt)
        k = max(0, min(100, self.brightness)) / 100
        if k < 1:
            cols = [(round(r * k), round(g * k), round(b * k))
                    for r, g, b in cols]
        self.frames += 1
        self.on_colors(cols)
