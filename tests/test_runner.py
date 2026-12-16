import asyncio
import json
import uuid

from souler.claude_runner import CANCELLED, COMPLETED, ERROR, TIMEOUT, run_claude, write_claude_settings


def run(cfg, repo, mode, monkeypatch, **kw):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", mode)
    write_claude_settings(cfg)
    return asyncio.run(run_claude(cfg, kw.pop("prompt", "làm việc A"), cwd=repo, session_id=str(uuid.uuid4()),
                                  system_prompt="SYS", time_limit_s=kw.pop("limit", 30), **kw))


def test_completed_parses_stream(cfg, repo, monkeypatch):
    r = run(cfg, repo, "ok", monkeypatch, log_file=cfg.logs_dir / "t.jsonl")
    assert r.status == COMPLETED and not r.is_error
    assert "TRẠNG THÁI: XONG" in r.result_text
    assert r.rate_limit["rateLimitType"] == "five_hour"
    assert r.usage.input_tokens == 1000 and r.usage.output_tokens == 200 and r.usage.cost_usd == 0.12
    assert r.num_turns == 3 and r.tool_calls == 1 and r.todos
    assert (cfg.logs_dir / "t.jsonl").read_text(encoding="utf-8").count("\n") >= 4
    # Prompt đi qua stdin, không nằm trên dòng lệnh
    sent = json.loads((repo / "fake-args.json").read_text(encoding="utf-8"))
    assert sent["prompt"] == "làm việc A" and "làm việc A" not in sent["args"]
    assert "--permission-mode" in sent["args"] and "dontAsk" in sent["args"]


def test_prompt_with_shell_metacharacters_is_inert(cfg, repo, monkeypatch):
    evil = 'x" & echo PWNED > pwned.txt & "'
    r = run(cfg, repo, "ok", monkeypatch, prompt=evil)
    assert r.status == COMPLETED
    assert not (repo / "pwned.txt").exists()


def test_timeout_kills_and_keeps_partial(cfg, repo, monkeypatch):
    r = run(cfg, repo, "slow", monkeypatch, limit=3)
    assert r.status == TIMEOUT
    assert r.duration_s < 30
    assert r.last_texts == ["Mình bắt đầu làm."]
    assert r.usage.input_tokens == 100  # cộng dồn từ tin nhắn khi không có kết quả cuối
    assert r.rate_limit


def test_cancel(cfg, repo, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")
    write_claude_settings(cfg)

    async def go():
        ev = asyncio.Event()
        asyncio.get_running_loop().call_later(2, ev.set)
        return await run_claude(cfg, "x", cwd=repo, session_id=str(uuid.uuid4()), time_limit_s=60, cancel_event=ev)

    r = asyncio.run(go())
    assert r.status == CANCELLED and r.duration_s < 30


def test_crash_reports_error(cfg, repo, monkeypatch):
    r = run(cfg, repo, "crash", monkeypatch)
    assert r.status == ERROR and "boom" in r.error


def test_settings_file_points_hook_at_souler(cfg):
    path = write_claude_settings(cfg)
    s = json.loads(path.read_text(encoding="utf-8"))
    h = s["hooks"]["PreToolUse"][0]
    assert h["matcher"] == "*" and "-m souler.hook" in h["hooks"][0]["command"]
    assert h["hooks"][0]["timeout"] >= cfg.approval_wait_minutes * 60
