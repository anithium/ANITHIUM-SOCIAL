from app.api.routes.media import detect_media_type


def test_detects_jpeg_signature() -> None:
    assert detect_media_type(b"\xff\xd8\xff\xe0" + b"0" * 20) == ("image/jpeg", ".jpg")


def test_detects_png_signature() -> None:
    assert detect_media_type(b"\x89PNG\r\n\x1a\n" + b"0" * 20) == ("image/png", ".png")


def test_detects_webp_signature() -> None:
    assert detect_media_type(b"RIFF" + b"0000" + b"WEBP" + b"0" * 20) == ("image/webp", ".webp")


def test_rejects_unknown_file_signature() -> None:
    assert detect_media_type(b"not a media file") is None
