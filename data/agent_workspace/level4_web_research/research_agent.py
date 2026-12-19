"""Live Web Research runner leveraging SUPER WEB's grounded search engine."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import get_backend_settings
from backend.database.db import Database
from backend.llm.registry import MultiLLMRegistry
from backend.search.web_search import perform_web_research
from source_verifier import verify_and_dedupe_sources

QUERY = "Latest Artificial Intelligence developments and opportunities in India in December 2026"


def main() -> int:
    settings = get_backend_settings()
    db = Database(settings.db_path)
    llm = MultiLLMRegistry(settings, db)
    res = perform_web_research(QUERY, llm)
    verified = verify_and_dedupe_sources(res["sources"])

    out_dir = Path(__file__).resolve().parent
    (out_dir / "research_raw.json").write_text(json.dumps({**res, "verified_sources": verified}, indent=2), encoding="utf-8")

    lines = [
        "# Level 4 — Live Web Research Report",
        "",
        f"**Query:** {QUERY}",
        f"**Live Search Executed:** `{bool(settings.gemini_api_key)}` (provider: `gemini:{settings.gemini_model}`)",
        f"**Verified Citations Returned:** **{len(verified)}**",
        "",
    ]
    if res["warnings"]:
        lines.append("## Warnings / Blockers")
        for w in res["warnings"]:
            lines.append(f"- {w}")
        lines.append("")
    lines.extend(["## Synthesized Findings", "", res["summary"], "", "## Citations (Returned by Search Grounding Only)"])
    if verified:
        for idx, s in enumerate(verified, start=1):
            lines.append(f"{idx}. [{s.get('title') or s['url']}]({s['url']}) — authority `{s['authority_score']}`")
    else:
        lines.append("- No grounded citation URLs returned.")
    (out_dir / "research_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"verified_sources={len(verified)} warnings={len(res['warnings'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
