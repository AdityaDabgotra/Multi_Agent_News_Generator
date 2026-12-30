<h1 align="center">
  <img src="docs/meridian-header.svg" width="100%" alt="Meridian — Multi-agent news generation and fact-checking">
</h1>

<p align="center">
  <strong>Trace a sentence back to its sources. See where the reporting disagrees.</strong>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#news-studio">News Studio</a> ·
  <a href="#fact-checking">Fact-checking</a> ·
  <a href="#how-it-works">Architecture</a> ·
  <a href="#signed-in-web-app">Web app</a> ·
  <a href="#development">Development</a>
</p>

---

**Meridian** is a multi-agent newsroom built with Python and Next.js. Give it a topic to draft a story from selected reporting, or give it an article to investigate its claims one at a time. You can inspect the passages behind a verdict, review a draft's citations and prepare a pitch for an editor.

| Start with | Choose | What you get |
| --- | --- | --- |
| A topic and a deadline | **Quick draft** | A first draft, source links and warnings about possible errors. No independent verification. |
| Several reports on one event | **Deep verify** | A cited draft, a record of each claim and its evidence, and editorial checks. |
| An article, URL or pasted text | **Fact-check** | A claim-by-claim investigation with web research, counterevidence and an HTML report. |

> [!IMPORTANT]
> A verdict applies to one claim. Meridian gives no overall truth score for an article. The evidence thresholds are experimental, and a human editor should check the sources before publication. Pitch packets stay local until you send them.

## Quick start

You need **Python 3.11+** and Git. The first demo runs offline after installation. The Python interface works without Node.js, accounts or a database server.

### 1. Install Meridian

```sh
git clone https://github.com/AdityaDabgotra/Multi_Agent_News_Generator.git
cd Multi_Agent_News_Generator
python -m venv venv
```

Activate the environment with the command for your shell.

| Shell | Command |
| --- | --- |
| Windows PowerShell | `.\venv\Scripts\Activate.ps1` |
| Windows Command Prompt | `venv\Scripts\activate.bat` |
| macOS or Linux | `source venv/bin/activate` |

Run Python commands from the repository root so Meridian can find its configuration and prompts.

```sh
python -m pip install -e ".[dev]"
python -m meridian.cli.try_snapshot selftest
```

### 2. Follow a quote through the offline demo

The demo opens a fictional story about a rate change. It removes navigation and hidden text, saves the article, locates an exact quote and checks whether a change to the saved file is detected.

```text
Title:         Northern Reserve Bank raises rates by 25 basis points
…
Quote found at characters [298, 332): "The bank's governor told reporters" (verbatim match)
  ok   quote located in the stored snapshot
  ok   storing the same page again reuses the snapshot
  ok   tampering with the stored file is detected
selftest passed
```

**Why this matters** — A matching quote shows what the page said. To check whether the bank actually raised rates, Meridian needs evidence from other reporting. Three sites reprinting the same wire story still count as one origin.

### 3. Choose a model and search provider

Copy [`.env.example`](.env.example) to `.env` in the project root if you don't already have one. Use `Copy-Item .env.example .env` in PowerShell or `cp .env.example .env` on macOS and Linux. Shell variables override values in the file.

| Model provider | Set `MERIDIAN_MODEL_CONFIG` to | What you need |
| --- | --- | --- |
| OpenAI | [`config/models.openai.yaml`](config/models.openai.yaml) | `OPENAI_API_KEY`. This profile is selected in the example environment file. |
| Gemini | [`config/models.gemini.yaml`](config/models.gemini.yaml) | `GEMINI_API_KEY` |
| Ollama | [`config/models.yaml`](config/models.yaml) | A running local server with the configured model, currently `qwen3:4b` |

The Python web servers read `MERIDIAN_MODEL_CONFIG`. An explicit `--config` wins. The article and topic CLI commands default to the Ollama profile, so pass `--config` for hosted models.

**Search** — The live examples use Tavily. Set `TAVILY_API_KEY` in `.env`. For self-hosted search, enable JSON output on your SearXNG instance, set its URL in [`config/tools.yaml`](config/tools.yaml) and replace `--provider tavily --tavily-topic news` with `--provider searxng`. A local model still needs search and page access for live research.

<details>
<summary><strong>Local Ollama setup and a sample extraction</strong></summary>

Start [Ollama](https://ollama.com/) and run the following commands. If you use another model, update the role entries in `config/models.yaml` to match the name shown by `ollama list`.

```sh
ollama pull qwen3:4b
ollama list
python -m meridian.cli.try_extractor diagnose
python -m meridian.cli.try_extractor extract --verbose
```

The extractor uses a synthetic article by default. This step needs no search key.

</details>

### OpenAI model setup

The [OpenAI profile](config/models.openai.yaml) maps writing and pitching to one model and assigns extraction, summarization and checks to another. Confirm your account has access to the model IDs in the file. This small live test uses API quota.

```sh
python -m meridian.cli.check_models --config config/models.openai.yaml --role quick_draft --role quick_check
```

For Gemini, substitute `config/models.gemini.yaml`. Omit the role flags to test every configured role.

### 4. Launch the local workspace

```sh
python -m meridian.cli.web --provider tavily --tavily-topic news --cache data/webcache
```

Open **[News Studio](http://127.0.0.1:8000/studio)** to write a story or **[Fact-check](http://127.0.0.1:8000/)** to investigate one. This server is for one person on the local machine. For separate accounts and workspaces, use the [signed-in web app](#signed-in-web-app).

## News Studio

1. **Discover** reporting on a topic. Inspect the article text, publisher, byline and publication date where available.
2. **Select** sources. Generate summaries to compare coverage, then choose reports with different origins.
3. **Draft** in Quick draft or Deep verify mode. Set an angle, target length and style. Choose news, explainer, profile, commentary or verification report.
4. **Review** the source links, disputed claims and gaps. In Deep verify, only other selected origins can corroborate a claim. A single source leaves claims unverified.
5. **Pitch** to a desk. Meridian prepares a Markdown packet with a subject line, hook and pitch text. The sample desks in [`config/publishers.yaml`](config/publishers.yaml) use fictional addresses.

### Run the story workflow from the terminal

The following examples use the OpenAI profile. Start with discovery to see the numbered articles, then choose the indices you want. Reuse the same cache to keep the results consistent.

```sh
python -m meridian.cli.topic_news --topic "central bank rate decision" --provider tavily --tavily-topic news --config config/models.openai.yaml --cache data/webcache --discover-only
```

If at least two results are available, use the first two to draft an explainer and save a pitch for the policy desk.

```sh
python -m meridian.cli.topic_news --topic "central bank rate decision" --provider tavily --tavily-topic news --config config/models.openai.yaml --cache data/webcache --select 1,2 --summarize --genre explainer --angle "What changed since the last meeting?" --pitch policy_brief
```

The CLI runs the claim comparison and editorial workflow. It prints the article, verdicts and warnings, and saves pitch packets under `data/pitches/`. Omit `--select` to include all results. With `--deterministic`, fallback logic skips model-based comparisons between articles.

## Fact-checking

Save a UTF-8 article as `story.txt`. Preview the extracted claims before spending search credits. This step still calls the configured model.

```sh
python -m meridian.cli.analyze_article --article story.txt --config config/models.openai.yaml --list-only
```

Investigate up to two claims and open `data/report.html` in a browser to inspect the results.

```sh
python -m meridian.cli.analyze_article --article story.txt --config config/models.openai.yaml --provider tavily --tavily-topic news --max-claims 2 --report data/report.html --db data/cases.sqlite
```

<details>
<summary><strong>Input, research limits and editorial output</strong></summary>

| Option | Effect |
| --- | --- |
| `--url "https://…"` | Replace `--article story.txt` to fetch a public article through the gateway. |
| `--source-url "https://…"` | Identify the original site for a text file so research can skip it. |
| `--article-date YYYY-MM-DD` / `--date-to YYYY-MM-DD` | Set the article date or a cutoff for research. |
| `--challenge auto` | Search for counterevidence when the initial verdict would uphold a claim. Also accepts `always` and `off`. |
| `--plan auto` | Ask the planner for a search strategy, with a template fallback. |
| `--profile lightweight` | Apply a [budget](config/profiles.yaml) for time, model calls, tokens and tools. Other profiles include `standard`, `breaking` and `deep`. |
| `--write-article verification_report --article-out data/article.json` | Draft from the claim record and export the editorial decision and article if produced. |
| `--verbose` | Print the pages and passages examined for each claim. |

</details>

## How it works

```mermaid
flowchart TD
    T["Topic"] --> S["Discover and select sources"]
    S --> Q["Quick draft"]
    Q --> F["Flag possible errors"]
    S --> D["Deep verify across selected sources"]
    A["Article or URL"] --> C["Extract claims and search the web"]
    D --> E["Check passages and group common origins"]
    C --> E
    E --> L["Apply verdict rules per claim"]
    L --> R["HTML fact-check report"]
    L --> W["Write and audit a cited draft"]
    W --> H["Editor review"]
    F --> H
    H --> P["Optional pitch packet"]
```

The agents share typed records for claims, passages, verdicts and drafts. The [orchestration layer](src/meridian/orchestration/) coordinates the work and enforces budgets. Each workflow uses the stages it needs.

| Stage | Agents and responsibilities |
| --- | --- |
| Plan and extract | **A02** plans an investigation. **A03** extracts checkable claims with quotes from the input. **A19** groups overlapping claims across reports. |
| Gather evidence | **A04 Research** selects sources. **A04 Reader** extracts relevant passages from saved pages. **A17** summarizes discovered stories. |
| Evaluate | **A05** assesses whether a passage supports or refutes a claim. **A06** traces attribution. **A08** checks numerical reasoning. **A10** explains the verdict chosen by code. |
| Write and review | **A12** writes the story. **A14** checks citations. **A13** audits neutrality. **A15** applies editorial rules and can require revision or human review. |
| Prepare outreach | **A18** adapts the pitch to the selected publisher's desk, tone and word limit. |

### How to read a verdict

The [fetch gateway](src/meridian/tools/) checks destinations and redirects, observes robots rules and limits response sizes. The [snapshot store](src/meridian/ingestion/) saves normalized page text with a content hash. [Evidence checks](src/meridian/evidence/) compare quotations with that text, check numbers and dates, and group pages that repeat a common source.

Models assess passages. A [Python decision table](src/meridian/verification/decision.py) applies the [verification policy](config/verification_policy.yaml) in order and returns the first matching label.

| Rule | Label | Interpretation |
| --- | --- | --- |
| R1 | `unverified` | The claim needs context or the investigation covered too little ground. |
| R2 | `outdated_or_misleading_context` | Evidence supports the wording, but timing or a missing qualifier changes the meaning. |
| R3 | `contradicted` | Credible evidence refutes the claim and little supports it. |
| R4 | `strongly_supported` | Independent origins agree and the stricter checks pass. |
| R5 | `supported` | Credible evidence supports the claim with little opposition. |
| R6 | `mixed_evidence` | Credible evidence points in both directions. |
| R7 | `partially_supported` | Some support exists, below the stronger thresholds. |
| R8 | `insufficient_evidence` | The investigation had enough coverage, but the evidence was inconclusive. |

> [!NOTE]
> A second model from the writer's own family cannot provide an independent neutrality review. Meridian skips that model review if no eligible alternative is available. Check the editorial warnings alongside the citations.

## Signed-in web app

Use the **Next.js 15 + React 19** frontend for separate workspaces, Google sign-in or email and password accounts. NextAuth handles sessions. MongoDB stores password accounts, and the Python API handles research and drafting.

```text
Browser  →  Next.js :3000  →  Python API 127.0.0.1:8001
             │                  │
             └─ NextAuth        └─ User reports, pitches and cache
```

1. Follow the [web setup guide](web/README.md) for OAuth credentials, MongoDB and production invitations. Use Node.js 22.13+ or 24 for the included scripts.
2. Copy [`web/.env.example`](web/.env.example) to `web/.env.local`. Set a private `NEXTAUTH_SECRET` and configure `ALLOWED_EMAILS` or `ALLOWED_DOMAIN`.
3. Set the **same** `MERIDIAN_API_KEY` in the root `.env` and `web/.env.local`. Use at least 32 random printable ASCII characters without spaces. Keep the model and search keys in the root file.
4. Start both processes in separate terminals.

**Terminal 1** · Repository root, with the Python environment active

```sh
python -m meridian.cli.api --provider tavily --tavily-topic news --cache data/webcache
```

**Terminal 2** · Start from the repository root

```sh
cd web
npm ci
npm run dev
```

Visit [localhost:3000](http://localhost:3000) and sign in. Keep port `8001` private. Save drafts before restarting the API because active workspaces live in memory.

## Files and privacy

| Location | Contents |
| --- | --- |
| `data/snapshots/` | Stored source text and metadata. Raw HTML storage is off by default. |
| `data/reports/` | Web reports, article inputs and saved workspace files. |
| `data/pitches/` | Markdown pitch packets from the topic CLI. |
| `data/webcache/` | Search results and fetched pages when using the example `--cache` option. Model responses can still vary. |
| `data/cases.sqlite` | Optional SQLite investigation records when using the example `--db` path. |
| `data/eval/` | Saved verdict evaluation results. |

The repository ignores `data/` and local environment files. Restrict access to saved material. Hosted models can receive article text and search providers can receive queries derived from it. Use material you have permission to process.

## Development

| Path | What lives here |
| --- | --- |
| [`src/meridian/agents/`](src/meridian/agents/) | Agent implementations, schemas and versioned Jinja prompts |
| [`src/meridian/cli/`](src/meridian/cli/) | CLI entry points, HTML reports, replay cache and both Python servers |
| [`src/meridian/models/`](src/meridian/models/) | Model adapters, role routing, retries and structured output validation |
| [`src/meridian/synthesis/`](src/meridian/synthesis/) | Assembly of evidence into verification results |
| [`config/`](config/) | Provider profiles, source policies, budgets and publisher settings |
| [`web/src/`](web/src/) | Next.js routes, authentication, Studio and Fact-check components |
| [`tests/`](tests/) | Python tests, including synthetic investigations and architecture checks |

### Run the checks

The default pytest configuration excludes tests marked `live` or `network`.

```sh
python -m meridian.cli.try_fetch selftest
python -m pytest
python -m pytest --cov=meridian --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python -m mypy
```

For the frontend, run these commands from `web/` after `npm ci`.

```sh
npm run typecheck
npm run lint
npm test
npm run build
npm run test:production
```

<details>
<summary><strong>Evaluate verdicts and evidence classification</strong></summary>

Run a small live evaluation against the development set. The first command uses model and search quota. The second reads saved results offline.

```sh
python -m meridian.cli.eval_verdicts --config config/models.openai.yaml --provider tavily --limit 3 --cache data/webcache
python -m meridian.cli.eval_verdicts --report-only
```

Use [v1](eval/gold/verdicts_v1.jsonl) for development. For a separate evaluation, pass `--gold eval/gold/verdicts_v2.jsonl --out data/eval/verdicts_v2.jsonl` to both commands. Use a new output path when comparing prompt versions.

The [stance evaluation guide](evaluation/stance_gold/README.md) explains how to compare prompt versions on labeled passages. Only some seed labels have been reviewed by a human, so treat the scores as preliminary. Run `python -m meridian.cli.eval_stance --help` for options.

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

| Symptom | What to check |
| --- | --- |
| Python cannot find `meridian` | Activate the environment used for installation and rerun `python -m pip install -e ".[dev]"` from the repository root. |
| CLI tries Ollama despite a hosted model in `.env` | Pass the profile explicitly with `--config`. Check the role names and model IDs in the selected YAML file. |
| Quick draft times out | Check **Generation details** in the signed-in app. The writer has 60 seconds. Expansion and checking each have 30 seconds. A writer timeout stops the draft, an expansion timeout keeps the first version, and a checker timeout leaves a warning. |
| No articles appear | Check the Tavily key or SearXNG JSON settings. Try a broader topic. Some publishers block automated fetching. |
| Old results keep appearing | Omit `--cache` or choose a new cache directory for fresh research. |
| The app signs in but cannot reach Python | Confirm the API is running on port `8001`, compare the shared keys and restart both servers after editing environment files. |

</details>

### Further reading

[System blueprint](docs/blueprint/MASTER_SYSTEM_BLUEPRINT.md) · [Agent specifications](docs/blueprint/AGENT_SPECIFICATIONS.md) · [Security audit](docs/SECURITY_AUDIT.md) · [Model benchmarks](docs/research/model_bench.md)

The blueprints include planned features. Use the current CLI help and implementation to confirm available options.

---

<p align="center">
  <strong>Meridian</strong> · Aditya Dabgotra · <a href="LICENSE">MIT License</a> · <a href="#quick-start">Back to quick start ↑</a>
</p>
