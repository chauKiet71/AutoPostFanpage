"""Bot Telegram len lich dang bai fanpage qua webhook Make.

Quy trinh 3 buoc: gui ANH -> gui NOI DUNG -> gui THOI GIAN.
Chay:  python bot.py
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from functools import wraps

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from config import Config, Fanpage, load_config
from insights import fetch_reports, format_report_html
from parsing import ParseError, format_dt, parse_when
from publisher import PublishError, configure_cloudinary, resolve_webhook, send_to_make, upload_image
from storage import Storage

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # an URL co token bot khoi log
logging.getLogger("apscheduler").setLevel(logging.WARNING)  # khong log moi 30 giay
log = logging.getLogger("fanpage-bot")

# Cac buoc cua cuoc hoi thoai tao bai
ASK_PHOTO, ASK_CONTENT, ASK_TIME, ASK_PAGE = range(4)

IMAGE = filters.PHOTO | filters.Document.IMAGE
TEXT = filters.TEXT & ~filters.COMMAND

HELP_TEXT = (
    "<b>Cách lên lịch đăng bài</b>\n"
    "1️⃣ Gửi <b>ảnh</b> (hoặc gõ /dangbai rồi /boqua nếu bài không có ảnh)\n"
    "2️⃣ Gửi <b>nội dung</b> bài viết\n"
    "3️⃣ Gửi <b>thời gian đăng</b>, ví dụ <code>01/12/2026 09:00</code>, "
    "<code>9h30 01/12</code>, <code>21:00</code> (hôm nay) hoặc <code>ngay</code>\n"
    "4️⃣ Bấm nút chọn <b>fanpage</b> (nếu có nhiều fanpage)\n\n"
    "<b>Lệnh</b>\n"
    "/dangbai – bắt đầu bài mới\n"
    "/boqua – bỏ qua bước hiện tại (ảnh hoặc nội dung)\n"
    "/huybo – hủy bài đang soạn\n"
    "/list – xem các bài đang chờ đăng\n"
    "/huy &lt;số&gt; – hủy bài đã hẹn, ví dụ <code>/huy 3</code>\n"
    "/baocao – số follow và lượt xem 5 reel mới nhất của fanpage\n"
    "/help – xem hướng dẫn"
)

ASK_CONTENT_TEXT = "2️⃣ Gửi <b>nội dung</b> bài viết."
ASK_TIME_TEXT = (
    "3️⃣ Gửi <b>thời gian đăng</b>, ví dụ <code>01/12/2026 09:00</code>, "
    "<code>9h30 01/12</code>, <code>21:00</code> hoặc <code>ngay</code> để đăng luôn."
)


def _cfg(context: ContextTypes.DEFAULT_TYPE) -> Config:
    return context.bot_data["config"]


def _db(context: ContextTypes.DEFAULT_TYPE) -> Storage:
    return context.bot_data["storage"]


def _pages(context: ContextTypes.DEFAULT_TYPE) -> list:
    """Fanpage dang bat (quan ly tren web); DB chua co thi dung FANPAGES."""
    return _db(context).list_fanpages(enabled_only=True) or list(_cfg(context).fanpages)


def authorized(handler):
    """Chi cho phep cac Telegram ID trong ALLOWED_USER_IDS."""

    @wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if user is None or user.id not in _cfg(context).allowed_user_ids:
            if update.effective_message:
                await update.effective_message.reply_text(
                    f"Bạn chưa có quyền dùng bot này.\nTelegram ID của bạn: {user.id if user else '?'}\n"
                    "Chủ bot hãy thêm ID này vào ALLOWED_USER_IDS trong file .env rồi khởi động lại bot."
                )
            log.warning("Tu choi user %s", user.id if user else None)
            return ConversationHandler.END
        return await handler(update, context)

    return wrapper


# ---------- Lenh chung ----------

@authorized
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


@authorized
async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tz = _cfg(context).timezone
    posts = _db(context).list_pending(update.effective_chat.id)
    if not posts:
        await update.effective_message.reply_text("Không có bài nào đang chờ đăng.")
        return
    lines = ["<b>Bài đang chờ đăng:</b>"]
    for p in posts:
        preview = (p.message or "(không có chữ)").replace("\n", " ")
        if len(preview) > 60:
            preview = preview[:60] + "…"
        icon = f"🖼×{len(p.images)}" if p.images else "📝"
        page = f" · {html.escape(p.page_name)}" if p.page_name else ""
        lines.append(f"#{p.id} · {format_dt(p.scheduled_at, tz)}{page} · {icon} {html.escape(preview)}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@authorized
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args or not context.args[0].lstrip("#").isdigit():
        await update.effective_message.reply_text("Cách dùng: /huy <số bài>, ví dụ /huy 3")
        return
    post_id = int(context.args[0].lstrip("#"))
    if _db(context).cancel(post_id, update.effective_chat.id):
        await update.effective_message.reply_text(f"🗑 Đã hủy bài #{post_id}.")
    else:
        await update.effective_message.reply_text(
            f"Không tìm thấy bài #{post_id} đang chờ (có thể đã đăng hoặc đã hủy)."
        )


@authorized
async def outside_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "Để đăng bài mới, hãy gửi <b>ảnh</b> trước (hoặc gõ /dangbai).\n/help để xem hướng dẫn.",
        parse_mode=ParseMode.HTML,
    )


# ---------- Cuoc hoi thoai tao bai ----------

def _draft(context: ContextTypes.DEFAULT_TYPE) -> dict:
    return context.user_data.setdefault("draft", {})


MAX_IMAGES = 10  # Facebook/Telegram album toi da 10 anh


def _images(draft: dict) -> list[tuple[int, str]]:
    """Danh sach (message_id, url) da upload, de sap xep theo thu tu gui."""
    return draft.setdefault("images", [])


def _ordered_urls(draft: dict) -> list[str]:
    return [url for _, url in sorted(draft.get("images", []))]


async def _download_image(message: Message) -> bytes | None:
    if message.photo:
        file = await message.photo[-1].get_file()  # ban co do phan giai cao nhat
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file = await message.document.get_file()
    else:
        return None
    return bytes(await file.download_as_bytearray())


async def _add_image(message: Message, draft: dict) -> bool:
    """Tai anh tu Telegram -> Cloudinary, them vao ban nhap.

    Album: Telegram gui moi anh 1 tin nhan rieng, cung media_group_id.
    Ca album dung chung 1 tin nhan trang thai de khong spam.
    """
    images = _images(draft)
    group = message.media_group_id
    albums: dict = draft.setdefault("album_status", {})
    status: Message | None = albums.get(group) if group else None

    if len(images) >= MAX_IMAGES:
        if not draft.get("warned_max"):
            draft["warned_max"] = True
            await message.reply_text(f"⚠️ Mỗi bài tối đa {MAX_IMAGES} ảnh, các ảnh sau bị bỏ qua.")
        return False

    if status is None:
        status = await message.reply_text("⏳ Đang tải ảnh lên…")
        if group:
            albums[group] = status
    try:
        data = await _download_image(message)
        if data is None:
            await status.edit_text("⚠️ File gửi lên không phải ảnh. Hãy gửi lại ảnh.")
            return False
        url = await upload_image(data)
    except PublishError as exc:
        await status.edit_text(f"❌ {exc}\nHãy gửi lại ảnh hoặc /boqua.")
        return False

    images.append((message.message_id, url))
    await status.edit_text(f"✅ Đã nhận {len(images)} ảnh.")
    return True


@authorized
async def start_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"] = {}
    await update.effective_message.reply_text(
        "📝 Bài mới.\n1️⃣ Gửi <b>ảnh</b> (1 ảnh hoặc album tối đa 10 ảnh), "
        "hoặc /boqua nếu bài chỉ có chữ.",
        parse_mode=ParseMode.HTML,
    )
    return ASK_PHOTO


@authorized
async def start_with_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gui anh khi chua soan bai -> bat dau bai moi luon."""
    context.user_data["draft"] = {}
    return await got_photo(update, context)


@authorized
async def got_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Anh dau tien cua bai (le hoac anh dau album)."""
    message = update.effective_message
    if not await _add_image(message, _draft(context)):
        return ASK_PHOTO
    await message.reply_text(
        ASK_CONTENT_TEXT + "\n(Muốn thêm ảnh thì cứ gửi tiếp ảnh trước khi gửi nội dung.)",
        parse_mode=ParseMode.HTML,
    )
    return ASK_CONTENT


@authorized
async def skip_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    _draft(context).pop("images", None)
    await update.effective_message.reply_text(
        "Bài không có ảnh.\n" + ASK_CONTENT_TEXT, parse_mode=ParseMode.HTML
    )
    return ASK_CONTENT


@authorized
async def need_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text("1️⃣ Hãy gửi ảnh, hoặc /boqua nếu bài không có ảnh.")
    return ASK_PHOTO


@authorized
async def more_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Anh tiep theo o buoc noi dung: anh con lai cua album hoac anh gui them."""
    await _add_image(update.effective_message, _draft(context))
    return ASK_CONTENT


@authorized
async def got_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    _draft(context)["message"] = update.effective_message.text.strip()
    await update.effective_message.reply_text(ASK_TIME_TEXT, parse_mode=ParseMode.HTML)
    return ASK_TIME


@authorized
async def skip_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = _draft(context)
    if not draft.get("images"):
        await update.effective_message.reply_text(
            "Bài không có ảnh thì phải có nội dung. Hãy gửi nội dung bài viết."
        )
        return ASK_CONTENT
    draft["message"] = ""
    await update.effective_message.reply_text(
        "Bài chỉ có ảnh, không có chữ.\n" + ASK_TIME_TEXT, parse_mode=ParseMode.HTML
    )
    return ASK_TIME


@authorized
async def got_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.effective_message
    cfg = _cfg(context)
    try:
        when, immediate = parse_when(message.text, datetime.now(cfg.timezone))
    except ParseError as exc:
        await message.reply_text(f"⚠️ {exc}\nHãy gửi lại thời gian, hoặc /huybo để hủy bài.")
        return ASK_TIME

    draft = _draft(context)
    draft["when"], draft["immediate"] = when, immediate

    pages = _pages(context)
    if len(pages) == 1:  # chi 1 fanpage -> khong can hoi
        return await _finish(message, context, pages)

    buttons = [[InlineKeyboardButton(p.name, callback_data=f"page:{p.page_id}")] for p in pages]
    buttons.append([InlineKeyboardButton("📢 Tất cả fanpage", callback_data="page:all")])
    await message.reply_text("4️⃣ Chọn <b>fanpage</b> để đăng:", parse_mode=ParseMode.HTML,
                             reply_markup=InlineKeyboardMarkup(buttons))
    return ASK_PAGE


@authorized
async def got_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    pages = _pages(context)
    choice = query.data.removeprefix("page:")
    if choice == "all":
        chosen = list(pages)
    elif any(p.page_id == choice for p in pages):
        chosen = [p for p in pages if p.page_id == choice]
    else:  # nut cu tu cau hinh truoc -> hoi lai
        await query.message.reply_text("Nút này đã cũ. Hãy chọn lại fanpage ở tin nhắn mới nhất.")
        return ASK_PAGE
    await query.edit_message_text("4️⃣ Fanpage: " + ", ".join(p.name for p in chosen))
    return await _finish(query.message, context, chosen)


async def need_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text("4️⃣ Hãy bấm nút để chọn fanpage, hoặc /huybo để hủy.")
    return ASK_PAGE


async def _finish(message: Message, context: ContextTypes.DEFAULT_TYPE, pages: list[Fanpage]) -> int:
    """Luu 1 bai cho moi fanpage da chon."""
    cfg = _cfg(context)
    draft = context.user_data.pop("draft", {})
    when, immediate = draft["when"], draft["immediate"]
    ids = [
        _db(context).add(message.chat_id, draft.get("message", ""), None, when,
                         page_id=p.page_id, page_name=p.name, images=_ordered_urls(draft))
        for p in pages
    ]
    label = ", ".join(f"#{i}" for i in ids)
    where = ", ".join(p.name for p in pages)

    if immediate:
        await message.reply_text(f"🚀 Bài {label} đang được đăng lên {where}…")
        if cfg.run_scheduler:
            context.job_queue.run_once(publish_due_posts, when=0)
    else:
        cancel = " · ".join(f"/huy {i}" for i in ids)
        await message.reply_text(
            f"✅ Đã lên lịch bài {label} lúc {format_dt(when, cfg.timezone)} trên {where}.\n"
            f"Hủy: {cancel} · Xem lịch: /list"
        )
    return ConversationHandler.END


@authorized
async def wrong_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("Mình chưa hiểu. Gõ /huybo để hủy bài đang soạn hoặc /help.")


@authorized
async def abort_draft(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("draft", None)
    await update.effective_message.reply_text("🗑 Đã hủy bài đang soạn.")
    return ConversationHandler.END


async def draft_timeout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("draft", None)
    if update and update.effective_chat:
        await context.bot.send_message(
            update.effective_chat.id, "⌛ Bài đang soạn đã bị hủy vì quá 30 phút không trả lời."
        )


# ---------- Bao cao fanpage ----------

TELEGRAM_LIMIT = 4000


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Chia bao cao dai theo doan (moi fanpage 1 doan) cho vua gioi han 4096 ky tu cua Telegram."""
    chunks: list[str] = []
    for block in text.split("\n\n"):
        if chunks and len(chunks[-1]) + 2 + len(block) <= limit:
            chunks[-1] += "\n\n" + block
        else:
            chunks.append(block[:limit])
    return chunks


async def _send_report(context: ContextTypes.DEFAULT_TYPE, chat_ids) -> None:
    cfg = _cfg(context)
    reports = await fetch_reports(cfg.fb_page_tokens)
    for chunk in split_message(format_report_html(reports, cfg.timezone)):
        for chat_id in chat_ids:
            try:
                await context.bot.send_message(chat_id, chunk, parse_mode=ParseMode.HTML,
                                               disable_web_page_preview=True)
            except Exception:
                log.exception("Khong gui duoc bao cao toi chat %s", chat_id)


@authorized
async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _cfg(context).fb_page_tokens:
        await update.effective_message.reply_text(
            "Chưa cấu hình FB_PAGE_TOKENS. Chạy python get_page_tokens.py để lấy token fanpage "
            "rồi điền vào file .env và khởi động lại bot.")
        return
    await update.effective_message.reply_text("⏳ Đang lấy số liệu từ Facebook…")
    await _send_report(context, [update.effective_chat.id])


async def daily_report(context: ContextTypes.DEFAULT_TYPE) -> None:
    await _send_report(context, sorted(_cfg(context).allowed_user_ids))


# ---------- Dang bai ----------

async def publish_due_posts(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = _cfg(context)
    db = _db(context)
    for post in db.claim_due(datetime.now(timezone.utc)):
        page_id = post.page_id or cfg.fanpages[0].page_id
        try:
            url, key = resolve_webhook(db, page_id, cfg.make_webhook_url, cfg.make_api_key)
            await send_to_make(url, post.message, post.images, key,
                               page_id=page_id, video_url=post.video_url)
        except PublishError as exc:
            log.error("Dang bai #%s that bai: %s", post.id, exc)
            db.mark_failed(post.id, str(exc))
            await _notify(context, post.chat_id, f"❌ Bài #{post.id} đăng thất bại: {exc}")
            continue
        db.mark_posted(post.id)
        log.info("Da gui bai #%s sang Make", post.id)
        where = post.page_name or cfg.fanpages[0].name
        await _notify(context, post.chat_id, f"📤 Đã gửi bài #{post.id} sang Make để đăng lên {where}.")


async def _notify(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str) -> None:
    try:
        await context.bot.send_message(chat_id, text)
    except Exception:  # khong de loi thong bao lam hong vong dang bai
        log.exception("Khong gui duoc thong bao toi chat %s", chat_id)


def build_conversation() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[
            CommandHandler(["dangbai", "moi"], start_new),
            MessageHandler(IMAGE, start_with_photo),
        ],
        states={
            ASK_PHOTO: [
                MessageHandler(IMAGE, got_photo),
                CommandHandler("boqua", skip_photo),
                MessageHandler(TEXT, need_photo),
            ],
            ASK_CONTENT: [
                MessageHandler(TEXT, got_content),
                CommandHandler("boqua", skip_content),
                MessageHandler(IMAGE, more_photo),
            ],
            ASK_TIME: [MessageHandler(TEXT, got_time)],
            ASK_PAGE: [
                CallbackQueryHandler(got_page, pattern=r"^page:"),
                MessageHandler(filters.ALL & ~filters.COMMAND, need_page),
            ],
            ConversationHandler.TIMEOUT: [MessageHandler(filters.ALL, draft_timeout)],
        },
        fallbacks=[
            CommandHandler(["huybo", "thoat"], abort_draft),
            CommandHandler(["dangbai", "moi"], start_new),
            MessageHandler(filters.ALL & ~filters.COMMAND, wrong_input),
        ],
        conversation_timeout=30 * 60,
    )


def main() -> None:
    cfg = load_config()
    configure_cloudinary(cfg.cloudinary_url)
    if not cfg.allowed_user_ids:
        log.warning("ALLOWED_USER_IDS dang trong: bot se tu choi moi nguoi va bao ID cua ho.")

    app = Application.builder().token(cfg.telegram_token).build()
    app.bot_data["config"] = cfg
    app.bot_data["storage"] = Storage(cfg.db_target)
    app.bot_data["storage"].seed_fanpages(cfg.fanpages)

    private = filters.ChatType.PRIVATE
    # Lenh chung dang ky truoc -> dung duoc ca khi dang soan bai.
    app.add_handler(CommandHandler(["start", "help"], cmd_help, filters=private))
    app.add_handler(CommandHandler("list", cmd_list, filters=private))
    app.add_handler(CommandHandler(["huy", "cancel"], cmd_cancel, filters=private))
    app.add_handler(CommandHandler(["baocao", "report"], cmd_report, filters=private))
    app.add_handler(build_conversation())
    app.add_handler(MessageHandler(TEXT & private, outside_conversation))

    if cfg.run_scheduler:
        app.job_queue.run_repeating(publish_due_posts, interval=cfg.check_interval_seconds, first=5)
    else:
        log.warning("BOT_RUN_SCHEDULER=false: bot chi luu bai, web app se dang bai.")
    if cfg.report_time and cfg.fb_page_tokens:
        app.job_queue.run_daily(daily_report, time=cfg.report_time.replace(tzinfo=cfg.timezone))
        log.info("Bao cao fanpage hang ngay luc %s.", cfg.report_time.strftime("%H:%M"))
    log.info("Bot dang chay. Nhan Ctrl+C de dung.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
