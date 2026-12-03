from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.models import Paper, PaperSource, Project, SearchRun
from app.services.dedup import upsert_candidate
from app.services.normalize import (
    PaperCandidate,
    normalize_doi,
    normalize_title,
    reconstruct_abstract,
)


@pytest.mark.parametrize(
    ("raw_doi", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("10.1038/S41591-024-02891-4", "10.1038/s41591-024-02891-4"),
        ("https://doi.org/10.1038/s41591-024-02891-4.", "10.1038/s41591-024-02891-4"),
        ("http://dx.doi.org/10.1016/j.artmed.2025.102741 ", "10.1016/j.artmed.2025.102741"),
        ("DOI: 10.1109/JBHI.2024.3391042.", "10.1109/jbhi.2024.3391042"),
        ("doi:10.1056/AIoa2300192/", "10.1056/aioa2300192"),
    ],
)
def test_normalize_doi_cases(raw_doi: str | None, expected: str | None) -> None:
    assert normalize_doi(raw_doi) == expected


@pytest.mark.parametrize(
    ("raw_title", "expected"),
    [
        ("Deep Learning: A Survey!", "deep learning a survey"),
        ("  AI-Driven   EHR   Prediction (2025) ", "ai driven ehr prediction 2025"),
        ("COVID–19 & ICU Mortality", "covid 19 icu mortality"),
    ],
)
def test_normalize_title_cases(raw_title: str, expected: str) -> None:
    assert normalize_title(raw_title) == expected


@pytest.mark.parametrize(
    ("inv_index", "expected"),
    [
        (None, None),
        ({}, None),
        ({"Sepsis": [0], "early": [1], "detection.": [2]}, "Sepsis early detection."),
        ({"world": [1], "Hello": [0]}, "Hello world"),
    ],
)
def test_reconstruct_abstract_cases(
    inv_index: dict[str, list[int]] | None, expected: str | None
) -> None:
    assert reconstruct_abstract(inv_index) == expected


def _seed_project_and_run(db: Session, name: str = "P1") -> tuple[Project, SearchRun]:
    proj = Project(name=name)
    db.add(proj)
    db.flush()
    run = SearchRun(
        project_id=proj.id,
        status="running",
        keyword="ml",
        boolean_query="ml",
        run_fingerprint="fp",
        sources=["openalex", "semantic_scholar"],
    )
    db.add(run)
    db.flush()
    return proj, run


def test_merge_by_doi_preserves_longest_abstract_max_citations_and_oa_url(
    db_session: Session,
) -> None:
    proj, run = _seed_project_and_run(db_session)
    c1 = PaperCandidate(
        source="openalex",
        source_id="W1",
        doi="https://doi.org/10.1000/ABC.",
        title="Graph Neural Networks in Healthcare",
        year=2024,
        authors=["Alice"],
        abstract="Short abstract.",
        citations=10,
        is_open_access=False,
        oa_url=None,
    )
    c2 = PaperCandidate(
        source="semantic_scholar",
        source_id="S2_1",
        doi="10.1000/abc",
        title="Graph Neural Networks in Healthcare",
        year=2024,
        authors=["Alice", "Bob"],
        abstract="Much longer and detailed abstract about graph neural networks in clinical care.",
        citations=42,
        is_open_access=True,
        oa_url="https://example.org/paper.pdf",
    )

    r1 = upsert_candidate(db_session, proj.id, run.id, c1, dedup_enabled=True)
    r2 = upsert_candidate(db_session, proj.id, run.id, c2, dedup_enabled=True)
    db_session.commit()

    assert r1.action == "inserted"
    assert r2.action == "merged"
    assert r2.paper_id == r1.paper_id

    paper = db_session.get(Paper, r1.paper_id)
    assert paper is not None
    assert paper.doi == "10.1000/abc"
    assert paper.citations == 42
    assert paper.abstract == c2.abstract
    assert paper.is_open_access is True
    assert paper.oa_url == "https://example.org/paper.pdf"
    assert len(paper.authors) == 2
    assert db_session.query(PaperSource).filter(PaperSource.paper_id == paper.id).count() == 2


def test_missing_doi_fuzzy_merge_above_95_and_flag_between_85_and_94(
    db_session: Session,
) -> None:
    proj, run = _seed_project_and_run(db_session)
    base = PaperCandidate(
        source="openalex",
        source_id="W_base",
        doi=None,
        title="Multimodal Transformer for Early Sepsis Prediction in Intensive Care Units",
        year=2024,
        authors=[],
        abstract=None,
        citations=5,
    )
    near_identical = PaperCandidate(
        source="semantic_scholar",
        source_id="S2_exact",
        doi=None,
        title="Multimodal Transformer for Early Sepsis Prediction in Intensive Care Unit",
        year=2025,  # within +-1 year
        citations=12,
    )
    uncertain = PaperCandidate(
        source="semantic_scholar",
        source_id="S2_uncertain",
        doi=None,
        title="Multimodal Transformer for Early Sepsis Detection in Critical Care Units",
        year=2024,
        citations=3,
    )

    r_base = upsert_candidate(db_session, proj.id, run.id, base, dedup_enabled=True)
    r_exact = upsert_candidate(db_session, proj.id, run.id, near_identical, dedup_enabled=True)
    r_uncertain = upsert_candidate(db_session, proj.id, run.id, uncertain, dedup_enabled=True)
    db_session.commit()

    assert r_base.action == "inserted"
    assert r_exact.action == "merged"
    assert r_exact.paper_id == r_base.paper_id

    assert r_uncertain.action == "inserted_flagged"
    assert r_uncertain.paper_id != r_base.paper_id
    flagged_paper = db_session.get(Paper, r_uncertain.paper_id)
    assert flagged_paper is not None
    assert flagged_paper.possible_duplicate_of == r_base.paper_id
    assert flagged_paper.duplicate_similarity is not None
    assert 0.85 <= flagged_paper.duplicate_similarity < 0.95


def test_dedup_disabled_still_enforces_unique_doi_and_project_isolation(
    db_session: Session,
) -> None:
    p1, run1 = _seed_project_and_run(db_session, "P1")
    p2, run2 = _seed_project_and_run(db_session, "P2")

    cand_a = PaperCandidate(
        source="openalex",
        source_id="W100",
        doi="10.1000/iso",
        title="Federated Learning for Clinical EHR",
        year=2025,
    )
    cand_a_s2 = PaperCandidate(
        source="semantic_scholar",
        source_id="S100",
        doi="10.1000/iso",
        title="Federated Learning for Clinical EHR",
        year=2025,
    )
    cand_no_doi_dup = PaperCandidate(
        source="semantic_scholar",
        source_id="S101",
        doi=None,
        title="Federated Learning for Clinical EHR",
        year=2025,
    )

    r1 = upsert_candidate(db_session, p1.id, run1.id, cand_a, dedup_enabled=False)
    r2 = upsert_candidate(db_session, p1.id, run1.id, cand_a_s2, dedup_enabled=False)
    r3 = upsert_candidate(db_session, p1.id, run1.id, cand_no_doi_dup, dedup_enabled=False)
    r_p2 = upsert_candidate(db_session, p2.id, run2.id, cand_a, dedup_enabled=True)
    db_session.commit()

    # Same DOI in same project still merges even with dedup=False
    assert r1.action == "inserted"
    assert r2.action == "merged"
    assert r2.paper_id == r1.paper_id

    # Missing DOI is NOT title-merged when dedup=False
    assert r3.action == "inserted"
    assert r3.paper_id != r1.paper_id

    # Different project is completely isolated
    assert r_p2.action == "inserted"
    assert r_p2.paper_id != r1.paper_id
