from souler.report import claude_says_done, fmt_duration, fmt_rate_limit, fmt_tokens, model_label, model_name


def test_model_names():
    assert model_name("claude-opus-5-5") == "Opus 5.5"
    assert model_name("claude-sonnet-5-5") == "Sonnet 5.5"
    assert model_name("claude-haiku-4-5-20251001") == "Haiku 4.5"
    assert model_name("claude-opus-4-8") == "Opus 4.8"
    assert model_name("", "sonnet") == "Sonnet"
    assert model_label("claude-opus-5-5") == "🧠 Opus 5.5"


def test_status_line():
    assert claude_says_done("...\nTRẠNG THÁI: XONG") is True
    assert claude_says_done("...\nTRẠNG THÁI: CHƯA XONG") is False
    assert claude_says_done("trạng thái: chưa xong") is False
    assert claude_says_done("TRẠNG THÁI: XONG\n...\nTRẠNG THÁI: CHƯA XONG") is False  # lấy dòng cuối
    assert claude_says_done("không có dòng trạng thái") is None


def test_formatting():
    assert fmt_duration(45) == "45 giây"
    assert fmt_duration(30 * 60) == "30 phút 0 giây"
    assert fmt_duration(3725) == "1 giờ 2 phút"
    assert fmt_tokens(1500) == "1.5 nghìn" and fmt_tokens(2_300_000) == "2.3 triệu"
    # Claude Code cũ: chỉ có trạng thái
    s = fmt_rate_limit({"status": "allowed", "rateLimitType": "five_hour", "resetsAt": 1797450000})
    assert "khung 5 giờ" in s and "còn dùng được" in s and "làm mới lúc" in s
    assert "Không có thông tin" in fmt_rate_limit(None)


def test_rate_limit_with_percentages():
    info = {"status": "allowed", "rateLimitType": "five_hour", "isUsingOverage": False,
            "unifiedWindows": {
                "five_hour": {"utilization": 0.42, "resetsAt": 1797450000, "status": "allowed"},
                "seven_day": {"utilization": 0.93, "resetsAt": 1797598800, "status": "allowed_warning"}}}
    s = fmt_rate_limit(info, captured_at=1797400000)
    assert "Khung 5 giờ: đã dùng 42%, còn 58%" in s
    assert "Khung 7 ngày: đã dùng 93%, còn 7% (sắp chạm hạn mức)" in s
    assert s.count("làm mới lúc") == 2 and "Số liệu lúc" in s
