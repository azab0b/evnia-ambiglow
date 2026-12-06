#!/bin/sh
# Install evnia-ambiglow for the current user (CLI, GUI, app launcher entry).
set -e
here=$(cd "$(dirname "$0")" && pwd)
bin="$HOME/.local/bin"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$bin" "$apps"

ln -sf "$here/evnia-ambiglow" "$bin/evnia-ambiglow"
ln -sf "$here/evnia-ambiglow-gui" "$bin/evnia-ambiglow-gui"

cat > "$apps/io.github.azab0b.EvniaAmbiglow.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Ambiglow
Comment=Control Philips Evnia Ambiglow lights
Exec=$here/evnia-ambiglow-gui
Icon=preferences-desktop-color
Categories=Settings;HardwareSettings;
Keywords=evnia;philips;rgb;lights;led;
StartupNotify=true
EOF
echo "Installed. Launch 'Ambiglow' from your app menu or run evnia-ambiglow-gui."

rule=/etc/udev/rules.d/70-evnia-ambiglow.rules
if [ ! -f "$rule" ]; then
    echo
    echo "Device access still needs the udev rule (one-time, needs sudo):"
    echo "  sudo install -m644 '$here/70-evnia-ambiglow.rules' $rule"
    echo "  sudo udevadm control --reload && sudo udevadm trigger"
fi
