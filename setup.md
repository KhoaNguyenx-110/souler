# Cài Souler trên máy của bạn

Hướng dẫn này dành cho người muốn chạy Souler trên **máy Windows của mình** bằng **gói Claude Pro** (hoặc Max). Làm hết
các bước mất khoảng 45–60 phút. Xong rồi, bạn sẽ có:

- một bot Telegram **chỉ nghe lời bạn**: giao task code từ xa, hỏi đáp, nhắc deadline, xếp thời gian biểu và lộ trình học;
- app Souler trên máy (Electron) dùng chung dữ liệu với bot.

Souler là gì, có những chức năng nào và chạy ra sao: xem [README.md](README.md). File này chỉ nói về cài đặt.

> Souler nói tiếng Việt và mặc định dùng giờ Việt Nam. Mọi thứ chạy trên máy của bạn. Souler không gửi dữ liệu của bạn đi
> đâu, trừ Telegram, Gmail (nếu bật) và Claude.

---

## Cần chuẩn bị

| Thứ cần có | Ghi chú |
|---|---|
| Máy Windows 10 / 11, 64-bit | Máy phải **bật và không ngủ** thì mới nhận việc. Souler tự giữ máy thức khi cắm sạc |
| Quyền admin trên máy | Chỉ cần **một lần**, lúc tạo tài khoản Windows riêng cho task (bước 9) |
| Gói **Claude Pro** hoặc Max | Souler gọi Claude Code bằng gói của bạn, không cần API key. Đọc thêm phần [Lưu ý cho gói Pro](#lưu-ý-cho-gói-pro) |
| Tài khoản Telegram trên điện thoại | Để tạo bot riêng và ra lệnh |
| Gmail có bật xác minh 2 bước | **Tuỳ chọn**: để nhận báo cáo task qua mail. Không có thì báo cáo vẫn về Telegram |
| Khoảng 3 GB trống | Python, thư viện, Electron, Claude Code |

---

## Bước 0. Chọn thư mục gốc

Souler cần **một thư mục gốc** (gọi tắt là `GỐC`) chứa code, dữ liệu và các dự án bạn sẽ giao task:

```
GỐC\
├── souler\          ← code (repo này)
├── souler-data\     ← dữ liệu của bạn: cấu hình, mật khẩu, database, nhật ký (KHÔNG đưa vào git)
├── .tools\          ← Python và cache
└── <các dự án>\     ← mỗi thư mục con là một dự án giao được /task
```

- **Cách dễ nhất: `GỐC` = `D:\Souler`.** Đây là chỗ mặc định trong code. Đặt ở đây thì **không phải cấu hình thêm gì**.
- Máy không có ổ D, hoặc bạn muốn để chỗ khác (ví dụ `E:\Souler`), cũng được. Chỉ cần làm thêm hai việc ở bước 3 và bước 4.
- Nên chọn **ổ không phải ổ C**. Lý do: lúc cài tài khoản task, Souler khoá tài khoản đó khỏi mọi ổ khác ngoài ổ hệ thống.
  Nếu `GỐC` nằm trên ổ C thì vẫn chạy được, nhưng tài khoản task đọc được các file công khai trên ổ C (như Program Files).
  Nó vẫn không đọc được thư mục cá nhân của bạn.

Trong hướng dẫn dưới đây, chỗ nào ghi `GỐC` thì bạn thay bằng thư mục của mình, ví dụ `D:\Souler`.

---

## Bước 1. Cài công cụ

Mở **PowerShell** (không cần quyền admin) và cài lần lượt:

1. **Git**: tải ở <https://git-scm.com/download/win>, cài mặc định.
2. **Node.js 22 LTS trở lên**: tải ở <https://nodejs.org>. App dùng Electron 45 và Vite 8, nên Node cũ hơn sẽ không build được.
3. **uv** (quản lý Python):
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
4. **Claude Code**: cài qua npm, vì Souler tìm `claude.exe` ở chỗ npm cài:
   ```powershell
   npm install -g @anthropic-ai/claude-code
   ```
5. **Đăng nhập Claude Code bằng gói Pro**: gõ `claude`, chọn đăng nhập bằng tài khoản Claude (gói đăng ký, không phải API key),
   làm theo trình duyệt. Thấy giao diện Claude Code là xong, gõ `/exit` để thoát.

Đóng PowerShell rồi mở lại, để Windows nhận các lệnh vừa cài. Kiểm tra:
```powershell
git --version; node --version; uv --version; claude --version
```

---

## Bước 2. Lấy code về

```powershell
mkdir GỐC
git clone https://github.com/KhoaNguyenx-110/souler.git GỐC\souler
```

> Repo chỉ có code. **Không có** token bot, Gmail, chat id hay dữ liệu của ai cả: những thứ đó nằm trong `souler-data`
> trên từng máy và không bao giờ được đưa lên git. Ở các bước 4–7 bạn tự tạo bot, tự điền bí mật **của bạn**. Đừng xin
> `souler-data` của người khác, và đừng commit `souler-data` của bạn.

---

## Bước 3. Cài Python và thư viện

Python **phải nằm trong `GỐC\.tools\uv-python`**. Tài khoản task (bước 9) chạy bộ luật an toàn bằng chính Python này. Nếu
Python nằm trong thư mục cá nhân của bạn, tài khoản đó không đọc được, và task nào cũng bị chặn.

```powershell
# Ghi nhớ lâu dài (các cửa sổ mở sau đều dùng). Thay GỐC bằng thư mục của bạn.
setx UV_CACHE_DIR "GỐC\.tools\uv-cache"
setx UV_PYTHON_INSTALL_DIR "GỐC\.tools\uv-python"
setx npm_config_cache "GỐC\.tools\npm-cache"
setx ELECTRON_CACHE "GỐC\.tools\electron-cache"

# Chỉ khi GỐC KHÁC D:\Souler: báo cho Souler và app biết thư mục dữ liệu nằm ở đâu.
setx SOULER_DATA "GỐC\souler-data"
```

`setx` chỉ áp dụng cho cửa sổ mở **sau** đó. Hãy **đóng PowerShell, mở lại**, rồi chạy:

```powershell
cd GỐC\souler
uv sync
```

`uv sync` tự tải Python 3.13 vào `.tools\uv-python` và tạo `.venv`. Sau đó nên **đăng xuất Windows rồi đăng nhập lại** một
lần. Như vậy Task Scheduler (bước 11) cũng nhận biến `SOULER_DATA`.

---

## Bước 4. Tạo cấu hình

```powershell
cd GỐC\souler
.venv\Scripts\souler init
```

Lệnh này tạo `GỐC\souler-data\config.toml` và `GỐC\souler-data\secrets.env`.

**Nếu `GỐC` khác `D:\Souler`:** mở `config.toml`, sửa dòng `allowed_root` cho đúng thư mục của bạn. Giữ dấu nháy đơn và
dùng **một** dấu `\`:
```toml
allowed_root = 'E:\Souler'
```

**Nếu bạn không ở múi giờ Việt Nam:** sửa thêm `timezone`, ví dụ `timezone = 'Asia/Tokyo'`.

---

## Bước 5. Tạo bot Telegram

1. Trên Telegram, nhắn cho **@BotFather**: `/newbot`. Đặt tên hiển thị, rồi đặt username (phải kết thúc bằng `bot`).
2. BotFather gửi lại một **token** dạng `123456789:AA...`. Token này là chìa khoá điều khiển bot: **đừng gửi cho ai**.
3. Mở `GỐC\souler-data\secrets.env` bằng Notepad, điền vào sau dấu `=`:
   ```
   TELEGRAM_BOT_TOKEN=123456789:AA...
   ```

---

## Bước 6. Gmail (tuỳ chọn)

Bỏ qua bước này nếu chỉ cần Telegram.

1. Bật **xác minh 2 bước** cho tài khoản Google.
2. Vào <https://myaccount.google.com/apppasswords>, tạo một App Password (đặt tên "Souler"). Bạn nhận 16 ký tự.
3. Điền vào `secrets.env`:
   ```
   GMAIL_ADDRESS=ban@gmail.com
   GMAIL_APP_PASSWORD=abcdefghijklmnop
   ```
   (viết liền 16 ký tự, không cần dấu cách). Muốn mail gửi đến địa chỉ khác thì điền `mail_to` trong `config.toml`.
4. Thử: `.venv\Scripts\souler test-mail`.

---

## Bước 7. Gắn bot với tài khoản Telegram của bạn

Bot chỉ nhận lệnh từ **đúng một** tài khoản Telegram. Để Souler biết đó là bạn:

```powershell
.venv\Scripts\souler telegram-setup
```

Trong 5 phút, mở Telegram và nhắn `/start` cho bot của bạn. PowerShell sẽ hiện tên tài khoản vừa nhắn. Gõ `y` để xác nhận.
Souler ghi `owner_chat_id` vào `config.toml`. Tin nhắn từ mọi người khác sẽ bị bỏ qua.

---

## Bước 8. Tạo dự án đầu tiên để thử `/task`

Mỗi thư mục con trong `GỐC` là một dự án (trừ `souler`, `souler-data`, `.tools`, và các thư mục bắt đầu bằng dấu `.`).
Dự án phải là một repo git. Tạo một dự án nhỏ để thử:

```powershell
mkdir GỐC\souler-demo
cd GỐC\souler-demo
git init
"# Dự án thử Souler" | Out-File README.md -Encoding utf8
git add .; git -c user.name=Souler -c user.email=souler@localhost commit -m "Khởi tạo"
```

Muốn giao task cho dự án thật thì chép hoặc clone dự án vào `GỐC`.

---

## Bước 9. Tài khoản Windows riêng cho task (nên làm)

Khi chạy `/task`, Claude Code tự sửa file và chạy lệnh trên máy của bạn mà không có ai ngồi canh. Souler có hai lớp bảo vệ:
một bộ luật kiểm tra từng hành động, và một **tài khoản Windows thường tên `souler-agent`** để Windows tự khoá những chỗ ngoài
`GỐC`. Lớp thứ hai cần cài một lần:

```powershell
cd GỐC\souler
.venv\Scripts\souler agent-setup
```

- Windows hiện hộp thoại UAC (xin quyền admin): bấm **Yes**. Bước chặn các ổ đĩa khác có thể mất vài phút.
- Mật khẩu của tài khoản này là ngẫu nhiên, được cất trong Windows Credential Manager. Tài khoản bị ẩn khỏi màn hình đăng nhập.

Tài khoản task cần **token Claude riêng**, vì nó không dùng được phiên đăng nhập của bạn:

```powershell
claude setup-token
```

Lệnh này mở trình duyệt, đăng nhập bằng gói Pro, rồi in ra một token bắt đầu bằng `sk-ant-`. Chép token đó, rồi:

```powershell
.venv\Scripts\souler agent-token
```

Dán token (ký tự gõ vào không hiện), rồi bấm Enter. Souler hỏi thử Claude một câu siêu nhỏ dưới tài khoản task. Mọi dòng đều
`[OK]` thì tài khoản task đã bật.

- Kiểm tra lại lúc nào cũng được: `souler agent-check` (thêm `--live` để hỏi thử Claude).
- Muốn tạm cho task chạy dưới tài khoản của bạn (chỉ còn bộ luật bảo vệ): `souler agent-off`.

> Bỏ qua bước 9 thì Souler vẫn chạy, nhưng `/task` chỉ được bảo vệ bằng bộ luật. Bộ luật đoán rủi ro từ nội dung lệnh nên
> không kín bằng tài khoản riêng.

---

## Bước 10. Kiểm tra tổng thể

```powershell
.venv\Scripts\souler doctor
```

Mọi dòng phải là `[OK]`. Riêng `[--]` (Google Calendar, tuỳ chọn) thì không sao. Dòng `[!!]` Gmail chỉ là lời nhắc nếu bạn
bỏ qua bước 6.

---

## Bước 11. Chạy Souler

**Chạy thử có cửa sổ** (thấy nhật ký trực tiếp, `Ctrl + C` để dừng):
```powershell
.venv\Scripts\souler run
```

Trên Telegram sẽ có tin **"✅ Souler đã sẵn sàng nhận task"**. Dừng bản chạy thử trước khi chuyển sang chạy ngầm.

**Tự chạy mỗi khi đăng nhập Windows** (chạy ngầm, không cửa sổ, không cần admin):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -On     # tắt: -Off
Start-ScheduledTask -TaskName Souler                                    # chạy luôn, khỏi chờ đăng nhập lại
```

Souler chỉ chạy **sau khi có người đăng nhập Windows**. Sau mỗi lần máy khởi động lại, hãy đăng nhập vào máy.

**Khởi động lại Souler** (ví dụ sau khi sửa `config.toml` bằng tay hoặc cập nhật code):
```powershell
Stop-ScheduledTask -TaskName Souler
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'souler run' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-ScheduledTask -TaskName Souler
```

Nhật ký nằm ở `GỐC\souler-data\logs\souler.log`.

---

## Bước 12. App trên máy (tuỳ chọn)

```powershell
cd GỐC\souler\desktop
npm install
node node_modules\electron\install.js     # chỉ khi thiếu node_modules\electron\dist
npm run build
npm start
```

- App chạy ngầm ở khay hệ thống. Bấm `Ctrl + Alt + S` để hiện hoặc ẩn. Bấm X thì app chỉ thu xuống khay. Muốn thoát hẳn,
  chuột phải biểu tượng ở khay.
- Muốn app tự mở cùng Windows: vào trang **Cài đặt** của app, bật **"Mở cùng Windows"**.
- Lần sau mở app không cần build lại. Chạy `npm start` trong `desktop`, hoặc tạo shortcut tới
  `desktop\node_modules\electron\dist\electron.exe` với tham số là đường dẫn thư mục `desktop`.
- App cần Souler đang chạy. Nếu Souler khởi động lại, app tự kết nối lại.

---

## Lưu ý cho gói Pro

Gói Pro có **hạn mức dùng thấp hơn** gói Max, và hạn mức này dùng chung với Claude trên web và điện thoại của bạn.

| Việc | Model mặc định | Lời khuyên với gói Pro |
|---|---|---|
| `/task` (sửa code) | `model = 'opus'` | Tốn lượt nhất. Nếu hết lượt nhanh, hoặc Claude Code báo không dùng được Opus, đổi thành `model = 'sonnet'` |
| Hỏi đáp, đọc deadline / PDF / lộ trình | `chat_model = 'sonnet'` | Giữ nguyên |
| `/usage`, tóm tắt cuộc trò chuyện | `haiku` | Không cần đổi |

- Đổi trên trang **Cài đặt** của app (áp dụng ngay), hoặc sửa `config.toml` rồi khởi động lại Souler.
- Mỗi lượt task tối đa 30 phút (`task_limit_minutes`). Với gói Pro, nên giao task nhỏ, rõ ràng.
- Gõ `/usage` trên Telegram để xem còn bao nhiêu lượt.
- Tin nào có dòng đầu `🧠 <model>` là có gọi Claude (tốn lượt). Tin có `⚙️ Souler` là Souler tự trả lời bằng code (không tốn lượt).
- Xếp lịch, nhắc deadline, nhắc giờ học đều do code làm, không tốn lượt. Chỉ lúc **đọc** lời nói hoặc file mới gọi Claude.

---

## Thử nhanh sau khi cài

Nhắn cho bot trên Telegram:

| Gửi | Kết quả mong đợi |
|---|---|
| `/help` | Danh sách lệnh theo nhóm |
| `Xin chào, bạn làm được gì?` | Trả lời hỏi đáp, dòng đầu `🧠 sonnet` |
| `Thứ 6 tuần này 17h nộp báo cáo thử` | Souler ghi lại cách hiểu ngày giờ, kèm nút **Lưu / Sửa / Bỏ** |
| `/projects` | Thấy `souler-demo` |
| `/task souler-demo Thêm một dòng giới thiệu vào README` | Chạy trên nhánh `souler/task-1`, rồi báo cáo kết quả |
| `/lotrinh mau` | Nhận file Word mẫu để viết lộ trình học |

Souler **không bao giờ tự merge hay push**. Kết quả task nằm trên nhánh `souler/task-<số>` của dự án. Bạn xem rồi tự gộp.
Trang **Lệnh** trong app có đủ mọi lệnh và công dụng.

---

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `doctor` báo "Không tìm thấy claude.exe" | Cài Claude Code bằng `npm install -g @anthropic-ai/claude-code`, mở lại PowerShell |
| Bot im lặng | Souler chưa chạy (xem `souler.log`), hoặc bạn nhắn từ tài khoản khác với lúc `telegram-setup`. Chỉ chat riêng mới được nhận, không nhận trong group |
| "Souler đã đang chạy ở một cửa sổ/tiến trình khác" | Đang có một bản chạy ngầm. Dừng nó (lệnh ở bước 11) trước khi chạy `souler run` |
| App báo "Souler chưa chạy" | Bật Souler. Nếu `GỐC` khác `D:\Souler`, kiểm tra biến `SOULER_DATA` (gõ `echo $env:SOULER_DATA`) và đăng xuất / đăng nhập lại |
| Task nào cũng bị chặn ngay, hoặc `agent-check` báo lỗi Python | Python không nằm trong `GỐC\.tools\uv-python`. Đặt lại `UV_PYTHON_INSTALL_DIR` (bước 3), xoá `.venv`, chạy lại `uv sync` rồi `souler agent-setup` |
| `agent-token` báo token sai | Chạy lại `claude setup-token` và chỉ dán **một** token (bắt đầu bằng `sk-ant-`) |
| Task dừng giữa chừng vì hết lượt | Hạn mức gói Pro đã hết. Chờ hạn mức mở lại, rồi bấm **Tiếp tục**. Có thể đổi `model` sang `sonnet` |
| Mail không gửi được | Phải dùng **App Password**, không dùng mật khẩu Gmail thường. Xác minh 2 bước phải đang bật |
| Đọc thời khoá biểu PDF ra sai hoặc trống | PDF dạng ảnh chụp thì chưa đọc được (chưa có OCR). Dùng PDF có chữ chọn được |

---

## Gỡ Souler

1. Tắt tự chạy: `powershell -ExecutionPolicy Bypass -File scripts\autostart.ps1 -Off`, rồi dừng Souler (bước 11).
2. Nếu đã làm bước 9, mở PowerShell **admin**:
   ```powershell
   Remove-LocalUser souler-agent
   icacls GỐC /remove souler-agent
   icacls GỐC\souler /remove souler-agent
   icacls GỐC\.tools /remove souler-agent
   icacls D:\ /remove souler-agent      # làm với mọi ổ không phải ổ C (D:\, E:\ ...)
   ```
3. Xoá thư mục `GỐC`. Muốn bỏ hẳn bot thì nhắn `/deletebot` cho @BotFather.
