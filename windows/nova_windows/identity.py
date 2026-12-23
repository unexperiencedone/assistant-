"""Who Nova is to Windows: the name and icon on its taskbar button and its notifications,
and how it starts at logon.

Run from source, Nova is python.exe to Windows, so the taskbar groups it as "Python
3.11" with Python's logo. Windows asks two things instead of the executable:

    the process's AppUserModelID   set first thing, before any window exists
    a Start Menu shortcut          carrying that same ID, the name "Nova" and the icon

With both, the taskbar button, its right-click menu, pinning and notifications all say
Nova with the N. The shortcut also launches Nova (tray mode), so it is a real Start Menu
entry rather than a stub. A built Nova.exe gets the same treatment.

Autostart is a Task Scheduler task rather than the Startup folder or the Run key: it can
delay start until the desktop has settled, restart Nova if it crashes, and it runs as the
current user with normal privileges (no UAC prompt).
"""

from __future__ import annotations

import getpass
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from assistant.paths import APP_DIR, FROZEN
from . import process

log = logging.getLogger("nova.identity")

APP_ID = "Kaiketsu.Nova"
SHORTCUT_NAME = "Nova.lnk"


def set_app_id() -> bool:
    """Before any window: from here on this process is Nova to the taskbar."""
    try:
        import ctypes

        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID) == 0
    except Exception as error:
        log.warning("couldn't set the app id: %s", error)
        return False


def _launcher() -> tuple[str, str, str]:
    """(target, arguments, working folder) that start Nova in the tray."""
    from assistant.paths import APP_DIR

    if getattr(sys, "frozen", False):
        return sys.executable, "--tray", str(APP_DIR)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    target = pythonw if pythonw.exists() else Path(sys.executable)
    return str(target), f'"{APP_DIR / "main.py"}" --tray', str(APP_DIR)


def shortcut_path() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / SHORTCUT_NAME


def ensure_entry() -> bool:
    """Write the Start Menu shortcut if it is missing or out of date. Cheap when current."""
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        from win32com.shell import shell

        from assistant.paths import resource_path

        icon = resource_path("assistant", "ui", "nova.ico")
        target, arguments, folder = _launcher()
        path = shortcut_path()

        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        persist = link.QueryInterface(pythoncom.IID_IPersistFile)
        if path.exists():
            try:
                persist.Load(str(path))
                store = link.QueryInterface(propsys.IID_IPropertyStore)
                current = store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue()
                if (link.GetPath(0)[0].lower() == target.lower() and link.GetArguments() == arguments
                        and current == APP_ID and link.GetIconLocation()[0].lower() == str(icon).lower()):
                    return True
            except Exception:
                pass   # unreadable or someone else's: write ours over it
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
            persist = link.QueryInterface(pythoncom.IID_IPersistFile)
        link.SetPath(target)
        link.SetArguments(arguments)
        link.SetWorkingDirectory(folder)
        link.SetDescription("Nova, your personal butler")
        if icon.exists():
            link.SetIconLocation(str(icon), 0)
        store = link.QueryInterface(propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID))
        store.Commit()
        path.parent.mkdir(parents=True, exist_ok=True)
        persist.Save(str(path), True)
        return True
    except Exception as error:   # identity is cosmetic: never stop Nova over it
        log.warning("couldn't write the Start Menu shortcut: %s", error)
        return False


# -- autostart --------------------------------------------------------------------------
TASK_NAME = "Nova Voice Assistant"


def launch_command() -> tuple[str, str]:
    """(program, arguments) that start Nova hidden in the tray, without a console window."""
    if FROZEN:
        return str(APP_DIR / "Nova.exe"), "--tray"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    program = pythonw if pythonw.exists() else Path(sys.executable)
    return str(program), f'"{APP_DIR / "main.py"}" --tray'


def task_xml(program: str, arguments: str, delay_seconds: int = 20) -> str:
    user = f"{_domain()}\\{getpass.getuser()}"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Starts the Nova voice assistant in the system tray when you sign in.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(user)}</UserId>
      <Delay>PT{delay_seconds}S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(APP_DIR))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _domain() -> str:
    return os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME") or "."


def _schtasks(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, errors="replace",
                          **process.QUIET)


def autostart_install(delay_seconds: int = 20) -> tuple[bool, str]:
    program, arguments = launch_command()
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "nova-task.xml"
        xml_path.write_text(task_xml(program, arguments, delay_seconds), encoding="utf-16")
        result = _schtasks("/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F")
    message = (result.stdout or result.stderr).strip()
    if result.returncode != 0:
        return False, message
    return True, f"{message}\nAt logon (after {delay_seconds}s): {program} {arguments}"


def autostart_remove() -> tuple[bool, str]:
    result = _schtasks("/Delete", "/TN", TASK_NAME, "/F")
    return result.returncode == 0, (result.stdout or result.stderr).strip()


def autostart_status() -> tuple[bool, str]:
    result = _schtasks("/Query", "/TN", TASK_NAME, "/V", "/FO", "LIST")
    if result.returncode != 0:
        return False, "Autostart is not installed."
    wanted = ("Status:", "Next Run Time:", "Last Run Time:", "Last Result:", "Task To Run:", "Logon Mode:")
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith(wanted)]
    return True, "\n".join(lines)
