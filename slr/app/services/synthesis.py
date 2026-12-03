from __future__ import annotations

import csv
import io
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Paper, Project
from app.schemas import SchemaField, SynthesisMatrixResponse, SynthesisRow
from app.services.export import escape_csv_cell


def build_synthesis_matrix(
    db: Session, project_id: int, search: str | None = None
) -> SynthesisMatrixResponse:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(404, "PROJECT_NOT_FOUND", f"Không tìm thấy dự án #{project_id}.")

    columns = [SchemaField.model_validate(item) for item in project.extraction_schema]
    papers = (
        db.execute(
            select(Paper)
            .where(
                Paper.project_id == project_id,
                Paper.deleted_at.is_(None),
                Paper.screening_status == "include",
                Paper.status == "extracted",
                Paper.extracted_json.is_not(None),
            )
            .order_by(Paper.year.desc().nullslast(), Paper.id.asc())
        )
        .scalars()
        .all()
    )

    q = search.strip().lower() if search else ""
    rows: list[SynthesisRow] = []
    for p in papers:
        ext = dict(p.extracted_json or {})
        if q:
            haystack = " ".join(
                [
                    p.title.lower(),
                    (p.doi or "").lower(),
                    " ".join(p.authors).lower(),
                    json.dumps(ext, ensure_ascii=False).lower(),
                ]
            )
            if q not in haystack:
                continue
        rows.append(
            SynthesisRow(
                paper_id=p.id,
                doi=p.doi,
                title=p.title,
                year=p.year,
                authors=list(p.authors),
                extraction_schema_hash=p.extraction_schema_hash,
                schema_stale=(p.extraction_schema_hash != project.extraction_schema_hash),
                extracted_json=ext,
            )
        )

    return SynthesisMatrixResponse(
        project_id=project_id,
        extraction_schema_hash=project.extraction_schema_hash,
        columns=columns,
        rows=rows,
    )


def build_synthesis_csv(matrix: SynthesisMatrixResponse) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")

    headers = [
        "Paper ID",
        "DOI",
        "Title",
        "Year",
        *[f"{col.label} ({col.key})" for col in matrix.columns],
    ]
    writer.writerow([escape_csv_cell(h) for h in headers])

    for row in matrix.rows:
        dynamic_cells = [row.extracted_json.get(col.key) for col in matrix.columns]
        csv_row = [
            row.paper_id,
            row.doi or "",
            row.title,
            row.year if row.year is not None else "",
            *dynamic_cells,
        ]
        writer.writerow([escape_csv_cell(cell) for cell in csv_row])

    return ("\ufeff" + buf.getvalue()).encode("utf-8")
