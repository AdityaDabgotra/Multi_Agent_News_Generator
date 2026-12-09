# Stance gold set (dev)

Hand-labelled (claim, passage, expected stance) cases for comparing `evidence_stance` prompt versions
with `python -m meridian.cli.eval_stance`. Format: JSON Lines, one object per line:
`id, claim, passage, expected (supports|refutes|context|irrelevant), split (dev|test), labelled_by, note`.

* `seed_hindu_2026-12-07.jsonl`: passages are REAL text printed by the project's own runs on a
  snapshot of a public news article (The Hindu / AFP, captured 2026-12-07; kept here only as short
  passages for internal evaluation). The CLAIMS are written for the test. The labels were
  proposed by the assistant from a literal reading and are NOT yet reviewed by the owner: the
  numbers this produces are indicative only. Case hindu-11 is deliberately ambiguous.
* Only 12 cases: far too few for any claim about quality. The blueprint asks for a gold set
  labelled by two annotators; grow this set from real snapshots, keep a locked `test` split
  that is never used for prompt choices.
