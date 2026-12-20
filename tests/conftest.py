import subprocess
import sys
from pathlib import Path

import pytest

from souler.config import Config

FAKE = Path(__file__).with_name("fake_claude.py")


@pytest.fixture
def cfg(tmp_path, monkeypatch) -> Config:
    root = tmp_path / "Souler"
    data = root / "souler-data"
    root.mkdir()
    c = Config(data_dir=data, allowed_root=root, task_limit_minutes=1, approval_wait_minutes=1,
               owner_chat_id=111, claude_cmd=[sys.executable, str(FAKE)])
    c.ensure_dirs()
    (data / "config.toml").write_text(
        f"allowed_root = '{root}'\nowner_chat_id = 111\napproval_wait_minutes = 1\n", encoding="utf-8")
    monkeypatch.setenv("SOULER_DATA", str(data))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-home"))  # test không đụng ~/.claude thật
    return c


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-b", "main")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "Test")
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    run("add", "-A")
    run("commit", "-m", "init")
    return path


@pytest.fixture
def repo(cfg) -> Path:
    return make_repo(cfg.allowed_root / "my-app")
