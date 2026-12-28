"""Bộ điều phối Souler: Telegram ⇄ hàng đợi task ⇄ Claude Code ⇄ báo cáo."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Awaitable, Callable

from . import agent, approvals, channel, gitops
from .claude_runner import CANCELLED, COMPLETED, TIMEOUT, RunResult, run_claude, write_claude_settings
from .config import Config, is_within
from .deadlines import DeadlineService, parse_tag
from .files import RECEIVE_KINDS, FileService
from .timeplan import WEEKDAYS, fmt_dt, fmt_offset, fmt_until, parse_offset
from .mailer import send_mail
from .memory import LONG_DAYS, LONG_TURNS, MemoryService
from .memory import extract as extract_memories
from .suggest import SuggestService
from .weekly import WeeklyReport
from .power import KEEPER, AwakeKeeper, PowerStatus, keep_awake, logon_time, power_status
from .presence import AWAY, CANCELLED, LOGOFF, SHUTDOWN, SLEEP, SessionWatcher
from .report import (CHAT_SYSTEM_PROMPT, SOULER_LABEL, TASK_SYSTEM_PROMPT, build_report, fmt_duration,
                     fmt_rate_limit, model_label)
from .store import (CANCELLED as T_CANCELLED, DL_ACTIVE, DONE, FAILED, FINISHED, QUEUED, RUNNING, STATUS_VI,
                    WAIT_CONTINUE, Store, Task)
from .telegram import TelegramError, buttons, send_now
from .roadmap import RoadmapService
from .timetable import TIMEPLAN_RULES, TimetableService

log = logging.getLogger("souler")

HELP = """\
Souler đây. Các lệnh:

/task <dự án> <việc cần làm>
   Giao task code. <dự án> là tên thư mục trong {root}.
   Ví dụ: /task my-app Thêm nút đăng xuất vào trang cài đặt, chạy npm test phải pass
/projects  Danh sách dự án
/status    Đang làm gì, hàng chờ, hạn mức
/usage     Hạn mức gói Claude mới nhất (% đã dùng khung 5 giờ, 7 ngày)
/cancel    Huỷ task đang chạy (phần đã làm vẫn được commit)
/continue <số task> [chỉ dẫn thêm]   Chạy tiếp thêm một lượt {limit:g} phút
/end <số task>   Kết thúc task đang chờ tiếp tục

GỬI / NHẬN FILE:
Gửi file kèm chú thích "/task <dự án> <việc>": file thành tư liệu của task (vào thư mục tu-lieu/ trên nhánh task).
Gửi file không chú thích: Souler hỏi Thời khoá biểu / Lộ trình học / Tư liệu cho dự án / Bỏ.
Nhận: {kinds}, mỗi file ≤ 20 MB.
Báo cáo task có nút 📎 để gửi file PDF / Word / Excel / PowerPoint mới làm ra về đây.
/file <số task>   Xem và lấy lại các file đó

Nhắn tin thường (không có dấu /) = hỏi đáp với Souler.

DEADLINE: cứ nhắn tự nhiên, ví dụ "Thứ 6 tuần sau 17h nộp báo cáo X".
Souler hỏi lại (Lưu / Sửa / Bỏ) rồi ghi vào lịch Google "Souler" và nhắc trước {offsets}.
/deadline <nội dung>   Bắt buộc hiểu là deadline
/deadlines   Danh sách deadline
/done <số>   Đánh dấu xong · /sua <số> [nội dung]   Sửa · /xoa <số>   Xoá
Bản tin 24 giờ tới gửi lúc {brief} mỗi sáng.

THỜI GIAN BIỂU:
Gửi file PDF thời khoá biểu vào đây, bấm "Thời khoá biểu": Souler đọc rồi hỏi Lưu / Sửa / Bỏ.
Bận thêm: nhắn tự nhiên ("thứ 7 này 14h-17h mình bận") hoặc /ban <nội dung>
Việc từ từ: "khi nào rảnh thì dọn phòng" hoặc /viec <nội dung>
/lich   Lịch hôm nay · /lich mai   Lịch ngày mai · /lich lai [mai]   Xếp lại
/lichhoc   Thời khoá biểu và giờ bận · /viec   Danh sách việc từ từ
/done v<số> · /sua v<số> · /xoa v<số>: việc từ từ · /xoa b<số>: giờ bận
Mỗi tối {plan_time} Souler gửi lịch ngày mai để duyệt, nhắc trước {remind:g} phút mỗi khung.

LỘ TRÌNH HỌC:
Gửi file lộ trình (PDF / Word), bấm "Lộ trình học" (hoặc chú thích "xếp giờ học cho tôi"): Souler đọc, hỏi Lưu / Sửa /
Bỏ, rồi xếp từng buổi vào giờ trống (trước deadline). Bỏ lỡ một buổi thì cả lộ trình lùi một buổi.
/lotrinh   Tiến độ · /lotrinh mau   File mẫu để viết lộ trình (Souler đọc chính xác, không phải đoán)
/lotrinh sua <nội dung> · /lotrinh gio <HH:MM-HH:MM> · /lotrinh dung · /lotrinh tiep · /lotrinh xoa

TRÍ NHỚ & BÁO CÁO:
/moi   Mở cuộc trò chuyện mới (dùng chung với app trên máy; cuộc cũ được tóm tắt, xem lại trên app)
Souler tự nhớ điều quan trọng về bạn khi hỏi đáp (💾 Đã nhớ, có nút Quên đi).
/nho   Xem trí nhớ · /nho <nội dung>   Thêm · /nho code <nội dung>   Thêm mục về code (dùng cả trong /task)
/nho xoa <số>   Xoá · /tuan   Báo cáo tuần (tự gửi tối Chủ Nhật {weekly})
Souler gợi ý chủ động tối đa 2 lần/ngày (rảnh nhiều giờ, deadline chậm tiến độ, tuần tới quá tải).

Mỗi lượt chạy task tối đa {limit:g} phút; xong hay chưa xong Souler đều báo trạng thái
và lượt dùng. Việc rủi ro sẽ được hỏi trước, chờ tối đa {wait:g} phút.
"""

COMMANDS = [
    ("task", "Giao task code: /task <dự án> <việc>"),
    ("projects", "Danh sách dự án"),
    ("status", "Đang làm gì, hàng chờ, hạn mức"),
    ("usage", "Hạn mức gói Claude (% đã dùng)"),
    ("cancel", "Huỷ task đang chạy"),
    ("continue", "Chạy tiếp task: /continue <số> [chỉ dẫn]"),
    ("end", "Kết thúc task: /end <số>"),
    ("file", "Lấy file kết quả của task: /file <số>"),
    ("deadline", "Thêm deadline: /deadline <nội dung>"),
    ("deadlines", "Danh sách deadline"),
    ("done", "Đánh dấu deadline xong: /done <số>"),
    ("sua", "Sửa deadline: /sua <số> [nội dung]"),
    ("xoa", "Xoá deadline: /xoa <số>"),
    ("lich", "Lịch hôm nay (/lich mai: ngày mai)"),
    ("lichhoc", "Thời khoá biểu và giờ bận"),
    ("ban", "Thêm giờ bận: /ban <nội dung>"),
    ("viec", "Việc từ từ: /viec <nội dung>"),
    ("lotrinh", "Lộ trình học: tiến độ (/lotrinh mau: file mẫu)"),
    ("moi", "Mở cuộc trò chuyện mới"),
    ("nho", "Trí nhớ của Souler: /nho [nội dung]"),
    ("tuan", "Báo cáo tuần"),
    ("help", "Hướng dẫn"),
]


NEW_CONV_FROM_APP = ("🆕 Cuộc trò chuyện mới (bắt đầu trên máy). Tin bạn nhắn ở đây từ giờ thuộc cuộc mới; "
                     "cuộc trước đã được tóm tắt.")


@dataclass
class Job:
    task_id: int
    resume: bool
    extra: str = ""


Runner = Callable[..., Awaitable[RunResult]]
Mailer = Callable[[Config, str, str], None]


class Souler:
    def __init__(self, cfg: Config, tg, store: Store, *, runner: Runner = run_claude,
                 mailer: Mailer = send_mail, clock=None, calendar=None,
                 power_probe: Callable[[], PowerStatus] = power_status,
                 logon_probe: Callable[[], object] = logon_time,
                 keeper: AwakeKeeper = KEEPER, sender_now: Callable[[str], bool] | None = None):
        self.cfg = cfg
        self.tg = tg
        self.store = store
        self.runner = runner
        self.mailer = mailer
        self.queue: asyncio.Queue[Job] = asyncio.Queue()
        self.current: Task | None = None
        self.current_started = 0.0
        self.cancel_event: asyncio.Event | None = None
        self.approval_msgs: dict[str, tuple[int, str]] = {}  # rid -> (message_id, mô tả)
        self.approval_where: dict[str, tuple[Path, Path]] = {}  # rid -> (req_dir, ans_dir)
        self.answered: set[str] = set()
        self.as_agent = agent.enabled(cfg)  # /task chạy dưới tài khoản Windows riêng
        self.confirms: dict[str, dict] = {}  # token -> việc chờ xác nhận
        self.chat_lock = asyncio.Lock()
        self.last_rate_limit: dict | None = None
        self.last_rate_at: float | None = None
        try:  # số liệu hạn mức gần nhất, giữ qua các lần khởi động lại
            saved = json.loads(store.kv_get("rate_limit", "") or "null")
            if saved:
                self.last_rate_limit, self.last_rate_at = saved["info"], saved["at"]
        except (ValueError, KeyError, TypeError):
            pass
        self._bg: set[asyncio.Task] = set()
        self.deadlines = DeadlineService(self, clock=clock, calendar=calendar)
        self.timetable = TimetableService(self)
        self.roadmap = RoadmapService(self)
        self.files = FileService(self)
        self.memory = MemoryService(self)
        self.weekly = WeeklyReport(self)
        self.suggest = SuggestService(self)
        self.power_probe = power_probe
        self.logon_probe = logon_probe
        self.keeper = keeper
        self.sender_now = sender_now or self._send_now
        self.last_ac: bool | None = None
        self._ready_task: asyncio.Task | None = None
        self._summary_task: asyncio.Task | None = None
        self.watcher: SessionWatcher | None = None
        self.api = None  # LocalApi (cổng nội bộ cho app trên máy), tạo khi chạy
        self.rate_refreshing = False  # đang lấy hạn mức mới cho app

    # ------------------------------------------------------------------ vòng chạy chính
    async def run(self) -> None:
        self.cfg.ensure_dirs()
        write_claude_settings(self.cfg)
        if self.as_agent:
            await self.prepare_agent()
        self._recover()
        try:
            await self.tg.set_commands(COMMANDS)
        except TelegramError as e:
            log.warning("setMyCommands: %s", e)
        self.power_check(announce=False)  # giữ máy thức ngay nếu đang cắm sạc
        self.start_ready("start")
        self.start_watcher()
        await asyncio.gather(self.poll_loop(), self.worker_loop(), self.approvals_loop(), self.deadline_loop(),
                             self.power_loop(), self.api_loop())

    async def api_loop(self) -> None:
        """Cổng nội bộ cho app trên máy. Lỗi (ví dụ cổng bị chiếm) chỉ ghi nhật ký, Souler vẫn chạy qua Telegram."""
        if not self.cfg.app_api:
            return
        from .localapi import LocalApi

        self.api = LocalApi(self)
        try:
            await self.api.serve()
        except OSError as e:
            log.error("Không mở được cổng nội bộ cho app: %s", e)

    # ------------------------------------------------------------------ sẵn sàng / nguồn điện / tắt máy
    def start_ready(self, reason: str) -> None:
        """Báo 'sẵn sàng nhận task' (gửi lại tới khi được, vì lúc mới bật máy có thể chưa có mạng)."""
        if self._ready_task and not self._ready_task.done():
            self._ready_task.cancel()
        self._ready_task = self._spawn(self.announce_ready(reason))

    async def announce_ready(self, reason: str, retry_delay: float = 5.0) -> None:
        if not self.cfg.owner_chat_id:
            return
        delay = retry_delay
        while await self.notify(self.ready_text(reason)) is None:
            log.info("Chưa gửi được tin sẵn sàng, thử lại sau %ss", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    def ready_text(self, reason: str) -> str:
        now = self.deadlines.clock()
        lines = [f"✅ Souler đã sẵn sàng nhận task ({now:%H:%M} {WEEKDAYS[now.weekday()]} {now:%d/%m})"]
        if reason == "wake":
            lines.append("- Máy vừa thức dậy sau khi ngủ.")
        else:
            logon = self.logon_probe()
            if logon is not None:
                logon = logon.astimezone(now.tzinfo)
                if (now - logon).total_seconds() <= 10 * 60:
                    lines.append(f"- Máy vừa bật (đăng nhập Windows lúc {logon:%H:%M}).")
                else:
                    lines.append(f"- Souler vừa khởi động lại (máy đã bật từ {fmt_dt(logon)}).")
            else:
                lines.append("- Souler vừa khởi động.")
        lines.append("- " + self.power_line(self.power_probe()))
        lines += ["- " + x for x in self.pending_task_lines()]
        lines.append("- " + self.deadline_line(now))
        lines.append("Gửi /help để xem lệnh.")
        return "\n".join(lines)

    @staticmethod
    def power_line(st: PowerStatus) -> str:
        if not st.has_battery:
            return "Máy cắm điện trực tiếp (không có pin)." if st.ac is not False else "Không đọc được nguồn điện."
        if st.ac is False:
            return (f"Pin {st.battery}%, CHƯA cắm sạc: máy sẽ tự ngủ sau một lúc không dùng và Souler mất liên lạc. "
                    "Nhờ người nhà cắm sạc nhé.")
        return f"Pin {st.battery}%, đang cắm sạc: Souler giữ máy không tự ngủ."

    def pending_task_lines(self) -> list[str]:
        out = []
        cont = self.store.by_status(WAIT_CONTINUE)
        if cont:
            out.append("Task chờ bạn bảo tiếp tục: " + ", ".join(f"#{t.id} ({t.project})" for t in cont)
                       + ". Gửi /continue <số> hoặc /end <số>.")
        queued = self.store.by_status(QUEUED)
        if queued:
            out.append("Task trong hàng chờ, sẽ làm ngay: " + ", ".join(f"#{t.id}" for t in queued) + ".")
        return out or ["Không có task nào dở dang."]

    def deadline_line(self, now) -> str:
        soon = [d for d in self.store.deadlines(DL_ACTIVE) if now < d.due_dt <= now + timedelta(hours=24)]
        if not soon:
            return "Không có deadline nào trong 24 giờ tới."
        return "Deadline 24 giờ tới: " + "; ".join(f"{d.title} ({fmt_dt(d.due_dt)}, {fmt_until(now, d.due_dt)})"
                                                    for d in soon)

    async def power_loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                await self.power_check_and_notify()
            except Exception:  # noqa: BLE001
                log.exception("power_loop")

    def power_check(self, announce: bool = True) -> str | None:
        """Cắm sạc thì giữ máy thức. Trả về câu báo nếu vừa rút/cắm sạc (máy có pin)."""
        st = self.power_probe()
        on_ac = st.ac is not False
        self.keeper.set("ac", on_ac and self.cfg.keep_awake_on_ac)
        changed = self.last_ac is not None and on_ac != self.last_ac
        self.last_ac = on_ac
        if not (announce and changed and st.has_battery):
            return None
        if on_ac:
            return f"🔌 Máy đã được cắm sạc (pin {st.battery}%). Souler giữ máy không tự ngủ."
        return (f"⚠️ Máy vừa rút sạc (pin {st.battery}%). Chạy pin thì máy sẽ tự ngủ sau một lúc không dùng "
                "và Souler mất liên lạc, trừ lúc đang làm task.")

    async def power_check_and_notify(self) -> None:
        text = self.power_check()
        if text:
            await self.notify(text)

    def ending_text(self, kind: str) -> str:
        if kind == AWAY:
            return ("🌙 Máy vào Away Mode (thường do bấm Sleep): màn hình tắt nhưng máy VẪN CHẠY, "
                    "Souler vẫn nhận task bình thường.")
        if kind == CANCELLED:
            return "Máy không tắt nữa (lệnh tắt đã bị huỷ). Souler vẫn nhận task."
        head = {SHUTDOWN: "⚠️ Máy đang tắt (hoặc khởi động lại), Souler ngừng nhận task.",
                LOGOFF: "⚠️ Windows đang đăng xuất, Souler ngừng nhận task.",
                SLEEP: "😴 Máy sắp ngủ, Souler tạm ngừng nhận task tới khi máy thức dậy."}.get(
                    kind, "⚠️ Souler sắp ngừng nhận task.")
        if self.current:
            head += (f"\nTask #{self.current.id} đang chạy sẽ bị dừng giữa chừng"
                     + ("; khi máy thức dậy Souler làm tiếp." if kind == SLEEP
                        else "; lần sau bật máy, Souler báo để bạn /continue."))
        return head

    def _send_now(self, text: str) -> bool:
        if not self.cfg.owner_chat_id or not self.cfg.telegram_token:
            return False
        return send_now(self.cfg.telegram_token, self.cfg.owner_chat_id, f"{SOULER_LABEL}\n{text}")

    def on_session_ending(self, kind: str) -> None:
        """Chạy trên luồng của SessionWatcher, phải xong trong vài giây."""
        ok = self.sender_now(self.ending_text(kind))
        log.info("Báo %s qua Telegram: %s", kind, "đã gửi" if ok else "không gửi được")

    def start_watcher(self) -> None:
        if sys.platform != "win32" or self.watcher:
            return
        loop = asyncio.get_running_loop()
        self.watcher = SessionWatcher(
            on_ending=self.on_session_ending,
            on_resume=lambda: loop.call_soon_threadsafe(self.start_ready, "wake"))
        self.watcher.start()

    async def deadline_loop(self) -> None:
        while True:
            try:
                await self.deadlines.tick()
            except Exception:  # noqa: BLE001
                log.exception("deadline_loop")
            try:
                await self.timetable.tick()
            except Exception:  # noqa: BLE001
                log.exception("timetable tick")
            for name, svc, on in (("weekly", self.weekly, True), ("suggest", self.suggest, self.cfg.suggestions)):
                if not on:
                    continue
                try:
                    await svc.tick()
                except Exception:  # noqa: BLE001
                    log.exception("%s tick", name)
            if not self._summary_task or self._summary_task.done():
                # tóm tắt hỏi đáp gọi Claude (chậm vài giây): chạy nền, không chặn nhắc lịch
                self._summary_task = self._spawn(self._memory_tick())
            await asyncio.sleep(30)

    async def _memory_tick(self) -> None:
        try:
            await self.memory.tick()
        except Exception:  # noqa: BLE001
            log.exception("memory tick")

    async def prepare_agent(self) -> None:
        """Cập nhật thư mục .souler-agent (hook.json, bản claude.exe...) và cho git chạy dưới tài khoản task."""
        try:
            notes = await asyncio.to_thread(agent.prepare_files, self.cfg)
            for n in notes:
                log.info("Tài khoản task: %s", n)
        except Exception:  # noqa: BLE001 - task sẽ báo lỗi rõ khi chạy
            log.exception("Chuẩn bị thư mục tài khoản task lỗi")
        gitops.set_runner(agent.AgentLauncher(self.cfg).git_runner())

    def approval_channels(self) -> list[tuple[Path, Path]]:
        """(thư mục yêu cầu, thư mục câu trả lời) mà hook có thể dùng."""
        ch = [(self.cfg.approvals_dir, self.cfg.approvals_dir)]
        if self.as_agent:
            lay = agent.Layout.of(self.cfg)
            ch.append((lay.req_dir, lay.ans_dir))
        return ch

    def _recover(self) -> None:
        for req_dir, ans_dir in self.approval_channels():
            for d in {req_dir, ans_dir}:
                for f in d.glob("*.json"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
        for t in self.store.by_status(RUNNING):
            self.store.update(t, status=WAIT_CONTINUE,
                              last_report="Souler bị tắt giữa chừng khi đang chạy task này.")
        for t in self.store.by_status(QUEUED):
            self.queue.put_nowait(Job(t.id, resume=t.runs > 0))

    async def notify(self, text: str, markup: dict | None = None, *, by: str | None = None,
                     card: dict | None = None, to_telegram: bool = False) -> int | None:
        """Gửi tin cho chủ. Dòng đầu là nhãn: '🧠 <model>' nếu có dùng Claude, '⚙️ Souler' nếu không.

        Yêu cầu đến từ app trên máy: tin được gom lại trả về app (kèm `card`: dữ liệu có cấu trúc để app vẽ đẹp),
        không gửi Telegram, trừ khi `to_telegram=True` (ví dụ báo "cuộc trò chuyện mới" cho Telegram biết).
        """
        sink = channel.current()
        if sink is not None and not to_telegram:
            return sink.add(text, by or SOULER_LABEL, markup, card)
        if not self.cfg.owner_chat_id:
            log.warning("Chưa có owner_chat_id, không gửi được: %s", text[:80])
            return None
        text = f"{by or SOULER_LABEL}\n{text}"
        try:
            return await self.tg.send(self.cfg.owner_chat_id, text, markup)
        except TelegramError as e:
            log.error("Gửi Telegram lỗi: %s", e)
            return None

    async def poll_loop(self) -> None:
        offset = int(self.store.kv_get("tg_offset", "0") or 0) or None
        backoff = 2
        while True:
            try:
                updates = await self.tg.get_updates(offset)
                backoff = 2
            except TelegramError as e:
                log.warning("getUpdates: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                self.store.kv_set("tg_offset", str(offset))
                try:
                    await self.handle_update(u)
                except Exception:  # noqa: BLE001 - một tin lỗi không được làm sập Souler
                    log.exception("Lỗi khi xử lý tin nhắn")
                    await self.notify("Souler gặp lỗi khi xử lý tin vừa rồi (đã ghi vào nhật ký).")

    # ------------------------------------------------------------------ nhận tin
    def _is_owner(self, chat_id: int | None, user_id: int | None) -> bool:
        owner = self.cfg.owner_chat_id
        return bool(owner) and (chat_id == owner or user_id == owner)

    async def handle_update(self, u: dict) -> None:
        if "callback_query" in u:
            cq = u["callback_query"]
            chat_id = (cq.get("message") or {}).get("chat", {}).get("id")
            if not self._is_owner(chat_id, (cq.get("from") or {}).get("id")):
                log.warning("Bỏ qua nút bấm từ người lạ: %s", (cq.get("from") or {}).get("id"))
                return
            await self.handle_callback(cq)
            return
        msg = u.get("message")
        if not msg:
            return
        chat = msg.get("chat") or {}
        if not self._is_owner(chat.get("id"), (msg.get("from") or {}).get("id")) or chat.get("type") != "private":
            log.warning("Bỏ qua tin từ người lạ: chat %s", chat.get("id"))
            return
        if self.files.receive(msg):  # file / ảnh: thời khoá biểu hoặc tư liệu cho task
            return
        text = (msg.get("text") or "").strip()
        if not text:
            if msg.get("voice") or msg.get("audio"):
                await self.notify("Souler chưa nghe được tin nhắn thoại (sẽ có ở bản sau). Bạn gõ chữ giúp mình nhé.")
            else:
                await self.notify(f"Souler đọc được tin nhắn chữ và nhận file {RECEIVE_KINDS}.")
            return
        await self.route(text)

    async def route(self, text: str) -> None:
        if not text.startswith("/"):
            project = self.files.take_awaiting() if self.files.awaiting else None
            if project:  # vừa gửi tư liệu cho dự án này: tin chữ này là việc cần làm
                await self.new_task(project, text)
                return
            if self.timetable.plan_editing:
                coro = self.timetable.plan_edit_text(text)
            elif self.timetable.editing:
                coro = self.timetable.edit_text(text)
            elif self.deadlines.editing:
                coro = self.deadlines.edit_text(text)
            elif self.roadmap.editing:
                coro = self.roadmap.edit_text(text)
            elif self.roadmap.editing_saved:
                coro = self.roadmap.edit_saved(text)
            elif self.roadmap.awaiting_window and await self.roadmap.window_text(text):
                return
            else:
                coro = self.chat(text)
            self._spawn(coro)
            return
        cmd, _, rest = text.partition(" ")
        cmd = cmd.split("@", 1)[0].lower()
        rest = rest.strip()
        if cmd in ("/start", "/help"):
            offsets = ", ".join(fmt_offset(parse_offset(o)) for o in self.cfg.reminder_offsets)
            await self.notify(HELP.format(root=self.cfg.allowed_root, kinds=RECEIVE_KINDS, limit=self.cfg.task_limit_minutes,
                                          wait=self.cfg.approval_wait_minutes, offsets=offsets,
                                          brief=self.cfg.brief_time, plan_time=self.cfg.plan_time,
                                          remind=self.cfg.block_remind_minutes,
                                          weekly=self.cfg.weekly_report_time))
        elif cmd == "/deadline":
            self._spawn(self.deadlines.command(rest))
        elif cmd == "/deadlines":
            await self.notify(self.deadlines.list_text())
        elif cmd in ("/done", "/xoa", "/sua") and re.fullmatch(r"[vbVB]\d+", rest.partition(" ")[0]):
            await self.item_command(cmd, rest)
        elif cmd == "/lich":
            args = rest.lower().split()
            day = self.timetable.now().date() + timedelta(days=1 if "mai" in args else 0)
            if "lai" in args or "lại" in args:
                await self.timetable.replan(day)
            else:
                await self.timetable.show_or_plan(day)
        elif cmd == "/lichhoc":
            await self.notify(self.timetable.classes_text())
        elif cmd == "/nho":
            await self.memory.command(rest)
        elif cmd in ("/moi", "/new"):
            await self.start_new_conversation()
        elif cmd == "/tuan":
            self._spawn(self.weekly.send())
        elif cmd == "/ban":
            self._spawn(self.timetable.command_busy(rest))
        elif cmd == "/viec":
            self._spawn(self.timetable.command_todo(rest))
        elif cmd in ("/lotrinh", "/lộtrình"):
            self._spawn(self.roadmap.command(rest))
        elif cmd in ("/done", "/xoa", "/sua"):
            num, _, more = rest.partition(" ")
            if not num.isdigit():
                await self.notify(f"Cú pháp: {cmd} <số deadline>. Gửi /deadlines để xem số.")
            elif cmd == "/done":
                await self.deadlines.mark_done(int(num))
            elif cmd == "/xoa":
                await self.deadlines.delete(int(num))
            else:
                self._spawn(self.deadlines.start_change(int(num), more.strip()))
        elif cmd == "/projects":
            await self.notify(self.projects_text())
        elif cmd == "/task":
            project, _, prompt = rest.partition(" ")
            await self.new_task(project.strip(), prompt.strip())
        elif cmd == "/status":
            await self.notify(self.status_text())
        elif cmd == "/usage":
            self._spawn(self.usage())
        elif cmd == "/cancel":
            await self.cancel_current()
        elif cmd == "/continue":
            num, _, extra = rest.partition(" ")
            await self.continue_task(num, extra.strip())
        elif cmd == "/end":
            await self.end_task(rest)
        elif cmd == "/file":
            await self.files.list_command(rest)
        else:
            await self.notify("Lệnh không rõ. Gửi /help để xem các lệnh.")

    async def item_command(self, cmd: str, rest: str) -> None:
        """/done v2, /sua v2 ..., /xoa v2 (việc từ từ) và /xoa b3 (giờ bận)."""
        ref, _, more = rest.partition(" ")
        kind, n = ref[0].lower(), int(ref[1:])
        if kind == "v":
            if cmd == "/done":
                await self.timetable.todo_done(n)
            elif cmd == "/xoa":
                await self.timetable.todo_delete(n)
            else:
                self._spawn(self.timetable.todo_change(n, more.strip()))
        elif cmd == "/xoa":
            await self.timetable.busy_delete(n)
        else:
            await self.notify("Giờ bận chỉ xoá được (/xoa b<số>); cần đổi thì xoá rồi nhắn giờ bận mới.")

    def remember_rate(self, run: RunResult) -> None:
        if run.rate_limit:
            self.last_rate_limit, self.last_rate_at = run.rate_limit, time.time()
            self.store.kv_set("rate_limit", json.dumps({"info": run.rate_limit, "at": self.last_rate_at}))

    async def refresh_rate(self) -> RunResult:
        """Lấy số liệu hạn mức mới nhất bằng một câu siêu nhỏ (model Haiku, không lưu phiên).

        Souler chỉ biết hạn mức khi chính nó gọi Claude Code, nên số liệu cũ dần khi chủ dùng Claude ở nơi khác.
        """
        run = await self.runner(
            self.cfg, "Reply with exactly: ok", cwd=self.cfg.allowed_root, session_id=str(uuid.uuid4()),
            system_prompt="", time_limit_s=90, model="haiku", persist_session=False,
            extra_env={"SOULER_TASK_ID": "usage", "SOULER_MODE": "chat"})
        self.remember_rate(run)
        return run

    async def usage(self) -> None:
        run = await self.refresh_rate()
        by = model_label(run.model, "haiku")
        if run.rate_limit:
            await self.notify(fmt_rate_limit(run.rate_limit, self.last_rate_at), by=by)
        else:
            await self.notify("Chưa lấy được số liệu hạn mức: " + (run.error or "Claude Code không gửi kèm.")[:300],
                              by=by)

    def _spawn(self, coro) -> asyncio.Task:
        """Chạy việc tốn thời gian (gọi Claude) ở nền để không chặn việc đọc tin nhắn."""
        t = asyncio.create_task(coro)
        self._bg.add(t)  # giữ tham chiếu để task không bị dọn giữa chừng
        t.add_done_callback(self._bg.discard)
        sink = channel.current()
        if sink is not None:  # yêu cầu từ app: app chờ việc này xong rồi mới trả lời
            sink.tasks.append(t)
        return t

    # ------------------------------------------------------------------ dự án & task
    def list_projects(self) -> list[str]:
        root = self.cfg.allowed_root
        if not root.is_dir():
            return []
        blocked = {b.lower() for b in self.cfg.blocked_projects}
        return sorted(p.name for p in root.iterdir()
                      if p.is_dir() and not p.name.startswith(".") and p.name.lower() not in blocked)

    def projects_text(self) -> str:
        names = self.list_projects()
        if not names:
            return f"Không có dự án nào trong {self.cfg.allowed_root}."
        lines = []
        for n in names:
            p = self.cfg.allowed_root / n
            mark = "git" if (p / ".git").exists() else "chưa có git"
            lines.append(f"- {n} ({mark})")
        return "Dự án trong " + str(self.cfg.allowed_root) + ":\n" + "\n".join(lines)

    def resolve_project(self, name: str) -> tuple[Path | None, str]:
        if not name:
            return None, "Thiếu tên dự án. Cú pháp: /task <dự án> <việc cần làm>"
        if any(c in name for c in "\\/:") or name in (".", ".."):
            return None, "Tên dự án chỉ là tên thư mục, không chứa đường dẫn."
        names = {n.lower(): n for n in self.list_projects()}
        real = names.get(name.lower())
        if not real:
            return None, f"Không thấy dự án \"{name}\".\n" + self.projects_text()
        path = (self.cfg.allowed_root / real).resolve()
        if not is_within(path, self.cfg.allowed_root) or is_within(path, self.cfg.data_dir):
            return None, "Dự án này nằm ngoài vùng được phép."
        return path, real

    async def new_task(self, project: str, prompt: str) -> None:
        path, name_or_err = self.resolve_project(project)
        if path is None:
            await self.notify(name_or_err)
            return
        if not prompt:
            await self.notify("Thiếu nội dung task. Ví dụ: /task my-app Sửa lỗi nút đăng nhập")
            return
        name = name_or_err
        if not await asyncio.to_thread(gitops.is_repo, path):
            token = self._confirm({"kind": "init", "project": name, "prompt": prompt})
            await self.notify(
                f"Dự án {name} chưa dùng git. Souler cần git để làm trên nhánh riêng và commit phần việc.\n"
                "Tạo git cho dự án này (commit toàn bộ file hiện có làm mốc ban đầu)?",
                buttons([("Tạo git rồi làm", f"cf:{token}:y"), ("Huỷ", f"cf:{token}:n")]))
            return
        if await asyncio.to_thread(gitops.is_dirty, path):
            token = self._confirm({"kind": "dirty", "project": name, "prompt": prompt})
            await self.notify(
                f"Dự án {name} đang có thay đổi chưa commit (có thể bạn đang sửa dở).\n"
                "Nếu tiếp tục, các thay đổi đó sẽ được mang sang nhánh của task và commit cùng.",
                buttons([("Vẫn làm", f"cf:{token}:y"), ("Huỷ", f"cf:{token}:n")]))
            return
        await self.enqueue_new(name, prompt)

    def _confirm(self, data: dict) -> str:
        token = secrets.token_hex(4)
        data["at"] = time.time()
        self.confirms[token] = data
        return token

    async def enqueue_new(self, project: str, prompt: str) -> Task:
        task = self.store.create(project, prompt, str(uuid.uuid4()))
        self.store.update(task, branch=f"souler/task-{task.id}")
        ahead = self.queue.qsize() + (1 if self.current else 0)
        note = f" Đang có {ahead} task trước, sẽ làm khi tới lượt." if ahead else ""
        mats = self.store.attach_pending(project, task.id)
        if mats:
            note += f"\nKèm {len(mats)} tư liệu: " + ", ".join(m["name"] for m in mats) + "."
        await self.notify(f"Đã nhận task #{task.id} cho dự án {project}.{note}")
        await self.queue.put(Job(task.id, resume=False))
        return task

    async def continue_task(self, num: str, extra: str = "") -> None:
        task = self.store.get(int(num)) if num.isdigit() else None
        if not task:
            await self.notify("Không thấy task đó. Cú pháp: /continue <số task> [chỉ dẫn thêm]")
            return
        if task.status not in (WAIT_CONTINUE, FINISHED, DONE, FAILED):
            await self.notify(f"Task #{task.id} đang {STATUS_VI.get(task.status, task.status)}, không cần tiếp tục.")
            return
        self.store.update(task, status=QUEUED)
        await self.notify(f"Sẽ chạy tiếp task #{task.id} thêm một lượt {self.cfg.task_limit_minutes:g} phút.")
        await self.queue.put(Job(task.id, resume=True, extra=extra))

    async def end_task(self, num: str) -> None:
        task = self.store.get(int(num)) if num.strip().isdigit() else None
        if not task:
            await self.notify("Không thấy task đó. Cú pháp: /end <số task>")
            return
        if task.status == WAIT_CONTINUE:
            self.store.update(task, status=FINISHED)
        await self.notify(f"Đã kết thúc task #{task.id}. Phần việc nằm ở nhánh {task.branch}.")

    async def cancel_current(self) -> None:
        if not self.current or not self.cancel_event:
            await self.notify("Không có task nào đang chạy.")
            return
        self.cancel_event.set()
        await self.notify(f"Đang huỷ task #{self.current.id}… phần đã làm sẽ được commit và báo cáo.")

    # ------------------------------------------------------------------ nút bấm
    async def handle_callback(self, cq: dict) -> None:
        data = str(cq.get("data") or "")
        msg = cq.get("message") or {}
        chat_id, msg_id = (msg.get("chat") or {}).get("id"), msg.get("message_id")
        if data.startswith("ap:"):  # xin phép: câu trả lời hiện ngay trên nút
            verdict = await self.dispatch_callback(data, chat_id, msg_id, msg.get("text") or "")
            await self.tg.answer_callback(cq["id"], verdict)
            return
        await self.tg.answer_callback(cq["id"])
        await self.dispatch_callback(data, chat_id, msg_id, msg.get("text") or "")

    async def dispatch_callback(self, data: str, chat_id: int | None = None, msg_id: int | None = None,
                                msg_text: str = "") -> str:
        """Xử lý một nút bấm (từ Telegram, hoặc từ app với chat_id/msg_id rỗng). Trả về lời xác nhận ngắn."""
        kind, _, rest = data.partition(":")
        if kind == "ap":
            rid, _, yn = rest.partition(":")
            req_dir, ans_dir = self.approval_where.get(rid, (self.cfg.approvals_dir, self.cfg.approvals_dir))
            ok = approvals.answer(req_dir, rid, yn == "y", ans_dir=ans_dir)
            self.answered.add(rid)
            desc = self.approval_msgs.get(rid, (0, ""))[1]
            if ok:
                verdict = "ĐÃ ĐỒNG Ý" if yn == "y" else "ĐÃ TỪ CHỐI"
            else:
                verdict = "Yêu cầu đã hết hạn (đã tự từ chối)"
            if chat_id and msg_id:
                await self.tg.edit(chat_id, msg_id, f"{SOULER_LABEL}\n{desc}\n\n→ {verdict}")
            return verdict
        if kind == "cf":
            token, _, yn = rest.partition(":")
            item = self.confirms.pop(token, None)
            if not item:
                await self.notify("Yêu cầu này không còn hiệu lực.")
                return ""
            if chat_id and msg_id:
                await self.tg.edit(chat_id, msg_id, msg_text + ("\n\n→ Đồng ý" if yn == "y" else "\n\n→ Huỷ"))
            if yn != "y":
                await self.notify("Đã huỷ, chưa tạo task.")
                return ""
            path, name = self.resolve_project(item["project"])
            if path is None:
                await self.notify(name)
                return ""
            if item["kind"] == "init":
                try:
                    await asyncio.to_thread(gitops.init_repo, path)
                except gitops.GitError as e:
                    await self.notify(f"Không tạo được git: {e}")
                    return ""
            await self.enqueue_new(name, item["prompt"])
        elif kind == "dl":
            action, _, arg = rest.partition(":")
            await self.deadlines.on_callback(action, arg, chat_id, msg_id, msg_text)
        elif kind in ("tp", "pl", "bk"):
            action, _, arg = rest.partition(":")
            await self.timetable.on_callback(kind, action, arg, chat_id, msg_id, msg_text)
        elif kind == "rm":
            action, _, arg = rest.partition(":")
            await self.roadmap.on_callback(action, arg, chat_id, msg_id, msg_text)
        elif kind == "mem":
            action, _, arg = rest.partition(":")
            await self.memory.on_callback(action, arg, chat_id, msg_id, msg_text)
        elif kind == "cv" and rest == "new":
            await self.start_new_conversation()
        elif kind == "fm":
            action, _, arg = rest.partition(":")
            await self.files.on_callback(action, arg, chat_id, msg_id, msg_text)
        elif kind == "fs":
            tid, _, key = rest.partition(":")
            self._spawn(self.files.send(tid, key))
        elif kind == "ct":
            await self.continue_task(rest)
        elif kind == "end":
            await self.end_task(rest)
        return ""

    # ------------------------------------------------------------------ xin phép
    async def approvals_loop(self) -> None:
        while True:
            try:
                await self.check_approvals()
            except Exception:  # noqa: BLE001
                log.exception("approvals_loop")
            await asyncio.sleep(1)

    async def check_approvals(self) -> None:
        pending = {}
        for req_dir, ans_dir in self.approval_channels():
            for r in approvals.pending_requests(req_dir):
                pending[r.id] = r
                self.approval_where[r.id] = (req_dir, ans_dir)
            if ans_dir != req_dir:
                approvals.cleanup_answers(req_dir, ans_dir)
        for rid in list(self.approval_where):
            if rid not in pending and rid not in self.approval_msgs:
                self.approval_where.pop(rid, None)
        for rid, req in pending.items():
            if rid in self.approval_msgs:
                continue
            wait_min = max(1, round((req.expires - time.time()) / 60))
            desc = (f"Task #{req.task_id} xin phép làm việc rủi ro:\n{req.summary}\n\n"
                    f"Lý do hỏi: {req.reason}\nChờ tối đa {wait_min} phút, quá giờ sẽ tự từ chối.")
            mid = await self.notify(desc, buttons([("Đồng ý", f"ap:{rid}:y"), ("Từ chối", f"ap:{rid}:n")]))
            self.approval_msgs[rid] = (mid or 0, desc)
        for rid in list(self.approval_msgs):
            if rid not in pending:
                mid, desc = self.approval_msgs.pop(rid)
                if rid not in self.answered and mid and self.cfg.owner_chat_id:
                    await self.tg.edit(self.cfg.owner_chat_id, mid, f"{SOULER_LABEL}\n{desc}\n\n→ Hết giờ, đã tự từ chối.")
                self.answered.discard(rid)
                self.approval_where.pop(rid, None)

    # ------------------------------------------------------------------ chạy task
    async def worker_loop(self) -> None:
        while True:
            job = await self.queue.get()
            try:
                await self.execute(job)
            except Exception as e:  # noqa: BLE001
                log.exception("Task %s lỗi", job.task_id)
                task = self.store.get(job.task_id)
                if task:
                    self.store.update(task, status=FAILED)
                await self.notify(f"Task #{job.task_id} gặp lỗi của Souler: {type(e).__name__}: {e}")
            finally:
                self.current = None
                self.cancel_event = None

    async def execute(self, job: Job) -> None:
        task = self.store.get(job.task_id)
        if not task or task.status in (T_CANCELLED, FINISHED):
            return
        path, name = self.resolve_project(task.project)
        if path is None:
            self.store.update(task, status=FAILED)
            await self.notify(f"Task #{task.id}: {name}")
            return
        repo = await asyncio.to_thread(gitops.repo_root, path)

        # Chuẩn bị nhánh
        git_note = ""
        if not job.resume or not task.base_sha:
            base_branch = await asyncio.to_thread(gitops.current_branch, repo)
            base_sha = await asyncio.to_thread(gitops.head_sha, repo)
            await asyncio.to_thread(gitops.checkout_new_branch, repo, task.branch)
            self.store.update(task, base_branch=base_branch, base_sha=base_sha)
        else:
            cur = await asyncio.to_thread(gitops.current_branch, repo)
            if cur != task.branch:
                if await asyncio.to_thread(gitops.is_dirty, repo):
                    self.store.update(task, status=WAIT_CONTINUE)
                    await self.notify(f"Task #{task.id}: dự án đang ở nhánh {cur} và có thay đổi chưa commit, "
                                      f"Souler không chuyển sang {task.branch} để tránh lẫn code. "
                                      "Bạn commit/cất thay đổi rồi /continue lại nhé.")
                    return
                await asyncio.to_thread(gitops.checkout_new_branch, repo, task.branch)
                git_note = f"Souler đã chuyển dự án từ nhánh {cur} sang {task.branch} để làm tiếp."

        mats, mat_err = await self.files.copy_materials(task, path)
        if mat_err:
            git_note = (git_note + f" Tư liệu: {mat_err}.").strip()

        run_no = task.runs + 1
        self.store.update(task, status=RUNNING, runs=run_no)
        self.current, self.current_started = task, time.time()
        self.cancel_event = asyncio.Event()
        limit_s = self.cfg.task_limit_minutes * 60
        await self.notify(f"Bắt đầu task #{task.id} (lượt {run_no}, tối đa {self.cfg.task_limit_minutes:g} phút) "
                          f"trên nhánh {task.branch}.")

        if job.resume:
            prompt = (f"Tiếp tục task này (lượt {run_no}). Bạn có thêm tối đa {self.cfg.task_limit_minutes:g} phút. "
                      "Xem lại danh sách việc và trạng thái code hiện tại rồi làm tiếp phần còn lại.")
            if job.extra:
                prompt += f"\n\nChỉ dẫn thêm của chủ: {job.extra}"
        else:
            prompt = task.prompt
        prompt += self.files.materials_note(mats)
        system = TASK_SYSTEM_PROMPT.format(data_dir=self.cfg.data_dir, root=self.cfg.allowed_root,
                                           branch=task.branch, limit=f"{self.cfg.task_limit_minutes:g}")
        system += self.memory.task_prompt()
        log_file = self.cfg.logs_dir / f"task-{task.id}-run-{run_no}.jsonl"
        agent_kw = {"as_agent": True} if self.as_agent else {}
        with keep_awake(self.keeper):
            run = await self.runner(
                self.cfg, prompt, cwd=path, session_id=task.session_id, resume=job.resume,
                system_prompt=system, time_limit_s=limit_s,
                extra_env={"SOULER_TASK_ID": str(task.id), "SOULER_MODE": "task"},
                log_file=log_file, cancel_event=self.cancel_event, **agent_kw)
        self.remember_rate(run)
        if job.resume and run.status != COMPLETED and "No conversation found" in run.error:
            run.error += "\n(Không tìm thấy phiên cũ để chạy tiếp; hãy giao lại task mới với mô tả phần còn thiếu.)"

        # Commit phần việc (kể cả khi dừng giữa chừng) để không mất gì
        label = {COMPLETED: "xong lượt", CANCELLED: "huỷ giữa chừng"}.get(run.status, "dừng giữa chừng")
        try:
            commit = await asyncio.to_thread(
                gitops.commit_all, repo, f"souler: task #{task.id} lượt {run_no} ({label})\n\n{task.prompt[:500]}")
        except gitops.GitError as e:
            commit, git_note = None, (git_note + f" Commit lỗi: {e}").strip()
        diff = await asyncio.to_thread(gitops.summarize, repo, task.base_sha)

        self.store.update(task, seconds=task.seconds + run.duration_s,
                          tokens=task.tokens + run.usage.total_tokens,
                          cost_usd=task.cost_usd + run.usage.cost_usd)
        rep = build_report(task, run, commit, diff, limit_min=self.cfg.task_limit_minutes, git_note=git_note)
        try:
            send_files = await self.files.sendable(task)
        except gitops.GitError as e:
            log.warning("Task #%s: không liệt kê được file để gửi: %s", task.id, e)
            send_files = []
        file_lines, file_rows = self.files.report_lines(task, send_files)
        if file_lines:
            rep.short += "\n\n" + "\n".join(file_lines)
            rep.full += ("\n\nFILE LẤY ĐƯỢC QUA TELEGRAM (bấm nút trong tin báo cáo hoặc gửi /file "
                         f"{task.id})\n" + "\n".join(file_lines[1:]))
        if run.status == CANCELLED:
            status = T_CANCELLED
        elif rep.finished:
            status = DONE
        else:
            status = WAIT_CONTINUE
        self.store.update(task, status=status, last_report=rep.full)

        rows = list(file_rows)
        if not rep.finished:
            rows.append([("Tiếp tục", f"ct:{task.id}"), ("Kết thúc", f"end:{task.id}")])
        markup = buttons(*rows) if rows else None
        await self.notify(rep.short, markup, by=model_label(run.model, self.cfg.model))
        await self.send_mail_report(f"[Souler] {rep.headline}", rep.full)

    async def send_mail_report(self, subject: str, body: str) -> None:
        if not self.cfg.mail_ready:
            await self.notify("(Chưa cấu hình Gmail nên chưa gửi mail báo cáo.)")
            return
        try:
            await asyncio.to_thread(self.mailer, self.cfg, subject, body)
        except Exception as e:  # noqa: BLE001
            log.exception("Gửi mail lỗi")
            await self.notify(f"Gửi mail báo cáo lỗi: {type(e).__name__}: {e}")

    # ------------------------------------------------------------------ trạng thái
    def status_text(self) -> str:
        lines = []
        if self.current:
            el = time.time() - self.current_started
            lines.append(f"Đang chạy task #{self.current.id} ({self.current.project}), "
                         f"lượt {self.current.runs}, đã {fmt_duration(el)} / {self.cfg.task_limit_minutes:g} phút.")
        else:
            lines.append("Không có task nào đang chạy.")
        waiting = self.store.by_status(QUEUED)
        if waiting:
            lines.append("Hàng chờ: " + ", ".join(f"#{t.id}" for t in waiting))
        cont = self.store.by_status(WAIT_CONTINUE)
        if cont:
            lines.append("Chờ bạn bảo tiếp tục: " + ", ".join(f"#{t.id} ({t.project})" for t in cont))
        recent = self.store.recent(5)
        if recent:
            lines.append("\nGần đây:")
            lines += [f"#{t.id} {t.project}: {STATUS_VI.get(t.status, t.status)} · {t.runs} lượt · "
                      f"{fmt_duration(t.seconds)}" for t in recent]
        lines.append("\n" + fmt_rate_limit(self.last_rate_limit, self.last_rate_at))
        lines.append("Gửi /usage để lấy số liệu hạn mức mới nhất.")
        return "\n".join(lines)

    # ------------------------------------------------------------------ hỏi đáp
    async def chat(self, text: str) -> None:
        async with self.chat_lock:
            # Một cuộc trò chuyện đang mở, dùng chung cho Telegram và app; chỉ mới khi chủ bấm / gõ /moi.
            conv = self.store.open_conversation() or self.store.create_conversation()
            resume = bool(conv["session_id"])
            sid = conv["session_id"] or str(uuid.uuid4())
            # Lời dặn có giờ hiện tại để Claude hiểu "mai", "thứ 6 tuần sau" và nhận ra deadline.
            system = (CHAT_SYSTEM_PROMPT.format(data_dir=self.cfg.data_dir) + "\n" + self.deadlines.rules()
                      + "\n" + TIMEPLAN_RULES + "\n" + self.memory.chat_prompt())
            run = await self.runner(
                self.cfg, text, cwd=self.cfg.allowed_root, session_id=sid, resume=resume,
                system_prompt=system, time_limit_s=self.cfg.chat_limit_minutes * 60,
                extra_env={"SOULER_TASK_ID": "chat", "SOULER_MODE": "chat"},
                log_file=self.cfg.logs_dir / "chat.jsonl", model=self.cfg.chat_model or None)
            if resume and run.status != COMPLETED:  # phiên cũ hỏng: thử phiên mới
                sid = str(uuid.uuid4())
                run = await self.runner(
                    self.cfg, text, cwd=self.cfg.allowed_root, session_id=sid, resume=False,
                    system_prompt=system, time_limit_s=self.cfg.chat_limit_minutes * 60,
                    extra_env={"SOULER_TASK_ID": "chat", "SOULER_MODE": "chat"},
                    log_file=self.cfg.logs_dir / "chat.jsonl", model=self.cfg.chat_model or None)
            self.remember_rate(run)
            if run.status == COMPLETED:
                self.store.update_conversation(conv["id"], session_id=run.session_id or sid)
            answer, memories = extract_memories(run.result_text) if run.status == COMPLETED else ("", [])
            if run.status == COMPLETED:
                via = "app" if channel.current() is not None else "telegram"
                self.memory.record(run.session_id or sid, text, answer, via=via, conv_id=conv["id"])
        by = model_label(run.model, self.cfg.chat_model)
        proposal = parse_tag(answer, self.deadlines.tz) if run.status == COMPLETED else None
        other = self.timetable.parse_chat(answer) if run.status == COMPLETED and not proposal else None
        if proposal:
            await self.deadlines.propose(proposal, by=by)
        elif other:
            await self.timetable.propose(other[0], other[1], by=by)
        elif run.status == COMPLETED and answer.strip():
            await self.notify(answer.strip(), by=by)
        elif run.status == TIMEOUT:
            await self.notify(f"Câu này mất quá {self.cfg.chat_limit_minutes:g} phút nên Souler dừng. "
                              "Nếu là việc lớn, hãy giao bằng /task.", by=by)
        elif not memories:  # chỉ có thẻ trí nhớ mà không có lời: không báo lỗi
            await self.notify("Souler chưa trả lời được: " + (run.error or "không rõ lỗi")[:800], by=by)
        if memories:
            await self.memory.after_chat(memories)
        if run.status == COMPLETED:
            await self.nudge_long_conversation(conv["id"])

    async def nudge_long_conversation(self, conv_id: int) -> None:
        """Cuộc trò chuyện đã dài: nhắc một lần (không tự cắt, chủ chọn). Mỗi câu hỏi gửi kèm cả cuộc nên tốn lượt."""
        conv = self.store.conversation(conv_id)
        if not conv or conv["status"] != "open" or conv["nudged"]:
            return
        n = self.store.conv_owner_turns(conv_id)
        days = (time.time() - (conv["started_at"] or time.time())) / 86400
        if n < LONG_TURNS and days < LONG_DAYS:
            return
        self.store.update_conversation(conv_id, nudged=1)
        why = f"{n} lượt hỏi đáp" if n >= LONG_TURNS else f"mở từ {int(days)} ngày trước"
        await self.notify(f"Cuộc trò chuyện này đã dài ({why}). Mỗi câu hỏi Souler gửi kèm cả cuộc nên tốn lượt dùng "
                          "hơn. Mở cuộc mới thì Souler vẫn nhớ qua trí nhớ và bản tóm tắt cuộc này.",
                          buttons([("Mở cuộc mới", "cv:new")]))

    async def new_conversation(self, via: str) -> bool:
        """Kết thúc cuộc đang mở (Haiku đặt tên + tóm tắt ở vòng nền). False nếu đang là cuộc mới rồi."""
        async with self.chat_lock:
            conv = self.store.open_conversation()
            if not conv or not self.store.conv_owner_turns(conv["id"]):
                return False
            self.store.close_conversation(conv["id"], via=via)
        log.info("Mở cuộc trò chuyện mới (từ %s)", via)
        return True

    async def start_new_conversation(self) -> None:
        """/moi trên Telegram, hoặc nút "Mở cuộc mới". Mở từ app thì Telegram cũng nhận dòng báo."""
        from_app = channel.current() is not None
        if not await self.new_conversation("app" if from_app else "telegram"):
            await self.notify("Bạn đang ở một cuộc trò chuyện mới rồi.")
            return
        await self.notify("Đã mở cuộc trò chuyện mới. Cuộc trước được tóm tắt để Souler vẫn nhớ ý chính.")
        if from_app:
            await self.notify(NEW_CONV_FROM_APP, to_telegram=True)
