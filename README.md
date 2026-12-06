# evnia-ambiglow

Controls the Ambiglow lights of the Philips Evnia 27M2N8500 on Linux. The monitor's USB lighting controller (ENE, `0cf2:b207`) is a standard HID LampArray device, the same interface Windows Dynamic Lighting uses. This project talks to it through `/dev/hidrawN`. It includes a GTK4 app and a command-line tool.

## Requirements

- Python 3
- For the GUI: GTK 4, libadwaita 1.7 or newer, and PyGObject. On Arch/CachyOS install `python-gobject` and `libadwaita`.

## Setup

```sh
git clone https://github.com/azab0b/evnia-ambiglow && cd evnia-ambiglow
./install.sh
sudo install -m644 70-evnia-ambiglow.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
```

`install.sh` links both tools into `~/.local/bin` and adds an **Ambiglow** entry to your app menu. The udev rule gives your logged-in user access to the lighting controller, so the tools don't need root.

## GUI

Run **Ambiglow** from the app menu, or run `evnia-ambiglow-gui`. It has a power switch, a live preview of the strip, and these modes: Monitor (the monitor's own menu modes), Color, Gradient, Rainbow and Breathe, with brightness and speed sliders. Settings are saved to `~/.config/evnia-ambiglow/settings.json` and restored the next time it starts.

Static modes stay set after you close the app. Rainbow and Breathe animate only while the app is running.

## CLI

```sh
evnia-ambiglow info                     # lamp count, positions, update rate
evnia-ambiglow color warm -b 40         # static color (hex or name), 40% brightness
evnia-ambiglow gradient ff0000 0000ff   # gradient across the strip
evnia-ambiglow rainbow --speed 2        # animated; runs until Ctrl+C
evnia-ambiglow breathe purple
evnia-ambiglow off
evnia-ambiglow auto                     # give control back to the monitor's menu modes
```
