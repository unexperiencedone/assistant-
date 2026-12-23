"""Root, Nova's way: named actions through polkit, each one confirmed twice.

    1. the `system_admin` permission is not off (assistant/permissions.py)
    2. you say yes to the exact action, out loud or typed ("Install htop as admin?")
    3. GNOME's authentication dialog asks for your password, showing the command

Nova never holds a sudo password and there is no passwordless sudo rule. An assistant
whose brains read web pages, mail and messages can be talked into things; the OS dialog
is the one gate a sentence in a web page cannot get past. The helper itself
(root_helper.py, installed root-owned) decides what is allowed at all.

Agents ask for root the way they ask for the phone: a marker in their reply, which Nova
runs through its own confirmation, never a shell command of theirs:

    [[SYSTEM: apt-install args="htop vlc"]]
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from assistant.paths import APP_DIR

HELPER = Path("/usr/local/libexec/nova-root-helper")
POLICY = Path("/usr/share/polkit-1/actions/tech.kaiketsu.nova.policy")
SOURCE = Path(__file__).with_name("root_helper.py")
AUDIT = APP_DIR / "data" / "root_audit.jsonl"

# What each action is, in words, for the question Nova asks before running it.
DESCRIBE = {
    "apt-install": "install {args} with apt",
    "apt-remove": "remove {args} with apt",
    "apt-update": "refresh the package lists",
    "apt-upgrade": "upgrade every installed package",
    "dpkg-repair": "repair a half-finished package install",
    "snap-install": "install the snap {args}",
    "snap-remove": "remove the snap {args}",
    "service": "{args} (systemctl)",
    "journal": "read the system log for {args}",
    "firewall-tailscale": "let port {args} in over Tailscale only, and block it everywhere else",
    "firewall-status": "show the firewall rules",
}
READ_ONLY = {"journal", "firewall-status"}

POLICY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
  "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>Kaiketsu Tech</vendor>
  <action id="tech.kaiketsu.nova.admin">
    <description>Let Nova run a system task as administrator</description>
    <message>Nova is asking to run a system task as administrator. Check the command below before you allow it.</message>
    <icon_name>system-run</icon_name>
    <defaults>
      <allow_any>no</allow_any>
      <allow_inactive>no</allow_inactive>
      <allow_active>auth_admin</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">{helper}</annotate>
  </action>
</policyconfig>
"""

MARKER = re.compile(r"\[\[SYSTEM:\s*(?P<action>[a-z][a-z\-]*)(?:\s+args\s*=\s*\"(?P<args>[^\"]*)\")?\s*\]\]", re.I)


def installed() -> bool:
    return HELPER.exists() and POLICY.exists()


def describe(action: str, args: list[str]) -> str:
    return DESCRIBE.get(action, action).format(args=" ".join(args) or "it").strip()


def parse_markers(text: str) -> list[tuple[str, list[str]]]:
    found = []
    for hit in MARKER.finditer(text or ""):
        action = hit.group("action").lower()
        if action in DESCRIBE:
            found.append((action, shlex.split(hit.group("args") or "")))
    return found


def strip_markers(text: str) -> str:
    return " ".join(MARKER.sub("", text or "").split())


def _audit(entry: dict) -> None:
    entry["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        AUDIT.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def run(action: str, args: list[str], timeout: float = 1800) -> tuple[bool, str]:
    """Run one helper action through pkexec. The caller has already asked the user;
    GNOME asks again for the password. Returns (ok, what happened, briefly)."""
    from assistant import permissions

    if action not in DESCRIBE:
        return False, f"{action} isn't something I can do as administrator."
    if permissions.state("system_admin") == "off":
        return False, "System admin is switched off in my permissions (nova permissions ask system_admin)."
    if not installed():
        return False, f"The root helper isn't installed yet: run sudo {sys.executable} {APP_DIR / 'main.py'} linux install-root"
    if not shutil.which("pkexec"):
        return False, "pkexec isn't installed (sudo apt install pkexec)."
    started = time.time()
    try:
        result = subprocess.run(["pkexec", str(HELPER), action, *args], capture_output=True, text=True,
                                timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        _audit({"action": action, "args": args, "result": "timeout"})
        return False, "That took too long and I stopped waiting for it."
    output = (result.stdout + result.stderr).strip()
    code = result.returncode
    outcome = "ok" if code == 0 else ("cancelled" if code in (126, 127) else f"exit {code}")
    _audit({"action": action, "args": args, "result": outcome, "seconds": round(time.time() - started, 1)})
    if code in (126, 127):
        return False, "The password prompt was cancelled, so nothing ran."
    last = " ".join(output.splitlines()[-3:])[:300]
    if code != 0:
        return False, f"It failed: {last or 'no reason given'}"
    return True, output[-3000:] if action in READ_ONLY else f"Done. {last}".strip()


# -- installing (as root, once) -------------------------------------------------------------
def install_cli() -> int:
    """`sudo nova linux install-root`: put the helper and its polkit policy in place."""
    if os.geteuid() != 0:
        print(f"Run this with sudo:\n  sudo {sys.executable} {APP_DIR / 'main.py'} linux install-root")
        return 1
    HELPER.parent.mkdir(parents=True, exist_ok=True)
    body = SOURCE.read_text(encoding="utf-8")
    if not body.startswith("#!/usr/bin/python3 -I"):
        body = "#!/usr/bin/python3 -I\n" + body
    tmp = HELPER.with_suffix(".new")
    tmp.write_text(body, encoding="utf-8")
    os.chown(tmp, 0, 0)
    os.chmod(tmp, 0o755)
    tmp.replace(HELPER)
    POLICY.parent.mkdir(parents=True, exist_ok=True)
    POLICY.write_text(POLICY_XML.replace("{helper}", str(HELPER)), encoding="utf-8")
    os.chown(POLICY, 0, 0)
    os.chmod(POLICY, 0o644)
    print(f"Installed {HELPER} (root-owned, 755)")
    print(f"Installed {POLICY} (every use asks for your password)")
    print("Audit log: /var/log/nova-root.log")
    return 0


def cli(argv: list[str]) -> int:
    """`nova linux root <action> [args]`: for a person at a terminal (or an agent the user
    asked); the password dialog still appears."""
    if not argv:
        print("actions: " + ", ".join(sorted(DESCRIBE)))
        return 0
    ok, message = run(argv[0], argv[1:])
    print(message)
    return 0 if ok else 1
