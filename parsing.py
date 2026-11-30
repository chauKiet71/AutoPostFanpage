"""Tach thoi gian dang (dong dau tien) va noi dung bai tu tin nhan Telegram.

Dong dau tien chap nhan cac dang:
    01/12/2026 09:00     01-12-2026 9h30     01/12 09:00
    09:00 01/12/2026     9h 01/12            09:00   (hom nay)
    ngay | now           (dang ngay lap tuc)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

NOW_WORDS = {"ngay", "ngày", "now", "luon", "luôn", "dang ngay", "đăng ngay"}

_TIME = r"(?P<h>\d{1,2})(?:[:h](?P<m>\d{2})?)"
_DATE = r"(?P<d>\d{1,2})[/\-.](?P<mo>\d{1,2})(?:[/\-.](?P<y>\d{2,4}))?"
_PATTERNS = [
    re.compile(rf"^{_DATE}\s+{_TIME}$", re.IGNORECASE),
    re.compile(rf"^{_TIME}\s+{_DATE}$", re.IGNORECASE),
    re.compile(rf"^{_TIME}$", re.IGNORECASE),
]

# Facebook/Make khong co gioi han nay, nhung chan loi go nham nam.
MAX_DAYS_AHEAD = 365


class ParseError(ValueError):
    """Loi dinh dang, thong diep viet cho nguoi dung doc."""


@dataclass(frozen=True)
class ParsedPost:
    scheduled_at: datetime  # co mui gio
    body: str
    immediate: bool = False


def parse_time_line(line: str, now: datetime) -> datetime:
    """Doi dong thoi gian thanh datetime co mui gio (cung mui gio voi `now`)."""
    text = line.strip().lower()
    for pattern in _PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        parts = match.groupdict()
        hour = int(parts["h"])
        minute = int(parts["m"] or 0)
        if parts.get("d"):
            day, month = int(parts["d"]), int(parts["mo"])
            year = int(parts["y"]) if parts.get("y") else now.year
            if year < 100:
                year += 2000
        else:
            day, month, year = now.day, now.month, now.year
        try:
            result = now.replace(year=year, month=month, day=day, hour=hour,
                                 minute=minute, second=0, microsecond=0)
        except ValueError as exc:
            raise ParseError(f"Ngày giờ không hợp lệ: '{line.strip()}'.") from exc

        # "01/12 09:00" khi hom nay da qua 01/12 -> hieu la nam sau.
        if parts.get("d") and not parts.get("y") and result <= now:
            result = result.replace(year=year + 1)
        return result

    raise ParseError(
        f"Không hiểu thời gian '{line.strip()}'.\n"
        "Ví dụ đúng: 01/12/2026 09:00, 9h30 01/12, 21:00, hoặc gõ 'ngay' để đăng luôn."
    )


def parse_when(line: str | None, now: datetime) -> tuple[datetime, bool]:
    """Doc 1 dong thoi gian dang. Tra ve (thoi diem, dang_ngay)."""
    if not line or not line.strip():
        raise ParseError("Bạn chưa nhập thời gian đăng.")
    if line.strip().lower() in NOW_WORDS:
        return now, True

    when = parse_time_line(line, now)
    if when <= now:
        raise ParseError(
            f"Thời gian {format_dt(when)} đã qua. Hãy chọn thời điểm trong tương lai "
            "hoặc gõ 'ngay' để đăng luôn."
        )
    if when - now > timedelta(days=MAX_DAYS_AHEAD):
        raise ParseError("Chỉ hẹn giờ được tối đa 1 năm tới.")
    return when, False


def parse_post(text: str | None, now: datetime) -> ParsedPost:
    """Tach tin nhan: dong 1 = thoi gian, phan con lai = noi dung."""
    if not text or not text.strip():
        raise ParseError(
            "Tin nhắn trống. Dòng đầu là thời gian đăng, các dòng sau là nội dung."
        )

    first, _, rest = text.strip().partition("\n")
    when, immediate = parse_when(first, now)
    return ParsedPost(scheduled_at=when, body=rest.strip(), immediate=immediate)


def format_dt(value: datetime, tz: tzinfo | None = None) -> str:
    if tz is not None:
        value = value.astimezone(tz)
    return value.strftime("%H:%M %d/%m/%Y")
