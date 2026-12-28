# Souler (riêng tư)

Trợ lý riêng chạy trên máy ở nhà, dùng **Claude Code** làm bộ não. Bạn nhắn task từ điện thoại qua
Telegram, Souler làm trên máy rồi báo cáo qua Telegram và Gmail.

Đã có **giai đoạn 1 (task từ xa)** và **giai đoạn 2 (deadline & nhắc)** trong kế hoạch
`D:\Souler\docs\Souler-rieng-tu-v1.pdf`. Thời gian biểu và quả cầu chưa có.

## Deadline & nhắc nhở

- Nhắn tự nhiên, ví dụ "12h AM ngày 17/12 nộp báo cáo X". Souler (Claude) nhận ra đó là deadline, ghi rõ
  cách hiểu (ví dụ "0:00 Thứ Năm 17/12, nửa đêm giữa Thứ Tư 16/12 và Thứ Năm 17/12"), liệt kê giờ nhắc,
  rồi chờ bạn bấm **Lưu / Sửa / Bỏ**. Lệnh `/deadline <nội dung>` để bắt buộc hiểu là deadline.
- Nhắc tính ngược từ giờ deadline: mặc định trước **4 ngày, 2 ngày, 1 ngày, 5 giờ**. Mốc nào rơi vào giờ
  yên tĩnh **23:00–7:00** thì được dời **sớm** về 22:30 tối hôm trước, không bao giờ dời muộn.
- Máy tắt lúc tới giờ nhắc: bật lại thì chỉ gửi mốc gần nhất (kèm ghi chú nhắc muộn), không dồn nhiều tin.
- Bản tin **7:00** mỗi sáng nhìn trước **24 giờ tới** (deadline 0:00 được báo từ sáng hôm trước) và 7 ngày tới.
- Tới hạn: Souler hỏi đã xong chưa (nút **Xong rồi**). `/deadlines`, `/done <số>`, `/sua <số> [nội dung]`, `/xoa <số>`.
- Ghi vào lịch Google riêng tên **Souler** (Souler chỉ có quyền trên lịch này), kèm thông báo theo đúng các
  giờ nhắc ở trên. Trên iPhone dùng app **Google Calendar** để nhận các thông báo này.

Kết nối Google Calendar (một lần): tạo OAuth client loại *Desktop app* trong Google Cloud Console (bật
Google Calendar API, **Publish app** để quyền không hết hạn sau 7 ngày), tải JSON về
`D:\Souler\souler-data\google-client.json`, rồi chạy `.venv\Scripts\souler google-setup`.
Chưa kết nối thì Souler vẫn nhắc qua Telegram.

## Thời gian biểu

- **Lịch học:** gửi file PDF thời khoá biểu (bản có chữ, có bảng giờ của từng tiết) vào chat với bot, bấm
  **Thời khoá biểu**. Souler tự lấy chữ trong PDF (Claude không được mở file), nhờ Claude đổi tiết ra giờ, rồi đọc lại cho bạn
  bấm Lưu / Sửa / Bỏ. PDF mới thay toàn bộ lịch học cũ. Xem lại: `/lichhoc`.
- **Giờ bận khác:** nhắn tự nhiên ("thứ 7 này 14h-17h mình bận", "tối thứ 3 hằng tuần làm thêm 18h-22h")
  hoặc `/ban <nội dung>`. Xoá: `/xoa b<số>`.
- **Việc từ từ** (không có hạn): "khi nào rảnh thì dọn phòng" hoặc `/viec <nội dung>`; `/viec` xem danh sách;
  `/done v<số>`, `/sua v<số>`, `/xoa v<số>`.
- **Thời lượng:** mỗi deadline và việc từ từ có thời gian làm do Souler đoán (ghi trong tin xác nhận), bạn sửa
  nếu sai (`/sua <số> cần 3 giờ`).
- **Cách xếp** (bằng code, không tốn lượt Claude): trừ lịch học (+30 phút đi lại mỗi đầu), giờ bận, giờ ngủ;
  deadline hạn gần xếp trước, càng sớm càng tốt; khung ≤ 90 phút, nghỉ ≥ 15 phút, ≤ 4 giờ/ngày (ngày sát hạn được
  vượt, có ⚡ cảnh báo; không kịp thì ❗ báo thiếu bao nhiêu). Việc từ từ: một khung ≤ 60 phút/ngày.
- **Duyệt:** 21:00 gửi lịch ngày mai (Duyệt / Sửa / Bỏ qua). Bản tin 7:00 kèm lịch hôm nay; chưa duyệt thì
  gửi đề xuất. `/lich`, `/lich mai`, `/lich lai [mai]` (xếp lại).
- **Nhắc:** trước 10 phút mỗi khung, nút Đã làm / Bỏ lỡ. Không bấm = coi như chưa làm (tối xếp lại).
  Bỏ lỡ = tự xếp lại vào giờ trống còn lại hôm nay và báo.
- Thông số ở phần "Thời gian biểu" trong `config.toml`.

## Souler làm gì

- `/task <dự án> <việc cần làm>`: Souler tạo nhánh git `souler/task-<số>` trong dự án, chạy Claude Code
  tối đa **30 phút** mỗi lượt, commit phần đã làm, rồi báo **trạng thái dự án và lượt dùng** dù xong hay chưa.
  Chưa xong thì bạn bấm **Tiếp tục** (thêm một lượt 30 phút, cùng phiên Claude) hoặc **Kết thúc**.
- Việc rủi ro (xoá file, cài gói, push, lệnh mạng, đụng ngoài `D:\Souler`...) được **nhắn hỏi** bạn,
  chờ tối đa **15 phút**, không trả lời thì tự từ chối.
- Nhắn tin thường (không có `/`) là **hỏi đáp**: Claude trả lời, được tra web, không sửa file.
- `/status`, `/projects`, `/cancel`, `/continue <số> [chỉ dẫn]`, `/end <số>`, `/help`.

Souler không bao giờ tự gộp (merge) nhánh vào nhánh chính và không tự push.

## Gửi / nhận file qua Telegram

- **Gửi tư liệu cho task:** gửi file (PDF, Word, Excel, PowerPoint .docx/.xlsx/.pptx, ảnh .png/.jpg; mỗi file
  ≤ 20 MB, gửi nhiều file một lần được) kèm chú thích `/task <dự án> <việc>`: Souler cất file và giao task luôn.
  Không chú thích: Souler hỏi **Thời khoá biểu** (chỉ khi là một file PDF) / **Tư liệu cho dự án…** / **Bỏ**;
  chọn dự án xong, tin chữ tiếp theo (trong 30 phút) thành task của dự án đó; **Để sau** thì file chờ và tự
  kèm vào `/task <dự án>` lần tới.
- Bản gốc nằm trong `souler-data\inbox`. File chỉ được chép vào `<dự án>\tu-lieu\` lúc task chạy (sau khi đã
  sang nhánh `souler/task-<số>`), nên được commit vào nhánh của task, không vào nhánh chính. Thư mục
  `tu-lieu` mà là liên kết / junction thì Souler không chép và ghi lý do trong báo cáo.
- **Lấy file kết quả:** báo cáo task có nút 📎 cho từng file PDF / Word / Excel / PowerPoint mới hoặc đã sửa
  trên nhánh của task (danh sách lấy từ git, tư liệu bạn gửi không tính); bấm để bot gửi file (≤ 50 MB).
  `/file <số task>` xem và lấy lại sau. Trước khi gửi, Souler so mã băm file trên máy với bản trong commit của
  nhánh task: khác (đã sửa sau đó, dự án sang nhánh khác...) thì không gửi. Mail báo cáo chỉ ghi tên file.

## Cài đặt (một lần)

Mọi thứ nằm trên ổ D: code ở `D:\Souler\souler`, dữ liệu/mật khẩu/nhật ký ở `D:\Souler\souler-data`
(ngoài git), Python ở `D:\Souler\.tools`.

1. **Tạo bot Telegram**: trong Telegram, nhắn `@BotFather` → `/newbot` → đặt tên → nhận *token*.
2. **App Password Gmail**: bật xác minh 2 bước cho Gmail, rồi tạo App Password tại
   <https://myaccount.google.com/apppasswords> (16 ký tự).
3. Mở `D:\Souler\souler-data\secrets.env` và điền:
   ```
   TELEGRAM_BOT_TOKEN=<token từ BotFather>
   GMAIL_ADDRESS=<gmail của bạn>
   GMAIL_APP_PASSWORD=<16 ký tự>
   ```
4. Gắn tài khoản Telegram của bạn làm chủ (chỉ tài khoản này ra lệnh được):
   ```
   cd D:\Souler\souler
   .venv\Scripts\souler telegram-setup
   ```
   rồi nhắn `/start` cho bot và gõ `y` để xác nhận.
5. Kiểm tra: `.venv\Scripts\souler test-mail` và `.venv\Scripts\souler doctor`.
6. Chạy: `.venv\Scripts\souler run` (có cửa sổ, Ctrl+C để dừng) hoặc `scripts\start-souler.cmd` (chạy ngầm).
7. Tự chạy cùng Windows (tuỳ chọn):
   `powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -On` (tắt: `-Off`).

**Quan trọng:** máy phải bật và không ngủ thì mới nhận được task.

## Sẵn sàng, giữ máy thức, báo tắt máy

- Souler khởi động (sau khi đăng nhập Windows) là nhắn Telegram **"✅ Souler đã sẵn sàng nhận task"**, kèm:
  máy vừa bật hay chỉ Souler khởi động lại, pin và sạc, task dở dang, deadline trong 24 giờ tới.
  Chưa có mạng thì Souler thử gửi lại tới khi được. Máy ngủ rồi thức dậy cũng báo lại.
- **Giữ máy thức:** khi **cắm sạc**, Souler chặn máy tự ngủ (màn hình vẫn tự tắt). Khi chạy pin thì máy ngủ
  bình thường, trừ lúc đang làm task. Không đổi cài đặt Windows; tắt Souler là máy ngủ như cũ.
  Rút/cắm sạc thì Souler báo. Gập nắp laptop vẫn có thể làm máy ngủ (tuỳ cài đặt "khi gập nắp" của Windows).
- **Báo tắt máy:** Windows sắp tắt / khởi động lại / đăng xuất / ngủ thì Souler gửi một tin ngắn
  (cố gắng trong vài giây Windows cho phép; mất điện đột ngột thì không kịp báo).
- Người nhà bật máy giúp: bật máy, đăng nhập Windows, chờ tin "sẵn sàng" là giao task được.

## Model và nhãn tin nhắn

- `/task` (sửa code trên máy) dùng `model` (mặc định `opus` = Opus mới nhất).
- Hỏi đáp, hiểu/sửa deadline dùng `chat_model` (mặc định `sonnet`), tiết kiệm lượt dùng hơn.
- `/usage` dùng `haiku` (một câu siêu nhỏ chỉ để lấy số liệu hạn mức).
- Mỗi tin trên Telegram có nhãn ở dòng đầu: `🧠 Opus 5.5`, `🧠 Sonnet 5.5`... khi có dùng Claude
  (tốn lượt dùng), `⚙️ Souler` khi Souler tự xử lý (không tốn lượt).
- Tên `opus`/`sonnet`/`haiku` luôn trỏ tới bản mới nhất mà Claude Code đang cài hỗ trợ. Souler gọi
  Claude Code cài qua npm (không phải bản trong VS Code); cập nhật nó để có model mới:
  `npm install -g @anthropic-ai/claude-code`.

## Cấu hình

`D:\Souler\souler-data\config.toml`: thư mục được phép (`allowed_root`), giới hạn mỗi lượt
(`task_limit_minutes`), thời gian chờ duyệt (`approval_wait_minutes`), các dự án bị cấm giao task
(`blocked_projects`, mặc định chặn chính Souler), tài khoản Windows chạy task (`task_account`).

## An toàn: Souler chặn và hỏi thế nào

Mỗi lần Claude Code định dùng công cụ, hook `souler.hook` chạy bộ luật `souler/policy.py`:

| Loại | Xử lý |
|---|---|
| Đọc/sửa file trong `D:\Souler` | cho phép |
| Bất cứ thứ gì đụng tới `souler-data` (mật khẩu, câu trả lời xin phép), kể cả tìm kiếm bao trùm nó (`grep -r x ..`) | luôn chặn |
| Thư mục trong `blocked_projects` (chính code Souler, `ultron-data`...) | không được sửa; đọc thì hỏi bạn |
| Ghi file ngoài `D:\Souler` | chặn |
| Đọc file ngoài `D:\Souler`, lệnh rủi ro, công cụ lạ | hỏi bạn |
| Hẹn giờ, nhắn ra ngoài, điều khiển phiên khác | chặn |

| Sửa `.claude/settings*.json` (có thể tắt hook) | chặn; lệnh shell nhắc tới thì hỏi bạn |

Giới hạn cần biết: bộ luật đọc nội dung lệnh để đoán rủi ro, nó là **hàng rào**, không phải hộp cát
cách ly hoàn toàn. Một lệnh được viết vòng vo vẫn có thể lọt. Vì vậy có thêm lớp thứ hai bên dưới
(tài khoản task riêng), Souler chỉ làm trên nhánh riêng, và bạn nên xem lại thay đổi trước khi gộp.

## Trí nhớ, ngữ cảnh, báo cáo tuần, gợi ý

| Phần | Cách hoạt động |
|---|---|
| Trí nhớ | Khi hỏi đáp, Claude gắn thẻ `<souler-memory>` nếu bạn nói điều lâu dài về mình (không tốn thêm lượt gọi). Souler bỏ thẻ khỏi câu trả lời, chặn thông tin nhạy cảm (mật khẩu, OTP, số thẻ / tài khoản / CCCD / điện thoại, token), bỏ trùng, tách mục bị gộp, rồi nhắn "💾 Đã nhớ" kèm nút Quên đi. |
| `/nho` | Xem · `/nho <nội dung>` thêm · `/nho code <nội dung>` thêm mục về code · `/nho xoa <số>` xoá |
| Ai thấy trí nhớ | Hỏi đáp và báo cáo tuần: toàn bộ. `/task`: chỉ các mục `[code]`. |
| Cuộc trò chuyện | Luôn có một cuộc đang mở, dùng chung cho Telegram và app. Chỉ sang cuộc mới khi bạn bấm "Cuộc trò chuyện mới" trên app hoặc gõ `/moi` (bỏ luật 30 phút từ 20/12). Lúc đó Haiku đặt tên + tóm tắt 1-3 câu cuộc vừa xong (và nhặt điều đáng nhớ bị sót; trong giờ yên tĩnh chỉ lưu, không nhắn). Tóm tắt các cuộc trong 7 ngày được đưa vào mỗi lần hỏi đáp; cuộc cũ xem lại được trên app trong 30 ngày. Cuộc dài (từ 40 lượt hoặc mở quá 3 ngày) thì Souler nhắc một lần kèm nút "Mở cuộc mới". |
| Báo cáo tuần | Chủ Nhật 20:30 (`weekly_report_weekday`, `weekly_report_time`), hoặc `/tuan`: task, deadline (đúng hạn / trễ / quá hạn), giờ làm so với kế hoạch, 7 ngày tới, kèm 2-3 câu nhận xét của model hỏi đáp. |
| Gợi ý | Deadline chậm tiến độ, tuần tới quá tải, rảnh ≥ 2 giờ. Tối đa 2 lần/ngày, cách nhau ≥ 3 giờ, chỉ 08:00–20:30. Code soạn câu, không gọi Claude. Tắt: `suggestions = false`. |

## App Souler trên máy (giai đoạn 7)

Ngồi ở máy thì dùng app thay cho gõ lệnh Telegram; Telegram vẫn chạy như cũ khi ra ngoài.

| | |
|---|---|
| Mở | `Ctrl + Alt + S` ở bất cứ đâu (hiện / ẩn). App tự mở cùng Windows và chạy ngầm ở khay; bấm X = thu xuống khay. Thoát hẳn: chuột phải biểu tượng ở khay → Thoát hẳn. Mở lại: bấm đúp `D:\Souler\mo-souler-app.cmd`. |
| Hôm nay | Việc đang diễn ra (chữ lớn, đếm ngược), cả ngày theo trục thời gian, deadline sắp tới, gợi ý khoảng rảnh. Đã làm / Bỏ lỡ cho khung đang chạy. |
| Lịch tuần | Lưới 7 ngày: lịch học, giờ bận, khung đã duyệt, khung **dự kiến** (nét đứt, Souler xếp thử, chưa duyệt), vạch hạn deadline. Bấm một khung để xem / đánh dấu; "Lập lịch ngày mai" gửi lịch để duyệt ngay trong app. |
| Deadline | Thêm bằng lời (Souler hỏi lại Lưu / Sửa / Bỏ), sửa trực tiếp bằng form (tên, hạn, thời lượng, mốc nhắc, ghi chú), đánh dấu xong, xoá. |
| Hỏi đáp | **Chung một cuộc trò chuyện với Telegram** (cùng ngữ cảnh, trí nhớ); mỗi tin ghi nguồn "qua Telegram" / "trên máy". Trả lời gửi từ app chỉ hiện trong app. Cột trái: cuộc đang mở và các cuộc đã kết thúc (tên, tóm tắt, xem lại toàn văn). "Cuộc trò chuyện mới" (có hỏi xác nhận) kết thúc cuộc hiện tại và báo sang Telegram. Xoá từng cuộc cũ hoặc tất cả cuộc cũ: xoá hết dấu vết (toàn văn, tên, tóm tắt trong Souler; file phiên Claude Code trên ổ C, khoảng 270 KB/cuộc; các dòng trong `logs\chat.jsonl`), trí nhớ `/nho` giữ nguyên. Cuộc quá 30 ngày được dọn theo cùng cách. |
| Lệnh | Tất cả lệnh và cách nhắn, chia theo nhóm (task, file, hỏi đáp, deadline, thời gian biểu, lộ trình học, trí nhớ), ghi công dụng và **dùng được trong ô Hỏi đáp của app không** (Hỏi đáp / một phần: kết quả gửi về Telegram / chỉ Telegram: cần gửi file lên). Tìm, lọc; nút **Dùng** điền sẵn lệnh vào ô Hỏi đáp (chưa gửi). |
| Cài đặt | Ghi vào `config.toml` (giữ chú thích), Souler áp dụng ngay không cần khởi động lại. "Mở cùng Windows" áp dụng ngay. |

**Cách app nói chuyện với Souler:** Souler mở cổng nội bộ chỉ trên `127.0.0.1` (cổng ngẫu nhiên). Số cổng và mã
bí mật (sinh mới mỗi lần Souler khởi động) nằm trong `souler-data\app-api.json`, chỉ tài khoản của bạn đọc được.
Tiến trình chính của app đọc file đó và gọi cổng; giao diện không thấy mã. Cổng từ chối yêu cầu thiếu / sai mã,
yêu cầu từ trình duyệt (có header Origin) và Host lạ. `souler agent-check` kiểm tra thêm: tài khoản task đọc
`app-api.json` bị chặn, gọi cổng bị từ chối (401). Tắt cổng: `app_api = false`.

Mã nguồn app: `desktop\` (Electron + React + TypeScript, Vite, Base UI, Motion; font Be Vietnam Pro + JetBrains
Mono đóng gói sẵn). Dữ liệu của app (cache, vị trí trang): `souler-data\desktop`.

```
cd D:\Souler\souler\desktop
npm install                          # ELECTRON_CACHE đã đặt sang D:\Souler\.tools\electron-cache
node node_modules\electron\install.js   # nếu chưa có node_modules\electron\dist (npm này không tự chạy)
npm run build                        # kiểm tra kiểu + build giao diện vào dist\
npm start                            # chạy app
```

## Tài khoản Windows riêng cho task (lớp bảo vệ thứ hai)

`/task` chạy dưới tài khoản thường `souler-agent` (không phải admin, ẩn khỏi màn hình đăng nhập).
Windows tự khoá, kể cả khi lệnh lọt qua bộ luật:

| Tài khoản task | |
|---|---|
| Sửa các dự án trong `D:\Souler` | được |
| `souler-data`, `ultron-data`, thư mục cá nhân của bạn, các ổ D: E: ngoài `D:\Souler` | không đọc, không ghi |
| Code Souler (`souler`), `.tools` | chỉ đọc (hook cần chạy code Souler) |
| Tạo / xoá file ngay ở gốc `D:\Souler` | không |
| Ghi câu trả lời xin phép | không (chỉ gửi được yêu cầu, Souler ghi câu trả lời) |

Lệnh git của Souler trong dự án cũng chạy dưới tài khoản này, để git hook / cấu hình do task cài vào
không bao giờ chạy với quyền của bạn. Hỏi đáp, đọc PDF lịch, hiểu deadline vẫn chạy dưới tài khoản của bạn.

Mọi thứ của tài khoản task nằm ở `D:\Souler\.souler-agent` (bản `claude.exe`, `uv.exe` Souler tự chép và
cập nhật khi khởi động; `home\` chứa cấu hình Claude, file tạm, cache). Mật khẩu tài khoản nằm trong
Windows Credential Manager; token Claude (`CLAUDE_AGENT_TOKEN`) nằm trong `secrets.env`.

Cài đặt (một lần, cần quyền admin):

```
souler agent-setup     # tạo tài khoản, đặt quyền thư mục (hộp thoại UAC, chặn ổ D/E mất vài phút)
claude setup-token     # lấy token Claude (mở trình duyệt), copy token sk-ant-...
souler agent-token     # dán token: Souler thử một câu Haiku rồi bật tài khoản task
```

Sau đó khởi động lại Souler. Kiểm tra: `souler agent-check` (thêm `--live` để hỏi Claude một câu siêu nhỏ),
`souler doctor` cũng chạy các kiểm tra này. Tạm quay về tài khoản của bạn: `souler agent-off`.

Gỡ hẳn (PowerShell admin): `Remove-LocalUser souler-agent`, rồi `icacls <thư mục> /remove souler-agent`
cho `D:\`, `E:\`, `D:\Souler`, `D:\Souler\souler`, `D:\Souler\.tools`, `D:\Souler\ultron-data`.

## Phát triển

```
cd D:\Souler\souler
set UV_CACHE_DIR=D:\Souler\.tools\uv-cache
set UV_PYTHON_INSTALL_DIR=D:\Souler\.tools\uv-python
uv sync
.venv\Scripts\python -m pytest -q
```
Test dùng Claude giả (`tests/fake_claude.py`) nên không tốn lượt dùng.
