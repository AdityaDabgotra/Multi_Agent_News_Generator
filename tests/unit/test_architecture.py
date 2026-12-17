"""Enforces the layering rules from the blueprint (section 10.4) without extra tooling.

Rules checked now (more are added as packages appear):
 - schemas imports nothing else inside meridian.
 - core imports nothing else inside meridian.
 - verification and evidence are pure logic: they may import only schemas and core.
 - synthesis may additionally import evidence and verification (still no models/db/tools/agents).
 - models and prompting may import only schemas and core
   (models may use httpx only inside models/adapters).
 - agents may import models, prompting, evidence, verification, synthesis, schemas, core
   (never api, workers or db).
 - ingestion combines tools and evidence (fetch, extract, snapshot); nothing below imports it.
 - security is pure policy: it may import only core and schemas, and never a network library.
 - tools may import security, schemas and core; the ONLY places that may import an HTTP library or
   open sockets are models/adapters (LLM providers), tools/fetch_gateway (the open web) and
   tools/search/adapters (operator-configured search endpoints; never result URLs).
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "meridian"

ALLOWED: dict[str, set[str]] = {
    "schemas": {"schemas"},
    "core": {"core"},
    "db": {"db", "schemas", "core"},
    "verification": {"verification", "schemas", "core"},
    "evidence": {"evidence", "schemas", "core"},
    "synthesis": {"synthesis", "evidence", "verification", "schemas", "core"},
    "models": {"models", "schemas", "core"},
    "prompting": {"prompting", "schemas", "core"},
    "security": {"security", "schemas", "core"},
    "tools": {"tools", "security", "schemas", "core"},
    "ingestion": {"ingestion", "tools", "evidence", "security", "schemas", "core"},
    "agents": {
        "agents",
        "models",
        "prompting",
        "evidence",
        "verification",
        "synthesis",
        "schemas",
        "core",
    },  # fmt: skip
    "orchestration": {
        "orchestration",
        "agents",
        "db",
        "ingestion",
        "tools",
        "security",
        "models",
        "prompting",
        "evidence",
        "verification",
        "synthesis",
        "schemas",
        "core",
    },  # fmt: skip
}


def _imported_meridian_packages(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("meridian."):
            found.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("meridian."):
                    found.add(alias.name.split(".")[1])
    return found


@pytest.mark.parametrize("package", sorted(ALLOWED))
def test_package_respects_layering(package: str) -> None:
    violations: list[str] = []
    for py_file in (SRC / package).rglob("*.py"):
        imported = _imported_meridian_packages(py_file)
        bad = imported - ALLOWED[package]
        if bad:
            violations.append(f"{py_file.relative_to(SRC)} imports {sorted(bad)}")
    assert not violations, "\n".join(violations)


def test_verification_never_imports_llm_layer() -> None:
    for py_file in (SRC / "verification").rglob("*.py"):
        assert "meridian.models" not in py_file.read_text(encoding="utf-8")


def test_http_client_library_is_confined_to_the_adapters_package() -> None:
    """httpx may only be imported by network adapters; no other HTTP library anywhere in models."""
    for py_file in (SRC / "models").rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for name in ("requests", "aiohttp", "urllib3"):
            assert f"import {name}" not in text and f"from {name}" not in text, py_file
        if "adapters" not in py_file.parts:
            assert "import httpx" not in text and "from httpx" not in text, py_file


def test_nothing_outside_cli_imports_the_cli_package() -> None:
    for py_file in SRC.rglob("*.py"):
        if "cli" in py_file.relative_to(SRC).parts:
            continue
        assert "meridian.cli" not in py_file.read_text(encoding="utf-8"), py_file


QUARANTINED_AGENT_DIRS = (
    "a03_claim_extractor",
    "a04_reader",
    "a05_evidence_analyst",
    "a06_provenance",
    "a17_summarizer",
    "a19_claim_grouper",
)


@pytest.mark.parametrize("name", QUARANTINED_AGENT_DIRS)
def test_quarantined_agent_is_not_given_tools(name: str) -> None:
    """Quarantined agents read untrusted text: nothing that could give them tool access."""
    agent_dir = SRC / "agents" / name
    assert agent_dir.is_dir()
    for py_file in agent_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "meridian.tools" not in text and "meridian.ingestion" not in text, py_file
        assert _imports_network(py_file) == [], py_file


def test_every_agent_that_reads_page_text_is_declared_quarantined() -> None:
    from meridian.agents.a03_claim_extractor import ClaimExtractorAgent
    from meridian.agents.a04_reader import PassageReaderAgent
    from meridian.agents.a05_evidence_analyst import EvidenceAnalystAgent
    from meridian.agents.a06_provenance import ProvenanceAnalystAgent
    from meridian.agents.a17_summarizer import NewsSummarizerAgent

    for agent in (
        ClaimExtractorAgent,
        PassageReaderAgent,
        EvidenceAnalystAgent,
        ProvenanceAnalystAgent,
        NewsSummarizerAgent,
    ):
        assert agent.quarantined is True


NETWORK_MODULES = (
    "httpx",
    "requests",
    "aiohttp",
    "urllib3",
    "socket",
    "urllib.request",
    "http.client",
)


def _imports_module(py_file: Path, module: str) -> list[str]:
    """Names of imports of ``module`` (or its submodules), found by parsing, not text search."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        found += [n for n in names if n == module or n.startswith(module + ".")]
    return found


def _imports_network(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        for name in names:
            if any(name == m or name.startswith(m + ".") for m in NETWORK_MODULES):
                found.append(name)
    return found


def test_only_the_adapters_and_the_fetch_gateway_may_use_the_network() -> None:
    """NFR-SEC-01: every outbound request to the open web goes through the fetch gateway."""
    allowed_dirs = (
        SRC / "models" / "adapters",
        SRC / "tools" / "fetch_gateway",
        SRC / "tools" / "search" / "adapters",
    )
    offenders: list[str] = []
    for py_file in SRC.rglob("*.py"):
        if any(directory in py_file.parents for directory in allowed_dirs):
            continue
        found = _imports_network(py_file)
        if found:
            offenders.append(f"{py_file.relative_to(SRC)} imports {found}")
    assert not offenders, "\n".join(offenders)


def test_the_ssrf_policy_module_is_pure() -> None:
    for py_file in (SRC / "security").rglob("*.py"):
        assert _imports_network(py_file) == [], py_file
        text = py_file.read_text(encoding="utf-8")
        assert "asyncio" not in text.replace("asyncio-free", ""), py_file


def test_agents_never_import_the_fetch_gateway_directly() -> None:
    """Agents get web content only through tools handed to them, never by importing the gateway."""
    for py_file in (SRC / "agents").rglob("*.py"):
        assert "meridian.tools" not in py_file.read_text(encoding="utf-8"), py_file


def test_the_gateway_pipeline_always_validates_before_sending() -> None:
    """Structural guard: the only caller of the low-level send is the chain that validates first."""
    text = (SRC / "tools" / "fetch_gateway" / "gateway.py").read_text(encoding="utf-8")
    assert text.count("self._send(") == 1
    chain = text[text.index("async def _chain(") : text.index("async def _send(")]
    assert (
        chain.index("self._check(") < chain.index("self._addresses(") < chain.index("self._send(")
    )
    assert "follow_redirects=False" in text and "trust_env=False" in text


@pytest.mark.parametrize("adapter", ["searxng.py", "tavily.py"])
def test_search_adapters_never_fetch_result_urls_and_never_follow_redirects(adapter: str) -> None:
    """Result URLs are untrusted: only the Fetch Gateway may request them."""
    text = (SRC / "tools" / "search" / "adapters" / adapter).read_text(encoding="utf-8")
    assert "follow_redirects=False" in text and "trust_env=False" in text
    assert text.count("self._client.stream(") == 1  # a single request site: {base_url}/search
    for other in (SRC / "tools" / "search").glob("*.py"):
        assert "httpx" not in other.read_text(encoding="utf-8"), other


def test_the_search_api_key_is_only_ever_read_in_build_provider() -> None:
    """The key comes from the environment in one place and is used in one header."""
    adapter = (SRC / "tools" / "search" / "adapters" / "tavily.py").read_text(encoding="utf-8")
    assert "os.environ" not in adapter and "getenv" not in adapter
    assert adapter.count("self._api_key") == 2  # stored once, used once: the Authorization header
    assert "logging" not in adapter and "print(" not in adapter


def test_only_the_extractor_imports_trafilatura_and_only_parsing_functions() -> None:
    """trafilatura ships its own HTTP downloader and crawlers; the Fetch Gateway must stay the
    only way to reach the web. The extractor may import exactly these parsing functions."""
    allowed_file = SRC / "tools" / "extract" / "extractor.py"
    allowed_imports = {
        ("trafilatura", "bare_extraction"),
        ("trafilatura.settings", "use_config"),
        ("trafilatura.utils", "decode_file"),
        ("trafilatura.utils", "load_html"),
    }
    for py_file in SRC.rglob("*.py"):
        if py_file != allowed_file:
            found = _imports_module(py_file, "trafilatura")
            assert not found, f"{py_file.relative_to(SRC)} must not import trafilatura: {found}"
    tree = ast.parse(allowed_file.read_text(encoding="utf-8"))
    imported: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not [a.name for a in node.names if a.name.startswith("trafilatura")], (
                "import trafilatura modules by name only, from the allowed list"
            )
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("trafilatura"):
            imported |= {(node.module or "", alias.name) for alias in node.names}
    assert imported == allowed_imports, (
        f"unexpected trafilatura imports: {imported ^ allowed_imports}"
    )
    source = allowed_file.read_text(encoding="utf-8")
    for name in (
        "fetch_url",
        "fetch_response",
        "fetch_file",
        "focused_crawler",
        "trafilatura.downloads",
    ):
        assert name not in source, f"extractor mentions the web-facing trafilatura API {name!r}"


def test_extraction_is_wired_to_hide_invisible_text_and_to_never_parse_in_the_event_loop() -> None:
    source = (SRC / "tools" / "extract" / "extractor.py").read_text(encoding="utf-8")
    assert "prune_xpath=list(HIDDEN_ELEMENTS)" in source
    assert "asyncio.to_thread" in source
    ingest = (SRC / "ingestion" / "snapshotting.py").read_text(encoding="utf-8")
    assert "asyncio.to_thread" in ingest


def test_nothing_below_ingestion_imports_it() -> None:
    for layer in ("schemas", "core", "evidence", "verification", "tools", "security", "agents"):
        for py_file in (SRC / layer).rglob("*.py"):
            assert "meridian.ingestion" not in py_file.read_text(encoding="utf-8"), py_file


def test_nothing_below_orchestration_imports_it() -> None:
    for layer in (
        "schemas",
        "core",
        "db",
        "evidence",
        "verification",
        "tools",
        "security",
        "models",
        "prompting",
        "synthesis",
        "ingestion",
        "agents",
    ):
        for py_file in (SRC / layer).rglob("*.py"):
            assert "meridian.orchestration" not in py_file.read_text(encoding="utf-8"), py_file
