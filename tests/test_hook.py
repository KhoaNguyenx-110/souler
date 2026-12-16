import json
import subprocess
import sys
import threading
import time

from souler import approvals


def run_hook(cfg, tool, tool_input, cwd, extra_env=None, timeout=60):
    import os
    env = dict(os.environ, SOULER_DATA=str(cfg.data_dir), SOULER_TASK_ID="7", PYTHONUTF8="1")
    env.update(extra_env or {})
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd), "hook_event_name": "PreToolUse"}
    p = subprocess.run([sys.executable, "-m", "souler.hook"], input=json.dumps(payload).encode(),
                       capture_output=True, env=env, timeout=timeout)
    out = json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


def test_allow_and_deny(cfg, repo):
    assert run_hook(cfg, "Edit", {"file_path": str(repo / "a.py")}, repo)[0] == "allow"
    assert run_hook(cfg, "Read", {"file_path": str(cfg.data_dir / "secrets.env")}, repo)[0] == "deny"
    assert run_hook(cfg, "CronCreate", {}, repo)[0] == "deny"


def test_bad_input_fails_closed(cfg):
    import os
    p = subprocess.run([sys.executable, "-m", "souler.hook"], input=b"not json",
                       capture_output=True, env=dict(os.environ, SOULER_DATA=str(cfg.data_dir)), timeout=30)
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def _answer_when_asked(cfg, approved, seen):
    for _ in range(100):
        reqs = approvals.pending_requests(cfg.approvals_dir)
        if reqs:
            seen.append(reqs[0])
            approvals.answer(cfg.approvals_dir, reqs[0].id, approved)
            return
        time.sleep(0.1)


def test_ask_then_owner_approves(cfg, repo):
    seen = []
    t = threading.Thread(target=_answer_when_asked, args=(cfg, True, seen))
    t.start()
    decision, _ = run_hook(cfg, "Bash", {"command": "npm install lodash"}, repo)
    t.join()
    assert decision == "allow"
    assert seen and seen[0].task_id == "7" and "npm install lodash" in seen[0].summary
    assert not list(cfg.approvals_dir.glob("*.json"))  # dọn sạch file


def test_ask_then_owner_denies(cfg, repo):
    t = threading.Thread(target=_answer_when_asked, args=(cfg, False, []))
    t.start()
    assert run_hook(cfg, "Bash", {"command": "git push"}, repo)[0] == "deny"
    t.join()


def test_ask_times_out_as_deny(cfg, repo):
    start = time.time()
    decision, reason = run_hook(cfg, "Bash", {"command": "rm -rf x"}, repo,
                                extra_env={"SOULER_APPROVAL_WAIT_S": "2"})
    assert decision == "deny" and "không trả lời" in reason
    assert time.time() - start < 15
