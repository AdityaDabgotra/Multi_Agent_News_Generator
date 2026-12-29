# Meridian

Autonomous news intelligence and verification platform. See `MASTER_SYSTEM_BLUEPRINT.md` (kept
separately in `docs/blueprint/`) for the full design.

## Status

Steps 1 to 14.1 (article analysis, evaluation harness, HTML reports, replay cache, local web UI) of the build: pure logic, model router, prompt registry, claim extraction, real model adapters, fetch gateway, search (SearXNG, Tavily, recorded fixtures), page snapshots, quarantined evidence reader and analyst, refutation search, origin/attribution/temporal analysis, and verification reports. No database yet. Tests never need the internet or a running model.

| Package | Purpose |
|---|---|
| `meridian.core` | UUIDv7 ids, clock abstraction, error types, **Budget Governor** (limits, profiles, kill switch) |
| `meridian.schemas` | Pydantic contracts: claims, evidence, verification, agents, events, articles |
| `meridian.verification` | Policy loader, evidence-strength maths, **verdict decision table (R1-R8)**, compound-claim aggregation |
| `meridian.evidence` | Verbatim quote verification; **number grounding** (a claim's figures must appear in its quote); **date consistency** (real dates, matching weekdays); **lineage / independence analysis** (origin groups, circular sourcing) |
| `meridian.ingestion` | **Snapshots**: fetch a page through the gateway, extract its main text (hidden text removed), normalise, hash (SHA-256) and store it content-addressed; every read re-checks the hash, so quotes are verified against exactly the stored text |
| `meridian.security` | **SSRF guard**: pure URL and IP policy (private/metadata addresses, odd IP spellings, IPv6 tricks, bad schemes, credentials, ports) |
| `meridian.tools` | **Fetch Gateway**: the only code that fetches web pages (DNS pinning, per-hop redirect checks, size/type limits, robots.txt, per-host pacing); **Search**: provider interface, SearXNG adapter, result cleaning (untrusted text, unsafe URLs, tracking parameters, duplicates), benchmark leakage filters, record/replay fixtures |
| `meridian.models` | Model router (fallback chains, retries, circuit breakers, structured-output repair loop), **Ollama and OpenAI-compatible adapters**, YAML model config, fake and record/replay adapters |
| `meridian.prompting` | Versioned prompt templates; untrusted-text wrapping (prompt-injection defence in depth) |
| `meridian.agents` | Agent runtime contract; A03 Claim Extractor; **A04 passage reader** and **A05 Evidence Analyst** (quarantined; quotes verified in code; guards weaken hedged, wrong-number and fake-primary evidence) |
| `meridian.cli` | `try_extractor ping|extract`: manual live check against your own model; `try_fetch selftest|get`: manual check of the fetch gateway; `try_search`: manual check of web search; `try_snapshot`: manual check of page extraction and snapshots; `try_evidence`: manual check of the evidence reader and analyst on a real page; `try_research`: claim to evidence table end to end (search, fetch, read, judge); `eval_stance`: compare stance prompt versions on a labelled set (`evaluation/stance_gold/`) |
| `meridian.synthesis` | Evidence records in, verdict out (quote filter, lineage, strength, decision table) |

## Setup

Requires Python 3.11 or newer.

```bash
# from the project root (the folder containing pyproject.toml)
python -m venv .venv

# activate the environment
#   Windows (PowerShell):  .venv\Scripts\Activate.ps1
#   Windows (cmd):         .venv\Scripts\activate.bat
#   macOS / Linux:         source .venv/bin/activate

python -m pip install --upgrade pip
pip install -e ".[dev]"      # re-run this after pulling a new step (new dependencies appear)
```

## Run the checks

```bash
pytest                 # all tests (expected: 1866 passed)
pytest --cov=meridian --cov-report=term-missing
ruff check .           # lint
ruff format --check .  # formatting
mypy                   # strict type check of src/
```

## Design rules enforced by tests

- The verdict label is chosen by `meridian.verification.decide` (pure code). No LLM picks labels.
- Evidence strength counts **origin groups**, never URLs (ten copies of one story = one group).
- Evidence is only valid when its excerpt matches the stored snapshot text verbatim.
- `schemas`, `core`, `verification`, `evidence`, `synthesis`, `security`, `tools` obey the layering rules (`tests/unit/test_architecture.py`).
- Only `models/adapters` and `tools/fetch_gateway` may import an HTTP library or sockets; every request to the open web goes through the Fetch Gateway, which refuses private addresses, re-checks every redirect, connects to the validated IP (no DNS rebinding), and obeys robots.txt.
- Documents that merely repeat one report count as one origin; circular sourcing never gives strong support.
- Model output is never trusted: it is parsed, validated, repaired a bounded number of times, and then post-checked (e.g. an extracted claim must quote the article verbatim).
- Untrusted text can only enter the user part of a prompt, wrapped in delimiters; the system part cannot see it.
- Budgets are reserved before spending and enforced hierarchically; a kill switch stops everything.

## Try it with a real local model (optional, manual)

1. Install Ollama from https://ollama.com and start it (the app, or `ollama serve`).
2. Download a model and put its exact name in `config/models.yaml`
   (check with `ollama list`; the default entry is only an example).
3. `python -m meridian.cli.try_extractor diagnose` (checks the server, that the model is downloaded, and which settings work; it prints a recommended config).
   Then `python -m meridian.cli.try_extractor ping` (first call loads the model and is slow).
4. `python -m meridian.cli.try_extractor extract --verbose` (runs the Claim Extractor on a synthetic sample and also lists any claims it dropped or re-anchored, and why). Compare prompt versions with `--prompt-version 1`.
5. Record what you measure in `docs/research/model_bench.md`.

## Check the claims of an article (manual)

```bash
python -m meridian.cli.analyze_article --url https://example.org/story --list-only
python -m meridian.cli.analyze_article --article story.txt --max-claims 2 --provider tavily --tavily-topic news
```

Add `--report data/report.html` for a readable page of the results. Needs Ollama (or a hosted `--config`), and `TAVILY_API_KEY` unless `--list-only`. One verdict per claim, none for the whole article. `--challenge auto|always|off` controls the search for counter-evidence (default: only when a claim would be upheld). Labels are uncalibrated drafts.

## Keys in a `.env` file

Copy `.env.example` to `.env` in the project root and fill in `OPENAI_API_KEY`, `TAVILY_API_KEY`
(and `MERIDIAN_API_KEY` for the web app). Every `python -m meridian.cli...` command reads it
automatically, so you no longer set `$env:...` in each terminal. A variable set in the terminal
still wins over the file. `.env` is git-ignored.

## Web app (Next.js, Google sign-in)

A polished signed-in interface lives in `web/`. See `web/README.md` for the Google OAuth setup and
the two commands that run it (`python -m meridian.cli.api` and `npm run dev`).

## Topic-to-News Workflow & Web Studio

Scan the web for existing news on a topic (with full article text, author, and publish date), generate article summaries (`A17`), select sources to draft and polish an evidence-cited news article (`A03` + lineage + `A12`–`A15`), and pitch it to target publishers or news portals (`A18`):

```powershell
# CLI (discover -> summarize -> select -> polish -> pitch)
python -m meridian.cli.topic_news --topic "central bank rate decision" --provider tavily --tavily-topic news --summarize --select 1,2 --pitch meridian_wire,tech_pulse

# Local Web Studio (/ for article verification, /studio for Topic News Studio)
python -m meridian.cli.web --config config/models.openai.yaml --provider tavily --tavily-topic news --cache data/webcache
```

In the studio, a claim is corroborated only by OTHER selected articles that are not copies of its source; with one article every claim is `unverified`. Without an evidence model (`--deterministic`) articles are not compared.

Open http://127.0.0.1:8000 for article fact-checking, or http://127.0.0.1:8000/studio for the interactive Topic News Studio. One user, this computer only.

## OpenAI model setup

Set `OPENAI_API_KEY` in the root `.env` and use `MERIDIAN_MODEL_CONFIG=config/models.openai.yaml`
for the Python web servers. A command-line `--config` takes precedence. Other CLI commands
accept the same profile via `--config config/models.openai.yaml`.

The profile uses [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
for articles and pitches and [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)
for extraction, summaries and checks. Both have reasoning effort set to `none`.
The independent model-family audit is skipped when the only available reviewer belongs
to the writer's family. Source checks and deterministic checks still run.

To test the two models with small placeholder requests, run the following command.
It uses your API quota and reports per-role elapsed time. Omitting the role flags tests all roles.

```powershell
python -m meridian.cli.check_models --config config/models.openai.yaml --role quick_draft --role quick_check
```

Quick draft allows 60 seconds for writing, 30 for optional expansion and 30 for checking.
These limits include retries. A writer timeout fails the draft. An expansion timeout keeps
the first draft, and a checker timeout leaves a warning. Open **Generation details** to see
individual timings. Deep verify performs additional claim and evidence checks.

## Other model profiles

```powershell
$env:GEMINI_API_KEY = "your key from aistudio.google.com"
python -m meridian.cli.check_models --config config/models.gemini.yaml
```

Use `--config config/models.gemini.yaml` for Gemini or `--config config/models.yaml` for local Ollama.

## Score the verdicts (manual)

```bash
python -m meridian.cli.eval_verdicts --provider tavily    # resumes if stopped
python -m meridian.cli.eval_verdicts --report-only        # no searches, no model
```

Add `--cache data/webcache` to save searches and pages, so a later run uses the same web data and costs no search credits. Gold claims are in `eval/gold/`: v1 was used while fixing errors, v2 (`--gold`) is for testing on unseen claims. Use `--fresh` after changing code or prompts.

## Try page snapshots (optional, manual)

```bash
pip install -e ".[dev]"                                  # Step 5.3 added the trafilatura dependency
python -m meridian.cli.try_snapshot selftest              # offline demonstration
python -m meridian.cli.try_snapshot get https://example.com/ --quote "Example Domain"
```

Snapshots are stored under `data/snapshots/` (git-ignored; set in `config/tools.yaml`).

## Try the fetch gateway (optional, manual)

```bash
python -m meridian.cli.try_fetch selftest                    # offline: hostile URLs must all be blocked
python -m meridian.cli.try_fetch get https://example.com/    # real network, through every safety layer
```

Web search needs your own SearXNG instance with JSON output enabled (`search.formats: [html, json]` in its `settings.yml`):

```bash
python -m meridian.cli.try_search "some query" --base-url http://localhost:8080
```

Settings live in `config/tools.yaml` (replace the contact URL in `user_agent` before crawling real sites).
