"""Copy an existing SQLite workspace to an EMPTY PostgreSQL database and Drive.

Dry-run is the default. URLs and OAuth secrets are read from environment/.env only.
Run before starting the production API, which otherwise creates a default project.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select, text

from app.config import Settings
from app.db import Base, create_db_engine
from app import models  # noqa: F401
from app.services.file_storage import drive_file_id, save_file


def migrate(source_url: str, settings: Settings, *, apply: bool = False,
            source_data_dir: Path | None = None) -> dict[str, int]:
    source = create_db_engine(source_url)
    destination = create_db_engine(settings.database_url)
    try:
        if source.dialect.name != "sqlite" or destination.dialect.name != "postgresql":
            raise ValueError("Source must be SQLite; destination must be PostgreSQL.")
        if settings.storage_backend != "google_drive":
            raise ValueError("Set STORAGE_BACKEND=google_drive before cloud migration.")
        counts: dict[str, int] = {}
        rows_by_table = {}
        with source.connect() as connection, destination.connect() as target:
            for table in Base.metadata.sorted_tables:
                rows = [dict(row) for row in connection.execute(select(table)).mappings()]
                if target.scalar(select(func.count()).select_from(table)):
                    raise ValueError(f"Target table {table.name} is not empty. No data was copied.")
                counts[table.name] = len(rows)
                rows_by_table[table.name] = rows
        if not apply:
            return counts

        root = (source_data_dir or settings.data_dir).resolve()
        references: dict[str, str] = {}
        # Check all source files BEFORE uploading or writing the destination database.
        for table in Base.metadata.sorted_tables:
            field = {"papers": "pdf_path", "library_pdf_versions": "file_path",
                     "import_batches": "source_file_path"}.get(table.name)
            if not field:
                continue
            for row in rows_by_table[table.name]:
                value = row.get(field)
                if not value or drive_file_id(value):
                    continue
                path = Path(value).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise ValueError(f"Missing/unsafe source file in {table.name}, row {row['id']}")
                if path.stat().st_size > settings.max_pdf_size_mb * 1024 * 1024:
                    raise ValueError(f"File exceeds MAX_PDF_SIZE_MB in {table.name}, row {row['id']}")
        for table in Base.metadata.sorted_tables:
            field = {"papers": "pdf_path", "library_pdf_versions": "file_path",
                     "import_batches": "source_file_path"}.get(table.name)
            if not field:
                continue
            for row in rows_by_table[table.name]:
                value = row.get(field)
                if not value or drive_file_id(value):
                    continue
                if value not in references:
                    path = Path(value)
                    mime = "application/pdf" if field != "source_file_path" else "text/plain"
                    references[value] = save_file(settings, path.read_bytes(), path, mime)
                row[field] = references[value]

        with destination.begin() as target:
            # Recheck under a transaction: migration requires the production API to be stopped.
            for table in Base.metadata.sorted_tables:
                if target.scalar(select(func.count()).select_from(table)):
                    raise ValueError("Target changed during migration. Stop the API and retry with an empty target.")
            duplicate_links = []
            for table in Base.metadata.sorted_tables:
                rows = rows_by_table[table.name]
                if table.name == "papers":
                    for row in rows:
                        if row.get("possible_duplicate_of") is not None:
                            duplicate_links.append((row["id"], row["possible_duplicate_of"]))
                            row["possible_duplicate_of"] = None
                for offset in range(0, len(rows), 200):
                    target.execute(table.insert(), rows[offset:offset + 200])
            for paper_id, duplicate_id in duplicate_links:
                target.execute(Base.metadata.tables["papers"].update().where(
                    Base.metadata.tables["papers"].c.id == paper_id).values(possible_duplicate_of=duplicate_id))
            for table in Base.metadata.sorted_tables:
                if "id" in table.c:
                    # Table names come only from SQLAlchemy metadata, never user input.
                    target.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                                        f"COALESCE((SELECT MAX(id) FROM {table.name}), 1), "
                                        f"EXISTS(SELECT 1 FROM {table.name})) "
                                        f"WHERE pg_get_serial_sequence('{table.name}', 'id') IS NOT NULL"))
                actual = target.scalar(select(func.count()).select_from(table))
                if actual != counts[table.name]:
                    raise ValueError(f"Row count mismatch for {table.name}; transaction rolled back.")
        return counts
    finally:
        source.dispose()
        destination.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Path to the existing SQLite database")
    parser.add_argument("--source-data-dir", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    source_path = Path(args.source).resolve()
    if not source_path.is_file():
        parser.error("SQLite source file does not exist")
    try:
        result = migrate(f"sqlite:///{source_path.as_posix()}", Settings(_env_file=args.env_file), apply=args.apply,
                         source_data_dir=args.source_data_dir)
    except Exception as error:
        # Connection exceptions can contain database URLs; never dump credentials.
        print(f"Migration stopped ({type(error).__name__}). Check configuration and source files; target must be empty.")
        raise SystemExit(1)
    print("APPLIED" if args.apply else "DRY RUN (no uploads or database writes)", result)
