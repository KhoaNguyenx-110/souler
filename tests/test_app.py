import asyncio
import subprocess

import pytest

from souler import approvals
from souler.app import Job, Souler
from souler.claude_runner import write_claude_settings
from souler.store import CANCELLED, DONE, QUEUED, WAIT_CONTINUE, Store

OWNER = 111


class FakeTelegram:
    def __init__(self):
        self.sent = []      # (chat_id, text, markup)
        self.edits = []
        self.callbacks = []
        self._mid = 0

    async def send(self, chat_id, text, reply_markup=None):
        self._mid += 1
        self.sent.append((chat_id, text, reply_markup))
        return self._mid

    async def edit(self, chat_id, message_id, text):
        self.edits.append((message_id, text))

    async def answer_callback(self, cid, text=""):
        self.callbacks.append((cid, text))

    async def set_commands(self, cmds):
        pass

    def texts(self):
        return "\n---\n".join(t for _, t, _ in self.sent)


def msg(text, chat_id=OWNER):
    return {"update_id": 1, "message": {"chat": {"id": chat_id, "type": "private"},
                                        "from": {"id": chat_id}, "text": text}}


def cb(data, chat_id=OWNER, mid=1):
    return {"update_id": 2, "callback_query": {"id": "c1", "data": data, "from": {"id": chat_id},
                                               "message": {"message_id": mid, "chat": {"id": chat_id}, "text": "q"}}}


@pytest.fixture
def app(cfg, monkeypatch):
    write_claude_settings(cfg)
    mails = []
    cfg.gmail_address, cfg.gmail_app_password = "me@example.com", "x"
    a = Souler(cfg, FakeTelegram(), Store(cfg.db_file), mailer=lambda c, s, b: mails.append((s, b)))
    a.mails = mails
    return a


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


async def drain(app):
    while not app.queue.empty():
        await app.execute(app.queue.get_nowait())


def test_strangers_are_ignored(app, repo):
    asyncio.run(app.handle_update(msg("/task my-app làm bậy", chat_id=999)))
    asyncio.run(app.handle_update(cb("ct:1", chat_id=999)))
    assert app.tg.sent == [] and app.queue.empty()


def test_full_task_done(app, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")

    async def go():
        await app.handle_update(msg("/task my-app thêm tính năng X"))
        assert app.queue.qsize() == 1
        await drain(app)

    asyncio.run(go())
    t = app.store.get(1)
    assert t.status == DONE and t.runs == 1 and t.branch == "souler/task-1"
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "souler/task-1"
    assert "feature.txt" in git(repo, "show", "--name-only", "HEAD")
    assert git(repo, "status", "--porcelain") == ""
    last_text, last_markup = app.tg.sent[-1][1], app.tg.sent[-1][2]
    assert "XONG" in last_text and last_markup is None  # xong thì không hỏi tiếp tục
    assert last_text.startswith("🧠 fake-model\n")  # nhãn model của lượt chạy
    import json
    sent = json.loads((repo / "fake-args.json").read_text(encoding="utf-8"))
    assert sent["args"][sent["args"].index("--model") + 1] == "opus"  # task code dùng Opus
    assert "Hạn mức gói Claude" in last_text
    subject, body = app.mails[-1]
    assert "Task #1: XONG" in subject
    for section in ("BÁO CÁO CỦA CLAUDE", "TRẠNG THÁI DỰ ÁN (git)", "LƯỢT DÙNG", "feature.txt"):
        assert section in body


def test_timeout_asks_to_continue_then_resumes(app, repo, monkeypatch):
    app.cfg.task_limit_minutes = 0.05  # 3 giây
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")

    async def first():
        await app.handle_update(msg("/task my-app việc lớn"))
        await drain(app)

    asyncio.run(first())
    t = app.store.get(1)
    assert t.status == WAIT_CONTINUE
    text, markup = app.tg.sent[-1][1], app.tg.sent[-1][2]
    assert "DỪNG do hết giới hạn" in text
    assert [b["callback_data"] for b in markup["inline_keyboard"][0]] == ["ct:1", "end:1"]
    assert "LƯỢT DÙNG" in app.mails[-1][1] and "Viết hàm" in app.mails[-1][1]  # danh sách việc dở

    app.cfg.task_limit_minutes = 1
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")

    async def resume():
        await app.handle_update(cb("ct:1"))
        assert app.store.get(1).status == QUEUED
        await drain(app)

    asyncio.run(resume())
    t = app.store.get(1)
    assert t.status == DONE and t.runs == 2
    import json
    sent = json.loads((repo / "fake-args.json").read_text(encoding="utf-8"))
    assert "--resume" in sent["args"] and t.session_id in sent["args"]


def test_not_done_keeps_waiting(app, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "notdone")

    async def go():
        await app.handle_update(msg("/task my-app việc khó"))
        await drain(app)
        await app.handle_update(msg("/end 1"))

    asyncio.run(go())
    assert "CHƯA XONG" in app.mails[-1][0]
    assert app.store.get(1).status == "finished"


def test_unknown_project_and_path_tricks(app, repo):
    async def go():
        await app.handle_update(msg("/task ../Windows xoá hết"))
        await app.handle_update(msg("/task souler-data đọc mật khẩu"))
        await app.handle_update(msg("/task khong-co làm gì đó"))

    asyncio.run(go())
    assert app.queue.empty()
    assert "không chứa đường dẫn" in app.tg.texts() and "Không thấy dự án" in app.tg.texts()


def test_dirty_repo_needs_confirmation(app, repo, monkeypatch):
    (repo / "wip.txt").write_text("đang sửa dở", encoding="utf-8")

    async def go():
        await app.handle_update(msg("/task my-app việc Y"))
        assert app.queue.empty()
        token = app.tg.sent[-1][2]["inline_keyboard"][0][0]["callback_data"]
        await app.handle_update(cb(token))

    asyncio.run(go())
    assert app.queue.qsize() == 1


def test_non_git_project_offers_init(app, cfg):
    (cfg.allowed_root / "plain").mkdir()
    (cfg.allowed_root / "plain" / "a.txt").write_text("x", encoding="utf-8")

    async def go():
        await app.handle_update(msg("/task plain làm Z"))
        token = app.tg.sent[-1][2]["inline_keyboard"][0][0]["callback_data"]
        await app.handle_update(cb(token))

    asyncio.run(go())
    assert (cfg.allowed_root / "plain" / ".git").is_dir() and app.queue.qsize() == 1


def test_approval_round_trip(app, cfg):
    async def go():
        loop = asyncio.get_running_loop()
        waiter = loop.run_in_executor(None, lambda: approvals.request_and_wait(
            cfg.approvals_dir, task_id="5", mode="task", tool_name="Bash", summary="Bash: git push",
            reason="đẩy code ra ngoài", wait_s=20, poll_s=0.1))
        for _ in range(50):
            await app.check_approvals()
            if app.approval_msgs:
                break
            await asyncio.sleep(0.1)
        text, markup = app.tg.sent[-1][1], app.tg.sent[-1][2]
        assert "git push" in text
        yes = markup["inline_keyboard"][0][0]["callback_data"]
        await app.handle_update(cb(yes))
        return await waiter

    assert asyncio.run(go()) is True
    assert "ĐÃ ĐỒNG Ý" in app.tg.edits[-1][1]


def test_cancel_running_task(app, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")

    async def go():
        await app.handle_update(msg("/task my-app việc dài"))
        job = app.queue.get_nowait()
        run = asyncio.create_task(app.execute(job))
        for _ in range(100):
            if app.current:
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(1)
        await app.handle_update(msg("/cancel"))
        await run

    asyncio.run(go())
    assert app.store.get(1).status == CANCELLED
    assert "ĐÃ HUỶ" in app.mails[-1][0]


def test_usage_command_and_rate_limit_persisted(app, cfg, monkeypatch):
    import json
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "notdone")

    async def go():
        await app.handle_update(msg("/usage"))
        while app._bg:
            await asyncio.gather(*list(app._bg))
            await asyncio.sleep(0)

    asyncio.run(go())
    assert "Khung 5 giờ: đã dùng 42%, còn 58%" in app.tg.texts()
    sent = json.loads((cfg.allowed_root / "fake-args.json").read_text(encoding="utf-8"))
    assert "haiku" in sent["args"] and "--no-session-persistence" in sent["args"]
    # khởi động lại vẫn nhớ số liệu gần nhất
    again = Souler(cfg, FakeTelegram(), Store(cfg.db_file))
    assert "Khung 7 ngày: đã dùng 13%" in again.status_text()


def test_status_and_help(app, repo):
    async def go():
        await app.handle_update(msg("/help"))
        await app.handle_update(msg("/status"))
        await app.handle_update(msg("/projects"))

    asyncio.run(go())
    t = app.tg.texts()
    assert "/task <dự án>" in t and "Không có task nào đang chạy" in t and "my-app (git)" in t
