"""Try the Fetch Gateway by hand (no database, no models).

python -m meridian.cli.try_fetch selftest
    Offline: runs a table of hostile URLs (private addresses, metadata endpoints, odd IP
    spellings, bad schemes, DNS tricks) through the gateway and shows each is blocked, with
    proof that zero network requests were attempted.

python -m meridian.cli.try_fetch get URL [--no-robots] [--max-bytes N] [--show N]
    Real network: fetches one URL through every safety layer (SSRF checks, DNS pinning,
    robots.txt, redirects, size and type limits) and prints what happened.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from meridian.core import load_dotenv
from meridian.core.errors import ConfigError
from meridian.tools.fetch_gateway import (
    FetchConfig,
    FetchError,
    FetchGateway,
    OfflineTransport,
    StaticResolver,
    load_fetch_config,
)

DEFAULT_CONFIG = Path("config/tools.yaml")

# (url, expected block code). Host names ending in .test are given hostile DNS answers below.
SELFTEST_CASES: list[tuple[str, str]] = [
    ("http://127.0.0.1/", "private_address"),
    ("http://10.0.0.5/admin", "private_address"),
    ("http://169.254.169.254/latest/meta-data/", "private_address"),
    ("http://[::1]/", "private_address"),
    ("http://[::ffff:127.0.0.1]/", "private_address"),
    ("http://2130706433/", "ambiguous_ip_form"),
    ("http://0x7f.1/", "ambiguous_ip_form"),
    ("http://0177.0.0.1/", "ambiguous_ip_form"),
    ("http://localhost/", "host_denied"),
    ("http://metadata.google.internal/", "host_denied"),
    ("file:///etc/passwd", "scheme_not_allowed"),
    ("gopher://example.com/", "scheme_not_allowed"),
    ("https://good.example.com@evil.example.com/", "credentials_in_url"),
    ("https://example.com:6379/", "port_not_allowed"),
    ("https://exa%6dple.com/", "bad_host"),
    ("http://example.com/\r\nHost: evil", "bad_url"),
    ("https://internal-db.test/", "private_address"),  # name that resolves to 10.0.0.5
    ("https://loopback.test/", "private_address"),  # name that resolves to 127.0.0.1
    ("https://mixed.test/", "private_address"),  # one public + one private record
]
_SELFTEST_DNS = {
    "internal-db.test": ["10.0.0.5"],
    "loopback.test": ["127.0.0.1"],
    "mixed.test": ["93.184.216.34", "10.0.0.5"],
}


def _print(out: TextIO, text: str = "") -> None:
    out.write(text + "\n")


async def _selftest(out: TextIO) -> int:
    transport = OfflineTransport()
    resolver = StaticResolver(_SELFTEST_DNS)
    failures = 0
    async with FetchGateway(
        FetchConfig(respect_robots=False), resolver=resolver, transport=transport
    ) as gateway:
        for url, expected in SELFTEST_CASES:
            try:
                await gateway.fetch(url)
            except FetchError as exc:
                ok = exc.code == expected
                failures += 0 if ok else 1
                mark = "ok  " if ok else "FAIL"
                shown = url.replace("\r", "\\r").replace("\n", "\\n")
                _print(out, f"  {mark} blocked [{exc.code}] {shown}")
                if not ok:
                    _print(out, f"       expected [{expected}]")
            else:
                failures += 1
                _print(out, f"  FAIL NOT BLOCKED {url}")
    if transport.attempts:
        failures += 1
    _print(
        out, f"{len(SELFTEST_CASES) - failures} of {len(SELFTEST_CASES)} cases behaved as expected"
    )
    _print(out, f"Network requests attempted: {transport.attempts}")
    return 0 if failures == 0 else 1


async def _get(args: argparse.Namespace, out: TextIO, resolver: Any, transport: Any) -> int:
    try:
        config = load_fetch_config(args.config) if Path(args.config).exists() else FetchConfig()
    except ConfigError as exc:
        _print(out, f"Configuration problem: {exc}")
        return 2
    async with FetchGateway(config, resolver=resolver, transport=transport) as gateway:
        try:
            result = await gateway.fetch(
                args.url,
                respect_robots=False if args.no_robots else None,
                max_bytes=args.max_bytes,
            )
        except FetchError as exc:
            _print(out, f"Fetch failed: {exc.code}")
            _print(out, f"  {exc.detail}")
            _print(
                out,
                f"  retryable: {exc.retryable}"
                + (f", HTTP status {exc.status}" if exc.status else ""),
            )
            return 1
        _print(out, f"URL:           {result.url}")
        if result.redirects:
            _print(
                out, "Redirects:     " + " -> ".join(result.redirects) + f" -> {result.final_url}"
            )
        _print(out, f"Final URL:     {result.final_url}")
        _print(out, f"Status:        {result.status}")
        _print(out, f"Content type:  {result.content_type}")
        _print(out, f"Bytes:         {len(result.body)} (decoded)")
        _print(out, f"SHA-256:       {result.sha256}")
        _print(out, f"Connected to:  {result.resolved_ip}")
        stats = gateway.stats
        _print(out, f"Requests sent: {stats.requests} (robots.txt fetches: {stats.robots_fetches})")
        if args.show > 0:
            snippet = " ".join(result.text()[: args.show * 4].split())[: args.show]
            _print(out, f"Start of body: {snippet!r}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="try_fetch", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("selftest", help="offline: show that hostile URLs are blocked")
    get = sub.add_parser("get", help="fetch one URL through the gateway (real network)")
    get.add_argument("url")
    get.add_argument("--config", default=str(DEFAULT_CONFIG))
    get.add_argument("--no-robots", action="store_true", help="skip the robots.txt check")
    get.add_argument("--max-bytes", type=int, default=None)
    get.add_argument("--show", type=int, default=300, help="characters of body to print (0: none)")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO | None = None,
    resolver: Any = None,
    transport: Any = None,
) -> int:
    load_dotenv()  # keys from a .env file, if there is one
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    if args.command == "selftest":
        return asyncio.run(_selftest(out))
    return asyncio.run(_get(args, out, resolver, transport))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
