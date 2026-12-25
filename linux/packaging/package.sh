#!/usr/bin/env bash
# Builds Nova-Setup.deb (opens with a double click, then a setup window) and
# Nova-Linux.tar.gz (the same program for a terminal): the shared program and linux/, and
# nothing of windows/.
#   linux/packaging/package.sh [what to package, a commit; HEAD if left out] [where to put it]
set -euo pipefail

commit="${1:-HEAD}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
out="$(mkdir -p "${2:-$root/dist}" && cd "${2:-$root/dist}" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$root"

app="$work/nova-linux/app"
mkdir -p "$app"
git archive "$commit" -- AGENTS.md CLAUDE.md LICENSE.md README.md .env.example main.py requirements.txt \
    commands.toml config.toml assistant automations docs/platforms.md extension phone linux \
    | tar -x -C "$app"
rm -rf "$app/automations/pending" "$app/linux/packaging" "$app/linux/tests"
python3 packaging/public_config.py "$app/config.toml" "$app/config.toml"
python3 packaging/public_config.py "$app/linux/AGENTS.md" "$app/linux/AGENTS.md"
git show "$commit:linux/packaging/install.sh" > "$work/nova-linux/install.sh"
git show "$commit:LICENSE.md" > "$work/nova-linux/LICENSE.md"
chmod +x "$work/nova-linux/install.sh"

foreign="$(find "$app" \( -name nova_windows -o -name windows -o -name '*.ps1' -o -name '*.spec' \) -print)"
[ -z "$foreign" ] || { echo "Windows files reached the Linux package: $foreign"; exit 1; }

tar -C "$work" -czf "$out/Nova-Linux.tar.gz" nova-linux
echo "$out/Nova-Linux.tar.gz"

# The package holds the installer, not an installed Nova: Nova lives in each person's own home
# folder, so "Set up Nova" runs install.sh as them. apt brings the Ubuntu packages it needs.
version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$app/assistant/__init__.py")"
needs="$(sed -n 's/^packages=(\(.*\))$/\1/p' "$work/nova-linux/install.sh" | sed 's/ /, /g')"
[ -n "$version" ] && [ -n "$needs" ] || { echo "No version or no package list: Nova-Setup.deb can't be built"; exit 1; }
deb="$work/deb"
mkdir -p "$deb/DEBIAN" "$deb/usr/share/nova-assistant" "$deb/usr/bin" "$deb/usr/share/applications" \
    "$deb/usr/share/icons/hicolor/256x256/apps"
cp -r "$work/nova-linux" "$deb/usr/share/nova-assistant/"
git show "$commit:linux/packaging/setup_window.py" > "$deb/usr/bin/nova-setup"
git show "$commit:linux/packaging/nova-setup.desktop" > "$deb/usr/share/applications/nova-setup.desktop"
cp "$app/assistant/ui/nova-app.png" "$deb/usr/share/icons/hicolor/256x256/apps/nova-assistant.png"
cat > "$deb/DEBIAN/control" <<CONTROL
Package: nova-assistant
Version: $version
Architecture: all
Maintainer: Kaiketsu Tech <nova-assistant@users.noreply.github.com>
Section: utils
Priority: optional
Installed-Size: $(du -sk "$deb/usr" | cut -f1)
Depends: python3 (>= 3.11), $needs, gir1.2-gtk-4.0, pkexec | policykit-1
Homepage: https://github.com/unexperiencedone/assistant-
Description: Setup for Nova, a voice assistant for your own computer
 Open "Set up Nova" after installing this. It puts Nova into your home folder,
 and updates it there when you install a newer package.
CONTROL
chmod -R u=rwX,go=rX "$deb"
chmod 755 "$deb/usr/bin/nova-setup" "$deb/usr/share/nova-assistant/nova-linux/install.sh"
dpkg-deb --root-owner-group --build "$deb" "$out/Nova-Setup.deb" >/dev/null
echo "$out/Nova-Setup.deb"
