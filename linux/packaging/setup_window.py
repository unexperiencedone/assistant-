#!/usr/bin/python3
"""Nova's setup window on Ubuntu, from Nova-Setup.deb. It runs install.sh, the same installer
the terminal download uses, as you and into your own home folder, and shows where it is.
Runs on Ubuntu's own Python: only GTK, nothing of Nova's.

    nova-setup             the window
    nova-setup --terminal  the installer in this terminal
"""

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(os.environ.get("NOVA_SETUP_FILES", "/usr/share/nova-assistant"))
INSTALLER = HERE / "nova-linux" / "install.sh"
HOME = Path(os.environ.get("NOVA_HOME") or Path.home() / ".local" / "share" / "nova")
# What install.sh prints when each part begins, and how the window says it.
STEPS = (("Copying Nova", "Copy Nova into your home folder"),
         ("Installing the Python parts", "Install its parts (a few minutes the first time)"),
         ("Setting up the desktop", "Set up the desktop, the shortcuts and a voice"))
COLOUR = re.compile(r"\x1b\[[0-9;]*m")


def version_in(folder):
    try:
        text = (folder / "assistant" / "__init__.py").read_text(encoding="utf-8")
        return re.search(r'__version__ = "([^"]+)"', text).group(1)
    except (OSError, AttributeError):
        return ""


def step_of(line):
    """Which step a line of the installer starts, or -1."""
    return next((i for i, (start, _name) in enumerate(STEPS) if line.startswith(start)), -1)


def run(on_line):
    """Run the installer; every line goes to `on_line`. Returns its exit code."""
    process = subprocess.Popen(["bash", str(INSTALLER)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace")
    for line in process.stdout:
        line = COLOUR.sub("", line).strip()
        if line:
            on_line(line)
    return process.wait()


def window():
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib, Gtk

    new, old = version_in(HERE / "nova-linux" / "app"), version_in(HOME)

    class Setup(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="tech.kaiketsu.nova.setup")
            self.at = -1
            self.running = False

        def do_activate(self):
            if self.get_active_window():
                self.get_active_window().present()
                return
            self.win = Gtk.ApplicationWindow(application=self, title="Set up Nova", default_width=520, resizable=False)
            self.win.connect("close-request", lambda *_: self.running)   # not in the middle of installing
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=26, margin_bottom=24,
                          margin_start=30, margin_end=30)
            self.win.set_child(box)
            icon = HERE / "nova-linux" / "app" / "assistant" / "ui" / "nova-app.png"
            if icon.exists():
                box.append(Gtk.Image(file=str(icon), pixel_size=72, halign=Gtk.Align.START))
            self.title = Gtk.Label(xalign=0, wrap=True, css_classes=["title-1"])
            self.text = Gtk.Label(xalign=0, wrap=True, max_width_chars=52)
            box.append(self.title)
            box.append(self.text)
            self.steps = []
            self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
            for _start, name in STEPS:
                row = Gtk.Box(spacing=10)
                mark = Gtk.Image(icon_name="radio-symbolic")
                row.append(mark)
                row.append(Gtk.Label(label=name, xalign=0, wrap=True))
                self.steps.append(mark)
                self.list.append(row)
            box.append(self.list)
            self.bar = Gtk.ProgressBar(visible=False)
            box.append(self.bar)
            self.log = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            scroll = Gtk.ScrolledWindow(child=self.log, min_content_height=150)
            self.details = Gtk.Expander(label="Details", child=scroll, visible=False)
            box.append(self.details)
            buttons = Gtk.Box(spacing=10, halign=Gtk.Align.END)
            self.other = Gtk.Button(label="Not now")
            self.main = Gtk.Button(css_classes=["suggested-action"])
            buttons.append(self.other)
            buttons.append(self.main)
            box.append(buttons)
            self.other_id = self.other.connect("clicked", lambda *_: self.win.close())
            self.main_id = self.main.connect("clicked", lambda *_: self.install())
            if old and old != new:
                self.say(f"Update Nova to {new}", f"You have {old}. Your settings, keys and history stay.", "Update")
            elif old:
                self.say(f"Nova {new} is installed", "You can install it again to repair it. Your settings, keys and "
                         "history stay.", "Install again")
            else:
                self.say(f"Set up Nova {new}", "Nova goes into your home folder and starts when you sign in. "
                         "It needs the internet for a few minutes.", "Install")
            self.win.present()

        def say(self, title, text, button=""):
            self.title.set_label(title)
            self.text.set_label(text)
            self.main.set_visible(bool(button))
            self.main.set_label(button)

        def on_main(self, action):
            self.main.disconnect(self.main_id)
            self.main_id = self.main.connect("clicked", lambda *_: action())

        def install(self):
            self.running, self.at = True, -1
            self.say("Setting Nova up", "You can keep using your computer.")
            self.other.set_visible(False)
            for mark in self.steps:
                mark.set_from_icon_name("radio-symbolic")
            self.log.get_buffer().set_text("")
            for part in (self.list, self.bar, self.details):
                part.set_visible(True)
            GLib.timeout_add(120, self.pulse)
            threading.Thread(target=self.work, daemon=True).start()

        def pulse(self):
            if self.running:
                self.bar.pulse()
            return self.running

        def work(self):
            try:
                code = run(lambda line: GLib.idle_add(self.line, line))
            except OSError as error:
                GLib.idle_add(self.line, str(error))
                code = 1
            GLib.idle_add(self.done, code)

        def line(self, text):
            buffer = self.log.get_buffer()
            buffer.insert(buffer.get_end_iter(), text + "\n")
            self.log.scroll_to_iter(buffer.get_end_iter(), 0, False, 0, 0)
            step = step_of(text)
            if step > self.at:
                self.at = step
                for i, mark in enumerate(self.steps):
                    mark.set_from_icon_name("object-select-symbolic" if i < step else
                                            "media-playback-start-symbolic" if i == step else "radio-symbolic")
            return False

        def done(self, code):
            self.running = False
            self.bar.set_visible(False)
            self.other.set_visible(True)
            self.other.set_label("Close")
            if code:
                self.details.set_expanded(True)
                self.say("Nova isn't installed yet", "Something went wrong. The last lines below say what. Check the "
                         "internet connection and try again.", "Try again")
                self.on_main(self.install)
                return False
            for mark in self.steps:
                mark.set_from_icon_name("object-select-symbolic")
            if old:
                self.say(f"Nova {new} is ready", "Restart Nova to use the new version.", "Restart Nova")
                self.on_main(self.restart)
            else:
                self.say("One step left", "Log out and back in once, so GNOME loads Nova's extension. Nova then starts "
                         "by itself. In its Connections screen, add a free Groq or NVIDIA key so it can think.", "Log out")
                self.on_main(lambda: subprocess.Popen(["gnome-session-quit", "--logout"]))   # GNOME asks first
            return False

        def restart(self):
            subprocess.Popen(["systemctl", "--user", "restart", "nova.service"])
            self.win.close()

    return Setup().run([])


def main(argv):
    if not INSTALLER.exists():
        print(f"{INSTALLER} is missing: install Nova-Setup.deb again.")
        return 1
    if os.geteuid() == 0:
        print("Run this as yourself, not as root: Nova goes into your own home folder.")
        return 1
    if "--terminal" in argv:
        return subprocess.call([shutil.which("bash") or "/bin/bash", str(INSTALLER)])
    return window()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
