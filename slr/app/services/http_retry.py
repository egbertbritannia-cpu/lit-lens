from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx


class SourceBlockedError(Exception):
    def __init__(self, source: str, status_code: int, message: str) -> None:
        super().__init__(message)
        self.source = source
        self.status_code = status_code
        self.message = message


class SourceRequestError(Exception):
    def __init__(self, source: str, message: str) -> None:
        super().__init__(message)
        self.source = source
        self.message = message


def parse_retry_after(value: str | None, max_wait: float = 15.0) -> float | None:
    if not value:
        return None
    try:
        secs = float(value.strip())
        if secs < 0:
            return 0.0
        return min(secs, max_wait)
    except ValueError:
        return None


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    source: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    max_retries: int = 3,
    base_delay: float = 0.5,
    max_retry_after: float = 15.0,
) -> httpx.Response:
    last_exc: Exception | None = None
    last_status: int | None = None

    for attempt in range(max_retries + 1):
        try:
            resp = await client.request(method, url, params=params, headers=headers)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise SourceRequestError(
                    source, f"{source} network error after {max_retries + 1} attempts: {exc}"
                ) from exc
            delay = base_delay * (2**attempt) + random.uniform(0.0, 0.2 * base_delay)
            await asyncio.sleep(delay)
            continue

        if resp.status_code < 400:
            return resp

        last_status = resp.status_code
        if resp.status_code in (403, 429) or resp.status_code >= 500:
            if attempt >= max_retries:
                if resp.status_code in (403, 429):
                    raise SourceBlockedError(
                        source,
                        resp.status_code,
                        f"{source} bị giới hạn/chặn (HTTP {resp.status_code}) sau {max_retries + 1} lần thử.",
                    )
                raise SourceRequestError(
                    source,
                    f"{source} trả lỗi máy chủ HTTP {resp.status_code} sau {max_retries + 1} lần thử.",
                )

            retry_after = parse_retry_after(
                resp.headers.get("Retry-After"), max_wait=max_retry_after
            )
            delay = (
                retry_after
                if retry_after is not None
                else base_delay * (2**attempt) + random.uniform(0.0, 0.25 * base_delay)
            )
            await asyncio.sleep(delay)
            continue

        # Other 4xx errors are non-retryable client errors
        raise SourceRequestError(
            source, f"{source} HTTP {resp.status_code}: {resp.text[:200]}"
        )

    raise SourceRequestError(
        source, f"{source} failed (status={last_status}, exc={last_exc})"
    )
