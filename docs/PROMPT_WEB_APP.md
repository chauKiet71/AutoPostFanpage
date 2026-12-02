# Prompt phát triển: Web app lên lịch đăng bài Fanpage (ảnh + video)

> Copy toàn bộ file này cho dev hoặc cho AI coding agent (Claude Code, Cursor…).
> Không chứa secret: mọi URL/token/key lấy từ biến môi trường.

---

## 1. Mục tiêu

Xây một **web app** cho phép tôi (1 người dùng, chủ fanpage) **upload ảnh/video, viết nội dung,
chọn thời gian và chọn fanpage** để hệ thống **tự đăng lên Facebook Fanpage đúng giờ**.
Web app thay thế (hoặc chạy song song với) bot Telegram hiện có, để bỏ giới hạn 20MB của Telegram
và có giao diện quản lý lịch tiện hơn.

## 2. Hệ thống đang chạy (PHẢI tương thích, KHÔNG thay Make)

Repo hiện tại: `chauKiet71/AutoPostFanpage` (nhánh `master`), Python 3.12, bot Telegram
(`python-telegram-bot`). Các module dùng lại được:

| File | Dùng lại cho web app |
|---|---|
| `storage.py` | Lưu lịch trong SQLite: bảng `posts` (id, chat_id, message, image_url, images JSON, scheduled_at UTC ISO, status, error, created_at, posted_at, page_id, page_name). Có `claim_due()` đánh dấu `posting` để không đăng trùng, và tự đưa `posting` về `pending` khi khởi động lại. |
| `publisher.py` | `upload_image()` lên Cloudinary, `send_to_make()` gửi JSON sang webhook Make. |
| `config.py` | Đọc `.env`, gồm `parse_fanpages()` cho biến `FANPAGES`. |
| `parsing.py` | Đọc chuỗi thời gian tiếng Việt (có thể không cần nếu web dùng date picker). |
| `tests/` | pytest, 55 test, phải giữ xanh. |

Luồng đăng hiện tại:

```
App (bot/web) ──POST JSON──> Webhook Make ──> Router ─┬─ "Chi chu": Create a Post
                                                      └─ "Co anh":  Create a Post with Photos
```

### 2.1. Hợp đồng webhook Make (payload JSON, UTF-8)

```json
{
  "message":   "Nội dung bài (giữ nguyên xuống dòng, emoji)",
  "page_id":   "1564872973381111",
  "image_url": "https://res.cloudinary.com/.../anh1.jpg",
  "photos":    [{"type": "url", "url": "https://.../anh1.jpg"}, {"type": "url", "url": "https://.../anh2.jpg"}],
  "link":      "https://... (tùy chọn)"
}
```

Quy tắc **bắt buộc**:
- `page_id` **luôn có**. Ô Page của cả 2 module Facebook map `{{1.page_id}}`.
- Bài có ảnh: gửi `image_url` (= ảnh đầu tiên, Router dùng để chọn nhánh) **và** `photos` (toàn bộ ảnh theo thứ tự, đúng định dạng `{"type":"url","url":...}`, tối đa 10).
- Bài chỉ có chữ: **bỏ hẳn** `image_url` và `photos` (không gửi chuỗi rỗng). `message` phải khác rỗng.
- Header tùy chọn `x-make-apikey: <MAKE_API_KEY>` nếu bật API key cho webhook.
- Bộ lọc Router hiện tại:
  - "Chi chu": `image_url` **does not exist** **AND** `message` **exists**.
  - "Co anh": `image_url` **exists**.

### 2.2. Bài học đã gặp (đừng lặp lại)
- **Make tự TẮT scenario khi một lần chạy bị lỗi** (ví dụ Facebook báo "The post is empty"). Sau đó webhook vẫn trả `Accepted` nhưng bài chỉ nằm trong hàng đợi, **không lên Facebook**. ⇒ Không bao giờ gửi request rỗng/thiếu trường; validate trước khi gửi.
- `Accepted` từ Make **không có nghĩa** là đã đăng. (Xem mục 7: đề xuất thêm Webhook Response.)
- Gửi JSON phải UTF-8 thật sự (từng bị lỗi dấu tiếng Việt khi gửi bằng curl trên Windows).
- Facebook **không hỗ trợ in đậm** trong bài; **không gộp ảnh và video** trong cùng 1 bài.
- **Chỉ được chạy 1 bộ lập lịch** (scheduler) trên 1 database. Bot Telegram cũng chỉ được 1 instance/token (nếu không: lỗi `Conflict`).
- Make Free ~1.000 credit/tháng, **mỗi bài ≈ 2 credit** (webhook + module Facebook). "Đăng lên nhiều fanpage" = nhiều bài = nhân credit.

## 3. Yêu cầu chức năng (MVP)

1. **Đăng nhập**: 1 tài khoản, user/password lấy từ env (`ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` bcrypt). Session cookie (HttpOnly, Secure, SameSite=Lax). Có đăng xuất. Chặn brute-force cơ bản (giới hạn số lần sai).
2. **Tạo bài**:
   - Ô nội dung (textarea, tối đa ~5.000 ký tự, đếm ký tự).
   - Upload **nhiều ảnh (≤10)** *hoặc* **1 video**, không cho trộn. Kéo thả để **sắp xếp thứ tự ảnh**, xem trước, xóa từng file.
   - Upload **thẳng từ trình duyệt lên Cloudinary** (signed upload: server ký, client upload) để không qua server và không giới hạn 20MB. Hiện thanh tiến trình. Ảnh: ép `jpg`. Video: kiểm tra định dạng (mp4/mov) và dung lượng (≤100MB, cấu hình được).
   - Chọn **ngày giờ** (date-time picker, múi giờ `Asia/Ho_Chi_Minh`) hoặc nút **"Đăng ngay"**. Không cho chọn thời điểm đã qua.
   - Chọn **fanpage** (checkbox, chọn 1 hoặc nhiều) từ biến `FANPAGES`. Chọn nhiều ⇒ tạo 1 bài riêng cho mỗi fanpage.
   - Bắt buộc có nội dung hoặc media.
3. **Danh sách / lịch**:
   - Tab: Chờ đăng · Đã đăng · Lỗi · Đã hủy. Lọc theo fanpage. Sắp theo giờ đăng.
   - Mỗi bài: ảnh/video thu nhỏ, đoạn đầu nội dung, fanpage, giờ đăng (giờ VN), trạng thái, lỗi (nếu có).
   - Hành động: **Sửa** (chỉ khi `pending`), **Hủy**, **Đăng lại** (bài `failed`), **Nhân bản**.
   - (Nên có) Chế độ xem **lịch tháng**.
4. **Bộ lập lịch nền**: mỗi 30 giây lấy bài đến giờ (`claim_due`), gửi sang Make, cập nhật `posted`/`failed` + lỗi. Khởi động lại thì đăng bù bài trễ. Không đăng trùng.
5. **Video** (cần làm thêm trên Make, xem mục 5): payload có `video_url` (+ `message`, `page_id`), **không** có `image_url`/`photos`.
6. **Responsive** dùng tốt trên điện thoại.

## 4. Kiến trúc & công nghệ đề xuất

- **Backend**: Python 3.12 + **FastAPI** (+ Uvicorn), dùng lại `storage.py`/`publisher.py`/`config.py`.
- **Frontend**: Jinja2 + **HTMX** + Tailwind (1 service duy nhất, dễ deploy). Kéo thả: SortableJS.
  (Nếu team muốn React/Next.js thì tách frontend, nhưng giữ backend Python và hợp đồng webhook như trên.)
- **DB**: SQLite (file trên persistent volume). Thêm cột/bảng cho video (`video_url`, `media_type`), có migration an toàn cho DB cũ (như cách `storage.py` đang làm với `PRAGMA table_info`).
- **Scheduler**: chạy trong cùng process (APScheduler hoặc asyncio task) **hoặc** process riêng — nhưng chỉ **1 instance**.
- **API gợi ý**:
  - `POST /api/cloudinary/sign` → trả chữ ký cho upload trực tiếp.
  - `GET/POST /api/posts`, `GET/PATCH/DELETE /api/posts/{id}`, `POST /api/posts/{id}/retry`, `POST /api/posts/{id}/duplicate`.
  - `GET /api/fanpages`.
  - `GET /healthz` (cho Coolify health check).
- **Bot Telegram**: nếu giữ song song ⇒ dùng **chung DB** và **tắt scheduler trong bot** (chỉ web chạy scheduler), hoặc gộp bot vào cùng process.

## 5. Thay đổi cần làm trên Make (scenario "Integration Webhooks, Facebook Pages")

1. Cho webhook học thêm trường `video_url` (Webhooks → Detect new values, gửi 1 request mẫu **có message rỗng** để không bị đăng).
2. Thêm nhánh Router thứ 3 **"Co video"**: filter `video_url` exists → module **Facebook Pages → Upload a Video** (hoặc **Publish a Reel** nếu đăng Reels): Page = `{{1.page_id}}`, video URL = `{{1.video_url}}`, mô tả = `{{1.message}}`.
3. Sửa filter "Chi chu" thành: `image_url` not exist **AND** `video_url` not exist **AND** `message` exists.
4. Để biết đúng tên trường nội bộ của module: chuột phải module → *Copy to clipboard* → đọc JSON `mapper`.
5. Lưu, giữ scenario **Active**. Test 1 bài video thật.

## 6. Biến môi trường

```
ADMIN_USERNAME=
ADMIN_PASSWORD_HASH=          # bcrypt
SESSION_SECRET=               # chuỗi ngẫu nhiên dài
MAKE_WEBHOOK_URL=
MAKE_API_KEY=                 # tùy chọn
CLOUDINARY_CLOUD_NAME=
CLOUDINARY_API_KEY=
CLOUDINARY_API_SECRET=
FANPAGES=Kiet LEs=1564872973381111;HimiChinese=1261389690399036
TIMEZONE=Asia/Ho_Chi_Minh
DB_PATH=/data/posts.db
CHECK_INTERVAL_SECONDS=30
MAX_VIDEO_MB=100
# Bot Telegram (nếu giữ): TELEGRAM_BOT_TOKEN, ALLOWED_USER_IDS
```
Không commit `.env`. Không đưa `CLOUDINARY_API_SECRET` ra frontend.

## 7. Cải tiến nên làm (sau MVP)
- Thêm module **Webhook Response** cuối mỗi nhánh Make trả về `{"post_id": ...}`; app đọc response để **xác nhận đã đăng thật**, phân biệt với `Accepted` (bị xếp hàng khi scenario bị tắt) và cảnh báo trên giao diện.
- Thông báo lỗi qua Telegram/email.
- Thống kê số credit Make đã dùng theo tháng (ước tính 2 credit/bài).
- Thư viện media đã upload để dùng lại.

## 8. Triển khai (Coolify)
- Repo `master`, build pack Railpack (hoặc Dockerfile). Start: `uvicorn app:app --host 0.0.0.0 --port 3000`. Port `3000`, gắn domain + HTTPS.
- Persistent Storage mount `/data`, `DB_PATH=/data/posts.db`.
- Health check: `/healthz`.
- Chỉ **1 replica**. Khi chuyển từ bot sang web: dừng bot cũ trước (tránh 2 scheduler).

## 9. Kiểm thử & tiêu chí nghiệm thu
- pytest cho: validate bài, payload Make (đúng từng loại: chữ / nhiều ảnh theo thứ tự / video), scheduler (không đăng trùng, đăng bù sau restart, so giờ đúng múi giờ), auth, migration DB cũ.
- Mock HTTP khi test publisher (không gọi Make thật).
- Nghiệm thu thủ công (đăng thật lên 1 fanpage, xóa sau):
  1. Bài chỉ chữ lên Kiet LEs.
  2. Bài 3 ảnh đã kéo đổi thứ tự → thứ tự trên Facebook đúng.
  3. Bài 1 video (~50MB) lên HimiChinese.
  4. Bài chọn cả 2 fanpage → 2 bài.
  5. Hẹn giờ 5 phút tới → đăng đúng giờ; restart app trước giờ → vẫn đăng.
  6. Hủy và sửa bài đang chờ.
  7. Không đăng nhập ⇒ không truy cập được trang/API.
- Không có lỗi nào làm Make tự tắt scenario trong quá trình test.

## 10. Ngoài phạm vi MVP
Nhiều người dùng/phân quyền, đăng Instagram/TikTok, AI viết caption, thống kê tương tác.

## 11. Câu hỏi cần chốt trước khi code
1. Giữ bot Telegram song song hay bỏ?
2. Video đăng dạng **video thường** hay **Reels**?
3. Frontend: HTMX (1 service, nhanh) hay React/Next.js (tách riêng)?
4. Domain dùng cho web app?
