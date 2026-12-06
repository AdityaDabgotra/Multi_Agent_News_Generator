"""From a fetched page to a pinned snapshot: extract text, normalise, hash, store.

This is the seam between the Fetch Gateway (bytes from the web) and evidence (quotes verified
against stored, hashed text). Everything in a page is untrusted data; nothing here interprets it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from meridian.evidence import SnapshotNotFound, SnapshotStore, build_snapshot
from meridian.schemas import Snapshot
from meridian.tools.extract import ExtractConfig, ExtractedPage, extract_page
from meridian.tools.fetch_gateway import FetchGateway, FetchResult


@dataclass(frozen=True)
class PageSnapshot:
    snapshot: Snapshot
    page: ExtractedPage
    reused: bool  # True when an identical snapshot (same url and text) already existed


def snapshot_fetch_result(
    result: FetchResult,
    store: SnapshotStore,
    *,
    extract_config: ExtractConfig | None = None,
    store_raw: bool = False,
    query: str | None = None,
) -> PageSnapshot:
    """Extract, normalise, hash and store one fetched page. Raises ``ExtractionError``."""
    page = extract_page(
        result.body, content_type=result.content_type, url=result.final_url, config=extract_config
    )
    snapshot, text = build_snapshot(
        url=result.url,
        final_url=result.final_url,
        retrieved_at=result.retrieved_at,
        http_status=result.status,
        content_type=result.content_type or None,
        text=page.text,
        raw=result.body if store_raw else None,
        title=page.title,
        author=page.author,
        published_at=page.published_at,
        language=page.language,
        extraction_method=page.method,
        extraction_quality=page.quality,
        tool=f"fetch_gateway+{page.method}",
        query=query,
    )
    try:
        return PageSnapshot(store.get(snapshot.snapshot_id), page, reused=True)
    except SnapshotNotFound:
        pass
    stored = store.put(snapshot, text, result.body if store_raw else None)
    return PageSnapshot(stored, page, reused=False)


async def asnapshot_fetch_result(
    result: FetchResult,
    store: SnapshotStore,
    *,
    extract_config: ExtractConfig | None = None,
    store_raw: bool = False,
    query: str | None = None,
) -> PageSnapshot:
    """``snapshot_fetch_result`` in a worker thread (parsing and hashing are CPU/disk work)."""
    return await asyncio.to_thread(
        snapshot_fetch_result,
        result,
        store,
        extract_config=extract_config,
        store_raw=store_raw,
        query=query,
    )


async def fetch_and_snapshot(
    gateway: FetchGateway,
    url: str,
    store: SnapshotStore,
    *,
    extract_config: ExtractConfig | None = None,
    store_raw: bool = False,
    query: str | None = None,
) -> PageSnapshot:
    """Fetch ``url`` through the gateway, then snapshot it (the supported way to snapshot a URL).

    Raises ``FetchError`` subclasses from the gateway and ``ExtractionError`` for pages with no
    extractable text (for example PDFs, which are not supported yet).
    """
    result = await gateway.fetch(url)
    return await asnapshot_fetch_result(
        result, store, extract_config=extract_config, store_raw=store_raw, query=query
    )
