from source_verifier import score_authority, verify_and_dedupe_sources


def test_deduplication_and_invalid_url_filtering() -> None:
    sources = [
        {"url": "https://www.reuters.com/tech/", "title": "Reuters A"},
        {"url": "https://reuters.com/tech", "title": "Reuters Dup"},
        {"url": "https://indiaai.gov.in/article", "title": "IndiaAI"},
        {"url": "ftp://invalid.local/file", "title": "Bad"},
        {"url": "", "title": "Empty"},
    ]
    out = verify_and_dedupe_sources(sources)
    assert len(out) == 2
    assert out[0]["url"] == "https://indiaai.gov.in/article"
    assert score_authority("https://meity.gov.in") >= 0.90
