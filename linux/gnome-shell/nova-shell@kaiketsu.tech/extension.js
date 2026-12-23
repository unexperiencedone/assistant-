// Nova Shell Bridge: what Windows handed Nova for free, asked of GNOME Shell instead.
//
// On Wayland an ordinary program cannot see which window is in front, read the
// clipboard while it isn't focused, press keys in another app, put its own window on a
// chosen monitor or keep it above the others, or take a screenshot without a dialog.
// GNOME Shell is the compositor, so it can do all of them. This extension does exactly
// those things and nothing else, on the session bus, for Nova (linux/nova_linux/shell.py).
//
// Every method answers with plain values or a JSON string, and every one fails soft:
// a probe that throws must never take the shell down with it.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const BUS_NAME = 'org.kaiketsu.NovaShell';
const OBJECT_PATH = '/org/kaiketsu/NovaShell';
const VERSION = '3';   // 3: PrimaryOrigin

const IFACE = `
<node>
  <interface name="org.kaiketsu.NovaShell">
    <method name="Version"><arg type="s" direction="out" name="version"/></method>
    <method name="Windows"><arg type="s" direction="out" name="json"/></method>
    <method name="Focused"><arg type="s" direction="out" name="json"/></method>
    <method name="Monitors"><arg type="s" direction="out" name="json"/></method>
    <method name="Activate">
      <arg type="t" direction="in" name="id"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Minimize">
      <arg type="t" direction="in" name="id"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Maximize">
      <arg type="t" direction="in" name="id"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Close">
      <arg type="t" direction="in" name="id"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="MoveToMonitor">
      <arg type="t" direction="in" name="id"/><arg type="i" direction="in" name="monitor"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="PlaceByTitle">
      <arg type="s" direction="in" name="title"/>
      <arg type="i" direction="in" name="x"/><arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="width"/><arg type="i" direction="in" name="height"/>
      <arg type="b" direction="in" name="above"/><arg type="b" direction="in" name="focus"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ClipboardSequence"><arg type="u" direction="out" name="sequence"/></method>
    <method name="PrimaryOrigin"><arg type="s" direction="out" name="json"/></method>
    <method name="GetClipboard">
      <arg type="s" direction="in" name="which"/><arg type="s" direction="out" name="json"/>
    </method>
    <method name="SetClipboard">
      <arg type="s" direction="in" name="text"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Keys">
      <arg type="a(ub)" direction="in" name="events"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Screenshot">
      <arg type="s" direction="in" name="path"/>
      <arg type="i" direction="in" name="x"/><arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="width"/><arg type="i" direction="in" name="height"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ScreencastStart">
      <arg type="s" direction="in" name="template"/>
      <arg type="i" direction="in" name="x"/><arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="width"/><arg type="i" direction="in" name="height"/>
      <arg type="i" direction="in" name="framerate"/><arg type="b" direction="in" name="cursor"/>
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="ScreencastStop"><arg type="b" direction="out" name="ok"/></method>
    <method name="Point">
      <arg type="s" direction="in" name="json"/><arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Unpoint"><arg type="b" direction="out" name="ok"/></method>
    <signal name="FocusChanged"><arg type="s" name="json"/></signal>
  </interface>
</node>`;

// Password managers mark what they copy; clipboard history tools honour the marks, so
// does Nova (the same rule assistant/afterthought/capture.py follows on Windows).
const SECRET_MIMETYPES = ['x-kde-passwordManagerHint', 'application/x-nspasteboard-concealed-type'];

function windowInfo(win) {
    const rect = win.get_frame_rect();
    // The buffer includes client-side shadows; GTK 4 measures its controls from there.
    const buffer = win.get_buffer_rect();
    let appId = '';
    try {
        appId = Shell.WindowTracker.get_default().get_window_app(win)?.get_id() ?? '';
    } catch {}
    return {
        id: win.get_id(),
        title: win.get_title() ?? '',
        wm_class: win.get_wm_class() ?? '',
        app_id: appId,
        pid: win.get_pid(),
        x: rect.x, y: rect.y, width: rect.width, height: rect.height,
        buffer: [buffer.x, buffer.y, buffer.width, buffer.height],
        client_side: win.is_client_decorated ? win.is_client_decorated() : null,
        monitor: win.get_monitor(),
        minimized: win.minimized,
        focused: win.has_focus(),
        above: win.is_above(),
    };
}

function normalWindows() {
    return global.get_window_actors()
        .map(actor => actor.meta_window)
        .filter(win => win && !win.is_skip_taskbar() &&
            [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG, Meta.WindowType.UTILITY].includes(win.get_window_type()));
}

function byId(id) {
    return global.get_window_actors().map(a => a.meta_window).find(w => w && w.get_id() === id) ?? null;
}

class NovaShell {
    constructor() {
        this._clipboardSequence = 0;
        this._primaryOrigin = null;
        this._selectionId = global.display.get_selection().connect('owner-changed', (_sel, type) => {
            if (type === Meta.SelectionType.SELECTION_CLIPBOARD)
                this._clipboardSequence++;
            else if (type === Meta.SelectionType.SELECTION_PRIMARY)
                this._notePrimary();
        });
        this._keyboard = null;
    }

    // Which window made the current PRIMARY selection, and when. PRIMARY is simply the
    // last text highlighted anywhere, so without this Nova's overlay quoted text selected
    // in a terminal an hour earlier as if it were selected in Files (2026-12-05), and
    // text highlighted in a private app could surface under another one.
    _notePrimary() {
        try {
            const win = global.display.focus_window;
            this._primaryOrigin = {
                id: win ? win.get_id() : 0,
                pid: win ? win.get_pid() : 0,
                title: win ? (win.get_title() ?? '') : '',
                wm_class: win ? (win.get_wm_class() ?? '') : '',
                at: Date.now(),
            };
        } catch (e) {
            this._primaryOrigin = null;
        }
    }

    PrimaryOrigin() {
        try {
            if (!this._primaryOrigin)
                return '{}';
            return JSON.stringify({...this._primaryOrigin, age_ms: Date.now() - this._primaryOrigin.at});
        } catch (e) {
            return '{}';
        }
    }

    destroy() {
        global.display.get_selection().disconnect(this._selectionId);
        this._keyboard = null;
        this.Unpoint();
    }

    // Nova pointing at something on screen: a ring round each target and a short label
    // beside it, drawn in the shell's own top layer, over every window, so it sits on
    // the real app rather than on a picture of it. None of it is reactive and none of it
    // joins the input region: clicks go straight through to the app underneath.
    // json: {"targets": [{"x", "y", "width", "height", "label"}], "seconds": 8}
    Point(json) {
        this.Unpoint();
        let spec;
        try {
            spec = JSON.parse(json);
        } catch {
            return false;
        }
        const targets = (spec.targets ?? []).filter(t => t.width > 0 && t.height > 0).slice(0, 6);
        if (!targets.length)
            return false;
        const layer = new St.Widget({name: 'nova-pointer', reactive: false, can_focus: false});
        // No options: GNOME 50 has no input region to stay out of ("affectsInputRegion" is gone);
        // an actor that isn't reactive never receives a click, so clicks reach the window below.
        Main.layoutManager.addTopChrome(layer);
        const stageW = global.stage.width, stageH = global.stage.height;
        const PAD = 6;
        for (const t of targets) {
            const ring = new St.Widget({
                reactive: false,
                style: 'border: 4px solid #ff1f6f; background-color: rgba(255, 31, 111, 0.10);',
                x: t.x - PAD, y: t.y - PAD, width: t.width + 2 * PAD, height: t.height + 2 * PAD,
            });
            layer.add_child(ring);
            // A thin ink line inside the pink one, so the ring reads on pink pages too.
            ring.add_child(new St.Widget({
                reactive: false, style: 'border: 2px solid #0d0d0d;',
                x: 0, y: 0, width: t.width + 2 * PAD - 8, height: t.height + 2 * PAD - 8,
            }));
            if (t.label) {
                const label = new St.Label({
                    text: String(t.label).slice(0, 140), reactive: false,
                    style: 'background-color: #f5f5f2; color: #0d0d0d; border: 3px solid #0d0d0d; ' +
                           'padding: 6px 10px; font-weight: bold; font-size: 15px;',
                });
                label.clutter_text.line_wrap = true;
                layer.add_child(label);
                const [, natW] = label.get_preferred_width(-1);
                const w = Math.min(natW, 360);
                label.set_width(w);
                const [, natH] = label.get_preferred_height(w);
                // Below the target if there's room, else above; kept on screen sideways.
                let y = t.y + t.height + PAD + 8;
                if (y + natH > stageH - 4)
                    y = Math.max(4, t.y - PAD - 8 - natH);
                const x = Math.max(4, Math.min(t.x + t.width / 2 - w / 2, stageW - w - 4));
                label.set_position(Math.round(x), Math.round(y));
            }
            // Two slow pulses to catch the eye, then it holds still.
            ring.set_pivot_point(0.5, 0.5);
            ring.opacity = 0;
            ring.ease({
                opacity: 255, duration: 180, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {
                    ring.ease({scale_x: 1.08, scale_y: 1.08, duration: 360, mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
                        repeatCount: 3, autoReverse: true});
                },
            });
        }
        this._pointer = layer;
        const seconds = Math.max(1, Math.min(Number(spec.seconds) || 8, 120));
        this._pointerTimer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._pointerTimer = 0;
            this.Unpoint();
            return GLib.SOURCE_REMOVE;
        });
        return true;
    }

    Unpoint() {
        if (this._pointerTimer) {
            GLib.source_remove(this._pointerTimer);
            this._pointerTimer = 0;
        }
        if (this._pointer) {
            try {
                Main.layoutManager.removeChrome(this._pointer);
            } catch {}
            this._pointer.destroy();
            this._pointer = null;
        }
        return true;
    }

    Version() {
        return VERSION;
    }

    Windows() {
        try {
            return JSON.stringify(normalWindows().map(windowInfo));
        } catch (e) {
            return '[]';
        }
    }

    Focused() {
        try {
            const win = global.display.focus_window;
            return win ? JSON.stringify(windowInfo(win)) : '{}';
        } catch (e) {
            return '{}';
        }
    }

    Monitors() {
        const display = global.display;
        const monitors = [];
        for (let i = 0; i < display.get_n_monitors(); i++) {
            const g = display.get_monitor_geometry(i);
            monitors.push({index: i, x: g.x, y: g.y, width: g.width, height: g.height,
                scale: display.get_monitor_scale(i), primary: i === display.get_primary_monitor()});
        }
        return JSON.stringify(monitors);
    }

    Activate(id) {
        const win = byId(id);
        if (!win)
            return false;
        if (win.minimized)
            win.unminimize();
        win.activate(global.get_current_time());
        return true;
    }

    Minimize(id) {
        const win = byId(id);
        if (!win || !win.can_minimize())
            return false;
        win.minimize();
        return true;
    }

    Maximize(id) {
        const win = byId(id);
        if (!win || !win.can_maximize())
            return false;
        win.maximize();
        return true;
    }

    Close(id) {
        const win = byId(id);
        if (!win)
            return false;
        win.delete(global.get_current_time());
        return true;
    }

    MoveToMonitor(id, monitor) {
        const win = byId(id);
        if (!win || monitor < 0 || monitor >= global.display.get_n_monitors())
            return false;
        win.move_to_monitor(monitor);
        return true;
    }

    // Nova's own windows (the overlay, the reader) by title: a Wayland client may not
    // position itself, so the overlay asked to cover a monitor is placed from here.
    PlaceByTitle(title, x, y, width, height, above, focus) {
        const win = normalWindows().find(w => w.get_title() === title) ??
            global.get_window_actors().map(a => a.meta_window).find(w => w && w.get_title() === title);
        if (!win)
            return false;
        if (win.minimized)
            win.unminimize();
        if (width > 0 && height > 0) {
            if (win.get_maximized && win.get_maximized())
                win.unmaximize();
            win.move_resize_frame(true, x, y, width, height);
        }
        if (above)
            win.make_above();
        else if (win.is_above())
            win.unmake_above();
        if (focus)
            win.activate(global.get_current_time());
        return true;
    }

    ClipboardSequence() {
        return this._clipboardSequence;
    }

    GetClipboardAsync([which], invocation) {
        const type = which === 'primary' ? St.ClipboardType.PRIMARY : St.ClipboardType.CLIPBOARD;
        const clipboard = St.Clipboard.get_default();
        let mimetypes = [];
        try {
            mimetypes = clipboard.get_mimetypes(type) ?? [];
        } catch {}
        if (mimetypes.some(m => SECRET_MIMETYPES.includes(m))) {
            invocation.return_value(new GLib.Variant('(s)', [JSON.stringify({secret: true, text: ''})]));
            return;
        }
        clipboard.get_text(type, (_clip, text) => {
            invocation.return_value(new GLib.Variant('(s)', [JSON.stringify({secret: false, text: text ?? ''})]));
        });
    }

    SetClipboard(text) {
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
        return true;
    }

    // [(keyval, pressed), ...], keyvals worked out by Nova (Gdk names). Sent a few
    // milliseconds apart, as a person's would be: some apps drop a burst.
    KeysAsync([events], invocation) {
        try {
            if (!this._keyboard) {
                const seat = Clutter.get_default_backend().get_default_seat();
                this._keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
            }
        } catch (e) {
            invocation.return_value(new GLib.Variant('(b)', [false]));
            return;
        }
        let i = 0;
        const step = () => {
            if (i >= events.length) {
                invocation.return_value(new GLib.Variant('(b)', [true]));
                return GLib.SOURCE_REMOVE;
            }
            const [keyval, pressed] = events[i++];
            try {
                this._keyboard.notify_keyval(GLib.get_monotonic_time(), keyval,
                    pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
            } catch {}
            return GLib.SOURCE_CONTINUE;
        };
        GLib.timeout_add(GLib.PRIORITY_DEFAULT, 8, step);
    }

    // A PNG of one rectangle of the stage (a whole monitor for the overlay). Without the
    // shell's own call, every screenshot on Wayland goes through a permission dialog.
    async ScreenshotAsync([path, x, y, width, height], invocation) {
        try {
            const file = Gio.File.new_for_path(path);
            const stream = file.replace(null, false, Gio.FileCreateFlags.NONE, null);
            const shot = new Shell.Screenshot();
            if (width > 0 && height > 0)
                await shot.screenshot_area(x, y, width, height, stream);
            else
                await shot.screenshot(false, stream);
            stream.close(null);
            invocation.return_value(new GLib.Variant('(b)', [true]));
        } catch (e) {
            invocation.return_value(new GLib.Variant('(b)', [false]));
        }
    }
}

// GNOME's own recorder (org.gnome.Shell.Screencast) only takes calls from GNOME Shell,
// which is what an extension is. So Nova records the screen the way the Print Screen
// menu does: no permission dialog, and the shell's red recording dot while it runs.
const SCREENCAST = ['org.gnome.Shell.Screencast', '/org/gnome/Shell/Screencast', 'org.gnome.Shell.Screencast'];

function screencastCall(method, params, signature) {
    return new Promise((resolve, reject) => {
        Gio.DBus.session.call(...SCREENCAST, method, params, new GLib.VariantType(signature),
            Gio.DBusCallFlags.NONE, -1, null, (conn, res) => {
                try {
                    resolve(conn.call_finish(res).deepUnpack());
                } catch (e) {
                    reject(e);
                }
            });
    });
}

NovaShell.prototype.ScreencastStartAsync = async function ([template, x, y, width, height, framerate, cursor], invocation) {
    const options = {
        'framerate': new GLib.Variant('i', framerate > 0 ? framerate : 30),
        'draw-cursor': new GLib.Variant('b', cursor),
    };
    try {
        let result;
        if (width > 0 && height > 0)
            result = await screencastCall('ScreencastArea',
                new GLib.Variant('(iiiisa{sv})', [x, y, width, height, template, options]), '(bs)');
        else
            result = await screencastCall('Screencast', new GLib.Variant('(sa{sv})', [template, options]), '(bs)');
        const [ok, path] = result;
        invocation.return_value(new GLib.Variant('(s)', [JSON.stringify({ok, path, error: ''})]));
    } catch (e) {
        invocation.return_value(new GLib.Variant('(s)', [JSON.stringify({ok: false, path: '', error: `${e.message}`})]));
    }
};

NovaShell.prototype.ScreencastStopAsync = async function (_params, invocation) {
    try {
        const [ok] = await screencastCall('StopScreencast', null, '(b)');
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    } catch (e) {
        invocation.return_value(new GLib.Variant('(b)', [false]));
    }
};

export default class NovaShellExtension extends Extension {
    enable() {
        this._impl = new NovaShell();
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this._impl);
        this._dbus.export(Gio.DBus.session, OBJECT_PATH);
        // Pushed, not polled: the moment focus moves or the focused window retitles itself
        // (a new tab, a new song), Nova hears it, so activity stretches start and end exactly.
        this._titleId = 0;
        this._watched = null;
        const emit = () => {
            const win = global.display.focus_window;
            const info = win ? JSON.stringify(windowInfo(win)) : '{}';
            this._dbus?.emit_signal('FocusChanged', new GLib.Variant('(s)', [info]));
        };
        const follow = () => {
            if (this._watched && this._titleId)
                this._watched.disconnect(this._titleId);
            this._watched = global.display.focus_window;
            this._titleId = this._watched ? this._watched.connect('notify::title', emit) : 0;
            emit();
        };
        this._focusId = global.display.connect('notify::focus-window', follow);
        follow();
        this._owner = Gio.bus_own_name_on_connection(Gio.DBus.session, BUS_NAME,
            Gio.BusNameOwnerFlags.REPLACE, null, null);
    }

    disable() {
        if (this._focusId)
            global.display.disconnect(this._focusId);
        if (this._watched && this._titleId)
            this._watched.disconnect(this._titleId);
        this._focusId = this._titleId = 0;
        this._watched = null;
        if (this._owner) {
            Gio.bus_unown_name(this._owner);
            this._owner = 0;
        }
        this._dbus?.unexport();
        this._dbus = null;
        this._impl?.destroy();
        this._impl = null;
    }
}
