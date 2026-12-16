"""One small HTTP interface for every outside call (Energinet, Energy-Charts, ENTSO-E, ECB, Eloverblik, DataHub,
Monitor ERP), so tests can hand in a fake: fetch(url, method="GET", headers=None, body=None, timeout=30) → Response."""
from __future__ import annotations

import json as _json

import httpx


class FetchError(Exception):
    pass


class Response:
    def __init__(self, status: int, body: bytes, headers: dict | None = None):
        self.status = status
        self._body = body
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self._body.decode("utf-8", errors="replace")

    def json(self):
        return _json.loads(self._body)


_client = None


def default_fetch(url: str, method: str = "GET", headers: dict | None = None, body=None, timeout: float = 30) -> Response:
    global _client
    if _client is None:
        _client = httpx.Client(follow_redirects=True, headers={"user-agent": "eops-server"})
    try:
        r = _client.request(method, url, headers=headers, content=body, timeout=timeout)
    except httpx.HTTPError as err:
        raise FetchError(str(err) or err.__class__.__name__) from err
    return Response(r.status_code, r.content, dict(r.headers))
