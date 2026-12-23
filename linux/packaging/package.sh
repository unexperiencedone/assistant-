#!/usr/bin/env bash
# Builds Nova-Linux.tar.gz: the shared program and linux/, and nothing of windows/.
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
