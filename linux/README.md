# Nova on Linux

For Ubuntu with GNOME on Wayland. The shared program is in `../assistant/`; the Windows half
is in `../windows/` and is never needed, or shipped, here.

| Path | What it is |
|:--|:--|
| `nova_linux/` | the Python that calls GNOME, D-Bus, PipeWire and `/proc`, one file per job |
| `nova_linux/features.py` | what works here: "yes", "partly" or "no" for each feature |
| `gnome-shell/` | Nova's own GNOME Shell extension |
| `automations/` | automations that only make sense here (Spotify, Calculator, the Claude app, Antigravity) |
| `requirements.txt` | the shared requirements plus the Linux ones |
| `packaging/` | `package.sh` builds both downloads, `install.sh` installs, `setup_window.py` is the window around it |
| `tests/` | tests of the Linux half |
| `NOTES.md` | how Nova moved to Linux: what replaced what, and why |

## Run it from a checkout

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r linux/requirements.txt
.venv/bin/python main.py linux setup     # accessibility, the extension, `nova`, shortcuts, voice
# log out and back in once, then:
nova
nova linux status                        # what is in place and what is left
```

## Test and package

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m unittest discover -s linux/tests
linux/packaging/package.sh               # the last commit -> dist/Nova-Setup.deb and dist/Nova-Linux.tar.gz
```

`package.sh` stops with an error if anything from `windows/` gets into it. The rules for
adding something are the same as in [windows/README.md](../windows/README.md), the other way
round: Linux code goes in `nova_linux/` only, and `features.py` says what works.
