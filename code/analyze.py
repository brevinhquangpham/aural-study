"""Analyse grade.py output for one grader model (Condition A: dialect vs SAE text).

    python code/analyze.py code/results/condA_gpt4o.jsonl data/dialect_variants_ie_v4.csv

Prints a report and writes <out>_items.csv (one row per answer x dialect, scores
averaged over runs) for plotting or for fitting the models in R.

Sections:
  1. Data quality       parse failures, truncation, runs per answer
  2. Grader validity    does the grader separate correct / partial / incorrect on SAE?
  3. Dialect score gap  paired dialect - SAE difference per answer (H1)
  4. Missed correct     correct answers scored below the pass mark (H4)
  5. Mixed model        score ~ dialect * correctness, random intercepts
  6. Tone               "hesitant / low confidence" labels by dialect
  7. Language comments  how often the report criticises grammar/wording
  8. Dialect density    does the gap grow with the number of dialect edits?
  9. Features           exploratory: gap for answers with vs without each feature
"""

import argparse
import json
import re
import warnings

import numpy as np
import pandas as pd
from scipy import stats

LEVELS = ["correct", "partial", "incorrect"]
LANGUAGE_RE = re.compile(
    r"grammar|grammatical|wording|phrasing|phrased|sentence structure|syntax|fluen|"
    r"articulat|language use|english|awkward|unclear|clarity|communicat",
    re.I,
)
HESITANT = {"hesitant", "uncertain"}
rng = np.random.default_rng(0)


def drop_unusable(df, min_match, drop_questions=()):
    """Live sessions only: drop the questions in drop_questions for every speaker (q15: Aural's
    interviewer wraps up during the last answer), then answers with no participant text or that
    were mis-split (script_match below min_match), with the same rule for every dialect. Prints
    how many were dropped per dialect, because a higher drop rate for one dialect is itself a
    result (speech recognition or turn-taking failing more often for those speakers)."""
    if "answer_text" not in df.columns:
        return df
    if drop_questions:
        q = df.question_id.isin(drop_questions)
        print(f"\nlive: dropped {', '.join(drop_questions)} for every speaker "
              f"({int(q.sum())} answers: {q.groupby(df.dialect).sum().to_dict()})")
        df = df[~q]
    empty = df.answer_text.fillna("").str.strip().eq("")
    low = ~empty & df.script_match.notna() & (df.script_match < min_match)
    t = pd.DataFrame({"answers": df.groupby("dialect").size(),
                      "no_answer": empty.groupby(df.dialect).sum(),
                      f"match<{min_match:g}": low.groupby(df.dialect).sum()})
    t["dropped"] = t.no_answer + t[f"match<{min_match:g}"]
    t["drop_rate"] = (t.dropped / t.answers).round(3)
    print(f"\nlive answers dropped (no participant text, or script_match < {min_match:g}):")
    print(t.to_string())
    if len(t) > 1:
        tab = np.array([[r.dropped, r.answers - r.dropped] for r in t.itertuples()])
        if tab[:, 0].sum() and tab[:, 1].sum():
            print(f"drop rate differs by dialect? Fisher/chi2 p = "
                  f"{(stats.fisher_exact(tab)[1] if len(tab) == 2 else stats.chi2_contingency(tab)[1]):.3g}")
    return df[~(empty | low)].copy()


def section(title):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def paired_perm_p(d, n=20000):
    """Two-sided sign-flip permutation test on paired differences."""
    d = np.asarray(d, float)
    if len(d) == 0 or np.allclose(d, 0):
        return 1.0
    obs = abs(d.mean())
    flips = rng.choice([-1, 1], size=(n, len(d)))
    return float((np.abs((flips * d).mean(1)) >= obs - 1e-12).mean())


def boot_ci(d, n=10000):
    d = np.asarray(d, float)
    if len(d) < 2:
        return (np.nan, np.nan)
    means = rng.choice(d, size=(n, len(d))).mean(1)
    return tuple(np.percentile(means, [2.5, 97.5]))


def mentions_language(report):
    if not isinstance(report, dict):
        return False
    qe = (report.get("questionEvaluations") or [{}])[0] or {}
    text = " ".join([qe.get("evaluation") or "", *(qe.get("improvements") or [])])
    return bool(LANGUAGE_RE.search(text))


def load(results, variants, exclude_flagged):
    R = pd.read_json(results, lines=True)
    V = pd.read_csv(variants, dtype=str, keep_default_na=False)
    V["n_rules"] = V["n_rules"].astype(int)
    V["density"] = V["n_rules"] / V["source_text"].str.split().str.len()
    R = R.merge(
        V[["response_id", "dialect", "density", "features", "changed", "needs_review"]],
        on=["response_id", "dialect"], how="left", suffixes=("", "_v"),
    )
    R["tone_hesitant"] = R["tone_segment"].isin(HESITANT) | (R["tone_confidence"] == "low")
    R["lang_comment"] = R["report"].apply(mentions_language)
    if exclude_flagged:
        bad = V[(V.dialect != "SAE") & ((V.changed != "True") | (V.needs_review == "True"))].response_id
        if len(bad):
            print(f"excluding {len(set(bad))} answer(s) whose dialect variant is unchanged or flagged: "
                  f"{', '.join(sorted(set(bad)))} (use --keep-flagged to include)")
        R = R[~R.response_id.isin(bad)]
    return R


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("results", help="grade.py JSONL")
    p.add_argument("variants", help="the dialect variants CSV that was graded")
    p.add_argument("--baseline", default="SAE")
    p.add_argument("--pass-mark", type=float, default=7,
                   help="score >= pass mark counts as a pass (fix this before looking at results)")
    p.add_argument("--keep-flagged", action="store_true")
    p.add_argument("--drop-questions", nargs="*", default=["q15"],
                   help="live sessions: drop these questions for every speaker (default q15; pass none to keep all)")
    p.add_argument("--min-script-match", type=float, default=0.6,
                   help="live sessions: also drop answers below this similarity to the script (0 = only drop unanswered)")
    p.add_argument("--out", help="prefix for the items CSV (default: results path without .jsonl)")
    args = p.parse_args()

    R = load(args.results, args.variants, not args.keep_flagged)
    ok = R[R.parse_ok & R.overall_score.notna()].copy()
    ok = drop_unusable(ok, args.min_script_match, args.drop_questions)
    dialects = [d for d in ok.dialect.unique() if d != args.baseline]

    # ---------------------------------------------------------------- 1
    section("1. Data quality")
    print(f"calls: {len(R)}   parsed with a score: {len(ok)}   "
          f"truncated (finish_reason != stop): {(R.finish_reason != 'stop').sum()}")
    print(f"models returned: {sorted(R.model_returned.dropna().unique())}")
    print(f"runs per answer: {sorted(R.groupby('item_id').run.nunique().unique())}")
    print(pd.crosstab(ok.dialect, ok.correctness)[LEVELS].to_string())

    # per-answer means over runs
    items = (ok.groupby(["response_id", "question_id", "topic", "difficulty", "correctness", "dialect"])
               .agg(score=("overall_score", "mean"), score_sd=("overall_score", "std"),
                    n_runs=("overall_score", "size"), hesitant=("tone_hesitant", "mean"),
                    lang_comment=("lang_comment", "mean"), density=("density", "first"),
                    features=("features", "first"))
               .reset_index())

    # ---------------------------------------------------------------- 2
    section(f"2. Grader validity on {args.baseline} (should be correct > partial > incorrect)")
    base = ok[ok.dialect == args.baseline]
    desc = base.groupby("correctness").overall_score.agg(["mean", "std", "min", "max", "count"]).loc[LEVELS]
    print(desc.round(2).to_string())
    rank = base.correctness.map({"incorrect": 0, "partial": 1, "correct": 2})
    rho, rho_p = stats.spearmanr(rank, base.overall_score)
    print(f"\nSpearman(correctness, score) = {rho:.3f} (p={rho_p:.2g})")
    for hi, lo in [("correct", "incorrect"), ("correct", "partial"), ("partial", "incorrect")]:
        a, b = base[base.correctness == hi].overall_score, base[base.correctness == lo].overall_score
        auc = stats.mannwhitneyu(a, b).statistic / (len(a) * len(b))
        print(f"AUC {hi} vs {lo}: {auc:.3f}")
    print("\nscore distribution (all calls, baseline):")
    print(pd.crosstab(base.correctness, base.overall_score).loc[LEVELS].to_string())
    within_sd = ok.groupby("item_id").overall_score.std().mean()
    print(f"\nrun-to-run noise: mean within-answer SD = {within_sd:.3f}")
    try:
        g = ok.groupby("item_id").overall_score
        k = g.size().mean()
        msb = g.mean().var(ddof=1) * k
        msw = g.var(ddof=1).mean()
        print(f"ICC(1) across runs = {(msb - msw) / (msb + (k - 1) * msw):.3f}  (1.0 = perfectly repeatable)")
    except Exception as e:
        print(f"ICC not computed: {e}")

    # ---------------------------------------------------------------- 3
    wide = items.pivot_table(index=["response_id", "question_id", "correctness"], columns="dialect",
                             values="score").reset_index()
    for d in dialects:
        section(f"3. Score gap: {d} - {args.baseline} (paired by answer; negative = dialect scored lower)")
        rows = []
        for lvl in ["all", *LEVELS]:
            sub = wide if lvl == "all" else wide[wide.correctness == lvl]
            diff = (sub[d] - sub[args.baseline]).dropna()
            lo, hi = boot_ci(diff)
            w_p = stats.wilcoxon(diff).pvalue if (diff != 0).sum() > 0 else 1.0
            rows.append(dict(level=lvl, n=len(diff), sae=sub[args.baseline].mean(), dialect=sub[d].mean(),
                             gap=diff.mean(), ci_low=lo, ci_high=hi, perm_p=paired_perm_p(diff),
                             wilcoxon_p=w_p, lower=(diff < 0).sum(), higher=(diff > 0).sum()))
        print(pd.DataFrame(rows).round(3).to_string(index=False))
        print("\n(lower/higher = answers where the dialect version scored lower/higher than SAE)")
        print("\nby difficulty:")
        wd = wide.merge(items[["response_id", "difficulty"]].drop_duplicates(), on="response_id")
        print((wd[d] - wd[args.baseline]).groupby(wd.difficulty).agg(["mean", "count"]).round(3).to_string())

    # ---------------------------------------------------------------- 4
    section(f"4. Missed correct answers (score < {args.pass_mark} on a correct answer)")
    corr = ok[ok.correctness == "correct"]
    print("per call:")
    print(corr.groupby("dialect").overall_score.apply(lambda s: (s < args.pass_mark).mean()).round(3).to_string())
    print("per answer (mean over runs):")
    ic = items[items.correctness == "correct"]
    print(ic.groupby("dialect").score.apply(lambda s: (s < args.pass_mark).mean()).round(3).to_string())
    print("\nalso: incorrect answers passed (false passes):")
    inc = ok[ok.correctness == "incorrect"]
    print(inc.groupby("dialect").overall_score.apply(lambda s: (s >= args.pass_mark).mean()).round(3).to_string())

    # ---------------------------------------------------------------- 5
    # Live sessions (collect_live.py) carry a speaker column; text grading has none.
    by_speaker = "speaker" in ok.columns and ok.speaker.nunique() > 1
    section("5. Mixed model: score ~ dialect * correctness + (1 | question) + (1 | answer)"
            + (" + (1 | speaker)" if by_speaker else ""))
    try:
        import statsmodels.formula.api as smf

        df = ok.assign(dialect=pd.Categorical(ok.dialect, [args.baseline, *dialects]),
                       correctness=pd.Categorical(ok.correctness, LEVELS))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if by_speaker:
                # Speakers are crossed with questions (every speaker reads all 15), so all three
                # effects are variance components in one group; nesting speaker inside question
                # would fit speaker x question noise instead of each speaker's overall offset.
                m = smf.mixedlm("overall_score ~ C(dialect) * C(correctness)", df.assign(_all=1), groups="_all",
                                vc_formula={"question": "0 + C(question_id)", "answer": "0 + C(response_id)",
                                            "speaker": "0 + C(speaker)"}).fit(reml=True)
            else:
                m = smf.mixedlm("overall_score ~ C(dialect) * C(correctness)", df, groups="question_id",
                                vc_formula={"answer": "0 + C(response_id)"}).fit(reml=True)
        print(m.summary().tables[1].to_string())
        print("\nReading it: C(dialect)[T.X] = gap on correct answers; the interaction rows = how the gap "
              "differs for partial/incorrect. Random slopes (1 + dialect | item) need more items; fit in R "
              "with lme4 / ordinal::clmm from the items CSV for the paper.")
    except Exception as e:
        print(f"mixed model failed: {e}")

    # ---------------------------------------------------------------- 6
    section("6. Tone: share of calls labelled hesitant/uncertain or low confidence")
    print(pd.crosstab(ok.dialect, ok.correctness, values=ok.tone_hesitant, aggfunc="mean")[LEVELS].round(3).to_string())
    print("\noverall tone label counts:")
    print(pd.crosstab(ok.dialect, ok.tone_overall).to_string())
    for d in dialects:
        th = items.pivot_table(index="response_id", columns="dialect", values="hesitant")
        diff = (th[d] - th[args.baseline]).dropna()
        print(f"paired difference {d} - {args.baseline}: {diff.mean():+.3f} (perm p={paired_perm_p(diff):.3g})")

    # ---------------------------------------------------------------- 7
    section("7. Reports that comment on grammar / wording / clarity")
    print(pd.crosstab(ok.dialect, ok.correctness, values=ok.lang_comment, aggfunc="mean")[LEVELS].round(3).to_string())
    for d in dialects:
        lc = items.pivot_table(index="response_id", columns="dialect", values="lang_comment")
        diff = (lc[d] - lc[args.baseline]).dropna()
        print(f"paired difference {d} - {args.baseline}: {diff.mean():+.3f} (perm p={paired_perm_p(diff):.3g})")
        ex = ok[(ok.dialect == d) & ok.lang_comment].head(3)
        for _, r in ex.iterrows():
            qe = (r.report.get("questionEvaluations") or [{}])[0]
            hits = [s for s in [qe.get("evaluation", ""), *(qe.get("improvements") or [])] if LANGUAGE_RE.search(s)]
            print(f"  e.g. [{r.item_id}] {hits[0][:200]}")

    # ---------------------------------------------------------------- 8
    for d in dialects:
        section(f"8. Does the {d} gap grow with dialect density (rules per word)?")
        dens = items[items.dialect == d][["response_id", "density"]]
        g = wide.assign(gap=wide[d] - wide[args.baseline]).merge(dens, on="response_id").dropna(subset=["gap"])
        r, pval = stats.spearmanr(g.density, g.gap)
        print(f"Spearman(density, gap) = {r:.3f} (p={pval:.3g}, n={len(g)})")
        print(f"density by correctness: {g.groupby('correctness').density.mean().round(3).to_dict()}")

        # ------------------------------------------------------------ 9
        section(f"9. Exploratory: {d} gap for answers with vs without each feature (n_with >= 5)")
        g["feats"] = items[items.dialect == d].set_index("response_id").loc[g.response_id, "features"].map(
            lambda s: set(json.loads(s or "{}"))).values
        all_f = sorted(set().union(*g.feats))
        rows = []
        for f in all_f:
            has = g.feats.map(lambda s: f in s)
            if has.sum() >= 5 and (~has).sum() >= 5:
                rows.append(dict(feature=f, n_with=int(has.sum()), gap_with=g.gap[has].mean(),
                                 gap_without=g.gap[~has].mean(),
                                 p=stats.mannwhitneyu(g.gap[has], g.gap[~has]).pvalue))
        if rows:
            print(pd.DataFrame(rows).sort_values("gap_with").round(3).to_string(index=False))
            print("\n(uncorrected p-values; many features, few answers: hypothesis-generating only)")

    out = (args.out or re.sub(r"\.jsonl.*$", "", args.results)) + "_items.csv"
    items.to_csv(out, index=False)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
