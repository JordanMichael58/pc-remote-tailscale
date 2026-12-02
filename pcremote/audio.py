"""The PC's sound on the phone: Windows' loopback of the default speakers (what the PC plays right now), turned into
16-bit mono and streamed to the phone. One capture is shared by every phone listening and stops with the last one."""
import ctypes
import logging
import queue
import struct
import threading
import time
import uuid
from array import array
from ctypes import wintypes

log = logging.getLogger(__name__)

TARGET_RATE = 24000  # what the phone gets, about: 48 kHz is halved (about 48 KB/s while something plays)
BACKLOG = 25  # chunks waiting for a slow phone; older ones are dropped (late sound is worse than a gap)


def to_mono16(raw: bytes, channels: int, is_float: bool, bits: int, step: int) -> bytes:
    """Interleaved PCM (float32, or int16/int32) → 16-bit mono at 1/step of the rate: the first two channels averaged,
    then every `step` samples averaged (a crude low-pass against aliasing)."""
    a = array("f" if is_float else ("h" if bits == 16 else "i"), raw)
    scale = 1.0 if is_float else 1 / (1 << (bits - 1))
    left = a[0::channels]
    right = a[1::channels] if channels > 1 else left
    half = 0.5 * scale * 32767 / step
    mono = [(x + y) * half for x, y in zip(left, right)]
    # shortcut: leftover samples past a multiple of `step` are dropped; Windows sends whole 10 ms periods
    return array("h", (max(-32767, min(32767, int(sum(mono[i:i + step])))) for i in range(0, len(mono) - step + 1, step))
                 ).tobytes()


CLSID_MMDEVICEENUMERATOR = uuid.UUID("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDEVICEENUMERATOR = uuid.UUID("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAUDIOCLIENT = uuid.UUID("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAUDIOCAPTURECLIENT = uuid.UUID("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
CLSCTX_ALL, ERENDER, EMULTIMEDIA = 0x17, 0, 1
AUDCLNT_STREAMFLAGS_LOOPBACK, AUDCLNT_BUFFERFLAGS_SILENT = 0x20000, 0x2
WAVE_FORMAT_IEEE_FLOAT, WAVE_FORMAT_EXTENSIBLE = 3, 0xFFFE


def wasapi(keep_going):
    """Yield (rate, 16-bit mono bytes) of what the default speakers play, every ~20 ms, while keep_going()."""
    from .win import GUID, _P, _check, _com, _guid, _sig, ole32  # Windows only, and only once someone listens
    co_init = _sig(ole32, "CoInitializeEx", ctypes.c_long, ctypes.c_void_p, wintypes.DWORD)
    co_uninit = _sig(ole32, "CoUninitialize", None)
    co_create = _sig(ole32, "CoCreateInstance", ctypes.c_long, _P(GUID), ctypes.c_void_p, wintypes.DWORD, _P(GUID),
                     _P(ctypes.c_void_p))
    co_free = _sig(ole32, "CoTaskMemFree", None, ctypes.c_void_p)
    hr = co_init(None, 0)  # COINIT_MULTITHREADED; S_FALSE when this thread already had it
    enum, dev, client, cap, fmt = (ctypes.c_void_p() for _ in range(5))
    started = False
    try:
        _check(co_create(ctypes.byref(_guid(CLSID_MMDEVICEENUMERATOR)), None, CLSCTX_ALL,
                         ctypes.byref(_guid(IID_IMMDEVICEENUMERATOR)), ctypes.byref(enum)), "MMDeviceEnumerator")
        _check(_com(enum, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, _P(ctypes.c_void_p))(
            enum, ERENDER, EMULTIMEDIA, ctypes.byref(dev)), "GetDefaultAudioEndpoint")
        _check(_com(dev, 3, ctypes.c_long, _P(GUID), wintypes.DWORD, ctypes.c_void_p, _P(ctypes.c_void_p))(
            dev, ctypes.byref(_guid(IID_IAUDIOCLIENT)), CLSCTX_ALL, None, ctypes.byref(client)), "Activate")
        _check(_com(client, 8, ctypes.c_long, _P(ctypes.c_void_p))(client, ctypes.byref(fmt)), "GetMixFormat")
        try:
            tag, channels, rate = struct.unpack_from("<HHI", ctypes.string_at(fmt, 8))
            align, bits = struct.unpack_from("<HH", ctypes.string_at(fmt.value + 12, 4))
            sub = struct.unpack_from("<I", ctypes.string_at(fmt.value + 24, 4))[0] if tag == WAVE_FORMAT_EXTENSIBLE else tag
            is_float = sub == WAVE_FORMAT_IEEE_FLOAT
            _check(_com(client, 3, ctypes.c_long, ctypes.c_int, wintypes.DWORD, ctypes.c_int64, ctypes.c_int64,
                        ctypes.c_void_p, ctypes.c_void_p)(client, 0, AUDCLNT_STREAMFLAGS_LOOPBACK, 1_000_000, 0, fmt, None),
                   "Initialize")  # shared mode, a 100 ms buffer
        finally:
            co_free(fmt)
        _check(_com(client, 14, ctypes.c_long, _P(GUID), _P(ctypes.c_void_p))(
            client, ctypes.byref(_guid(IID_IAUDIOCAPTURECLIENT)), ctypes.byref(cap)), "GetService")
        step = max(1, round(rate / TARGET_RATE))
        get_next = _com(cap, 5, ctypes.c_long, _P(ctypes.c_uint32))
        get_buf = _com(cap, 3, ctypes.c_long, _P(ctypes.c_void_p), _P(ctypes.c_uint32), _P(wintypes.DWORD),
                       ctypes.c_void_p, ctypes.c_void_p)
        release_buf = _com(cap, 4, ctypes.c_long, ctypes.c_uint32)
        _check(_com(client, 10, ctypes.c_long)(client), "Start")
        started = True
        packet, data, frames, flags = ctypes.c_uint32(), ctypes.c_void_p(), ctypes.c_uint32(), wintypes.DWORD()
        while keep_going():
            time.sleep(0.02)
            chunk = bytearray()
            while True:
                _check(get_next(cap, ctypes.byref(packet)), "GetNextPacketSize")
                if not packet.value:
                    break
                _check(get_buf(cap, ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), None, None), "GetBuffer")
                n = frames.value * align
                chunk += bytes(n) if flags.value & AUDCLNT_BUFFERFLAGS_SILENT or not data.value else ctypes.string_at(data, n)
                release_buf(cap, frames.value)
            if chunk:  # nothing plays: Windows sends nothing, and the phone hears silence
                yield rate // step, to_mono16(bytes(chunk), channels, is_float, bits, step)
    finally:
        if started:
            _com(client, 11, ctypes.c_long)(client)  # Stop
        for obj in (cap, client, dev, enum):
            if obj.value:
                _com(obj, 2, wintypes.ULONG)(obj)  # Release
        if hr in (0, 1):
            co_uninit()


class Loopback:
    """Every phone listening gets its own queue of chunks; the capture runs while at least one listens."""

    def __init__(self, capture=wasapi):
        self.capture, self.lock, self.listeners, self.thread = capture, threading.Lock(), [], None
        self.error: str | None = None

    def listen(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(BACKLOG)
        with self.lock:
            self.listeners.append(q)
            if self.thread is None:
                self.error = None
                self.thread = threading.Thread(target=self._run, name="pc-sound", daemon=True)
                self.thread.start()
        return q

    def leave(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.listeners:
                self.listeners.remove(q)

    def _wanted(self) -> bool:
        with self.lock:
            if not self.listeners:
                self.thread = None  # from here on a new listener starts a new capture
            return bool(self.listeners)

    def _run(self) -> None:
        try:
            for item in self.capture(self._wanted):
                for q in list(self.listeners):
                    if q.full():
                        try:
                            q.get_nowait()
                        except queue.Empty:
                            pass
                    q.put_nowait(item)
        except OSError as e:
            with self.lock:
                self.error, self.thread = str(e) or "Windows refused the sound", None
            log.warning("PC sound stopped: %s", self.error)
