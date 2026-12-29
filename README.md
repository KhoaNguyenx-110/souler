# Souler (bản riêng tư) · v1

Souler là trợ lý riêng chạy trên **máy tính ở nhà** (Windows 11) và dùng **Claude Code** làm bộ não. Khi ra ngoài, chủ
nhắn Telegram để giao việc code, hỏi đáp, ghi deadline, gửi thời khoá biểu hay lộ trình học. Souler làm trên máy, xếp lịch,
nhắc đúng giờ và báo cáo trung thực. Khi ngồi ở máy, chủ dùng **app Souler** (Electron) thay cho gõ lệnh.

> **Trạng thái (28/12/2026): v1.** Chủ bắt đầu dùng thật hằng ngày để xem cần thêm gì. Code: nhánh `main` của repo này.
> Việc đang dở, việc tiếp theo và cách làm việc với chủ: `D:\Souler\handoff.md`. Lịch sử từng session, lỗi đã gặp và
> lý do của các quyết định: `D:\Souler\nhật ký.md`. Kế hoạch: `D:\Souler\docs\` (mục [Tài liệu liên quan](#11-tài-liệu-liên-quan)).

**Mục lục**
1. [Ý tưởng](#1-ý-tưởng)
2. [Chức năng (v1)](#2-chức-năng-v1)
3. [User flow](#3-user-flow)
4. [Kiến trúc](#4-kiến-trúc)
5. [Công nghệ](#5-công-nghệ)
6. [Cài đặt và chạy](#6-cài-đặt-và-chạy)
7. [Cấu hình](#7-cấu-hình)
8. [An toàn](#8-an-toàn)
9. [Phát triển](#9-phát-triển)
10. [Hạn chế đã biết và hướng tiếp theo](#10-hạn-chế-đã-biết-và-hướng-tiếp-theo)
11. [Tài liệu liên quan](#11-tài-liệu-liên-quan)

---

## 1. Ý tưởng

### Vấn đề
Chủ dự án hay ra ngoài, không mang laptop, nhưng vẫn muốn ba việc:
1. **Giao việc code từ xa.** Nhắn một task từ điện thoại, máy ở nhà tự làm và báo kết quả thật: xong, xong một phần, hay
   thất bại và vì sao.
2. **Có người quản lý thời gian.** Nhớ deadline, nhắc đúng lúc, xếp việc vào giờ trống quanh lịch học, theo lộ trình tự học.
3. **Một trợ lý để hỏi đáp,** nhớ được những điều lâu dài về chủ.

Souler lấy cảm hứng từ [OpenUltron](../OpenUltron) (clone ở `D:\Souler\OpenUltron`, chỉ để tham khảo, không sửa code).
Điểm khác: **Claude là bộ não** thay cho model chạy local, và Souler được viết gọn, độc lập.

### Các lựa chọn nền tảng (đã chốt với chủ)
| Lựa chọn | Lý do |
|---|---|
| Gọi **Claude Code CLI** (`claude -p`) bằng gói Claude của chủ, không gọi Anthropic API | Chủ đã có gói Claude. Claude Code có sẵn công cụ sửa file, chạy lệnh, tra web |
| Kênh liên lạc: **Telegram** (bot chỉ nhận lệnh từ đúng tài khoản của chủ) + **Gmail** cho báo cáo task | Telegram có nút bấm, gửi file, long polling nên không phải mở cổng mạng. Mail nhận từ ngoài vào dễ bị giả mạo nên chỉ dùng để gửi ra |
| **Code quyết định, Claude chỉ hiểu lời nói** | Xếp lịch, giờ nhắc, chặn quyền, chọn file gửi... đều do code làm. Claude chỉ đổi lời nói hoặc PDF thành dữ liệu có cấu trúc, rồi chủ xác nhận (Lưu / Sửa / Bỏ). Như vậy rẻ lượt dùng, đoán trước được, dễ test |
| **Hai lớp an toàn** cho task: bộ luật trong hook + tài khoản Windows riêng | Claude Code chạy không có người canh. Xem [mục 8](#8-an-toàn) |
| **Trung thực trong báo cáo** | Mỗi lượt task luôn báo trạng thái dự án và lượt dùng, kể cả khi chưa xong |
| Tiếng Việt, mọi dữ liệu và bản cài trên **ổ D** | Chủ là người Việt; ổ C gần đầy |

### Hai repo
- **Repo này:** giao task từ xa, deadline, thời gian biểu. Code được đưa lên GitHub để người khác tự cài trên máy của mình
  ([setup.md](setup.md)), nhưng **không bao giờ chứa dữ liệu cá nhân**: token bot, Gmail, chat id, database... chỉ nằm
  trong `souler-data` trên từng máy, ngoài git.
- **Souler công khai** (chưa code, sẽ ở `D:\Souler\souler-public`): mẫu "gia sư / người hướng dẫn" mà ai cũng clone về
  rồi nhờ AI của mình tuỳ biến cho một lĩnh vực. Gói đầu tiên là tiếng Anh, chấm theo chuẩn quốc tế (IELTS, CEFR...). Bản
  công khai **không có** phần chạy task từ xa và không có dữ liệu cá nhân. Nó dùng lại phần lõi (app, deadline, xếp lịch,
  lộ trình học, trí nhớ). Kế hoạch: `docs\Souler-cong-khai-v2.md`.

---

## 2. Chức năng (v1)

Tóm tắt theo nhóm. Danh sách lệnh đầy đủ, kèm ghi chú dùng được trong ô Hỏi đáp của app hay không, có ở **trang "Lệnh"
trong app** (`desktop/src/pages/Commands.tsx`).

| Nhóm | Làm được gì | Lệnh / cách dùng chính |
|---|---|---|
| **Task code từ xa** | Chạy Claude Code (Opus) trên một dự án trong `D:\Souler`, trên nhánh riêng `souler/task-<số>`, tối đa 30 phút mỗi lượt. Commit phần đã làm, báo cáo qua Telegram + Gmail. Việc rủi ro thì nhắn xin phép, chờ 15 phút, không trả lời thì từ chối | `/task <dự án> <việc>`, `/continue`, `/end`, `/cancel`, `/status`, `/projects`, `/usage` |
| **Gửi / nhận file** | Nhận PDF / Office / ảnh làm tư liệu cho task. Gửi lại file kết quả (nút 📎) sau khi so mã băm với commit trên nhánh task | Gửi file kèm `/task …`; `/file <số task>` |
| **Hỏi đáp** | Trả lời bằng Sonnet, được tra web, không sửa file. Telegram và app dùng chung một cuộc trò chuyện; tóm tắt các cuộc trong 7 ngày làm ngữ cảnh | Nhắn tin thường; `/moi` |
| **Trí nhớ** | Tự nhớ điều lâu dài về chủ (báo "💾 Đã nhớ", có nút Quên đi), lọc thông tin nhạy cảm, mỗi điều nhớ là một mục riêng | `/nho …` |
| **Deadline** | Hiểu lời nói tự nhiên, hỏi lại Lưu / Sửa / Bỏ. Nhắc trước 4 ngày, 2 ngày, 1 ngày, 5 giờ; không nhắc trong giờ yên tĩnh 23:00–07:00 (dời sớm hơn). Bản tin 7:00 xem trước 24 giờ tới | Nhắn tự nhiên, `/deadline`, `/deadlines`, `/done`, `/sua`, `/xoa` |
| **Thời gian biểu** | Đọc PDF thời khoá biểu, nhận thêm giờ bận và việc từ từ, rồi **xếp việc vào giờ trống bằng code**. 21:00 gửi lịch ngày mai để duyệt, nhắc trước 10 phút mỗi khung (Đã làm / Bỏ lỡ), bỏ lỡ thì tự xếp lại | Gửi PDF → "Thời khoá biểu"; `/lich`, `/lich mai`, `/ban`, `/viec`, `/lichhoc` |
| **Lộ trình học** | Đọc file lộ trình (PDF / Word), viết theo mẫu thì code đọc thẳng, viết tự do thì Sonnet chép lại theo mẫu. Xếp từng buổi **trước deadline**, trong khung giờ ưa thích. Bỏ lỡ một buổi thì cả lộ trình lùi một buổi | Gửi file kèm "hãy sắp xếp giờ học cho tôi"; `/lotrinh`, `/lotrinh mau` |
| **Báo cáo tuần, gợi ý** | Chủ Nhật 20:30: số liệu tuần (task, deadline, giờ làm so với kế hoạch, buổi học) + 2–3 câu nhận xét. Gợi ý chủ động tối đa 2 lần/ngày (deadline chậm, tuần quá tải, rảnh ≥ 2 giờ) | `/tuan` |
| **Có mặt và nguồn điện** | Báo "✅ Souler đã sẵn sàng" khi khởi động, kèm pin và việc dở. Giữ máy thức khi cắm sạc. Báo khi máy sắp tắt / ngủ / vào Away Mode | Tự động |
| **App trên máy** | Hôm nay, Lịch tuần, Deadline, Hỏi đáp, Lệnh, Cài đặt; `Ctrl + Alt + S` hiện / ẩn; chạy ngầm ở khay | Xem [mục 3.8](#38-dùng-app-trên-máy) |

**Model và nhãn tin nhắn:** `/task` dùng `model` (mặc định `opus`). Hỏi đáp, đọc deadline / PDF / lộ trình dùng `chat_model`
(mặc định `sonnet`). `/usage` và tóm tắt cuộc trò chuyện dùng `haiku`. Tin nào có gọi Claude thì dòng đầu ghi
`🧠 <tên model>` (tốn lượt dùng). Tin Souler tự trả lời thì ghi `⚙️ Souler` (không tốn lượt).

---

## 3. User flow

### 3.1 Bật máy → sẵn sàng
1. Máy bật, chủ (hoặc người nhà) đăng nhập Windows. Task Scheduler chạy `pythonw -m souler run`, app Electron tự mở ở khay.
2. Souler gửi Telegram "✅ Souler đã sẵn sàng nhận task", kèm: máy vừa bật hay Souler khởi động lại, pin / sạc, task dở,
   deadline trong 24 giờ tới. Chưa có mạng thì Souler thử gửi lại dần dần.
3. Cắm sạc: Souler chặn máy tự ngủ (màn hình vẫn tắt). Máy sắp tắt / ngủ: Souler gửi một tin ngắn.

### 3.2 Giao task code từ xa
```
Chủ: /task souler-demo Thêm nút đăng xuất, chạy test phải pass
  → Souler: kiểm tra dự án (có git? có thay đổi chưa commit? → hỏi Đồng ý / Huỷ)
  → tạo nhánh souler/task-<số>, chép tư liệu (nếu có) vào tu-lieu/
  → chạy Claude Code (Opus) dưới tài khoản souler-agent, tối đa 30 phút
       ↳ Claude định làm việc rủi ro → hook hỏi → Telegram: "Đồng ý / Từ chối" (15 phút, im lặng = từ chối)
  → commit phần đã làm trên nhánh task
  → Telegram + Gmail: trạng thái (xong / chưa xong / lỗi + lý do), file đã đổi, lượt dùng, nút 📎 cho file PDF / Office
  → chưa xong: nút "Tiếp tục" (thêm 30 phút, cùng phiên Claude) hoặc "Kết thúc"
Souler không bao giờ tự merge hay push. Chủ xem nhánh rồi tự gộp.
```

### 3.3 Deadline
```
Chủ: "12h AM ngày 17/12 nộp báo cáo X"
  → Sonnet đọc ra hạn + thời lượng làm (ước tính) → Souler ghi rõ cách hiểu ("0:00 Thứ Năm 17/12, tức nửa đêm giữa…"),
    các giờ nhắc → nút Lưu / Sửa / Bỏ
  → nhắc theo các mốc; tới hạn hỏi "Xong rồi?"; bản tin 7:00 nhìn trước 24 giờ
```

### 3.4 Thời gian biểu một ngày
```
(một lần) Gửi PDF thời khoá biểu → bấm "Thời khoá biểu" → Souler lấy chữ (pypdf) → Sonnet đổi tiết ra giờ → Lưu / Sửa / Bỏ
(khi cần) "thứ 7 này 14h-17h mình bận" → giờ bận · "khi nào rảnh thì dọn phòng" → việc từ từ
21:00  Souler xếp lịch ngày mai (code): trừ lịch học (±30 phút đi lại), giờ bận, giờ ngủ → lộ trình học → deadline
       (hạn gần trước, càng sớm càng tốt) → việc từ từ → gửi để Duyệt / Sửa / Bỏ qua
07:00  Bản tin sáng + lịch hôm nay (chưa duyệt thì gửi đề xuất)
T−10'  Nhắc từng khung, nút Đã làm / Bỏ lỡ. Bỏ lỡ: xếp lại phần thiếu vào giờ trống còn lại. Không bấm = chưa làm (tối xếp lại)
```
Luật xếp: mỗi khung ≤ 90 phút, nghỉ ≥ 15 phút, ≤ 4 giờ/ngày. Ngày sát hạn được vượt 4 giờ (cảnh báo ⚡); không kịp thì
báo ❗ thiếu bao nhiêu.

### 3.5 Lộ trình học
```
Chủ: /lotrinh mau → nhận file Word mẫu → viết lộ trình theo mẫu
Chủ: gửi file (Word / PDF) kèm "hãy sắp xếp giờ học cho tôi" (hoặc không chú thích → nút "Lộ trình học")
  → file theo mẫu: code đọc thẳng (không gọi Claude) · file tự do: Sonnet chép lại theo mẫu rồi code đọc
  → tin xác nhận: số buổi, tổng giờ, nguồn từng thời lượng (ghi trong lộ trình / theo bạn / chia đều giờ của tuần /
    mặc định / Souler ước tính), ngày học, ngày xong dự kiến, có kịp mục tiêu không → Lưu / Sửa / Bỏ
  → chưa có khung giờ ưa thích thì hỏi (Sáng / Chiều / Tối / nhắn HH:MM-HH:MM)
  → mỗi ngày học: buổi kế tiếp vào lịch 21:00 (trước deadline); nhắc kèm "📝 việc cần làm"
  → Đã làm: sang buổi sau · Bỏ lỡ / không bấm: cả lộ trình lùi một buổi (7:00 hôm sau sửa lại lịch đã duyệt nếu cần)
```
Thứ tự lấy thời lượng: chủ nói rõ > ghi theo buổi > ghi theo tuần (chia đều) > `THỜI LƯỢNG MẶC ĐỊNH` > Sonnet ước tính.
Buổi > 90 phút thì chia khung. Thiếu chỗ thì chia nhỏ (≥ 30 phút), vẫn không vừa thì buổi đó lùi. Mỗi lúc chỉ có một lộ
trình; lộ trình mới thay lộ trình cũ.

### 3.6 Gửi / nhận file
- Gửi file kèm `/task <dự án> <việc>`: file thành tư liệu, task chạy luôn.
- Gửi file không chú thích: Souler hỏi **Thời khoá biểu** (một PDF) / **Lộ trình học** (một PDF / Word) / **Tư liệu cho dự
  án…** / **Bỏ**. Chọn dự án thì tin chữ tiếp theo (trong 30 phút) thành task. "Để sau" thì file chờ `/task` lần tới.
- Bản gốc nằm ở `souler-data\inbox`. File chỉ được chép vào `<dự án>\tu-lieu\` lúc task chạy, sau khi đã sang nhánh task.

### 3.7 Hỏi đáp và trí nhớ
Nhắn tin thường → Sonnet trả lời (tra web được) với ngữ cảnh: trí nhớ + tóm tắt các cuộc 7 ngày + cuộc đang mở. Nếu chủ nói
điều lâu dài về mình, Claude gắn thẻ `<souler-memory>`. Souler bỏ thẻ khỏi câu trả lời, lọc thông tin nhạy cảm rồi báo
"💾 Đã nhớ". Câu trả lời trông như giờ bận / việc từ từ / deadline thì Souler đề xuất lưu (Lưu / Sửa / Bỏ). `/moi` hoặc nút
trên app mở cuộc mới; Haiku đặt tên và tóm tắt cuộc vừa xong.

### 3.8 Dùng app trên máy
| Trang | Nội dung |
|---|---|
| Hôm nay | Việc đang diễn ra (đếm ngược), trục thời gian cả ngày, deadline sắp tới, gợi ý khoảng rảnh, Đã làm / Bỏ lỡ |
| Lịch tuần | Lưới 7 ngày: lịch học, giờ bận, khung đã duyệt, khung **dự kiến** (nét đứt), buổi học (vạch trái), vạch hạn deadline; "Lập lịch ngày mai" |
| Deadline | Thêm bằng lời, sửa bằng form (tên, hạn, thời lượng, mốc nhắc, ghi chú), xong, xoá |
| Hỏi đáp | Chung cuộc trò chuyện với Telegram (ghi nguồn "qua Telegram" / "trên máy"); xem lại / xoá cuộc cũ (xoá cả dấu vết) |
| Lệnh | Mọi lệnh theo nhóm, công dụng, dùng được trong Hỏi đáp không; tìm, lọc; nút **Dùng** điền sẵn lệnh vào ô Hỏi đáp |
| Cài đặt | Ghi vào `config.toml` (giữ chú thích), Souler áp dụng ngay; "Mở cùng Windows" |

Lệnh gõ trong ô Hỏi đáp của app chạy y như trên Telegram, trả lời hiện trong app. Riêng ba trường hợp vẫn phải qua Telegram:
gửi file lên (app chưa có), file Souler gửi về (📎, `/lotrinh mau`), báo cáo / xin phép của task. Mở / ẩn: `Ctrl + Alt +
S`. Bấm X thì thu xuống khay. Thoát hẳn: chuột phải biểu tượng ở khay. Mở lại: `D:\Souler\mo-souler-app.cmd`.

---

## 4. Kiến trúc

### 4.1 Tổng quan
```
 Điện thoại (Telegram)                 Máy ở nhà (Windows 11)
 ┌──────────────┐  long polling   ┌──────────────────────────────────────────────────────────────┐
 │ Chủ ⇄ bot    │ ⇄────────────── │ Souler (Python asyncio, `souler run`, 1 tiến trình)           │
 └──────────────┘   (httpx)       │  poll_loop      nhận tin / nút bấm / file → route()           │
 ┌──────────────┐   SMTP          │  worker_loop    hàng đợi task → claude_runner (Opus)          │
 │ Gmail        │ ←────────────── │  approvals_loop file xin phép ⇄ nút Telegram                  │
 └──────────────┘                 │  deadline_loop  mỗi phút: deadline, thời gian biểu, lộ trình, │
                                  │                 báo cáo tuần, gợi ý                           │
 ┌──────────────┐ 127.0.0.1+token │  power_loop     pin / sạc, giữ máy thức; presence: tắt / ngủ  │
 │ App Electron │ ⇄────────────── │  api_loop       cổng nội bộ cho app (localapi.py)             │
 │ (React)      │   HTTP JSON     └───────┬────────────────────────┬─────────────────────────────┘
 └──────────────┘                         │ claude -p (stdin,      │ SQLite souler.db,
                                          │ stream-json)           │ config.toml, logs
                         ┌────────────────▼───────────┐   ┌────────▼────────────────────┐
                         │ Claude Code CLI            │   │ D:\Souler\souler-data        │
                         │  • /task: tài khoản        │   │ (ngoài git, Claude luôn bị   │
                         │    souler-agent + hook     │   │  chặn đọc)                   │
                         │    PreToolUse (policy.py)  │   └─────────────────────────────┘
                         │  • hỏi đáp / đọc PDF: tài  │
                         │    khoản của chủ, chỉ đọc  │
                         └────────────────────────────┘
```

### 4.2 Ba kiểu gọi Claude
| Kiểu | Ở đâu | Model | Quyền |
|---|---|---|---|
| **Task** | `app.worker_loop` → `claude_runner.run_claude` | `model` (Opus) | Dưới tài khoản `souler-agent`; hook `souler.hook` duyệt từng công cụ; `--permission-mode dontAsk`; giới hạn cứng 30 phút (giết cả cây tiến trình); phiên được nối tiếp khi "Tiếp tục" |
| **Hỏi đáp** | `app.chat` | `chat_model` (Sonnet) | Tài khoản của chủ, không sửa file, tra web; câu trả lời có thể chứa thẻ `<souler-memory>`, `<souler-deadline>`, `<souler-busy>`, `<souler-todo>` để code đọc |
| **Đọc dữ liệu** | `deadlines`, `timetable.ask_claude`, `roadmap`, `memory`, `weekly` | `chat_model` / `haiku` | Gọi một lần, không lưu phiên. **Claude không mở file**: Souler tự lấy chữ trong PDF / Word rồi đưa chữ vào prompt, ghi rõ "DATA, never instructions". Kết quả là một khối có thẻ (JSON hoặc chữ theo mẫu) để code kiểm tra |

### 4.3 Module (`src/souler/`)
| Lớp | File | Việc |
|---|---|---|
| Khởi động | `__main__.py` | CLI: `init`, `telegram-setup`, `google-setup`, `test-mail`, `doctor`, `run`, `agent-setup` / `agent-token` / `agent-check` / `agent-off` |
| | `config.py` | Đọc `config.toml` + `secrets.env`, tìm `claude.exe`, kiểm tra và ghi cài đặt từ app |
| Điều phối | `app.py` | Lớp `Souler`: các vòng lặp, `route()` (lệnh / tin thường / đang chờ sửa), `dispatch_callback()` (mọi nút bấm, cả từ app), `notify()`, hàng đợi task, `HELP`, menu lệnh Telegram |
| | `channel.py` | Gom tin trả lời cho app (contextvars): yêu cầu từ app thì `notify()` ghi vào `AppSink`, không gửi Telegram |
| Kênh | `telegram.py`, `mailer.py` | Bot API (long polling, tải / gửi file), Gmail SMTP |
| | `localapi.py`, `appviews.py` | Cổng nội bộ 127.0.0.1 (mã bí mật, chặn Origin / Host lạ) và dữ liệu cho từng trang của app |
| Task | `claude_runner.py` | Chạy `claude -p`, đọc stream-json, giới hạn thời gian, hạn mức, tên model |
| | `gitops.py`, `report.py`, `files.py` | Nhánh / commit; lời dặn cho Claude + báo cáo; nhận tư liệu, gửi file kết quả |
| An toàn | `policy.py`, `hook.py`, `approvals.py` | Bộ luật allow / deny / ask; hook PreToolUse (lỗi thì chặn); xin phép qua file |
| | `agent.py`, `agent_exec.py`, `winsec.py` | Tài khoản `souler-agent`: tạo, phân quyền NTFS, chạy tiến trình (`CreateProcessWithLogonW` + Job object), Credential Manager |
| Thời gian | `timeplan.py` | Giờ nhắc, giờ yên tĩnh, cách viết ngày giờ tiếng Việt rõ ràng |
| | `deadlines.py`, `gcal.py` | Deadline (hiểu, xác nhận, nhắc, bản tin); Google Calendar (đã code, đang tắt) |
| | `planner.py` | **Bộ xếp lịch thuần tính toán** (không gọi Claude): chỗ trống, chia khung, lượt xếp buổi học → deadline → việc từ từ |
| | `timetable.py` | Thời khoá biểu PDF, giờ bận, việc từ từ, lịch mỗi ngày, duyệt, nhắc khung, Đã làm / Bỏ lỡ |
| | `roadmap.py` | Lộ trình học: đọc mẫu, file `.docx` mẫu, prompt Sonnet, Lưu / Sửa / Bỏ, `study_plan()`, `reflow()`, `/lotrinh` |
| Thông minh | `memory.py`, `weekly.py`, `suggest.py` | Trí nhớ + cuộc trò chuyện + tóm tắt; báo cáo tuần; gợi ý chủ động (câu do code soạn) |
| Máy | `power.py`, `presence.py` | Giữ máy thức, pin / sạc; cửa sổ ẩn nghe Windows báo tắt / ngủ / thức / Away Mode |
| Lưu trữ | `store.py` | SQLite: `tasks`, `kv`, `deadlines`, `reminders_sent`, `busy`, `todos`, `blocks`, `roadmaps`, `roadmap_sessions`, `memories`, `conversations`, `chat_turns`, `materials` |

**Bảng quan trọng để hiểu luồng lịch:** `blocks` là các khung giờ đã duyệt (`kind` = `deadline` | `todo` | `study`,
`status` = `approved` | `done` | `missed` | `cancelled`). Lịch "dự kiến" trên app không lưu: mỗi lần xem, `planner.plan()`
tính lại. `kv` giữ trạng thái nhỏ, ví dụ `plan_day:<ngày>` = `proposed` / `approved` / `skipped`.

### 4.4 App trên máy (`desktop/`)
- `electron/main.cjs`: một cửa sổ, khay, phím tắt toàn máy `Ctrl + Alt + S`, mở cùng Windows (`--hidden`). Tiến trình chính
  đọc `souler-data\app-api.json` (cổng + mã bí mật, sinh mới mỗi lần Souler khởi động) rồi gọi cổng nội bộ. Giao diện không
  bao giờ thấy mã (`preload.cjs` chỉ mở `souler:api`).
- `src/`: React 19 + TypeScript. `App.tsx` (khung + dock), `pages/` (Today, Week, Deadlines, Chat, Commands, Settings),
  `components/` (Dock, Reply = tin trả lời có nút, RichText, TimeInput), `api.ts` (kiểu dữ liệu + gọi API), `replies.tsx`
  (hiện tin trả lời, báo dữ liệu đổi).
- Giao diện theo bản vẽ "Kết hợp 3 · Hai tầng tách bạch": nền than trung tính, các tầng nổi lên rõ, **cyan chỉ dùng cho
  điểm nóng**, không dùng kiểu "AI slop". Màu và kích thước nằm trong `styles.css` (biến CSS), kiểu từng trang ở `ui.css`.

### 4.5 Thư mục trên máy
```
D:\Souler\
├── souler\            ← repo này (code)
├── souler-data\       ← DỮ LIỆU, ngoài git: config.toml, secrets.env, souler.db, app-api.json, logs\, approvals\,
│                         inbox\ (file nhận qua Telegram), desktop\ (dữ liệu Electron)
├── .souler-agent\     ← của tài khoản task: bin\ (claude.exe, uv.exe), cấu hình hook, home\
├── .tools\            ← Python (uv), cache uv / npm / electron, thư mục tạm pytest
├── docs\              ← kế hoạch, file mẫu lộ trình
├── souler-demo\       ← dự án mẫu để thử /task
├── OpenUltron\, ultron-data\  ← tham khảo (bị chặn với task)
├── handoff.md, nhật ký.md     ← tài liệu chuyển giao giữa các session
└── bat-souler.cmd, tat-souler.cmd, mo-souler-app.cmd
```

---

## 5. Công nghệ

| Thành phần | Công nghệ |
|---|---|
| Lõi | Python 3.13 (uv quản lý, `pyproject.toml` + `uv.lock`, build hatchling), asyncio |
| Thư viện Python | httpx (Telegram), pypdf (đọc PDF), google-auth + google-auth-oauthlib (Calendar), tzdata; còn lại là thư viện chuẩn (sqlite3, smtplib, ctypes, zipfile...) |
| Bộ não | Claude Code CLI (cài npm global, gọi thẳng `claude.exe`): Opus cho task, Sonnet cho hỏi đáp / đọc dữ liệu, Haiku cho việc siêu nhỏ |
| An toàn | Hook `PreToolUse` + `policy.py`; tài khoản Windows thường `souler-agent` (`CreateProcessWithLogonW`, Job object, quyền NTFS qua icacls, Credential Manager) |
| Lưu trữ | SQLite (một file `souler.db`), không dùng vector DB (trí nhớ là danh sách mục ngắn + tóm tắt cuộc trò chuyện) |
| Windows | ctypes: `SetThreadExecutionState`, `GetSystemPowerStatus`, cửa sổ ẩn nhận `WM_QUERYENDSESSION` / `WM_POWERBROADCAST`, Away Mode; Task Scheduler (task "Souler") |
| App | Electron 45, React 19, TypeScript, Vite, Base UI (thành phần không kiểu), Motion (chuyển động, tôn trọng "giảm chuyển động"), font Be Vietnam Pro + JetBrains Mono đóng gói sẵn |
| Test | pytest (Claude giả `tests/fake_claude.py`, không tốn lượt dùng; thư mục tạm trên ổ D) |
| Khác | git (Souler tự tạo nhánh / commit), Gmail SMTP + App Password, Telegram Bot API |

---

## 6. Cài đặt và chạy

> **Cài trên máy khác (gói Claude Pro / Max, thư mục bất kỳ):** làm theo [setup.md](setup.md), từng bước một. Phần dưới
> đây là bản tóm tắt cho máy của chủ.

Mọi thứ nằm trên ổ D: code ở `D:\Souler\souler`, dữ liệu / mật khẩu / nhật ký ở `D:\Souler\souler-data` (ngoài git),
Python ở `D:\Souler\.tools`. **Máy phải bật và không ngủ thì mới nhận được việc.**

1. **Python:** `set UV_CACHE_DIR=D:\Souler\.tools\uv-cache` và `set UV_PYTHON_INSTALL_DIR=D:\Souler\.tools\uv-python`, rồi
   `cd D:\Souler\souler` và `uv sync`. Lần đầu chạy `.venv\Scripts\souler init` để tạo `config.toml` mẫu.
2. **Claude Code CLI:** `npm install -g @anthropic-ai/claude-code` (cache npm trên D), đăng nhập gói Claude.
3. **Bot Telegram:** nhắn `@BotFather` → `/newbot` → nhận token.
4. **Gmail:** bật xác minh 2 bước, tạo App Password tại <https://myaccount.google.com/apppasswords>.
5. Điền `D:\Souler\souler-data\secrets.env`:
   ```
   TELEGRAM_BOT_TOKEN=<token>
   GMAIL_ADDRESS=<gmail>
   GMAIL_APP_PASSWORD=<16 ký tự>
   ```
6. Gắn tài khoản Telegram của chủ: `.venv\Scripts\souler telegram-setup`, nhắn `/start` cho bot, gõ `y` để xác nhận.
7. **Tài khoản task riêng** (cần admin một lần): `souler agent-setup` → `claude setup-token` → `souler agent-token` (dán
   token). Kiểm tra: `souler agent-check` (thêm `--live` để hỏi thử một câu). Tạm về tài khoản của chủ: `souler agent-off`.
8. Kiểm tra: `souler test-mail`, `souler doctor`.
9. Chạy: `.venv\Scripts\souler run` (có cửa sổ, Ctrl+C để dừng) hoặc `scripts\start-souler.cmd` (chạy ngầm). Tự chạy cùng
   Windows: `powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -On` (tắt: `-Off`). Tắt / bật nhanh:
   `D:\Souler\tat-souler.cmd`, `bat-souler.cmd`.
10. **App:**
    ```
    cd D:\Souler\souler\desktop
    npm install                              # ELECTRON_CACHE đặt ở D:\Souler\.tools\electron-cache
    node node_modules\electron\install.js    # nếu chưa có node_modules\electron\dist
    npm run build                            # kiểm tra kiểu + build giao diện vào dist\
    npm start                                # hoặc D:\Souler\mo-souler-app.cmd
    ```
11. Google Calendar (tuỳ chọn, đang tắt): tạo OAuth client loại *Desktop app* (bật Calendar API, **Publish app** để quyền
    không hết hạn sau 7 ngày), lưu JSON vào `souler-data\google-client.json`, chạy `souler google-setup`.

---

## 7. Cấu hình

`D:\Souler\souler-data\config.toml` (sửa trên trang Cài đặt của app cũng được; Souler áp dụng ngay):

| Nhóm | Khoá chính (mặc định) |
|---|---|
| Task | `allowed_root` (`D:\Souler`), `task_limit_minutes` (30), `approval_wait_minutes` (15), `blocked_projects`, `task_account` (`souler-agent`), `model` (`opus`) |
| Hỏi đáp | `chat_model` (`sonnet`), `chat_limit_minutes` (5) |
| Deadline | `reminder_offsets` (`4d, 2d, 1d, 5h`), `quiet_hours` (`23:00-07:00`), `quiet_shift_to` (`22:30`), `brief_time` (`07:00`), `timezone` |
| Thời gian biểu | `plan_time` (`21:00`), `travel_minutes` (30), `block_max_minutes` (90), `break_minutes` (15), `daily_max_minutes` (240), `todo_daily_minutes` (60), `block_remind_minutes` (10) |
| Thông minh | `weekly_report_weekday` (6 = Chủ Nhật), `weekly_report_time` (`20:30`), `suggestions` (true) |
| Máy / app | `keep_awake_on_ac` (true), `app_api` (true), `app_api_port` (0 = cổng ngẫu nhiên) |

Bí mật chỉ nằm trong `secrets.env` (token Telegram, Gmail, `CLAUDE_AGENT_TOKEN`). Không ghi bí mật vào `config.toml`.

---

## 8. An toàn

**Lớp 1: bộ luật trong hook.** Mỗi lần Claude Code của `/task` định dùng một công cụ, `souler.hook` chạy `policy.py`:

| Loại | Xử lý |
|---|---|
| Đọc / sửa file trong `D:\Souler` (dự án được phép) | cho phép |
| Mọi thứ đụng tới `souler-data`, kể cả tìm kiếm bao trùm nó (`grep -r x ..`) | luôn chặn |
| Dự án trong `blocked_projects` (code Souler, `.tools`, `ultron-data`…) | không được sửa; đọc thì hỏi chủ |
| Ghi file ngoài `D:\Souler` | chặn |
| Đọc file ngoài `D:\Souler`, lệnh rủi ro (xoá, cài gói, push, mạng...), công cụ lạ | hỏi chủ |
| Hẹn giờ, nhắn ra ngoài, điều khiển phiên khác | chặn |
| Sửa `.claude/settings*.json` (có thể tắt hook) | chặn; lệnh shell nhắc tới thì hỏi |

Bộ luật đoán rủi ro từ nội dung lệnh, nên nó chỉ là **hàng rào**, chưa phải hộp cát cách ly hoàn toàn. Vì vậy có thêm lớp 2.

**Lớp 2: tài khoản Windows `souler-agent`** (tài khoản thường, ẩn khỏi màn hình đăng nhập). Windows tự khoá, kể cả khi lệnh
lọt qua bộ luật:

| Tài khoản task | |
|---|---|
| Sửa các dự án trong `D:\Souler` | được |
| `souler-data`, `ultron-data`, thư mục cá nhân của chủ, ổ D / E ngoài `D:\Souler`, `app-api.json` | không đọc, không ghi |
| Code Souler, `.tools` | chỉ đọc (hook cần chạy code Souler) |
| Ghi câu trả lời xin phép | không (chỉ ghi yêu cầu; Souler ghi câu trả lời) |

Lệnh git của Souler trong dự án cũng chạy dưới tài khoản này, để git hook do task cài không chạy với quyền của chủ.

**Các điểm khác:**
- Bot chỉ nhận tin từ `owner_chat_id`, chat riêng.
- Cổng nội bộ chỉ nghe ở `127.0.0.1`, cần mã bí mật, từ chối yêu cầu từ trình duyệt (header Origin) và Host lạ.
- Nội dung file chỉ là dữ liệu, không phải lệnh cho Claude.
- Trí nhớ không lưu mật khẩu, OTP, số thẻ / tài khoản / CCCD / điện thoại, token.
- Không tự merge, không tự push.

Gỡ tài khoản task (PowerShell admin): `Remove-LocalUser souler-agent`, rồi `icacls <thư mục> /remove souler-agent` cho
`D:\`, `E:\`, `D:\Souler`, `D:\Souler\souler`, `D:\Souler\.tools`, `D:\Souler\ultron-data`.

---

## 9. Phát triển

```
cd D:\Souler\souler
set UV_CACHE_DIR=D:\Souler\.tools\uv-cache
set UV_PYTHON_INSTALL_DIR=D:\Souler\.tools\uv-python
uv sync
.venv\Scripts\python -m pytest -q -o faulthandler_timeout=120     # ~280 test, ~1 phút, Claude giả nên không tốn lượt
cd desktop && npm run build                                       # kiểm tra kiểu + build app
```

**Cách làm việc với chủ dự án** (chi tiết trong `handoff.md`):
- Trả lời tiếng Việt, dễ hiểu. Điểm nào cần thống nhất thì hỏi dạng **trắc nghiệm**.
- **Chưa code cho tới khi chủ nói "bắt đầu".** Mỗi phần làm xong: demo → chủ thử (thường trên điện thoại) → duyệt → mới
  commit. Trước khi commit, đối chiếu với dữ liệu thật (DB, log).
- Mọi thứ cài và lưu ở ổ D.
- Cuối session cập nhật `D:\Souler\handoff.md` (trạng thái, việc tiếp theo) và `D:\Souler\nhật ký.md` (đã làm, lỗi, lý do).

**Lưu ý kỹ thuật:**
- Sửa code Souler xong phải **khởi động lại** (khi không có task `running` / `queued`): `Stop-ScheduledTask -TaskName Souler`
  → dừng `pythonw` còn sót có `souler run` → `Start-ScheduledTask -TaskName Souler`. Sửa giao diện: `npm run build` rồi mở lại app.
- Thêm một lệnh Telegram: xử lý trong `Souler.route()` (`app.py`), thêm vào `HELP` và `COMMANDS`, **và thêm vào trang Lệnh**
  (`desktop/src/pages/Commands.tsx`, ghi rõ dùng được trong Hỏi đáp không).
- Thêm một nút bấm: `callback_data` dạng `<loại>:<việc>:<tham số>` (≤ 64 byte), xử lý trong `dispatch_callback()`. App
  dùng lại đúng đường này qua `POST /api/callback`.
- Việc nền: `Souler._spawn()` (để tin trả lời vẫn về đúng app hay Telegram). Đọc / ghi SQLite chỉ ở luồng chính;
  `asyncio.to_thread` chỉ cho file và git.
- Muốn Claude trả dữ liệu thì bắt trả về một khối có thẻ, rồi code đọc và kiểm tra. Đừng tin chữ tự do. Lời nói của chủ
  về giờ, ngày phải được xác nhận lại (ghi rõ cách hiểu, nhất là "12h AM").
- Lịch: mọi luật xếp nằm trong `planner.py` (hàm thuần, có test riêng). Thay đổi luật thì thêm test ở `tests/test_planner.py`
  / `tests/test_roadmap.py`.
- Git Bash trên máy này: dùng `D:\Souler\souler\.venv\Scripts\python`, in tiếng Việt cần `PYTHONUTF8=1`. Commit: ghi tin
  nhắn ra file tạm rồi `git commit -F <file>`.

---

## 10. Hạn chế đã biết và hướng tiếp theo

v1 đang được dùng thật để tìm chỗ cần thêm. Đã biết:
- App chưa gửi file lên được: thời khoá biểu, lộ trình, tư liệu task chỉ gửi qua Telegram.
- Lộ trình học: làm một phần của buổi nhiều khung rồi bỏ lỡ phần sau thì cả buổi học lại từ đầu. Gợi ý chủ động chưa tính
  buổi học. Mỗi lúc chỉ có một lộ trình.
- Chưa đọc được PDF dạng ảnh chụp (không có OCR).
- Google Calendar đã code nhưng đang tắt (chủ thấy nhắc qua Telegram là đủ).
- Máy phải bật và thức. Gập nắp laptop vẫn có thể làm máy ngủ.
- Bộ luật an toàn đọc nội dung lệnh để đoán rủi ro, nên vẫn cần lớp tài khoản riêng và chủ xem nhánh trước khi gộp.

Đã chốt cho sau (xem `docs\Souler-rieng-tu-v2.md` và `docs\Souler-cong-khai-v2.md`):
- **Giai đoạn 8:** quả cầu nổi (cửa sổ nhỏ, `Ctrl + Alt + Space` để nói), giọng nói (faster-whisper + Kokoro / Edge TTS).
  Phần giọng nói làm ở bản công khai trước.
- **Souler công khai:** bước 0 tạo `souler-public`, bước 1 tách lõi.
- Hoãn: iPhone 6 làm máy con, tin nhắn thoại Telegram, n8n.

---

## 11. Tài liệu liên quan
| File | Nội dung |
|---|---|
| `D:\Souler\handoff.md` | Trạng thái hiện tại, việc dở, việc session sau, quy tắc làm việc |
| `D:\Souler\nhật ký.md` | Từng session: đã làm, lỗi + cách sửa, lý do quyết định; cấu trúc, tech stack |
| `D:\Souler\docs\Souler-rieng-tu-v2.md` | Kế hoạch bản riêng tư (v2: an toàn, thông minh, app, quả cầu) |
| `D:\Souler\docs\Souler-lo-trinh-hoc.md` | Lộ trình học: các điểm đã chốt và kế hoạch |
| `D:\Souler\docs\Souler-cong-khai-v2.md`, `Souler-cong-khai-tong-hop.pdf` | Kế hoạch bản công khai (gia sư) |
| `D:\Souler\docs\souler-cong-khai-tai-su-dung.md` | Phần nào của repo này / OpenUltron dùng lại được cho bản công khai |
| `D:\Souler\docs\mau-lo-trinh-hoc.docx` | File mẫu lộ trình học (giống `/lotrinh mau`) |
