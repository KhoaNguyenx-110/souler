"""Bộ xếp lịch: tìm chỗ trống và chia việc thành khung giờ. Thuần tính toán, không gọi Claude.

Nguyên tắc (chủ đã chốt):
- Giờ bận: lịch học (cộng 30 phút đi lại trước và sau mỗi buổi), giờ bận nhắn thêm, giờ ngủ (giờ yên tĩnh).
- "Làm sớm, xong sớm": deadline có hạn gần được xếp trước, vào chỗ trống sớm nhất.
- Mỗi khung tối đa 90 phút, nghỉ ít nhất 15 phút giữa hai khung, tối đa 4 giờ mỗi ngày.
  Ngày sát hạn được vượt 4 giờ nếu không thì trễ hạn (có cảnh báo).
- Việc từ từ (không có hạn): tối đa một khung 60 phút mỗi ngày, sau khi đã xếp deadline.
- Lộ trình học (chốt 23/12/2026): xếp TRƯỚC deadline, mỗi ngày học (theo lộ trình) đúng số buổi kế tiếp,
  ưu tiên khung giờ ưa thích, rồi giờ trống gần khung đó nhất. Buổi > 90 phút chia nhiều khung; không vừa thì
  chia nhỏ thêm (mỗi khung ≥ 30 phút); vẫn không vừa thì buổi đó lùi sang ngày học sau (cả lộ trình lùi theo).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CLASS, WEEKLY, ONCE = "class", "weekly", "once"
DEADLINE, TODO, STUDY = "deadline", "todo", "study"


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
class StudySession:
    id: int
    title: str
    minutes: int


@dataclass
class StudyPlan:
    sessions: list[StudySession]                 # các buổi chưa học và chưa có khung, theo thứ tự lộ trình
    weekdays: frozenset[int] = frozenset(range(7))
    start: date | None = None
    per_day: int = 1
    window: tuple[time, time] | None = None       # khung giờ ưa thích
    used: dict[date, int] = field(default_factory=dict)  # số buổi đã có khung (duyệt / xong / lỡ) mỗi ngày

    def studies_on(self, day: date) -> bool:
        return day.weekday() in self.weekdays and (self.start is None or day >= self.start)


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
    study_skipped: dict[date, str] = field(default_factory=dict)   # ngày học không đủ chỗ -> buổi bị lùi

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


def _chunks(total: int, n: int) -> list[int]:
    """Chia `total` phút thành n khung gần bằng nhau (tròn 5 phút, khung cuối nhận phần dư)."""
    if n <= 1:
        return [total]
    base = -(-total // n)
    base += (-base) % 5
    out, left = [], total
    while left > 0:
        out.append(min(base, left))
        left -= out[-1]
    return out


def _candidates(spans: list[Span], window: Span | None) -> list[tuple[Span, bool]]:
    """Chỗ trống theo thứ tự ưu tiên: trong khung ưa thích trước, rồi gần khung nhất.
    (span, sát_cuối): True = nên đặt sát cuối chỗ trống (chỗ trống nằm trước khung ưa thích)."""
    if window is None:
        return [(s, False) for s in spans]
    inside, outside = [], []
    for s in spans:
        a, b = max(s.start, window.start), min(s.end, window.end)
        if a < b:
            inside.append((Span(a, b), False))
        if s.start < window.start:
            part = Span(s.start, min(s.end, window.start))
            outside.append(((window.start - part.end).total_seconds(), part, True))
        if s.end > window.end:
            part = Span(max(s.start, window.end), s.end)
            outside.append(((part.start - window.end).total_seconds(), part, False))
    outside.sort(key=lambda x: x[0])
    return inside + [(p, late) for _, p, late in outside]


def _place_session(day: date, tz: ZoneInfo, rules: list[BusyRule], st: PlanSettings, taken: list[Span],
                   not_before: datetime | None, sess: StudySession, window: tuple[time, time] | None,
                   ) -> list[PlannedBlock] | None:
    """Đặt trọn một buổi học vào ngày `day` (có thể nhiều khung). Không vừa thì trả về None."""
    win = None
    if window:
        ws = datetime.combine(day, window[0], tzinfo=tz)
        we = datetime.combine(day + timedelta(days=1) if window[1] <= window[0] else day, window[1], tzinfo=tz)
        win = Span(ws, we)
    n = -(-sess.minutes // st.block_max)
    while n == 1 or sess.minutes / n >= st.block_min:
        placed: list[Span] = []
        for size in _chunks(sess.minutes, n):
            free = free_spans(day, tz, rules, st, taken + placed, not_before)
            spot = None
            for span, late in _candidates(free, win):
                if late:
                    start = span.end - timedelta(minutes=size)
                    start -= timedelta(minutes=start.minute % 5, seconds=start.second, microseconds=start.microsecond)
                else:
                    start = _round_up(span.start)
                if start >= span.start and start + timedelta(minutes=size) <= span.end:
                    spot = Span(start, start + timedelta(minutes=size))
                    break
            if spot is None:
                break
            placed.append(spot)
        else:
            placed.sort(key=lambda x: x.start)
            k = len(placed)
            return [PlannedBlock(STUDY, sess.id, sess.title + (f" (phần {i}/{k})" if k > 1 else ""), p.start, p.end)
                    for i, p in enumerate(placed, 1)]
        n += 1
    return None


def plan(now: datetime, items: list[WorkItem], rules: list[BusyRule], st: PlanSettings,
         fixed: list[Span] | None = None, todo_until: date | None = None,
         start_day: date | None = None, study: StudyPlan | None = None) -> PlanResult:
    """Xếp lịch từ `now` trở đi.

    fixed: các khung đã duyệt còn ở phía trước (giữ nguyên, tính vào 4 giờ/ngày).
    todo_until: chỉ xếp việc từ từ và buổi học tới ngày này (mặc định: hôm nay).
    study: lộ trình học (xếp trước deadline).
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

    # Lượt 0: lộ trình học, giữ chỗ trước deadline (tính vào 4 giờ/ngày)
    if study and study.sessions:
        queue = list(study.sessions)
        for day in days:
            if day > (todo_until or first) or not queue:
                break
            if not study.studies_on(day):
                continue
            for _ in range(max(0, study.per_day - study.used.get(day, 0))):
                if not queue:
                    break
                got = _place_session(day, tz, rules, st, taken(day), not_before, queue[0], study.window)
                if got is None:
                    res.study_skipped[day] = queue[0].title
                    break
                res.blocks.extend(got)
                queue.pop(0)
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
