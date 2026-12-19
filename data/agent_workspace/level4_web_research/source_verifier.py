"""Source verification, deduplication, and authority ranking helpers."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


def canonical_url(url: str) -> str:
    p = urlparse(url.strip())
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return f"{p.scheme.lower()}://{host}{p.path.rstrip('/')}"


def score_authority(url: str) -> float:
    host = (urlparse(url).hostname or "").lower()
    if host.endswith((".gov", ".gov.in", ".nic.in", ".edu", ".ac.in")):
        return 0.95
    if any(k in host for k in ("indiaai.gov.in", "meity.gov.in", "pib.gov.in", "reuters.com", "apnews.com", "arxiv.org", "nature.com", "blog.google", "openai.com", "microsoft.com")):
        return 0.88
    return 0.60


def verify_and_dedupe_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    clean: list[dict[str, Any]] = []
    for s in sources:
        url = str(s.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        key = canonical_url(url)
        if key in seen:
            continue
        seen.add(key)
        item = dict(s)
        item["authority_score"] = score_authority(url)
        clean.append(item)
    clean.sort(key=lambda x: (-x["authority_score"], str(x.get("url", ""))))
    return clean
