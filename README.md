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

Run **Ambiglow** from the app menu, or run `evnia-ambiglow-gui`.

- The preview shows the back of the monitor with each of the 30 lamps where it really sits, glowing live.
- Browse the effects by category or search them. Each effect's own settings (colours, palette, speed and so on) appear in the Adjust panel next to brightness.
- **Light path** sets how effects travel across the lamps: around the edge, left to right, top to bottom, mirrored from the centre, or raw lamp order.
- **Let monitor control lights** hands control back to the monitor's own menu modes, such as screen-following.
- **Keep effects running** keeps animations going after you close the window, using a small background process. Opening the app again takes over from it.
- **Restore at login** applies your settings when you sign in.

Settings are saved to `~/.config/evnia-ambiglow/settings.json`.

### Lamp layout

The 27M2N8500's lamps aren't one strip: there's a bar of 5 on each side edge, a row of 8 across the top and a column of 12 down the centre, and their ids jump between these groups. Effects render a 1D strip, and the light path maps it onto the physical lamps using the positions the monitor reports (`evnia-ambiglow info`).

## CLI

```sh
evnia-ambiglow info                     # lamp count, positions, update rate
evnia-ambiglow color warm -b 40         # static color (hex or name), 40% brightness
evnia-ambiglow gradient ff0000 0000ff   # gradient across the strip
evnia-ambiglow rainbow --speed 2        # animated; runs until Ctrl+C
evnia-ambiglow breathe purple
evnia-ambiglow off
evnia-ambiglow auto                     # give control back to the monitor's menu modes
evnia-ambiglow --layout mirror rainbow  # light path: around (default), horizontal, vertical, mirror, id
evnia-ambiglow effects                  # list all effects, scenes, parameters and palettes
evnia-ambiglow effect aurora speed=0.5  # run an effect; key=value sets its parameters
evnia-ambiglow effect fire palette=lava origin=center --fps 60
evnia-ambiglow effect scene-sunset layout=mirror   # static scenes are sent once
evnia-ambiglow effect ocean --preview   # show it in the terminal instead (no device needed)
```

The effects live in `effects.py`: over 40 animated effects (Classic, Ambient, Nature, Energetic) and 22 static scenes, all in plain Python.
