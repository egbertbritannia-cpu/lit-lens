from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import ExpandQueryResponse
from app.services.boolean_ast import (
    parse_boolean_query,
    to_openalex,
    to_s2,
    validate_boolean_query,
)


@pytest.mark.parametrize(
    "query",
    [
        '"machine learning" AND "healthcare"',
        '("machine learning" OR "deep learning") AND ("EHR" OR "clinical prediction")',
        '("sepsis" OR "septic shock") AND ("ICU" OR "intensive care") AND NOT "pediatric"',
        '("federated learning" OR "split learning") AND "privacy"',
        '"graph neural network" AND ("drug discovery" OR "polypharmacy")',
        '("vision-language" OR "multimodal") AND "radiology" AND NOT "animal"',
        '("transformer" OR "BERT") AND ("clinical notes" OR "electronic health records")',
        'diabetic AND retinopathy AND ("fairness" OR "bias")',
        '("wearable" OR "PPG") AND "arrhythmia"',
        '"systematic review" AND ("large language model" OR "LLM")',
    ],
)
def test_parse_and_transpile_10_sample_queries(query: str) -> None:
    assert validate_boolean_query(query) == []
    ast = parse_boolean_query(query)
    oa = to_openalex(ast)
    s2 = to_s2(ast)
    assert oa.strip() != ""
    assert s2.strip() != ""
    if " OR " in query:
        assert " OR " in oa
        assert " | " in s2
    if " AND " in query:
        assert " AND " in oa
        assert " + " in s2


@pytest.mark.parametrize(
    "bad_query",
    [
        "",
        "   ",
        "()",
        '(("machine learning" AND "healthcare")',
        '"machine learning" AND "healthcare")',
        '"machine learning" AND',
        'OR "healthcare"',
        '"unclosed phrase AND "healthcare"',
        '"a" AND OR "b"',
        "NOT",
    ],
)
def test_validate_catches_unbalanced_parens_trailing_operator_empty(
    bad_query: str, client: TestClient
) -> None:
    resp = client.post("/api/v1/queries/validate", json={"boolean_query": bad_query})
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is False
    assert len(body["errors"]) >= 1


def test_expand_keyword_validation_1_to_200_chars(client: TestClient) -> None:
    empty_resp = client.post("/api/v1/queries/expand", json={"keyword": ""})
    assert empty_resp.status_code == 422
    assert empty_resp.json()["code"] == "VALIDATION_ERROR"

    too_long_resp = client.post("/api/v1/queries/expand", json={"keyword": "x" * 201})
    assert too_long_resp.status_code == 422
    assert too_long_resp.json()["code"] == "VALIDATION_ERROR"


def test_query_expander_retries_up_to_2_times_on_invalid_syntax(
    test_settings: Settings,
) -> None:
    class FlakyExpander:
        def __init__(self, outputs: list[str]) -> None:
            self.outputs = outputs
            self.calls = 0

        async def expand(self, keyword: str, language: str = "en") -> ExpandQueryResponse:
            q = self.outputs[min(self.calls, len(self.outputs) - 1)]
            self.calls += 1
            return ExpandQueryResponse(
                boolean_query=q,
                concept_groups=[[keyword]],
                notes="fake",
            )

    app = create_app(test_settings)
    flaky = FlakyExpander(
        [
            '("ml" AND ',
            '("ml" OR "dl"))',
            '("ml" OR "dl") AND "healthcare"',
        ]
    )
    app.state.query_expander = flaky
    with TestClient(app) as c:
        resp = c.post("/api/v1/queries/expand", json={"keyword": "ml healthcare"})
        assert resp.status_code == 200
        assert resp.json()["boolean_query"] == '("ml" OR "dl") AND "healthcare"'
        assert flaky.calls == 3

    always_bad = FlakyExpander(['("broken', '("broken', '("broken'])
    app.state.query_expander = always_bad
    with TestClient(app) as c:
        resp = c.post("/api/v1/queries/expand", json={"keyword": "ml healthcare"})
        assert resp.status_code == 502
        assert resp.json()["code"] == "EXPANDER_INVALID_OUTPUT"
        assert always_bad.calls == 3


def test_expand_returns_503_when_gemini_key_missing(test_settings: Settings) -> None:
    no_key = test_settings.model_copy(update={"gemini_api_key": None})
    app = create_app(no_key)
    with TestClient(app) as c:
        resp = c.post("/api/v1/queries/expand", json={"keyword": "sepsis"})
        assert resp.status_code == 503
        assert resp.json()["code"] == "LLM_NOT_CONFIGURED"
