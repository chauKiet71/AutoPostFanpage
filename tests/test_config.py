import pytest

from config import _cloudinary_url

VARS = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET", "CLOUDINARY_URL")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for v in VARS:
        monkeypatch.delenv(v, raising=False)


def test_three_separate_vars(monkeypatch):
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setenv("CLOUDINARY_API_KEY", "123")
    monkeypatch.setenv("CLOUDINARY_API_SECRET", "abc")
    assert _cloudinary_url() == "cloudinary://123:abc@demo"


def test_missing_one_var_names_it(monkeypatch):
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "demo")
    monkeypatch.setenv("CLOUDINARY_API_KEY", "123")
    with pytest.raises(SystemExit, match="CLOUDINARY_API_SECRET"):
        _cloudinary_url()


def test_url_fallback(monkeypatch):
    monkeypatch.setenv("CLOUDINARY_URL", "cloudinary://k:s@n")
    assert _cloudinary_url() == "cloudinary://k:s@n"


def test_nothing_set():
    with pytest.raises(SystemExit):
        _cloudinary_url()


def test_configure_cloudinary_sets_credentials():
    import cloudinary
    from publisher import configure_cloudinary

    configure_cloudinary("cloudinary://123:s3cr-et@My-Cloud")
    cfg = cloudinary.config()
    assert (cfg.cloud_name, cfg.api_key, cfg.api_secret) == ("My-Cloud", "123", "s3cr-et")


@pytest.mark.parametrize("bad", ["", "https://x", "cloudinary://only@name", "cloudinary://k:s@"])
def test_configure_cloudinary_rejects_bad(bad):
    from publisher import configure_cloudinary

    with pytest.raises(SystemExit):
        configure_cloudinary(bad)


def test_parse_fanpages_keeps_order_and_names_with_spaces():
    from config import Fanpage, parse_fanpages

    pages = parse_fanpages(" Kiet LEs=1564872973381111 ; Tiếng Trung HuaMei - Hoa Mỹ=42 ;")
    assert pages == (Fanpage("Kiet LEs", "1564872973381111"), Fanpage("Tiếng Trung HuaMei - Hoa Mỹ", "42"))


@pytest.mark.parametrize("raw", ["", "  ", "KhongCoID", "Ten=abc", "=123", "A=1;B=1"])
def test_parse_fanpages_rejects(raw):
    from config import parse_fanpages

    with pytest.raises(SystemExit):
        parse_fanpages(raw)
