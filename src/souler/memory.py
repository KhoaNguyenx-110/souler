"""Trí nhớ dài hạn và ngữ cảnh hỏi đáp (giai đoạn 6).

Trí nhớ:
- Khi hỏi đáp, Claude gắn thẻ <souler-memory>{"text": ..., "kind": "personal|code"}</souler-memory> vào cuối câu
  trả lời nếu nhận ra điều đáng nhớ lâu dài về chủ. Không tốn thêm lượt gọi Claude.
- Souler bỏ thẻ khỏi câu trả lời, lọc thông tin nhạy cảm, bỏ trùng, lưu, rồi nhắn "💾 Đã nhớ: …" kèm nút Quên đi.
- /nho: xem; /nho <nội dung>: tự thêm; /nho code <nội dung>: thêm mục về code; /nho xoa <số>: xoá.
- Hỏi đáp và báo cáo tuần thấy toàn bộ trí nhớ; /task chỉ thấy các mục "code".

Ngữ cảnh: mỗi lượt hỏi đáp được ghi vào cuộc trò chuyện đang mở. Cuộc chỉ kết thúc khi chủ bấm "Cuộc trò chuyện
mới" trên app hoặc gõ /moi (chốt 20/12: bỏ luật 30 phút); lúc đó Haiku đặt tên + tóm tắt 1-3 câu.
Tóm tắt các cuộc đã kết thúc trong 7 ngày được đưa vào lời dặn mỗi lần hỏi đáp; cuộc cũ giữ 30 ngày để xem lại.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .telegram import buttons

if TYPE_CHECKING:
    from .app import Souler

log = logging.getLogger("souler.memory")

MEM_TAG_RE = re.compile(r"<souler-memory>\s*(\{.*?\})\s*</souler-memory>", re.DOTALL)
PERSONAL, CODE = "personal", "code"
CONTEXT_DAYS = 7               # chủ chọn: nhớ tóm tắt 7 ngày
KEEP_DAYS = 30                 # chủ chọn: cuộc trò chuyện cũ giữ 30 ngày để xem lại
LONG_TURNS = 40                # cuộc dài từ bấy nhiêu lượt hỏi thì nhắc mở cuộc mới (một lần)
LONG_DAYS = 3                  # hoặc đã mở bấy nhiêu ngày
MAX_TITLE_LEN = 80
MAX_MEMORY_LEN = 300
MAX_TURN_LEN = 2000
MAX_PROMPT_MEMORIES = 80

# Thông tin nhạy cảm: không bao giờ lưu, dù Claude đề xuất.
_SECRET_RE = re.compile(
    r"mật\s*khẩu|password|passwd|\bpass\b|\botp\b|mã\s*(xác\s*(thực|nhận|minh)|pin|bảo\s*mật)|\bpin\b|\bcvv\b|"
    r"số\s*thẻ|số\s*tài\s*khoản|\bstk\b|api[\s_-]?key|\btoken\b|secret|sk-ant-|cccd|cmnd|căn\s*cước",
    re.IGNORECASE)
_NUMBER_RUN_RE = re.compile(r"\d[\d .-]*\d")

MEMORY_RULES = """\
LONG-TERM MEMORY about the owner (saved by Souler):
{memories}
Using memory: use an item only when it is directly relevant to the current question; never recite the list.
Do not connect unrelated preferences to each other or to the current topic: a hobby is not a request to change a
coding exercise. When the owner simply shares something about themselves, acknowledge it in one or two sentences
and do not redo or re-theme earlier answers unless they ask.

RECENT CONVERSATIONS (summaries, oldest first; use them to understand references like "cái hôm qua"):
{summaries}

REMEMBERING (important, check this on EVERY answer): when the owner's message says something lasting about
themselves that is not in the memory list yet, you MUST add memory tags at the very end of your answer, after
everything else, one line per fact (at most 2). Lasting facts: what they study or work on, skills they are learning,
tools / languages / frameworks they use, ongoing projects, goals, habits, schedule patterns, likes and dislikes, how
they want answers. Sentences like "mình đang học…", "mình thích…", "mình hay…", "mình là…", "mình dùng…" almost
always contain one. Example: the owner writes "Mình đang học Android bằng Kotlin, thích ví dụ ngắn" → end with:
<souler-memory>{{"text": "Đang học lập trình Android bằng Kotlin", "kind": "code"}}</souler-memory>
<souler-memory>{{"text": "Thích được giải thích bằng ví dụ ngắn", "kind": "personal"}}</souler-memory>
"text" is a short fact in Vietnamese. "kind" is "code" for programming / project / tooling facts (they also help
coding tasks), otherwise "personal". The tags are removed before the owner sees your answer; do not mention them.
Each tag holds exactly ONE fact, with the meaning the owner actually said: never join two facts in one tag, never
add links between facts, never infer what they did not say. Example: "mình thích đọc tiểu thuyết lãng mạn" → save
only "Thích đọc tiểu thuyết lãng mạn", NOT that they want coding exercises about novels.
Never save: passwords, OTP or PIN codes, card / bank / ID / phone numbers, API keys or tokens, other people's private
data, one-off plans (those are deadlines or busy times), or facts already in the memory list. If the owner asks
Souler to forget something, tell them to use /nho.
"""

SUMMARY_PROMPT = """\
Dưới đây là một cuộc trò chuyện giữa chủ và Souler (trợ lý).

1) Dòng đầu tiên: "Tên: " + tên ngắn 3-8 từ tiếng Việt nói lên cuộc trò chuyện (ví dụ "Tên: Bài tập Compose đếm số").
2) Dòng tiếp theo: bản tóm tắt 1-3 câu tiếng Việt, giữ chi tiết cụ thể (tên, con số, quyết định, việc còn dở) để
lần sau tiếp tục được.
3) Sau bản tóm tắt, nếu chủ có nói điều LÂU DÀI về bản thân (đang học gì, dùng công cụ gì, dự án, mục tiêu, thói
quen, sở thích, muốn được trả lời thế nào) mà CHƯA có trong danh sách Souler đã nhớ, thêm mỗi điều một dòng
(tối đa 2), "kind" là "code" nếu về lập trình / dự án / công cụ, còn lại là "personal":
<souler-memory>{{"text": "<điều cần nhớ, ngắn>", "kind": "personal"}}</souler-memory>
Mỗi thẻ đúng MỘT điều, đúng ý chủ đã nói: không gộp hai điều vào một thẻ, không nối các điều với nhau, không suy
diễn điều chủ không nói.
Không bao giờ ghi mật khẩu, mã OTP, số thẻ / tài khoản / CCCD / điện thoại, token, chuyện riêng của người khác,
kế hoạch một lần.

Souler đã nhớ:
{memories}

Cuộc trò chuyện:
{transcript}"""


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def extract(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Tách các thẻ trí nhớ khỏi câu trả lời. Trả về (câu trả lời sạch, [(nội dung, loại)])."""
    found: list[tuple[str, str]] = []
    for m in MEM_TAG_RE.finditer(text or ""):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        t = " ".join(str(data.get("text") or "").split())
        kind = CODE if str(data.get("kind") or "").lower() == CODE else PERSONAL
        for part in t.split(";"):  # mỗi mục một điều: "A; B" thành hai mục
            part = part.strip(" .")
            if part:
                found.append((part[0].upper() + part[1:MAX_MEMORY_LEN], kind))
    clean = MEM_TAG_RE.sub("", text or "").rstrip()
    return clean, found[:4]


def looks_sensitive(text: str) -> bool:
    if _SECRET_RE.search(text):
        return True
    # dãy từ 9 chữ số trở lên (số thẻ, tài khoản, CCCD, điện thoại); "2026 - 2027" thì không
    return any(sum(c.isdigit() for c in m.group(0)) >= 9 and not re.search(r"\s-\s", m.group(0))
               for m in _NUMBER_RUN_RE.finditer(text))


class MemoryService:
    def __init__(self, app: "Souler"):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store
        self._summarizing = False

    # ------------------------------------------------------------------ trí nhớ
    def remember(self, text: str, kind: str = PERSONAL, source: str = "chat") -> tuple[int | None, str]:
        """Lưu một điều. Trả về (id, "") nếu lưu, (None, lý do) nếu bỏ qua."""
        text = " ".join(text.split())[:MAX_MEMORY_LEN]
        if not text:
            return None, "trống"
        if looks_sensitive(text):
            return None, "nhạy cảm"
        key = norm(text)
        for m in self.store.memories():
            if norm(m["text"]) == key:
                return None, "đã nhớ rồi"
        return self.store.add_memory(text, CODE if kind == CODE else PERSONAL, source), ""

    def forget(self, mid: int) -> bool:
        m = self.store.get_memory(mid)
        if not m or m["status"] != "active":
            return False
        self.store.set_memory_status(mid, "deleted")
        return True

    def memory_lines(self, kinds: tuple[str, ...] = (PERSONAL, CODE)) -> list[str]:
        rows = [m for m in self.store.memories() if m["kind"] in kinds][-MAX_PROMPT_MEMORIES:]
        return [f"- {m['text']}" + (" [code]" if m["kind"] == CODE else "") for m in rows]

    def task_prompt(self) -> str:
        """Phần thêm vào lời dặn /task: chỉ các mục về code (chủ chọn)."""
        lines = self.memory_lines((CODE,))
        if not lines:
            return ""
        return "\nOwner's coding preferences and project facts (from Souler's memory):\n" + "\n".join(lines) + "\n"

    def chat_prompt(self, now: float | None = None) -> str:
        now = now or time.time()
        mems = "\n".join(self.memory_lines()) or "(nothing yet)"
        rows = self.store.summaries_since(now - CONTEXT_DAYS * 86400)
        tz = self.app.deadlines.tz
        sums = "\n".join(f"- {datetime.fromtimestamp(r['ended_at'], tz):%d/%m %H:%M}: {r['summary']}"
                         for r in rows[-40:]) or "(none)"
        return MEMORY_RULES.format(memories=mems, summaries=sums)

    async def after_chat(self, found: list[tuple[str, str]], quiet_ok: bool = True) -> None:
        """Lưu các điều Claude đề xuất nhớ, nhắn chủ kèm nút Quên đi.

        quiet_ok=False (nhặt lúc tóm tắt, chủ không vừa nhắn tin): trong giờ yên tĩnh thì chỉ lưu, không nhắn.
        """
        q = self.app.deadlines.quiet
        silent = not quiet_ok and bool(q and q.contains(self.app.deadlines.clock()))
        for text, kind in found:
            mid, why = self.remember(text, kind)
            if mid is None:
                if why == "nhạy cảm":
                    log.info("Bỏ qua điều nhạy cảm Claude đề xuất nhớ")
                continue
            if silent:
                continue
            tag = " (dùng cả khi làm task code)" if kind == CODE else ""
            await self.app.notify(f"💾 Đã nhớ: {text}{tag}", buttons([("Quên đi", f"mem:forget:{mid}")]),
                                  card={"type": "memory", "id": mid, "text": text, "kind": kind})

    def list_text(self) -> str:
        rows = self.store.memories()
        if not rows:
            return ("🧠 Souler chưa nhớ gì về bạn.\nSouler tự ghi khi hỏi đáp, hoặc bạn thêm: /nho <nội dung> "
                    "(mục về code: /nho code <nội dung>).")
        lines = [f"🧠 Souler đang nhớ {len(rows)} điều:"]
        lines += [f"#{m['id']} {m['text']}" + (" [code]" if m["kind"] == CODE else "") for m in rows]
        lines.append("\nXoá: /nho xoa <số> · Thêm: /nho <nội dung> · Mục về code (dùng cả trong /task): "
                     "/nho code <nội dung>")
        return "\n".join(lines)

    async def command(self, rest: str) -> None:
        rest = rest.strip()
        word, _, more = rest.partition(" ")
        low = word.lower()
        if not rest:
            await self.app.notify(self.list_text())
        elif low in ("xoa", "xoá", "xóa", "quen", "quên"):
            ids = [int(x) for x in re.findall(r"\d+", more)]
            if not ids:
                await self.app.notify("Cú pháp: /nho xoa <số>. Gửi /nho để xem số.")
                return
            done = [i for i in ids if self.forget(i)]
            missing = [i for i in ids if i not in done]
            msg = f"Đã quên #{', #'.join(map(str, done))}." if done else ""
            if missing:
                msg += f" Không thấy #{', #'.join(map(str, missing))}."
            await self.app.notify(msg.strip())
        else:
            kind = PERSONAL
            text = rest
            if low in ("code", "code:"):
                kind, text = CODE, more
            mid, why = self.remember(text, kind, source="owner")
            if mid is None:
                reason = {"nhạy cảm": "Souler không lưu thông tin nhạy cảm (mật khẩu, mã, số thẻ, số tài khoản...).",
                          "đã nhớ rồi": "Souler đã nhớ điều này rồi.", "trống": "Cú pháp: /nho <nội dung>."}[why]
                await self.app.notify(reason)
                return
            await self.app.notify(f"💾 Đã nhớ #{mid}: {' '.join(text.split())}" + (" [code]" if kind == CODE else ""),
                                  buttons([("Quên đi", f"mem:forget:{mid}")]))

    async def on_callback(self, action: str, arg: str, chat_id, msg_id, msg_text: str) -> None:
        if action == "forget" and arg.isdigit():
            ok = self.forget(int(arg))
            note = "→ Đã quên." if ok else "→ Điều này đã được xoá từ trước."
            if chat_id and msg_id:
                await self.app.tg.edit(chat_id, msg_id, f"{msg_text}\n\n{note}")
            else:  # bấm từ app: báo lại bằng một tin ngắn
                await self.app.notify(note.removeprefix("→ "))

    # ------------------------------------------------------------------ ngữ cảnh hỏi đáp
    def record(self, session_id: str, owner_text: str, answer: str, via: str = "telegram", conv_id: int = 0) -> None:
        now = time.time()
        self.store.add_turn(session_id, "owner", owner_text[:MAX_TURN_LEN], now, via=via, conv_id=conv_id)
        if answer.strip():
            self.store.add_turn(session_id, "souler", answer.strip()[:MAX_TURN_LEN], now + 0.001, via=via,
                                conv_id=conv_id)

    @staticmethod
    def transcript(rows) -> str:
        who = {"owner": "Chủ", "souler": "Souler"}
        text = "\n".join(f"{who.get(r['role'], r['role'])}: {r['text']}" for r in rows)
        return text[-8000:]

    async def summarize_pending(self) -> int:
        """Đặt tên + tóm tắt các cuộc trò chuyện đã kết thúc (mỗi lần tối đa 3 cuộc). Trả về số cuộc đã xong."""
        if self._summarizing:
            return 0
        self._summarizing = True
        n = 0
        try:
            for conv in self.store.unsummarized_conversations()[:3]:
                rows = self.store.conv_turns(conv["id"])
                first = next((r["text"] for r in rows if r["role"] == "owner"), "")
                if not rows:  # cuộc trống (không nên có): đóng hẳn cho gọn
                    self.store.update_conversation(conv["id"], summary="(trống)", title=conv["title"] or "(trống)")
                    continue
                title, summary, found = await self._summarize(self.transcript(rows))
                if found:  # lớp dự phòng: điều đáng nhớ mà lúc hỏi đáp Claude chưa gắn thẻ
                    await self.after_chat(found, quiet_ok=False)
                if not summary:
                    fails = (conv["sum_fails"] or 0) + 1
                    self.store.update_conversation(conv["id"], sum_fails=fails)
                    if fails < 3:
                        continue
                    summary = f"Chủ hỏi: {first[:200]}"  # tóm tắt dự phòng khi Claude lỗi mãi
                self.store.update_conversation(conv["id"], summary=summary,
                                               title=title or conv["title"] or short_title(first))
                n += 1
            old = [c["id"] for c in self.store.closed_conversations(1000)
                   if (c["ended_at"] or 0) < time.time() - KEEP_DAYS * 86400]
            if old:  # giữ 30 ngày (chủ chọn), rồi xoá hết dấu vết như khi chủ tự xoá
                await self.delete_conversations(old)
        finally:
            self._summarizing = False
        return n

    async def _summarize(self, transcript: str) -> tuple[str, str, list[tuple[str, str]]]:
        """(tên, bản tóm tắt, các điều đáng nhớ Haiku nhặt được). Lỗi: ("", "", [])."""
        from .claude_runner import COMPLETED
        prompt = SUMMARY_PROMPT.format(memories="\n".join(self.memory_lines()) or "(chưa có)", transcript=transcript)
        run = await self.app.runner(
            self.cfg, prompt, cwd=self.cfg.allowed_root, session_id=str(uuid.uuid4()), system_prompt="",
            time_limit_s=120, model="haiku", persist_session=False,
            extra_env={"SOULER_TASK_ID": "summary", "SOULER_MODE": "chat"})
        self.app.remember_rate(run)
        if run.status != COMPLETED or run.is_error:
            log.warning("Tóm tắt hỏi đáp lỗi: %s", (run.error or run.result_text)[-200:])
            return "", "", []
        clean, found = extract(run.result_text)
        title = ""
        m = re.match(r"\s*(?:\*\*)?Tên(?:\*\*)?\s*:\s*(.+)", clean)
        if m:
            title = m.group(1).strip().strip("*\"' ")[:MAX_TITLE_LEN]
            clean = clean[m.end():]
        return title, " ".join(clean.split())[:600], found

    async def tick(self) -> None:
        if self.store.unsummarized_conversations():
            await self.summarize_pending()

    async def delete_conversations(self, conv_ids: list[int]) -> tuple[int, int]:
        """Xoá hết dấu vết các cuộc đã kết thúc (chủ chọn): toàn văn + tên + tóm tắt trong Souler, file phiên Claude
        Code trên ổ C, các dòng trong logs/chat.jsonl. Điều đã nhớ (/nho) giữ nguyên. Trả về (số cuộc, số byte)."""
        async with self.app.chat_lock:  # không xoá giữa lúc đang hỏi đáp (chat.jsonl đang được ghi)
            ids: set[str] = set()
            n = 0
            for cid in conv_ids:
                c = self.store.conversation(cid)
                if not c or c["status"] != "closed":
                    continue
                ids |= self.store.conv_session_ids(cid)
                self.store.delete_conversation(cid)
                n += 1
            freed = await asyncio.to_thread(delete_session_files, ids)
            freed += await asyncio.to_thread(strip_log_lines, self.cfg.logs_dir / "chat.jsonl", ids)
        if n:
            log.info("Đã xoá %d cuộc trò chuyện (%d byte)", n, freed)
        return n, freed


_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def claude_projects_dir() -> Path:
    """Nơi Claude Code (tài khoản của chủ) lưu các phiên: ~/.claude/projects (ổ C)."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "projects"


def delete_session_files(session_ids: set[str], projects: Path | None = None) -> int:
    """Xoá file phiên Claude Code của đúng các mã phiên này (<mã>.jsonl và thư mục <mã>/). Trả về số byte."""
    ids = {s for s in session_ids if _UUID_RE.fullmatch(s or "")}  # chỉ mã UUID: không bao giờ xoá nhầm file khác
    if not ids:
        return 0
    projects = projects or claude_projects_dir()
    freed = 0
    try:
        dirs = [d for d in projects.iterdir() if d.is_dir()]
    except OSError:
        return 0
    for d in dirs:
        for sid in ids:
            f = d / f"{sid}.jsonl"
            try:
                if f.is_file():
                    freed += f.stat().st_size
                    f.unlink()
            except OSError as e:
                log.warning("Không xoá được %s: %s", f, e)
            sub = d / sid
            if sub.is_dir():
                for p in sub.rglob("*"):
                    if p.is_file():
                        try:
                            freed += p.stat().st_size
                        except OSError:
                            pass
                shutil.rmtree(sub, ignore_errors=True)
    return freed


def strip_log_lines(log_file: Path, session_ids: set[str]) -> int:
    """Bỏ khỏi logs/chat.jsonl các dòng của những phiên này. Trả về số byte bớt được."""
    ids = {s for s in session_ids if _UUID_RE.fullmatch(s or "")}
    if not ids or not log_file.is_file():
        return 0
    before = log_file.stat().st_size
    tmp = log_file.with_suffix(".jsonl.tmp")
    with open(log_file, encoding="utf-8", errors="replace") as src, open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            if not any(sid in line for sid in ids):
                dst.write(line)
    os.replace(tmp, log_file)
    return max(0, before - log_file.stat().st_size)


def short_title(text: str, n: int = 60) -> str:
    """Tên tạm cho cuộc trò chuyện: câu hỏi đầu tiên, cắt ngắn."""
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"
