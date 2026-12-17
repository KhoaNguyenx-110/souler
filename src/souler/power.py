"""Nguồn điện Windows: giữ máy thức, đọc pin/sạc, giờ đăng nhập.

SetThreadExecutionState có hiệu lực theo TỪNG LUỒNG, nên mọi lệnh giữ máy thức của Souler đi qua
một AwakeKeeper duy nhất và chỉ được gọi từ luồng chính (vòng asyncio). Nhờ vậy task chạy xong
cũng không vô tình tắt chế độ "giữ thức khi cắm sạc".
"""

from __future__ import annotations

import contextlib
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001  # chỉ chặn máy tự ngủ; màn hình vẫn tự tắt bình thường


def _win_set_awake(on: bool) -> None:
    if sys.platform != "win32":
        return
    import ctypes

    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flags)


class AwakeKeeper:
    """Gom các lý do cần giữ máy thức ('task', 'ac'...); còn ít nhất một lý do thì máy không tự ngủ."""

    def __init__(self, setter: Callable[[bool], None] = _win_set_awake):
        self._setter = setter
        self._counts: dict[str, int] = {}
        self._state: bool | None = None

    @property
    def active(self) -> bool:
        return any(self._counts.values())

    def hold(self, reason: str) -> None:
        self._counts[reason] = self._counts.get(reason, 0) + 1
        self._apply()

    def release(self, reason: str) -> None:
        self._counts[reason] = max(0, self._counts.get(reason, 0) - 1)
        self._apply()

    def set(self, reason: str, on: bool) -> None:
        """Bật/tắt một lý do kiểu công tắc (gọi lặp lại không sao)."""
        self._counts[reason] = 1 if on else 0
        self._apply()

    def _apply(self) -> None:
        want = self.active
        if want != self._state:
            self._setter(want)
            self._state = want


KEEPER = AwakeKeeper()


@contextlib.contextmanager
def keep_awake(keeper: AwakeKeeper | None = None):
    """Giữ máy thức trong lúc chạy task (kể cả khi đang chạy pin)."""
    k = keeper or KEEPER
    k.hold("task")
    try:
        yield
    finally:
        k.release("task")


# ---------------------------------------------------------------------- pin & sạc
@dataclass
class PowerStatus:
    ac: bool | None        # True: đang cắm sạc · False: chạy pin · None: không rõ
    battery: int | None    # % pin; None nếu máy không có pin

    @property
    def has_battery(self) -> bool:
        return self.battery is not None


def power_status() -> PowerStatus:
    if sys.platform != "win32":
        return PowerStatus(ac=None, battery=None)
    import ctypes
    from ctypes import wintypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", wintypes.BYTE), ("BatteryFlag", wintypes.BYTE),
                    ("BatteryLifePercent", wintypes.BYTE), ("SystemStatusFlag", wintypes.BYTE),
                    ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    s = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        return PowerStatus(ac=None, battery=None)
    ac_raw, flag, pct = s.ACLineStatus & 0xFF, s.BatteryFlag & 0xFF, s.BatteryLifePercent & 0xFF
    ac = {0: False, 1: True}.get(ac_raw)
    no_battery = flag == 128 or (flag == 255 and pct == 255)  # 128 = không có pin; 255 = không rõ
    battery = None if no_battery or pct > 100 else pct
    return PowerStatus(ac=ac, battery=battery)


# ---------------------------------------------------------------------- giờ bật máy / đăng nhập
def uptime_s() -> float:
    if sys.platform != "win32":
        return time.monotonic()
    import ctypes

    f = ctypes.windll.kernel32.GetTickCount64
    f.restype = ctypes.c_ulonglong
    return f() / 1000.0


def _filetime_to_dt(ft: int) -> datetime | None:
    if ft <= 0:
        return None
    return datetime.fromtimestamp(ft / 10_000_000 - 11_644_473_600, tz=timezone.utc)


def logon_time() -> datetime | None:
    """Giờ đăng nhập Windows của phiên hiện tại (UTC). Đúng cả khi máy bật Fast Startup."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class WTSINFOW(ctypes.Structure):
        _fields_ = [("State", ctypes.c_int), ("SessionId", wintypes.DWORD),
                    ("IncomingBytes", wintypes.DWORD), ("OutgoingBytes", wintypes.DWORD),
                    ("IncomingFrames", wintypes.DWORD), ("OutgoingFrames", wintypes.DWORD),
                    ("IncomingCompressedBytes", wintypes.DWORD), ("OutgoingCompressedBytes", wintypes.DWORD),
                    ("WinStationName", ctypes.c_wchar * 32), ("Domain", ctypes.c_wchar * 17),
                    ("UserName", ctypes.c_wchar * 21),
                    ("ConnectTime", ctypes.c_longlong), ("DisconnectTime", ctypes.c_longlong),
                    ("LastInputTime", ctypes.c_longlong), ("LogonTime", ctypes.c_longlong),
                    ("CurrentTime", ctypes.c_longlong)]

    wts = ctypes.windll.wtsapi32
    buf, size = ctypes.c_void_p(), wintypes.DWORD()
    WTS_CURRENT_SESSION, WTSSessionInfo = 0xFFFFFFFF, 24
    try:
        ok = wts.WTSQuerySessionInformationW(None, wintypes.DWORD(WTS_CURRENT_SESSION), WTSSessionInfo,
                                             ctypes.byref(buf), ctypes.byref(size))
        if not ok or not buf.value or size.value < ctypes.sizeof(WTSINFOW):
            return None
        info = WTSINFOW.from_address(buf.value)
        return _filetime_to_dt(info.LogonTime)
    except OSError:
        return None
    finally:
        if buf.value:
            wts.WTSFreeMemory(buf)
