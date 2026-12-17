from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from souler.planner import (CLASS, DEADLINE, ONCE, TODO, WEEKLY, BusyRule, PlanSettings, Span, WorkItem,
                            busy_spans, free_spans, plan)

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
ST = PlanSettings()


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


def hm(s):
    h, m = s.split(":")
    return time(int(h), int(m))


def cls(title, wd, start, end, frm=date(2026, 12, 28), to=date(2027, 4, 9)):
    return BusyRule(CLASS, title, hm(start), hm(end), weekday=wd, date_from=frm, date_to=to)


# Lịch thật HK02: Thứ Hai học tiết 2-3, 4-6, 7-9, 10-12; Thứ Ba tiết 4-6, 7-9, 10-12
MONDAY = [cls("GDTC", 0, "07:35", "09:15"), cls("QLDA", 0, "09:30", "12:00", date(2027, 1, 11)),
          cls("Mẫu TK", 0, "12:45", "15:15", date(2027, 1, 11)), cls("HTTT", 0, "15:30", "18:00", date(2027, 1, 11))]
TUESDAY = [cls("CSDL", 1, "09:30", "12:00"), cls("CSDL", 1, "12:45", "15:15"), cls("HTTT", 1, "15:30", "18:00")]


def fmt(blocks):
    return [(b.start.strftime("%a %H:%M"), b.end.strftime("%H:%M")) for b in blocks]


def test_class_busy_includes_travel_and_date_range():
    mon = date(2027, 1, 11)
    spans = busy_spans(MONDAY, mon, TZ, 30)
    assert spans[0] == Span(at(2027, 1, 11, 7, 5), at(2027, 1, 11, 9, 45))
    free = free_spans(mon, TZ, MONDAY, ST, [])
    assert free == [Span(at(2027, 1, 11, 7, 0), at(2027, 1, 11, 7, 5)),  # trống 5' trước giờ đi học: quá ngắn
                    Span(at(2027, 1, 11, 18, 30), at(2027, 1, 11, 23, 0))]
    # Trước ngày bắt đầu học kỳ: chỉ GDTC (từ 28/12) là có, các môn khác chưa bắt đầu
    assert len(busy_spans(MONDAY, date(2027, 1, 4), TZ, 30)) == 1
    assert busy_spans(MONDAY, date(2026, 12, 21), TZ, 30) == []


def test_deadline_front_loaded_with_breaks_and_daily_cap():
    now = at(2027, 1, 11, 6, 0)  # sáng Thứ Hai
    items = [WorkItem(DEADLINE, 1, "Báo cáo", 360, due=at(2027, 1, 13, 23, 59))]
    res = plan(now, items, MONDAY + TUESDAY, ST)
    assert fmt(res.blocks) == [
        ("Mon 18:30", "20:00"), ("Mon 20:15", "21:45"), ("Mon 22:00", "23:00"),  # 4 giờ, khung ≤ 90'
        ("Tue 07:00", "08:30"), ("Tue 18:30", "19:00"),  # 8:45-9:00 quá ngắn, sang chỗ trống sau
    ]
    assert sum(b.minutes for b in res.blocks) == 360
    assert not res.over_days and not res.short


def test_earliest_deadline_first():
    now = at(2026, 12, 20, 6, 0)  # Chủ Nhật, chưa vào học kỳ
    items = [WorkItem(DEADLINE, 1, "Xa", 60, due=at(2026, 12, 30, 12)),
             WorkItem(DEADLINE, 2, "Gần", 60, due=at(2026, 12, 21, 12))]
    res = plan(now, items, [], ST)
    assert [(b.item_id, b.start.hour) for b in res.blocks] == [(2, 7), (1, 8)]


def test_over_cap_when_needed_and_short_when_impossible():
    now = at(2026, 12, 20, 6, 0)
    res = plan(now, [WorkItem(DEADLINE, 1, "Gấp", 8 * 60, due=at(2026, 12, 20, 23))], [], ST)
    assert sum(b.minutes for b in res.blocks) == 480
    assert res.over_days[date(2026, 12, 20)] == 480
    assert any(b.over_cap for b in res.blocks) and not res.short

    res = plan(now, [WorkItem(DEADLINE, 1, "Không kịp", 20 * 60, due=at(2026, 12, 20, 23))], [], ST)
    assert res.short[(DEADLINE, 1)] > 0


def test_block_never_ends_after_due():
    now = at(2026, 12, 20, 6, 0)
    res = plan(now, [WorkItem(DEADLINE, 1, "Nộp sáng", 120, due=at(2026, 12, 20, 8, 0))], [], ST)
    assert all(b.end <= at(2026, 12, 20, 8, 0) for b in res.blocks)
    assert res.short[(DEADLINE, 1)] == 60


def test_todo_one_block_per_day_after_deadlines():
    now = at(2026, 12, 20, 6, 0)
    items = [WorkItem(TODO, 7, "Dọn phòng", 150), WorkItem(TODO, 8, "Sửa xe", 30),
             WorkItem(DEADLINE, 1, "Báo cáo", 90, due=at(2026, 12, 22, 12))]
    res = plan(now, items, [], ST, todo_until=date(2026, 12, 21))
    today, tomorrow = res.on(date(2026, 12, 20)), res.on(date(2026, 12, 21))
    assert [(b.kind, b.minutes) for b in today] == [(DEADLINE, 90), (TODO, 60)]
    assert [(b.kind, b.item_id, b.minutes) for b in tomorrow] == [(TODO, 7, 60)]
    assert res.on(date(2026, 12, 22)) == []  # sau todo_until không xếp việc từ từ


def test_starts_after_now_with_reminder_lead_and_respects_fixed_blocks():
    now = at(2026, 12, 20, 14, 3)
    fixed = [Span(at(2026, 12, 20, 15, 0), at(2026, 12, 20, 16, 30))]  # đã duyệt từ trước: 90'
    res = plan(now, [WorkItem(DEADLINE, 1, "X", 300, due=at(2026, 12, 21, 23))], [], ST, fixed=fixed)
    today = res.on(date(2026, 12, 20))
    # 14:13 làm tròn 14:15; trước khung cố định 15:00 phải nghỉ 15' nên chỉ còn 14:15-14:45 (đủ 30')
    assert fmt(today)[:2] == [("Sun 14:15", "14:45"), ("Sun 16:45", "18:15")]
    assert sum(b.minutes for b in today) == 150         # 240 - 90 của khung cố định


def test_weekly_and_once_busy_rules():
    rules = [BusyRule(WEEKLY, "Làm thêm", hm("18:00"), hm("22:00"), weekday=6),
             BusyRule(ONCE, "Đám cưới", hm("10:00"), hm("14:00"), on_date=date(2026, 12, 20))]
    free = free_spans(date(2026, 12, 20), TZ, rules, ST, [])
    assert free == [Span(at(2026, 12, 20, 7), at(2026, 12, 20, 10)), Span(at(2026, 12, 20, 14), at(2026, 12, 20, 18)),
                    Span(at(2026, 12, 20, 22), at(2026, 12, 20, 23))]
    assert len(free_spans(date(2026, 12, 27), TZ, rules, ST, [])) == 2  # tuần sau: chỉ còn làm thêm
