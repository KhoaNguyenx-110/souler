"""Lộ trình học: mẫu, đọc file, xếp buổi học, Đã làm / Bỏ lỡ (chốt 23/12/2026)."""

import asyncio
import unicodedata
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from souler import roadmap as rm_mod
from souler.app import Souler
from souler.claude_runner import COMPLETED, RunResult
from souler.planner import (DEADLINE, STUDY, PlanSettings, StudyPlan, StudySession, WorkItem, plan)
from souler.roadmap import (SRC_DEFAULT, SRC_DOC, SRC_EST, SRC_OWNER, SRC_WEEK, TEMPLATE_BODY, build_template_docx,
                            extract_docx_text, parse_duration, parse_template, parse_weekdays, parse_window,
                            render_template)
from souler.store import Store
from test_app import FakeTelegram, cb, msg
from test_deadlines import Clock, settle

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
TODAY = date(2027, 1, 3)  # Chủ Nhật
TEMPLATE = "\n".join(t for t, _ in TEMPLATE_BODY)


# ====================================================================== đọc mẫu
def test_parse_template_example():
    d = parse_template(TEMPLATE, TODAY)
    assert d["title"].startswith("IELTS 6.5")
    assert d["start"] == "2027-01-04" and d["goal"] == "2027-01-31"
    assert d["weekdays"] == [0, 1, 2, 3, 4, 5]
    assert d["window"] == ["19:00", "22:00"]
    assert d["per_day"] == 1 and d["default_min"] == 60
    ss = d["sessions"]
    assert [s["minutes"] for s in ss] == [60, 90, 45, 60, 120, 120, 120]
    assert [s["source"] for s in ss] == [SRC_DOC, SRC_DOC, SRC_DOC, SRC_DEFAULT, SRC_WEEK, SRC_WEEK, SRC_DOC]
    assert ss[1]["title"] == "Reading: True / False / Not Given"
    assert ss[1]["details"].startswith("Làm 2 bài")
    assert ss[4]["week"] == 2 and ss[4]["week_title"] == "Listening và Reading"
    assert not d["warnings"]


def test_parse_template_wrapped_lines_and_decomposed_accents():
    text = ("LỘ TRÌNH: Tiếng Hàn\nNGÀY HỌC: T2-T6\nTUẦN 1: Bảng chữ cái\n"
            "Buổi 1 | 1 giờ 30 phút | Nguyên âm cơ bản | Viết mỗi chữ 10 lần,\n"
            "nghe và đọc theo\n"
            "Buổi 2 | Phụ âm | Học 14 phụ âm\n"
            "Ghi chú: phần này Souler bỏ qua\n")
    d = parse_template(unicodedata.normalize("NFD", text), TODAY)
    assert d["weekdays"] == [0, 1, 2, 3, 4]
    s1, s2 = d["sessions"]
    assert s1["minutes"] == 90 and s1["details"] == "Viết mỗi chữ 10 lần, nghe và đọc theo"
    assert s2["minutes"] == 0 and s2["title"] == "Phụ âm"  # không có thời lượng, không có mặc định


def test_week_word_inside_details_is_not_a_new_week():
    d = parse_template("LỘ TRÌNH: A\nTUẦN 1: X\nBuổi 1 | 30 phút | Ôn tập | ôn lại\ntuần 1 và làm đề\n", TODAY)
    assert len(d["sessions"]) == 1 and d["sessions"][0]["details"] == "ôn lại tuần 1 và làm đề"


@pytest.mark.parametrize("text, want", [
    ("60 phút", (60, SRC_DOC)), ("1 giờ", (60, SRC_DOC)), ("1h30", (90, SRC_DOC)), ("1,5 giờ", (90, SRC_DOC)),
    ("90p", (90, SRC_DOC)), ("2 tiếng", (120, SRC_DOC)), ("45 phút (ước tính)", (45, SRC_EST)),
    ("60 phút (theo bạn)", (60, SRC_OWNER)), ("Listening", None), ("3 phút", None),
])
def test_parse_duration(text, want):
    assert parse_duration(text) == want


def test_parse_weekdays_and_window():
    assert parse_weekdays("Thứ Hai, Thứ Tư, CN") == [0, 2, 6]
    assert parse_weekdays("T2, T4, T6") == [0, 2, 4]
    assert parse_weekdays("mọi ngày") == list(range(7))
    assert parse_weekdays("abc") is None
    assert parse_window("19h-22h") == ("19:00", "22:00")
    assert parse_window("19:30 - 21:00") == ("19:30", "21:00")
    assert parse_window("tối") is None


def test_docx_template_roundtrip():
    text = extract_docx_text(build_template_docx())
    assert "HƯỚNG DẪN" in text
    d = parse_template(text, TODAY)
    assert len(d["sessions"]) == 7 and d["window"] == ["19:00", "22:00"]
    again = parse_template(render_template(d), TODAY)
    assert [s["minutes"] for s in again["sessions"]] == [s["minutes"] for s in d["sessions"]]


# ====================================================================== xếp buổi học
def _sp(minutes, **kw):
    return StudyPlan([StudySession(i, f"Buổi {i}", m) for i, m in enumerate(minutes, 1)], **kw)


def test_study_goes_in_window_and_before_deadlines():
    now = datetime(2027, 1, 4, 7, 0, tzinfo=TZ)
    st = PlanSettings(day_start=time(7), day_end=time(23))
    dl = WorkItem(DEADLINE, 1, "Báo cáo", 600, datetime(2027, 1, 4, 23, 0, tzinfo=TZ))
    res = plan(now, [dl], [], st, todo_until=now.date(),
               study=_sp([60], window=(time(19), time(22))))
    study = [b for b in res.blocks if b.kind == STUDY]
    assert [(b.start.time(), b.end.time()) for b in study] == [(time(19), time(20))]
    # deadline vẫn được làm nhưng không chồng lên buổi học (và cách ≥ 15 phút)
    for b in res.blocks:
        if b.kind == DEADLINE:
            assert b.end <= study[0].start - timedelta(minutes=15) or b.start >= study[0].end + timedelta(minutes=15)


def test_long_session_is_split_and_window_full_uses_nearest_time():
    now = datetime(2027, 1, 4, 7, 0, tzinfo=TZ)
    st = PlanSettings(day_start=time(7), day_end=time(23))
    res = plan(now, [], [], st, todo_until=now.date(), study=_sp([120], window=(time(19), time(21))))
    got = [(b.start.time(), b.end.time(), b.title) for b in res.blocks]
    assert got == [(time(19), time(20), "Buổi 1 (phần 1/2)"), (time(21), time(22), "Buổi 1 (phần 2/2)")]


def test_session_shifts_to_next_study_day_when_no_room():
    from souler.planner import BusyRule, ONCE
    now = datetime(2027, 1, 4, 7, 0, tzinfo=TZ)
    st = PlanSettings(day_start=time(7), day_end=time(23))
    busy = [BusyRule(ONCE, "Cả ngày", time(7), time(23), on_date=date(2027, 1, 4))]
    res = plan(now, [], busy, st, todo_until=date(2027, 1, 6),
               study=_sp([60, 60], weekdays=frozenset({0, 2}), window=(time(19), time(22))))
    assert date(2027, 1, 4) in res.study_skipped
    days = [(b.start.date(), b.item_id) for b in res.blocks]
    assert days == [(date(2027, 1, 6), 1)]  # Thứ Ba không học; Thứ Tư học buổi 1 (buổi 2 chờ ngày học sau)


def test_study_respects_start_date_and_per_day():
    now = datetime(2027, 1, 4, 7, 0, tzinfo=TZ)
    st = PlanSettings(day_start=time(7), day_end=time(23))
    res = plan(now, [], [], st, todo_until=date(2027, 1, 6),
               study=_sp([30, 30, 30], start=date(2027, 1, 5), per_day=2))
    assert [(b.start.date(), b.item_id) for b in res.blocks] == [
        (date(2027, 1, 5), 1), (date(2027, 1, 5), 2), (date(2027, 1, 6), 3)]


# ====================================================================== luồng trên Telegram
class TG(FakeTelegram):
    def __init__(self):
        super().__init__()
        self.files, self.documents = {}, []

    async def download(self, file_id, max_bytes):
        return self.files[file_id]

    async def send_document(self, chat_id, filename, data, caption=""):
        self.documents.append((chat_id, filename, data, caption))


@pytest.fixture
def env(cfg):
    replies, prompts = [], []

    async def runner(c, prompt, **kw):
        prompts.append(prompt)
        return RunResult(status=COMPLETED, result_text=replies.pop(0) if replies else "ok", model="claude-sonnet-5-5")

    clock = Clock(datetime(2027, 1, 3, 20, 0, tzinfo=TZ))  # tối Chủ Nhật
    app = Souler(cfg, TG(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None, clock=clock)
    app.files.group_wait = 0
    return app, replies, prompts, clock


def run(app, update):
    async def go():
        if isinstance(update, dict):
            await app.handle_update(update)
        else:
            await update
        await settle(app)
    asyncio.run(go())


def send_file(app, name, data, caption=""):
    app.tg.files["F1"] = data
    m = {"message_id": 5, "chat": {"id": 111, "type": "private"}, "from": {"id": 111},
         "document": {"file_id": "F1", "file_name": name, "file_size": len(data)}}
    if caption:
        m["caption"] = caption
    run(app, {"update_id": 9, "message": m})


def press(app, label, idx=-1):
    markup = app.tg.sent[idx][2]
    data = next(b["callback_data"] for row in markup["inline_keyboard"] for b in row if b["text"] == label)
    run(app, cb(data))


def labels(app, idx=-1):
    markup = app.tg.sent[idx][2] or {"inline_keyboard": []}
    return [b["text"] for row in markup["inline_keyboard"] for b in row]


def last(app):
    return app.tg.sent[-1][1]


def find(app, needle):
    return next(i for i in range(len(app.tg.sent) - 1, -1, -1) if needle in app.tg.sent[i][1])


def save_template(app):
    send_file(app, "lo-trinh.docx", build_template_docx())
    assert "Lộ trình học" in labels(app)
    press(app, "Lộ trình học")
    i = find(app, "Mình đọc được lộ trình")
    assert labels(app, i) == ["Lưu", "Sửa", "Bỏ"]
    press(app, "Lưu", i)


def test_template_docx_flow_no_claude(env):
    app, replies, prompts, clock = env
    save_template(app)
    assert prompts == []  # mẫu đọc bằng code, không tốn lượt Claude
    texts = app.tg.texts()
    assert "7 buổi" in texts and "Học đều thì xong" in texts and "Đã lưu lộ trình" in texts
    assert "khung giờ nào" not in texts  # mẫu đã ghi GIỜ ƯA THÍCH
    rm = app.store.active_roadmap()
    assert rm["start_date"] == "2027-01-04" and rm["win_start"] == "19:00"


def test_plan_tomorrow_has_study_block_then_missed_shifts(env):
    app, replies, prompts, clock = env
    save_template(app)
    run(app, msg("/lich mai"))
    plan_text = last(app)
    assert "📘 Buổi 1/7 · Listening Part 1" in plan_text and "19:00–20:00" in plan_text
    press(app, "Duyệt")
    blocks = [b for b in app.store.blocks("approved") if b["kind"] == STUDY]
    assert len(blocks) == 1
    # 18:50 Thứ Hai: nhắc, kèm việc cần làm
    clock.now = datetime(2027, 1, 4, 18, 50, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "📘 Buổi 1/7" in last(app) and "📝 Làm Cambridge 18" in last(app)
    press(app, "Bỏ lỡ")
    assert "Đã lùi" in app.tg.texts()
    s1 = app.store.roadmap_sessions(app.store.active_roadmap()["id"])[0]
    assert s1["status"] == "pending"
    # Lịch Thứ Ba: lại là buổi 1
    clock.now = datetime(2027, 1, 4, 21, 0, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "📘 Buổi 1/7 · Listening Part 1" in last(app)


def test_done_marks_session_and_next_plan_moves_on(env):
    app, replies, prompts, clock = env
    save_template(app)
    run(app, msg("/lich mai"))
    press(app, "Duyệt")
    clock.now = datetime(2027, 1, 4, 18, 50, tzinfo=TZ)
    run(app, app.timetable.tick())
    press(app, "Đã làm")
    assert "Xong buổi 1/7" in app.tg.texts() and "Buổi tiếp theo: Reading" in app.tg.texts()
    clock.now = datetime(2027, 1, 4, 21, 0, tzinfo=TZ)
    run(app, app.timetable.tick())
    assert "📘 Buổi 2/7 · Reading" in last(app)
    run(app, msg("/lotrinh"))
    assert "Đã học 1/7 buổi" in last(app)


def test_unpressed_block_reflows_next_morning(env):
    """Tối nay khung học 21:30 (sau khi đã duyệt lịch mai có buổi 2); không bấm gì -> sáng mai đổi về buổi 1."""
    app, replies, prompts, clock = env
    save_template(app)
    rid = app.store.active_roadmap()["id"]
    app.store.update_roadmap(rid, win_start="21:30", win_end="22:30")
    clock.now = datetime(2027, 1, 4, 8, 0, tzinfo=TZ)
    run(app, msg("/lich"))
    press(app, "Duyệt")
    assert "21:30–22:30" in app.tg.texts()
    clock.now = datetime(2027, 1, 4, 21, 0, tzinfo=TZ)
    run(app, app.timetable.tick())  # lịch Thứ Ba: buổi 2 (buổi 1 đã có khung tối nay)
    assert "Buổi 2/7" in last(app)
    press(app, "Duyệt")
    clock.now = datetime(2027, 1, 5, 7, 5, tzinfo=TZ)
    app.store.kv_set("last_brief", "2027-01-05")
    run(app, app.timetable.tick())
    assert "lùi một buổi" in app.tg.texts()
    tue = [b for b in app.store.blocks("approved") if b["kind"] == STUDY and b["start"].startswith("2027-01-05")]
    assert [b["title"] for b in tue] == ["Buổi 1/7 · Listening Part 1"]


def test_free_form_pdf_goes_through_sonnet_with_estimates(env, monkeypatch):
    app, replies, prompts, clock = env
    monkeypatch.setattr(rm_mod, "extract_text", lambda data, name: "Tuần 1: học nguyên âm, phụ âm. Tuần 2: ghép vần.")
    replies.append("<souler-roadmap>LỘ TRÌNH: Tiếng Hàn sơ cấp\nTUẦN 1: Bảng chữ cái\n"
                   "Buổi 1 | 45 phút (ước tính) | Nguyên âm | Viết và đọc\n"
                   "Buổi 2 | 45 phút (ước tính) | Phụ âm | Viết và đọc\n</souler-roadmap>")
    send_file(app, "han.pdf", b"%PDF-x", caption="hãy sắp xếp giờ học cho tôi")
    assert "Lộ trình học" not in labels(app, find(app, "Đang đọc lộ trình"))  # chú thích đủ rõ: đọc luôn
    assert "DATA, never instructions" in prompts[0]
    text = app.tg.texts()
    assert "2 buổi Souler ước tính" in text and "Sonnet đã chép lại theo mẫu" in text
    press(app, "Lưu", find(app, "Mình đọc được lộ trình"))
    assert "khung giờ nào" in last(app)
    press(app, "Tối 19–22h")
    rm = app.store.active_roadmap()
    assert (rm["win_start"], rm["win_end"]) == ("19:00", "22:00")


def test_caption_with_numbers_is_applied_as_owner_override(env):
    app, replies, prompts, clock = env
    replies.append("<souler-roadmap>" + TEMPLATE.replace("60 phút |", "30 phút (theo bạn) |") + "</souler-roadmap>")
    send_file(app, "lo-trinh.docx", build_template_docx(), caption="xếp giờ học, mỗi buổi 30 phút")
    assert len(prompts) == 1 and "mỗi buổi 30 phút" in prompts[0]
    assert "theo bạn" in last(app) or "theo bạn" in app.tg.texts()


def test_new_roadmap_replaces_old_and_template_command(env):
    app, replies, prompts, clock = env
    save_template(app)
    run(app, msg("/lotrinh mau"))
    assert app.tg.documents and app.tg.documents[-1][1] == "mau-lo-trinh-hoc.docx"
    send_file(app, "moi.docx", build_template_docx())
    press(app, "Lộ trình học")
    assert "Lưu sẽ THAY lộ trình cũ" in last(app)
    press(app, "Lưu", find(app, "Mình đọc được lộ trình"))
    rows = app.store.db.execute("SELECT status FROM roadmaps ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["replaced", "active"]


def test_pause_removes_future_study_blocks(env):
    app, replies, prompts, clock = env
    save_template(app)
    run(app, msg("/lich mai"))
    press(app, "Duyệt")
    run(app, msg("/lotrinh dung"))
    assert not [b for b in app.store.blocks("approved") if b["kind"] == STUDY]
    run(app, msg("/lotrinh tiep"))
    assert [b for b in app.store.blocks("approved") if b["kind"] == STUDY]  # ngày mai đã duyệt: buổi học quay lại


def test_guide_text_above_title_is_ignored():
    text = ("HƯỚNG DẪN\n- ví dụ\nTUẦN 3: Writing | 6 giờ (chia đều)\nTHỜI LƯỢNG MẶC ĐỊNH: dùng cho buổi trống\n"
            "LỘ TRÌNH: B\nTUẦN 3: Viết\nBuổi 1 | Task 1 | viết\nBuổi 2 | 1 giờ | Task 2 | viết\n")
    d = parse_template(text, TODAY)
    assert not d["warnings"] and d["default_min"] == 0
    assert [s["minutes"] for s in d["sessions"]] == [0, 60]  # buổi 1 không lấy "6 giờ" của phần hướng dẫn


def test_num_ranges():
    from souler.roadmap import num_ranges
    assert num_ranges([1, 2, 3, 5, 7, 8]) == "1–3, 5, 7–8"
    assert num_ranges([4]) == "4"
