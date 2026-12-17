"""Gợi ý chủ động (giai đoạn 6). Phát hiện bằng code, câu gợi ý theo mẫu (không gọi Claude).

Chủ chọn ba loại, theo thứ tự ưu tiên:
1. Deadline chậm tiến độ: còn ≤ 48 giờ mà phần việc chưa có trong lịch, hoặc còn ≤ 24 giờ mà chưa làm được nửa.
2. Tuần tới quá tải: xếp thử 7 ngày tới thì có deadline không kịp, hoặc ≥ 2 ngày phải làm quá 4 giờ.
3. Rảnh nhiều giờ: sắp có khoảng trống ≥ 2 giờ hôm nay mà vẫn còn việc chưa xếp lịch.

Giới hạn: tối đa 2 gợi ý mỗi ngày, cách nhau ít nhất 3 giờ, chỉ trong 08:00–20:30 và ngoài giờ yên tĩnh.
Mỗi tình huống chỉ nhắc một lần (deadline chậm: mỗi ngày một lần; quá tải: ba ngày một lần; rảnh: mỗi ngày một lần).
"""

from __future__ import annotations

import logging
import time as _time
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING

from .planner import DEADLINE, free_spans, plan
from .store import DL_ACTIVE
from .timeplan import WEEKDAYS, fmt_dt, fmt_minutes, fmt_until

if TYPE_CHECKING:
    from .app import Souler

log = logging.getLogger("souler.suggest")

MAX_PER_DAY = 2
MIN_GAP_S = 3 * 3600
WINDOW = (time(8, 0), time(20, 30))
CHECK_EVERY_S = 600
FREE_MIN = 120          # khoảng rảnh tối thiểu để gợi ý (phút)
FREE_WITHIN_MIN = 60    # khoảng rảnh phải bắt đầu trong vòng bấy nhiêu phút tới


class SuggestService:
    def __init__(self, app: "Souler"):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store
        self._last_check = 0.0

    @property
    def tt(self):
        return self.app.timetable

    def now(self) -> datetime:
        return self.app.deadlines.clock()

    # ------------------------------------------------------------------ được gửi không
    def can_send(self, now: datetime) -> bool:
        if not (WINDOW[0] <= now.time() < WINDOW[1]):
            return False
        q = self.app.deadlines.quiet
        if q and q.contains(now):
            return False
        if int(self.store.kv_get(f"suggest_count:{now.date().isoformat()}", "0") or 0) >= MAX_PER_DAY:
            return False
        last = float(self.store.kv_get("suggest_last_at", "0") or 0)
        return now.timestamp() - last >= MIN_GAP_S

    # ------------------------------------------------------------------ phát hiện
    def slow_deadlines(self, now: datetime) -> list[tuple[str, str]]:
        out = []
        for d in self.store.deadlines(DL_ACTIVE):
            if not d.effort_min or d.due_dt <= now:
                continue
            left_h = (d.due_dt - now).total_seconds() / 3600
            if left_h > 48:
                continue
            done, planned = self.tt._block_minutes(DEADLINE, d.id, now)
            unplanned = d.effort_min - done - planned
            if not (unplanned > 0 or (left_h <= 24 and done < d.effort_min * 0.5)):
                continue
            pct = min(100, round(100 * done / d.effort_min))
            text = (f"💡 Deadline \"{d.title}\" {fmt_until(now, d.due_dt)} (hạn {fmt_dt(d.due_dt)}) mà mới làm "
                    f"{pct}% ({fmt_minutes(done)} / {fmt_minutes(d.effort_min)}).")
            if unplanned > 0:
                text += (f" Còn khoảng {fmt_minutes(unplanned)} chưa có trong lịch: gửi /lich lai để Souler xếp "
                         "thêm vào hôm nay.")
            else:
                text += f" Lịch đã có {fmt_minutes(planned)} cho việc này, nhớ làm đúng giờ nhé."
            text += f"\nNếu đã xong rồi: /done {d.id}."
            out.append((f"slow:{d.id}:{now.date().isoformat()}", text))
        return out

    def overload(self, now: datetime) -> list[tuple[str, str]]:
        end = now + timedelta(days=7)
        items, _ = self.tt.work_items(now)
        dls = [i for i in items if i.kind == DEADLINE and i.due and now < i.due <= end]
        if not dls:
            return []
        res = plan(now, dls, self.tt.busy_rules(), self.tt.settings(), fixed=self.tt.fixed_spans(now))
        short = {iid: m for (kind, iid), m in res.short.items() if kind == DEADLINE}
        over = {day: m for day, m in res.over_days.items() if day <= end.date()}
        if not short and len(over) < 2:
            return []
        active = [d for d in self.store.deadlines(DL_ACTIVE) if now < d.due_dt <= end]
        need = sum(max(0, d.effort_min - self.tt._block_minutes(DEADLINE, d.id, now)[0]) for d in active)
        lines = [f"💡 7 ngày tới đang quá tải: {len(active)} deadline, còn khoảng {fmt_minutes(need)} việc."]
        for iid, miss in short.items():
            d = self.store.get_deadline(iid)
            if d:
                lines.append(f"- \"{d.title}\" (hạn {fmt_dt(d.due_dt)}): thiếu khoảng {fmt_minutes(miss)} "
                             "dù đã dùng hết giờ trống.")
        if over:
            days = ", ".join(f"{WEEKDAYS[d.weekday()]} {d:%d/%m} ({fmt_minutes(m)})" for d, m in sorted(over.items()))
            lines.append(f"- Phải làm quá {fmt_minutes(self.cfg.daily_max_minutes)}/ngày vào: {days}.")
        lines.append("Cân nhắc dời hạn (/sua <số>), bớt việc, hoặc báo Souler thêm giờ rảnh.")
        sig = ",".join(map(str, sorted(short))) + "|" + ",".join(d.isoformat() for d in sorted(over))
        return [(f"overload:{sig}:{now.date().toordinal() // 3}", "\n".join(lines))]

    def free_time(self, now: datetime) -> list[tuple[str, str]]:
        items, _ = self.tt.work_items(now)
        pending = sorted((i for i in items if i.remaining_min > 0 and (i.due is None or i.due > now)),
                         key=lambda i: (i.kind != DEADLINE, i.due or datetime.max.replace(tzinfo=now.tzinfo)))
        if not pending:
            return []
        today = now.date()
        taken = [s for s in self.tt.fixed_spans(now) if s.start.astimezone(now.tzinfo).date() == today]
        spans = free_spans(today, now.tzinfo, self.tt.busy_rules(), self.tt.settings(), taken,
                           not_before=now + timedelta(minutes=10))
        span = next((s for s in spans if s.minutes >= FREE_MIN
                     and s.start <= now + timedelta(minutes=FREE_WITHIN_MIN)), None)
        if span is None:
            return []
        it = pending[0]
        what = f"\"{it.title}\" (còn khoảng {fmt_minutes(it.remaining_min)} chưa xếp lịch"
        what += f", hạn {fmt_dt(it.due)})" if it.due else ", việc từ từ)"
        text = (f"💡 Từ {span.start:%H:%M} đến {span.end:%H:%M} bạn đang rảnh ({fmt_minutes(span.minutes)}). "
                f"Làm trước {what} nhé? Gửi /lich lai để Souler xếp vào lịch hôm nay.")
        return [(f"free:{today.isoformat()}", text)]

    def candidates(self, now: datetime) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for finder in (self.slow_deadlines, self.overload, self.free_time):
            try:
                out += finder(now)
            except Exception:  # noqa: BLE001 - một loại lỗi không làm hỏng loại khác
                log.exception("Gợi ý %s lỗi", finder.__name__)
        return out

    # ------------------------------------------------------------------ gửi
    async def tick(self, force: bool = False) -> str | None:
        """Kiểm tra (10 phút một lần) và gửi tối đa một gợi ý. Trả về khoá gợi ý đã gửi."""
        if not force and _time.time() - self._last_check < CHECK_EVERY_S:
            return None
        self._last_check = _time.time()
        now = self.now()
        if not self.can_send(now):
            return None
        for key, text in self.candidates(now):
            if self.store.kv_get(f"suggest_key:{key}"):
                continue
            day_key = f"suggest_count:{now.date().isoformat()}"
            self.store.kv_set(f"suggest_key:{key}", "1")
            self.store.kv_set(day_key, str(int(self.store.kv_get(day_key, "0") or 0) + 1))
            self.store.kv_set("suggest_last_at", str(now.timestamp()))
            await self.app.notify(text)
            return key
        return None
