"""Settings, applying them to the device, and the headless background runner.

The GUI hands animated effects to a background process when its window is
closed, and the same process restores the lights at login (`--restore`).
"""
import json
import os
import signal
import subprocess
import sys
import time

import ambiglow as ag
import effects as fx
import lamplayout
import reactive

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                          or os.path.expanduser("~/.config"), "evnia-ambiglow")
CONFIG = os.path.join(CONFIG_DIR, "settings.json")
PIDFILE = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                       "evnia-ambiglow.pid")
AUTOSTART = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                         or os.path.expanduser("~/.config"), "autostart",
                         "io.github.azab0b.EvniaAmbiglow-restore.desktop")
GUI = os.path.join(os.path.dirname(os.path.realpath(__file__)),
                   "evnia-ambiglow-gui")
FPS = 30

DEFAULTS = dict(enabled=True, monitor=False, effect=None, params={},
                brightness=85, category="All", keep_running=True,
                layout="around", tray=True, capture_token=None,
                last_effect=None)


def default_effect():
    return "aurora" if "aurora" in fx.EFFECTS else next(iter(fx.EFFECTS))


def load():
    s = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG) as f:
            data = json.load(f)
        if isinstance(data, dict):
            s.update({k: v for k, v in data.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if s["effect"] not in fx.EFFECTS:
        s["effect"] = default_effect()
    if not isinstance(s["params"], dict):
        s["params"] = {}
    if s["layout"] not in lamplayout.LAYOUTS:
        s["layout"] = "around"
    return s


def save(s):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, CONFIG)


def params_for(s, effect_id):
    """Saved params for an effect, with defaults filled and junk dropped."""
    cls = fx.EFFECTS[effect_id]
    saved = s["params"].get(effect_id, {})
    out = {}
    for p in cls.params:
        v = saved.get(p.key, p.default)
        if p.kind in ("float", "int"):
            try:
                v = max(p.min, min(p.max, float(v)))
            except (TypeError, ValueError):
                v = p.default
            if p.kind == "int":
                v = int(round(v))
        elif p.kind == "choice" and v not in p.choices:
            v = p.default
        elif p.kind == "palette" and v not in fx.PALETTES:
            v = p.default
        elif p.kind == "color":
            try:
                ag.parse_color(v)
            except (ValueError, AttributeError):
                v = p.default
        out[p.key] = v
    return out


def is_animated(s):
    return (s["enabled"] and not s["monitor"]
            and fx.EFFECTS[s["effect"]].animated)


def scaled(colors, brightness):
    k = max(0, min(100, brightness)) / 100
    return [ag.scale(c, k) for c in colors]


# --- background process control ---

def _running_pid():
    try:
        with open(PIDFILE) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"evnia-ambiglow" not in f.read():
                return None
        return pid
    except (OSError, ValueError):
        return None


def stop_background():
    pid = _running_pid()
    if not pid:
        return
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(40):
            time.sleep(0.025)
            os.kill(pid, 0)
    except OSError:
        pass


def spawn_background():
    subprocess.Popen([sys.executable, GUI, "--restore", "--headless"],
                     start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def set_autostart(on):
    if not on:
        try:
            os.remove(AUTOSTART)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    with open(AUTOSTART, "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Ambiglow restore\n"
                "Comment=Restore Evnia Ambiglow lighting\n"
                f"Exec={sys.executable} {GUI} --restore\n"
                "NoDisplay=true\nX-KDE-autostart-phase=2\n")


def autostart_enabled():
    return os.path.exists(AUTOSTART)


# --- headless runner ---

def restore():
    """Apply saved settings; keep animating until SIGTERM if needed.

    With the tray icon enabled, this starts the app hidden in the tray
    instead (the app then runs effects itself).
    """
    stop_background()
    s = load()
    if s["tray"] and "--headless" not in sys.argv:
        os.execv(sys.executable, [sys.executable, GUI, "--hidden"])
    la = None
    for _ in range(30):  # at login the device may appear a bit late
        try:
            la = ag.LampArray()
            break
        except ag.DeviceError:
            time.sleep(1)
    if not la:
        sys.exit("Ambiglow: monitor lighting controller not available.")
    if not s["enabled"]:
        la.autonomous(False)
        la.fill((0, 0, 0), 0)
        return
    if s["monitor"]:
        la.autonomous(True)
        return
    positions = lamplayout.read_positions(la)
    if reactive.is_reactive(s["effect"]):
        _run_reactive(s, la, positions)
        return
    eff = fx.create(s["effect"], la.count, params_for(s, s["effect"]))
    path = lamplayout.order(positions, s["layout"])

    def out(strip):
        return lamplayout.place(scaled(strip, s["brightness"]), path)
    la.autonomous(False)
    if not eff.animated:
        la.frame(out(eff.render(0.0, 0.0)))
        return

    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    stop = []
    signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    signal.signal(signal.SIGINT, lambda *a: stop.append(1))
    interval = max(1 / FPS, la.min_interval)
    t0 = last = time.monotonic()
    try:
        while not stop:
            now = time.monotonic()
            la.frame(out(eff.render(now - t0, now - last)))
            last = now
            time.sleep(max(0.0, interval - (time.monotonic() - now)))
    except OSError:
        pass  # device went away
    finally:
        try:
            if _running_pid() in (os.getpid(), None):
                os.remove(PIDFILE)
        except OSError:
            pass


def _write_pid():
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))


def _run_reactive(s, la, positions):
    from gi.repository import GLib
    loop = GLib.MainLoop()
    sender = ag.FrameSender(la, on_error=lambda e: GLib.idle_add(loop.quit))
    sender.call(lambda d: d.autonomous(False))

    def token(t):
        s2 = load()
        s2["capture_token"] = t
        save(s2)

    def error(msg):
        print(f"Ambiglow screen sync: {msg}", file=sys.stderr)
        loop.quit()

    engine = reactive.ReactiveEngine(
        positions, params_for(s, s["effect"]), s["brightness"], sender.frame,
        restore_token=s["capture_token"], on_token=token, on_error=error)
    _write_pid()
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig,
                             lambda *a: loop.quit() or False)
    engine.start()
    try:
        loop.run()
    finally:
        engine.stop()
        sender.close()
        try:
            if _running_pid() in (os.getpid(), None):
                os.remove(PIDFILE)
        except OSError:
            pass
