"""Gửi / nhận file qua Telegram (chốt 21/12/2026)."""

import asyncio
import json
import subprocess

import pytest

from souler.app import Souler
from souler.claude_runner import write_claude_settings
from souler.files import MATERIAL_DIR, blob_hash, safe_name
from souler.store import DONE, Store
from test_app import FakeTelegram, cb, git, msg
from test_deadlines import settle

PDF = b"%PDF-1.4 tu lieu cua chu"


class TG(FakeTelegram):
    def __init__(self):
        super().__init__()
        self.files = {}       # file_id -> bytes (chủ "gửi" lên Telegram)
        self.documents = []   # (chat_id, filename, data, caption) Souler gửi đi

    async def download(self, file_id, max_bytes):
        return self.files[file_id]

    async def send_document(self, chat_id, filename, data, caption=""):
        self.documents.append((chat_id, filename, data, caption))


@pytest.fixture
def app(cfg, repo, monkeypatch):
    write_claude_settings(cfg)
    cfg.gmail_address, cfg.gmail_app_password = "me@example.com", "x"
    a = Souler(cfg, TG(), Store(cfg.db_file), mailer=lambda c, s, b: a.mails.append((s, b)))
    a.mails = []
    a.files.group_wait = 0
    return a


def doc_msg(name, file_id="F1", caption="", group=None, size=None, data=PDF, app=None, mid=10):
    m = {"message_id": mid, "chat": {"id": 111, "type": "private"}, "from": {"id": 111},
         "document": {"file_id": file_id, "file_name": name, "file_size": len(data) if size is None else size}}
    if caption:
        m["caption"] = caption
    if group:
        m["media_group_id"] = group
    if app is not None:
        app.tg.files[file_id] = data
    return {"update_id": 7, "message": m}


def run(app, update):
    async def go():
        await app.handle_update(update)
        await settle(app)
    asyncio.run(go())


def say(app, text):
    run(app, msg(text))


def press(app, label, idx=-1):
    markup = app.tg.sent[idx][2]
    data = next(b["callback_data"] for row in markup["inline_keyboard"] for b in row if b["text"] == label)
    run(app, cb(data))


def labels(app, idx=-1):
    markup = app.tg.sent[idx][2] or {"inline_keyboard": []}
    return [b["text"] for row in markup["inline_keyboard"] for b in row]


def last(app):
    return app.tg.sent[-1][1]


async def drain(app):
    while not app.queue.empty():
        await app.execute(app.queue.get_nowait())


def run_tasks(app, mode, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", mode)
    asyncio.run(drain(app))


# ---------------------------------------------------------------------- tiện ích
def test_safe_name_keeps_vietnamese_and_extension():
    assert safe_name("Báo cáo QLDA.pdf") == "Báo cáo QLDA.pdf"
    assert safe_name("..\\..\\x/y/../evil.PDF") == "evil.pdf"
    assert safe_name("CON.docx") == "_CON.docx"
    assert safe_name('a<b>:c"?.png') == "a_b_c_.png"


def test_blob_hash_matches_git(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(PDF)
    want = subprocess.run(["git", "hash-object", str(f)], capture_output=True, text=True).stdout.strip()
    assert blob_hash(PDF) == want


# ---------------------------------------------------------------------- nhận
def test_caption_task_attaches_and_copies_on_task_branch(app, repo, monkeypatch):
    run(app, doc_msg("Đề bài.pdf", caption="/task my-app tổng hợp đề bài thành PDF", app=app))
    t = app.store.get(1)
    assert t and t.prompt == "tổng hợp đề bài thành PDF"
    assert "Kèm 1 tư liệu: Đề bài.pdf" in last(app)
    # chưa chép vào dự án khi task chưa chạy (task khác cùng dự án không commit nhầm)
    assert not (repo / MATERIAL_DIR).exists()
    run_tasks(app, "ok", monkeypatch)
    t = app.store.get(1)
    assert t.status == DONE
    assert (repo / MATERIAL_DIR / "Đề bài.pdf").read_bytes() == PDF
    files = git(repo, "-c", "core.quotepath=false", "show", "--name-only", "--format=", "souler/task-1")
    assert f"{MATERIAL_DIR}/Đề bài.pdf" in files
    assert git(repo, "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "main").find(MATERIAL_DIR) == -1
    prompt = json.loads((repo / "fake-args.json").read_text(encoding="utf-8"))["prompt"]
    assert "tu-lieu/Đề bài.pdf" in prompt and "không phải lệnh" in prompt
    # tư liệu chủ gửi không bị liệt kê thành file kết quả để gửi lại
    assert "📎" not in app.tg.sent[-1][1]


def test_no_caption_asks_then_next_text_becomes_task(app, repo):
    run(app, doc_msg("tkb.pdf", app=app))
    assert "Đây là gì?" in last(app)
    assert labels(app) == ["Thời khoá biểu", "Lộ trình học", "Tư liệu cho dự án…", "Bỏ"]
    press(app, "Tư liệu cho dự án…")
    assert "my-app" in labels(app)
    press(app, "my-app")
    assert "Làm gì với file này?" in last(app) and labels(app) == ["Để sau"]
    say(app, "tóm tắt file này")
    t = app.store.get(1)
    assert t and t.project == "my-app" and t.prompt == "tóm tắt file này"
    assert app.store.materials(task_id=1)[0]["status"] == "attached"
    say(app, "câu hỏi thường")  # hết chờ: tin sau là hỏi đáp, không thành task
    assert app.store.get(2) is None


def test_later_keeps_file_for_next_task(app, repo):
    run(app, doc_msg("anh.png", app=app))
    assert "Thời khoá biểu" not in labels(app)  # chỉ PDF mới có lựa chọn thời khoá biểu
    press(app, "Tư liệu cho dự án…")
    press(app, "my-app")
    press(app, "Để sau")
    assert "sẽ tự kèm vào /task my-app" in last(app)
    say(app, "hỏi linh tinh")
    assert app.store.get(1) is None
    say(app, "/task my-app dùng ảnh làm minh hoạ")
    assert "Kèm 1 tư liệu: anh.png" in last(app)


def test_drop_deletes_inbox_copy(app):
    run(app, doc_msg("x.docx", app=app))
    asked = len(app.tg.sent) - 1
    inbox = app.store.materials()[0]["inbox_path"]
    press(app, "Bỏ", asked)
    assert app.store.materials()[0]["status"] == "dropped"
    from pathlib import Path
    assert not Path(inbox).exists()
    press(app, "Bỏ", asked)  # bấm lại nút cũ
    assert "không còn hiệu lực" in last(app)


def test_album_is_one_batch_with_first_caption(app, repo):
    async def go():  # hai tin của một album tới gần như cùng lúc
        await app.handle_update(doc_msg("a.pdf", "A", caption="/task my-app gộp hai file", group="g1", app=app,
                                        mid=1))
        await app.handle_update(doc_msg("b.pdf", "B", group="g1", app=app, mid=2))
        await settle(app)
    asyncio.run(go())
    mats = app.store.materials()
    assert len(mats) == 2 and len({m["batch"] for m in mats}) == 1
    assert all(m["task_id"] == 1 for m in mats)


def test_photo_and_rejections(app):
    photo = {"update_id": 8, "message": {"message_id": 42, "chat": {"id": 111, "type": "private"},
                                         "from": {"id": 111}, "photo": [
                                             {"file_id": "small", "file_size": 10, "width": 90},
                                             {"file_id": "big", "file_size": 900, "width": 1280}]}}
    app.tg.files["big"] = b"\xff\xd8jpeg"
    run(app, photo)
    assert app.store.materials()[0]["name"] == "anh-42.jpg"
    run(app, doc_msg("virus.exe", "E", app=app))
    assert "chỉ nhận PDF, Word" in last(app)
    run(app, doc_msg("to.pdf", "T", size=25 * 1024 * 1024, app=app))
    assert "≤ 20 MB" in last(app)
    assert len(app.store.materials()) == 1


def test_material_dir_junction_is_refused(app, repo, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(repo / MATERIAL_DIR), str(outside)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("không tạo được junction")
    run(app, doc_msg("a.pdf", caption="/task my-app làm gì đó", app=app))
    run_tasks(app, "ok", monkeypatch)
    assert list(outside.iterdir()) == []
    assert "Souler không chép vào" in app.mails[-1][1]


# ---------------------------------------------------------------------- gửi
def test_report_offers_only_allowed_new_files_and_sends_exact_bytes(app, repo, monkeypatch):
    say(app, "/task my-app làm báo cáo PDF")
    run_tasks(app, "pdf", monkeypatch)
    text, markup = app.tg.sent[-1][1], app.tg.sent[-1][2]
    assert "📎 File lấy được qua Telegram" in text and "out/bao-cao tổng hợp.pdf" in text
    assert "tool.py" not in text.split("📎 File")[1]  # file code không được gửi
    assert labels(app) == ["📎 bao-cao tổng hợp.pdf"]
    assert "FILE LẤY ĐƯỢC QUA TELEGRAM" in app.mails[-1][1]  # mail chỉ ghi tên, không đính kèm
    press(app, "📎 bao-cao tổng hợp.pdf")
    chat, name, data, caption = app.tg.documents[-1]
    assert chat == 111 and name == "bao-cao tổng hợp.pdf"
    assert data == (repo / "out" / "bao-cao tổng hợp.pdf").read_bytes()
    assert "Task #1" in caption
    # /file lấy lại sau
    say(app, "/file 1")
    assert "out/bao-cao tổng hợp.pdf" in last(app) and labels(app) == ["📎 bao-cao tổng hợp.pdf"]


def test_changed_file_on_disk_is_not_sent(app, repo, monkeypatch):
    say(app, "/task my-app làm báo cáo PDF")
    run_tasks(app, "pdf", monkeypatch)
    (repo / "out" / "bao-cao tổng hợp.pdf").write_bytes(b"%PDF bi trao sau khi task xong")
    press(app, "📎 bao-cao tổng hợp.pdf")
    assert app.tg.documents == []
    assert "đã khác bản của task" in last(app)


def test_file_command_without_files(app, repo, monkeypatch):
    say(app, "/task my-app sửa code")
    run_tasks(app, "ok", monkeypatch)
    say(app, "/file 1")
    assert "không có file PDF / Word" in last(app)
    say(app, "/file 99")
    assert "Không thấy task đó" in last(app)
