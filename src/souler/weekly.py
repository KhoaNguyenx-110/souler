"""Báo cáo tuần (giai đoạn 6): tối Chủ Nhật 20:30, hoặc /tuan bất cứ lúc nào.

Code tổng hợp số liệu 7 ngày qua (task, deadline, giờ làm theo thời gian biểu, việc từ từ, trí nhớ) và 7 ngày tới;
Claude (model hỏi đáp) viết thêm 2-3 câu nhận xét. Claude lỗi thì vẫn gửi phần số liệu.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from .report import model_label
from .store import CANCELLED, DL_ACTIVE, DL_DONE, DONE, FAILED, FINISHED, STATUS_VI, WAIT_CONTINUE
from .timeplan import fmt_dt, fmt_minutes, parse_hhmm

if TYPE_CHECKING:
    from .app import Souler

log = logging.getLogger("souler.weekly")

COMMENT_PROMPT = """\
Đây là số liệu tuần qua của chủ (do Souler tổng hợp):

{stats}

Điều Souler biết về chủ:
{memories}

Viết 2-3 câu nhận xét ngắn, thân thiện bằng tiếng Việt: điểm làm tốt, điều cần để ý, và MỘT lời khuyên cụ thể cho
tuần tới (dựa trên deadline sắp tới). Không lặp lại số liệu dài dòng, không dùng Markdown, không chào hỏi."""


class WeeklyReport:
    def __init__(self, app: "Souler"):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store

    @property
    def tz(self):
        return self.app.deadlines.tz

    def now(self) -> datetime:
        return self.app.deadlines.clock()

    # ------------------------------------------------------------------ số liệu
    def stats(self, now: datetime) -> str:
        since = now - timedelta(days=7)
        ahead = now + timedelta(days=7)
        ts = since.timestamp()
        lines = [f"📊 Báo cáo tuần {since:%d/%m} – {now:%d/%m}"]

        # Task
        tasks = self.store.tasks_since(ts)
        if tasks:
            done = sum(1 for t in tasks if t.status in (DONE, FINISHED))
            waiting = sum(1 for t in tasks if t.status == WAIT_CONTINUE)
            bad = sum(1 for t in tasks if t.status in (FAILED, CANCELLED))
            mins = sum(t.seconds for t in tasks) / 60
            head = f"\n💻 Task: {len(tasks)} task ({done} xong"
            head += f", {waiting} chờ tiếp tục" if waiting else ""
            head += f", {bad} lỗi/huỷ" if bad else ""
            lines.append(head + f"), Claude chạy tổng {fmt_minutes(int(mins))}.")
            lines += [f"- #{t.id} {t.project}: {STATUS_VI.get(t.status, t.status)}" for t in tasks[-8:]]
        else:
            lines.append("\n💻 Task: tuần này không có task nào.")

        # Deadline
        done_dl = [d for d in self.store.deadlines(DL_DONE) if d.updated_at >= ts]
        late_done = [d for d in done_dl if datetime.fromtimestamp(d.updated_at, self.tz) > d.due_dt]
        overdue = [d for d in self.store.deadlines(DL_ACTIVE) if since <= d.due_dt <= now]
        dl_line = f"\n📌 Deadline: xong {len(done_dl)}"
        if done_dl:
            dl_line += f" ({len(done_dl) - len(late_done)} đúng hạn, {len(late_done)} trễ)"
        dl_line += f"; quá hạn chưa xong {len(overdue)}." if overdue else "."
        lines.append(dl_line)
        lines += [f"- ⚠️ {d.title} (hạn {fmt_dt(d.due_dt)})" for d in overdue]

        # Thời gian biểu
        planned = done_m = missed = 0
        missed_n = 0
        for b in self.store.blocks("approved", "done", "missed"):
            s = datetime.fromisoformat(b["start"]).astimezone(self.tz)
            e = datetime.fromisoformat(b["end_t"]).astimezone(self.tz)
            if not (since <= s <= now):
                continue
            m = int((e - s).total_seconds() // 60)
            planned += m
            if b["status"] == "done":
                done_m += m
            elif b["status"] == "missed" or e <= now:  # tới giờ mà không bấm gì = chưa làm
                missed += m
                missed_n += 1
        if planned:
            pct = round(100 * done_m / planned)
            lines.append(f"\n🗓 Thời gian biểu: đã làm {fmt_minutes(done_m)} / kế hoạch {fmt_minutes(planned)} "
                         f"({pct}%)" + (f", bỏ lỡ {missed_n} khung." if missed_n else "."))
        else:
            lines.append("\n🗓 Thời gian biểu: tuần này chưa có khung làm việc nào được duyệt.")
        todo_done = [t for t in self.store.todos("done") if (t["updated_at"] or 0) >= ts]
        if todo_done:
            lines.append(f"🧹 Việc từ từ xong: {', '.join(t['title'] for t in todo_done[:5])}.")
        if rm_line := self.app.roadmap.weekly_line(since):
            lines.append(rm_line)

        # Tuần tới
        nxt = [d for d in self.store.deadlines(DL_ACTIVE) if now < d.due_dt <= ahead]
        if nxt:
            need = sum(d.effort_min for d in nxt)
            lines.append(f"\n⏭ 7 ngày tới: {len(nxt)} deadline" + (f", cần khoảng {fmt_minutes(need)}" if need else "")
                         + ":")
            lines += [f"- {d.title} (hạn {fmt_dt(d.due_dt)})"
                      + (f", ~{fmt_minutes(d.effort_min)}" if d.effort_min else "") for d in nxt]
        else:
            lines.append("\n⏭ 7 ngày tới: không có deadline nào.")

        new_mem = [m for m in self.store.memories() if (m["created_at"] or 0) >= ts]
        if new_mem:
            lines.append(f"\n🧠 Tuần này Souler nhớ thêm {len(new_mem)} điều về bạn (/nho để xem).")
        return "\n".join(lines)

    # ------------------------------------------------------------------ gửi
    async def comment(self, stats: str) -> tuple[str, str]:
        """(nhận xét, nhãn model). Lỗi thì nhận xét rỗng."""
        from .claude_runner import COMPLETED
        mems = "\n".join(self.app.memory.memory_lines()) or "(chưa có)"
        run = await self.app.runner(
            self.cfg, COMMENT_PROMPT.format(stats=stats, memories=mems), cwd=self.cfg.allowed_root,
            session_id=str(uuid.uuid4()), system_prompt="", time_limit_s=180,
            model=self.cfg.chat_model or None, persist_session=False,
            extra_env={"SOULER_TASK_ID": "weekly", "SOULER_MODE": "chat"})
        self.app.remember_rate(run)
        if run.status != COMPLETED or run.is_error or not run.result_text.strip():
            log.warning("Nhận xét tuần lỗi: %s", (run.error or run.result_text)[-200:])
            return "", ""
        return run.result_text.strip(), model_label(run.model, self.cfg.chat_model)

    async def send(self) -> None:
        stats = self.stats(self.now())
        text, by = await self.comment(stats)
        body = stats + (f"\n\n💬 {text}" if text else "\n\n(Chưa viết được nhận xét lần này.)")
        await self.app.notify(body, by=by or None)

    def due(self, now: datetime) -> bool:
        """Tới giờ gửi báo cáo tuần chưa (Chủ Nhật sau giờ hẹn, ngoài giờ yên tĩnh, chưa gửi tuần này)."""
        if now.weekday() != self.cfg.weekly_report_weekday:
            return False
        if now.time() < parse_hhmm(self.cfg.weekly_report_time):
            return False
        q = self.app.deadlines.quiet
        if q and q.contains(now):
            return False
        year, week, _ = now.isocalendar()
        return self.store.kv_get("weekly_sent") != f"{year}-W{week:02d}"

    async def tick(self) -> None:
        now = self.now()
        if not self.due(now):
            return
        year, week, _ = now.isocalendar()
        self.store.kv_set("weekly_sent", f"{year}-W{week:02d}")
        self.store.kv_set("weekly_sent_at", str(time.time()))
        await self.send()
