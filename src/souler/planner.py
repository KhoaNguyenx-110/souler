"""Bộ xếp lịch: tìm chỗ trống và chia việc thành khung giờ. Thuần tính toán, không gọi Claude.

Nguyên tắc (chủ đã chốt):
- Giờ bận: lịch học (cộng 30 phút đi lại trước và sau mỗi buổi), giờ bận nhắn thêm, giờ ngủ (giờ yên tĩnh).
- "Làm sớm, xong sớm": deadline có hạn gần được xếp trước, vào chỗ trống sớm nhất.
- Mỗi khung tối đa 90 phút, nghỉ ít nhất 15 phút giữa hai khung, tối đa 4 giờ mỗi ngày.
  Ngày sát hạn được vượt 4 giờ nếu không thì trễ hạn (có cảnh báo).
- Việc từ từ (không có hạn): tối đa một khung 60 phút mỗi ngày, sau khi đã xếp deadline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CLASS, WEEKLY, ONCE = "class", "weekly", "once"
DEADLINE, TODO = "deadline", "todo"


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass
class BusyRule:
    kind: str                      # class | weekly | once
    title: str
    start: time
    end: time
    weekday: int | None = None     # 0 = Thứ Hai ... 6 = Chủ Nhật
    date_from: date | None = None
    date_to: date | None = None
    on_date: date | None = None    # cho kind == once
    room: str = ""
    id: int = 0

    def occurs(self, day: date) -> bool:
        if self.kind == ONCE:
            return self.on_date == day
        if self.weekday != day.weekday():
            return False
        if self.date_from and day < self.date_from:
            return False
        return not (self.date_to and day > self.date_to)

    def span(self, day: date, tz: ZoneInfo) -> Span:
        end_day = day + timedelta(days=1) if self.end <= self.start else day  # bận qua nửa đêm
        return Span(datetime.combine(day, self.start, tzinfo=tz), datetime.combine(end_day, self.end, tzinfo=tz))


@dataclass
class WorkItem:
    kind: str                      # deadline | todo
    id: int
    title: str
    remaining_min: int
    due: datetime | None = None


@dataclass
class PlannedBlock:
    kind: str
    item_id: int
    title: str
    start: datetime
    end: datetime
    over_cap: bool = False         # nằm trong phần vượt 4 giờ/ngày để kịp hạn

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


@dataclass
class PlanSettings:
    day_start: time = time(7, 0)   # hết giờ ngủ
    day_end: time = time(23, 0)    # bắt đầu giờ ngủ
    travel_min: int = 30
    block_max: int = 90
    block_min: int = 30
    break_min: int = 15
    daily_max: int = 240
    todo_daily_max: int = 60
    horizon_days: int = 60


@dataclass
class PlanResult:
    blocks: list[PlannedBlock] = field(default_factory=list)
    over_days: dict[date, int] = field(default_factory=dict)       # ngày vượt 4 giờ -> tổng phút
    short: dict[tuple[str, int], int] = field(default_factory=dict)  # việc không kịp hạn -> phút còn thiếu

    def on(self, day: date) -> list[PlannedBlock]:
        return sorted((b for b in self.blocks if b.start.date() == day), key=lambda b: b.start)


# ---------------------------------------------------------------------- khoảng thời gian
def _subtract(spans: list[Span], cut: Span) -> list[Span]:
    out = []
    for s in spans:
        if cut.end <= s.start or cut.start >= s.end:
            out.append(s)
            continue
        if cut.start > s.start:
            out.append(Span(s.start, cut.start))
        if cut.end < s.end:
            out.append(Span(cut.end, s.end))
    return out


def busy_spans(rules: list[BusyRule], day: date, tz: ZoneInfo, travel_min: int) -> list[Span]:
    """Giờ bận của một ngày (kể cả các khoảng bận từ hôm trước kéo qua nửa đêm)."""
    out = []
    for d in (day - timedelta(days=1), day):
        for r in rules:
            if r.occurs(d):
                s = r.span(d, tz)
                if r.kind == CLASS:
                    pad = timedelta(minutes=travel_min)
                    s = Span(s.start - pad, s.end + pad)
                out.append(s)
    return sorted(out, key=lambda s: s.start)


def day_window(day: date, tz: ZoneInfo, st: PlanSettings) -> Span:
    start = datetime.combine(day, st.day_start, tzinfo=tz)
    end_day = day + timedelta(days=1) if st.day_end <= st.day_start else day
    return Span(start, datetime.combine(end_day, st.day_end, tzinfo=tz))


def free_spans(day: date, tz: ZoneInfo, rules: list[BusyRule], st: PlanSettings, taken: list[Span],
               not_before: datetime | None = None) -> list[Span]:
    """Chỗ trống trong ngày: trừ giờ bận, trừ các khung đã có (cộng thời gian nghỉ hai bên)."""
    spans = [day_window(day, tz, st)]
    for b in busy_spans(rules, day, tz, st.travel_min):
        spans = _subtract(spans, b)
    gap = timedelta(minutes=st.break_min)
    for t in taken:
        spans = _subtract(spans, Span(t.start - gap, t.end + gap))
    if not_before:
        spans = _subtract(spans, Span(datetime.min.replace(tzinfo=tz), not_before))
    return [s for s in spans if s.minutes > 0]


# ---------------------------------------------------------------------- xếp lịch
def _round_up(dt: datetime, step: int = 5) -> datetime:
    dt = dt.replace(second=0, microsecond=0) + (timedelta(minutes=1) if dt.second or dt.microsecond else timedelta())
    extra = (-dt.minute) % step
    return dt + timedelta(minutes=extra)


def _fill(spans: list[Span], items: list[WorkItem], cap_left: int | None, st: PlanSettings,
          out: list[PlannedBlock], over_cap: bool, max_blocks: int | None = None,
          block_max: int | None = None) -> int | None:
    """Rải việc (theo thứ tự ưu tiên của items) vào các chỗ trống. Trả về phần hạn mức còn lại."""
    bmax = block_max or st.block_max
    placed = 0
    for span in spans:
        cur = span.start
        while True:
            if max_blocks is not None and placed >= max_blocks:
                return cap_left
            room = int((span.end - cur).total_seconds() // 60)
            item = next((it for it in items if it.remaining_min > 0 and (it.due is None or it.due > cur)), None)
            if item is None or room <= 0:
                break
            limit = min(bmax, item.remaining_min, room)
            if cap_left is not None:
                limit = min(limit, cap_left)
            if item.due is not None:
                limit = min(limit, int((item.due - cur).total_seconds() // 60))
            need = min(st.block_min, item.remaining_min)
            if limit < need:
                if cap_left is not None and cap_left < need:
                    return cap_left  # hết hạn mức của ngày
                break  # chỗ trống này quá ngắn, sang chỗ trống sau
            if limit < item.remaining_min:
                limit -= limit % 5  # khung tròn 5 phút cho dễ nhìn
            end = cur + timedelta(minutes=limit)
            out.append(PlannedBlock(item.kind, item.id, item.title, cur, end, over_cap))
            item.remaining_min -= limit
            placed += 1
            if cap_left is not None:
                cap_left -= limit
            cur = end + timedelta(minutes=st.break_min)
    return cap_left


def plan(now: datetime, items: list[WorkItem], rules: list[BusyRule], st: PlanSettings,
         fixed: list[Span] | None = None, todo_until: date | None = None,
         start_day: date | None = None) -> PlanResult:
    """Xếp lịch từ `now` trở đi.

    fixed: các khung đã duyệt còn ở phía trước (giữ nguyên, tính vào 4 giờ/ngày).
    todo_until: chỉ xếp việc từ từ tới ngày này (mặc định: hôm nay).
    """
    tz = now.tzinfo
    fixed = list(fixed or [])
    items = [WorkItem(i.kind, i.id, i.title, i.remaining_min, i.due) for i in items]  # không sửa đồ của người gọi
    deadlines = sorted((i for i in items if i.kind == DEADLINE and i.remaining_min > 0 and i.due and i.due > now),
                       key=lambda i: i.due)
    todos = [i for i in items if i.kind == TODO and i.remaining_min > 0]
    first = start_day or now.date()
    not_before = _round_up(now + timedelta(minutes=10))  # chừa thời gian để kịp nhắc trước 10 phút
    last_due = max((d.due.date() for d in deadlines), default=first)
    last = min(max(last_due, todo_until or first, first), first + timedelta(days=st.horizon_days))
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    res = PlanResult()

    def taken(day: date) -> list[Span]:
        return [s for s in fixed if s.start.date() == day] + \
               [Span(b.start, b.end) for b in res.blocks if b.start.date() == day]

    def used(day: date) -> int:
        return sum(s.minutes for s in taken(day))

    # Lượt 1: deadline, giữ 4 giờ/ngày, càng sớm càng tốt
    for day in days:
        spans = free_spans(day, tz, rules, st, taken(day), not_before)
        _fill(spans, deadlines, max(0, st.daily_max - used(day)), st, res.blocks, over_cap=False)
    # Lượt 2: deadline còn thiếu thì được vượt 4 giờ/ngày, chỉ trong những ngày trước hạn
    for dl in [d for d in deadlines if d.remaining_min > 0]:
        for day in days:
            if day > dl.due.date():
                break
            spans = free_spans(day, tz, rules, st, taken(day), not_before)
            _fill(spans, [dl], None, st, res.blocks, over_cap=True)
        if dl.remaining_min > 0:
            res.short[(DEADLINE, dl.id)] = dl.remaining_min
    # Lượt 3: việc từ từ, một khung mỗi ngày, trong phần 4 giờ còn lại
    for day in days:
        if day > (todo_until or first):
            break
        cap = st.daily_max - used(day)
        if cap < st.block_min:
            continue
        spans = free_spans(day, tz, rules, st, taken(day), not_before)
        _fill(spans, todos, cap, st, res.blocks, over_cap=False, max_blocks=1, block_max=st.todo_daily_max)
    for day in days:
        total = used(day)
        if total > st.daily_max:
            res.over_days[day] = total
    res.blocks.sort(key=lambda b: b.start)
    return res
