"""Nghe Windows báo máy sắp tắt / đăng xuất / sắp ngủ / vừa thức dậy.

Souler chạy bằng pythonw (không có cửa sổ console), nên phải tạo một cửa sổ ẩn (không bao giờ hiện)
để nhận các tin nhắn hệ thống WM_QUERYENDSESSION / WM_ENDSESSION / WM_POWERBROADCAST.
Cửa sổ "message-only" không nhận được các tin phát rộng này, nên đây là cửa sổ thường nhưng ẩn.

Lúc máy sắp tắt/ngủ, Windows chỉ cho vài giây, nên hàm báo (on_ending) phải gửi ngay, đồng bộ,
có thời hạn ngắn. Mất điện đột ngột thì không kịp báo.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Callable

log = logging.getLogger("souler.presence")

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_POWERSETTINGCHANGE = 0x8013
ENDSESSION_LOGOFF = 0x80000000
# GUID_SYSTEM_AWAYMODE: máy vào/ra "Away Mode" (tắt màn hình, tắt tiếng, trông như ngủ nhưng vẫn chạy)
GUID_SYSTEM_AWAYMODE = "98a7f580-01f7-48aa-9c0f-44352c29e5c0"

SHUTDOWN, LOGOFF, SLEEP, AWAY, CANCELLED = "shutdown", "logoff", "sleep", "away", "cancelled"


class SessionWatcher(threading.Thread):
    """Luồng nền giữ cửa sổ ẩn. on_ending(kind) chạy NGAY TRÊN luồng này; on_resume() cũng vậy."""

    def __init__(self, on_ending: Callable[[str], None], on_resume: Callable[[], None],
                 resume_debounce_s: float = 60.0):
        super().__init__(name="souler-session-watcher", daemon=True)
        self.on_ending = on_ending
        self.on_resume = on_resume
        self.resume_debounce_s = resume_debounce_s
        self.hwnd = None
        self.ready = threading.Event()
        self._last_resume = 0.0
        self._sleeping = False
        self._ending: str | None = None  # đã báo tắt máy/đăng xuất (chờ xem có bị huỷ không)
        self._away = False
        self._wndproc = None  # giữ tham chiếu để callback không bị dọn rác

    # Tách riêng để kiểm thử được mà không cần Windows
    def handle(self, msg: int, wparam: int, lparam: int) -> None:
        if msg == WM_QUERYENDSESSION:
            # Báo ngay lúc Windows HỎI, vì sau đó Souler có thể bị dừng trước khi kịp nhận WM_ENDSESSION.
            kind = LOGOFF if (lparam & ENDSESSION_LOGOFF) else SHUTDOWN
            log.info("Windows hỏi kết thúc phiên (lParam=%#x)", lparam & 0xFFFFFFFF)
            if self._ending is None:
                self._ending = kind
                self._fire(kind)
        elif msg == WM_ENDSESSION:
            log.info("Windows kết thúc phiên: %s (lParam=%#x)", bool(wparam), lparam & 0xFFFFFFFF)
            if wparam and self._ending is None:
                self._ending = LOGOFF if (lparam & ENDSESSION_LOGOFF) else SHUTDOWN
                self._fire(self._ending)
            elif not wparam and self._ending is not None:  # có chương trình khác chặn, máy không tắt nữa
                self._ending = None
                self._fire(CANCELLED)
        elif msg == WM_POWERBROADCAST and wparam == PBT_APMSUSPEND:
            if not self._sleeping:
                self._sleeping = True
                self._fire(SLEEP)
        elif msg == WM_POWERBROADCAST and wparam == PBT_APMRESUMEAUTOMATIC:
            self._sleeping = False
            now = time.monotonic()
            if now - self._last_resume >= self.resume_debounce_s:
                self._last_resume = now
                try:
                    self.on_resume()
                except Exception:  # noqa: BLE001
                    log.exception("on_resume")

    def handle_setting(self, guid: str, value: int) -> None:
        """Thông báo thay đổi cài đặt nguồn (hiện chỉ theo dõi Away Mode)."""
        if guid.lower() != GUID_SYSTEM_AWAYMODE:
            return
        log.info("Away Mode: %s", value)
        if value and not self._away:
            self._away = True
            self._fire(AWAY)
        elif not value:
            self._away = False

    def _fire(self, kind: str) -> None:
        log.info("Windows báo: %s", kind)
        try:
            self.on_ending(kind)
        except Exception:  # noqa: BLE001
            log.exception("on_ending")

    def run(self) -> None:  # pragma: no cover - phần Win32, kiểm bằng test riêng trên Windows
        if sys.platform != "win32":
            self.ready.set()
            return
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

            def __str__(self):
                d4 = bytes(self.Data4).hex()
                return f"{self.Data1:08x}-{self.Data2:04x}-{self.Data3:04x}-{d4[:4]}-{d4[4:]}"

        class POWERBROADCAST_SETTING(ctypes.Structure):
            _fields_ = [("PowerSetting", GUID), ("DataLength", wintypes.DWORD), ("Data", ctypes.c_ubyte * 4)]

        def proc(hwnd, msg, wparam, lparam):
            try:
                if msg == WM_POWERBROADCAST and wparam == PBT_POWERSETTINGCHANGE and lparam:
                    ps = POWERBROADCAST_SETTING.from_address(lparam)
                    n = min(ps.DataLength, 4)
                    self.handle_setting(str(ps.PowerSetting), int.from_bytes(bytes(ps.Data[:n]), "little"))
                else:
                    self.handle(msg, wparam or 0, lparam or 0)
            except Exception:  # noqa: BLE001
                log.exception("wndproc")
            if msg == WM_QUERYENDSESSION:
                return 1  # đồng ý cho tắt máy, Souler không bao giờ chặn
            if msg == WM_POWERBROADCAST:
                return 1
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(proc)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"SoulerSessionWatcher{id(self)}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        if not user32.RegisterClassW(ctypes.byref(wc)):
            log.error("RegisterClassW lỗi %s", kernel32.GetLastError())
            self.ready.set()
            return
        # Cửa sổ cấp cao nhất (không có cha) nhưng không bao giờ ShowWindow, nên không hiện ra.
        self.hwnd = user32.CreateWindowExW(0, cls_name, "Souler", 0, 0, 0, 0, 0, None, None, hinst, None)
        self.ready.set()
        if not self.hwnd:
            log.error("CreateWindowExW lỗi %s", kernel32.GetLastError())
            return
        # Xin Windows báo tắt máy cho Souler trước phần lớn chương trình khác (0x300-0x3FF = nhóm đầu tiên).
        if not kernel32.SetProcessShutdownParameters(0x3FF, 0):
            log.warning("SetProcessShutdownParameters lỗi %s", kernel32.GetLastError())
        d = bytes.fromhex(GUID_SYSTEM_AWAYMODE.replace("-", ""))
        guid = GUID(int.from_bytes(d[0:4], "big"), int.from_bytes(d[4:6], "big"), int.from_bytes(d[6:8], "big"),
                    (ctypes.c_ubyte * 8)(*d[8:]))
        user32.RegisterPowerSettingNotification.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), wintypes.DWORD]
        user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
        self._guid = guid  # giữ sống
        if not user32.RegisterPowerSettingNotification(self.hwnd, ctypes.byref(guid), 0):  # 0 = báo qua cửa sổ
            log.warning("RegisterPowerSettingNotification lỗi %s", kernel32.GetLastError())
        log.info("Đang nghe Windows báo tắt máy / ngủ / Away Mode")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def stop(self) -> None:  # pragma: no cover
        if sys.platform == "win32" and self.hwnd:
            import ctypes
            from ctypes import wintypes
            post = ctypes.windll.user32.PostMessageW
            post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            post(self.hwnd, WM_CLOSE, 0, 0)
