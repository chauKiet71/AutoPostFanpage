"""Bot Telegram len lich dang bai fanpage qua webhook Make.

Quy trinh 3 buoc: gui ANH -> gui NOI DUNG -> gui THOI GIAN.
Chay:  python bot.py
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from functools import wraps

from telegram import Message, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from config import Config, load_config
from parsing import ParseError, format_dt, parse_when
from publisher import PublishError, configure_cloudinary, send_to_make, upload_image
from storage import Storage

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # an URL co token bot khoi log
logging.getLogger("apscheduler").setLevel(logging.WARNING)  # khong log moi 30 giay
log = logging.getLogger("fanpage-bot")

# Cac buoc cua cuoc hoi thoai tao bai
ASK_PHOTO, ASK_CONTENT, ASK_TIME = range(3)

IMAGE = filters.PHOTO | filters.Document.IMAGE
TEXT = filters.TEXT & ~filters.COMMAND

HELP_TEXT = (
    "<b>Cách lên lịch đăng bài (3 bước)</b>\n"
    "1️⃣ Gửi <b>ảnh</b> (hoặc gõ /dangbai rồi /boqua nếu bài không có ảnh)\n"
    "2️⃣ Gửi <b>nội dung</b> bài viết\n"
    "3️⃣ Gửi <b>thời gian đăng</b>, ví dụ <code>01/12/2026 09:00</code>, "
    "<code>9h30 01/12</code>, <code>21:00</code> (hôm nay) hoặc <code>ngay</code>\n\n"
    "<b>Lệnh</b>\n"
    "/dangbai – bắt đầu bài mới\n"
    "/boqua – bỏ qua bước hiện tại (ảnh hoặc nội dung)\n"
    "/huybo – hủy bài đang soạn\n"
    "/list – xem các bài đang chờ đăng\n"
    "/huy &lt;số&gt; – hủy bài đã hẹn, ví dụ <code>/huy 3</code>\n"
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
        icon = "🖼" if p.image_url else "📝"
        lines.append(f"#{p.id} · {format_dt(p.scheduled_at, tz)} · {icon} {html.escape(preview)}")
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


def _is_same_album(message: Message, draft: dict) -> bool:
    """Telegram gui album thanh nhieu tin nhan rieng; chi dung anh dau."""
    group = message.media_group_id
    return bool(group) and draft.get("media_group_id") == group


async def _download_image(message: Message) -> bytes | None:
    if message.photo:
        file = await message.photo[-1].get_file()  # ban co do phan giai cao nhat
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file = await message.document.get_file()
    else:
        return None
    return bytes(await file.download_as_bytearray())


async def _save_image(message: Message, draft: dict) -> bool:
    """Tai anh tu Telegram -> Cloudinary, luu link vao ban nhap."""
    status = await message.reply_text("⏳ Đang tải ảnh lên…")
    try:
        data = await _download_image(message)
        if data is None:
            await status.edit_text("⚠️ File gửi lên không phải ảnh. Hãy gửi lại ảnh.")
            return False
        draft["image_url"] = await upload_image(data)
    except PublishError as exc:
        await status.edit_text(f"❌ {exc}\nHãy gửi lại ảnh hoặc /boqua.")
        return False
    draft["media_group_id"] = message.media_group_id
    note = "\n(Mỗi bài chỉ đăng 1 ảnh – dùng ảnh đầu tiên của album.)" if message.media_group_id else ""
    await status.edit_text(f"✅ Đã nhận ảnh.{note}")
    return True


@authorized
async def start_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"] = {}
    await update.effective_message.reply_text(
        "📝 Bài mới.\n1️⃣ Gửi <b>ảnh</b> cho bài viết, hoặc /boqua nếu bài chỉ có chữ.",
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
    message = update.effective_message
    draft = _draft(context)
    if _is_same_album(message, draft):
        return ASK_CONTENT
    if not await _save_image(message, draft):
        return ASK_PHOTO
    await message.reply_text(ASK_CONTENT_TEXT, parse_mode=ParseMode.HTML)
    return ASK_CONTENT


@authorized
async def skip_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    _draft(context).pop("image_url", None)
    await update.effective_message.reply_text(
        "Bài không có ảnh.\n" + ASK_CONTENT_TEXT, parse_mode=ParseMode.HTML
    )
    return ASK_CONTENT


@authorized
async def need_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text("1️⃣ Hãy gửi ảnh, hoặc /boqua nếu bài không có ảnh.")
    return ASK_PHOTO


@authorized
async def replace_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Gui them anh o buoc noi dung -> doi anh (tru anh cung album)."""
    message = update.effective_message
    draft = _draft(context)
    if _is_same_album(message, draft):
        return ASK_CONTENT
    if await _save_image(message, draft):
        await message.reply_text("Đã đổi sang ảnh mới.\n" + ASK_CONTENT_TEXT, parse_mode=ParseMode.HTML)
    return ASK_CONTENT


@authorized
async def got_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    _draft(context)["message"] = update.effective_message.text.strip()
    await update.effective_message.reply_text(ASK_TIME_TEXT, parse_mode=ParseMode.HTML)
    return ASK_TIME


@authorized
async def skip_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = _draft(context)
    if not draft.get("image_url"):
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

    draft = context.user_data.pop("draft", {})
    post_id = _db(context).add(message.chat_id, draft.get("message", ""), draft.get("image_url"), when)

    if immediate:
        await message.reply_text(f"🚀 Bài #{post_id} đang được đăng…")
        context.job_queue.run_once(publish_due_posts, when=0)
    else:
        await message.reply_text(
            f"✅ Đã lên lịch bài #{post_id} lúc {format_dt(when, cfg.timezone)}.\n"
            f"Hủy: /huy {post_id} · Xem lịch: /list"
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


# ---------- Dang bai ----------

async def publish_due_posts(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = _cfg(context)
    db = _db(context)
    for post in db.claim_due(datetime.now(timezone.utc)):
        try:
            await send_to_make(cfg.make_webhook_url, post.message, post.image_url, cfg.make_api_key)
        except PublishError as exc:
            log.error("Dang bai #%s that bai: %s", post.id, exc)
            db.mark_failed(post.id, str(exc))
            await _notify(context, post.chat_id, f"❌ Bài #{post.id} đăng thất bại: {exc}")
            continue
        db.mark_posted(post.id)
        log.info("Da gui bai #%s sang Make", post.id)
        await _notify(context, post.chat_id, f"📤 Đã gửi bài #{post.id} sang Make để đăng lên fanpage.")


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
                MessageHandler(IMAGE, replace_photo),
            ],
            ASK_TIME: [MessageHandler(TEXT, got_time)],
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
    app.bot_data["storage"] = Storage(cfg.db_path)

    private = filters.ChatType.PRIVATE
    # Lenh chung dang ky truoc -> dung duoc ca khi dang soan bai.
    app.add_handler(CommandHandler(["start", "help"], cmd_help, filters=private))
    app.add_handler(CommandHandler("list", cmd_list, filters=private))
    app.add_handler(CommandHandler(["huy", "cancel"], cmd_cancel, filters=private))
    app.add_handler(build_conversation())
    app.add_handler(MessageHandler(TEXT & private, outside_conversation))

    app.job_queue.run_repeating(publish_due_posts, interval=cfg.check_interval_seconds, first=5)
    log.info("Bot dang chay. Nhan Ctrl+C de dung.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
