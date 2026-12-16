import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from souler import gcal
from souler.app import Souler
from souler.claude_runner import COMPLETED, RunResult
from souler.deadlines import parse_tag
from souler.store import DL_DONE, Store
from test_app import OWNER, FakeTelegram, cb, msg

TZ = ZoneInfo("Asia/Ho_Chi_Minh")


class Clock:
    def __init__(self, dt):
        self.now = dt

    def __call__(self):
        return self.now


class FakeCalendar:
    def __init__(self):
        self.upserts, self.deleted = [], []

    def upsert(self, dl, reminders):
        self.upserts.append((dl.id, dl.status, [r.at for r in reminders]))
        return f"ev{dl.id}"

    def delete(self, event_id):
        self.deleted.append(event_id)


def tag(title, due, assumption=""):
    return (f'<souler-deadline>{{"title": "{title}", "due": "{due}", "notes": "", '
            f'"assumption": "{assumption}"}}</souler-deadline>')


@pytest.fixture
def setup(cfg):
    replies = []
    prompts = []

    async def runner(c, prompt, **kw):
        prompts.append((prompt, kw.get("system_prompt", ""), kw.get("model")))
        return RunResult(status=COMPLETED, result_text=replies.pop(0) if replies else "ok")

    clock = Clock(datetime(2026, 12, 12, 10, 0, tzinfo=TZ))
    cal = FakeCalendar()
    app = Souler(cfg, FakeTelegram(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None,
                 clock=clock, calendar=cal)
    return app, replies, prompts, clock, cal


def last(app):
    return app.tg.sent[-1]


def press(app, label):
    row = last(app)[2]["inline_keyboard"][0]
    data = next(b["callback_data"] for b in row if b["text"] == label)
    asyncio.run(app.handle_update(cb(data)))


async def settle(app):
    await asyncio.sleep(0)
    while app._bg:
        await asyncio.gather(*list(app._bg))
        await asyncio.sleep(0)  # nhường lượt để callback dọn task chạy


def say(app, text):
    async def go():
        await app.handle_update(msg(text))
        await settle(app)
    asyncio.run(go())


def test_parse_tag_handles_timezone_and_garbage():
    p = parse_tag("blah " + tag("Nộp báo cáo", "2026-12-17T00:00") + " blah", TZ)
    assert p.title == "Nộp báo cáo" and p.due == datetime(2026, 12, 17, 0, 0, tzinfo=TZ)
    assert parse_tag("không có gì", TZ) is None
    assert parse_tag('<souler-deadline>{"title": "x", "due": "hôm nay"}</souler-deadline>', TZ) is None


def test_natural_message_becomes_confirmed_deadline(setup):
    app, replies, prompts, clock, cal = setup
    replies.append(tag("Nộp báo cáo X", "2026-12-17T00:00", "12h AM ngày 17/12 = 00:00 ngày 17/12"))
    say(app, "12h AM ngày 17/12 nộp báo cáo X")
    assert "Current local time: 2026-12-12 10:00" in prompts[-1][1]  # Claude biết giờ hiện tại
    assert prompts[-1][2] == "sonnet"  # hỏi đáp/deadline dùng model nhẹ
    text = last(app)[1]
    assert "Nộp báo cáo X" in text and "nửa đêm giữa Thứ Tư 16/12 và Thứ Năm 17/12" in text
    assert "22:30 Thứ Bảy 12/12: trước 4 ngày (dời sớm khỏi giờ ngủ)" in text
    assert "19:00 Thứ Tư 16/12: trước 5 giờ" in text
    assert "Cách mình hiểu" in text
    press(app, "Lưu")
    dl = app.store.get_deadline(1)
    assert dl.title == "Nộp báo cáo X" and dl.gcal_event_id == "ev1" and dl.gcal_dirty == 0
    assert "Google" in last(app)[1]


def test_drop_and_edit(setup):
    app, replies, prompts, clock, cal = setup
    replies.append(tag("Thi toán", "2026-12-20T08:00"))
    say(app, "thi toán 8h sáng 20/12")
    press(app, "Bỏ")
    assert app.store.deadlines() == []
    replies.append(tag("Thi toán", "2026-12-20T08:00"))
    say(app, "thi toán 8h sáng 20/12")
    press(app, "Sửa")
    replies.append(tag("Thi toán", "2026-12-21T09:00"))
    say(app, "đổi sang 9h ngày 21")
    assert "Current proposal" in prompts[-1][0]  # gửi kèm đề xuất cũ
    assert "9:00 Thứ Hai 21/12" in last(app)[1]
    press(app, "Lưu")
    assert app.store.deadlines()[0].due.startswith("2026-12-21T09:00")


def test_plain_question_is_answered_normally(setup):
    app, replies, *_ = setup
    replies.append("Git branch là một nhánh phát triển.")
    say(app, "git branch là gì")
    assert last(app)[1] == "🧠 Sonnet\nGit branch là một nhánh phát triển."  # nhãn model ở đầu tin
    say(app, "/deadlines")
    assert last(app)[1].startswith("⚙️ Souler\n")  # Souler tự xử lý, không tốn lượt dùng


def save_deadline(app, replies, title, due):
    replies.append(tag(title, due))
    say(app, f"/deadline {title}")
    press(app, "Lưu")


def test_reminders_fire_once_at_the_right_time(setup):
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "Nộp báo cáo X", "2026-12-17T00:00")
    n = len(app.tg.sent)
    clock.now = datetime(2026, 12, 12, 22, 29, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    assert len(app.tg.sent) == n  # chưa tới giờ
    clock.now = datetime(2026, 12, 12, 22, 30, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    assert "trước 4 ngày" in last(app)[1] and len(app.tg.sent) == n + 1
    asyncio.run(app.deadlines.tick())
    assert len(app.tg.sent) == n + 1  # không nhắc lặp


def test_machine_off_sends_only_latest_reminder(setup):
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "Nộp báo cáo X", "2026-12-17T00:00")
    n = len(app.tg.sent)
    clock.now = datetime(2026, 12, 16, 20, 0, tzinfo=TZ)  # máy tắt từ 12/12, bật lại 20:00 16/12
    asyncio.run(app.deadlines.tick())
    reminder_msgs = [t for _, t, _ in app.tg.sent[n:] if "Nhắc deadline" in t]
    assert len(reminder_msgs) == 1 and "trước 5 giờ" in reminder_msgs[0] and "Nhắc muộn" in reminder_msgs[0]


def test_quiet_hours_hold_late_reminder_until_morning(setup):
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "Họp", "2026-12-20T15:00")
    n = len(app.tg.sent)
    clock.now = datetime(2026, 12, 20, 2, 0, tzinfo=TZ)  # 2h sáng, deadline 15h: đợi sáng
    asyncio.run(app.deadlines.tick())
    assert not any("Nhắc deadline" in t for _, t, _ in app.tg.sent[n:])
    clock.now = datetime(2026, 12, 20, 7, 0, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    assert any("Nhắc deadline" in t for _, t, _ in app.tg.sent[n:])


def test_overdue_and_done_button(setup):
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "Nộp bài", "2026-12-13T17:00")
    clock.now = datetime(2026, 12, 13, 17, 1, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    assert "Đã tới hạn" in last(app)[1]
    press(app, "Xong rồi")
    dl = app.store.get_deadline(1)
    assert dl.status == DL_DONE and cal.upserts[-1][1] == DL_DONE


def test_morning_brief_looks_24h_ahead(setup):
    """Bản tin 7:00 ngày 16/12 phải báo deadline 0:00 ngày 17/12 (đây là lỗi chủ đã chỉ ra)."""
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "Nộp báo cáo X", "2026-12-17T00:00")
    save_deadline(app, replies, "Thi cuối kỳ", "2026-12-21T08:00")
    for dl in app.store.deadlines():
        for k in dl.offset_list:
            app.store.mark_reminder(dl.id, k)
    clock.now = datetime(2026, 12, 16, 7, 0, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    brief = next(t for _, t, _ in reversed(app.tg.sent) if "Bản tin" in t)
    assert "Trong 24 giờ tới" in brief and "Nộp báo cáo X" in brief and "còn 17 giờ" in brief
    assert "7 ngày tới" in brief and "Thi cuối kỳ" in brief
    n = len(app.tg.sent)
    clock.now = datetime(2026, 12, 16, 9, 0, tzinfo=TZ)
    asyncio.run(app.deadlines.tick())
    assert not any("Bản tin" in t for _, t, _ in app.tg.sent[n:])  # mỗi ngày một lần


def test_list_delete_and_change(setup):
    app, replies, prompts, clock, cal = setup
    save_deadline(app, replies, "A", "2026-12-15T10:00")
    say(app, "/deadlines")
    assert "#1 A" in last(app)[1]
    replies.append(tag("A", "2026-12-18T10:00"))
    say(app, "/sua 1 dời sang 18/12")
    press(app, "Lưu")
    assert len(app.store.deadlines()) == 1 and app.store.get_deadline(1).due.startswith("2026-12-18")
    say(app, "/xoa 1")
    assert app.store.deadlines() == [] and cal.deleted == ["ev1"]


# ---------------------------------------------------------------- Google Calendar (HTTP giả)
def test_gcal_creates_calendar_and_event(cfg):
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path.endswith("/calendars"):
            return httpx.Response(200, json={"id": "cal123"})
        if req.method == "POST":
            import json
            body = json.loads(req.content)
            calls.append(("BODY", body))
            return httpx.Response(200, json={"id": "evt1"})
        return httpx.Response(404)

    c = gcal.GoogleCalendar(cfg, token_provider=lambda force=False: "tok",
                            transport=httpx.MockTransport(handler))
    store = Store(cfg.db_file)
    dl = store.add_deadline("Nộp báo cáo X", "2026-12-17T00:00:00+07:00", "", ["4d", "2d", "1d", "5h"])
    from souler.timeplan import QuietHours, reminder_schedule
    rs = reminder_schedule(dl.due_dt, dl.offset_list, QuietHours())
    assert c.upsert(dl, rs) == "evt1"
    assert calls[0][:2] == ("POST", "/calendar/v3/calendars") and calls[0][2] == "Bearer tok"
    body = next(x[1] for x in calls if x[0] == "BODY")
    assert body["summary"] == "⏰ Nộp báo cáo X"
    assert body["end"]["dateTime"].startswith("2026-12-17T00:00")
    mins = sorted(o["minutes"] for o in body["reminders"]["overrides"])
    # sự kiện bắt đầu 23:30 16/12; nhắc 19:00 16/12 = trước 270 phút
    assert mins[0] == 270 and len(mins) == 4 and body["reminders"]["useDefault"] is False
    assert c.calendar_id() == "cal123"  # đã lưu, không tạo lại
