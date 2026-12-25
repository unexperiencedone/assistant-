"""Media control on Windows: the system media controls (the same list the volume flyout
shows) through WinRT's GlobalSystemMediaTransportControlsSessionManager, and the speaker
volume through IAudioEndpointVolume (Core Audio, over comtypes).

Like MPRIS on Linux, the media controls name each player, say whether it is playing and
what the track is, so "what's playing" is an answer and a play request can be checked.
When the WinRT binding isn't installed, the media keys are pressed instead, unchecked.

Player names are the app's id as Windows gives it ("Spotify.exe", "Chrome",
"MSEdge"...); the shared code names players by a hint ("spotify", "chromium"), matched
against those ids with ALIASES.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import threading
from typing import Any

log = logging.getLogger("nova.windows.media")

# Virtual-key codes, for when the media controls can't be reached.
KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play": 0xB3, "pause": 0xB3,
        "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}
METHODS = {"play_pause": "try_toggle_play_pause_async", "next": "try_skip_next_async",
           "previous": "try_skip_previous_async", "stop": "try_stop_async", "play": "try_play_async",
           "pause": "try_pause_async"}
# The shared code's player hints -> words in a Windows app id.
ALIASES = {"chromium": ("chrome", "msedge", "brave", "opera", "vivaldi"), "chrome": ("chrome",),
           "spotify": ("spotify",), "firefox": ("firefox",), "edge": ("msedge",)}
_STATUS = {4: "Playing", 5: "Paused", 3: "Stopped", 2: "Stopped", 1: "Stopped", 0: "Stopped"}
TIMEOUT = 3.0


def _media_control():
    try:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        return Manager
    except ImportError:
        return None


def available() -> bool:
    """Can the system media controls be read here (the WinRT binding is installed)?"""
    return _media_control() is not None


def _run(coro_factory):
    """Run one WinRT coroutine to the end from any thread, with a time limit. Each call
    has its own event loop on its own thread, so a caller already inside an event loop
    (the canvas server) is never blocked by a nested one."""
    result: dict[str, Any] = {}

    def work() -> None:
        try:
            result["value"] = asyncio.run(asyncio.wait_for(coro_factory(), TIMEOUT))
        except Exception as exc:   # WinRT errors, the time limit
            result["error"] = exc

    thread = threading.Thread(target=work, name="media-winrt", daemon=True)
    thread.start()
    thread.join(TIMEOUT + 0.5)
    if "error" in result:
        raise result["error"]
    if "value" not in result:
        raise TimeoutError("the media controls didn't answer")
    return result["value"]


async def _sessions():
    manager = await _media_control().request_async()
    return list(manager.get_sessions())


def _matches(app_id: str, hint: str) -> bool:
    app = (app_id or "").lower()
    hint = (hint or "").lower()
    return any(word in app for word in ALIASES.get(hint, (hint,)))


def _status(session) -> str:
    try:
        return _STATUS.get(int(session.get_playback_info().playback_status), "")
    except Exception:
        return ""


def _ranked(sessions) -> list:
    """The one playing first, then Spotify, then the rest: as on Linux."""
    return sorted(sessions, key=lambda s: (_status(s) != "Playing",
                                           "spotify" not in (s.source_app_user_model_id or "").lower()))


def players() -> list[str]:
    if not available():
        return []
    try:
        return [s.source_app_user_model_id for s in _ranked(_run(_sessions))]
    except Exception as exc:
        log.debug("couldn't list players: %s", exc)
        return []


def status(player: str) -> str:
    if not available():
        return ""
    try:
        for session in _run(_sessions):
            if _matches(session.source_app_user_model_id, player):
                return _status(session)
    except Exception:
        pass
    return ""


def now_playing(player: str = "") -> dict[str, Any] | None:
    """{player, status, title, artist, album} for what is playing, or None."""
    from assistant import permissions

    if not permissions.allowed("media") or not available():
        return None

    async def read():
        found = []
        for session in _ranked(await _sessions()):
            app_id = session.source_app_user_model_id or ""
            if player and not _matches(app_id, player):
                continue
            try:
                props = await session.try_get_media_properties_async()
            except Exception:
                continue
            title = (props.title or "").strip() if props else ""
            if title:
                found.append({"player": app_id.removesuffix(".exe"), "status": _status(session), "title": title,
                              "artist": props.artist or "", "album": props.album_title or ""})
        return found

    try:
        rows = _run(read)
    except Exception as exc:
        log.debug("couldn't read what's playing: %s", exc)
        return None
    return rows[0] if rows else None


def _press(action: str) -> bool:
    user32 = ctypes.windll.user32
    user32.keybd_event(KEYS[action], 0, 0, 0)
    user32.keybd_event(KEYS[action], 0, 0x0002, 0)
    return True


def send(action: str, player: str = "") -> bool:
    """play_pause | next | previous | stop | play | pause, to the named player or the best
    one; volume keys go to the speaker."""
    from assistant import permissions

    if not permissions.allowed("media"):
        return False
    if action in ("volume_up", "volume_down", "mute", "mute_on", "unmute"):
        return volume(action)
    method = METHODS.get(action)
    if not method:
        return False
    if not available():
        return False if player else _press(action)

    async def press():
        for session in _ranked(await _sessions()):
            if player and not _matches(session.source_app_user_model_id, player):
                continue
            try:
                if await getattr(session, method)():
                    return True
            except Exception:
                continue
        return False

    try:
        return bool(_run(press))
    except Exception as exc:
        log.debug("media controls failed (%s); pressing the key", exc)
        return False if player else _press(action)


def pause_others(keep: str) -> list[str]:
    """Pause every player that is playing except the one `keep` names. Two songs at once is
    never wanted: playing on YouTube stops Spotify, and the other way round."""
    from assistant import permissions

    if not permissions.allowed("media") or not available():
        return []

    async def pause():
        paused = []
        for session in await _sessions():
            app_id = session.source_app_user_model_id or ""
            if keep and _matches(app_id, keep):
                continue
            if _status(session) != "Playing":
                continue
            try:
                if await session.try_pause_async():
                    paused.append(app_id)
            except Exception:
                continue
        return paused

    try:
        return _run(pause)
    except Exception:
        return []


# -- the speaker volume -----------------------------------------------------------------------
def _endpoint(flow: int = 0):
    """IAudioEndpointVolume of the default speaker (flow 0) or microphone (flow 1), declared
    here so no package is needed."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT
    from ctypes import POINTER, c_float, c_uint
    from ctypes.wintypes import BOOL, DWORD

    class IAudioEndpointVolume(comtypes.IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], POINTER(comtypes.IUnknown))),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], POINTER(comtypes.IUnknown))),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint))),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint), (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint), (["in"], c_float), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint), (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint), (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL), (["in"], POINTER(GUID))),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL))),
        ]

    class IMMDevice(comtypes.IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD),
                      (["in"], ctypes.c_void_p), (["out"], POINTER(ctypes.c_void_p))),
        ]

    class IMMDeviceEnumerator(comtypes.IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                      (["out"], POINTER(ctypes.c_void_p))),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD),
                      (["out"], POINTER(POINTER(IMMDevice)))),
        ]

    comtypes.CoInitialize()
    enumerator = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
                                           IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    device = enumerator.GetDefaultAudioEndpoint(flow, 1)   # eRender or eCapture, eMultimedia
    pointer = device.Activate(ctypes.byref(IAudioEndpointVolume._iid_), comtypes.CLSCTX_INPROC_SERVER, None)
    return ctypes.cast(pointer, POINTER(IAudioEndpointVolume))


STEP = 0.05


def level() -> dict[str, Any] | None:
    """{"level": 0..100, "muted": bool} of the default speaker, or None."""
    try:
        endpoint = _endpoint()
        return {"level": round(endpoint.GetMasterVolumeLevelScalar() * 100), "muted": bool(endpoint.GetMute())}
    except Exception as exc:
        log.debug("couldn't read the volume: %s", exc)
        return None


def volume(action: str) -> bool:
    """volume_up | volume_down | mute (a toggle) | mute_on | unmute, read back afterwards:
    True only when the speaker really changed."""
    try:
        endpoint = _endpoint()
        before = endpoint.GetMasterVolumeLevelScalar()
        muted = bool(endpoint.GetMute())
        if action == "volume_up":
            endpoint.SetMasterVolumeLevelScalar(min(1.0, before + STEP), None)
            if muted:
                endpoint.SetMute(False, None)
            return endpoint.GetMasterVolumeLevelScalar() >= before
        if action == "volume_down":
            endpoint.SetMasterVolumeLevelScalar(max(0.0, before - STEP), None)
            return endpoint.GetMasterVolumeLevelScalar() <= before
        wanted = {"mute": not muted, "mute_on": True, "unmute": False}.get(action)
        if wanted is None:
            return False
        endpoint.SetMute(wanted, None)
        return bool(endpoint.GetMute()) == wanted
    except Exception as exc:
        log.debug("Core Audio failed (%s); pressing the key", exc)
        if action in ("volume_up", "volume_down", "mute"):
            from assistant import permissions

            return permissions.allowed("media") and _press(action)
        return False
