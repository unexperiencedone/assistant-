#!/usr/bin/python3 -I
"""nova-root-helper: the only thing Nova can run as root, and what it may do there.

Installed (by `sudo nova linux install-root`) as a root-owned copy at
/usr/local/libexec/nova-root-helper, and reached only through pkexec, so every run puts
GNOME's own authentication dialog in front of you. It is a copy on purpose: pkexec on a
file the user can edit (this repo) would let anything running as you rewrite what runs
as root. Updating it means running install-root again.

The rule is the phone bridge's: named actions, every argument validated, no "run a
command" entry. Adding a capability means adding an entry here and re-installing.
Every call is appended to /var/log/nova-root.log, allowed or refused.

Standard library only, run with -I: as root, nothing from the user's environment or
current folder may be imported.
"""

import datetime
import json
import os
import re
import subprocess
import sys

LOG = "/var/log/nova-root.log"
PACKAGE = re.compile(r"^[a-z0-9][a-z0-9+.\-]{0,99}$")
SNAP = re.compile(r"^[a-z0-9][a-z0-9\-]{0,39}$")
UNIT = re.compile(r"^[A-Za-z0-9@._\-]{1,100}(\.(service|socket|timer|target|path|mount))?$")
PORT = re.compile(r"^[0-9]{1,5}$")

# Stopping or disabling these ends the desktop session or locks the user out.
PROTECTED_UNITS = {"gdm", "gdm3", "display-manager", "dbus", "dbus-broker", "systemd-logind", "polkit",
                   "systemd-journald", "networkmanager", "systemd-udevd", "accounts-daemon", "ssh", "sshd"}

ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "DEBIAN_FRONTEND": "noninteractive"}


class Refused(Exception):
    pass


def _packages(args, pattern=PACKAGE, limit=20):
    if not args or len(args) > limit:
        raise Refused(f"give 1 to {limit} package names")
    for name in args:
        if not pattern.match(name):
            raise Refused(f"not a package name: {name!r}")
    return list(args)


def _unit(name):
    if not UNIT.match(name or ""):
        raise Refused(f"not a unit name: {name!r}")
    return name


def _base(unit):
    return unit.lower().rsplit(".", 1)[0]


def action_apt_install(args):
    return [["apt-get", "install", "-y", "--no-install-recommends", "--", *_packages(args)]]


def action_apt_remove(args):
    names = _packages(args)
    if any(n in ("sudo", "polkitd", "pkexec", "gnome-shell", "gdm3", "systemd", "apt", "dpkg", "linux-image-generic")
           for n in names):
        raise Refused("that package keeps the system usable; remove it by hand if you mean it")
    return [["apt-get", "remove", "-y", "--", *names]]


def action_apt_update(args):
    if args:
        raise Refused("apt-update takes no arguments")
    return [["apt-get", "update"]]


def action_apt_upgrade(args):
    if args:
        raise Refused("apt-upgrade takes no arguments")
    return [["apt-get", "update"], ["apt-get", "upgrade", "-y"]]


def action_dpkg_repair(args):
    if args:
        raise Refused("dpkg-repair takes no arguments")
    return [["dpkg", "--configure", "-a"], ["apt-get", "install", "-f", "-y"]]


def action_snap_install(args):
    classic = "--classic" in args
    names = _packages([a for a in args if a != "--classic"], SNAP, 5)
    return [["snap", "install", *(["--classic"] if classic else []), *names]]


def action_snap_remove(args):
    return [["snap", "remove", *_packages(args, SNAP, 5)]]


def action_service(args):
    if len(args) != 2:
        raise Refused("service <start|stop|restart|enable|disable|status> <unit>")
    verb, unit = args[0], _unit(args[1])
    if verb not in ("start", "stop", "restart", "enable", "disable", "status"):
        raise Refused(f"unknown service action {verb!r}")
    if verb in ("stop", "disable", "restart") and _base(unit) in PROTECTED_UNITS:
        raise Refused(f"{unit} runs the desktop session; {verb} it by hand if you mean it")
    return [["systemctl", verb, "--no-pager", unit]]


def action_journal(args):
    if not 1 <= len(args) <= 2:
        raise Refused("journal <unit> [lines]")
    lines = args[1] if len(args) == 2 else "80"
    if not lines.isdigit() or not 1 <= int(lines) <= 2000:
        raise Refused("lines must be 1..2000")
    return [["journalctl", "-u", _unit(args[0]), "-n", lines, "--no-pager"]]


def action_firewall_tailscale(args):
    """Nova's canvas port reachable over Tailscale only (what Windows' 'Private networks
    only' rule did): allow it on tailscale0, refuse it everywhere else."""
    if len(args) != 1 or not PORT.match(args[0]) or not 1 <= int(args[0]) <= 65535:
        raise Refused("firewall-tailscale <port>")
    port = args[0]
    return [["ufw", "allow", "in", "on", "tailscale0", "to", "any", "port", port, "proto", "tcp"],
            ["ufw", "deny", "in", "to", "any", "port", port, "proto", "tcp"]]


def action_firewall_status(args):
    if args:
        raise Refused("firewall-status takes no arguments")
    return [["ufw", "status", "verbose"]]


ACTIONS = {
    "apt-install": action_apt_install,
    "apt-remove": action_apt_remove,
    "apt-update": action_apt_update,
    "apt-upgrade": action_apt_upgrade,
    "dpkg-repair": action_dpkg_repair,
    "snap-install": action_snap_install,
    "snap-remove": action_snap_remove,
    "service": action_service,
    "journal": action_journal,
    "firewall-tailscale": action_firewall_tailscale,
    "firewall-status": action_firewall_status,
}


def _log(entry):
    entry["at"] = datetime.datetime.now().isoformat(timespec="seconds")
    entry["by_uid"] = os.environ.get("PKEXEC_UID", "?")
    try:
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def main(argv):
    if os.geteuid() != 0:
        print("nova-root-helper must run through pkexec", file=sys.stderr)
        return 126
    if not argv or argv[0] in ("-h", "--help", "list"):
        print("actions: " + ", ".join(sorted(ACTIONS)))
        return 0
    name, args = argv[0], argv[1:]
    builder = ACTIONS.get(name)
    if builder is None:
        _log({"action": name, "args": args, "result": "refused", "why": "unknown action"})
        print(f"refused: unknown action {name!r}", file=sys.stderr)
        return 2
    try:
        commands = builder(args)
    except Refused as why:
        _log({"action": name, "args": args, "result": "refused", "why": str(why)})
        print(f"refused: {why}", file=sys.stderr)
        return 2
    code = 0
    for command in commands:
        result = subprocess.run(command, env=ENV, stdin=subprocess.DEVNULL)
        code = result.returncode
        if code != 0:
            break
    _log({"action": name, "args": args, "result": "ok" if code == 0 else f"exit {code}"})
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
