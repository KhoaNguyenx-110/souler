"""Chương trình trung gian chạy dưới tài khoản task: `python -I -m souler.agent_exec`.

CreateProcessWithLogonW chỉ nhận dòng lệnh tối đa 1024 ký tự, trong khi lệnh gọi Claude Code
(kèm lời dặn hệ thống) dài hơn nhiều. Nên Souler chỉ chạy chương trình này với dòng lệnh ngắn,
rồi gửi lệnh thật qua dòng đầu tiên của stdin (JSON: {"argv": [...], "cwd": "..."}).
Phần còn lại của stdin, cùng stdout/stderr, được nối thẳng cho lệnh thật. Mã thoát giữ nguyên.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys


def read_header(fd: int = 0, limit: int = 4 * 1024 * 1024) -> dict:
    # Đọc từng byte tới dấu xuống dòng: không được đọc lố sang phần stdin dành cho lệnh thật.
    buf = bytearray()
    while len(buf) < limit:
        b = os.read(fd, 1)
        if not b or b == b"\n":
            break
        buf += b
    return json.loads(buf.decode("utf-8"))


def main() -> int:
    spec = read_header()
    argv = [str(x) for x in spec["argv"]]
    p = subprocess.Popen(argv, stdin=0, stdout=1, stderr=2, cwd=spec.get("cwd") or None)
    return p.wait()


if __name__ == "__main__":
    sys.exit(main())
