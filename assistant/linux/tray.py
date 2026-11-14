"""Nova's tray icon on GNOME: a StatusNotifierItem with a dbusmenu, spoken over D-Bus.

pystray needs the AyatanaAppIndicator typelib (not installed here) and a GTK main loop,
and pywebview already runs GTK's loop on the main thread: two owners for one loop is
how tray menus stop responding. The protocol under all of them is small, so this speaks
it directly through Gio on a private GLib main context in its own thread. Ubuntu's
AppIndicator extension (on by default) draws it in the top bar.

The class mirrors the parts of pystray.Icon that ui/shell.py uses: run_detached(), stop(),
`icon` and `title` as settable properties, notify(text, title), and menu items whose
label, checked and enabled state may be callables, re-read every time the menu opens.
"""

from __future__ import annotations

import itertools
import logging
import os
import threading
import warnings
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger("nova.linux.tray")

_ids = itertools.count(1)

SNI_XML = """<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
  <property name="WindowId" type="i" access="read"/><property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionIconName" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/><signal name="NewTitle"/><signal name="NewToolTip"/>
  <signal name="NewStatus"><arg type="s"/></signal>
</interface></node>"""

MENU_XML = """<node><interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
    <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
    <arg type="a(ia{sv})" direction="out"/></method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
    <arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
    <arg type="ai" direction="out"/></method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
</interface></node>"""

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"


@dataclass
class MenuItem:
    label: str | Callable[[Any], str] = ""
    action: Callable[[], None] | None = None
    checked: Callable[[Any], bool] | None = None
    enabled: Callable[[Any], bool] | None = None
    default: bool = False
    separator: bool = False


SEPARATOR = MenuItem(separator=True)


def _pixmap(image) -> list[tuple[int, int, bytes]]:
    """PIL image -> SNI's ARGB32, network byte order, at the sizes panels ask for."""
    out = []
    for size in (22, 32, 48):
        rgba = image.convert("RGBA").resize((size, size))
        raw = rgba.tobytes()
        argb = bytearray(len(raw))
        argb[0::4], argb[1::4], argb[2::4], argb[3::4] = raw[3::4], raw[0::4], raw[1::4], raw[2::4]
        out.append((size, size, bytes(argb)))
    return out


class Tray:
    def __init__(self, ident: str, image, title: str, items: list[MenuItem]) -> None:
        self.ident = ident
        self._image = image
        self._title = title
        self.items = items
        self._conn = None
        self._loop = None
        self._revision = 1
        self._ready = threading.Event()
        self.visible = False

    # -- pystray-shaped API ----------------------------------------------------------------
    @property
    def icon(self):
        return self._image

    @icon.setter
    def icon(self, image) -> None:
        self._image = image
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewIcon")

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, text: str) -> None:
        self._title = text
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewTitle")
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewToolTip")
        self._menu_changed()

    def notify(self, text: str, title: str = "") -> None:
        from .session import notify

        notify(title or self.ident, text)

    def run_detached(self) -> None:
        threading.Thread(target=self._run, name="tray", daemon=True).start()
        self._ready.wait(3)

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.quit()

    # -- D-Bus -----------------------------------------------------------------------------
    def _run(self) -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib

            context = GLib.MainContext()
            context.push_thread_default()
            conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
            menu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                conn.register_object(ITEM_PATH, sni, self._sni_call, self._sni_prop, None)
                conn.register_object(MENU_PATH, menu, self._menu_call, self._menu_prop, None)
            name = f"org.kde.StatusNotifierItem-{os.getpid()}-{next(_ids)}"
            Gio.bus_own_name_on_connection(conn, name, Gio.BusNameOwnerFlags.NONE, None, None)
            self._conn = conn
            self._loop = GLib.MainLoop(context)
            # On this thread's own context: GLib.idle_add would queue it on the global
            # default context, which nothing runs here, and the icon would never appear.
            source = GLib.idle_source_new()
            source.set_callback(lambda *_: self._register(name))
            source.attach(context)
        except Exception as error:
            log.warning("no tray icon: %s", error)
            self._ready.set()
            return
        self._loop.run()   # _register sets _ready once the panel has answered

    def _register(self, name: str) -> bool:
        from gi.repository import Gio, GLib

        try:
            self._conn.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
                                 "org.kde.StatusNotifierWatcher", "RegisterStatusNotifierItem",
                                 GLib.Variant("(s)", (name,)), None, Gio.DBusCallFlags.NONE, 3000, None)
            self.visible = True
        except Exception as error:
            log.warning("no tray to show the icon in (GNOME's AppIndicator extension off?): %s", error)
        finally:
            self._ready.set()
        return False

    def _emit(self, path: str, iface: str, signal: str, params=None) -> None:
        if self._conn is None:
            return
        try:
            self._conn.emit_signal(None, path, iface, signal, params)
        except Exception:
            pass

    def _sni_prop(self, _conn, _sender, _path, _iface, name):
        from gi.repository import GLib

        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", self.ident),
            "Title": GLib.Variant("s", self._title), "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0), "IconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""), "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }
        if name == "IconPixmap":
            return GLib.Variant("a(iiay)", _pixmap(self._image))
        if name == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)", ("", [], self._title, ""))
        return values.get(name)

    def _sni_call(self, _conn, _sender, _path, _iface, method, _params, invocation) -> None:
        if method in ("Activate", "SecondaryActivate"):
            default = next((i for i in self.items if i.default and i.action), None)
            if default is not None:
                threading.Thread(target=default.action, daemon=True).start()
        invocation.return_value(None)

    # -- the menu -------------------------------------------------------------------------
    def _props(self, item: MenuItem):
        from gi.repository import GLib

        if item.separator:
            return {"type": GLib.Variant("s", "separator")}
        label = item.label(item) if callable(item.label) else item.label
        props = {"label": GLib.Variant("s", label),
                 "enabled": GLib.Variant("b", bool(item.enabled(item)) if item.enabled else True),
                 "visible": GLib.Variant("b", True)}
        if item.checked is not None:
            props["toggle-type"] = GLib.Variant("s", "checkmark")
            props["toggle-state"] = GLib.Variant("i", 1 if item.checked(item) else 0)
        return props

    def _layout(self):
        from gi.repository import GLib

        children = [GLib.Variant("(ia{sv}av)", (index, self._props(item), []))
                    for index, item in enumerate(self.items, start=1)]
        return (0, {"children-display": GLib.Variant("s", "submenu")}, children)

    def _menu_changed(self) -> None:
        from gi.repository import GLib

        self._revision += 1
        self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (self._revision, 0)))

    def _menu_prop(self, _conn, _sender, _path, _iface, name):
        from gi.repository import GLib

        return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(name)

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation) -> None:
        from gi.repository import GLib

        args = params.unpack() if params is not None else ()
        try:
            if method == "GetLayout":
                invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, self._layout())))
            elif method == "GetGroupProperties":
                ids = args[0] or list(range(1, len(self.items) + 1))
                rows = [(i, self._props(self.items[i - 1])) for i in ids if 1 <= i <= len(self.items)]
                invocation.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
            elif method == "GetProperty":
                index, key = args
                props = self._props(self.items[index - 1]) if 1 <= index <= len(self.items) else {}
                invocation.return_value(GLib.Variant("(v)", (props.get(key, GLib.Variant("s", "")),)))
            elif method == "Event":
                index, event = args[0], args[1]
                if event == "clicked" and 1 <= index <= len(self.items):
                    item = self.items[index - 1]
                    if item.action and not item.separator:
                        threading.Thread(target=self._fire, args=(item,), daemon=True).start()
                invocation.return_value(None)
            elif method == "EventGroup":
                for index, event, _data, _ts in args[0]:
                    if event == "clicked" and 1 <= index <= len(self.items) and self.items[index - 1].action:
                        threading.Thread(target=self._fire, args=(self.items[index - 1],), daemon=True).start()
                invocation.return_value(GLib.Variant("(ai)", ([],)))
            elif method == "AboutToShow":
                invocation.return_value(GLib.Variant("(b)", (True,)))   # labels are live: always re-read
            elif method == "AboutToShowGroup":
                invocation.return_value(GLib.Variant("(aiai)", (list(args[0]), [])))
            else:
                invocation.return_value(None)
        except Exception as error:
            log.debug("tray menu %s failed: %s", method, error)
            invocation.return_dbus_error("org.freedesktop.DBus.Error.Failed", str(error))

    def _fire(self, item: MenuItem) -> None:
        try:
            item.action()
        finally:
            self._menu_changed()
