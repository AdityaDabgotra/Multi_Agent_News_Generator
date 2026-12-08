"""Page text extraction (blueprint S03) with trafilatura.

Only ``trafilatura.bare_extraction`` is used: the library's own downloader is never called, so
the Fetch Gateway stays the only path to the web (an architecture test enforces this).

What extraction does and does not give you:
* main article text without navigation, comments, sidebars, footers, scripts and styles
  (verified on a synthetic page; quality on real pages is NOT yet measured: the gold set for
  FR-ING-03 is still to be built);
* text hidden with an inline ``display:none`` is dropped, but content hidden by CSS classes or
  external stylesheets cannot be detected: page text is ALWAYS untrusted data (quarantine applies);
* tables are emitted as pipe-separated rows, so snapshot text is the extractor's rendering, not a
  byte-for-byte copy of the page: quotes are verified against the stored snapshot text;
* parsing is CPU-bound and synchronous: ``aextract_page`` runs it in a worker thread.
"""

from __future__ import annotations

import asyncio
import re
import warnings
from datetime import UTC, date, datetime

from meridian.core.textutil import clean_text, normalize_document_text
from meridian.schemas import ExtractionMethod
from meridian.tools.extract.config import ExtractConfig
from meridian.tools.extract.errors import (
    EMPTY_EXTRACTION,
    PARSE_FAILED,
    UNSUPPORTED_CONTENT_TYPE,
    ExtractionError,
)
from meridian.tools.extract.types import ExtractedPage

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # urllib3 prints a SOCKS DependencyWarning on import
    from trafilatura import bare_extraction
    from trafilatura.settings import use_config
    from trafilatura.utils import decode_file, load_html

# Elements a human reader never sees. Text in them is a classic channel for injected instructions
# or fake evidence ("visible only to scrapers"), and a verbatim-quote check would accept it, so it
# is removed BEFORE extraction. CSS classes and external stylesheets cannot be evaluated here.
_STYLE = 'translate(@style, " ", "")'
# Only a font size that really is zero hides text. ``contains(style, "font-size:0")`` would also
# match ``font-size:0.9em`` and ``font-size:0.5rem`` and delete a legitimate (small) heading.
_ZERO_SIZES = tuple(
    f"font-size:0{unit}{important};"
    for unit in ("", "px", "pt", "em", "rem", "%")
    for important in ("", "!important")
)
_FONT_SIZE_ZERO = (
    "//*[" + " or ".join(f'contains(concat({_STYLE}, ";"), "{size}")' for size in _ZERO_SIZES) + "]"
)

HIDDEN_ELEMENTS: tuple[str, ...] = (
    "//*[@hidden]",
    '//*[@aria-hidden="true"]',
    '//*[contains(translate(@style, " ", ""), "display:none")]',
    '//*[contains(translate(@style, " ", ""), "visibility:hidden")]',
    _FONT_SIZE_ZERO,
    "//template",
)

MAX_HEADLINE_CHARS = 300
_HOME = ("/", "./", "#", "")
HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
TEXT_TYPES = frozenset({"text/plain"})
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")
_WORD = re.compile(r"\S+")


def _media_type(content_type: str) -> str:
    return content_type.split(";", 1)[0].strip().lower()


def _parse_date(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _language(value: object) -> str | None:
    if isinstance(value, str):
        candidate = value.strip().lower().replace("_", "-")
        if _LANGUAGE.match(candidate):
            return candidate
    return None


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _squash(text: str) -> str:
    return " ".join(text.casefold().split())


def _short(text: str, limit: int = 70) -> str:
    return repr(text if len(text) <= limit else text[: limit - 1] + "\u2026")


def _visible_headline_candidates(
    body: bytes, notes: list[str] | None = None
) -> list[tuple[str, bool]]:
    """(text, inside_main_content) for every visible <h1>, in document order."""
    notes = notes if notes is not None else []
    try:
        tree = load_html(body)
    except Exception:  # unparseable input simply has no headline
        notes.append("headline: the HTML could not be parsed a second time")
        return []
    if tree is None:
        notes.append("headline: the HTML could not be parsed a second time")
        return []
    total_headings = len(tree.xpath("//h1"))
    for rule in HIDDEN_ELEMENTS:
        hidden_headings = len(tree.xpath(f"({rule})/descendant-or-self::h1"))
        if hidden_headings:
            notes.append(
                f"headline: {hidden_headings} <h1> removed as hidden by {_short(rule, 90)}"
            )
        for element in tree.xpath(rule):
            parent = element.getparent()
            if parent is not None:
                parent.remove(element)
    # Keep the matched elements alive: lxml hands out short-lived proxy objects, so comparing
    # id() values of discarded proxies is unreliable; identity of live elements is not.
    main_headings = tree.xpath("//article//h1 | //main//h1 | //*[@role='main']//h1")
    found: list[tuple[str, bool]] = []
    all_headings = tree.xpath("//h1")
    notes.append(
        f"headline: {len(all_headings)} visible <h1> element(s) after removing hidden ones "
        f"({total_headings} in the page)"
    )
    for heading in all_headings:
        links = heading.xpath("./a")
        parent = heading.getparent()
        inside_home_link = parent is not None and parent.tag == "a" and parent.get("href") in _HOME
        wraps_home_link = (
            len(links) == 1 and links[0].get("href") in _HOME and not (heading.text or "").strip()
        )
        text = clean_text(" ".join(heading.itertext()), 10_000)
        if inside_home_link or wraps_home_link:
            notes.append(f"headline: skipped {_short(text)}: a site logo linking to the home page")
            continue  # a site logo linking to the home page, not a headline
        if not text:
            notes.append("headline: skipped an empty <h1>")
        elif len(text) > MAX_HEADLINE_CHARS:  # longer is not a headline; never truncate
            notes.append(
                f"headline: skipped a {len(text)}-character <h1> (too long to be a headline)"
            )
        else:
            found.append((text, any(heading is h for h in main_headings)))
    return found


def _pick_headline(
    candidates: list[tuple[str, bool]],
    title: str | None,
    site_name: str | None,
    notes: list[str] | None = None,
) -> str | None:
    """The visible headline among the <h1> candidates, or None.

    Rules (recall over precision: a missing headline loses a source of claims, a stray heading
    costs one harmless, flagged line): the site name and single words outside the story are not
    headlines; a heading inside the story is always acceptable; a lone remaining heading is
    accepted whatever the page title says (HTML titles are often SEO variants of the headline);
    when several headings outside the story compete, one must resemble the title (Jaccard 0.3 or
    more on word sets) and the most similar wins.
    """
    notes = notes if notes is not None else []
    title_tokens = _tokens(title) if title else set()
    valid: list[tuple[str, bool, float]] = []
    for text, in_main in candidates:
        where = "inside the story" if in_main else "outside the story"
        if site_name and _squash(text) == _squash(site_name):
            notes.append(f"headline: skipped {_short(text)}: equals the site name")
            continue
        tokens = _tokens(text)
        similarity = (
            len(tokens & title_tokens) / len(tokens | title_tokens)
            if tokens and title_tokens
            else 0.0
        )
        if not in_main and len(tokens) < 2 and similarity < 0.5:
            notes.append(f"headline: skipped {_short(text)} ({where}): a single word")
            continue
        valid.append((text, in_main, similarity))
    best: tuple[float, str] | None = None
    for text, in_main, similarity in valid:
        where = "inside the story" if in_main else "outside the story"
        resembles = not title_tokens or similarity >= 0.3
        if not (in_main or resembles or len(valid) == 1):
            notes.append(
                f"headline: skipped {_short(text)} ({where}): competes with other headings and "
                f"does not resemble the page title (similarity {similarity:.2f})"
            )
            continue
        notes.append(
            f"headline: candidate {_short(text)} ({where}, title similarity {similarity:.2f})"
        )
        score = similarity + (0.25 if in_main else 0.0)
        if best is None or score > best[0]:
            best = (score, text)
    if best is None:
        notes.append("headline: no usable headline found")
    return best[1] if best else None


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    boundary = cut.rfind("\n")
    if boundary > limit * 0.8:  # prefer ending on a paragraph or line boundary
        cut = cut[:boundary]
    return normalize_document_text(cut), True


def _finish(
    raw_text: str,
    *,
    method: ExtractionMethod,
    config: ExtractConfig,
    title: object = None,
    author: object = None,
    published: object = None,
    language: object = None,
    site_name: object = None,
    description: object = None,
    headline: str | None = None,
    diagnostics: list[str] | None = None,
) -> ExtractedPage:
    notes = diagnostics if diagnostics is not None else []
    headline_added = False
    if headline:
        if _squash(headline) not in _squash(raw_text)[: len(_squash(headline)) + 200]:
            raw_text = f"{headline}\n\n{raw_text}"
            headline_added = True
            notes.append(
                f"headline: {_short(headline)} had been dropped by the extractor; restored"
            )
        else:
            notes.append(
                f"headline: {_short(headline)} is already at the top of the extracted text"
            )
    text = normalize_document_text(raw_text)
    if not text:
        raise ExtractionError(EMPTY_EXTRACTION, "the page contains no extractable text")
    text, truncated = _truncate(text, config.max_chars)
    words = len(_WORD.findall(text))
    warnings_: list[str] = []
    if truncated:
        warnings_.append(f"text was cut to {config.max_chars} characters")
    if words < 50:
        warnings_.append(
            f"very little text extracted ({words} words); "
            "the page may be a stub, a paywall or script-rendered"
        )
    return ExtractedPage(
        text=text,
        title=clean_text(title, 300) or None,
        author=clean_text(author, 200) or None,
        published_at=_parse_date(published),
        language=_language(language),
        site_name=clean_text(site_name, 100) or None,
        description=clean_text(description, 500) or None,
        headline=headline,
        headline_added=headline_added,
        diagnostics=tuple(notes),
        method=method,
        quality=round(min(1.0, words / config.good_words), 3),
        words=words,
        truncated=truncated,
        warnings=tuple(warnings_),
    )


def extract_page(
    body: bytes, *, content_type: str, url: str, config: ExtractConfig | None = None
) -> ExtractedPage:
    """Turn a fetched body into clean text and metadata. Raises ``ExtractionError``."""
    config = config or ExtractConfig()
    media = _media_type(content_type)
    if media in TEXT_TYPES:
        try:
            decoded = decode_file(body)
        except Exception as exc:
            raise ExtractionError(
                PARSE_FAILED, f"cannot decode text ({type(exc).__name__})"
            ) from exc
        return _finish(decoded, method="plain_text", config=config)
    if media not in HTML_TYPES:
        raise ExtractionError(
            UNSUPPORTED_CONTENT_TYPE,
            f"cannot extract text from {media or '(missing content type)'}; "
            "supported: text/html, application/xhtml+xml, text/plain",
        )
    settings = use_config()  # a fresh object per call: nothing is shared between threads
    settings["DEFAULT"]["MAX_TREE_SIZE"] = str(config.max_tree_size)
    try:
        document = bare_extraction(
            body,
            url=url,
            with_metadata=True,
            include_comments=False,
            include_tables=config.include_tables,
            favor_precision=config.favor_precision,
            prune_xpath=list(HIDDEN_ELEMENTS),
            config=settings,
        )
    except Exception as exc:  # parser internals must not leak (and must not crash callers)
        raise ExtractionError(
            PARSE_FAILED, f"the HTML could not be parsed ({type(exc).__name__})"
        ) from exc
    text = getattr(document, "text", None)
    if document is None or not isinstance(text, str) or not text.strip():
        raise ExtractionError(EMPTY_EXTRACTION, "no main text could be extracted from the page")
    title = getattr(document, "title", None)
    site_name = getattr(document, "sitename", None)
    headline = None
    notes = [
        f"trafilatura reported title {_short(str(title))} and site name {_short(str(site_name))}"
    ]
    if config.include_headline:
        headline = _pick_headline(
            _visible_headline_candidates(body, notes),
            title if isinstance(title, str) else None,
            site_name if isinstance(site_name, str) else None,
            notes,
        )
    else:
        notes.append("headline: restoration is switched off (include_headline: false)")
    return _finish(
        text,
        method="trafilatura",
        config=config,
        headline=headline,
        diagnostics=notes,
        title=getattr(document, "title", None),
        author=getattr(document, "author", None),
        published=getattr(document, "date", None),
        language=getattr(document, "language", None),
        site_name=getattr(document, "sitename", None),
        description=getattr(document, "description", None),
    )


async def aextract_page(
    body: bytes, *, content_type: str, url: str, config: ExtractConfig | None = None
) -> ExtractedPage:
    """``extract_page`` in a worker thread, so a slow page never blocks the event loop."""
    return await asyncio.to_thread(
        extract_page, body, content_type=content_type, url=url, config=config
    )
