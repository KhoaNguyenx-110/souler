"""Dữ liệu cho app Souler trên máy (giai đoạn 7): Hôm nay, Lịch tuần, Deadline, Hỏi đáp, Cài đặt.

Chỉ đọc và tính toán, không gửi tin. Mọi thời điểm trả về dạng ISO 8601 có múi giờ; kèm sẵn vài câu tiếng Việt
(còn bao lâu, đã làm bao nhiêu) để app khỏi phải tự viết lại.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from . import agent
from .deadlines import TAG_RE as DEADLINE_TAG_RE
from .memory import LONG_DAYS, LONG_TURNS, MEM_TAG_RE, short_title
from .planner import CLASS, DEADLINE, STUDY, PlanResult, free_spans, plan
from .report import _pct, model_name
from .store import DL_ACTIVE, DL_DONE, STATUS_VI
from .timeplan import WEEKDAYS, fmt_dt, fmt_minutes, fmt_offset, fmt_until, parse_offset
from .timetable import BUSY_RE, TODO_RE, parse_busy, parse_todo

if TYPE_CHECKING:
    from .app import Souler

WEEKDAYS_SHORT = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
WARN_HOURS = 72            # deadline còn ≤ 72 giờ mà còn phần chưa xếp lịch: tô hổ phách
SUGGEST_FREE_MIN = 60      # khoảng rảnh tối thiểu để gợi ý trên trang Hôm nay


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes")


def _day_label(day: date, today: date) -> str:
    rel = {today: "Hôm nay", today + timedelta(days=1): "Ngày mai", today - timedelta(days=1): "Hôm qua"}.get(day)
    base = f"{WEEKDAYS[day.weekday()]}, {day.day} tháng {day.month}"
    return f"{rel} · {base}" if rel else base


class AppViews:
    def __init__(self, app: "Souler"):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store

    @property
    def tt(self):
        return self.app.timetable

    def now(self) -> datetime:
        return self.app.deadlines.clock()

    # ------------------------------------------------------------------ lịch: các mục của một ngày
    def _projection(self, now: datetime, until: date):
        """Xếp thử từ bây giờ tới `until` (một lần cho cả khoảng, để không đếm trùng việc giữa các ngày)."""
        items, no_effort = self.tt.work_items(now)
        first = now.date()
        while first <= until and self._approved(first):  # ngày đã duyệt giữ nguyên lịch, không xếp thêm
            first += timedelta(days=1)
        if first > until:
            return PlanResult(), no_effort
        res = plan(now, items, self.tt.busy_rules(), self.tt.settings(), fixed=self.tt.fixed_spans(now),
                   todo_until=until, start_day=first, study=self.app.roadmap.study_plan(now))
        return res, no_effort

    def _approved(self, day: date) -> bool:
        return self.store.kv_get(f"plan_day:{day.isoformat()}") == "approved"

    def day_items(self, day: date, now: datetime, projection=None) -> list[dict]:
        tz = self.tt.tz
        out: list[dict] = []
        for r in self.tt.busy_rules():
            if r.occurs(day):
                s = r.span(day, tz)
                out.append({"type": "class" if r.kind == CLASS else "busy", "id": r.id, "title": r.title,
                            "room": r.room, "start": _iso(s.start), "end": _iso(s.end), "status": "fixed"})
        for b in self.tt.approved_on(day):
            s = datetime.fromisoformat(b["start"]).astimezone(tz)
            e = datetime.fromisoformat(b["end_t"]).astimezone(tz)
            out.append(self._block_item(b["kind"], b["item_id"], b["title"], s, e, b["status"], block_id=b["id"]))
        if projection is not None and day >= now.date() and not self._approved(day):
            for pb in projection.on(day):
                item = self._block_item(pb.kind, pb.item_id, pb.title, pb.start, pb.end, "projected")
                item["over_cap"] = pb.over_cap
                out.append(item)
        out.sort(key=lambda x: (x["start"], x["end"]))
        for x in out:
            s, e = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"])
            x["now"] = s <= now < e
            x["past"] = e <= now
            x["minutes"] = int((e - s).total_seconds() // 60)
        return out

    def _block_item(self, kind: str, item_id: int, title: str, s: datetime, e: datetime, status: str,
                    block_id: int | None = None) -> dict:
        due_text = ""
        if kind == DEADLINE and (dl := self.store.get_deadline(item_id)):
            due_text = fmt_dt(dl.due_dt)
        kind_type = {DEADLINE: "work", STUDY: "study"}.get(kind, "todo")
        return {"type": kind_type, "id": block_id, "item_kind": kind,
                "item_id": item_id, "title": title, "start": _iso(s), "end": _iso(e), "status": status,
                "due_text": due_text}

    # ------------------------------------------------------------------ deadline
    def deadline_info(self, d, now: datetime) -> dict:
        done, planned = self.tt._block_minutes(DEADLINE, d.id, now)
        effort = d.effort_min or 0
        unplanned = max(0, effort - done - planned)
        left_h = (d.due_dt - now).total_seconds() / 3600
        days = sorted({datetime.fromisoformat(b["start"]).astimezone(self.tt.tz).date()
                       for b in self.store.blocks_of(DEADLINE, d.id)
                       if b["status"] == "approved" and datetime.fromisoformat(b["end_t"]) > now})
        if d.status != DL_ACTIVE:
            state = "done" if d.status == DL_DONE else d.status
        elif d.due_dt <= now:
            state = "overdue"
        elif not effort:
            state = "no_effort"
        elif unplanned > 0 and done + planned == 0:
            state = "unscheduled"
        elif unplanned > 0:
            state = "partly"
        else:
            state = "scheduled"
        pct = min(100, round(100 * done / effort)) if effort else 0
        if state == "overdue":
            progress = f"quá hạn · đã làm {fmt_minutes(done)}" if done else "quá hạn"
        elif state == "no_effort":
            progress = "chưa có thời lượng, chưa xếp lịch"
        elif state == "unscheduled":
            progress = f"{pct}% · chưa có trong lịch"
        elif state == "partly":
            progress = f"{pct}% · còn {fmt_minutes(unplanned)} chưa xếp"
        elif state == "done":
            progress = f"xong · {fmt_dt(datetime.fromtimestamp(d.updated_at, self.tt.tz))}"
        elif done:
            progress = f"{pct}% · {fmt_minutes(done)} đã làm"
        else:
            progress = f"{pct}% · đã xếp " + " và ".join(WEEKDAYS_SHORT[x.weekday()] for x in days[:3])
        warn = state == "overdue" or (state in ("unscheduled", "partly", "no_effort") and left_h <= WARN_HOURS)
        return {
            "id": d.id, "title": d.title, "notes": d.notes, "due": _iso(d.due_dt), "due_text": fmt_dt(d.due_dt),
            "due_short": f"{d.due_dt:%H:%M} {WEEKDAYS_SHORT[d.due_dt.weekday()]} {d.due_dt:%d/%m}",
            "left": fmt_until(now, d.due_dt), "left_hours": round(left_h, 2), "effort_min": effort,
            "effort_text": fmt_minutes(effort) if effort else "", "done_min": done, "planned_min": planned,
            "unplanned_min": unplanned, "pct": pct, "state": state, "progress": progress, "warn": warn,
            "offsets": d.offset_list, "offsets_text": [fmt_offset(parse_offset(o)) for o in d.offset_list],
            "status": d.status,
        }

    def deadlines(self, status: str = "active") -> dict:
        now = self.now()
        statuses = {"active": (DL_ACTIVE,), "done": (DL_DONE,), "all": (DL_ACTIVE, DL_DONE)}.get(status, (DL_ACTIVE,))
        rows = self.store.deadlines(*statuses)
        if status == "done":
            rows = sorted(rows, key=lambda d: d.updated_at, reverse=True)
        recent_done = sorted(self.store.deadlines(DL_DONE), key=lambda d: d.updated_at, reverse=True)[:3]
        return {"now": _iso(now), "items": [self.deadline_info(d, now) for d in rows],
                "active_count": len(self.store.deadlines(DL_ACTIVE)),
                "recent_done": [self.deadline_info(d, now) for d in recent_done],
                "offsets_default": list(self.cfg.reminder_offsets),
                "quiet_hours": self.cfg.quiet_hours, "quiet_shift_to": self.cfg.quiet_shift_to}

    # ------------------------------------------------------------------ trang Hôm nay
    def today(self) -> dict:
        now = self.now()
        day = now.date()
        res, _ = self._projection(now, day)
        items = self.day_items(day, now, res)
        current = next((x for x in items if x["now"] and x["status"] != "missed"), None)
        upcoming = [x for x in items if datetime.fromisoformat(x["start"]) > now and x["status"] != "missed"]
        nxt = upcoming[0] if upcoming else None
        focus = None
        if current:
            end = datetime.fromisoformat(current["end"])
            start = datetime.fromisoformat(current["start"])
            span = max(1.0, (end - start).total_seconds())
            focus = {"mode": "now", "item": current, "remaining_min": int((end - now).total_seconds() // 60),
                     "progress": round((now - start).total_seconds() / span, 3)}
        elif nxt:
            focus = {"mode": "next", "item": nxt,
                     "remaining_min": int((datetime.fromisoformat(nxt["start"]) - now).total_seconds() // 60),
                     "progress": 0}
        dls = [self.deadline_info(d, now) for d in self.store.deadlines(DL_ACTIVE)]
        dls.sort(key=lambda x: x["due"])
        work = [x for x in items if x["type"] in ("work", "todo", "study")]
        return {
            "now": _iso(now), "date": day.isoformat(), "date_label": _day_label(day, day).split(" · ", 1)[-1],
            "items": items, "focus": focus, "next": nxt if current else (upcoming[1] if len(upcoming) > 1 else None),
            "counts": {"total": len(items), "done": sum(1 for x in work if x["status"] == "done")},
            "deadlines": dls[:4], "suggestion": self.suggestion(now, dls),
            "plan_state": self.store.kv_get(f"plan_day:{day.isoformat()}") or "",
        }

    def suggestion(self, now: datetime, dls: list[dict]) -> dict | None:
        """Khoảng rảnh hôm nay + việc nên làm (không gửi tin, chỉ để app hiện)."""
        items, _ = self.tt.work_items(now)
        pending = sorted((i for i in items if i.remaining_min > 0 and (i.due is None or i.due > now)),
                         key=lambda i: (i.kind != DEADLINE, i.due or datetime.max.replace(tzinfo=now.tzinfo)))
        if not pending:
            return None
        today = now.date()
        taken = [s for s in self.tt.fixed_spans(now) if s.start.astimezone(now.tzinfo).date() == today]
        spans = free_spans(today, now.tzinfo, self.tt.busy_rules(), self.tt.settings(), taken,
                           not_before=now + timedelta(minutes=10))
        span = next((s for s in spans if s.minutes >= SUGGEST_FREE_MIN), None)
        if span is None:
            return None
        it = pending[0]
        return {"start": _iso(span.start), "end": _iso(span.end), "minutes": span.minutes,
                "item_kind": it.kind, "item_id": it.id, "title": it.title,
                "text": f"{span.start:%H:%M}–{span.end:%H:%M} hôm nay đang rảnh. Xếp \"{it.title}\" vào đó?"}

    # ------------------------------------------------------------------ trang Lịch tuần
    def week(self, start: date | None = None) -> dict:
        now = self.now()
        today = now.date()
        start = start or today
        monday = start - timedelta(days=start.weekday())
        sunday = monday + timedelta(days=6)
        res, no_effort = self._projection(now, max(sunday, today)) if sunday >= today else (None, [])
        days = []
        sched = proj = 0
        for n in range(7):
            day = monday + timedelta(days=n)
            items = self.day_items(day, now, res)
            for x in items:
                if x["type"] in ("work", "todo", "study") and x["status"] in ("approved", "done"):
                    sched += x["minutes"]
                elif x["status"] == "projected":
                    proj += x["minutes"]
            marks = [{"id": d.id, "title": d.title, "due": _iso(d.due_dt), "time": f"{d.due_dt:%H:%M}"}
                     for d in self.store.deadlines(DL_ACTIVE) if d.due_dt.astimezone(self.tt.tz).date() == day]
            days.append({"date": day.isoformat(), "weekday": WEEKDAYS[day.weekday()], "short": WEEKDAYS_SHORT[day.weekday()],
                         "label": f"{day.day:02d}/{day.month:02d}", "is_today": day == today, "items": items,
                         "deadlines": marks, "plan_state": self.store.kv_get(f"plan_day:{day.isoformat()}") or ""})
        warnings = []
        if res:
            for (kind, iid), miss in res.short.items():
                dl = self.store.get_deadline(iid) if kind == DEADLINE else None
                if dl:
                    warnings.append(f"Không kịp hạn \"{dl.title}\": còn thiếu khoảng {fmt_minutes(miss)} dù đã dùng "
                                    "hết giờ trống.")
            for d, mins in sorted(res.over_days.items()):
                if monday <= d <= sunday:
                    warnings.append(f"{WEEKDAYS[d.weekday()]} {d:%d/%m} phải làm {fmt_minutes(mins)} "
                                    f"(quá {fmt_minutes(self.cfg.daily_max_minutes)}) để kịp hạn.")
        for d in no_effort:
            warnings.append(f"\"{d.title}\" chưa có thời lượng làm nên Souler chưa xếp lịch.")
        return {"now": _iso(now), "start": monday.isoformat(), "end": sunday.isoformat(),
                "range": f"{monday:%d/%m} – {sunday:%d/%m}", "days": days,
                "scheduled_min": sched, "projected_min": proj,
                "summary": f"Đã duyệt {fmt_minutes(sched)} · dự kiến thêm {fmt_minutes(proj)} · "
                           f"tối đa {fmt_minutes(self.cfg.daily_max_minutes)}/ngày",
                "warnings": warnings, "travel_minutes": self.cfg.travel_minutes}

    # ------------------------------------------------------------------ Hỏi đáp
    @staticmethod
    def clean_answer(text: str) -> str:
        """Câu trả lời đã lưu có thể chứa khối JSON (đề xuất deadline / giờ bận / việc): đổi thành câu dễ đọc."""
        m = DEADLINE_TAG_RE.search(text or "")
        if m:
            title = re.search(r'"title"\s*:\s*"([^"]*)"', m.group(1))
            return f"(Đề xuất deadline: {title.group(1) if title else '…'})"
        if BUSY_RE.search(text or ""):
            b = parse_busy(text)
            return f"(Đề xuất giờ bận: {b['title']} {b['start']}–{b['end']})" if b else "(Đề xuất giờ bận)"
        if TODO_RE.search(text or ""):
            t = parse_todo(text)
            return f"(Đề xuất việc từ từ: {t['title']})" if t else "(Đề xuất việc từ từ)"
        return MEM_TAG_RE.sub("", text or "").strip()

    def _turns(self, conv_id: int, limit: int = 400) -> list[dict]:
        tz = self.tt.tz
        out = []
        for r in self.store.conv_turns(conv_id)[-limit:]:
            text = r["text"] if r["role"] == "owner" else self.clean_answer(r["text"])
            if text:
                out.append({"id": r["id"], "role": r["role"], "text": text,
                            "at": _iso(datetime.fromtimestamp(r["at"], tz)), "via": r["via"] or "telegram"})
        return out

    def _conv_head(self, c) -> dict:
        tz = self.tt.tz
        first = next((r["text"] for r in self.store.conv_turns(c["id"]) if r["role"] == "owner"), "")
        ts = lambda v: _iso(datetime.fromtimestamp(v, tz)) if v else None  # noqa: E731
        return {"id": c["id"], "title": c["title"] or short_title(first) or "Cuộc trò chuyện",
                "summary": c["summary"] or "", "status": c["status"], "started_at": ts(c["started_at"]),
                "ended_at": ts(c["ended_at"]), "turns": self.store.conv_owner_turns(c["id"]),
                "closed_via": c["closed_via"] or "", "summarizing": c["status"] == "closed" and not c["summary"]}

    def chat(self, limit: int = 400) -> dict:
        conv = self.store.open_conversation()
        current = self._conv_head(conv) if conv else None
        turns = self._turns(conv["id"], limit) if conv else []
        past = [self._conv_head(c) for c in self.store.closed_conversations()]
        waiting = ""
        if self.app.deadlines.editing:
            waiting = "Souler đang chờ bạn nhắn phần cần sửa của đề xuất deadline."
        elif self.tt.plan_editing:
            waiting = "Souler đang chờ bạn nhắn điều muốn đổi trong lịch."
        elif self.tt.editing:
            waiting = "Souler đang chờ bạn nhắn phần cần sửa của đề xuất."
        return {"conversation": current, "turns": turns, "past": past, "waiting": waiting,
                "model": model_name(self.cfg.chat_model, self.cfg.chat_model),
                "long_turns": LONG_TURNS, "long_days": LONG_DAYS}

    def conversation(self, conv_id: int) -> dict | None:
        c = self.store.conversation(conv_id)
        if not c:
            return None
        return {"conversation": self._conv_head(c), "turns": self._turns(conv_id),
                "model": model_name(self.cfg.chat_model, self.cfg.chat_model)}

    # ------------------------------------------------------------------ trạng thái (icon cuối dock)
    def status(self) -> dict:
        cur = self.app.current
        five = five_reset = None
        info = self.app.last_rate_limit or {}
        windows = info.get("unifiedWindows") if isinstance(info, dict) else None
        if isinstance(windows, dict) and isinstance(windows.get("five_hour"), dict):
            five = _pct(windows["five_hour"].get("utilization"))
            reset = windows["five_hour"].get("resetsAt")
            five_reset = reset if isinstance(reset, (int, float)) else None
        waiting = self.store.by_status("wait_continue")
        return {"running": True, "telegram": bool(self.cfg.telegram_token and self.cfg.owner_chat_id),
                "task_account": self.cfg.task_account if agent.enabled(self.cfg) else "",
                "current_task": {"id": cur.id, "project": cur.project} if cur else None,
                "waiting_tasks": [{"id": t.id, "project": t.project, "status": STATUS_VI.get(t.status, t.status)}
                                  for t in waiting],
                "rate_five_hour_pct": round(five) if five is not None else None,
                "rate_at": self.app.last_rate_at, "rate_five_hour_resets_at": five_reset,
                "rate_refreshing": self.app.rate_refreshing,
                "deadline_count": len(self.store.deadlines(DL_ACTIVE))}

    # ------------------------------------------------------------------ cài đặt
    def settings(self) -> dict:
        c = self.cfg
        return {
            "values": {
                "reminder_offsets": list(c.reminder_offsets), "quiet_hours": c.quiet_hours,
                "quiet_shift_to": c.quiet_shift_to, "brief_time": c.brief_time, "plan_time": c.plan_time,
                "block_remind_minutes": c.block_remind_minutes, "block_max_minutes": c.block_max_minutes,
                "break_minutes": c.break_minutes, "daily_max_minutes": c.daily_max_minutes,
                "travel_minutes": c.travel_minutes, "todo_daily_minutes": c.todo_daily_minutes,
                "weekly_report_weekday": c.weekly_report_weekday, "weekly_report_time": c.weekly_report_time,
                "suggestions": c.suggestions, "model": c.model, "chat_model": c.chat_model,
                "keep_awake_on_ac": c.keep_awake_on_ac,
            },
            "info": {"task_account": c.task_account if agent.enabled(c) else "",
                     "telegram": bool(c.telegram_token and c.owner_chat_id),
                     "config_file": str(c.config_file)},
        }


def parse_day(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------- ghi cài đặt từ app
MODELS = ("opus", "sonnet", "haiku")
_INT_RANGES = {
    "block_remind_minutes": (0, 120), "block_max_minutes": (30, 240), "break_minutes": (0, 120),
    "daily_max_minutes": (30, 960), "travel_minutes": (0, 180), "todo_daily_minutes": (0, 240),
    "weekly_report_weekday": (0, 6),
}
_HHMM_KEYS = ("quiet_shift_to", "brief_time", "plan_time", "weekly_report_time")
_BOOL_KEYS = ("suggestions", "keep_awake_on_ac")
_LABELS = {
    "reminder_offsets": "Nhắc deadline trước", "quiet_hours": "Giờ yên tĩnh", "quiet_shift_to": "Dời nhắc về",
    "brief_time": "Bản tin sáng", "plan_time": "Gửi lịch ngày mai", "weekly_report_time": "Giờ báo cáo tuần",
    "model": "Model cho task", "chat_model": "Model cho hỏi đáp",
}


def _hhmm(v) -> str | None:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(v))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _toml_str(s: str) -> str:
    return "'" + s.replace("'", "") + "'"


def validate_settings(changes: dict) -> tuple[dict[str, object], dict[str, str], list[str]]:
    """(giá trị mới đã chuẩn hoá, dòng TOML để ghi, lỗi). Có lỗi thì không ghi gì."""
    values: dict[str, object] = {}
    toml: dict[str, str] = {}
    errors: list[str] = []
    for key, raw in changes.items():
        label = _LABELS.get(key, key)
        if key in _INT_RANGES:
            lo, hi = _INT_RANGES[key]
            try:
                n = int(raw)
            except (TypeError, ValueError):
                errors.append(f"{key}: cần là số nguyên")
                continue
            if not lo <= n <= hi:
                errors.append(f"{key}: cần trong khoảng {lo}–{hi}")
                continue
            values[key], toml[key] = n, str(n)
        elif key in _HHMM_KEYS:
            v = _hhmm(raw)
            if not v:
                errors.append(f"{label}: cần dạng giờ HH:MM, ví dụ 21:00")
                continue
            values[key], toml[key] = v, _toml_str(v)
        elif key in _BOOL_KEYS:
            if not isinstance(raw, bool):
                errors.append(f"{key}: cần bật hoặc tắt")
                continue
            values[key], toml[key] = raw, "true" if raw else "false"
        elif key in ("model", "chat_model"):
            if raw not in MODELS:
                errors.append(f"{label}: chỉ chọn {', '.join(MODELS)}")
                continue
            values[key], toml[key] = raw, _toml_str(raw)
        elif key == "quiet_hours":
            s = str(raw).strip().lower()
            if s in ("off", ""):
                values[key], toml[key] = "off", "'off'"
                continue
            parts = s.split("-")
            hm = [_hhmm(p) for p in parts] if len(parts) == 2 else [None]
            if None in hm or hm[0] == hm[1]:
                errors.append(f"{label}: cần dạng 23:00-07:00 (hoặc off)")
                continue
            v = f"{hm[0]}-{hm[1]}"
            values[key], toml[key] = v, _toml_str(v)
        elif key == "reminder_offsets":
            if not isinstance(raw, list) or not raw:
                errors.append(f"{label}: cần ít nhất một mốc")
                continue
            try:
                offs = sorted({str(o).strip().lower() for o in raw}, key=lambda o: -parse_offset(o).total_seconds())
            except ValueError:
                errors.append(f"{label}: mốc dạng 4d, 5h, 30m")
                continue
            if len(offs) > 5:
                errors.append(f"{label}: tối đa 5 mốc")
                continue
            values[key], toml[key] = offs, "[" + ", ".join(_toml_str(o) for o in offs) + "]"
        else:
            errors.append(f"Không sửa được mục {key} từ app")
    return values, toml, errors

