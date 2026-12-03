from __future__ import annotations

import asyncio
import json
from typing import Any

from google import genai
from google.genai import types

from app.errors import AppError
from app.schemas import ExpandQueryResponse
from app.services.boolean_ast import validate_boolean_query
from app.services.interfaces import QueryExpander

_SYSTEM_PROMPT = (
    "You are an expert Systematic Literature Review (SLR) search strategist. "
    "Given an English research keyword or topic, generate an academic Boolean search query "
    "using ONLY uppercase operators AND, OR, NOT, parentheses (...), and double-quoted phrases \"...\". "
    "Organize synonyms into at most 4 concept groups joined by AND, with synonyms inside each group joined by OR. "
    "Return valid JSON matching the requested schema."
)


class GeminiQueryExpander:
    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    def _call_gemini_sync(self, prompt: str) -> ExpandQueryResponse:
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=ExpandQueryResponse,
                temperature=0.2,
            ),
        )
        raw_text = response.text or ""
        data: Any = json.loads(raw_text)
        return ExpandQueryResponse.model_validate(data)

    async def expand(self, keyword: str, language: str = "en") -> ExpandQueryResponse:
        return await expand_with_retries(
            lambda prompt_text: asyncio.to_thread(self._call_gemini_sync, prompt_text),
            keyword=keyword,
            language=language,
        )


async def expand_with_retries(
    invoke: Any,
    keyword: str,
    language: str = "en",
    max_retries: int = 2,
) -> ExpandQueryResponse:
    last_errors: list[str] = []
    prompt = f"Topic ({language}): {keyword}"
    for attempt in range(max_retries + 1):
        if attempt > 0 and last_errors:
            prompt = (
                f"Topic ({language}): {keyword}\n"
                f"Previous boolean_query had syntax errors: {'; '.join(last_errors)}. "
                "Fix the syntax using balanced parentheses, quoted phrases, and uppercase AND/OR/NOT."
            )
        result: ExpandQueryResponse = await invoke(prompt)
        errors = validate_boolean_query(result.boolean_query)
        if not errors:
            return result
        last_errors = errors

    raise AppError(
        status_code=502,
        code="EXPANDER_INVALID_OUTPUT",
        message="AI sinh truy vấn Boolean sai cú pháp sau nhiều lần thử.",
        details={"errors": last_errors},
    )


async def run_query_expander(
    expander: QueryExpander, keyword: str, language: str = "en"
) -> ExpandQueryResponse:
    if isinstance(expander, GeminiQueryExpander):
        return await expander.expand(keyword, language=language)

    return await expand_with_retries(
        lambda _prompt: expander.expand(keyword, language=language),
        keyword=keyword,
        language=language,
    )
