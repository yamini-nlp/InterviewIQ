import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.auth import router
from app.core import rate_limiter


def make_request(headers=None):
    raw = [(k.encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": ("10.0.0.1", 1234)})


def attempt(request, email, limit=2):
    return asyncio.run(router.limit_auth_attempts("register", request, email, limit, 3600))


@pytest.fixture(autouse=True)
def clean_limiter(monkeypatch):
    monkeypatch.setattr(rate_limiter, "get_redis", lambda: None)
    monkeypatch.setattr(router.settings, "proxy_shared_secret", "")
    monkeypatch.setattr(router.settings, "backend_proxy_hops", 0)
    rate_limiter._memory_attempts.clear()
    yield
    rate_limiter._memory_attempts.clear()


def test_users_behind_one_untrusted_proxy_do_not_block_each_other():
    for i in range(5):
        attempt(make_request(), f"user{i}@example.com")


def test_untrusted_source_is_still_limited_per_email():
    attempt(make_request(), "a@example.com")
    attempt(make_request(), "a@example.com")
    with pytest.raises(HTTPException) as exc:
        attempt(make_request(), "a@example.com")
    assert exc.value.status_code == 429


def test_untrusted_source_has_a_shared_cap():
    for i in range(2 * router.SHARED_LIMIT_MULTIPLIER):
        attempt(make_request(), f"user{i}@example.com")
    with pytest.raises(HTTPException):
        attempt(make_request(), "one-more@example.com")


def test_trusted_client_ip_is_limited_per_ip(monkeypatch):
    monkeypatch.setattr(router.settings, "proxy_shared_secret", "s3cret")
    request = make_request({"x-proxy-secret": "s3cret", "x-client-ip": "203.0.113.7"})
    attempt(request, "a@example.com")
    attempt(request, "b@example.com")
    with pytest.raises(HTTPException):
        attempt(request, "c@example.com")
