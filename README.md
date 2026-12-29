# Lên lịch đăng bài Fanpage (Web app + Bot Telegram)

Có 2 cách tạo bài, dùng chung 1 database và 1 webhook Make:
- **Web app** ([app.py](app.py)): upload nhiều ảnh/video thẳng lên Cloudinary (không giới hạn 20MB), kéo thả thứ tự ảnh,
  chọn giờ + fanpage, quản lý lịch. Xem mục [Web app](#web-app).
- **Bot Telegram** ([bot.py](bot.py)): như hướng dẫn bên dưới.

Gửi **ảnh + nội dung + thời gian** cho bot Telegram → đến giờ bot tự đăng lên fanpage.

```
Telegram ──> bot.py ──(ảnh)──> Cloudinary
                │
                └─ đến giờ ──> Webhook Make ──> Router ─┬─ có ảnh  → Create a Post with Photos
                                                         └─ chỉ chữ → Create a Post
```

## Cài đặt (Windows)

1. Cài thư viện:
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Tạo file cấu hình:
   ```powershell
   copy .env.example .env
   ```
   Mở `.env` và điền:
   - `TELEGRAM_BOT_TOKEN`: nhắn **@BotFather** → `/newbot` → copy token.
   - `MAKE_WEBHOOK_URL`: URL webhook `DangBaiFanpage` trên Make.
   - `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`: Cloudinary → Dashboard.
     (Hoặc dùng một biến `CLOUDINARY_URL=cloudinary://key:secret@cloud_name` thay cho 3 biến trên.)
   - `ALLOWED_USER_IDS`: để trống lần đầu (xem bước 4).
   - `FANPAGES`: các fanpage được chọn khi đăng, dạng `Tên=PageID;Tên khác=PageID`.
     Có từ 2 fanpage trở lên thì bot hiện nút chọn fanpage (và nút "Tất cả fanpage").
     Trên Make, ô **Page** của 2 module Facebook phải map `{{1.page_id}}`.
3. Chạy bot:
   ```powershell
   .venv\Scripts\python bot.py
   ```
4. Mở bot trên Telegram, gửi `/start` → bot báo **Telegram ID** của bạn.
   Điền ID vào `ALLOWED_USER_IDS` trong `.env`, tắt bot (Ctrl+C) rồi chạy lại.

## Cách dùng

Gửi lần lượt 3 tin nhắn, bot hỏi từng bước:

1. **Ảnh** – gửi ảnh (hoặc gõ `/dangbai` rồi `/boqua` nếu bài chỉ có chữ).
2. **Nội dung** – gửi nội dung bài viết (tối đa 4096 ký tự; `/boqua` nếu bài chỉ có ảnh).
3. **Thời gian** – ví dụ `01/12/2026 09:00`.

Đang soạn mà muốn bỏ: `/huybo`. Bài đang soạn tự hủy sau 30 phút không trả lời.
Ở bước nội dung, gửi ảnh khác để đổi ảnh.

| Thời gian | Nghĩa |
|---|---|
| `01/12/2026 09:00`, `01-12-2026 9h30`, `1/12/26 9h` | ngày giờ đầy đủ |
| `01/12 09:00`, `9h30 01/12` | năm nay (nếu đã qua → năm sau) |
| `21:00` | hôm nay |
| `ngay` / `now` | đăng luôn |

Lệnh: `/dangbai` (bài mới) · `/list` (bài đang chờ) · `/huy 3` (hủy bài #3 đã hẹn) · `/help`.

**Giới hạn:** mỗi bài 1 ảnh (gửi album thì chỉ lấy ảnh đầu).

## Lưu ý

- Bot phải **đang chạy** lúc đến giờ đăng. Tắt máy = không đăng; bật lại bot sẽ đăng bù các bài đã trễ.
  Muốn chạy 24/7 → đưa lên VPS hoặc dịch vụ như Railway/Render/Fly.io.
- Lịch lưu ở `posts.db` (SQLite) – đừng xóa nếu còn bài chờ.
- "📤 Đã gửi sang Make" nghĩa là Make đã nhận; nếu Facebook báo lỗi, xem **History** của scenario trên Make.
- Giữ bí mật `.env` (token bot, Cloudinary secret, URL webhook).

## Web app

### Chạy trên máy (Windows)
1. `.venv\Scripts\pip install -r requirements.txt`
2. Tạo hash mật khẩu: `.venv\Scripts\python hash_password.py`, rồi thêm vào `.env`:
   ```
   ADMIN_USERNAME=admin
   ADMIN_PASSWORD_HASH='$2b$12$...'      # để trong dấu nháy đơn
   SESSION_SECRET=<chuỗi ngẫu nhiên ≥ 32 ký tự>
   SESSION_COOKIE_SECURE=false           # chỉ khi chạy http://localhost
   ```
   (`MAKE_WEBHOOK_URL`, `CLOUDINARY_*`, `FANPAGES` dùng chung với bot.)
3. `.venv\Scripts\uvicorn app:app --port 3000` → mở http://localhost:3000

### Chức năng
- Tạo bài: nội dung (≤ 5.000 ký tự), **≤ 10 ảnh** (kéo thả đổi thứ tự, ảnh đầu là ảnh chính) **hoặc 1 video**
  MP4/MOV ≤ `MAX_VIDEO_MB`. Ảnh được ép JPG. Chọn nhiều fanpage ⇒ mỗi fanpage 1 bài (mỗi bài ≈ 2 credit Make).
- Danh sách: Chờ đăng · Đã đăng · Lỗi · Đã hủy, lọc theo fanpage; Sửa / Hủy (bài chờ), Đăng lại (bài lỗi), Nhân bản.
  Có xem **lịch tháng**.
- Bộ lập lịch chạy trong web (mỗi `CHECK_INTERVAL_SECONDS`), đăng bù bài trễ khi khởi động lại, không đăng trùng.
  Bài thiếu nội dung/media/fanpage bị đánh **Lỗi** chứ không gửi sang Make (request rỗng làm Make tự tắt scenario).
- "Đã gửi Make" = Make đã nhận (`Accepted`), **chưa chắc** đã lên Facebook. Kiểm tra History trên Make nếu nghi ngờ.

### Ghép ảnh (trang **Ghép ảnh**)

Có 2 tab, mỗi tab có folder, chữ và kết quả riêng:
- **1 ảnh**: chọn 1 folder, mỗi ảnh tạo ra lấy ngẫu nhiên 1 ảnh trong folder, cắt vừa khung 1080×1920 rồi chèn chữ.
- **4 ảnh**: ghép 2×2 như bên dưới.

Chọn folder ảnh Người và folder ảnh Tri thức trên máy (tính cả folder con), nhập số ảnh rồi bấm **Ghép ảnh**.
Mỗi ảnh ghép là JPG 1080×1920 gồm 2 ảnh mỗi folder, xếp chéo nhau. Có thể **Đổi ảnh khác**, **Đảo chéo**,
**Tải về** hoặc **Tạo bài** (lúc này ảnh ghép mới được upload lên Cloudinary). Ảnh HEIC bị bỏ qua: hãy đổi sang JPG.
Trên Chrome/Edge máy tính, folder đã chọn được **nhớ cho lần sau** (chỉ lưu quyền mở folder trong trình duyệt, không sao chép ảnh);
ảnh mới thêm vào folder tự được dùng. Trình duyệt có thể hỏi lại quyền: chọn "Cho phép trong mọi lần truy cập".
**Chữ giữa ảnh** (không bắt buộc, không giới hạn độ dài): chữ trắng viền đen ở chính giữa, tự xuống dòng và chỉnh cỡ cho vừa.
Sửa chữ thì các ảnh đã ghép tự cập nhật.

### Video
Mặc định **tắt** (`VIDEO_ENABLED=false`): Make chưa có nhánh video, nên bài video sẽ lọt vào nhánh "Chi chu" và chỉ
đăng chữ. Làm theo [docs/PROMPT_WEB_APP.md](docs/PROMPT_WEB_APP.md) mục 5 (thêm nhánh **Co video** → *Upload a Video*,
sửa filter "Chi chu"), rồi đặt `VIDEO_ENABLED=true`.

### Quản lý fanpage (trang **Fanpage**)
Danh sách fanpage lưu trong database (web và bot dùng chung). `FANPAGES` chỉ nạp **lần đầu**; sau đó thêm/ẩn/đổi tên trên web,
không cần sửa env hay khởi động lại.
- **Đồng bộ từ Make**: app hỏi Make những page mà kết nối Facebook đang có quyền. Page mới về mặc định **ẩn**: bật "Hiện" để dùng.
  Page Make không còn quyền sẽ được đánh dấu đỏ, và bài cho page đó bị chặn (không gửi, để Make không tự tắt scenario).
- **Thêm thủ công**: nhập Page ID + tên (khi chưa dựng scenario đồng bộ).

Thêm page mới: Make → module Facebook → Connection → **Reauthorize**, tích page mới (nếu Facebook có tùy chọn "tất cả trang hiện tại
và tương lai" thì chọn luôn, sau này khỏi Reauthorize) → trên web bấm **Đồng bộ từ Make** → bật "Hiện".

**Scenario "Lay danh sach fanpage (web app)" trên Make** (đã dựng, scenario riêng, không đụng scenario đăng bài):
1. **Webhooks → Custom webhook** `LayDanhSachFanpage` → URL đặt vào `MAKE_PAGES_WEBHOOK_URL`.
2. **Facebook → List Pages**: dùng cùng connection Facebook với scenario đăng bài (trả về mỗi page 1 bundle).
3. **Tools → Text aggregator**: Source module = List Pages, Row separator = *New row*, Text = `{{2.Page ID}}|{{2.Name}}`.
4. **Webhooks → Webhook response**: Status `200`, Body = `{{3.text}}` → mỗi dòng `page_id|tên`.
5. Scenario **Active**, *Immediately as data arrives*. Mỗi lần bấm Đồng bộ tốn vài credit (khoảng 3–4).

### Nhiều tài khoản Make (mỗi tài khoản webhook riêng)
Mỗi tài khoản Make chạy **cùng scenario đăng bài** (Export/Import Blueprint), có **webhook riêng** và phụ trách một nhóm fanpage.
Credit tính riêng từng tài khoản; 1 tài khoản lỗi/tự tắt scenario không ảnh hưởng tài khoản khác.

1. Tài khoản Make mới: **Import Blueprint** → tạo webhook mới (Detect new values, gửi mẫu có `message`, `image_url`, `link`,
   `page_id`, `photos` với `message`/`image_url` rỗng) → tạo connection Facebook (tài khoản quản trị các page đó) → Active.
2. Web → **Fanpage** → *Tài khoản Make* → **Thêm tài khoản** (tên + webhook URL + API key nếu có).
3. Ở từng fanpage chọn **Tài khoản Make** phụ trách.

Khi đăng: bài gửi tới webhook của tài khoản được gán. Fanpage chưa gán dùng `MAKE_WEBHOOK_URL` (mặc định);
nếu cũng không có `MAKE_WEBHOOK_URL` thì bài bị đánh **Lỗi** (không gửi bừa sang tài khoản khác).
Webhook URL là bí mật (ai có URL đều đăng bài được): web chỉ hiện dạng rút gọn `https://hook…/…abcd`.

### Database: Neon Postgres
- Đặt `DATABASE_URL=postgresql://…?sslmode=require` (Neon → Connection string) → app dùng Postgres; để trống → SQLite tại `DB_PATH`.
- Bảng tự tạo khi khởi động. Web và bot dùng chung database; nhiều tiến trình cùng chạy không đăng trùng bài.
- **Chuyển dữ liệu cũ** (bài đã hẹn, fanpage) từ SQLite: trong Terminal của container Coolify chạy
  `python migrate_to_postgres.py /data/posts.db` (sau khi đã đặt `DATABASE_URL`). Chạy lại nhiều lần không bị nhân đôi.
- Test trên Postgres: đặt `TEST_DATABASE_URL` (nên là 1 branch/database Neon **riêng cho test**) rồi chạy pytest;
  mỗi lần chạy tạo schema tạm và xóa sau.

### Chạy song song với bot Telegram
**Chỉ 1 bộ lập lịch trên 1 database.** Web chạy lịch (`WEB_RUN_SCHEDULER=true`) thì bot đặt `BOT_RUN_SCHEDULER=false`
(bot chỉ nhận bài, web đăng). Bot vẫn chỉ được chạy 1 instance/token.

### Triển khai Coolify
- Build pack **Dockerfile** (có sẵn). Port `3000`, gắn domain + HTTPS. Health check: `/healthz`.
- Database: đặt `DATABASE_URL` (Neon). Nếu vẫn dùng SQLite: Persistent Storage mount `/data`, `DB_PATH=/data/posts.db`.
- Biến môi trường như `.env.example`. Với `ADMIN_PASSWORD_HASH` bật **Is Literal** để Coolify không hiểu sai ký tự `$`.
- Chỉ **1 replica**. Dừng bot cũ (hoặc tắt lịch của bot) trước khi bật web.

## Cấu trúc

| File | Vai trò |
|---|---|
| [app.py](app.py) | Web app FastAPI: đăng nhập, API, bộ lập lịch |
| [templates/](templates/), [static/](static/) | Giao diện (Jinja2 + HTMX + Tailwind, upload Cloudinary) |
| [hash_password.py](hash_password.py) | Tạo bcrypt hash cho `ADMIN_PASSWORD_HASH` |
| [bot.py](bot.py) | Bot Telegram, lệnh, vòng kiểm tra lịch (mỗi 30 giây) |
| [parsing.py](parsing.py) | Đọc dòng thời gian + nội dung |
| [storage.py](storage.py) | Lưu bài, fanpage, tài khoản Make (Neon Postgres hoặc SQLite) |
| [migrate_to_postgres.py](migrate_to_postgres.py) | Chuyển dữ liệu SQLite → Postgres |
| [publisher.py](publisher.py) | Upload/ký Cloudinary, kiểm tra + gửi webhook Make |
| [config.py](config.py) | Đọc `.env` |
| [tests/](tests/) | Test (`.venv\Scripts\python -m pytest`) |

## Báo cáo fanpage (follow + lượt xem reel)

Lấy **tên fanpage, số follow và lượt xem 5 reel mới nhất**:
- Bot Telegram: gõ `/baocao`, hoặc đặt `REPORT_TIME=08:00` để bot tự gửi mỗi sáng.
- Web app: mục **Số liệu** trên thanh menu (số liệu lưu tạm 5 phút, bấm **Làm mới** để lấy lại).

Make không làm được việc này: module Facebook Pages không có lệnh liệt kê reel hay xem lượt xem.
Vì vậy app gọi thẳng Facebook Graph API bằng **Page Access Token**. Cách lấy (một lần):

1. Vào <https://developers.facebook.com/apps> → **Create App** → chọn loại **Business** (hoặc "Other" → Business).
   Mở **App settings → Basic**, chép **App ID** và **App Secret** vào `.env` (`FB_APP_ID`, `FB_APP_SECRET`).
2. Mở **Graph API Explorer** (<https://developers.facebook.com/tools/explorer>), chọn app vừa tạo,
   ở **Permissions** thêm `pages_show_list`, `pages_read_engagement`, `read_insights` → **Generate Access Token**,
   tick các fanpage cần báo cáo → chép token (User Token).
3. Chạy và dán token khi được hỏi:
   ```powershell
   .venv\Scripts\python get_page_tokens.py
   ```
   Script đổi sang token dài hạn rồi in dòng `FB_PAGE_TOKENS=...`: dán vào `.env` (và biến môi trường trên Coolify),
   rồi khởi động lại bot/web. Token page lấy kiểu này **không hết hạn**, trừ khi đổi mật khẩu Facebook
   hoặc gỡ quyền app. Khi đó báo cáo sẽ ghi "Token hết hạn": chạy lại bước 2–3.

Bạn là admin của fanpage nên app để ở chế độ Development là đủ, không cần gửi Meta duyệt (App Review).
Lượt xem do Facebook tính, thường trễ vài giờ.
