#!/usr/bin/env bash
# Installs Nova for this user on Ubuntu (GNOME, Wayland). Nothing outside your home folder is
# touched except Ubuntu packages, which are listed first and installed by apt with your
# password. Run it again to update: your settings, keys and data are kept.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
target="${NOVA_HOME:-$HOME/.local/share/nova}"
packages=(python3-venv python3-gi python3-dbus at-spi2-core dbus gir1.2-atspi-2.0 gir1.2-webkit2-4.1 pipewire-bin ffmpeg libnotify-bin)

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

[ "$(uname -s)" = Linux ] || { echo "This is the Linux package. Windows has its own download."; exit 1; }
[ "$(id -u)" -ne 0 ] || { echo "Run this as yourself, not as root."; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Nova needs Python 3.11 or newer."; exit 1; }

missing=()
for name in "${packages[@]}"; do
    [ "$(dpkg-query -W -f='${db:Status-Abbrev}' "$name" 2>/dev/null | tr -d ' ')" = ii ] || missing+=("$name")
done
if [ "${#missing[@]}" -gt 0 ]; then
    say "Ubuntu packages Nova needs: ${missing[*]}"
    if [ -t 0 ] || sudo -n true 2>/dev/null; then sudo apt-get install -y "${missing[@]}"
    else pkexec apt-get install -y "${missing[@]}"; fi   # no terminal to type a password in: GNOME asks
fi

say "Copying Nova to $target"
mkdir -p "$target"
kept=""
if [ -f "$target/config.toml" ]; then
    kept="$(mktemp)"
    cp "$target/config.toml" "$kept"
fi
cp -r "$here/app/." "$target/"
if [ -n "$kept" ]; then
    cp "$target/config.toml" "$target/config.new.toml"   # the new defaults, to compare with yours
    cp "$kept" "$target/config.toml"
    rm -f "$kept"
fi

say "Installing the Python parts (a few minutes the first time)"
[ -x "$target/.venv/bin/python" ] || python3 -m venv --system-site-packages "$target/.venv"
"$target/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$target/linux/requirements.txt"

if [ "${NOVA_SKIP_SETUP:-}" = 1 ]; then
    say "Installed. Desktop setup skipped."
    exit 0
fi

say "Setting up the desktop"
(cd "$target" && .venv/bin/python main.py linux setup) || true

say "Done. Log out and back in once, then run: nova"
echo "First start: open Connections and add a free Groq or NVIDIA key, so Nova can think."
