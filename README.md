# evnia-ambiglow

Controls the Ambiglow lights of the Philips Evnia 27M2N8500 on Linux. The monitor's USB lighting controller (ENE, `0cf2:b207`) is a standard HID LampArray device, the same interface Windows Dynamic Lighting uses. The tool talks to it through `/dev/hidrawN`. It has no dependencies beyond Python 3.

## Setup (once)

```sh
sudo install -m644 70-evnia-ambiglow.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
ln -s "$PWD/evnia-ambiglow" ~/.local/bin/evnia-ambiglow
```

## Usage

```sh
evnia-ambiglow info                     # lamp count, positions, update rate
evnia-ambiglow color warm -b 40         # static color (hex or name), 40% brightness
evnia-ambiglow gradient ff0000 0000ff   # gradient across the strip
evnia-ambiglow rainbow --speed 2        # animated; runs until Ctrl+C
evnia-ambiglow breathe purple
evnia-ambiglow off
evnia-ambiglow auto                     # give control back to the monitor's OSD modes
```

Static colors stay set after the command exits. Animated effects need the process to keep running.
