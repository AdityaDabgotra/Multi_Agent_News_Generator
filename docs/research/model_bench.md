# Model benchmark notes (to be filled in by running real measurements)

**Status: real observations recorded for `qwen3:4b` (single-run diagnostics on 2026-12-01 and four repeat `extract` runs on 2026-12-02); no other model measured yet.** Do not copy numbers from the internet into the
"measured" columns; only record what you ran on your own machine. Blueprint section 8 requires
that local throughput is measured, not assumed.

## How to measure

1. Start Ollama and download a candidate model, e.g. `ollama pull <model>` (list what you have
   with `ollama list`). Put the exact model name in `config/models.yaml`.
2. Speed and basic JSON reliability:
   `python -m meridian.cli.try_extractor ping`
   Run it 3 times. The first run includes loading the model into RAM, so record the 2nd and 3rd.
3. Real task quality on the synthetic sample:
   `python -m meridian.cli.try_extractor extract --record golden_<model>.jsonl`
   Run it 5 times (the `--record` file also gives you real responses for offline tests).
4. Optionally run `extract --article your_article.txt` on 3 real articles you are allowed to use.
5. Note RAM use in Task Manager while the model is loaded (Windows: Performance tab).

## Machine

| Item | Value |
|---|---|
| CPU / GPU | Intel Core i5 (12th gen) / Intel Iris Xe integrated graphics, no dedicated NVIDIA GPU (CPU-only inference); as stated by the owner |
| RAM | 16 GB (as stated by the owner; RAM use while a model is loaded not yet recorded) |
| OS, Python, Ollama version | Windows, Python 3.13.5, Ollama 0.40.16 |

## Real observations so far (all from the owner's machine, Windows, Python 3.13.5)

Server: Ollama reported version `0.40.16`; downloaded models: `qwen3:4b`, `qwen2.5vl:7b`,
`dolphin-llama3:latest`, `gemma3:4b`. CPU, GPU and RAM details were not recorded: fill in the
Machine table above.

**`diagnose` with `qwen3:4b` (2026-12-01):**

| json_mode | think | time | result |
|---|---|---|---|
| schema | not set | 21.3 s | VALID, but the server returned 711 characters of hidden "thinking" first |
| schema | false | 1.1 s | VALID (about 20x faster) |
| json | false | 1.1 s | VALID |
| off | false | 35.3 s | VALID only because JSON could be extracted: the content began with reasoning prose ("Okay, the user wants me to return exactly ...") |

Conclusions: (1) the earlier `ping` failure is explained: with a 50-token budget the model spent it on
reasoning and returned no answer (confirmed by the 711-character thinking field and by the
fix working); (2) `think: false` is essential for speed with this model; (3) `json_mode: schema`
(constrained decoding) matters: without a format constraint the model rambles; keep `schema` as
default.

**`ping` (after `think: false` and 512 tokens):** OK in 1.34 s, tokens in/out 31/9 (~6.7 output
tokens/s including overhead).

**`extract` on the built-in synthetic sample (first run):** 81.3 s wall time, tokens in/out 603/575
(about 7 output tokens/s), 4 claims kept (1 non-verifiable opinion), 1 claim dropped as
`quote_not_in_article`. **Quality issue found:** the most important claim (the 25 basis point rate
rise) was missing. It was dropped because the model's "quote" was not an exact copy of the article
(a small model paraphrasing). Fix shipped (Step 4.2): quotes that are not exact copies are now
anchored to the closest real article sentence when almost all of their words occur in one sentence
(`anchor_to_sentence`), and `extract --verbose` lists dropped claims with the model's quote so this
can be observed. Also noted: the model labelled "The committee will meet again in December" as a
verifiable event although it concerns the future (acceptable for a scheduled meeting, but worth
watching).

**`extract --verbose` repeat runs (2026-12-02; `qwen3:4b`, `think: false`, `json_mode: schema`, prompt `claim_extract@1`, Step 4.2 code, built-in synthetic sample; owner's machine):**

| Run | Wall time (s) | Tokens in/out | Kept / dropped | Non-verifiable | Re-anchored warning | Headline claim (25 bp) kept | Problems seen |
|---|---|---|---|---|---|---|---|
| 1 | 95.6 | 602 / 605 | 5 / 0 | 1 | yes (1 claim) | yes | claim 4 kept the pronoun: "...stated that **they** acted decisively..." (not decontextualized) |
| 2 | 77.4 | 605 / 597 | 5 / 0 | 1 | yes (1 claim) | yes | same pronoun problem in claim 4 |
| 3 | 92.9 | 605 / 615 | 5 / 0 | 1 | yes (1 claim) | yes | same pronoun problem in claim 4; claim 5 became a `prediction` about December |
| 4 | 77.8 | 603 / 602 | 5 / 0 | 1 | yes (1 claim) | yes, **but the claim text said "2.5 percentage points" instead of the article's "25 basis points"** | distorted number passed every check that existed at the time |

Reading of these runs (no more than the data supports):

- The Step 4.2 anchoring fix works for the case it targeted: the headline claim was kept in 4 of 4 runs (it was lost in the first run before the fix).
- Outputs differ between runs of the same input, even with temperature 0 in the request (claim 4's quote, claim 5's type, the wording of claim texts all changed). Treat single runs as anecdotes; compare prompts over several runs.
- One of four runs produced a claim whose number was wrong while its quote was correct. The quote check cannot see that. Step 4.3 added a number-grounding check (`evidence/numbers.py`) for this exact case.
- Every run reported exactly one re-anchored claim. The CLI at that time printed the matched article sentence, not what the model had written, so which claim was re-anchored and why could not be determined from these logs. Step 4.3 adds `reanchored_details` (shown by `extract --verbose`) to answer this. Typographic quotes are NOT the explanation for this sample (it uses straight quotes).
- Speed: about 6.3 to 7.7 output tokens/s end to end (605 output tokens in 77 to 96 s). One short article takes more than a minute on this CPU.
- Not yet recorded: RAM while loaded, quantization, `gemma3:4b` comparison, results on real articles.

**Step 4.3 comparison runs (2026-12-02, later; `qwen3:4b`, synthetic sample, owner's machine; five runs shown in the owner's terminal log, one prompt `@1` output partly garbled by copy and paste):**

| Run | Prompt | Wall (s) | Tokens in/out | Kept / dropped | Non-verifiable | Re-anchored | "they" left in claim 4 | Date problems in claim texts |
|---|---|---|---|---|---|---|---|---|
| A | `@2` | 110.2 | 699 / 670 | 5 / 0 | 2 | no | no (resolved to "The Northern Reserve Bank's governor stated, '...'") | claim 1: "on Tuesday, **2026-12-02**" (2026-12-02 is a Wednesday); claims 2 and 5: year 2026 added |
| B | `@1` | 85.4 | 604 / 580 | 5 / 0 | 1 | **yes** | yes | none (v1 leaves dates alone) |
| C | `@2` | 76.9 | 694 / 623 | 5 / 0 | 1 | **yes** | yes | claim 5: "in December" (no year) |
| D | `@1` | 77.8 | 605 / 605 | 5 / 0 | 1 | **yes** | yes | none |
| E | `@2` | 76.9 | 699 / 655 | 5 / 0 | 1 | no | no | claim 1: "on Tuesday, **2026-12-02**"; claims 2 and 5: year 2026 added |

(An attempt with `--prompt-version 3` correctly reported "unknown version 3": that version did not exist yet.)

What the data supports (small samples: 3 runs of `@2`, 2 of `@1`):

- **The re-anchoring mystery is solved.** In every re-anchored run (B, C, D) the model's quote was the right sentence but with a corrupted number: it wrote `by 2:25 basis points` instead of `by 25 basis points`. A 4B model mis-copying a figure inside a quote. The anchoring from Step 4.2 recovered the real sentence and the claim text was right. `@1` hit this in 2 of 2 runs, `@2` in 1 of 3. This is exactly why the number check works on the quoted article text, not on the model's quote.
- `number_not_in_quote` fired 0 times in 5 runs: no distorted number appeared this time (it appeared once in 4 runs earlier on the same day).
- `@2` resolved the pronoun in 2 of 3 runs; `@1` never did (0 of 2).
- **`@2` introduced a new defect:** told to convert relative dates, it wrote "on Tuesday, 2026-12-02" in 2 of 3 runs. That date is a Wednesday, and the model cannot know which Tuesday the article meant. It also added a year the article never stated ("October 2026", "December 2026") in all 3 runs. The number check ignores dates by design, so nothing caught this. Step 4.4 adds a weekday/date consistency check and prompt `@3` (keeps weekdays and relative dates as written).
- Speed: 76.9 to 110.2 s for about 600 to 700 output tokens (6.1 to 8.5 tokens/s). `@2` is no slower than `@1` in a meaningful way (run A at 110 s looks like noise, e.g. model reload).
- Not yet measured: `@3`, `gemma3:4b`, RAM, real articles.

**Step 4.4 prompt `@3`, first live run (2026-12-04; `qwen3:4b`, synthetic sample, owner's machine): 1 run only, no conclusions yet.** 92.3 s, 757 / 561 tokens (about 6.1 tokens/s), 5 kept / 0 dropped, 1 non-verifiable. Weekdays kept as written ("on Tuesday"; no invented dates or years, `date_inconsistent` did not fire). The pronoun in claim 4 was resolved (the claim equals the verbatim quote). The model again corrupted a number inside its quote ("2:25 basis points"; re-anchored correctly, claim text correct). Flaw: claim 5 ("The committee will meet again in December and is expected to hold rates steady") merged a scheduled event with a forecast and was typed `event` / verifiable; `@1` and `@2` runs split or typed it differently. The same day's `try_fetch get https://example.com/` confirmed the fetch gateway works on the real network.

**To do:** (1) run `python -m meridian.cli.try_extractor extract --verbose` 3 to 5 times with the Step 4.4 code (default prompt `claim_extract@3`) and record per run: wall time, claims kept/dropped, drop reasons (especially `number_not_in_quote` and `date_inconsistent`), re-anchored details, pronouns left in claim texts, and whether weekdays were kept as written. (2) Repeat with `gemma3:4b` (non-thinking; if Ollama rejects `think`, remove that line from `config/models.yaml`). (3) Note RAM in Task Manager while the model is loaded.

## Results table

| Date | Model (exact tag) | Quantization | `ping` tokens/s (run 2-3) | `ping` repairs | `extract` wall time (s) | Claims kept / dropped | Invented claims dropped | Repairs needed (5 runs) | RAM while loaded | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | qwen3:4b | (not recorded) | ~6.7 (single run) | 0 | 81.3 (1 run) | 4 / 1 | n/a (1 dropped, not inspected) | 0 (1 run) | (not recorded) | `think: false`; headline claim lost before Step 4.2 |
| 2026-12-02 | qwen3:4b | (not recorded) | 6.3 to 7.7 (extract, 4 runs, includes everything) | not measured | 77.4 to 95.6 (4 runs) | 5 / 0 in every run | 0 dropped; 1 of 4 runs had a distorted number in an accepted claim | 0 (4 runs) | (not recorded) | prompt v1, Step 4.2 code; 1 re-anchored claim per run (cause unknown); pronoun left in a claim in 3 of 4 runs |
| 2026-12-02 (later) | qwen3:4b | (not recorded) | 6.1 to 8.5 (extract, 5 runs, prompts @1 and @2) | not measured | 76.9 to 110.2 (5 runs) | 5 / 0 in every run | 0 dropped; number check fired 0 times | 0 (5 runs) | (not recorded) | @1: quote number corrupted ("2:25") in 2 of 2; @2: wrong weekday/date in 2 of 3, year added in 3 of 3, pronoun fixed in 2 of 3 |
| 2026-12-04 | qwen3:4b | (not recorded) | 6.1 (extract, 1 run, prompt @3) | not measured | 92.3 (1 run) | 5 / 0 | 0 dropped | 0 (1 run) | (not recorded) | @3: weekdays kept, pronoun fixed, quote number corrupted ("2:25") and re-anchored; claim 5 merges event and forecast |
| | | | | | | | | | | |

## What to look at

- **Repairs and schema_invalid failures:** a model that needs repairs on most runs is too weak for
  structured extraction; try a larger model, `think: false`, or `json_mode: json`.
- **Dropped "quote_not_in_article":** the model is paraphrasing quotes instead of copying them;
  count it per run. High numbers mean the prompt or model needs work.
- **Wall time:** on CPU-only machines extraction of one article can take minutes. If it exceeds
  `timeout_s` (default 300 s) raise it in `config/models.yaml` or use a smaller model.
- **Decision rule for the dev profile:** keep local models for cheap/high-volume roles only when
  repairs are rare and wall time is acceptable; otherwise route heavy roles to a hosted provider.
