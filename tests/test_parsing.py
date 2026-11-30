from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from parsing import ParseError, parse_post, parse_when

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 11, 30, 18, 0, tzinfo=TZ)


@pytest.mark.parametrize(
    "first_line, expected",
    [
        ("01/12/2026 09:00", datetime(2026, 12, 1, 9, 0, tzinfo=TZ)),
        ("01-12-2026 9h30", datetime(2026, 12, 1, 9, 30, tzinfo=TZ)),
        ("1/12/26 9h", datetime(2026, 12, 1, 9, 0, tzinfo=TZ)),
        ("01/12 09:00", datetime(2026, 12, 1, 9, 0, tzinfo=TZ)),
        ("09:00 01/12/2026", datetime(2026, 12, 1, 9, 0, tzinfo=TZ)),
        ("9h30 01/12", datetime(2026, 12, 1, 9, 30, tzinfo=TZ)),
        ("21:00", datetime(2026, 11, 30, 21, 0, tzinfo=TZ)),
        ("  21H15  ", datetime(2026, 11, 30, 21, 15, tzinfo=TZ)),
    ],
)
def test_parses_time_formats(first_line, expected):
    post = parse_post(f"{first_line}\nXin chào cả nhà!\nDòng 2", NOW)
    assert post.scheduled_at == expected
    assert post.body == "Xin chào cả nhà!\nDòng 2"
    assert not post.immediate


def test_day_month_without_year_in_past_rolls_to_next_year():
    post = parse_post("15/01 08:00\nTết", NOW)
    assert post.scheduled_at == datetime(2027, 1, 15, 8, 0, tzinfo=TZ)


@pytest.mark.parametrize("word", ["ngay", "Ngày", "NOW", "đăng ngay"])
def test_immediate(word):
    post = parse_post(f"{word}\nNội dung", NOW)
    assert post.immediate
    assert post.scheduled_at == NOW
    assert post.body == "Nội dung"


def test_body_can_be_empty_for_photo_only():
    post = parse_post("21:00", NOW)
    assert post.body == ""


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "mai 9h\nNội dung",           # khong hieu
        "17:00\nĐã qua",              # hom nay nhung da qua
        "01/11/2026 09:00\nĐã qua",   # ngay da qua
        "32/12/2026 09:00\nSai ngày",
        "01/12/2026 25:00\nSai giờ",
        "01/12/2028 09:00\nQuá xa",
    ],
)
def test_rejects_invalid(text):
    with pytest.raises(ParseError):
        parse_post(text, NOW)


def test_parse_when_single_line():
    assert parse_when("9h30 01/12", NOW) == (datetime(2026, 12, 1, 9, 30, tzinfo=TZ), False)
    assert parse_when("Ngay", NOW) == (NOW, True)


@pytest.mark.parametrize("line", [None, "", "  ", "17:00", "abc"])
def test_parse_when_rejects(line):
    with pytest.raises(ParseError):
        parse_when(line, NOW)
