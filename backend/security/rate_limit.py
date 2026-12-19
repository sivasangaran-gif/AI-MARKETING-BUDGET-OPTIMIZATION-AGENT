"""In-memory sliding-window rate limiter and upload validation."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from pathlib import Path

ALLOWED_UPLOAD_EXTENSIONS = frozenset(
    {".pdf", ".docx", ".txt", ".md", ".csv", ".xlsx", ".xls", ".json", ".png", ".jpg", ".jpeg", ".webp"}
)


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True


def validate_upload_file(filename: str, size_bytes: int, max_mb: int = 15) -> str:
    """Validate uploaded filename extension and size."""
    safe_name = Path(filename or "").name.strip()
    if not safe_name:
        raise ValueError("Missing filename.")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError(
            f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_UPLOAD_EXTENSIONS)}"
        )
    max_bytes = max_mb * 1024 * 1024
    if size_bytes <= 0:
        raise ValueError("Uploaded file is empty.")
    if size_bytes > max_bytes:
        raise ValueError(f"File size exceeds limit of {max_mb} MB.")
    return ext
