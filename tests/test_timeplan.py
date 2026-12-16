from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from souler.timeplan import QuietHours, fmt_dt, fmt_until, parse_offset, reminder_schedule

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
OFFSETS = ["4d", "2d", "1d", "5h"]
QUIET = QuietHours()  # 23:00–7:00, dời về 22:30


def dt(d, h=0, m=0, month=12, year=2026):
    return datetime(year, month, d, h, m, tzinfo=TZ)


def test_offsets():
    assert parse_offset("4d") == timedelta(days=4)
    assert parse_offset("5h") == timedelta(hours=5)
    with pytest.raises(ValueError):
        parse_offset("soon")


def test_owner_example_midnight_deadline():
    """Deadline 0:00 ngày 17/12: không nhắc lúc nửa đêm, nhắc cuối cùng phải trước giờ ngủ hôm 16/12."""
    rs = reminder_schedule(dt(17, 0, 0), OFFSETS, QUIET)
    got = {r.key: r.at for r in rs}
    assert got["4d"] == dt(12, 22, 30)   # 0:00 13/12 rơi vào giờ ngủ -> 22:30 12/12
    assert got["2d"] == dt(14, 22, 30)
    assert got["1d"] == dt(15, 22, 30)
    assert got["5h"] == dt(16, 19, 0)    # 19:00 16/12 không trong giờ ngủ, giữ nguyên
    assert all(r.at < dt(17) for r in rs)
    assert all(not QUIET.contains(r.at) for r in rs)


def test_never_shifted_later():
    rs = reminder_schedule(dt(20, 23, 30), ["1d"], QUIET)  # 23:30 19/12 -> 22:30 19/12
    assert rs[0].at == dt(19, 22, 30) and rs[0].shifted


def test_daytime_reminders_unchanged():
    rs = reminder_schedule(dt(20, 17, 0), OFFSETS, QUIET)
    assert [r.at for r in rs] == [dt(16, 17), dt(18, 17), dt(19, 17), dt(20, 12)]
    assert not any(r.shifted for r in rs)


def test_no_quiet_hours():
    rs = reminder_schedule(dt(17), ["1d"], None)
    assert rs[0].at == dt(16)


def test_quiet_parse():
    q = QuietHours.parse("23:00-07:00", "22:30")
    assert q.contains(dt(16, 23, 0)) and q.contains(dt(16, 6, 59)) and not q.contains(dt(16, 7, 0))
    assert QuietHours.parse("off") is None


def test_fmt_dt_spells_out_midnight():
    s = fmt_dt(dt(17, 0, 0))
    assert s.startswith("0:00 Thứ Năm 17/12") and "nửa đêm giữa Thứ Tư 16/12 và Thứ Năm 17/12" in s
    assert fmt_dt(dt(18, 14, 5)) == "14:05 Thứ Sáu 18/12"


def test_fmt_until():
    assert fmt_until(dt(16, 7), dt(17, 0)) == "còn 17 giờ"
    assert fmt_until(dt(16, 7), dt(19, 9)) == "còn 3 ngày 2 giờ"
    assert fmt_until(dt(17, 1), dt(17, 0)) == "đã quá 1 giờ"
