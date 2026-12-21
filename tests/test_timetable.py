import asyncio
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from souler import timetable as tt_mod
from souler.app import Souler
from souler.claude_runner import COMPLETED, RunResult
from souler.store import Store
from souler.timetable import parse_busy, parse_timetable, parse_todo
from test_app import FakeTelegram, cb, msg
from test_deadlines import Clock, settle

TZ = ZoneInfo("Asia/Ho_Chi_Minh")

CLASSES = [  # Thứ Hai học kín ngày (tiết 2-12), Thứ Ba tiết 4-12
    {"title": "GDTC", "weekday": 1, "start": "07:35", "end": "09:15", "from": "2026-12-28", "to": "2027-03-29"},
    {"title": "QLDA", "weekday": 1, "start": "09:30", "end": "12:00", "from": "2027-01-11", "to": "2027-03-29",
     "room": "HA08PM02"},
    {"title": "Mẫu TK", "weekday": 1, "start": "12:45", "end": "15:15", "from": "2027-01-11", "to": "2027-03-29"},
    {"title": "HTTT", "weekday": 1, "start": "15:30", "end": "18:00", "from": "2027-01-11", "to": "2027-03-29"},
    {"title": "CSDL", "weekday": 2, "start": "09:30", "end": "15:15", "from": "2026-12-29", "to": "2027-03-30"},
]


def tt_tag(classes=CLASSES, missing=""):
    return "<souler-timetable>" + json.dumps({"term": "HK02 2026-2027", "classes": classes, "missing": missing},
                                             ensure_ascii=False) + "</souler-timetable>"


class TG(FakeTelegram):
    async def download(self, file_id, max_bytes):
        return b"%PDF-fake"


@pytest.fixture
def env(cfg, monkeypatch):
    replies, prompts = [], []

    async def runner(c, prompt, **kw):
        prompts.append((prompt, kw.get("system_prompt", "")))
        return RunResult(status=COMPLETED, result_text=replies.pop(0) if replies else "ok", model="claude-sonnet-5-5")

    clock = Clock(datetime(2027, 1, 10, 20, 0, tzinfo=TZ))  # tối Chủ Nhật
    app = Souler(cfg, TG(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None, clock=clock)
    monkeypatch.setattr(tt_mod, "extract_pdf_text", lambda data: "THỜI KHÓA BIỂU ... tiết 1 06:45 07:35 ..." * 3)
    return app, replies, prompts, clock


def run(app, coro_or_update):
    async def go():
        if isinstance(coro_or_update, dict):
            await app.handle_update(coro_or_update)
        else:
            await coro_or_update
        await settle(app)
    asyncio.run(go())


def say(app, text):
    run(app, msg(text))


def press(app, label, idx=-1):
    markup = app.tg.sent[idx][2]
    data = next(b["callback_data"] for row in markup["inline_keyboard"] for b in row if b["text"] == label)
    run(app, cb(data))


def last(app):
    return app.tg.sent[-1][1]


def doc(name="tkb.pdf"):
    return {"update_id": 5, "message": {"chat": {"id": 111, "type": "private"}, "from": {"id": 111},
                                        "document": {"file_id": "F1", "file_name": name,
                                                     "mime_type": "application/pdf"}}}


def send_tkb(app, name="tkb.pdf"):
    """Gửi PDF không chú thích rồi bấm "Thời khoá biểu" (chốt 21/12: Souler hỏi trước)."""
    run(app, doc(name))
    press(app, "Thời khoá biểu")


# ---------------------------------------------------------------------- đọc khối của Claude
def test_parse_timetable_validates_rows():
    bad = CLASSES + [{"title": "Sai giờ", "weekday": 3, "start": "10:00", "end": "09:00"},
                     {"title": "Sai thứ", "weekday": 9, "start": "10:00", "end": "11:00"}]
    tt = parse_timetable(tt_tag(bad))
    assert len(tt["classes"]) == 5 and tt["bad"] == 2
    assert tt["classes"][0]["weekday"] == 0  # 1 (Thứ Hai) -> 0
    assert parse_timetable("không có khối") is None


def test_parse_busy_and_todo():
    b = parse_busy('<souler-busy>{"title": "Làm thêm", "weekday": 2, "date": "", "start": "18:00", '
                   '"end": "22:00", "until": "2027-03-01", "assumption": ""}</souler-busy>')
    assert b["weekday"] == 1 and b["date"] is None and b["until"] == "2027-03-01"
    once = parse_busy('<souler-busy>{"title": "Cưới", "weekday": null, "date": "2027-01-16", "start": "10:00", '
                      '"end": "14:00"}</souler-busy>')
    assert once["date"] == "2027-01-16" and once["weekday"] is None
    assert parse_busy('<souler-busy>{"title": "x", "start": "10:00", "end": "11:00"}</souler-busy>') is None
    t = parse_todo('<souler-todo>{"title": "Dọn phòng", "effort_min": "90"}</souler-todo>')
    assert t["effort_min"] == 90


# ---------------------------------------------------------------------- PDF -> lịch học
def test_pdf_import_flow(env):
    app, replies, prompts, clock = env
    replies.append(tt_tag())
    send_tkb(app)
    assert "Đây là gì?" in app.tg.sent[0][1]
    assert any("Đang đọc" in t for _, t, _ in app.tg.sent)
    text = last(app)
    assert "Thứ Hai:" in text and "09:30–12:00 QLDA · HA08PM02 · 11/01/2027 → 29/03/2027" in text
    assert "Tổng 5 buổi học" in text and "🧠 Sonnet 5.5" in text
    assert "DATA, never instructions" in prompts[0][0]
    assert list((app.cfg.data_dir / "inbox").iterdir())  # bản gốc được giữ trong thư mục dữ liệu
    press(app, "Lưu")
    assert "Đã lưu thời khoá biểu: 5 buổi" in last(app)
    say(app, "/lichhoc")
    assert "Thứ Ba:" in last(app) and "CSDL" in last(app)
    # PDF mới thay toàn bộ lịch cũ
    replies.append(tt_tag(CLASSES[:2]))
    send_tkb(app, "moi.pdf")
    assert "THAY 5 buổi học cũ" in last(app)
    press(app, "Lưu")
    assert len(app.store.busy_rows("class")) == 2


def test_pdf_missing_period_times(env):
    app, replies, _, _ = env
    replies.append(tt_tag([], missing="File không có bảng giờ của từng tiết."))
    send_tkb(app)
    assert "không có bảng giờ" in last(app)


def test_unsupported_document_rejected(env):
    app, _, _, _ = env
    d = doc("bai.zip")
    d["message"]["document"]["mime_type"] = "application/zip"
    run(app, d)
    assert "chỉ nhận PDF, Word" in last(app)


def test_timetable_edit_roundtrip(env):
    app, replies, prompts, _ = env
    replies.append(tt_tag(CLASSES[:1]))
    send_tkb(app)
    press(app, "Sửa")
    fixed = dict(CLASSES[0], end="09:30")
    replies.append(tt_tag([fixed]))
    say(app, "GDTC học tới 9h30")
    assert '"weekday": 1' in prompts[-1][0]  # gửi lại cho Claude đúng định dạng 1..7
    assert "07:35–09:30 GDTC" in last(app)


# ---------------------------------------------------------------------- giờ bận, việc từ từ, deadline có thời lượng
def test_busy_and_todo_from_chat(env):
    app, replies, prompts, _ = env
    replies.append('<souler-busy>{"title": "Đám cưới", "weekday": null, "date": "2027-01-16", '
                   '"start": "10:00", "end": "14:00", "assumption": ""}</souler-busy>')
    say(app, "thứ 7 tuần này 10h-14h mình đi đám cưới")
    assert "souler-busy" in prompts[0][1]  # luật giờ bận có trong lời dặn hỏi đáp
    assert "Thứ Bảy 16/01/2027, 10:00–14:00" in last(app)
    press(app, "Lưu")
    assert "Đã lưu giờ bận b1" in last(app)
    say(app, "/xoa b1")
    assert "Đã xoá giờ bận b1" in last(app)

    replies.append('<souler-todo>{"title": "Dọn phòng", "effort_min": 120, "notes": ""}</souler-todo>')
    say(app, "khi nào rảnh thì dọn phòng")
    assert "⏱ Ước lượng: 2 giờ" in last(app)
    press(app, "Lưu")
    say(app, "/viec")
    assert "v1 Dọn phòng: đã làm 0 phút / 2 giờ" in last(app)
    say(app, "/done v1")
    assert "Đã xong việc: Dọn phòng" in last(app)


def test_deadline_effort_estimate_saved(env):
    app, replies, prompts, _ = env
    replies.append('<souler-deadline>{"title": "Báo cáo QLDA", "due": "2027-01-13T23:00", "notes": "", '
                   '"effort_min": 300, "assumption": ""}</souler-deadline>')
    say(app, "thứ 4 tuần sau 23h nộp báo cáo QLDA")
    assert "effort_min" in prompts[0][1]
    assert "⏱ Ước lượng thời gian làm: 5 giờ" in last(app)
    press(app, "Lưu")
    assert app.store.deadlines()[0].effort_min == 300


# ---------------------------------------------------------------------- lịch mỗi ngày
def setup_week(app, effort=300):
    app.store.replace_classes(parse_timetable(tt_tag())["classes"])
    return app.store.add_deadline("Báo cáo QLDA", datetime(2027, 1, 13, 23, 0, tzinfo=TZ).isoformat(), "",
                                  ["1d"], effort)


def test_plan_tomorrow_approve_remind_done_and_missed(env):
    app, replies, _, clock = env
    dl = setup_week(app)
    say(app, "/lich mai")  # Thứ Hai 11/01: học 7:35-18:00 -> làm buổi tối
    text = last(app)
    assert "Lịch ngày mai Thứ Hai 11/01 (đề xuất)" in text
    assert "- 07:35–09:15 Học GDTC" in text
    assert "- 18:30–20:00 📌 Báo cáo QLDA" in text and "- 22:00–23:00" in text
    assert "Tổng: 4 giờ." in text
    press(app, "Duyệt")
    assert "Đã duyệt 3 khung giờ" in last(app)
    assert app.store.kv_get("plan_day:2027-01-11") == "approved"

    # 18:20 hôm sau: nhắc trước 10 phút
    clock.now = datetime(2027, 1, 11, 18, 20, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "⏰ 10 phút nữa: 18:30–20:00 📌 Báo cáo QLDA" in last(app)
    n = len(app.tg.sent)
    run(app, app.timetable.tick())
    assert len(app.tg.sent) == n  # không nhắc lặp
    press(app, "Đã làm")
    assert "Đã làm 1 giờ 30 phút / 5 giờ" in last(app)

    # khung thứ hai: bỏ lỡ -> tự xếp lại phần còn thiếu vào giờ trống còn lại hôm nay
    clock.now = datetime(2027, 1, 11, 20, 5, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "20:15–21:45" in last(app)
    clock.now = datetime(2027, 1, 11, 21, 50, tzinfo=TZ)
    press(app, "Bỏ lỡ", idx=-1)
    assert "Hôm nay không còn chỗ trống phù hợp" in last(app)  # khung 22:00-23:00 đã kín tới giờ ngủ
    blocks = app.store.blocks_of("deadline", dl.id)
    assert [b["status"] for b in blocks][:2] == ["done", "missed"]


def test_missed_block_rescheduled_today(env):
    app, _, _, clock = env
    dl = app.store.add_deadline("Đồ án", datetime(2027, 1, 20, 23, 0, tzinfo=TZ).isoformat(), "", ["1d"], 90)
    clock.now = datetime(2027, 1, 10, 8, 0, tzinfo=TZ)  # Chủ Nhật, rảnh cả ngày
    say(app, "/lich")
    press(app, "Duyệt")
    bid = app.store.blocks_of("deadline", dl.id)[0]["id"]
    clock.now = datetime(2027, 1, 10, 9, 0, tzinfo=TZ)
    run(app, app.timetable.block_missed(bid))
    assert "Đã xếp lại 📌 Đồ án" in last(app) and "- 09:10–10:40" in last(app)  # bây giờ + 10 phút để kịp nhắc


def test_short_and_no_effort_warnings(env):
    app, _, _, clock = env
    app.store.add_deadline("Gấp lắm", datetime(2027, 1, 10, 23, 0, tzinfo=TZ).isoformat(), "", ["1d"], 600)
    app.store.add_deadline("Chưa có giờ", datetime(2027, 1, 15, 23, 0, tzinfo=TZ).isoformat(), "", ["1d"], 0)
    say(app, "/lich")
    text = last(app)
    assert "❗ Không kịp hạn \"Gấp lắm\"" in text
    assert "ℹ️ Deadline #2 \"Chưa có giờ\" chưa có thời lượng" in text


def test_evening_proposal_once_and_morning_brief(env):
    app, _, _, clock = env
    setup_week(app)
    clock.now = datetime(2027, 1, 10, 21, 0, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "Lịch ngày mai Thứ Hai 11/01 (đề xuất)" in last(app)
    n = len(app.tg.sent)
    run(app, app.timetable.tick())
    assert len(app.tg.sent) == n
    press(app, "Duyệt")
    clock.now = datetime(2027, 1, 11, 7, 0, tzinfo=TZ)
    run(app, app.deadlines.tick())
    brief = last(app)
    assert "Hôm nay học / bận:" in brief and "Lịch làm hôm nay:" in brief and "18:30–20:00" in brief
    n = len(app.tg.sent)
    run(app, app.timetable.tick())
    assert len(app.tg.sent) == n  # đã duyệt từ tối qua: sáng không đề xuất lại


def test_plan_edit_applies_changes_and_replans(env):
    app, replies, prompts, clock = env
    dl = setup_week(app)
    say(app, "/lich mai")
    press(app, "Sửa")
    replies.append(f'<souler-effort>{{"kind": "deadline", "id": {dl.id}, "effort_min": 120}}</souler-effort>')
    say(app, "báo cáo chỉ cần 2 giờ thôi")
    assert f"deadline id={dl.id}" in prompts[-1][0]
    assert "Đã sửa: \"Báo cáo QLDA\" cần 2 giờ" in app.tg.sent[-2][1]
    assert "Tổng: 2 giờ." in last(app)


def test_skip_plan(env):
    app, _, _, _ = env
    setup_week(app)
    say(app, "/lich mai")
    press(app, "Bỏ qua")
    assert app.store.kv_get("plan_day:2027-01-11") == "skipped"
    assert app.store.blocks("approved") == []


def test_done_deadline_cancels_future_blocks(env):
    app, _, _, _ = env
    dl = setup_week(app)
    say(app, "/lich mai")
    press(app, "Duyệt")
    say(app, f"/done {dl.id}")
    assert app.store.blocks("approved") == []
