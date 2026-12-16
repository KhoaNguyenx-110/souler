from souler.report import claude_says_done, fmt_duration, fmt_rate_limit, fmt_tokens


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
    s = fmt_rate_limit({"status": "allowed", "rateLimitType": "five_hour", "resetsAt": 1797450000})
    assert "khung 5 giờ" in s and "còn dùng được" in s and "làm mới lúc" in s
    assert "Không có thông tin" in fmt_rate_limit(None)
