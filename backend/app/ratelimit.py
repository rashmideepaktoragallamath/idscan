"""A small per-visitor limit on scans per minute. Kept in memory: nothing is stored on disk."""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from . import config

_hits: dict[str, deque] = defaultdict(deque)


def client_key(request: Request) -> str:
    """The visitor's address. Behind a tunnel or proxy the real one is in a header."""
    h = request.headers
    fwd = h.get("cf-connecting-ip") or (h.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "unknown")


def check(request: Request, now: float | None = None) -> None:
    limit = config.RATE_LIMIT_PER_MIN
    if limit <= 0:
        return
    now = time.monotonic() if now is None else now
    q = _hits[client_key(request)]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, f"Too many scans. Please wait a minute and try again (limit {limit} per minute).")
    q.append(now)
    if len(_hits) > 5000:  # forget visitors who have been quiet
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            _hits.pop(k, None)
