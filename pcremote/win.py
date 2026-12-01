"""The real Windows PC: SendInput, screen frames (GDI capture, GDI+ JPEG), monitors, CPU/RAM and the Tailscale
check. ctypes only, no packages (nothing for pip to fetch, no unsigned .pyd for Smart App Control to block)."""
import ctypes
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import threading
import uuid
from ctypes import wintypes

from .auth import TAILNET
from .keys import EXTENDED, VK_RETURN

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")
gdiplus = ctypes.WinDLL("gdiplus")

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_MOVE, MOUSEEVENTF_WHEEL = 0x1, 0x800
MOUSE_BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10)}
SRCCOPY, CAPTUREBLT, HALFTONE = 0x00CC0020, 0x40000000, 4
CURSOR_SHOWING, DI_NORMAL, MONITORINFOF_PRIMARY = 0x1, 0x3, 0x1
STREAM_SEEK_CUR = 1
CREATE_NO_WINDOW = 0x08000000
ULONG_PTR = wintypes.WPARAM
TAILSCALE_PROBE = ("100.100.100.100", 1)  # Tailscale's own service address: only the tunnel routes it
JPEG_CLSID = uuid.UUID("557CF401-1A04-11D3-9A73-0000F81EF32E")
QUALITY_GUID = uuid.UUID("1D5BE4B5-FA4A-452D-9CDD-5DB35105E7EB")


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", wintypes.HANDLE),
                ("ptScreenPos", wintypes.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
        (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                          "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class EncoderParameter(ctypes.Structure):
    _fields_ = [("Guid", GUID), ("NumberOfValues", wintypes.ULONG), ("Type", wintypes.ULONG), ("Value", ctypes.c_void_p)]


class EncoderParameters(ctypes.Structure):
    _fields_ = [("Count", wintypes.UINT), ("Parameter", EncoderParameter * 1)]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", wintypes.BOOL), ("SuppressExternalCodecs", wintypes.BOOL)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     wintypes.LPARAM)


def _sig(dll, name, restype, *argtypes):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = restype, list(argtypes)
    return fn


_P = ctypes.POINTER
SendInput = _sig(user32, "SendInput", wintypes.UINT, wintypes.UINT, _P(INPUT), ctypes.c_int)
GetDC = _sig(user32, "GetDC", wintypes.HDC, wintypes.HWND)
ReleaseDC = _sig(user32, "ReleaseDC", ctypes.c_int, wintypes.HWND, wintypes.HDC)
EnumDisplayMonitors = _sig(user32, "EnumDisplayMonitors", wintypes.BOOL, wintypes.HDC, _P(wintypes.RECT),
                           MONITORENUMPROC, wintypes.LPARAM)
GetMonitorInfoW = _sig(user32, "GetMonitorInfoW", wintypes.BOOL, wintypes.HMONITOR, _P(MONITORINFO))
GetCursorInfo = _sig(user32, "GetCursorInfo", wintypes.BOOL, _P(CURSORINFO))
GetIconInfo = _sig(user32, "GetIconInfo", wintypes.BOOL, wintypes.HICON, _P(ICONINFO))
DrawIconEx = _sig(user32, "DrawIconEx", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
                  ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT)
CreateCompatibleDC = _sig(gdi32, "CreateCompatibleDC", wintypes.HDC, wintypes.HDC)
CreateCompatibleBitmap = _sig(gdi32, "CreateCompatibleBitmap", wintypes.HBITMAP, wintypes.HDC, ctypes.c_int, ctypes.c_int)
SelectObject = _sig(gdi32, "SelectObject", wintypes.HGDIOBJ, wintypes.HDC, wintypes.HGDIOBJ)
SetStretchBltMode = _sig(gdi32, "SetStretchBltMode", ctypes.c_int, wintypes.HDC, ctypes.c_int)
SetBrushOrgEx = _sig(gdi32, "SetBrushOrgEx", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, _P(wintypes.POINT))
StretchBlt = _sig(gdi32, "StretchBlt", wintypes.BOOL, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.DWORD)
DeleteObject = _sig(gdi32, "DeleteObject", wintypes.BOOL, wintypes.HGDIOBJ)
DeleteDC = _sig(gdi32, "DeleteDC", wintypes.BOOL, wintypes.HDC)
GlobalMemoryStatusEx = _sig(kernel32, "GlobalMemoryStatusEx", wintypes.BOOL, _P(MEMORYSTATUSEX))
GetSystemTimes = _sig(kernel32, "GetSystemTimes", wintypes.BOOL, *[_P(ctypes.c_ulonglong)] * 3)
GlobalLock = _sig(kernel32, "GlobalLock", ctypes.c_void_p, wintypes.HGLOBAL)
GlobalUnlock = _sig(kernel32, "GlobalUnlock", wintypes.BOOL, wintypes.HGLOBAL)
CreateStreamOnHGlobal = _sig(ole32, "CreateStreamOnHGlobal", ctypes.c_long, wintypes.HGLOBAL, wintypes.BOOL,
                             _P(ctypes.c_void_p))
GetHGlobalFromStream = _sig(ole32, "GetHGlobalFromStream", ctypes.c_long, ctypes.c_void_p, _P(wintypes.HGLOBAL))
GdiplusStartup = _sig(gdiplus, "GdiplusStartup", ctypes.c_int, _P(ULONG_PTR), _P(GdiplusStartupInput), ctypes.c_void_p)
GdipCreateBitmapFromHBITMAP = _sig(gdiplus, "GdipCreateBitmapFromHBITMAP", ctypes.c_int, wintypes.HBITMAP,
                                   wintypes.HPALETTE, _P(ctypes.c_void_p))
GdipSaveImageToStream = _sig(gdiplus, "GdipSaveImageToStream", ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                             _P(GUID), _P(EncoderParameters))
GdipDisposeImage = _sig(gdiplus, "GdipDisposeImage", ctypes.c_int, ctypes.c_void_p)


def _guid(u: uuid.UUID) -> GUID:
    return GUID.from_buffer_copy(u.bytes_le)


def _check(status: int, what: str) -> None:
    if status:  # GDI+ Status and COM HRESULT: 0 is success
        raise OSError(f"{what} failed ({status & 0xFFFFFFFF:#x})")


def _com(obj: ctypes.c_void_p, index: int, restype, *argtypes):
    """Method number `index` of a COM object's vtable (IStream: 2 Release, 5 Seek)."""
    vtbl = ctypes.cast(obj, _P(_P(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _key(vk=0, scan=0, flags=0) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))


def _mouse(dx=0, dy=0, data=0, flags=0) -> INPUT:
    return INPUT(type=INPUT_MOUSE,
                 u=_INPUTUNION(mi=MOUSEINPUT(dx=dx, dy=dy, mouseData=data & 0xFFFFFFFF, dwFlags=flags)))


def _route_ip(probe) -> str | None:
    """The local address a packet to `probe` would leave from. A UDP connect sends nothing; it only asks the routes."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(probe)
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def _send(inputs: list[INPUT]) -> None:
    if inputs:
        arr = (INPUT * len(inputs))(*inputs)
        SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


class Win:
    def __init__(self):
        try:  # per-monitor DPI awareness: monitor rects, the capture and the cursor are real pixels on a scaled screen
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            user32.SetProcessDPIAware()
        token = ULONG_PTR()
        _check(GdiplusStartup(ctypes.byref(token), ctypes.byref(GdiplusStartupInput(1, None, False, False)), None),
               "GdiplusStartup")
        self._lock = threading.Lock()
        self._cpu_last = self._cpu_times()

    # --- input ---
    def send_chords(self, chords) -> None:
        for chord in chords:
            down = [_key(vk, flags=KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0) for vk in chord]
            up = [_key(vk, flags=KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0))
                  for vk in reversed(chord)]
            _send(down + up)

    def type_text(self, text: str) -> None:
        inputs = []
        for ch in text:
            if ch == "\n":
                inputs += [_key(VK_RETURN), _key(VK_RETURN, flags=KEYEVENTF_KEYUP)]
                continue
            data = ch.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = int.from_bytes(data[i:i + 2], "little")
                inputs += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                           _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
        _send(inputs)

    def mouse_move(self, dx: int, dy: int) -> None:
        _send([_mouse(dx=dx, dy=dy, flags=MOUSEEVENTF_MOVE)])

    def mouse_click(self, button: str) -> None:
        down, up = MOUSE_BUTTONS[button]
        _send([_mouse(flags=down), _mouse(flags=up)])

    def mouse_scroll(self, dy: int) -> None:
        _send([_mouse(data=dy * 120, flags=MOUSEEVENTF_WHEEL)])

    # --- the screen ---
    def monitors(self) -> list[dict]:
        """Every monitor in real pixels, the primary one first."""
        found = []

        def visit(hmon, _hdc, _rect, _data):
            info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
            if GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcMonitor
                found.append({"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                              "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY)})
            return True

        EnumDisplayMonitors(None, None, MONITORENUMPROC(visit), 0)
        return sorted(found, key=lambda m: (not m["primary"], m["x"], m["y"]))

    def grab(self, index: int, *, max_w: int = 1280, quality: int = 60) -> bytes:
        """One monitor as a JPEG, scaled down to max_w wide, with the mouse pointer drawn in."""
        mon = self.monitors()[index]
        x, y, w, h = mon["x"], mon["y"], mon["w"], mon["h"]
        scale = min(1.0, max_w / w)
        ow, oh = max(1, round(w * scale)), max(1, round(h * scale))
        screen = GetDC(None)
        mem = CreateCompatibleDC(screen)
        bmp = CreateCompatibleBitmap(screen, ow, oh)
        old = SelectObject(mem, bmp)
        try:
            SetStretchBltMode(mem, HALFTONE)
            SetBrushOrgEx(mem, 0, 0, None)
            if not StretchBlt(mem, 0, 0, ow, oh, screen, x, y, w, h, SRCCOPY | CAPTUREBLT):
                raise ctypes.WinError(ctypes.get_last_error())
            self._draw_cursor(mem, x, y, scale)
        finally:
            SelectObject(mem, old)  # GDI+ wants the bitmap out of every DC
            DeleteDC(mem)
            ReleaseDC(None, screen)
        try:
            return self._jpeg(bmp, quality)
        finally:
            DeleteObject(bmp)

    @staticmethod
    def _draw_cursor(dc, x: int, y: int, scale: float) -> None:
        ci = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
        if not GetCursorInfo(ctypes.byref(ci)) or not ci.flags & CURSOR_SHOWING:
            return
        ii = ICONINFO()
        if not GetIconInfo(ci.hCursor, ctypes.byref(ii)):
            return
        for b in (ii.hbmMask, ii.hbmColor):
            if b:
                DeleteObject(b)
        # shortcut: drawn at the standard 32 px (scaled, at least 16); a large accessibility pointer shows smaller
        size = max(16, round(32 * scale))
        k = size / 32
        DrawIconEx(dc, round((ci.ptScreenPos.x - x) * scale - ii.xHotspot * k),
                   round((ci.ptScreenPos.y - y) * scale - ii.yHotspot * k), ci.hCursor, size, size, 0, None, DI_NORMAL)

    @staticmethod
    def _jpeg(bmp, quality: int) -> bytes:
        img, stream = ctypes.c_void_p(), ctypes.c_void_p()
        _check(GdipCreateBitmapFromHBITMAP(bmp, None, ctypes.byref(img)), "GdipCreateBitmapFromHBITMAP")
        try:
            _check(CreateStreamOnHGlobal(None, True, ctypes.byref(stream)), "CreateStreamOnHGlobal")
            q = wintypes.ULONG(quality)
            params = EncoderParameters(Count=1)
            params.Parameter[0] = EncoderParameter(_guid(QUALITY_GUID), 1, 4, ctypes.cast(ctypes.pointer(q), ctypes.c_void_p))
            _check(GdipSaveImageToStream(img, stream, ctypes.byref(_guid(JPEG_CLSID)), ctypes.byref(params)), "JPEG")
            size = ctypes.c_ulonglong()  # Seek(0, CUR) right after the save = the bytes written
            seek = _com(stream, 5, ctypes.c_long, ctypes.c_longlong, wintypes.DWORD, _P(ctypes.c_ulonglong))
            _check(seek(stream, 0, STREAM_SEEK_CUR, ctypes.byref(size)), "IStream::Seek")
            hg = wintypes.HGLOBAL()
            _check(GetHGlobalFromStream(stream, ctypes.byref(hg)), "GetHGlobalFromStream")
            p = GlobalLock(hg)
            try:
                return ctypes.string_at(p, size.value)
            finally:
                GlobalUnlock(hg)
        finally:
            if stream:
                _com(stream, 2, wintypes.ULONG)(stream)  # Release, which also frees the memory (fDeleteOnRelease)
            GdipDisposeImage(img)

    # --- CPU and memory ---
    @staticmethod
    def _cpu_times() -> tuple[int, int]:
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value  # kernel time includes idle time

    def stats(self) -> dict:
        """CPU % since the last call (the phone asks every few seconds), RAM % in use and the total."""
        now = self._cpu_times()
        with self._lock:
            last, self._cpu_last = self._cpu_last, now
        busy, total = (now[1] - last[1]) - (now[0] - last[0]), now[1] - last[1]
        mem = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
        GlobalMemoryStatusEx(ctypes.byref(mem))
        return {"cpu": max(0, min(100, round(100 * busy / total))) if total > 0 else 0,
                "ram": mem.dwMemoryLoad, "ram_total_gb": round(mem.ullTotalPhys / 2 ** 30, 1)}

    # --- the VPN ---
    def tailscale(self) -> tuple[str | None, str | None]:
        """(this PC's Tailscale IPv4 or None, BackendState). The address only counts while the route to Tailscale's
        service address leaves from it and `tailscale status --json` says Running (or no CLI is installed)."""
        state = self.tailscale_state()
        ip = self.tunnel_route_ip()
        up = ip is not None and ipaddress.ip_address(ip) in TAILNET and state in (None, "Running")
        return (ip if up else None), state

    def vpn_ip(self) -> str | None:
        return self.tailscale()[0]

    def tunnel_route_ip(self) -> str | None:
        """The address a packet to Tailscale's service address would leave from (a LAN address when the tunnel is down)."""
        return _route_ip(TAILSCALE_PROBE)

    def tailscale_state(self) -> str | None:
        """BackendState of `tailscale status --json` ("Running", "NeedsLogin", "Stopped" …), or None when the CLI is
        not installed: then the route check decides alone. A CLI that fails (service stopped, timeout) answers ""."""
        exe = shutil.which("tailscale") or self.installed_tailscale()
        if not exe:
            return None
        try:
            r = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=5, creationflags=CREATE_NO_WINDOW)
            return str(json.loads(r.stdout.decode("utf-8", "replace")).get("BackendState") or "")
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            return ""

    @staticmethod
    def installed_tailscale() -> str | None:
        """The installer's own place, for a logon session whose PATH predates the Tailscale install."""
        path = os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "Tailscale", "tailscale.exe")
        return path if os.path.exists(path) else None
