# evnia-ambiglow

Controls the Ambiglow lights of the Philips Evnia 27M2N8500 on Linux. The monitor's USB lighting controller (ENE, `0cf2:b207`) is a standard HID LampArray device, the same interface Windows Dynamic Lighting uses. This project talks to it through `/dev/hidrawN`. It includes a GTK4 app and a command-line tool.

The lights are controlled over USB, so the monitor's USB upstream cable (USB-B, or USB-C carrying data) must be connected to the computer. If the monitor has a KVM or USB-upstream setting in its menu, it must select the port that cable is plugged into. A video cable alone (DisplayPort or HDMI) is not enough.

## Requirements

- Python 3
- For the GUI: GTK 4, libadwaita 1.7 or newer, and PyGObject. On Arch/CachyOS install `python-gobject` and `libadwaita`.
- For Screen Sync: numpy, GStreamer with the PipeWire and VA-API plugins, and xdg-desktop-portal. On Arch/CachyOS: `python-numpy gst-plugin-pipewire gst-plugin-va xdg-desktop-portal-kde` (or `-gnome`).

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
- **Screen Sync** (Reactive) makes the lights follow the picture on screen, for games and films. See below.
- **Let monitor control lights** hands control back to the monitor's own menu modes, such as screen-following.
- **Show in system tray** puts an Ambiglow icon in the tray. Closing the window, or its minimize-to-tray button, keeps Ambiglow running there. Left-click the icon to show or hide the window, scroll on it to change brightness, and right-click for lights on/off, Screen Sync, monitor control and Quit.
- **Restore at login** applies your settings when you sign in. With the tray on, it starts Ambiglow in the tray.
- **Keep effects running** (tray off only) keeps animations going after you close the window, using a small background process. Opening the app again takes over from it.

Settings are saved to `~/.config/evnia-ambiglow/settings.json`.

### Screen Sync

Each lamp takes the average colour of the part of the screen nearest to it: the side bars follow the screen's left and right edges, the top row follows the top edge, and the centre column follows a vertical strip down the middle. Settings: smoothing, colour boost, how deep into the screen each lamp looks, ignoring letterbox/pillarbox bars, and the update rate.

The first time, your desktop asks which screen to share. Ambiglow remembers the choice.

**Speed.** The lights update up to **50 times a second**. That's the monitor's own limit: it reports a 20 ms minimum update interval, and its lighting controller runs at USB full speed (12 Mbit/s), where a frame for 30 lamps takes 4 reports and about 12 ms.

**Efficiency.** The compositor is asked for at most 50 frames per second as GPU (DMA-BUF) buffers. VA-API scales each frame to a 256×144 NV12 image on the GPU, and only that small image reaches the CPU. (NV12 rather than RGBA: the AMD VA driver puts RGBA channels in the wrong order.) There, a summed-area table gives each lamp's average in four lookups. Device writes run on their own thread and send only the lamps that changed. Measured on a 360 Hz Evnia with a Radeon RX 7800 XT: 50 Hz at about 4% of one CPU core in total. If VA-API isn't available, it falls back to CPU scaling.

### Lamp layout

The 27M2N8500's lamps aren't one strip: there's a bar of 5 on each side edge, a row of 8 across the top and a column of 12 down the centre, and their ids jump between these groups. Effects render a 1D strip, and the light path maps it onto the physical lamps using the positions the monitor reports (`evnia-ambiglow info`).

The 27M2N8500's firmware stops accepting colour updates on a connection after its lamp positions have been read, so the app uses the stored positions for this model instead of asking.

Other firmware details the app works around:

- Per-lamp (multi-update) reports must use intensity 1. The lamps report a single intensity level, and reports with a higher value are silently dropped. Whole-strip range updates accept 255.
- Changed lamps are sent as whole, contiguous blocks of 8. The firmware has been seen ignoring reports with scattered lamp ids.
- A frame is occasionally dropped without any error. So the last frame is re-sent in full once a stream goes quiet, and a full frame goes out twice a second while streaming.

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
