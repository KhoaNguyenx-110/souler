"""Deadline: hiểu lời nói tự nhiên, xác nhận với chủ, nhắc đúng giờ, bản tin sáng, đồng bộ Google Calendar."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Callable
from zoneinfo import ZoneInfo

from . import gcal
from .store import DL_ACTIVE, DL_DELETED, DL_DONE, Deadline
from .telegram import buttons
from .timeplan import (QuietHours, Reminder, WEEKDAYS, fmt_dt, fmt_minutes, fmt_offset, fmt_until, parse_hhmm,
                       parse_offset, reminder_schedule)

if TYPE_CHECKING:
    from .app import Souler

log = logging.getLogger("souler.deadlines")

TAG_RE = re.compile(r"<souler-deadline>\s*(\{.*?\})\s*</souler-deadline>", re.DOTALL)

DEADLINE_RULES = """\
Current local time: {now} (timezone {tz}, {weekday}).
If the owner's message is mainly asking to remember a deadline, due date, exam, appointment or anything they must
finish by a certain time, do NOT answer normally. Reply with ONLY this block (JSON on one line inside the tags):
<souler-deadline>{{"title": "...", "due": "YYYY-MM-DDTHH:MM", "notes": "...", "effort_min": 0, "assumption": "..."}}</souler-deadline>
- title: short, in the owner's language. due: local time, 24h clock.
- effort_min: your realistic estimate of the total minutes of work / study the owner needs before the deadline
  (e.g. a 10-page report ~ 360, preparing for an exam ~ 600); 0 if no preparation is needed (e.g. an appointment).
  Souler uses it to schedule work sessions in their free time; the owner can correct it.
- No time of day given: use 23:59 of that day and say so in "assumption".
- Be careful with "12h AM", "12 giờ đêm", "nửa đêm": decide the exact date and hour and explain your reading
  in "assumption" (e.g. "12h AM ngày 17/12 = 00:00 ngày 17/12, tức nửa đêm giữa 16 và 17").
- Relative dates ("thứ 6 tuần sau", "mai") are relative to the current local time above; explain in "assumption".
- "assumption" is empty only when nothing was ambiguous.
"""

PARSE_PROMPT = """\
Extract the deadline from the owner's message below and reply with ONLY the <souler-deadline> block.
Message: {text}"""

EDIT_PROMPT = """\
Current proposal: {proposal}
The owner wants to change it: {text}
Reply with ONLY the updated <souler-deadline> block (keep fields the owner did not change)."""


@dataclass
class Proposal:
    title: str
    due: datetime
    notes: str = ""
    assumption: str = ""
    existing_id: int | None = None  # sửa một deadline đã có
    created: float = field(default_factory=time.time)
    effort_min: int = 0             # thời gian cần để làm (phút)

    def as_json(self) -> str:
        return json.dumps({"title": self.title, "due": self.due.strftime("%Y-%m-%dT%H:%M"),
                           "notes": self.notes, "effort_min": self.effort_min, "assumption": self.assumption},
                          ensure_ascii=False)


def parse_tag(text: str, tz: ZoneInfo) -> Proposal | None:
    m = TAG_RE.search(text or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
        due = datetime.fromisoformat(str(data["due"]))
    except (ValueError, KeyError, TypeError):
        return None
    if due.tzinfo is None:
        due = due.replace(tzinfo=tz)
    else:
        due = due.astimezone(tz)
    title = str(data.get("title") or "").strip()
    if not title:
        return None
    try:
        effort = max(0, int(data.get("effort_min") or 0))
    except (TypeError, ValueError):
        effort = 0
    return Proposal(title, due, str(data.get("notes") or "").strip(), str(data.get("assumption") or "").strip(),
                    effort_min=effort)


class DeadlineService:
    def __init__(self, app: "Souler", *, clock: Callable[[], datetime] | None = None,
                 calendar: "gcal.GoogleCalendar | None" = None):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store
        self.tz = ZoneInfo(self.cfg.timezone)
        self.clock = clock or (lambda: datetime.now(self.tz))
        self.quiet = QuietHours.parse(self.cfg.quiet_hours, self.cfg.quiet_shift_to)
        self._calendar = calendar
        self.proposals: dict[str, Proposal] = {}
        self.editing: str | None = None  # token đề xuất đang chờ chủ nhắn phần sửa
        self._gcal_err_at = 0.0

    # ------------------------------------------------------------------ prompt
    def rules(self) -> str:
        now = self.clock()
        return DEADLINE_RULES.format(now=now.strftime("%Y-%m-%d %H:%M"), tz=self.cfg.timezone,
                                     weekday=WEEKDAYS[now.weekday()])

    def schedule(self, due: datetime, offsets: list[str] | None = None) -> list[Reminder]:
        return reminder_schedule(due, offsets or self.cfg.reminder_offsets, self.quiet)

    # ------------------------------------------------------------------ đề xuất & xác nhận
    def proposal_text(self, p: Proposal) -> str:
        now = self.clock()
        lines = ["Mình hiểu là " + ("sửa deadline:" if p.existing_id else "deadline mới:"),
                 f"📌 {p.title}",
                 f"⏰ Hạn: {fmt_dt(p.due, with_year=True)} ({fmt_until(now, p.due)})"]
        if p.notes:
            lines.append(f"📝 {p.notes}")
        if p.effort_min:
            lines.append(f"⏱ Ước lượng thời gian làm: {fmt_minutes(p.effort_min)} (Souler xếp vào giờ trống)")
        else:
            lines.append("⏱ Không cần xếp giờ làm (nếu cần, bấm Sửa và nói \"cần khoảng 3 giờ\")")
        if p.assumption:
            lines.append(f"❓ Cách mình hiểu: {p.assumption}")
        if p.due <= now:
            lines.append("⚠️ Thời điểm này đã qua rồi, bạn kiểm tra lại giúp mình.")
        lines.append("\nSẽ nhắc:")
        for r in self.schedule(p.due):
            note = " (dời sớm khỏi giờ ngủ)" if r.shifted else ""
            if r.at <= now:
                lines.append(f"- trước {r.label}: đã qua, bỏ qua")
            else:
                lines.append(f"- {fmt_dt(r.at)}: trước {r.label}{note}")
        lines.append("+ có trong bản tin 7:00 của ngày liền trước hạn.")
        return "\n".join(lines)

    def proposal_card(self, p: Proposal) -> dict:
        """Dữ liệu có cấu trúc của đề xuất, cho app trên máy vẽ thẻ (Telegram dùng proposal_text)."""
        now = self.clock()
        return {"type": "deadline", "title": p.title, "due": p.due.isoformat(),
                "due_text": fmt_dt(p.due, with_year=True), "left": fmt_until(now, p.due),
                "effort_min": p.effort_min, "effort_text": fmt_minutes(p.effort_min) if p.effort_min else "",
                "notes": p.notes, "assumption": p.assumption, "existing_id": p.existing_id,
                "past": p.due <= now,
                "offsets": [fmt_offset(parse_offset(o)) for o in self.cfg.reminder_offsets]}

    async def propose(self, p: Proposal, by: str | None = None) -> None:
        token = secrets.token_hex(4)
        self.proposals[token] = p
        await self.app.notify(self.proposal_text(p), buttons(
            [("Lưu", f"dl:save:{token}"), ("Sửa", f"dl:edit:{token}"), ("Bỏ", f"dl:drop:{token}")]), by=by,
            card=self.proposal_card(p))

    async def update_fields(self, did: int, *, title: str, due: datetime, notes: str, effort_min: int,
                            offsets: list[str]) -> Deadline | None:
        """Sửa trực tiếp từ form của app (không cần Claude). Mốc nhắc đã qua thì không nhắc dồn."""
        dl = self.store.get_deadline(did)
        if not dl or dl.status != DL_ACTIVE:
            return None
        if due.tzinfo is None:
            due = due.replace(tzinfo=self.tz)
        dl = self.store.update_deadline(dl, title=title, due=due.astimezone(self.tz).isoformat(), notes=notes,
                                        effort_min=max(0, int(effort_min)), offsets=",".join(offsets),
                                        gcal_dirty=1, overdue_sent=0)
        self.store.clear_reminders(dl.id)
        now = self.clock()
        for r in self.schedule(dl.due_dt, dl.offset_list):
            if r.at <= now:
                self.store.mark_reminder(dl.id, r.key)
        await self.sync_one(dl)
        return dl

    async def ask_claude(self, prompt: str) -> tuple[Proposal | None, str, str]:
        """Nhờ Claude (model nhẹ) hiểu deadline. Trả về (đề xuất, văn bản gốc, nhãn model)."""
        from .report import CHAT_SYSTEM_PROMPT, model_label

        run = await self.app.runner(
            self.cfg, prompt, cwd=self.cfg.allowed_root, session_id=str(uuid.uuid4()), resume=False,
            system_prompt=CHAT_SYSTEM_PROMPT.format(data_dir=self.cfg.data_dir) + "\n" + self.rules(),
            time_limit_s=self.cfg.chat_limit_minutes * 60,
            extra_env={"SOULER_TASK_ID": "deadline", "SOULER_MODE": "chat"},
            log_file=self.cfg.logs_dir / "chat.jsonl", model=self.cfg.chat_model or None,
            persist_session=False)  # gọi một lần, không nối tiếp: khỏi để lại file phiên trên ổ C
        self.app.remember_rate(run)
        return parse_tag(run.result_text, self.tz), run.result_text or run.error, \
            model_label(run.model, self.cfg.chat_model)

    async def command(self, text: str) -> None:
        if not text:
            await self.app.notify("Ví dụ: /deadline Thứ 6 tuần sau 17h nộp báo cáo môn X")
            return
        p, raw, by = await self.ask_claude(PARSE_PROMPT.format(text=text))
        if p is None:
            await self.app.notify("Mình chưa hiểu được ngày giờ trong câu này. Bạn ghi rõ hơn giúp mình, "
                                  "ví dụ: /deadline 17h ngày 20/12 nộp báo cáo X", by=by)
            return
        await self.propose(p, by=by)

    async def edit_text(self, text: str) -> None:
        token, self.editing = self.editing, None
        old = self.proposals.get(token or "")
        if not old:
            await self.app.notify("Đề xuất cũ đã hết hiệu lực, bạn gửi lại deadline nhé.")
            return
        p, _, by = await self.ask_claude(EDIT_PROMPT.format(proposal=old.as_json(), text=text))
        if p is None:
            self.editing = token
            await self.app.notify("Mình chưa hiểu phần sửa. Bạn nói lại cụ thể hơn, ví dụ: \"đổi sang 17h ngày 20/12\".",
                                  by=by)
            return
        p.existing_id = old.existing_id
        self.proposals.pop(token, None)
        await self.propose(p, by=by)

    async def start_change(self, did: int, text: str) -> None:
        dl = self.store.get_deadline(did)
        if not dl or dl.status != DL_ACTIVE:
            await self.app.notify("Không thấy deadline đó. Gửi /deadlines để xem số.")
            return
        base = Proposal(dl.title, dl.due_dt, dl.notes, existing_id=dl.id, effort_min=dl.effort_min)
        if not text:
            token = secrets.token_hex(4)
            self.proposals[token] = base
            self.editing = token
            await self.app.notify(f"Bạn muốn sửa gì cho \"{dl.title}\"? Nhắn phần cần sửa.")
            return
        p, _, by = await self.ask_claude(EDIT_PROMPT.format(proposal=base.as_json(), text=text))
        if p is None:
            await self.app.notify("Mình chưa hiểu phần sửa, bạn nói cụ thể hơn giúp mình.", by=by)
            return
        p.existing_id = dl.id
        await self.propose(p, by=by)

    async def on_callback(self, action: str, arg: str, chat_id: int | None, msg_id: int | None, msg_text: str) -> None:
        if action == "done":
            await self.mark_done(int(arg) if arg.isdigit() else 0)
            return
        p = self.proposals.get(arg)
        if not p:
            await self.app.notify("Đề xuất này không còn hiệu lực.")
            return
        mark = {"save": "→ Đã lưu", "edit": "→ Đang sửa", "drop": "→ Đã bỏ"}.get(action, "")
        if chat_id and msg_id and mark:
            await self.app.tg.edit(chat_id, msg_id, f"{msg_text}\n\n{mark}")
        if action == "drop":
            self.proposals.pop(arg, None)
            await self.app.notify("Đã bỏ, không lưu deadline này.")
        elif action == "edit":
            self.editing = arg
            await self.app.notify("Bạn nhắn phần cần sửa, ví dụ: \"đổi sang 17h\" hoặc \"tên là Báo cáo cuối kỳ\".")
        elif action == "save":
            self.proposals.pop(arg, None)
            await self.save(p)

    async def save(self, p: Proposal) -> Deadline:
        now = self.clock()
        offsets = list(self.cfg.reminder_offsets)
        if p.existing_id and (dl := self.store.get_deadline(p.existing_id)):
            dl = self.store.update_deadline(dl, title=p.title, due=p.due.isoformat(), notes=p.notes,
                                            gcal_dirty=1, overdue_sent=0, effort_min=p.effort_min)
            self.store.clear_reminders(dl.id)
        else:
            dl = self.store.add_deadline(p.title, p.due.isoformat(), p.notes, offsets, p.effort_min)
        for r in self.schedule(p.due, dl.offset_list):  # mốc đã qua thì không nhắc dồn
            if r.at <= now:
                self.store.mark_reminder(dl.id, r.key)
        synced = await self.sync_one(dl)
        where = "Đã lưu và ghi vào lịch Google \"Souler\"." if synced else \
            "Đã lưu. Souler sẽ nhắc qua Telegram" + ("" if gcal.is_configured(self.cfg) else
                                                     " (chưa kết nối Google Calendar).")
        await self.app.notify(f"{where}\nDeadline #{dl.id}: {dl.title} · {fmt_dt(p.due)}")
        return dl

    async def mark_done(self, did: int) -> None:
        dl = self.store.get_deadline(did)
        if not dl or dl.status == DL_DELETED:
            await self.app.notify("Không thấy deadline đó.")
            return
        self.store.update_deadline(dl, status=DL_DONE, gcal_dirty=1)
        self.app.timetable._cancel_future_blocks("deadline", dl.id)
        await self.sync_one(dl)
        await self.app.notify(f"Tuyệt! Đã đánh dấu xong: {dl.title}")

    async def delete(self, did: int) -> None:
        dl = self.store.get_deadline(did)
        if not dl or dl.status == DL_DELETED:
            await self.app.notify("Không thấy deadline đó.")
            return
        self.store.update_deadline(dl, status=DL_DELETED, gcal_dirty=1)
        self.app.timetable._cancel_future_blocks("deadline", dl.id)
        await self.sync_one(dl)
        await self.app.notify(f"Đã xoá deadline #{dl.id}: {dl.title}")

    def list_text(self) -> str:
        now = self.clock()
        items = self.store.deadlines(DL_ACTIVE)
        if not items:
            return "Chưa có deadline nào. Cứ nhắn tự nhiên, ví dụ: \"Thứ 6 tuần sau 17h nộp báo cáo X\"."
        lines = ["Deadline đang theo dõi:"]
        for d in items:
            effort = f" · cần {fmt_minutes(d.effort_min)}" if d.effort_min else ""
            lines.append(f"#{d.id} {d.title}\n    {fmt_dt(d.due_dt)} · {fmt_until(now, d.due_dt)}{effort}")
        lines.append("\n/done <số> khi xong · /sua <số> [nội dung] để sửa · /xoa <số> để xoá")
        return "\n".join(lines)

    # ------------------------------------------------------------------ nhắc & bản tin
    def _brief_due(self, now: datetime) -> bool:
        bt = parse_hhmm(self.cfg.brief_time)
        today = now.date().isoformat()
        if self.store.kv_get("last_brief") == today:
            return False
        start = now.replace(hour=bt.hour, minute=bt.minute, second=0, microsecond=0)
        return start <= now < start + timedelta(hours=5)  # máy bật muộn vẫn gửi, nhưng không quá trưa

    def brief_text(self, now: datetime) -> str:
        items = self.store.deadlines(DL_ACTIVE)
        soon = [d for d in items if now < d.due_dt <= now + timedelta(hours=24)]
        overdue = [d for d in items if d.due_dt <= now]
        week = [d for d in items if now + timedelta(hours=24) < d.due_dt <= now + timedelta(days=7)]
        lines = [f"☀️ Bản tin {WEEKDAYS[now.weekday()]} {now.day:02d}/{now.month:02d}"]
        if soon:
            lines.append("\nTrong 24 giờ tới:")
            lines += [f"⚠️ {fmt_dt(d.due_dt)}: {d.title} ({fmt_until(now, d.due_dt)})" for d in soon]
        else:
            lines.append("\nKhông có deadline nào trong 24 giờ tới.")
        if overdue:
            lines.append("\nĐã quá hạn, chưa đánh dấu xong:")
            lines += [f"- #{d.id} {d.title} ({fmt_dt(d.due_dt)})" for d in overdue]
        if week:
            lines.append("\n7 ngày tới:")
            lines += [f"- {fmt_dt(d.due_dt)}: {d.title}" for d in week]
        timetable = getattr(self.app, "timetable", None)
        if timetable is not None:
            lines += timetable.brief_lines(now)
        return "\n".join(lines)

    def _next_wake(self, now: datetime) -> datetime | None:
        """Lần kết thúc giờ yên tĩnh kế tiếp (ví dụ 7:00 sáng mai nếu giờ là 23:30)."""
        if not self.quiet:
            return None
        wake = datetime.combine(now.date(), self.quiet.end, tzinfo=now.tzinfo)
        return wake if wake > now else wake + timedelta(days=1)

    async def tick(self) -> None:
        now = self.clock()
        quiet_now = bool(self.quiet and self.quiet.contains(now))
        for dl in self.store.deadlines(DL_ACTIVE):
            due = dl.due_dt
            pending = [r for r in self.schedule(due, dl.offset_list)
                       if r.at <= now and not self.store.reminder_sent(dl.id, r.key)]
            if pending and due > now:
                # Giờ yên tĩnh: giữ lại nếu deadline còn sau giờ dậy (nhắc trễ do máy tắt thì đợi sáng).
                wake = self._next_wake(now) if quiet_now else None
                if wake is None or due <= wake:
                    r = pending[-1]  # chỉ gửi mốc gần nhất, không dồn nhiều tin
                    late = (now - r.at) > timedelta(minutes=15)
                    text = (f"⏰ Nhắc deadline (trước {r.label}): {dl.title}\n"
                            f"Hạn: {fmt_dt(due)} · {fmt_until(now, due)}")
                    if late:
                        text += "\n(Nhắc muộn hơn dự kiến vì máy tắt hoặc ngủ lúc đó.)"
                    await self.app.notify(text, buttons([("Xong rồi", f"dl:done:{dl.id}")]))
                    for x in pending:
                        self.store.mark_reminder(dl.id, x.key)
            if due <= now and not dl.overdue_sent and not quiet_now:
                for r in self.schedule(due, dl.offset_list):
                    self.store.mark_reminder(dl.id, r.key)
                self.store.update_deadline(dl, overdue_sent=1)
                await self.app.notify(f"⌛ Đã tới hạn: {dl.title} ({fmt_dt(due)}).\nXong chưa? Nếu cần dời hạn, "
                                      f"gửi /sua {dl.id} <hạn mới>.", buttons([("Xong rồi", f"dl:done:{dl.id}")]))
        if self._brief_due(now):
            self.store.kv_set("last_brief", now.date().isoformat())
            await self.app.notify(self.brief_text(now))
        await self.sync_dirty()

    # ------------------------------------------------------------------ Google Calendar
    @property
    def calendar(self) -> "gcal.GoogleCalendar | None":
        if self._calendar is None and gcal.is_configured(self.cfg):
            self._calendar = gcal.GoogleCalendar(self.cfg)
        return self._calendar

    async def sync_one(self, dl: Deadline) -> bool:
        cal = self.calendar
        if cal is None:
            return False
        try:
            if dl.status == DL_DELETED:
                await asyncio.to_thread(cal.delete, dl.gcal_event_id)
                self.store.update_deadline(dl, gcal_dirty=0, gcal_event_id="")
            else:
                ev = await asyncio.to_thread(cal.upsert, dl, self.schedule(dl.due_dt, dl.offset_list))
                self.store.update_deadline(dl, gcal_dirty=0, gcal_event_id=ev)
            return True
        except gcal.GoogleError as e:
            log.warning("Đồng bộ Google Calendar lỗi: %s", e)
            if time.time() - self._gcal_err_at > 6 * 3600:
                self._gcal_err_at = time.time()
                await self.app.notify(f"Chưa ghi được lên Google Calendar: {e}\nSouler vẫn nhắc qua Telegram "
                                      "và sẽ tự thử lại.")
            return False

    async def sync_dirty(self) -> None:
        if self.calendar is None:
            return
        for dl in self.store.dirty_deadlines():
            if not await self.sync_one(dl):
                break
