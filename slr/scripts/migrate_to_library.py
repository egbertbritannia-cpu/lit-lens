#!/usr/bin/env python
"""CLI entrypoint to migrate legacy `papers` rows into the centralized library schema."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_SLR_ROOT = Path(__file__).resolve().parent.parent
if str(_SLR_ROOT) not in sys.path:
    sys.path.insert(0, str(_SLR_ROOT))

from app.config import Settings  # noqa: E402
from app.db import create_db_engine, create_session_factory  # noqa: E402
from app.services.migration_script import migrate_to_library  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    settings = Settings()
    parser = argparse.ArgumentParser(description="Migrate papers table to library model")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without committing changes",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=settings.data_dir,
        help=f"Base data directory (default: {settings.data_dir})",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=settings.database_url,
        help="SQLAlchemy database URL (default: Settings().database_url)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logger.info("Starting migration to library model")
    logger.info("Data directory: %s", args.data_dir)
    logger.info("Database URL: %s", args.database_url)
    logger.info("Dry run: %s", args.dry_run)

    engine = create_db_engine(args.database_url)
    session_factory = create_session_factory(engine)
    db = session_factory()
    try:
        result = migrate_to_library(
            db=db,
            dry_run=args.dry_run,
            data_dir=args.data_dir,
        )
        logger.info(
            "Migration finished: records=%s links=%s pdfs=%s missing_pdfs=%s collisions=%s",
            result.n_library_records_created,
            result.n_links_created,
            result.n_pdfs_moved,
            len(result.missing_pdfs),
            len(result.same_project_doi_collisions),
        )
        if result.errors:
            for err in result.errors:
                logger.error("Migration error: %s", err)
            return 1
        return 0
    except Exception as exc:
        logger.error("Migration failed: %s", exc, exc_info=True)
        db.rollback()
        return 1
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
