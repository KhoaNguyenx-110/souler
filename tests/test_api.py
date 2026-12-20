"""Giai đoạn 7: cổng nội bộ cho app trên máy (127.0.0.1 + mã bí mật) và dữ liệu cho các trang."""

import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from souler.app import Souler
from souler.appviews import AppViews, validate_settings
from souler.claude_runner import COMPLETED, RunResult
from souler.config import load_config, set_config_values
from souler.localapi import LocalApi
from souler.store import Store

from test_app import FakeTelegram, msg
from test_deadlines import Clock, settle

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
MONDAY_14 = datetime(2026, 12, 28, 14, 4, tzinfo=TZ)  # Thứ Hai


@pytest.fixture
def env(cfg):
    replies, calls = [], []

    async def runner(c, prompt, **kw):
        calls.append({"prompt": prompt, **kw})
        nxt = replies.pop(0) if replies else "ok"
        return RunResult(status=COMPLETED, result_text=nxt, session_id=kw.get("session_id"))

    clock = Clock(MONDAY_14)
    app = Souler(cfg, FakeTelegram(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None, clock=clock)
    return app, replies, calls, clock


async def request(api, method, path, body=None, *, token=True, host=None, origin=None):
    reader, writer = await asyncio.open_connection("127.0.0.1", api.port)
    data = json.dumps(body).encode() if body is not None else b""
    head = [f"{method} {path} HTTP/1.1", f"Host: {host or f'127.0.0.1:{api.port}'}",
            f"Content-Length: {len(data)}", "Content-Type: application/json"]
    if token:
        head.append(f"Authorization: Bearer {api.token if token is True else token}")
    if origin:
        head.append(f"Origin: {origin}")
    writer.write(("\r\n".join(head) + "\r\n\r\n").encode() + data)
    await writer.drain()
    raw = await reader.read()
    writer.close()
    status = int(raw.split(b" ", 2)[1])
    return status, json.loads(raw.split(b"\r\n\r\n", 1)[1].decode("utf-8"))


def run_api(app, scenario):
    async def go():
        api = LocalApi(app)
        await api.start()
        try:
            return await scenario(api)
        finally:
            api.server.close()
            await api.server.wait_closed()
            api.remove_file()
    return asyncio.run(go())


# ---------------------------------------------------------------- an toàn
def test_api_file_has_port_and_token_and_is_removed(env):
    app, *_ = env

    async def scenario(api):
        data = json.loads(app.cfg.api_file.read_text(encoding="utf-8"))
        assert data["port"] == api.port and data["token"] == api.token and len(api.token) >= 40
        return api

    run_api(app, scenario)
    assert not app.cfg.api_file.exists()


def test_requests_without_valid_token_host_or_with_origin_are_refused(env):
    app, *_ = env

    async def scenario(api):
        return [await request(api, "GET", "/api/ping", token=False),
                await request(api, "GET", "/api/ping", token="sai"),
                await request(api, "GET", "/api/ping", host="evil.example:80"),
                await request(api, "GET", "/api/ping", origin="https://evil.example"),
                await request(api, "GET", "/api/ping"),
                await request(api, "GET", "/api/khong-co"),
                await request(api, "DELETE", "/api/today")]

    res = run_api(app, scenario)
    assert [s for s, _ in res] == [401, 401, 403, 403, 200, 404, 405]
    assert res[4][1] == {"ok": True, "version": 1}


def test_api_listens_only_on_localhost(env):
    app, *_ = env

    async def scenario(api):
        return api.server.sockets[0].getsockname()[0]

    assert run_api(app, scenario) == "127.0.0.1"


# ---------------------------------------------------------------- hỏi đáp dùng chung với Telegram
def test_chat_from_app_returns_reply_and_does_not_message_telegram(env):
    app, replies, calls, _ = env
    replies.append("Chào bạn, mình đây.")

    async def scenario(api):
        st, body = await request(api, "POST", "/api/chat", {"text": "chào"})
        hist = await request(api, "GET", "/api/chat")
        return st, body, hist

    st, body, (_, hist) = run_api(app, scenario)
    assert st == 200 and body["messages"][0]["text"] == "Chào bạn, mình đây."
    assert body["messages"][0]["by"].endswith("Sonnet") or "🧠" in body["messages"][0]["by"]
    assert app.tg.sent == []
    assert [(t["role"], t["via"]) for t in hist["turns"]] == [("owner", "app"), ("souler", "app")]
    assert hist["conversation"]["turns"] == 1 and hist["conversation"]["status"] == "open"


def test_new_conversation_from_app_tells_telegram_and_past_can_be_viewed(env):
    app, replies, calls, _ = env
    replies.append("Đáp 1")

    async def scenario(api):
        await request(api, "POST", "/api/chat", {"text": "hỏi 1"})
        cid = (await request(api, "GET", "/api/chat"))[1]["conversation"]["id"]
        new = await request(api, "POST", "/api/chat/new")
        again = await request(api, "POST", "/api/chat/new")
        hist = (await request(api, "GET", "/api/chat"))[1]
        past = await request(api, "GET", f"/api/chats/{cid}")
        missing = await request(api, "GET", "/api/chats/999")
        return new, again, hist, past, missing

    new, again, hist, past, missing = run_api(app, scenario)
    assert new[1] == {"started": True} and again[1] == {"started": False}
    assert len(app.tg.sent) == 1 and "Cuộc trò chuyện mới (bắt đầu trên máy)" in app.tg.sent[0][1]
    assert hist["conversation"] is None and hist["turns"] == []
    assert [c["title"] for c in hist["past"]] == ["hỏi 1"] and hist["past"][0]["summarizing"] is True
    assert past[0] == 200 and [t["text"] for t in past[1]["turns"]] == ["hỏi 1", "Đáp 1"]
    assert missing[0] == 404


def test_app_and_telegram_share_one_conversation(env):
    app, replies, calls, _ = env
    replies += ["Câu trả lời 1", "Câu trả lời 2"]

    async def tele():
        await app.handle_update(msg("hỏi qua Telegram"))
        await settle(app)
    asyncio.run(tele())

    async def scenario(api):
        await request(api, "POST", "/api/chat", {"text": "hỏi tiếp trên máy"})
        return (await request(api, "GET", "/api/chat"))[1]

    hist = run_api(app, scenario)
    assert calls[1]["resume"] is True and calls[1]["session_id"] == calls[0]["session_id"]
    assert [t["via"] for t in hist["turns"]] == ["telegram", "telegram", "app", "app"]


def test_deadline_proposal_from_app_has_card_and_buttons_then_saves(env):
    app, replies, _, _ = env
    replies.append('<souler-deadline>{"title": "Đồ án Android", "due": "2027-01-01T23:59", "notes": "", '
                   '"effort_min": 360, "assumption": ""}</souler-deadline>')

    async def scenario(api):
        _, body = await request(api, "POST", "/api/chat", {"text": "thứ 6 nộp đồ án, cần 6 tiếng"})
        m = body["messages"][0]
        save = next(b["data"] for b in m["buttons"] if b["label"] == "Lưu")
        _, saved = await request(api, "POST", "/api/callback", {"data": save})
        _, dls = await request(api, "GET", "/api/deadlines")
        return m, saved, dls

    m, saved, dls = run_api(app, scenario)
    assert m["card"]["type"] == "deadline" and m["card"]["title"] == "Đồ án Android"
    assert m["card"]["effort_min"] == 360 and m["card"]["offsets"] == ["4 ngày", "2 ngày", "1 ngày", "5 giờ"]
    assert [b["label"] for b in m["buttons"]] == ["Lưu", "Sửa", "Bỏ"]
    assert "Đã lưu" in saved["messages"][0]["text"]
    assert [d["title"] for d in dls["items"]] == ["Đồ án Android"]
    assert dls["items"][0]["state"] == "unscheduled" and dls["items"][0]["left"]
    assert app.tg.sent == []  # không có tin nào lọt sang Telegram


def test_bad_callback_data_is_refused(env):
    app, *_ = env

    async def scenario(api):
        return await request(api, "POST", "/api/callback", {"data": "x" * 300})

    assert run_api(app, scenario)[0] == 400


# ---------------------------------------------------------------- deadline: sửa, xong, xoá
def test_deadline_edit_done_delete(env):
    app, *_ = env
    dl = app.store.add_deadline("Báo cáo", (MONDAY_14 + timedelta(days=6)).isoformat(), "", ["4d", "1d"], 90)

    async def scenario(api):
        bad = await request(api, "PATCH", f"/api/deadlines/{dl.id}", {"title": "", "due": "2027-01-03T20:00",
                                                                      "offsets": ["1d"]})
        ok = await request(api, "PATCH", f"/api/deadlines/{dl.id}",
                           {"title": "Báo cáo thực tập tuần 1", "due": "2027-01-03T20:00", "effort_min": 120,
                            "notes": "Gửi mentor", "offsets": ["2d", "5h", "1d"]})
        done = await request(api, "POST", f"/api/deadlines/{dl.id}/done")
        again = await request(api, "PATCH", f"/api/deadlines/{dl.id}",
                              {"title": "x", "due": "2027-01-03T20:00", "offsets": ["1d"]})
        return bad, ok, done, again

    bad, ok, done, again = run_api(app, scenario)
    assert bad[0] == 400
    assert ok[0] == 200 and ok[1]["deadline"]["offsets"] == ["2d", "1d", "5h"]
    got = app.store.get_deadline(dl.id)
    assert got.title == "Báo cáo thực tập tuần 1" and got.effort_min == 120 and got.notes == "Gửi mentor"
    assert got.due_dt == datetime(2027, 1, 3, 20, 0, tzinfo=TZ)
    assert "Đã đánh dấu xong" in done[1]["messages"][0]["text"]
    assert again[0] == 404
    assert app.tg.sent == []


# ---------------------------------------------------------------- Hôm nay & Lịch tuần
def _seed_week(app):
    app.store.add_busy("class", "Cơ sở dữ liệu", "13:00", "15:15", weekday=0, room="A1-204")
    app.store.add_busy("class", "Mạng máy tính", "09:30", "11:45", weekday=1)
    app.store.add_deadline("Bài tập CSDL chương 3", datetime(2026, 12, 30, 17, 0, tzinfo=TZ).isoformat(), "",
                           ["4d", "2d", "1d", "5h"], 120)


def test_today_shows_current_class_next_item_and_suggestion(env):
    app, *_ = env
    _seed_week(app)

    async def scenario(api):
        return (await request(api, "GET", "/api/today"))[1]

    t = run_api(app, scenario)
    assert t["focus"]["mode"] == "now" and t["focus"]["item"]["title"] == "Cơ sở dữ liệu"
    assert t["focus"]["remaining_min"] == 71 and 0 < t["focus"]["progress"] < 1
    assert t["date_label"] == "Thứ Hai, 28 tháng 12"
    nxt = t["next"]
    assert nxt and nxt["status"] == "projected" and nxt["title"] == "Bài tập CSDL chương 3"
    dl = t["deadlines"][0]
    assert dl["title"] == "Bài tập CSDL chương 3" and dl["state"] == "unscheduled" and dl["warn"] is True
    assert t["suggestion"] and "Bài tập CSDL chương 3" in t["suggestion"]["text"]


def test_week_has_seven_days_projection_and_deadline_marks(env):
    app, *_ = env
    _seed_week(app)

    async def scenario(api):
        return (await request(api, "GET", "/api/week?start=2026-12-30"))[1]

    w = run_api(app, scenario)
    assert w["start"] == "2026-12-28" and w["range"] == "28/12 – 03/01" and len(w["days"]) == 7
    mon, tue, wed = w["days"][:3]
    assert mon["is_today"] and [x["title"] for x in mon["items"] if x["type"] == "class"] == ["Cơ sở dữ liệu"]
    assert [x["type"] for x in tue["items"]][0] == "class"
    assert wed["deadlines"][0]["time"] == "17:00"
    projected = sum(x["minutes"] for d in w["days"] for x in d["items"] if x["status"] == "projected")
    assert projected == 120 and w["projected_min"] == 120  # không đếm trùng giữa các ngày


def test_approved_today_is_not_used_by_the_projection(env):
    app, *_ = env
    _seed_week(app)
    app.store.kv_set("plan_day:2026-12-28", "approved")
    w = AppViews(app).week()
    mon, tue = w["days"][0], w["days"][1]
    assert not [x for x in mon["items"] if x["status"] == "projected"]
    projected = [x for d in w["days"] for x in d["items"] if x["status"] == "projected"]
    assert sum(x["minutes"] for x in projected) == 120  # đủ 2 giờ, không bị "ăn" mất phần của hôm nay
    assert projected[0]["start"].startswith("2026-12-29")


def test_block_done_from_app(env):
    app, *_ = env
    dl = app.store.add_deadline("Đồ án", (MONDAY_14 + timedelta(days=4)).isoformat(), "", ["1d"], 180)
    bid = app.store.add_block("deadline", dl.id, "Đồ án", (MONDAY_14 - timedelta(hours=4)).isoformat(),
                              (MONDAY_14 - timedelta(hours=3)).isoformat())

    async def scenario(api):
        return await request(api, "POST", f"/api/blocks/{bid}/done")

    st, body = run_api(app, scenario)
    assert st == 200 and "Đã làm 1 giờ / 3 giờ" in body["messages"][0]["text"]
    assert app.store.get_block(bid)["status"] == "done" and app.tg.sent == []


# ---------------------------------------------------------------- cài đặt
def test_settings_validation():
    values, toml, errors = validate_settings({"plan_time": "21:5", "quiet_hours": "23:00-07:00",
                                              "reminder_offsets": ["5h", "4d", "1d"], "suggestions": False,
                                              "chat_model": "haiku", "daily_max_minutes": 180})
    assert errors == ["Gửi lịch ngày mai: cần dạng giờ HH:MM, ví dụ 21:00"]
    assert values["reminder_offsets"] == ["4d", "1d", "5h"] and toml["suggestions"] == "false"
    _, _, errs = validate_settings({"model": "gpt", "break_minutes": 999, "allowed_root": "C:\\",
                                    "reminder_offsets": ["1d"] * 0})
    assert len(errs) == 4


def test_settings_put_writes_config_keeps_comments_and_applies_live(env):
    app, *_ = env
    app.cfg.config_file.write_text("# đầu file\nplan_time = '21:00'            # gửi lịch ngày mai\n"
                                   "quiet_hours = '23:00-07:00'\nsuggestions = true\n", encoding="utf-8")

    async def scenario(api):
        bad = await request(api, "PUT", "/api/settings", {"values": {"plan_time": "25:00"}})
        ok = await request(api, "PUT", "/api/settings", {"values": {
            "plan_time": "20:30", "quiet_hours": "23:30-06:30", "suggestions": False, "chat_model": "haiku"}})
        return bad, ok

    bad, ok = run_api(app, scenario)
    assert bad[0] == 400 and "HH:MM" in bad[1]["error"]
    assert ok[1]["values"]["plan_time"] == "20:30" and app.cfg.suggestions is False
    text = app.cfg.config_file.read_text(encoding="utf-8")
    assert "plan_time = '20:30'            # gửi lịch ngày mai" in text and text.startswith("# đầu file")
    assert "chat_model = 'haiku'" in text
    assert app.deadlines.quiet.start.hour == 23 and app.deadlines.quiet.start.minute == 30
    again = load_config(app.cfg.data_dir)
    assert again.plan_time == "20:30" and again.suggestions is False and again.chat_model == "haiku"


def test_set_config_values_appends_missing_keys(cfg):
    set_config_values(cfg, {"keep_awake_on_ac": "false"})
    assert load_config(cfg.data_dir).keep_awake_on_ac is False


# ---------------------------------------------------------------- xoá cuộc trò chuyện (hết dấu vết)
def test_delete_conversation_removes_everything_but_only_its_own_files(env, tmp_path):
    import os
    import uuid as _uuid
    app, replies, calls, _ = env
    sid_a, sid_other = str(_uuid.uuid4()), str(_uuid.uuid4())
    proj = tmp_path / "claude-home" / "projects" / "d--Souler"
    proj.mkdir(parents=True)
    (proj / f"{sid_a}.jsonl").write_text("x" * 1000, encoding="utf-8")
    (proj / sid_a).mkdir()
    (proj / sid_a / "tool.txt").write_text("y" * 10, encoding="utf-8")
    (proj / f"{sid_other}.jsonl").write_text("phiên khác (ví dụ phiên Claude Code của chủ)", encoding="utf-8")
    log = app.cfg.logs_dir / "chat.jsonl"
    log.write_text(f'{{"session_id":"{sid_a}"}}\n{{"session_id":"{sid_other}"}}\n', encoding="utf-8")
    c = app.store.create_conversation()
    app.store.update_conversation(c["id"], session_id=sid_a, summary="Tóm tắt A", title="A")
    app.memory.record(sid_a, "hỏi A", "đáp A", conv_id=c["id"])
    app.store.close_conversation(c["id"], via="app")
    c2 = app.store.create_conversation()
    app.memory.record("s2", "hỏi B", "đáp B", conv_id=c2["id"])
    app.store.close_conversation(c2["id"], via="app")
    opened = app.store.create_conversation()
    app.memory.record("s3", "đang hỏi", "đang đáp", conv_id=opened["id"])
    assert "Tóm tắt A" in app.memory.chat_prompt()

    async def scenario(api):
        refuse = await request(api, "DELETE", f"/api/chats/{opened['id']}")
        one = await request(api, "DELETE", f"/api/chats/{c['id']}")
        gone = await request(api, "DELETE", f"/api/chats/{c['id']}")
        rest = await request(api, "DELETE", "/api/chats")
        return refuse, one, gone, rest

    refuse, one, gone, rest = run_api(app, scenario)
    assert refuse[0] == 400 and app.store.conversation(opened["id"]) is not None
    assert one[1]["deleted"] == 1 and one[1]["freed_bytes"] >= 1010
    assert not (proj / f"{sid_a}.jsonl").exists() and not (proj / sid_a).exists()
    assert (proj / f"{sid_other}.jsonl").exists()
    assert sid_a not in log.read_text(encoding="utf-8") and sid_other in log.read_text(encoding="utf-8")
    assert app.store.conversation(c["id"]) is None and app.store.conv_turns(c["id"]) == []
    assert "Tóm tắt A" not in app.memory.chat_prompt()
    assert gone[0] == 404 and rest[1]["deleted"] == 1
    assert app.store.closed_conversations() == [] and app.store.open_conversation()["id"] == opened["id"]
    assert os.listdir(proj) == [f"{sid_other}.jsonl"]


def test_one_off_claude_calls_do_not_keep_session_files(env):
    app, replies, calls, _ = env
    replies.append('<souler-deadline>{"title": "X", "due": "2027-01-01T10:00"}</souler-deadline>')

    async def go():
        await app.deadlines.command("mai nộp X")
        await app.timetable.ask_claude("hỏi")
    asyncio.run(go())
    assert [c.get("persist_session") for c in calls] == [False, False]


def test_usage_refresh_from_app(env):
    app, replies, calls, _ = env
    rl = {"unifiedWindows": {"five_hour": {"utilization": 0.71, "resetsAt": 1797793800}}}

    async def runner(c, prompt, **kw):
        calls.append({"prompt": prompt, **kw})
        return RunResult(status=COMPLETED, result_text="ok", session_id=kw.get("session_id"), rate_limit=rl)
    app.runner = runner

    async def scenario(api):
        return await request(api, "POST", "/api/usage")

    st, body = run_api(app, scenario)
    assert st == 200 and body["rate_five_hour_pct"] == 71 and body["rate_five_hour_resets_at"] == 1797793800
    assert body["rate_at"] and calls[-1]["model"] == "haiku" and calls[-1]["persist_session"] is False
    assert app.tg.sent == []
