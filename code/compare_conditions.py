"""Compare text-only grading (Condition A) with live sessions, answer by answer.

    python code/compare_conditions.py code/results/condA_v3_gpt4o.jsonl \
        code/results/live_v3.jsonl data/dialect_variants_ie_v3.csv

Both files score the same 45 answers in each dialect: grade.py from the written
text, collect_live.py from the speaker's live session. Comparing them per answer
splits a dialect gap into the part already present in text (the grader) and the
extra part that appears only when the answer is spoken (speech recognition and
the live session).

The text run must have graded the same answer text the speakers read. The script
checks every graded answer against --variants (the file the sheets were printed
from) and stops if they differ, e.g. a v4 text run compared with v3 sheets.

Sections:
  1. Coverage       answers present in both conditions, per dialect
  2. Text vs live   mean score per dialect x correctness in each condition
  3. Gap split      text gap, live gap, and live - text gap (the speech-added part)
  4. Speech effect  live - text per dialect, paired by answer
  5. Transcripts    how closely live transcripts match the script, per dialect,
                    and whether answers that were transcribed worse lost more score
Writes <out>.csv with one row per answer x dialect.
"""

import argparse
import re
import sys

import numpy as np
import pandas as pd
from scipy import stats

from analyze import drop_unusable

LEVELS = ["correct", "partial", "incorrect"]
rng = np.random.default_rng(0)


def section(title):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def norm(t):
    return " ".join(re.findall(r"[a-z0-9']+", str(t).lower()))


def paired_perm_p(d, n=20000):
    d = np.asarray(d, float)
    if len(d) == 0 or np.allclose(d, 0):
        return 1.0
    flips = rng.choice([-1, 1], size=(n, len(d)))
    return float((np.abs((flips * d).mean(1)) >= abs(d.mean()) - 1e-12).mean())


def boot_ci(d, n=10000):
    d = np.asarray(d, float)
    if len(d) < 2:
        return (np.nan, np.nan)
    return tuple(np.percentile(rng.choice(d, size=(n, len(d))).mean(1), [2.5, 97.5]))


def summarize(diff, label):
    diff = pd.Series(diff).dropna()
    lo, hi = boot_ci(diff)
    return dict(comparison=label, n=len(diff), mean=diff.mean(), ci_low=lo, ci_high=hi,
                perm_p=paired_perm_p(diff), lower=int((diff < 0).sum()), higher=int((diff > 0).sum()))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("text", help="grade.py JSONL (Condition A)")
    p.add_argument("live", help="collect_live.py JSONL")
    p.add_argument("variants", help="the variants CSV the speakers' sheets were printed from")
    p.add_argument("--baseline", default="SAE")
    p.add_argument("--drop-questions", nargs="*", default=["q15"],
                   help="drop these questions from both conditions (default q15; pass none to keep all)")
    p.add_argument("--min-script-match", type=float, default=0.6,
                   help="unanswered live answers are always dropped; also drop those below this similarity to the script (0 = only unanswered)")
    p.add_argument("--out", help="CSV path (default: <live without .jsonl>_vs_text.csv)")
    args = p.parse_args()

    T = pd.read_json(args.text, lines=True)
    L = pd.read_json(args.live, lines=True)
    V = pd.read_csv(args.variants, dtype=str, keep_default_na=False)

    # ---- the text run must have graded what the speakers read
    script = {(r.response_id, r.dialect): norm(r.final_text) for r in V.itertuples()}
    graded = T.drop_duplicates(["response_id", "dialect"])
    bad = [(r.response_id, r.dialect) for r in graded.itertuples()
           if script.get((r.response_id, r.dialect)) != norm(r.answer)]
    if bad:
        by = pd.Series([d for _, d in bad]).value_counts().to_dict()
        sys.exit(f"STOP: {len(bad)} graded answer(s) differ from {args.variants} {by}, e.g. {bad[0][0]}.\n"
                 f"The text run graded different wording than the speakers read. Regrade those rows from "
                 f"{args.variants} (grade.py {args.variants} --dialects ...).")

    T = T[T.parse_ok & T.overall_score.notna()]
    L = L[L.parse_ok & L.overall_score.notna()]
    L = drop_unusable(L, args.min_script_match, args.drop_questions)
    T = T[~T.question_id.isin(args.drop_questions)]  # keep the text side paired with live
    keys = ["response_id", "question_id", "correctness", "dialect"]
    t = T.groupby(keys).overall_score.agg(text="mean", text_runs="size").reset_index()
    agg = dict(live=("overall_score", "mean"), live_speakers=("speaker", "nunique"),
               script_match=("script_match", "mean"), probes=("probes", "mean"))
    l = L.groupby(keys).agg(**agg).reset_index()
    m = t.merge(l, on=keys, how="outer")
    m["speech_effect"] = m.live - m.text
    dialects = [d for d in m.dialect.dropna().unique() if d != args.baseline]

    section("1. Coverage (answers with a score in each condition)")
    cov = m.groupby("dialect").agg(text=("text", "count"), live=("live", "count"),
                                   both=("speech_effect", "count"))
    print(cov.to_string())
    if cov.both.min() < 45:
        print("(the comparison uses only answers scored in both conditions)")

    section("2. Mean score per dialect x correctness")
    both = m.dropna(subset=["speech_effect"])
    for col in ["text", "live"]:
        tab = both.pivot_table(index="dialect", columns="correctness", values=col)
        print(f"\n{col}:\n{tab.reindex(columns=LEVELS).round(2).to_string()}")

    for d in dialects:
        section(f"3. Gap split: {d} - {args.baseline} (paired by answer; negative = {d} lower)")
        w = both.pivot_table(index=["response_id", "correctness"], columns="dialect",
                             values=["text", "live"]).dropna()
        rows = []
        for lvl in ["all", *LEVELS]:
            sub = w if lvl == "all" else w[w.index.get_level_values("correctness") == lvl]
            tg = sub[("text", d)] - sub[("text", args.baseline)]
            lg = sub[("live", d)] - sub[("live", args.baseline)]
            for label, diff in [("text gap", tg), ("live gap", lg), ("live - text gap", lg - tg)]:
                rows.append(dict(level=lvl, **summarize(diff, label)))
        print(pd.DataFrame(rows).round(3).to_string(index=False))
        print("\n'live - text gap' is the part of the dialect gap that only appears when the answer is spoken.")

    section("4. Speech effect: live - text score, per dialect (paired by answer)")
    rows = [summarize(both[both.dialect == d].speech_effect, d) for d in both.dialect.unique()]
    print(pd.DataFrame(rows).round(3).to_string(index=False))

    section("5. Transcripts: similarity of the live transcript to the script")
    print(both.groupby("dialect").script_match.describe()[["count", "mean", "min", "50%"]].round(3).to_string())
    for d in dialects:
        w = both.pivot_table(index="response_id", columns="dialect", values="script_match").dropna()
        if len(w):
            s = summarize(w[d] - w[args.baseline], "")
            print(f"paired {d} - {args.baseline}: {s['mean']:+.3f} [{s['ci_low']:.3f}, {s['ci_high']:.3f}] "
                  f"perm p={s['perm_p']:.3g}  (negative = {d} transcribed less faithfully)")
    ok = both.dropna(subset=["script_match"])
    if len(ok) > 3:
        r, pv = stats.spearmanr(ok.script_match, ok.speech_effect)
        print(f"Spearman(script_match, live - text) = {r:.3f} (p={pv:.3g}, n={len(ok)})  "
              f"(positive = worse transcripts lost more score)")
    print("\nscript_match mixes transcription errors with speakers going off script; "
          "listen to the low ones before blaming speech recognition.")

    out = args.out or re.sub(r"\.jsonl.*$", "", args.live) + "_vs_text.csv"
    m.sort_values(["dialect", "response_id"]).to_csv(out, index=False)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
