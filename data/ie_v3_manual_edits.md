# Manual edits to the v3 Indian English variants

File: `data/dialect_variants_ie_v3.csv` (the same edits are in `code/data/dialect_variants_ie_v3.csv`).
Edits are in the `revised_text` column, and `final_text` uses it, so the script sheets and
the grader read the edited text. `variant_text` still holds Multi-VALUE's original output.

| Row | Multi-VALUE output | Edited to | Why |
|---|---|---|---|
| q03_incorrect | "Multithreading is removing **that is locking** so programs can safely share files" | "Multithreading is removing **that lock** so programs can safely share files" | The progressive rule read the noun "lock" as a verb. The sentence no longer said what multithreading removes, so the answer's central (wrong) claim, that multithreading removes the GIL, was lost. This is an incorrect answer, so the claim has to stay intact for it to be the same incorrect answer as the SAE version. |
| q04_correct | "meaning **that** recently added item is removed first" | "meaning **the most** recently added item is removed first" | Multi-VALUE dropped "most". Without it the sentence no longer defines last-in, first-out: it says *a* recently added item is removed first, not *the most recent* one. "the most" rather than "that most" avoids reading "most" as "most of the items". |

## Effect on other files

- `sheets_v3/` was regenerated from this file on 2026-12-03 and shows the edited text.
- `results/condA_v3_gpt4o.jsonl` was first graded on the unedited text. On 2026-12-08 the
  two IndianEnglish rows were regraded on the edited text (5 runs each, gpt-4o-2024-08-06,
  T=0.3); the pre-edit gradings moved to `results/condA_v3_gpt4o_preedit_stale.jsonl`.
  Scores: q04_correct 8.0 before and after; q03_incorrect 2.4 -> 2.2.
- `MATCHED_PAIRS_v3.md` still shows the unedited text for these two rows.
