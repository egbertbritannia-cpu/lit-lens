from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT_SLR = Path(__file__).resolve().parents[1]
if str(ROOT_SLR) not in sys.path:
    sys.path.insert(0, str(ROOT_SLR))

from app.config import Settings  # noqa: E402
from app.services.http_retry import SourceBlockedError, SourceRequestError  # noqa: E402
from app.services.interfaces import SourceSearchParams  # noqa: E402
from app.services.openalex import OpenAlexClient  # noqa: E402
from app.services.semantic_scholar import SemanticScholarClient  # noqa: E402


async def main() -> None:
    parser = argparse.ArgumentParser(description="Manual live API smoke check for LitLens")
    parser.add_argument("--source", choices=["openalex", "semantic_scholar"], required=True)
    parser.add_argument(
        "--query",
        default='("machine learning" OR "deep learning") AND "healthcare"',
    )
    parser.add_argument("--max-results", type=int, default=25)
    args = parser.parse_args()

    settings = Settings()
    params = SourceSearchParams(
        boolean_query=args.query,
        year_from=2022,
        year_to=2026,
        min_citations=0,
        max_results=args.max_results,
    )

    client = (
        OpenAlexClient(settings, per_page=25)
        if args.source == "openalex"
        else SemanticScholarClient(settings, per_page=25)
    )

    total = 0
    try:
        async for batch in client.search(params):
            total += len(batch.candidates)
            for c in batch.candidates[:5]:
                print(f"[{c.source}] ({c.year}) {c.doi or 'NO_DOI'} | {c.title[:80]}")
        print(f"DONE {args.source}: fetched {total} candidates")
    except (SourceBlockedError, SourceRequestError) as exc:
        print(f"SOURCE ERROR ({args.source}): {exc}")


if __name__ == "__main__":
    asyncio.run(main())
