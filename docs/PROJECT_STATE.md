# PROJECT_STATE.md

**Project Meridian: Autonomous News Intelligence and Verification Platform**
Document version: after Step 2 | Written: 2026-11-10 | Audience: any AI assistant or engineer continuing this project

Read this file first. It states what exists, why it was built this way, how to run it, and what to do next. The full design lives in `docs/blueprint/MASTER_SYSTEM_BLUEPRINT.md` (and six supporting files in the same folder); this file records what has actually been built against that design.

---

## 1. Project in one paragraph

Meridian is a planned multi-agent system that acts like an autonomous digital newsroom: it discovers news, clusters it into events, extracts atomic claims, investigates each claim against independent evidence, assigns an explainable verdict with calibrated uncertainty, and writes cited, neutral reports traceable sentence by sentence to evidence. Its two inspirations are the AI-Press paper (multi-agent news drafting, polishing and audience-feedback simulation) and a multi-agent fact-checking paper (FOL claim decomposition, query generation, evidence seeking, verdict prediction). The design deliberately fixes their weaknesses: binary verdicts, counting duplicate sources as corroboration, single-judge evaluation, no citation integrity check.

The owner is a student developer working on a 16 GB RAM laptop with no GPU, building step by step: the assistant supplies complete files, the owner runs them with `pytest`, reports errors, and the assistant fixes them. After each step the assistant produces an updated state document like this one.

## 2. Current status

| Item | Status |
|---|---|
| Planning, research, architecture, requirements | Done (blueprint, 7 files) |
| **Step 1: pure-logic foundations** (core, schemas, decision table, strength, aggregation, quote verifier) | **Done. Confirmed by the owner: all tests passed on the owner's machine** |
| **Step 2: lineage analysis, Budget Governor, claim assembly** | **Built. Verified in the author's sandbox. Owner confirmation pending** |
| Step 3 onward | Not started |

Verification evidence for Step 2 (author sandbox, Python 3.12.3, 2026-11-10):
- `pytest`: **175 passed** (Step 1's 117 plus 58 new).
- `mypy` (strict, `src/`): no issues in 24 source files. `ruff check` and `ruff format`: clean.
- Coverage 99% overall (`core/budget.py` 98%, `evidence/lineage.py` 99%, `synthesis/assembly.py` 100%).
- Mutation sanity checks (deliberately break the code, confirm tests fail): reuse threshold disabled gave 10 failures; parent budget not charged gave 2; cycle detection disabled gave 3. All restored to green afterwards.
- Owner-machine result for Step 2: **pending**. First action next session: ask for the owner's `pytest` output.

Nothing in Steps 1 and 2 touches a database, network, LLM, Docker or the filesystem except reading one YAML file.

## 3. Architecture in brief (from the blueprint)

- **Pattern:** hybrid. An event-driven ingestion plane (Postgres-backed queue) feeds supervised investigation graphs (LangGraph, deterministic orchestrator, no LLM routing by default) that operate over a blackboard "case file" in PostgreSQL. A separate editorial plane writes from the verified claim ledger only.
- **Agents:** 16 (A01 to A16) plus 12 services (S01 to S12). Most things that look like agents are deterministic services.
- **Security:** quarantined agents (A03, A05, reader half of A04, attribution part of A06) read untrusted web text and have no tools; privileged agents never see raw untrusted text.
- **Stores:** PostgreSQL 16 with pgvector for relational, vector and graph-lite data; object storage for snapshots; no Kafka, Neo4j or separate vector DB until measurements justify them.
- **Models:** provider-agnostic router; local 4B to 9B quantized models for cheap roles during development, hosted models for heavy roles; different model families for adversarial, audit and judge roles.
- **Verification:** the label is decided by code (the decision table), never by an LLM. The LLM later writes only the justification.

None of the infrastructure above exists yet. Step 1 implements only the portion that is pure logic.

## 4. What Step 1 built

### 4.1 Repository layout (as it exists)

```
meridian/
├─ pyproject.toml                      setuptools, src layout, deps, pytest/mypy/ruff config
├─ README.md                           setup and run instructions
├─ .gitignore
├─ config/verification_policy.yaml     default thresholds for the decision table
├─ docs/
│  ├─ PROJECT_STATE.md                 this file
│  └─ blueprint/                       the seven blueprint documents
├─ src/meridian/
│  ├─ __init__.py                      __version__ = "0.1.0"
│  ├─ core/        __init__, ids.py, clock.py, errors.py, budget.py
│  ├─ schemas/     __init__, common.py, claims.py, evidence.py, verification.py,
│  │               agents.py, events.py, articles.py
│  ├─ verification/__init__, policy.py, strength.py, decision.py, aggregation.py
│  ├─ evidence/    __init__, quotes.py, lineage.py
│  └─ synthesis/   __init__, assembly.py
└─ tests/
   ├─ conftest.py                      fixtures: policy, make_item, make_features, repo_root
   └─ unit/
      ├─ core/          test_ids.py (7), test_clock.py (3), test_budget.py (21)
      ├─ schemas/       test_schemas.py (17)
      ├─ verification/  test_policy.py (8), test_strength.py (11), test_decision.py (25),
      │                 test_aggregation.py (21), test_properties.py (7)
      ├─ evidence/      test_quotes.py (13), test_lineage.py (23)
      ├─ synthesis/     test_assembly.py (13)
      └─ test_architecture.py (6)
```
Totals: 175 tests across 13 test files; 24 source files.

### 4.2 Module reference

**`meridian.core`**
- `uuid7(timestamp_ms=None) -> UUID`: RFC 9562 UUIDv7 (48-bit ms timestamp, version 7, RFC variant, 74 random bits). `uuid7_timestamp_ms(uuid)` extracts the timestamp and rejects non-v7 values. Time-ordered IDs keep database indexes compact.
- `Clock` protocol, `SystemClock` (UTC now), `FixedClock(at)` (requires a timezone-aware datetime; has `advance(delta)`). Time-dependent logic must take a `Clock`.
- Errors: `MeridianError` (base), `PolicyError`, `DecisionError`.
- `budget.py` (Budget Governor, service S09): `BudgetLimits`, `PROFILES` (lightweight, standard, breaking, deep), `BudgetGovernor`, `Reservation`, `KillSwitch`, `Resource`, `BudgetSnapshot`, errors `BudgetError`, `BudgetExceeded`, `DeadlineExceeded`, `KillSwitchEngaged`. See section 5.5.

**`meridian.schemas`** (Pydantic v2; every model forbids unknown fields; all datetimes must be timezone-aware)
- `common.py`: enums `SourceType`, `Directness`, `Stance`, `ClaimType`, `Impact`, `Label`, `AdversarialOutcome`, `TemporalFlag`, `VerificationStatus`, `Trust`; value objects `ConfidenceMeta` (kind is `self_reported`, `rule_derived` or `calibrated`; calibrated requires a value), `Usage`, `BudgetSlice`; base class `MeridianModel`; `SCHEMA_VERSION = "1.0"`.
- `Label` has exactly eight members and deliberately no plain true/false: `strongly_supported`, `supported`, `partially_supported`, `contradicted`, `mixed_evidence`, `insufficient_evidence`, `unverified`, `outdated_or_misleading_context`.
- `claims.py`: `Claim` (text 10 to 600 chars; `original_span` must satisfy 0 <= start < end; non-verifiable claims require a reason; reference period end must not precede start; `claim_version`).
- `evidence.py`: `Evidence` (excerpt 1 to 600 chars; 64-hex snapshot hash; at least one claim id; `excerpt_char_end > excerpt_char_start`; stance, directness, origin group id, verification status).
- `verification.py`: `EvidenceStrength` (support mass, refute mass, coverage, credible group counts, primary flags); `VerificationFeatures` (frozen; the complete input of the decision table); `VerificationResult` (rule id must match `R1` to `R8`; a calibrated probability requires a calibration version).
- `agents.py`: `UntrustedText` (trust field can only be `untrusted`), `FailureCode`, `AgentFailure`, `AgentTask` (agent id must match `A##`), `AgentResult` (status `failed` requires an error and no other status may carry one).
- `events.py`: `NewsEvent`. `articles.py`: `ArticleSentence` (a `claim` sentence must cite claim ids), `GeneratedArticle` (sentence indexes must run 0..n-1).

**`meridian.verification`** (pure logic; may import only `schemas` and `core`)
- `policy.py`: `VerificationPolicy` (frozen Pydantic model with nested rule thresholds), `default_policy()`, `load_policy(path)` which raises `PolicyError` on a missing file, bad YAML, non-mapping content, unknown keys or out-of-range values. A validator requires `strongly_supported.max_refute_mass <= supported.max_refute_mass` and a weight for every directness level. A test asserts `config/verification_policy.yaml` equals `default_policy()`, so the two cannot drift.
- `strength.py`: see section 5.1.
- `decision.py`: `decide(features, policy) -> Decision(label, rule_id, reason)`; see section 5.2.
- `aggregation.py`: `aggregate_compound(labels)`; see section 5.3.

**`meridian.evidence.quotes`** (also in package `meridian.evidence`, together with `lineage.py`, section 5.4)
- `normalize_text` (Unicode NFC only), `sha256_text`, `verify_quote(snapshot, excerpt, start, end) -> QuoteCheck`, `locate_quote(snapshot, excerpt) -> (start, end) | None`.
- Convention: snapshots are stored NFC-normalized by the future extractor (S03), so offsets are stable. `verify_quote` requires `snapshot[start:end]` to equal the excerpt exactly after NFC; there is no fuzzy matching. `locate_quote` tries an exact match, then a whitespace-flexible match (line wraps), and returns offsets into the original text.

**`meridian.synthesis.assembly`** (pure glue for the future Verdict Synthesizer A10; may import `evidence`, `verification`, `schemas`, `core`)
- `EvidenceRecord` (evidence id, `SourceDocument`, stance, directness, reliability, temporal relevance, stance quality, `quote_verified`) and `assess_claim(records, coverage=..., impact=..., needs_context=..., temporal_flags=..., scope_mismatch=..., adversarial=..., policy=..., lineage_policy=...) -> ClaimAssessment` (label, rule id, reason, strength, features, lineage, counted and excluded evidence ids). See section 5.6.

## 5. Core algorithms (exact behaviour)

### 5.1 Evidence strength (`strength.py`)

Input: `WeightedEvidence` items (frozen dataclass: evidence id, **origin group id**, stance, directness, reliability r, temporal relevance t, stance quality q; each of r, t, q must be in [0, 1]).

1. Item weight: `w = r * d * t * q`, where d comes from `policy.directness_weights` (defaults: primary 1.0, direct_secondary 0.7, indirect 0.4).
2. Only `supports` and `refutes` stances count; `context` and `irrelevant` are ignored.
3. Per (origin group, stance), keep the **maximum** item weight (not the sum). Ten copies of one wire story are one group and add nothing.
4. Mass per stance is noisy-OR: `M = 1 - product(1 - w_g)` over groups. It is monotone non-decreasing in every input and order independent (property-tested).
5. A group is **credible** when `w_g >= credible_group_threshold` (0.35). `n_support_groups` and `n_refute_groups` count credible groups only.
6. `has_primary_support/refute` is true when some credible group has a primary-directness item whose own weight is at least the credible threshold.

`compute_strength(items, coverage, policy)` returns an `EvidenceStrength`; coverage (in [0, 1]) is supplied by the caller (future research agent).

### 5.2 Decision table (`decision.py`)

`decide` is a pure function of `VerificationFeatures` and a policy. Rules are evaluated in order; the first match fires. Defaults shown are the current policy values.

| Rule | Label | Fires when |
|---|---|---|
| R1 | unverified | `needs_context`, or coverage < 0.6 |
| R2 | outdated_or_misleading_context | a temporal flag in {old_as_new, superseded, missing_qualifier} is present and support mass >= 0.25 |
| R3 | contradicted | (refute mass >= 0.6 and >= 2 credible refuting groups) or a credible primary refuting group; and support mass < 0.25 |
| R4 | strongly_supported | (credible primary support and >= 2 credible support groups, counting the primary group) or >= 3 credible support groups; refute mass < 0.15; adversarial outcome is not found_refutation; if impact is HIGH, the adversarial check must have run; no circular sourcing; no temporal flags of any kind |
| R5 | supported | (support mass >= 0.6 and >= 2 credible groups) or a credible primary support group; refute mass < 0.25; adversarial outcome is not found_refutation |
| R6 | mixed_evidence | support mass >= 0.35 and refute mass >= 0.35 and at least one credible group on each side |
| R7 | partially_supported | `scope_mismatch` is true and support mass >= 0.35 |
| R8 | insufficient_evidence | none of the above, with adequate coverage |

Important semantics:
- **unverified** means "we could not look hard enough"; **insufficient_evidence** means "we looked adequately and found too little". Low coverage always yields R1, even with strong evidence.
- `period_mismatch` alone is not "misleading" (it does not trigger R2) but, like any temporal flag, it blocks R4.
- The rule engine has no path that lets free text or an LLM choose a label.

### 5.3 Compound aggregation (`aggregation.py`)

For a compound claim decomposed into atoms, the precedence is:
1. Any atom `outdated_or_misleading_context` gives that label.
2. Any atom `mixed_evidence` gives `mixed_evidence`.
3. Any atom `contradicted`: partially_supported if any other atom is supported or partially supported, otherwise contradicted.
4. All atoms supported: the weakest supported level (any `supported` makes the result `supported`).
5. Some atoms supported or partial and the rest unknown (unverified or insufficient): `partially_supported`.
6. Only unknown atoms: `unverified` if any is unverified, else `insufficient_evidence`.
Zero atoms raise `DecisionError`. Order of atoms never matters (tested).

### 5.4 Lineage and independence (`evidence/lineage.py`)

Input: `SourceDocument` (doc id, text, optional tz-aware `published_at`, optional `ownership_group`, `cites` = ids of other documents it explicitly cites or links, `is_primary_record`). Output: `LineageResult` with `groups` (`OriginGroup`: id, doc ids, root doc, `ownership_merged`, `circular_sourcing`), `edges` (`DerivationEdge`: derived doc, origin doc, relation `citation|text_reuse|ownership`, confidence, `directed`), `doc_to_group`.

1. **Citation edges** (confidence 0.95, directed from citing to cited). Citations to documents outside the set and self-citations are ignored.
2. **Text-reuse edges.** Lowercase word tokens, 5-word shingles, **containment** = |A and B| / min(|A|, |B|). An edge exists when containment >= 0.4. Documents shorter than 8 tokens are only linked when their normalized texts are identical. Direction follows `published_at` (later = derived); with missing or equal timestamps the edge is marked `directed=False` and a deterministic tie-break is used.
3. **Ownership edges** (optional, on by default): documents with the same `ownership_group` are merged and the group is flagged `ownership_merged`.
4. **Groups** are connected components (union-find over all edges). Group ids are `uuid5` of the sorted member ids, so they are deterministic and independent of input order. Root choice: a primary-record document if present, else earliest timestamp, else smallest id.
5. **Circular sourcing:** a group is flagged when its explicit citation edges contain a directed cycle (Kahn's algorithm) and no member is a primary record. Mutual citation among outlets with no primary root is the pattern this catches.
6. Policy is `LineagePolicy` (shingle size, min tokens, reuse threshold, citation confidence, ownership merging). The conservative stance is: unknown relationships with high overlap are treated as dependent.

Limitations, stated deliberately: translations and heavy paraphrase are not detected; two outlets that independently quote one official statement may be grouped when overlap is high; pairwise comparison is O(n squared), adequate for tens of documents per claim; thresholds are untuned defaults.

### 5.5 Budget Governor (`core/budget.py`)

- **Reserve before spend.** `reserve(resource, amount)` raises `BudgetExceeded` (nothing changes) or returns a `Reservation`. Resources: LLM calls, tokens, tool calls. Depth is checked separately with `check_depth`. `remaining = limit - used - reserved`.
- **Hierarchy.** `governor.child(name, limits)` creates e.g. investigation to claim to node scopes. A reservation is taken at the child and every ancestor atomically; if any ancestor refuses, earlier holds are rolled back (tested). Child spend is charged to the parent.
- **Settle.** `commit(actual)` converts a reservation to usage; `actual` may exceed the reserved amount (token counts are known only after a call). The excess is recorded as `overrun` in the snapshot, never hidden, and the budget then reads as exhausted. `release()` refunds. Used as a context manager, an unsettled reservation is released automatically, so a crashed call does not leak budget.
- **Stops.** A shared `KillSwitch` makes every governor refuse new reservations (`KillSwitchEngaged`). Each governor has a deadline from an injectable `Clock` (a child's deadline never exceeds its parent's); past it, `DeadlineExceeded`. `try_reserve` returns `None` instead of raising for graceful termination; `exhausted()` reports when no LLM call can be reserved.
- **Profiles** (`PROFILES`, from blueprint 13.2): lightweight 10 calls / 30k tokens / 8 tool calls / depth 1 / 120 s / 2 parallel; standard 60 / 250k / 40 / 2 / 600 s / 4; breaking 150 / 600k / 120 / 3 / 1200 s / 8; deep 500 / 2.5M / 400 / 4 / 7200 s / 8. These are design defaults, not measurements. `BudgetLimits.split(n)` gives an equal slice for one of n siblings.
- Thread safety: per-governor re-entrant locks; a test with 200 threads and a limit of 50 yields exactly 50 successes. The module has no I/O and does not import `schemas`.

### 5.6 Claim assessment (`synthesis/assembly.py`)

`assess_claim` runs, in order: (1) drop records whose quote was not verified verbatim (they are listed in `excluded_evidence_ids` and never count); (2) run lineage on the distinct documents of the remaining records (several evidence rows from one document share one group); (3) map each record to its origin group and compute `EvidenceStrength`; (4) set `circular_sourcing` when any supporting group is circular; (5) build `VerificationFeatures` and call `decide`. Everything is deterministic and independent of input order (tested). Reliability, temporal relevance, stance quality, coverage, temporal flags and `scope_mismatch` are inputs supplied by future components; nothing here computes them.

Demonstrated scenarios (tests): ten outlets repeating one wire story give `insufficient_evidence` (R8), not support; those copies plus one independent report give `supported` (R5); adding a primary official record gives `strongly_supported` (R4); high-impact strong support requires the adversarial check to have run; circular sourcing caps the label at `supported`; two independent denials give `contradicted` (R3); support plus denials give `mixed_evidence` (R6); same-owner outlets count once.

## 6. Invariants the tests protect

1. Ten copies of one origin count as exactly one group (`test_strength.py`).
2. Adding an independent supporting group never lowers support mass (hypothesis).
3. `decide` is total (never raises) and always returns a valid label and a rule in R1..R8 (hypothesis, 300 random feature sets).
4. R4 is never returned with circular sourcing, a found refutation, refute mass >= 0.15 or any temporal flag (hypothesis).
5. Coverage below the minimum is always R1 (hypothesis).
6. Quotes must match the snapshot at the stated offsets; paraphrases, wrong case and bad offsets are rejected.
7. Schemas reject unknown fields, naive datetimes, bad spans, malformed hashes, inconsistent confidence or result states.
8. Layering: `schemas` and `core` import nothing else in `meridian`; `verification` and `evidence` may import only `schemas`, `core` and themselves (`test_architecture.py`, using `ast`, no extra tooling).
9. The YAML policy file equals the in-code default policy.
10. Lineage groups partition the documents exactly; identical texts always share a group; group ids do not depend on input order; ten wire copies form one group; independent reports stay separate; mutual citation without a primary record is circular, with a primary record it is not.
11. Budget: usage never exceeds a limit when actual equals reserved (hypothesis); concurrent reservations never over-commit (200 threads, limit 50); failed child reservations leave no leaked holds; the kill switch and deadlines stop reservations at every level; overruns are recorded.
12. Quote-unverified evidence never influences a verdict (`test_assembly.py`).
13. Layering now also covers `synthesis` (may import `evidence`, `verification`, `schemas`, `core`; nothing else).

## 7. Differences from the blueprint (decisions made while building)

| Topic | Blueprint | Built | Reason |
|---|---|---|---|
| "Primary group plus 2 independent groups" for R4 | ambiguous whether the primary group counts | counts inclusively (`min_groups_with_primary = 2`) | removes ambiguity; policy-configurable |
| Compound aggregation with an outdated atom, and contradicted + unknown atoms | unspecified | rules 1 and 3 in section 5.3 | needed a total function; any atom that makes the framing misleading should dominate; a conjunction with a false atom is false |
| R2 requires some support | implied | requires support mass >= 0.25 | otherwise flags alone would label unsupported claims as "outdated" |
| Rule IDs | "R1 to R9" in an early draft | R1 to R8 (patched in the blueprint) | eight rules |
| `claim_version` on `Claim`, `version` on `NewsEvent` | in DB design only | present in the Pydantic models | verdict reuse invalidation needs them |
| New package `synthesis` | not in the layer list (assembly was meant to live in agent A10) | pure assembly package between `evidence`/`verification` and `agents` | keeps the verdict pipeline testable end to end before any agent exists |
| Lineage similarity | MinHash and embeddings | exact word-shingle containment, standard library only | deterministic and dependency-free; MinHash/embeddings can replace it behind the same interface when scale or paraphrase detection demands |
| `core/budget.py` independent of `schemas` | `BudgetSlice` schema exists | `BudgetLimits` dataclass in core; `core` may not import `schemas` | preserves the layering rule; convert between the two at the orchestration layer later |
| Tests for layering | import-linter | `ast`-based test | no extra dependency yet; switch to import-linter when more packages exist |

## 8. Conventions to keep following

- Python 3.11+, src layout, `from meridian...` imports, `mypy --strict`, `ruff` with line length 100.
- Pydantic models at every boundary; `extra="forbid"`; timezone-aware datetimes.
- The decision table, strength maths and quote verifier stay pure (no I/O, no randomness, no LLM). `verification` must never import `models`, `db`, `tools`, `agents`, `api` or `workers`.
- The LLM never chooses a verdict label. Evidence only counts if its quote verifies.
- Never fabricate data, results, versions or URLs. Test fixtures must be real captured data or clearly named synthetic data.
- Tests ship with the code. Use `hypothesis` for invariants and a mutation check (deliberately break a rule and see tests fail) after changing decision logic.
- Defaults in the policy YAML are hypotheses: tune them on a dev split only, never on the locked test split, and keep the YAML and `default_policy()` identical.
- Avoid shell brace expansion and POSIX-only commands in instructions; the owner may be on Windows. Prefer shipping files (zip) over long copy-paste steps.

## 9. How to run

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1   |  macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest                         # expect: 175 passed
pytest --cov=meridian --cov-report=term-missing
ruff check . && ruff format --check .
mypy
```

## 10. Known limitations and open items

- **Not built yet:** database, queue, LangGraph orchestration, model router, tools, ingestion, agents, API, frontend, observability, evaluation harness, prompts in code. These exist only as design in the blueprint.
- `EvidenceRecord`/`WeightedEvidence` are pure-logic views; mapping database `Evidence` rows and source credibility profiles into them is not written (needs the credibility service S07 and the database).
- Lineage uses plain text overlap and explicit citations; attribution extraction by a quarantined LLM, embeddings and MinHash are not implemented yet.
- Coverage is an input; nothing yet computes it from answered verification questions.
- Calibration (turning strength into a probability) is not implemented; `calibrated_probability` is always null for now.
- All thresholds are untested defaults, not tuned values. No benchmark has been run; no performance claim is made anywhere.
- Quote verification assumes snapshots are NFC-normalized at storage time; that contract is not enforced until S03 exists.
- The blueprint's Phase 0 re-verification checklist (versions, licences, model benchmarks, search-provider terms) has not been performed. Dependency pins in `pyproject.toml` are minimum versions only.
- Owner-machine test results for Step 2 are pending.
- The Budget Governor is not yet wired to anything (no router or orchestrator exists), and its profile numbers are unvalidated design defaults.

## 11. Recommended next step (Step 3)

Still no database and no real LLM, so the owner can keep testing on a laptop with `pytest`:
1. **Model Router core** (`meridian/models/`): a provider-agnostic `ModelRouter.complete(role, schema, messages, budget)` that returns validated Pydantic objects; per-role fallback chains; circuit breakers (open after repeated failures, half-open probe); jittered retry only for retryable failures; **structured-output repair loop** (feed validation errors back, at most 2 attempts, then fail over); every call reserved and committed through the Budget Governor.
2. **Adapters**: a `FakeAdapter` (scripted responses and failures, used by all tests) and a record/replay adapter for golden fixtures. The real Ollama and OpenAI-compatible adapters come in Step 4, once the router is proven.
3. **Prompt registry** (`meridian/agents/prompts` loader): versioned `name@version` templates with front matter and an `untrusted()` helper that wraps external text in delimiters and escapes closing tags (fuzz-tested). Starter templates come from `docs/blueprint/PROMPT_LIBRARY.md`.
4. **`BaseAgent` contract** and the first quarantined agent skeleton (A03 Claim Extractor) driven entirely by the fake adapter, including post-checks (every claim's `original_span` must exist in the article text).
Add `models` to the layering test: it may import `schemas` and `core` only.

Later steps (blueprint roadmap order): Step 4 real model adapters plus Docker/Postgres skeleton, migrations and the task queue (Phase 2); then ingestion (Phase 3); research and evidence retrieval (Phase 5); remaining agents and the editorial plane.

## 12. Instructions for the next assistant session

1. Ask the owner for the Step 2 `pytest` output (Step 1 is confirmed green on their machine) and resolve any failures first.
2. Read `docs/blueprint/MASTER_SYSTEM_BLUEPRINT.md` sections 4 to 6 and `AGENT_SPECIFICATIONS.md` before writing new code.
3. Deliver each step as a complete, tested bundle (verify in the sandbox first), tell the owner exactly what to run and what to send back if something fails.
4. After the owner confirms green tests, update this file: status table, module reference, invariants, deviations, limitations and next step.
