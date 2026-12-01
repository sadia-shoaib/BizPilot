"""Small shared helpers: IDs, rounding, date ranges and rate limiting."""
from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from typing import Deque, Dict, Tuple


def generate_reference(prefix: str) -> str:
    stamp = datetime.utcnow().strftime("%y%m%d")
    return f"{prefix}-{stamp}-{secrets.token_hex(3).upper()}"


def money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def daterange(start: date, end: date) -> list[date]:
    days = (end - start).days
    return [start + timedelta(days=i) for i in range(max(days + 1, 0))]


class SlidingWindowLimiter:
    """In-process rate limiter; adequate for a single-node deployment."""

    def __init__(self, limit_per_minute: int):
        self.limit = max(limit_per_minute, 1)
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> Tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] < cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_after = int(60 - (now - hits[0])) + 1
                return False, retry_after
            hits.append(now)
            return True, 0


def sentiment_from_rating(rating: int, comment: str = "") -> str:
    negative_words = ("bad", "cold", "slow", "rude", "expensive", "worst", "late", "tasteless")
    if any(word in comment.lower() for word in negative_words):
        return "negative"
    if rating >= 4:
        return "positive"
    if rating <= 2:
        return "negative"
    return "neutral"
