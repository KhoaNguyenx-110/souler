"""Giai đoạn 5: tài khoản Windows riêng cho /task (phần kiểm được mà không cần tài khoản thật)."""

import asyncio
import json
import subprocess
import sys
import uuid

import pytest

from souler import agent, approvals, gitops, policy
from souler.agent import Layout
from souler.app import Souler
from souler.claude_runner import COMPLETED, run_claude, write_claude_settings
from souler.config import load_config
from souler.store import Store

from test_app import FakeTelegram, cb, msg


# ---------------------------------------------------------------- cấu hình
def test_task_account_read_from_config(cfg):
    assert load_config().task_account == ""
    with open(cfg.config_file, "a", encoding="utf-8") as f:
        f.write("task_account = 'souler-agent'\n")
    assert load_config().task_account == "souler-agent"
    assert agent.enabled(load_config())


def test_settings_keep_hook_on_and_isolated(cfg):
    s = agent.claude_settings(cfg)
    assert s["disableAllHooks"] is False
    cmd = s["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert " -I -m souler.hook" in cmd
    written = json.loads(write_claude_settings(cfg).read_text(encoding="utf-8"))
    assert written["disableAllHooks"] is False


def test_prepare_files_layout(cfg, monkeypatch):
    monkeypatch.setattr(agent, "sync_binaries", lambda lay: [])
    agent.prepare_files(cfg)
    lay = Layout.of(cfg)
    assert lay.root == cfg.allowed_root / ".souler-agent"
    for d in (lay.req_dir, lay.ans_dir, lay.claude_config, lay.tmp):
        assert d.is_dir()
    hc = json.loads(lay.hook_config.read_text(encoding="utf-8"))
    assert hc["data_dir"] == str(cfg.data_dir) and hc["req_dir"] == str(lay.req_dir)
    assert hc["ans_dir"] == str(lay.ans_dir)
    assert "directory = *" in lay.gitconfig.read_text(encoding="utf-8")
    # thư mục bắt đầu bằng dấu chấm: không hiện trong danh sách dự án
    app = Souler(cfg, FakeTelegram(), Store(cfg.db_file))
    assert ".souler-agent" not in app.list_projects()


def test_sync_binaries_copies_only_when_changed(tmp_path, monkeypatch):
    src = tmp_path / "src" / "claude.exe"
    src.parent.mkdir()
    src.write_bytes(b"v1")
    monkeypatch.setattr(agent, "find_claude_exe", lambda: src)
    monkeypatch.setattr(agent.shutil, "which", lambda name: None)
    lay = Layout(tmp_path / "agent")
    assert agent.sync_binaries(lay) == ["đã cập nhật claude.exe"]
    assert agent.sync_binaries(lay) == []
    src.write_bytes(b"v2-longer")
    assert agent.sync_binaries(lay) == ["đã cập nhật claude.exe"]
    assert lay.claude_exe.read_bytes() == b"v2-longer"


def test_gitconfig_has_no_credentials():
    text = agent.gitconfig_text({"user.name": "Khoa", "user.email": "k@example.com", "core.autocrlf": "true"})
    assert "name = Khoa" in text and "autocrlf = true" in text and "credential" not in text


# ---------------------------------------------------------------- môi trường
def test_agent_env_merges_case_insensitively(cfg):
    lay = Layout.of(cfg)
    base = {"Path": r"C:\Windows\system32", "TEMP": r"C:\Users\souler-agent\AppData\Local\Temp",
            "USERPROFILE": r"C:\Users\souler-agent"}
    env = agent.agent_env(cfg, lay, base, "sk-ant-oat01-x", {"SOULER_TASK_ID": "3"})
    paths = [k for k in env if k.upper() == "PATH"]
    assert paths == ["PATH"] and env["PATH"].startswith(str(lay.bin) + ";")
    assert env["TEMP"] == env["TMP"] == str(lay.tmp)
    assert env["CLAUDE_CONFIG_DIR"] == str(lay.claude_config)
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-x"
    assert env["SOULER_HOOK_CONFIG"] == str(lay.hook_config)
    assert env["GIT_CONFIG_GLOBAL"] == str(lay.gitconfig)
    assert env["DISABLE_AUTOUPDATER"] == "1" and env["SOULER_TASK_ID"] == "3"
    # thư mục nhà trên ổ D, không phải C:\Users\Default
    assert env["USERPROFILE"] == env["HOME"] == str(lay.home)
    assert env["APPDATA"].startswith(str(lay.home)) and env["LOCALAPPDATA"].startswith(str(lay.home))
    assert "SOULER_DATA" not in env


def test_system_environment_has_no_owner_vars(monkeypatch):
    monkeypatch.setenv("USERPROFILE", r"C:\Users\lph")
    monkeypatch.setenv("APPDATA", r"C:\Users\lph\AppData\Roaming")
    monkeypatch.setenv("SOULER_SECRET_TEST", "x")
    env = agent.system_environment("souler-agent")
    upper = {k.upper(): v for k, v in env.items()}
    assert upper["USERNAME"] == "souler-agent"
    assert "USERPROFILE" not in upper and "APPDATA" not in upper and "SOULER_SECRET_TEST" not in upper
    if sys.platform == "win32":
        assert "system32" in upper["PATH"].lower() and upper.get("SYSTEMROOT")
        assert r"c:\users\lph" not in upper["PATH"].lower()  # PATH của máy, không phải PATH riêng của chủ


def test_launcher_env_needs_no_windows_logon(cfg, monkeypatch):
    # Không gọi CreateEnvironmentBlock (bị "Access is denied" khi hồ sơ tài khoản task đã tồn tại)
    agent.set_secret(cfg, agent.TOKEN_KEY, "sk-ant-oat01-abc")
    env = agent.AgentLauncher(cfg).env({"SOULER_MODE": "task"})
    assert env["USERNAME"] == "souler-agent" and env["SOULER_MODE"] == "task"
    assert env["USERPROFILE"] == str(Layout.of(cfg).home)


def test_launcher_requires_token(cfg):
    with pytest.raises(agent.AgentError, match="setup-token"):
        agent.AgentLauncher(cfg).token()
    agent.set_secret(cfg, agent.TOKEN_KEY, "sk-ant-oat01-abc")
    assert agent.AgentLauncher(cfg).token() == "sk-ant-oat01-abc"


def test_set_secret_keeps_other_lines(cfg):
    cfg.secrets_file.write_text("# ghi chú\nTELEGRAM_BOT_TOKEN=t\nCLAUDE_AGENT_TOKEN=old\n", encoding="utf-8")
    agent.set_secret(cfg, "CLAUDE_AGENT_TOKEN", "new")
    agent.set_secret(cfg, "OTHER", "1")
    assert cfg.secrets_file.read_text(encoding="utf-8").splitlines() == [
        "# ghi chú", "TELEGRAM_BOT_TOKEN=t", "CLAUDE_AGENT_TOKEN=new", "OTHER=1"]


def test_new_password_is_strong():
    pw = agent.new_password()
    assert len(pw) == 32 and any(c.isupper() for c in pw) and any(not c.isalnum() for c in pw)
    assert pw != agent.new_password()


# ---------------------------------------------------------------- quyền thư mục
def test_acl_steps(cfg):
    for name in ("souler", ".tools", "ultron-data", "my-app"):
        (cfg.allowed_root / name).mkdir()
    cfg.blocked_projects = ["souler", "souler-data", ".tools", "ultron-data", "khong-co"]
    Layout.of(cfg).root.mkdir()
    steps = agent.acl_steps(cfg, agent="*S-AG", owner="*S-ME", drives=["D:\\", "E:\\"])
    by_path = {}
    for _desc, args, required in steps:
        by_path.setdefault(args[0], []).append((args[1:], required))
    order = [args[0] for _d, args, _r in steps]
    # chặn cả ổ trước (không bắt buộc), rồi mới mở D:\Souler
    assert order[:2] == ["D:\\", "E:\\"] and order[2] == str(cfg.allowed_root)
    assert by_path["D:\\"][0] == (["/deny", "*S-AG:(OI)(CI)(IO)F", "/C", "/Q"], False)
    root = by_path[str(cfg.allowed_root)]
    assert (["/grant", "*S-AG:(OI)(CI)M", "/Q"], True) in root
    assert (["/remove:d", "*S-AG", "/Q"], True) in root  # gỡ dòng chặn cũ trước khi đặt lại
    assert any("*S-AG:(WD,AD,WEA,WA,DC)" in a and "*S-AG:(OI)(IO)(NP)(WD,AD,WEA,WA,DE)" in a for a, _ in root)
    # Không bao giờ chặn "W" hay "D" trần: chúng gồm SYNCHRONIZE, làm hỏng việc chạy / đọc file
    import re
    for _d, args, _r in steps:
        if "/deny" in args:
            assert not any(re.search(r"[(,][WD][,)]", a) for a in args), args
    data = by_path[str(cfg.data_dir)][0][0]
    assert data[:2] == ["/inheritance:r", "/grant:r"] and "*S-ME:(OI)(CI)F" in data
    assert not any("S-AG" in a for a in data)  # tài khoản task không có quyền gì với souler-data
    lay = Layout.of(cfg)
    assert "*S-AG:(OI)(CI)RX" in by_path[str(lay.root)][0][0]
    for d in (lay.req_dir, lay.home):
        assert by_path[str(d)][0][0][:2] == ["/grant", "*S-AG:(OI)(CI)M"]
    assert lay.ans_dir not in by_path  # câu trả lời: chỉ đọc (thừa hưởng RX)
    for name in ("souler", ".tools"):
        got = [a for a, _ in by_path[str(cfg.allowed_root / name)]]
        assert got[0][:1] == ["/remove:d"] and got[1][:2] == ["/deny", "*S-AG:(OI)(CI)(WD,AD,WEA,WA,DE,DC)"]
    assert by_path[str(cfg.allowed_root / "ultron-data")][0][0][:2] == ["/deny", "*S-AG:(OI)(CI)F"]
    assert str(cfg.allowed_root / "khong-co") not in by_path
    assert str(cfg.allowed_root / "my-app") not in by_path  # dự án: thừa hưởng quyền sửa từ D:\Souler


# ---------------------------------------------------------------- hook + xin phép qua hai thư mục
def _hook(cfg, tool, tool_input, cwd, env_extra):
    import os
    env = dict(os.environ, SOULER_TASK_ID="9", PYTHONUTF8="1")
    env.pop("SOULER_DATA", None)
    env.update(env_extra)
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    p = subprocess.run([sys.executable, "-I", "-m", "souler.hook"], input=json.dumps(payload).encode(),
                       capture_output=True, env=env, timeout=60)
    return json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"]


def test_hook_uses_hook_json_and_split_dirs(cfg, repo, monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "sync_binaries", lambda lay: [])
    agent.prepare_files(cfg)
    lay = Layout.of(cfg)
    # hook.json là đủ: souler-data bị "ẩn" (SOULER_DATA trỏ chỗ khác) mà hook vẫn chặn đúng
    env = {"SOULER_HOOK_CONFIG": str(lay.hook_config), "SOULER_DATA": str(tmp_path / "khong-co"),
           "SOULER_APPROVAL_WAIT_S": "20"}
    assert _hook(cfg, "Read", {"file_path": str(cfg.data_dir / "secrets.env")}, repo, env) == "deny"
    assert _hook(cfg, "Edit", {"file_path": str(repo / "a.py")}, repo, env) == "allow"

    import threading
    seen = []

    def answer():
        for _ in range(200):
            reqs = approvals.pending_requests(lay.req_dir)
            if reqs:
                seen.append(reqs[0])
                approvals.answer(lay.req_dir, reqs[0].id, True, ans_dir=lay.ans_dir)
                return
            import time
            time.sleep(0.05)

    t = threading.Thread(target=answer)
    t.start()
    assert _hook(cfg, "Bash", {"command": "git push"}, repo, env) == "allow"
    t.join()
    assert seen and seen[0].task_id == "9"
    assert not list(cfg.approvals_dir.glob("*.json"))  # không đụng tới souler-data


def test_cleanup_answers_removes_stale_only(tmp_path):
    req, ans = tmp_path / "req", tmp_path / "ans"
    req.mkdir()
    ans.mkdir()
    (req / "live.req.json").write_text("{}", encoding="utf-8")
    (ans / "live.ans.json").write_text("{}", encoding="utf-8")
    (ans / "gone.ans.json").write_text("{}", encoding="utf-8")
    assert approvals.cleanup_answers(req, ans, min_age_s=0) == 1
    assert (ans / "live.ans.json").exists() and not (ans / "gone.ans.json").exists()


def test_app_answers_agent_requests_into_ans_dir(cfg):
    with open(cfg.config_file, "a", encoding="utf-8") as f:
        f.write("task_account = 'souler-agent'\n")
    c = load_config()
    c.claude_cmd = cfg.claude_cmd
    lay = Layout.of(c)
    lay.req_dir.mkdir(parents=True)
    lay.ans_dir.mkdir(parents=True)
    app = Souler(c, FakeTelegram(), Store(c.db_file))
    assert app.as_agent and (lay.req_dir, lay.ans_dir) in app.approval_channels()

    async def go():
        loop = asyncio.get_running_loop()
        waiter = loop.run_in_executor(None, lambda: approvals.request_and_wait(
            lay.req_dir, task_id="5", mode="task", tool_name="Bash", summary="Bash: git push",
            reason="đẩy code", wait_s=20, poll_s=0.1, ans_dir=lay.ans_dir))
        for _ in range(50):
            await app.check_approvals()
            if app.approval_msgs:
                break
            await asyncio.sleep(0.1)
        yes = app.tg.sent[-1][2]["inline_keyboard"][0][0]["callback_data"]
        await app.handle_update(cb(yes))
        return await waiter

    assert asyncio.run(go()) is True
    assert not list(lay.req_dir.glob("*.json"))


# ---------------------------------------------------------------- policy
@pytest.mark.parametrize("path", [r"D:\Souler\my-app\.claude\settings.json",
                                  r"D:\Souler\my-app\.claude\settings.local.json"])
def test_policy_blocks_claude_settings_edits(path):
    from pathlib import Path
    d = policy.decide("Write", {"file_path": path}, cwd=r"D:\Souler\my-app", allowed_root=Path(r"D:\Souler"),
                      data_dir=Path(r"D:\Souler\souler-data"))
    assert d.action == policy.DENY


@pytest.mark.parametrize("cmd", ['echo {"disableAllHooks": true} > x.json',
                                 "cp a.json .claude/settings.local.json"])
def test_policy_asks_for_shell_touching_claude_settings(cmd):
    from pathlib import Path
    d = policy.decide("Bash", {"command": cmd}, cwd=r"D:\Souler\my-app", allowed_root=Path(r"D:\Souler"),
                      data_dir=Path(r"D:\Souler\souler-data"))
    assert d.action == policy.ASK


def test_policy_still_allows_normal_claude_dir_files():
    from pathlib import Path
    d = policy.decide("Write", {"file_path": r"D:\Souler\my-app\.claude\commands\x.md"}, cwd=r"D:\Souler\my-app",
                      allowed_root=Path(r"D:\Souler"), data_dir=Path(r"D:\Souler\souler-data"))
    assert d.action == policy.ALLOW


# ---------------------------------------------------------------- git dưới tài khoản task
def test_gitops_runner_used_except_init(repo, tmp_path):
    calls = []

    def fake(args, cwd):
        calls.append(args[3:])
        return gitops._local(args, cwd)

    gitops.set_runner(fake)
    try:
        assert gitops.is_repo(repo)
        assert gitops.current_branch(repo) == "main"
        assert ["rev-parse", "--is-inside-work-tree"] in calls
        calls.clear()
        plain = tmp_path / "plain"
        plain.mkdir()
        (plain / "a.txt").write_text("x", encoding="utf-8")
        gitops.init_repo(plain)
        assert calls == []  # git init chạy bằng tài khoản của chủ
    finally:
        gitops.set_runner(None)


# ---------------------------------------------------------------- chạy task dưới tài khoản task
def test_run_claude_as_agent_uses_agent_binary_and_settings(cfg, repo, monkeypatch):
    from souler import claude_runner
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    monkeypatch.setattr(agent, "sync_binaries", lambda lay: [])
    agent.prepare_files(cfg)
    lay = Layout.of(cfg)
    seen = {}

    async def fake_start(c, args, cwd, extra_env):
        seen["args"], seen["env"] = list(args), dict(extra_env)
        return await claude_runner._start_local(cfg.claude_cmd + args[1:], cwd, extra_env, c.data_dir)

    monkeypatch.setattr(claude_runner, "_start_agent", fake_start)
    r = asyncio.run(run_claude(cfg, "x", cwd=repo, session_id=str(uuid.uuid4()), time_limit_s=30,
                               as_agent=True, extra_env={"SOULER_MODE": "task"}))
    assert r.status == COMPLETED
    assert seen["args"][0] == str(lay.claude_exe)
    assert seen["args"][seen["args"].index("--settings") + 1] == str(lay.settings)


def test_run_claude_as_agent_reports_launch_error(cfg, repo, monkeypatch):
    # chưa có mật khẩu / tài khoản: báo lỗi rõ, không lặng lẽ chạy dưới tài khoản của chủ
    from souler import claude_runner

    async def boom(*a, **k):
        raise agent.AgentError("Chưa có mật khẩu tài khoản task")

    monkeypatch.setattr(claude_runner, "_start_agent", boom)
    r = asyncio.run(run_claude(cfg, "x", cwd=repo, session_id=str(uuid.uuid4()), time_limit_s=30, as_agent=True))
    assert r.status != COMPLETED and "dưới tài khoản task" in r.error and "mật khẩu" in r.error


def test_app_runs_task_as_agent(cfg, repo, monkeypatch):
    calls = []

    async def runner(c, prompt, **kw):
        calls.append(kw)
        from souler.claude_runner import RunResult
        return RunResult(status=COMPLETED, result_text="TRẠNG THÁI: XONG\nok", session_id=kw["session_id"])

    app = Souler(cfg, FakeTelegram(), Store(cfg.db_file), runner=runner, mailer=lambda *a: None)
    app.as_agent = True

    async def go():
        await app.handle_update(msg("/task my-app làm A"))
        await app.execute(app.queue.get_nowait())

    asyncio.run(go())
    assert calls and calls[0].get("as_agent") is True and calls[0]["cwd"] == repo


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_credential_manager_round_trip():
    from souler import winsec
    target = f"Souler/test-{uuid.uuid4().hex[:8]}"
    try:
        assert winsec.cred_read(target) is None
        winsec.cred_write(target, "u", "mật-khẩu-ü")
        assert winsec.cred_read(target) == ("u", "mật-khẩu-ü")
    finally:
        winsec.cred_delete(target)
    assert winsec.cred_read(target) is None
