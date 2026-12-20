"""Giai đoạn 6: trí nhớ, ngữ cảnh hỏi đáp, báo cáo tuần, gợi ý chủ động."""

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from souler import memory as mem
from souler.app import Souler
from souler.claude_runner import COMPLETED, ERROR, RunResult
from souler.store import DONE, Store

from test_app import FakeTelegram, cb, msg
from test_deadlines import Clock, settle

TZ = ZoneInfo("Asia/Ho_Chi_Minh")


@pytest.fixture
def env(cfg):
    replies, calls = [], []

    async def runner(c, prompt, **kw):
        calls.append({"prompt": prompt, **kw})
        nxt = replies.pop(0) if replies else "ok"
        if isinstance(nxt, RunResult):
            return nxt
        return RunResult(status=COMPLETED, result_text=nxt, session_id=kw.get("session_id"))

    clock = Clock(datetime.now(TZ).replace(second=0, microsecond=0))
    app = Souler(cfg, FakeTelegram(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None, clock=clock)
    return app, replies, calls, clock


def say(app, text):
    async def go():
        await app.handle_update(msg(text))
        await settle(app)
    asyncio.run(go())


def sent(app):
    return [t for _, t, _ in app.tg.sent]


MEM = '<souler-memory>{{"text": "{t}", "kind": "{k}"}}</souler-memory>'


# ---------------------------------------------------------------- trí nhớ
def test_extract_strips_tags_and_reads_kind():
    text = "Câu trả lời.\n" + MEM.format(t="Thích học buổi tối", k="personal") + "\n" + \
        MEM.format(t="Dự án X dùng pnpm", k="code")
    clean, found = mem.extract(text)
    assert clean == "Câu trả lời."
    assert found == [("Thích học buổi tối", "personal"), ("Dự án X dùng pnpm", "code")]
    assert mem.extract("không có thẻ") == ("không có thẻ", [])


def test_joined_facts_are_split():
    _, found = mem.extract(MEM.format(t="Thích đọc tiểu thuyết lãng mạn; thích chạy bộ buổi sáng.", k="personal"))
    assert found == [("Thích đọc tiểu thuyết lãng mạn", "personal"), ("Thích chạy bộ buổi sáng", "personal")]


def test_prompt_forbids_merging_and_over_personalizing(env):
    app, _, _, _ = env
    p = app.memory.chat_prompt()
    assert "exactly ONE fact" in p and "never infer" in p
    assert "a hobby is not a request to change a" in p and "do not redo or re-theme earlier answers" in p


@pytest.mark.parametrize("text", ["Mật khẩu wifi là abc123", "password gmail: x", "Mã OTP 123456",
                                  "Số thẻ 4111 1111 1111 1111", "SĐT 0912 345 678", "token sk-ant-oat01-x",
                                  "Số tài khoản Vietcombank", "CCCD của mình"])
def test_sensitive_is_never_saved(text):
    assert mem.looks_sensitive(text)


@pytest.mark.parametrize("text", ["Thích học buổi tối", "Học kỳ 2026 - 2027 có 13 môn", "Dùng Python 3.13",
                                  "Mỗi ngày học 4 tiếng", "Đi học lúc 7:30 sáng thứ 2"])
def test_normal_facts_pass(text):
    assert not mem.looks_sensitive(text)


def test_chat_saves_memory_and_forget_button(env):
    app, replies, calls, _ = env
    replies.append("Ok, mình sẽ gợi ý buổi tối.\n" + MEM.format(t="Thích học buổi tối", k="personal"))
    say(app, "mình hay học buổi tối")
    texts = sent(app)
    assert texts[0].endswith("Ok, mình sẽ gợi ý buổi tối.") and "souler-memory" not in texts[0]
    assert "💾 Đã nhớ: Thích học buổi tối" in texts[1]
    assert [m["text"] for m in app.store.memories()] == ["Thích học buổi tối"]
    # lần sau Claude thấy điều đã nhớ trong lời dặn
    say(app, "tối nay học gì")
    assert "- Thích học buổi tối" in calls[-1]["system_prompt"]
    # bấm Quên đi
    data = app.tg.sent[1][2]["inline_keyboard"][0][0]["callback_data"]
    asyncio.run(app.handle_update(cb(data, mid=2)))
    assert app.store.memories() == [] and "Đã quên" in app.tg.edits[-1][1]


def test_chat_drops_sensitive_and_duplicate_memories(env):
    app, replies, _, _ = env
    app.memory.remember("Thích học buổi tối")
    replies.append("Được.\n" + MEM.format(t="Mật khẩu wifi là abc", k="personal") + MEM.format(
        t="thích học buổi tối!", k="personal"))
    say(app, "x")
    assert not any("Đã nhớ" in t for t in sent(app))
    assert len(app.store.memories()) == 1


def test_only_code_memories_reach_tasks(env, repo):
    app, replies, calls, _ = env
    app.memory.remember("Thích học buổi tối")
    app.memory.remember("Dự án my-app dùng pnpm", "code")
    replies.append("TRẠNG THÁI: XONG")

    async def go():
        await app.handle_update(msg("/task my-app sửa nút"))
        await app.execute(app.queue.get_nowait())
    asyncio.run(go())
    system = calls[-1]["system_prompt"]
    assert "Dự án my-app dùng pnpm" in system and "Thích học buổi tối" not in system


def test_nho_commands(env):
    app, _, _, _ = env
    say(app, "/nho")
    assert "chưa nhớ gì" in sent(app)[-1]
    say(app, "/nho Thích cà phê sữa")
    say(app, "/nho code Repo nào cũng chạy npm test trước khi commit")
    say(app, "/nho mật khẩu là 123")
    assert "không lưu thông tin nhạy cảm" in sent(app)[-1]
    rows = app.store.memories()
    assert [(r["text"], r["kind"], r["source"]) for r in rows] == [
        ("Thích cà phê sữa", "personal", "owner"), ("Repo nào cũng chạy npm test trước khi commit", "code", "owner")]
    say(app, "/nho")
    assert f"#{rows[1]['id']} Repo nào" in sent(app)[-1] and "[code]" in sent(app)[-1]
    say(app, f"/nho xoa {rows[0]['id']} 999")
    assert "Đã quên" in sent(app)[-1] and "Không thấy #999" in sent(app)[-1]
    assert len(app.store.memories()) == 1


# ---------------------------------------------------------------- cuộc trò chuyện & ngữ cảnh
def closed_conv(app, owner, answer):
    c = app.store.create_conversation()
    app.memory.record("s1", owner, answer, conv_id=c["id"])
    app.store.close_conversation(c["id"], via="telegram")
    return c


def test_conversation_stays_open_until_moi_then_is_named_and_summarized(env):
    app, replies, calls, _ = env
    replies.append("Kotlin dễ hơn cho Android.")
    say(app, "nên học Kotlin hay Java")
    conv = app.store.open_conversation()
    assert [r["role"] for r in app.store.conv_turns(conv["id"])] == ["owner", "souler"]
    assert asyncio.run(app.memory.summarize_pending()) == 0  # cuộc chưa kết thúc
    # im lặng lâu vẫn là cùng một cuộc (bỏ luật 30 phút)
    app.store.db.execute("UPDATE chat_turns SET at = at - 7200")
    app.store.db.execute("UPDATE conversations SET started_at = started_at - 7200")
    replies.append("Compose là bộ giao diện mới.")
    say(app, "còn Compose?")
    assert calls[-1]["resume"] is True and calls[-1]["session_id"] == calls[0]["session_id"]
    say(app, "/moi")
    assert "Đã mở cuộc trò chuyện mới" in sent(app)[-1]
    say(app, "/moi")
    assert "đang ở một cuộc trò chuyện mới rồi" in sent(app)[-1]
    replies.append("Tên: Chọn Kotlin hay Java\nChủ hỏi nên học Kotlin hay Java; Souler khuyên Kotlin cho Android.")
    assert asyncio.run(app.memory.summarize_pending()) == 1
    assert calls[-1]["model"] == "haiku" and "Kotlin" in calls[-1]["prompt"]
    c = app.store.conversation(conv["id"])
    assert c["status"] == "closed" and c["title"] == "Chọn Kotlin hay Java"
    assert c["summary"] == "Chủ hỏi nên học Kotlin hay Java; Souler khuyên Kotlin cho Android."
    assert "Souler khuyên Kotlin" in app.memory.chat_prompt()
    # câu tiếp theo mở cuộc mới, không nối phiên Claude cũ
    replies.append("Chào bạn")
    say(app, "chào")
    assert calls[-1]["resume"] is False and app.store.open_conversation()["id"] != conv["id"]
    # tóm tắt quá 7 ngày không còn trong lời dặn; cuộc quá 30 ngày bị dọn
    app.store.db.execute("UPDATE conversations SET ended_at = ended_at - 8 * 86400 WHERE id=?", (conv["id"],))
    assert "Souler khuyên Kotlin" not in app.memory.chat_prompt()
    app.store.db.execute("UPDATE conversations SET ended_at = ended_at - 30 * 86400 WHERE id=?", (conv["id"],))
    asyncio.run(app.memory.summarize_pending())
    assert app.store.conversation(conv["id"]) is None and app.store.conv_turns(conv["id"]) == []


def test_long_conversation_is_nudged_once(env):
    app, replies, _, _ = env
    say(app, "câu 1")
    conv = app.store.open_conversation()
    for i in range(38):
        app.memory.record("s", f"câu {i + 2}", "ok", conv_id=conv["id"])
    say(app, "câu 40")
    assert "đã dài (40 lượt hỏi đáp)" in sent(app)[-1]
    data = app.tg.sent[-1][2]["inline_keyboard"][0][0]["callback_data"]
    assert data == "cv:new"
    n = len(app.tg.sent)
    say(app, "câu 41")
    assert len(app.tg.sent) == n + 1  # chỉ nhắc một lần
    asyncio.run(app.handle_update(cb(data, mid=9)))
    assert app.store.open_conversation() is None and app.store.conversation(conv["id"])["closed_via"] == "telegram"


def test_old_sessions_are_migrated_into_conversations(cfg):
    from souler.store import Store
    s = Store(cfg.db_file)
    s.db.execute("DELETE FROM conversations")
    for sid, at in (("old", 1000.0), ("cur", 5000.0)):
        s.add_turn(sid, "owner", f"hỏi {sid}", at)
        s.add_turn(sid, "souler", "đáp", at + 1)
    s.db.execute("INSERT INTO chat_summaries VALUES ('old', 'Tóm tắt cũ', 1000, 1001, 1002)")
    s.db.execute("INSERT INTO chat_summaries VALUES ('gone', 'Chỉ còn tóm tắt', 10, 20, 30)")
    s.kv_set("chat_session", "cur")
    s.db.commit()
    s._migrate_conversations()
    rows = {r["summary"] or r["session_id"]: r for r in s.db.execute("SELECT * FROM conversations")}
    assert rows["Tóm tắt cũ"]["status"] == "closed" and rows["Tóm tắt cũ"]["title"] == "hỏi old"
    assert rows["Chỉ còn tóm tắt"]["status"] == "closed"
    assert rows["cur"]["status"] == "open" and s.open_conversation()["session_id"] == "cur"
    assert [r["text"] for r in s.conv_turns(s.open_conversation()["id"])] == ["hỏi cur", "đáp"]


def test_summary_catches_memories_missed_during_chat(env):
    app, replies, calls, clock = env
    clock.now = clock.now.replace(hour=15)  # ngoài giờ yên tĩnh
    c = closed_conv(app, "mình đang học Kotlin", "hay đó")
    replies.append("Chủ kể đang học Kotlin.\n" + MEM.format(t="Đang học Kotlin", k="code"))
    assert asyncio.run(app.memory.summarize_pending()) == 1
    got = app.store.conversation(c["id"])
    assert got["summary"] == "Chủ kể đang học Kotlin." and got["title"] == "mình đang học Kotlin"  # không có Tên: dùng câu đầu
    assert [m["text"] for m in app.store.memories()] == ["Đang học Kotlin"]
    assert "💾 Đã nhớ: Đang học Kotlin" in sent(app)[-1]
    assert "Souler đã nhớ" in calls[-1]["prompt"]  # Haiku thấy danh sách đã nhớ để không lặp


def test_summary_memories_are_silent_in_quiet_hours(env):
    app, replies, _, clock = env
    clock.now = clock.now.replace(hour=23, minute=40)
    closed_conv(app, "mình thích chạy bộ", "tốt quá")
    replies.append("Chủ thích chạy bộ.\n" + MEM.format(t="Thích chạy bộ", k="personal"))
    asyncio.run(app.memory.summarize_pending())
    assert [m["text"] for m in app.store.memories()] == ["Thích chạy bộ"] and app.tg.sent == []


def test_chat_prompt_tells_claude_to_remember_self_descriptions(env):
    app, _, _, _ = env
    p = app.memory.chat_prompt()
    assert "EVERY answer" in p and "mình đang học" in p and "<souler-memory>" in p


def test_summary_falls_back_after_repeated_failures(env):
    app, replies, _, _ = env
    closed_conv(app, "câu hỏi đầu tiên về Docker", "trả lời")
    for _ in range(3):
        replies.append(RunResult(status=ERROR, error="mạng lỗi"))
        asyncio.run(app.memory.summarize_pending())
    rows = app.store.summaries_since(0)
    assert len(rows) == 1 and "Docker" in rows[0]["summary"] and "Docker" in rows[0]["title"]


# ---------------------------------------------------------------- báo cáo tuần
def _deadline(app, title, due, effort=0, status=None):
    d = app.store.add_deadline(title, due.isoformat(), "", ["1d"], effort)
    if status:
        app.store.update_deadline(d, status=status)
    return d


def test_weekly_stats(env, repo):
    app, _, _, clock = env
    now = clock()
    t = app.store.create("my-app", "làm A", "s")
    app.store.update(t, status=DONE, seconds=600)
    _deadline(app, "Bài tập 1", now - timedelta(days=2), status="done")           # xong trễ (bấm sau hạn)
    _deadline(app, "Báo cáo cũ", now - timedelta(days=1))                         # quá hạn chưa xong
    _deadline(app, "Đồ án", now + timedelta(days=3), effort=240)                 # tuần tới
    s = now - timedelta(days=1)
    b1 = app.store.add_block("deadline", 3, "Đồ án", s.isoformat(), (s + timedelta(minutes=90)).isoformat())
    app.store.update_block(b1, status="done")
    b2 = app.store.add_block("deadline", 3, "Đồ án", (s + timedelta(hours=3)).isoformat(),
                             (s + timedelta(hours=4)).isoformat())
    app.store.update_block(b2, status="missed")
    app.memory.remember("Thích học buổi tối")
    text = app.weekly.stats(now)
    assert "1 task (1 xong)" in text and "#1 my-app" in text
    assert "xong 1 (0 đúng hạn, 1 trễ)" in text and "quá hạn chưa xong 1" in text and "Báo cáo cũ" in text
    assert "đã làm 1 giờ 30 phút / kế hoạch 2 giờ 30 phút (60%), bỏ lỡ 1 khung" in text
    assert "7 ngày tới: 1 deadline, cần khoảng 4 giờ" in text and "Đồ án" in text
    assert "nhớ thêm 1 điều" in text


def test_weekly_send_with_comment_and_fallback(env):
    app, replies, calls, _ = env
    replies.append("Tuần này bạn làm khá đều. Tuần tới nên bắt đầu đồ án sớm.")
    asyncio.run(app.weekly.send())
    assert "📊 Báo cáo tuần" in sent(app)[-1] and "💬 Tuần này bạn làm khá đều" in sent(app)[-1]
    assert calls[-1]["model"] == "sonnet" and calls[-1].get("persist_session") is False
    replies.append(RunResult(status=ERROR, error="x"))
    asyncio.run(app.weekly.send())
    assert "📊 Báo cáo tuần" in sent(app)[-1] and "Chưa viết được nhận xét" in sent(app)[-1]


def test_weekly_due_sunday_evening_once(env):
    app, replies, _, clock = env
    sun = datetime(2026, 12, 20, 20, 30, tzinfo=TZ)  # Chủ Nhật
    assert sun.weekday() == 6
    assert not app.weekly.due(sun - timedelta(minutes=1))
    assert not app.weekly.due(sun - timedelta(days=1))
    assert not app.weekly.due(sun.replace(hour=23, minute=30))  # giờ yên tĩnh
    assert app.weekly.due(sun)
    clock.now = sun
    replies.append("Nhận xét.")
    asyncio.run(app.weekly.tick())
    n = len(app.tg.sent)
    asyncio.run(app.weekly.tick())
    assert len(app.tg.sent) == n and not app.weekly.due(sun + timedelta(hours=1))


def test_tuan_command(env):
    app, replies, _, _ = env
    replies.append("Nhận xét.")
    say(app, "/tuan")
    assert "📊 Báo cáo tuần" in sent(app)[-1]


# ---------------------------------------------------------------- gợi ý chủ động
def _at(clock, day: datetime, h: int, m: int = 0):
    clock.now = day.replace(hour=h, minute=m, second=0, microsecond=0)
    return clock.now


DAY = datetime(2026, 12, 21, tzinfo=TZ)  # Thứ Hai, chưa có lịch học (học kỳ từ 28/12)


def test_slow_deadline_suggestion(env):
    app, _, _, clock = env
    now = _at(clock, DAY, 9)
    _deadline(app, "Báo cáo X", now + timedelta(hours=20), effort=180)
    got = app.suggest.slow_deadlines(now)
    assert got and "Báo cáo X" in got[0][1] and "mới làm 0%" in got[0][1] and "/lich lai" in got[0][1]
    # đã đủ khung trong lịch và làm được hơn nửa: không nhắc
    s = now - timedelta(hours=3)
    b = app.store.add_block("deadline", 1, "Báo cáo X", s.isoformat(), (s + timedelta(minutes=120)).isoformat())
    app.store.update_block(b, status="done")
    app.store.add_block("deadline", 1, "Báo cáo X", (now + timedelta(hours=2)).isoformat(),
                        (now + timedelta(hours=3)).isoformat())
    assert app.suggest.slow_deadlines(now) == []


def test_far_deadline_is_not_slow(env):
    app, _, _, clock = env
    now = _at(clock, DAY, 9)
    _deadline(app, "Đồ án", now + timedelta(days=5), effort=180)
    assert app.suggest.slow_deadlines(now) == []


def test_overload_suggestion(env):
    app, _, _, clock = env
    now = _at(clock, DAY, 9)
    for i in range(3):  # 3 deadline trong 2 ngày, mỗi cái 10 giờ: không thể kịp
        _deadline(app, f"Việc lớn {i}", now + timedelta(days=2), effort=600)
    got = app.suggest.overload(now)
    assert got and "quá tải" in got[0][1] and "thiếu khoảng" in got[0][1]
    _ = [app.store.update_deadline(d, status="done") for d in app.store.deadlines()]
    _deadline(app, "Việc nhỏ", now + timedelta(days=3), effort=60)
    assert app.suggest.overload(now) == []


def test_free_time_suggestion(env):
    app, _, _, clock = env
    now = _at(clock, DAY, 9)
    assert app.suggest.free_time(now) == []  # không có việc gì thì không gợi ý
    _deadline(app, "Đồ án", now + timedelta(days=5), effort=180)
    got = app.suggest.free_time(now)
    assert got and "đang rảnh" in got[0][1] and "Đồ án" in got[0][1]
    # bận cả buổi sáng tới trưa thì không có khoảng rảnh bắt đầu trong 1 giờ tới
    app.store.add_busy("once", "Đi làm", "09:00", "13:00", on_date=DAY.date().isoformat())
    assert app.suggest.free_time(now) == []


def test_suggest_limits(env):
    app, _, _, clock = env
    for i in range(3):
        _deadline(app, f"Việc {i}", DAY + timedelta(hours=30 + i), effort=120)
    _at(clock, DAY, 9)
    assert asyncio.run(app.suggest.tick(force=True))           # gợi ý 1
    assert asyncio.run(app.suggest.tick(force=True)) is None   # chưa đủ 3 giờ
    _at(clock, DAY, 12, 30)
    assert asyncio.run(app.suggest.tick(force=True))           # gợi ý 2
    _at(clock, DAY, 16)
    assert asyncio.run(app.suggest.tick(force=True)) is None   # đã đủ 2 lần hôm nay
    _at(clock, DAY + timedelta(days=1), 7, 30)
    assert asyncio.run(app.suggest.tick(force=True)) is None   # trước 08:00
    _at(clock, DAY + timedelta(days=1), 21)
    assert asyncio.run(app.suggest.tick(force=True)) is None   # sau 20:30
    assert sum("💡" in t for t in sent(app)) == 2


def test_suggest_same_situation_only_once_per_day(env):
    app, _, _, clock = env
    _deadline(app, "Báo cáo X", DAY + timedelta(hours=30), effort=120)
    _at(clock, DAY, 9)
    first = asyncio.run(app.suggest.tick(force=True))
    _at(clock, DAY, 13)
    second = asyncio.run(app.suggest.tick(force=True))
    assert first and second != first


def test_suggestions_can_be_turned_off(cfg):
    with open(cfg.config_file, "a", encoding="utf-8") as f:
        f.write("suggestions = false\nweekly_report_time = '19:00'\n")
    from souler.config import load_config
    c = load_config()
    assert c.suggestions is False and c.weekly_report_time == "19:00"


def test_help_mentions_new_commands(env):
    app, _, _, _ = env
    say(app, "/help")
    assert "/nho" in sent(app)[-1] and "/tuan" in sent(app)[-1]
