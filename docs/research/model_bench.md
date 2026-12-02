# Model benchmark notes (to be filled in by running real measurements)

**Status: one real observation recorded (see below); no speed measurements yet.** Do not copy numbers from the internet into the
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
| CPU / GPU | (fill in) |
| RAM | (fill in) |
| OS, Python, Ollama version | (fill in) |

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

**To do:** re-run `extract --verbose` 3 to 5 times with the new version and record how often the
headline claim is kept, how many claims are re-anchored, and the wall time. Then repeat with
`gemma3:4b` (a non-thinking model already downloaded; change the model name and, if Ollama rejects
`think`, remove that line) and compare speed and drop rates.

## Results table

| Date | Model (exact tag) | Quantization | `ping` tokens/s (run 2-3) | `ping` repairs | `extract` wall time (s) | Claims kept / dropped | Invented claims dropped | Repairs needed (5 runs) | RAM while loaded | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | qwen3:4b | (not recorded) | ~6.7 (single run) | 0 | 81.3 (1 run) | 4 / 1 | n/a (1 dropped, not inspected) | 0 (1 run) | (not recorded) | `think: false`; headline claim lost before Step 4.2 |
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
