from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import config, ratelimit


def _req(ip="1.1.1.1", headers=None):
    return SimpleNamespace(headers=headers or {}, client=SimpleNamespace(host=ip))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    ratelimit._hits.clear()
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 3)


def test_blocks_after_the_limit_and_frees_after_a_minute():
    r = _req()
    for i in range(3):
        ratelimit.check(r, now=100.0 + i)
    with pytest.raises(HTTPException) as e:
        ratelimit.check(r, now=103.0)
    assert e.value.status_code == 429
    ratelimit.check(r, now=170.0)          # a minute later it works again


def test_visitors_are_counted_separately():
    for i in range(3):
        ratelimit.check(_req("1.1.1.1"), now=1.0 + i)
    ratelimit.check(_req("2.2.2.2"), now=5.0)


def test_real_address_comes_from_the_tunnel_header():
    a = _req("127.0.0.1", {"cf-connecting-ip": "9.9.9.9"})
    b = _req("127.0.0.1", {"cf-connecting-ip": "8.8.8.8"})
    for i in range(3):
        ratelimit.check(a, now=1.0 + i)
    ratelimit.check(b, now=5.0)


def test_zero_means_no_limit(monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_PER_MIN", 0)
    for i in range(50):
        ratelimit.check(_req(), now=float(i))
