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

## Results (one row per model and run date)

| Date | Model (exact tag) | Quantization | `ping` tokens/s (run 2-3) | `ping` repairs | `extract` wall time (s) | Claims kept / dropped | Invented claims dropped | Repairs needed (5 runs) | RAM while loaded | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | |

## Real observations so far

| Date | Model | Setting | What happened | Cause |
|---|---|---|---|---|
| 2026-12-01 | `qwen3:4b` (as pulled by the owner, Windows) | defaults (`json_mode: schema`, `think` not set, ping `max_tokens` 50) | `ping` failed: `schema_invalid` after 2 repair attempts. The model's raw output was not shown at the time | **Not confirmed.** Leading hypothesis: Qwen3 is a reasoning model and spent the 50-token budget on hidden thinking, leaving an empty answer. Fixes shipped: ping budget raised to 512, `think: false` in the default config, the CLI now prints the model's last raw output, and `diagnose` tests the setting combinations. Re-run `ping` and `diagnose` and record what they show. |

## What to look at

- **Repairs and schema_invalid failures:** a model that needs repairs on most runs is too weak for
  structured extraction; try a larger model, `think: false`, or `json_mode: json`.
- **Dropped "quote_not_in_article":** the model is paraphrasing quotes instead of copying them;
  count it per run. High numbers mean the prompt or model needs work.
- **Wall time:** on CPU-only machines extraction of one article can take minutes. If it exceeds
  `timeout_s` (default 300 s) raise it in `config/models.yaml` or use a smaller model.
- **Decision rule for the dev profile:** keep local models for cheap/high-volume roles only when
  repairs are rare and wall time is acceptable; otherwise route heavy roles to a hosted provider.
