from app.core.config import apply_redis_password


def test_apply_redis_password_inserts_credentials():
    url = apply_redis_password("redis://localhost:6379/0", "s3cret")
    assert url == "redis://:s3cret@localhost:6379/0"


def test_apply_redis_password_encodes_special_characters():
    url = apply_redis_password("redis://redis:6379/0", "p@ss:word")
    assert url == "redis://:p%40ss%3Aword@redis:6379/0"


def test_apply_redis_password_keeps_existing_credentials():
    original = "redis://:already@localhost:6379/0"
    assert apply_redis_password(original, "other") == original


def test_apply_redis_password_noop_without_secret():
    original = "redis://localhost:6379/0"
    assert apply_redis_password(original, "") == original
