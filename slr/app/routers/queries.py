from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import Settings
from app.errors import AppError
from app.routers.responses import COMMON_ERROR_RESPONSES
from app.schemas import (
    ExpandQueryRequest,
    ExpandQueryResponse,
    ValidateQueryRequest,
    ValidateQueryResponse,
)
from app.services.boolean_ast import validate_boolean_query
from app.services.interfaces import QueryExpander
from app.services.query_expander import GeminiQueryExpander, run_query_expander

router = APIRouter(prefix="/api/v1/queries", tags=["queries"], responses=COMMON_ERROR_RESPONSES)


@router.post("/expand", response_model=ExpandQueryResponse)
async def expand_query(
    body: ExpandQueryRequest, request: Request
) -> ExpandQueryResponse:
    override: QueryExpander | None = getattr(request.app.state, "query_expander", None)
    if override is not None:
        return await run_query_expander(override, body.keyword, language=body.language)

    settings: Settings = request.app.state.settings
    if not settings.gemini_api_key or not settings.gemini_api_key.strip():
        raise AppError(
            status_code=503,
            code="LLM_NOT_CONFIGURED",
            message="Chưa cấu hình GEMINI_API_KEY trong .env để mở rộng truy vấn bằng AI.",
        )
    expander = GeminiQueryExpander(api_key=settings.gemini_api_key.strip(), model=settings.gemini_model)
    return await expander.expand(body.keyword, language=body.language)


@router.post("/validate", response_model=ValidateQueryResponse)
def validate_query(body: ValidateQueryRequest) -> ValidateQueryResponse:
    errors = validate_boolean_query(body.boolean_query)
    return ValidateQueryResponse(valid=len(errors) == 0, errors=errors)
