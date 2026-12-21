"""Claude Code giả cho test: in ra luồng stream-json giống thật, hành vi chọn bằng FAKE_CLAUDE_MODE.

  ok       sửa một file rồi báo XONG
  pdf      tạo out/bao-cao tổng hợp.pdf + tool.py rồi báo XONG
  notdone  báo CHƯA XONG
  slow     chạy mãi (để test hết giờ / huỷ)
  hook     gọi hook Souler cho một công cụ (FAKE_TOOL, FAKE_INPUT) và báo lại quyết định
  crash    thoát lỗi, không có kết quả
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    args = sys.argv[1:]
    sid = args[args.index("--session-id") + 1] if "--session-id" in args else args[args.index("--resume") + 1]
    prompt = sys.stdin.read()
    Path("fake-args.json").write_text(json.dumps({"args": args, "prompt": prompt}), encoding="utf-8")
    mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": "fake-model"})
    emit({"type": "rate_limit_event", "session_id": sid,
          "rate_limit_info": {"status": "allowed", "resetsAt": 1797450000, "rateLimitType": "five_hour",
                              "unifiedWindows": {
                                  "five_hour": {"utilization": 0.42, "resetsAt": 1797450000, "status": "allowed"},
                                  "seven_day": {"utilization": 0.13, "resetsAt": 1797598800, "status": "allowed"}}}})
    emit({"type": "assistant", "session_id": sid, "message": {
        "usage": {"input_tokens": 100, "output_tokens": 20},
        "content": [{"type": "text", "text": "Mình bắt đầu làm."},
                    {"type": "tool_use", "name": "TodoWrite",
                     "input": {"todos": [{"content": "Viết hàm", "status": "in_progress"}]}}]}})

    if mode == "crash":
        sys.stderr.write("boom: fake crash\n")
        sys.exit(3)
    if mode == "slow":
        time.sleep(120)
        return
    text = ""
    if mode == "hook":
        payload = {"tool_name": os.environ["FAKE_TOOL"], "tool_input": json.loads(os.environ["FAKE_INPUT"]),
                   "cwd": os.getcwd(), "hook_event_name": "PreToolUse"}
        out = subprocess.run([sys.executable, "-m", "souler.hook"], input=json.dumps(payload).encode(),
                             capture_output=True, timeout=120)
        decision = json.loads(out.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"]
        text = f"HOOK={decision}\n"
    if mode == "pdf":  # làm ra tài liệu: một PDF (được gửi) và một file code (không được gửi)
        Path("out").mkdir(exist_ok=True)
        Path("out/bao-cao tổng hợp.pdf").write_bytes(b"%PDF-1.4 fake report " + prompt[:20].encode("utf-8"))
        Path("tool.py").write_text("print('x')\n", encoding="utf-8")
        text = "ĐÃ LÀM:\n- Tạo PDF\nCHƯA LÀM / VƯỚNG MẮC:\n- Không\nCÁCH KIỂM TRA:\n- Mở PDF\nTRẠNG THÁI: XONG"
    if mode in ("ok", "hook"):
        Path("feature.txt").write_text(f"done by souler: {prompt[:40]}\n", encoding="utf-8")
        text += "ĐÃ LÀM:\n- Thêm feature.txt\nCHƯA LÀM / VƯỚNG MẮC:\n- Không\nCÁCH KIỂM TRA:\n- Mở feature.txt\nTRẠNG THÁI: XONG"
    elif mode == "notdone":
        text = "ĐÃ LÀM:\n- Một nửa\nCHƯA LÀM / VƯỚNG MẮC:\n- Nửa còn lại\nCÁCH KIỂM TRA:\n- Chưa\nTRẠNG THÁI: CHƯA XONG"
    emit({"type": "result", "subtype": "success", "is_error": False, "session_id": sid, "result": text,
          "num_turns": 3, "total_cost_usd": 0.12, "permission_denials": [],
          "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 50,
                    "cache_creation_input_tokens": 10}})


if __name__ == "__main__":
    main()
