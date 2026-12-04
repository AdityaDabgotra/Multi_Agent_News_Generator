"""DNS resolution behind a small interface so tests (and DNS-rebinding tests) need no network."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Callable, Mapping
from typing import Protocol

from meridian.tools.fetch_gateway.errors import DNS_FAILED, FetchTransportError


class Resolver(Protocol):
    async def resolve(self, host: str, port: int) -> list[str]:
        """IP strings for ``host`` (IPv4 first); raises ``FetchTransportError`` on failure."""
        ...


class SystemResolver:
    """Uses the operating system resolver (``getaddrinfo``) without blocking the event loop."""

    async def resolve(self, host: str, port: int) -> list[str]:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise FetchTransportError(
                DNS_FAILED, f"cannot resolve {host}: {exc.strerror or exc}"
            ) from exc
        v4: list[str] = []
        v6: list[str] = []
        for family, _type, _proto, _canon, sockaddr in infos:
            address = str(sockaddr[0])
            bucket = v4 if family == socket.AF_INET else v6
            if address not in bucket:
                bucket.append(address)
        return v4 + v6


class StaticResolver:
    """Test resolver: fixed answers, optionally a different answer on each call (rebinding)."""

    def __init__(self, answers: Mapping[str, list[str]] | Callable[[str, int], list[str]]) -> None:
        self._answers = answers
        self.calls: list[str] = []

    async def resolve(self, host: str, port: int) -> list[str]:
        self.calls.append(host)
        if callable(self._answers):
            return list(self._answers(host, len(self.calls)))
        if host not in self._answers:
            raise FetchTransportError(DNS_FAILED, f"cannot resolve {host}: no such host")
        return list(self._answers[host])
