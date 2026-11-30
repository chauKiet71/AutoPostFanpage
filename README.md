# Bot Telegram lên lịch đăng bài Fanpage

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

## Cấu trúc

| File | Vai trò |
|---|---|
| [bot.py](bot.py) | Bot Telegram, lệnh, vòng kiểm tra lịch (mỗi 30 giây) |
| [parsing.py](parsing.py) | Đọc dòng thời gian + nội dung |
| [storage.py](storage.py) | Lưu lịch trong SQLite |
| [publisher.py](publisher.py) | Upload Cloudinary, gửi webhook Make |
| [config.py](config.py) | Đọc `.env` |
| [tests/](tests/) | Test (`.venv\Scripts\python -m pytest`) |
