"""Hearing the user while Nova talks: the microphone with the speakers' sound taken out.

Windows ships an echo canceller as a DirectX Media Object, the Voice Capture DSP
(CLSID_CWMAudioAEC, the one Skype-era apps use). In source mode it opens the default
microphone and the default speaker itself, and hands back the microphone with whatever the
speaker is playing subtracted, so Nova's own voice, a video or music is not heard as the
owner speaking. It is part of every Windows since Vista, so it doesn't depend on the sound
driver having echo cancelling of its own (most laptop drivers don't).

As on Linux, this stream is only listened to while Nova talks; ordinary listening stays on
the plain microphone, so the voiceprint check is unaffected. The DSP is driven from a
thread of its own: its output is pulled every few milliseconds into a buffer, and read()
takes exactly as many frames as asked, like the plain microphone's stream.

Declared here in ctypes and comtypes, so no package is needed beyond comtypes.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import POINTER, byref, c_longlong, c_ubyte, c_ulong, c_ulonglong, c_ushort, c_void_p, sizeof
from ctypes.wintypes import BOOL, DWORD, WORD

log = logging.getLogger("nova.windows.echo")

RATE = 16000
WIDTH = 2
_CLSID_AEC = "{745057C7-F353-4F2D-A7EE-58434477730E}"
_AEC_KEYS = "{6F52C567-0360-4BD2-9617-CCBF1421C939}"     # MFPKEY_WMAAECMA_* property set
_SYSTEM_MODE, _SOURCE_MODE = 2, 3
_SINGLE_CHANNEL_AEC = 0
_INCOMPLETE = 0x01000000                                  # DMO_OUTPUT_DATA_BUFFERF_INCOMPLETE
_VT_I4, _VT_BOOL = 3, 11


def _interfaces():
    """The COM interfaces, built on first use so this file loads anywhere (the tests)."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class WaveFormat(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("wFormatTag", WORD), ("nChannels", WORD), ("nSamplesPerSec", DWORD),
                    ("nAvgBytesPerSec", DWORD), ("nBlockAlign", WORD), ("wBitsPerSample", WORD), ("cbSize", WORD)]

    class MediaType(ctypes.Structure):
        _fields_ = [("majortype", GUID), ("subtype", GUID), ("bFixedSizeSamples", BOOL),
                    ("bTemporalCompression", BOOL), ("lSampleSize", c_ulong), ("formattype", GUID),
                    ("pUnk", c_void_p), ("cbFormat", c_ulong), ("pbFormat", c_void_p)]

    class IMediaBuffer(IUnknown):
        _iid_ = GUID("{59EFF8B9-938C-4A26-82F2-95CB84CDC837}")
        _methods_ = [
            COMMETHOD([], HRESULT, "SetLength", (["in"], DWORD, "cbLength")),
            COMMETHOD([], HRESULT, "GetMaxLength", (["out"], POINTER(DWORD), "pcbMaxLength")),
            COMMETHOD([], HRESULT, "GetBufferAndLength", (["out"], POINTER(POINTER(c_ubyte)), "ppBuffer"),
                      (["out"], POINTER(DWORD), "pcbLength")),
        ]

    class OutputBuffer(ctypes.Structure):
        _fields_ = [("pBuffer", c_void_p), ("dwStatus", DWORD), ("rtTimestamp", c_longlong),
                    ("rtTimelength", c_longlong)]

    class IMediaObject(IUnknown):
        _iid_ = GUID("{D8AD0F58-5494-4102-97C5-EC798E59BCF4}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetStreamCount", (["out"], POINTER(DWORD)), (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetInputStreamInfo", (["in"], DWORD), (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetOutputStreamInfo", (["in"], DWORD), (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetInputType", (["in"], DWORD), (["in"], DWORD), (["in"], POINTER(MediaType))),
            COMMETHOD([], HRESULT, "GetOutputType", (["in"], DWORD), (["in"], DWORD), (["in"], POINTER(MediaType))),
            COMMETHOD([], HRESULT, "SetInputType", (["in"], DWORD), (["in"], POINTER(MediaType)), (["in"], DWORD)),
            COMMETHOD([], HRESULT, "SetOutputType", (["in"], DWORD), (["in"], POINTER(MediaType)), (["in"], DWORD)),
            COMMETHOD([], HRESULT, "GetInputCurrentType", (["in"], DWORD), (["in"], POINTER(MediaType))),
            COMMETHOD([], HRESULT, "GetOutputCurrentType", (["in"], DWORD), (["in"], POINTER(MediaType))),
            COMMETHOD([], HRESULT, "GetInputSizeInfo", (["in"], DWORD), (["out"], POINTER(DWORD)),
                      (["out"], POINTER(DWORD)), (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetOutputSizeInfo", (["in"], DWORD), (["out"], POINTER(DWORD)),
                      (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetInputMaxLatency", (["in"], DWORD), (["out"], POINTER(c_longlong))),
            COMMETHOD([], HRESULT, "SetInputMaxLatency", (["in"], DWORD), (["in"], c_longlong)),
            COMMETHOD([], HRESULT, "Flush"),
            COMMETHOD([], HRESULT, "Discontinuity", (["in"], DWORD)),
            COMMETHOD([], HRESULT, "AllocateStreamingResources"),
            COMMETHOD([], HRESULT, "FreeStreamingResources"),
            COMMETHOD([], HRESULT, "GetInputStatus", (["in"], DWORD), (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "ProcessInput", (["in"], DWORD), (["in"], POINTER(IMediaBuffer)), (["in"], DWORD),
                      (["in"], c_longlong), (["in"], c_longlong)),
            COMMETHOD([], HRESULT, "ProcessOutput", (["in"], DWORD), (["in"], DWORD), (["in"], POINTER(OutputBuffer)),
                      (["in"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "Lock", (["in"], ctypes.c_long)),
        ]

    class PropertyKey(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", DWORD)]

    class PropVariant(ctypes.Structure):
        _fields_ = [("vt", c_ushort), ("r1", WORD), ("r2", WORD), ("r3", WORD), ("value", c_ulonglong),
                    ("extra", c_ulonglong)]

    class IPropertyStore(IUnknown):
        _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD))),
            COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD), (["in"], POINTER(PropertyKey))),
            COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PropertyKey)), (["in"], POINTER(PropVariant))),
            COMMETHOD([], HRESULT, "SetValue", (["in"], POINTER(PropertyKey)), (["in"], POINTER(PropVariant))),
            COMMETHOD([], HRESULT, "Commit"),
        ]

    return {"WaveFormat": WaveFormat, "MediaType": MediaType, "IMediaBuffer": IMediaBuffer,
            "OutputBuffer": OutputBuffer, "IMediaObject": IMediaObject, "PropertyKey": PropertyKey,
            "PropVariant": PropVariant, "IPropertyStore": IPropertyStore, "GUID": GUID}


# -- the buffer the DSP writes into: a COM object made by hand ----------------------------------
# comtypes' own COMObject crashed inside ProcessOutput here (an access violation, then a
# "privileged instruction"), so the six methods the DSP calls are a plain ctypes vtable.
_HRESULT = ctypes.c_long
# Only Windows has WINFUNCTYPE; elsewhere the tests still read this file.
_METHOD = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
_QI = _METHOD(_HRESULT, c_void_p, c_void_p, POINTER(c_void_p))
_REF = _METHOD(c_ulong, c_void_p)
_SET = _METHOD(_HRESULT, c_void_p, DWORD)
_MAX = _METHOD(_HRESULT, c_void_p, POINTER(DWORD))
_GET = _METHOD(_HRESULT, c_void_p, POINTER(POINTER(c_ubyte)), POINTER(DWORD))
_IID_UNKNOWN = bytes.fromhex("0000000000000000c000000000000046")
_IID_BUFFER = bytes.fromhex("b9f8ef598c93264a82f295cb84cdc837")   # {59EFF8B9-938C-4A26-82F2-95CB84CDC837}


class _Vtable(ctypes.Structure):
    _fields_ = [("QueryInterface", _QI), ("AddRef", _REF), ("Release", _REF), ("SetLength", _SET),
                ("GetMaxLength", _MAX), ("GetBufferAndLength", _GET)]


class _Object(ctypes.Structure):
    _fields_ = [("vtable", POINTER(_Vtable))]


class Buffer:
    """Nova's IMediaBuffer: a fixed block the DSP fills; `length` is how much it wrote.
    Its lifetime is Python's, so AddRef and Release only count."""

    def __init__(self, size: int) -> None:
        self.data = (c_ubyte * size)()
        self.size = size
        self.length = 0

        def query(this, iid, out):
            if ctypes.string_at(iid, 16) in (_IID_UNKNOWN, _IID_BUFFER):
                out[0] = this
                return 0
            out[0] = None
            return -2147467262              # E_NOINTERFACE

        def set_length(this, length):
            if length > self.size:
                return -2147024809          # E_INVALIDARG
            self.length = length
            return 0

        def max_length(this, out):
            out[0] = self.size
            return 0

        def buffer_and_length(this, data_out, length_out):
            if data_out:
                data_out[0] = ctypes.cast(self.data, POINTER(c_ubyte))
            if length_out:
                length_out[0] = self.length
            return 0

        self._vtable = _Vtable(_QI(query), _REF(lambda this: 1), _REF(lambda this: 1), _SET(set_length),
                               _MAX(max_length), _GET(buffer_and_length))
        self._object = _Object(ctypes.pointer(self._vtable))

    @property
    def pointer(self) -> int:
        return ctypes.addressof(self._object)


class EchoCancelledMicrophone:
    """A second microphone stream with the speakers' sound removed (Windows' Voice Capture
    DSP), for hearing the user over Nova's own voice. start() -> read(frames) -> close()."""

    WIDTH = WIDTH
    PULL_SECONDS = 0.01
    STALL_SECONDS = 3.0

    def __init__(self, rate: int = RATE) -> None:
        self.rate = rate
        self._data = bytearray()
        self._ready = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._error = ""

    @staticmethod
    def supported() -> bool:
        try:
            import comtypes  # noqa: F401
        except ImportError:
            return False
        return True

    def start(self, timeout: float = 4.0) -> bool:
        """True once the cancelled stream delivers sound. False leaves Nova as it was."""
        if not self.supported():
            return False
        started = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(started,), name="echo-cancel", daemon=True)
        self._thread.start()
        if not started.wait(timeout) or self._error:
            if self._error:
                log.warning("the echo canceller didn't start: %s", self._error)
            self.close()
            return False
        return True

    def _run(self, started: threading.Event) -> None:
        import comtypes

        comtypes.CoInitializeEx(0)          # COINIT_MULTITHREADED: the DSP calls back on its own threads
        dsp = None
        hum = self._keep_speaker_open()
        try:
            api = _interfaces()
            GUID = api["GUID"]
            dsp = comtypes.CoCreateInstance(GUID(_CLSID_AEC), api["IMediaObject"], comtypes.CLSCTX_INPROC_SERVER)
            props = dsp.QueryInterface(api["IPropertyStore"])
            for pid, vt, value in ((_SOURCE_MODE, _VT_BOOL, 0xFFFF), (_SYSTEM_MODE, _VT_I4, _SINGLE_CHANNEL_AEC)):
                key = api["PropertyKey"](GUID(_AEC_KEYS), pid)
                var = api["PropVariant"](vt=vt, value=value)
                props.SetValue(byref(key), byref(var))
            wave = api["WaveFormat"](1, 1, self.rate, self.rate * WIDTH, WIDTH, 16, 0)
            media = api["MediaType"]()
            media.majortype = GUID("{73647561-0000-0010-8000-00AA00389B71}")     # MEDIATYPE_Audio
            media.subtype = GUID("{00000001-0000-0010-8000-00AA00389B71}")       # MEDIASUBTYPE_PCM
            media.bFixedSizeSamples, media.lSampleSize = True, WIDTH
            media.formattype = GUID("{05589F81-C356-11CE-BF01-00AA0055595A}")    # FORMAT_WaveFormatEx
            media.cbFormat, media.pbFormat = sizeof(wave), ctypes.cast(byref(wave), c_void_p)
            dsp.SetOutputType(0, byref(media), 0)
            dsp.AllocateStreamingResources()
            buffer = Buffer(self.rate * WIDTH)                       # a second of room
            out = api["OutputBuffer"]()
            out.pBuffer = buffer.pointer
            status = DWORD()
            first = True
            while not self._stop.is_set():
                while True:
                    buffer.length = 0
                    out.dwStatus = 0
                    dsp.ProcessOutput(0, 1, byref(out), byref(status))
                    if buffer.length:
                        with self._ready:
                            self._data.extend(bytes(buffer.data[:buffer.length]))
                            if len(self._data) > self.rate * WIDTH * 30:        # nobody read for 30 s
                                del self._data[: len(self._data) - self.rate * WIDTH * 5]
                            self._ready.notify_all()
                        if first:
                            first = False
                            started.set()
                    if not out.dwStatus & _INCOMPLETE:
                        break
                self._stop.wait(self.PULL_SECONDS)
        except Exception as exc:
            self._error = f"{exc.__class__.__name__}: {exc}"
            started.set()
        finally:
            try:
                if dsp is not None:
                    dsp.FreeStreamingResources()
            except Exception:
                pass
            dsp = None
            if hum is not None:
                try:
                    hum.stop()
                    hum.close()
                except Exception:
                    pass
            with self._ready:
                self._stop.set()
                self._ready.notify_all()
            comtypes.CoUninitialize()

    @staticmethod
    def _keep_speaker_open():
        """A stream of silence on the default speaker. The DSP takes its reference from the
        sound playing, and with nothing playing it hands back nothing at all (ProcessOutput
        answered S_FALSE for seconds on end until something played, 2026-12-25). Silence
        keeps it running between Nova's replies, and nobody hears it."""
        try:
            import sounddevice

            stream = sounddevice.OutputStream(samplerate=48000, channels=2, dtype="int16",
                                              callback=lambda out, frames, at, status: out.fill(0))
            stream.start()
            return stream
        except Exception as exc:
            log.info("couldn't hold the speaker open: %s", exc)
            return None

    def read(self, frames: int) -> bytes:
        wanted = frames * WIDTH
        with self._ready:
            deadline = time.monotonic() + self.STALL_SECONDS
            while len(self._data) < wanted:
                if self._stop.is_set():
                    raise OSError(self._error or "the echo-cancelled stream is closed")
                left = deadline - time.monotonic()
                if left <= 0 or not self._ready.wait(left):
                    raise OSError(f"the echo canceller sent nothing for {self.STALL_SECONDS:.0f}s")
            out = bytes(self._data[:wanted])
            del self._data[:wanted]
        return out

    def discard(self) -> int:
        with self._ready:
            dropped = len(self._data)
            self._data.clear()
        return dropped

    def close(self) -> None:
        self._stop.set()
        with self._ready:
            self._ready.notify_all()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self._thread = None
