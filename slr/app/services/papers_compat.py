"""Keep the existing paper API usable for linked library records."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import Settings

from app.models import LibraryPdfVersion, LibraryRecord, Paper, ProjectPaperLink
from app.services.library_identity import doi_matches


def merged_paper_history(db: Session, project_id: int, paper_id: int, *, active_only: bool = False) -> dict[str, Any] | None:
    """Find a paper retained as review history after its library identities were merged."""
    links = db.execute(select(ProjectPaperLink).where(ProjectPaperLink.project_id == project_id)).scalars().all()
    for link in links:
        if active_only and link.deleted_at is not None:
            continue
        for entry in link.provenance_json or []:
            if entry.get("merged_paper_id") == paper_id:
                return entry
    return None


def ensure_paper_for_link(db: Session, link: ProjectPaperLink, record: LibraryRecord) -> Paper:
    """Create a review paper once, or recover its original migration identity."""
    for item in link.provenance_json or []:
        paper_id = item.get("migrated_from_paper_id") or item.get("review_paper_id")
        if paper_id is not None:
            paper = db.get(Paper, int(paper_id))
            if paper is not None and paper.project_id == link.project_id:
                return paper

    paper = None
    if record.doi:
        paper = db.execute(select(Paper).where(
            Paper.project_id == link.project_id, Paper.doi == record.doi
        )).scalar_one_or_none()
    if paper is None:
        version = db.get(LibraryPdfVersion, link.pdf_version_id) if link.pdf_version_id else None
        paper = Paper(
            project_id=link.project_id, doi=record.doi, title=record.title,
            title_norm=record.title_norm, year=record.year, authors=list(record.authors or []),
            venue=record.venue, abstract=record.abstract, citations=record.citations,
            is_open_access=record.is_open_access, oa_url=record.oa_url,
            screening_status=link.screening_status, screening_reason=link.screening_reason,
            extracted_json=link.extracted_json, extraction_schema_hash=link.extraction_schema_hash,
            extraction_edited=link.extraction_edited, extraction_error=link.extraction_error,
            markdown_content=link.markdown_content, truncated_for_llm=link.truncated_for_llm,
            deleted_at=link.deleted_at, pdf_path=version.file_path if version else None,
            status="extracted" if link.extracted_json else ("manual_uploaded" if version else "metadata_only"),
        )
        db.add(paper)
        db.flush()
    link.provenance_json = [*(link.provenance_json or []), {"review_paper_id": paper.id}]
    return paper


def restore_review_papers(db: Session) -> None:
    """Complete review entries for library links created before compatibility support."""
    links = db.execute(select(ProjectPaperLink)).scalars().all()
    for link in links:
        record = db.get(LibraryRecord, link.library_record_id)
        if record is not None:
            paper = ensure_paper_for_link(db, link, record)
            version = db.get(LibraryPdfVersion, link.pdf_version_id) if link.pdf_version_id else None
            if version is not None:
                paper.pdf_path = version.file_path


def register_search_paper(db: Session, paper: Paper) -> None:
    """Make newly discovered review papers available in the shared library."""
    link = find_link_for_paper(db, paper)
    if link is not None:
        sync_screening_to_link(db, paper)
        return
    record = None
    if paper.doi:
        record = db.execute(select(LibraryRecord).where(
            doi_matches(paper.doi, db)
        )).scalar_one_or_none()
    if record is None:
        record = LibraryRecord(
            doi=paper.doi, title=paper.title, title_norm=paper.title_norm,
            year=paper.year, authors=list(paper.authors or []), venue=paper.venue,
            abstract=paper.abstract, citations=paper.citations,
            is_open_access=paper.is_open_access, oa_url=paper.oa_url,
            metadata_sources={"search": True},
        )
        db.add(record)
        db.flush()
    existing = db.execute(select(ProjectPaperLink).where(
        ProjectPaperLink.project_id == paper.project_id,
        ProjectPaperLink.library_record_id == record.id,
    )).scalar_one_or_none()
    if existing is not None:
        if not any(item.get("migrated_from_paper_id") or item.get("review_paper_id")
                   for item in (existing.provenance_json or [])):
            existing.provenance_json = [
                *(existing.provenance_json or []), {"review_paper_id": paper.id}
            ]
            sync_screening_to_link(db, paper)
        return
    link = ProjectPaperLink(
        project_id=paper.project_id, library_record_id=record.id,
        screening_status=paper.screening_status, screening_reason=paper.screening_reason,
        deleted_at=paper.deleted_at, first_run_id=paper.first_run_id,
        source_origin="search", provenance_json=[{"migrated_from_paper_id": paper.id, "origin": "search"}],
    )
    db.add(link)
    db.flush()


def find_link_for_paper(db: Session, paper: Paper) -> ProjectPaperLink | None:
    links = db.execute(select(ProjectPaperLink).where(
        ProjectPaperLink.project_id == paper.project_id
    )).scalars().all()
    for link in links:
        if any(item.get("review_paper_id") == paper.id or
               item.get("migrated_from_paper_id") == paper.id
               for item in (link.provenance_json or [])):
            return link
    return None


def sync_screening_to_link(db: Session, paper: Paper) -> None:
    """Copy review state to the link identifying this exact paper."""
    link = find_link_for_paper(db, paper)
    if link is None:
        return
    link.screening_status = paper.screening_status
    link.screening_reason = paper.screening_reason
    link.deleted_at = paper.deleted_at
    link.extracted_json = paper.extracted_json
    link.extraction_schema_hash = paper.extraction_schema_hash
    link.extraction_edited = paper.extraction_edited
    link.extraction_error = paper.extraction_error
    link.markdown_content = paper.markdown_content
    link.truncated_for_llm = paper.truncated_for_llm


def sync_pdf_to_library(db: Session, paper: Paper, data_dir: Path, settings: Settings | None = None) -> None:
    """Copy a project's PDF to a content-addressed library file and attach a version."""
    link = find_link_for_paper(db, paper)
    if link is None and settings is not None and settings.storage_backend == "google_drive":
        register_search_paper(db, paper)
        link = find_link_for_paper(db, paper)
    if link is None or not paper.pdf_path:
        return
    if settings is not None and settings.storage_backend == "google_drive":
        from app.services.file_storage import drive_file_id, save_file
        if drive_file_id(paper.pdf_path):
            return
        source = Path(paper.pdf_path).resolve()
        if not source.is_relative_to(data_dir.resolve()) or not source.is_file():
            raise ValueError("Không tìm thấy PDF trong thư mục dữ liệu.")
        content = source.read_bytes()
        file_hash = hashlib.sha256(content).hexdigest()
        versions = db.execute(select(LibraryPdfVersion).where(
            LibraryPdfVersion.library_record_id == link.library_record_id
        )).scalars().all()
        version = next((item for item in versions if item.file_hash == file_hash), None)
        if version is None:
            reference = save_file(settings, content, data_dir / "library" / "pdfs" / f"{file_hash}.pdf", "application/pdf")
            version = LibraryPdfVersion(library_record_id=link.library_record_id,
                version=max((item.version for item in versions), default=0) + 1,
                file_path=reference, file_hash=file_hash, file_size_bytes=len(content),
                source_description=f"Project {paper.project_id}, paper {paper.id}")
            db.add(version)
            db.flush()
        link.pdf_version_id = version.id
        paper.pdf_path = version.file_path
        db.commit()
        source.unlink(missing_ok=True)
        return
    source = Path(paper.pdf_path).resolve()
    if not source.is_relative_to(data_dir.resolve()) or not source.is_file():
        raise ValueError("Không tìm thấy PDF trong thư mục dữ liệu.")
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    file_hash = digest.hexdigest()
    versions = db.execute(select(LibraryPdfVersion).where(
        LibraryPdfVersion.library_record_id == link.library_record_id
    )).scalars().all()
    version = next((item for item in versions if item.file_hash == file_hash), None)
    if version is not None and not Path(version.file_path).is_file():
        destination = Path(version.file_path).resolve()
        if not destination.is_relative_to(data_dir.resolve()):
            raise ValueError("Đường dẫn PDF trong thư viện không hợp lệ.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as tmp:
            temporary = Path(tmp.name)
        try:
            shutil.copyfile(source, temporary)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    if version is None:
        pdf_dir = data_dir / "library" / "pdfs"
        pdf_dir.mkdir(parents=True, exist_ok=True)
        destination = pdf_dir / f"{link.library_record_id}_{file_hash}.pdf"
        if not destination.exists():
            with tempfile.NamedTemporaryFile(dir=pdf_dir, suffix=".tmp", delete=False) as tmp:
                temporary = Path(tmp.name)
            try:
                shutil.copyfile(source, temporary)
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        version = LibraryPdfVersion(
            library_record_id=link.library_record_id,
            version=max((item.version for item in versions), default=0) + 1,
            file_path=str(destination), file_hash=file_hash,
            file_size_bytes=destination.stat().st_size,
            source_description=f"Project {paper.project_id}, paper {paper.id}",
        )
        db.add(version)
        db.flush()
    link.pdf_version_id = version.id
    paper.pdf_path = version.file_path
