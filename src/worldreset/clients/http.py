"""Thin HTTP client for the stateless, time-gated Record service."""

from __future__ import annotations

from typing import Any, Self

import httpx


class WorldResetHTTPError(Exception):
    def __init__(self, status_code: int, code: str, message: str,
                 retry: dict[str, Any] | None = None, view: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retry = retry
        # The rendered one-line error a model should read.
        self.view = view or f"Error ({code}): {message}"


class WorldResetClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key},
            transport=transport,
            timeout=180,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def close(self) -> None:
        await self._http.aclose()

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await self._http.post(path, json=body)
        if response.is_error:
            payload = response.json()
            # Research routes return {"error", "view"}; legacy routes return {"detail"}.
            detail = payload.get("error") or payload.get("detail") or {}
            if not isinstance(detail, dict):
                detail = {"code": "invalid_request", "message": "Request validation failed."}
            raise WorldResetHTTPError(
                response.status_code,
                detail.get("code", "http_error"),
                detail.get("message", response.reason_phrase),
                detail.get("retry"),
                payload.get("view"),
            )
        return response.json()

    async def sources(self, *, as_of: str, topic: str | None = None) -> dict[str, Any]:
        """Sources with filters and the date range visible at ``as_of``."""
        return await self._research("/v0/sources", as_of, topic=topic)

    async def search(self, *, as_of: str, query: str | None = None, source: str | None = None,
                     filters: dict[str, Any] | None = None, since: str | None = None,
                     until: str | None = None, sort: str | None = None,
                     versions: str | None = None, limit: int | None = None,
                     cursor: str | None = None) -> dict[str, Any]:
        """Search (with ``query``) or list (without) visible Records; continue with ``cursor``."""
        return await self._research("/v0/search", as_of, query=query, source=source, filters=filters,
                                    since=since, until=until, sort=sort, versions=versions,
                                    limit=limit, cursor=cursor)

    async def read(self, *, as_of: str, ref: str, find: str | None = None) -> dict[str, Any]:
        """Open a Record by ``ref`` (``<id>`` or ``<id>#L<n>``)."""
        return await self._research("/v0/read", as_of, ref=ref, find=find)

    async def _research(self, path: str, as_of: str, **arguments: Any) -> dict[str, Any]:
        body = {"context": {"as_of": as_of}}
        body.update({key: value for key, value in arguments.items() if value is not None})
        return await self._post(path, body)

    async def list_records(
        self,
        *,
        source_id: str,
        as_of: str,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        body = {"context": {"as_of": as_of}, "source_id": source_id, "limit": limit}
        if cursor is not None:
            body["cursor"] = cursor
        return await self._post("/v0/records/list", body)

    async def get_record(self, *, record_id: str, as_of: str) -> dict[str, Any]:
        return await self._post(
            "/v0/records/get", {"context": {"as_of": as_of}, "record_id": record_id}
        )

    async def get_image(self, *, record_id: str, as_of: str) -> dict[str, Any]:
        """Return a visible image attachment encoded for JSON transport."""
        return await self._post(
            "/v0/records/image", {"context": {"as_of": as_of}, "record_id": record_id}
        )

    @staticmethod
    def model_view(response: dict[str, Any]) -> dict[str, Any]:
        """Discard the trusted Environment identity from a legacy raw-payload response.

        Research responses need no projection: the model reads their rendered ``view``.
        """
        public = {key: value for key, value in response.items()
                  if key not in {"receipt", "model_receipt"}}
        return public | ({"receipt": response["model_receipt"]} if "model_receipt" in response else {})
