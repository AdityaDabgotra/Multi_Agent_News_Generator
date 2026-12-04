"""A transport that refuses to touch the network (proof that nothing was sent)."""

from __future__ import annotations

import httpx


class OfflineTransport(httpx.AsyncBaseTransport):
    """Counts attempted requests and fails them; used by the offline self-test."""

    def __init__(self) -> None:
        self.attempts = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.attempts += 1
        raise httpx.ConnectError("offline transport: no network access in this mode")
