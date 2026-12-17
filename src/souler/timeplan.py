"""Tính giờ nhắc deadline, giờ yên tĩnh và cách viết ngày giờ tiếng Việt rõ ràng.

Nguyên tắc (chủ đã chốt):
- Nhắc tính ngược từ giờ deadline (mặc định 4 ngày, 2 ngày, 1 ngày, 5 giờ trước).
- Lời nhắc rơi vào giờ yên tĩnh (23:00–7:00) được dời SỚM lên buổi tối hôm trước (22:30),
  không bao giờ dời muộn hơn.
- Bản tin sáng nhìn trước 24 giờ tới, để deadline lúc 0:00 được báo từ sáng hôm trước.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Asia/Ho_Chi_Minh"
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def parse_offset(s: str) -> timedelta:
    """'4d' -> 4 ngày, '5h' -> 5 giờ, '30m' -> 30 phút."""
    m = re.fullmatch(r"\s*(\d+)\s*([dhm])\s*", s.lower())
    if not m:
        raise ValueError(f"Mốc nhắc không hợp lệ: {s!r} (dùng dạng 4d, 5h, 30m)")
    n, unit = int(m.group(1)), m.group(2)
    return {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[unit]


def fmt_offset(td: timedelta) -> str:
    mins = int(td.total_seconds() // 60)
    if mins % (24 * 60) == 0:
        return f"{mins // (24 * 60)} ngày"
    if mins % 60 == 0:
        return f"{mins // 60} giờ"
    return f"{mins} phút"


def parse_hhmm(s: str) -> time:
    h, m = s.strip().split(":")
    return time(int(h), int(m))


@dataclass(frozen=True)
class QuietHours:
    start: time = time(23, 0)
    end: time = time(7, 0)
    shift_to: time = time(22, 30)  # giờ dời tới (buổi tối hôm trước)

    @classmethod
    def parse(cls, span: str, shift_to: str = "22:30") -> "QuietHours | None":
        if not span or span.strip().lower() in ("off", "none", "-"):
            return None
        a, b = span.split("-")
        return cls(parse_hhmm(a), parse_hhmm(b), parse_hhmm(shift_to))

    def contains(self, dt: datetime) -> bool:
        t = dt.timetz().replace(tzinfo=None)
        if self.start <= self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end  # khoảng qua nửa đêm

    def shift_earlier(self, dt: datetime) -> datetime:
        """Dời một thời điểm trong giờ yên tĩnh về shift_to của buổi tối trước đó."""
        if not self.contains(dt):
            return dt
        t = dt.timetz().replace(tzinfo=None)
        day = dt.date()
        if self.start > self.end and t < self.end:  # sau nửa đêm: buổi tối là hôm trước
            day = day - timedelta(days=1)
        shifted = datetime.combine(day, self.shift_to, tzinfo=dt.tzinfo)
        return min(shifted, dt)  # không bao giờ muộn hơn


@dataclass(frozen=True)
class Reminder:
    key: str           # ví dụ "4d" (để nhớ đã gửi hay chưa)
    label: str         # "4 ngày"
    at: datetime       # giờ nhắc thật (đã dời khỏi giờ yên tĩnh)
    shifted: bool      # có bị dời vì giờ yên tĩnh không


def reminder_schedule(due: datetime, offsets: list[str], quiet: QuietHours | None) -> list[Reminder]:
    out: list[Reminder] = []
    for key in offsets:
        raw = due - parse_offset(key)
        at = quiet.shift_earlier(raw) if quiet else raw
        out.append(Reminder(key, fmt_offset(parse_offset(key)), at, at != raw))
    out.sort(key=lambda r: r.at)
    return out


def fmt_dt(dt: datetime, *, with_year: bool = False) -> str:
    """'0:00 Thứ Năm 17/12 (nửa đêm giữa Thứ Tư 16/12 và Thứ Năm 17/12)'."""
    date_part = f"{dt.day:02d}/{dt.month:02d}" + (f"/{dt.year}" if with_year else "")
    s = f"{dt.hour}:{dt.minute:02d} {WEEKDAYS[dt.weekday()]} {date_part}"
    if dt.hour == 0 and dt.minute == 0:
        prev = dt - timedelta(days=1)
        s += (f" (nửa đêm giữa {WEEKDAYS[prev.weekday()]} {prev.day:02d}/{prev.month:02d} "
              f"và {WEEKDAYS[dt.weekday()]} {dt.day:02d}/{dt.month:02d})")
    return s


def fmt_minutes(m: int) -> str:
    h, mm = divmod(int(m), 60)
    if not h:
        return f"{mm} phút"
    return f"{h} giờ" + (f" {mm} phút" if mm else "")


def fmt_until(now: datetime, dt: datetime) -> str:
    secs = (dt - now).total_seconds()
    past = secs < 0
    secs = abs(secs)
    days, rem = divmod(int(secs), 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        txt = f"{days} ngày {hours} giờ" if hours else f"{days} ngày"
    elif hours:
        txt = f"{hours} giờ {mins} phút" if mins else f"{hours} giờ"
    else:
        txt = f"{max(mins, 1)} phút"
    return f"đã quá {txt}" if past else f"còn {txt}"


def now_in(tz: str = DEFAULT_TZ) -> datetime:
    return datetime.now(ZoneInfo(tz))
