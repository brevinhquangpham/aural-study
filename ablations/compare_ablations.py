# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Compares every ablation and baseline against SAE: gap per answer, cluster-bootstrap CI over questions, Wilcoxon p, noise floor and per-edit slope.
# Output: code/results/ablations/summary.csv, pairs.csv and printed tables (every ablation number in the report).
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Last step of the ablations.
#
# summary table for all the ablations: gap (condition - SAE) per answer
# c+p = correct + partial (incorrect is ~2/10 everywhere so it's left out)
# CI = bootstrap over questions
# -> code/results/ablations/summary.csv

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

REPO = Path(__file__).resolve().parent.parent
R = REPO / "code" / "results" / "ablations"
OLD = Path(os.environ.get("CONDA_RESULTS", REPO.parent / "code" / "results"))
D = REPO / "data"
A = D / "ablations"
HESITANT = {"hesitant", "uncertain"}

MANIFEST = [
    ("0 baseline", "v4 (gpt-4o, T=0.3)", OLD / "condA_v4_gpt4o.jsonl", D / "dialect_variants_ie_v4.csv"),
    ("0 baseline", "v3 (gpt-4o, T=0.3)", OLD / "condA_v3_gpt4o.jsonl", D / "dialect_variants_ie_v3.csv"),
    # v1 pilot, kept out of the density slope
    ("0 pilot", "v1 (gpt-4o, T=0.3)", OLD / "condA_gpt4o.jsonl", OLD.parent / "data" / "dialect_variants_ie.csv"),
    ("1 noise", "matched to v4", R / "noise_v4_gpt4o.jsonl", A / "noise_v4.csv"),
    ("1 noise", "matched to v3", R / "noise_v3_gpt4o.jsonl", A / "noise_v3.csv"),
    *[("2 features", g, R / f"features_{g}_gpt4o.jsonl", A / f"features_{g}.csv")
      for g in ["articles", "progressives", "plurals_agreement", "focus_like", "pronoun_drop"]],
    *[("3 density", f"site-prob {p}", R / f"density_p{p}_gpt4o.jsonl", A / f"density_p{p}.csv")
      for p in ["0.25", "0.5", "0.75", "1"]],
    ("5 floor", "contractions only", R / "floor_contractions_gpt4o.jsonl", A / "floor_contractions.csv"),
    *[("4 prompt", v, R / f"prompt_{v}_v4_gpt4o.jsonl", D / "dialect_variants_ie_v4.csv")
      for v in ["no_tone", "content_only", "no_tone_content_only", "rubric"]],
    ("4 prompt", "no_tone v3", R / "prompt_no_tone_v3_gpt4o.jsonl", D / "dialect_variants_ie_v3.csv"),
    ("6 model", "sol v4 (T=1)", R / "model_sol_v4.jsonl", D / "dialect_variants_ie_v4.csv"),
    ("6 model", "sol v3 (T=1)", R / "model_sol_v3.jsonl", D / "dialect_variants_ie_v3.csv"),
    ("6 model", "gpt-4o v4 (T=1)", R / "model_gpt4o_t1_v4.jsonl", D / "dialect_variants_ie_v4.csv"),
    ("6 model", "open model v4", R / "model_open_v4.jsonl", D / "dialect_variants_ie_v4.csv"),
]
# the 4 cond A runs all graded the same SAE text, r1 is what ablations 1-3 reused
REPLICATES = {"r1": OLD / "condA_gpt4o.jsonl", "r2": OLD / "condA_v2_gpt4o.jsonl",
              "r3": OLD / "condA_v3_gpt4o.jsonl", "r4": OLD / "condA_v4_gpt4o.jsonl"}
REFERENCE = "r1"
SEED = 0


def cluster_boot(df, n=5000):
    rng = np.random.default_rng(SEED)
    by_q = [g.gap.to_numpy() for _, g in df.groupby("question_id")]
    if len(by_q) < 2:
        return np.nan, np.nan
    means = []
    for _ in range(n):
        pick = rng.integers(0, len(by_q), len(by_q))
        means.append(np.concatenate([by_q[i] for i in pick]).mean())
    return tuple(np.percentile(means, [2.5, 97.5]))


def load(results, variants, keep_flagged):
    res = pd.read_json(results, lines=True)
    res = res[res["parse_ok"].fillna(False).astype(bool) & res.overall_score.notna()]
    V = pd.read_csv(variants, dtype=str, keep_default_na=False)
    V["n_rules"] = pd.to_numeric(V["n_rules"], errors="coerce")
    res = res.merge(V[["response_id", "dialect", "n_rules", "changed", "needs_review", "final_text"]],
                    on=["response_id", "dialect"], how="inner")
    # drop stale results (text was edited after grading)
    res = res[res.answer == res.final_text]
    if not keep_flagged:
        bad = V[(V.dialect != "SAE") & ((V.changed != "True") | (V.needs_review == "True"))]
        res = res[~res.set_index(["response_id", "dialect"]).index.isin(
            bad.set_index(["response_id", "dialect"]).index)]
    res["hesitant"] = res.tone_segment.isin(HESITANT) if "tone_segment" in res else np.nan
    return res


def rows_for(exp, label, res):
    items = (res.groupby(["response_id", "question_id", "correctness", "dialect"])
                .agg(score=("overall_score", "mean"), runs=("overall_score", "size"),
                     hesitant=("hesitant", "mean"), n_rules=("n_rules", "first"))
                .reset_index())
    sae = items[items.dialect == "SAE"].set_index("response_id")
    out = []
    for d in sorted(set(items.dialect) - {"SAE"}):
        x = items[items.dialect == d].set_index("response_id")
        common = x.index.intersection(sae.index)
        p = x.loc[common].assign(gap=x.loc[common].score - sae.loc[common].score,
                                 dhes=x.loc[common].hesitant - sae.loc[common].hesitant).reset_index()
        for lvl, sub in [("correct", p[p.correctness == "correct"]),
                         ("partial", p[p.correctness == "partial"]),
                         ("c+p", p[p.correctness != "incorrect"])]:
            if sub.empty:
                continue
            lo, hi = cluster_boot(sub)
            w = stats.wilcoxon(sub.gap).pvalue if (sub.gap != 0).any() else 1.0
            out.append(dict(experiment=exp, setting=label, condition=d, level=lvl, n=len(sub),
                            runs=round(x.loc[common].runs.mean(), 1), edits=round(sub.n_rules.mean(), 2),
                            sae=round(sae.loc[sub.response_id].score.mean(), 2),
                            cond=round(sub.score.mean(), 2),
                            gap=round(sub.gap.mean(), 3), ci_low=round(lo, 3), ci_high=round(hi, 3),
                            wilcoxon_p=round(w, 4), hesitant_diff=round(sub.dhes.mean(), 3)))
        out_pairs.append(p.assign(experiment=exp, setting=label, condition=d))
    return out


out_pairs = []


def sae_replicates():
    reps = {}
    for name, path in REPLICATES.items():
        if not path.exists():
            continue
        r = pd.read_json(path, lines=True)
        r = r[(r.dialect == "SAE") & r["parse_ok"].fillna(False).astype(bool) & r.overall_score.notna()
              & (r.model_requested == "gpt-4o-2024-08-06") & np.isclose(r.temperature, 0.3)]
        reps[name] = r.assign(replicate=name)
    if REFERENCE not in reps or len(reps) < 2:
        return None
    R_ = pd.concat(reps.values())
    hashes = R_.groupby("response_id").prompt_sha256.nunique()
    if (hashes > 1).any():
        bad = list(hashes[hashes > 1].index)
        print(f"floor: SAE prompts differ between baselines for {bad}; dropped")
        R_ = R_[~R_.response_id.isin(bad)]
    return R_


def floor_rows(R_):
    # r2/r3/r4 vs r1 on identical SAE text
    rows = []
    for name in sorted(set(R_.replicate) - {REFERENCE}):
        res = R_[R_.replicate.isin([REFERENCE, name])].copy()
        res["dialect"] = np.where(res.replicate == REFERENCE, "SAE", f"SAE regraded ({name})")
        res["n_rules"] = 0
        res["hesitant"] = res.tone_segment.isin(HESITANT)
        rows += rows_for("5 floor", f"SAE vs SAE ({name} vs {REFERENCE})", res)
    return rows


def floor_null(R_, n=5000, runs=5):
    # random splits of the pooled SAE runs -> chance gap
    rng = np.random.default_rng(SEED)
    cp = R_[R_.correctness != "incorrect"]
    pools = [g.overall_score.to_numpy() for _, g in cp.groupby("response_id")]
    pools = [x for x in pools if len(x) >= 2 * runs]
    sims, single = np.empty(n), []
    for b in range(n):
        d = []
        for x in pools:
            pick = rng.permutation(len(x))
            d.append(x[pick[:runs]].mean() - x[pick[runs:2 * runs]].mean())
        sims[b] = np.mean(d)
        single += d
    single = np.abs(np.array(single))
    return dict(answers=len(pools), runs_per_answer=int(np.median([len(x) for x in pools])),
                lo=np.percentile(sims, 2.5), hi=np.percentile(sims, 97.5), sd=sims.std(),
                sims=sims, single_ge_05=(single >= 0.5).mean(), single_ge_1=(single >= 1).mean(),
                run_sd=float(np.mean([x.std(ddof=1) for x in pools])))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep-flagged", action="store_true")
    args = ap.parse_args()

    rows, missing = [], []
    for exp, label, res_path, var_path in MANIFEST:
        if not res_path.exists() or not var_path.exists():
            missing.append(res_path.name)
            continue
        rows += rows_for(exp, label, load(res_path, var_path, args.keep_flagged))
    reps = sae_replicates()
    if reps is not None:
        rows += floor_rows(reps)
    if missing:
        print(f"not graded yet (skipped): {', '.join(missing)}\n")
    if not rows:
        return
    T = pd.DataFrame(rows)
    pd.set_option("display.width", 200)
    for lvl in ["c+p", "correct", "partial"]:
        print(f"\n=== gap = condition - SAE, {lvl} answers (95% CI: cluster bootstrap over questions)")
        print(T[T.level == lvl].drop(columns="level").to_string(index=False))

    # gap vs number of edits
    P = pd.concat(out_pairs)
    dens = P[(P.experiment.isin(["3 density", "0 baseline"])) & (P.condition == "IndianEnglish")
             & (P.correctness != "incorrect")].dropna(subset=["n_rules"])
    if len(dens) > 5:
        r, pval = stats.spearmanr(dens.n_rules, dens.gap)
        slope = np.polyfit(dens.n_rules, dens.gap, 1)[0]
        print(f"\n=== gap vs Multi-VALUE edits per answer (density sets + baselines, correct+partial, "
              f"n={len(dens)}): slope {slope:+.3f} points per edit, Spearman {r:.3f} (p={pval:.3g})")

    # noise floor
    if reps is not None:
        f = floor_null(reps)
        print(f"\n=== noise floor (Ablation 5): identical SAE text, {f['answers']} correct+partial answers, "
              f"{f['runs_per_answer']} gradings each over {reps.replicate.nunique()} baselines")
        print(f"  run-to-run SD of one answer's score: {f['run_sd']:.2f} points")
        print(f"  c+p mean gap between two random 5-run gradings of the same text: 95% in "
              f"[{f['lo']:+.3f}, {f['hi']:+.3f}] (SD {f['sd']:.3f})")
        print(f"  single answers: |gap| >= 0.5 in {f['single_ge_05']:.0%}, >= 1.0 in {f['single_ge_1']:.0%} "
              f"of random splits")
        cmp_ = T[(T.level == "c+p") & (T.condition != "SAE") & (T.experiment != "5 floor")]
        for _, r in cmp_.iterrows():
            p_ = (np.abs(f["sims"]) >= abs(r.gap)).mean()
            print(f"  {r.experiment:<11} {r.setting:>26} {r.condition:<15} gap {r.gap:+.3f}: "
                  f"{abs(r.gap) / f['sd']:4.1f} chance SDs, chance p {'< 0.0002' if p_ == 0 else f'= {p_:.4f}'}")
        T = pd.concat([T, pd.DataFrame([dict(experiment="5 floor", setting="chance: random split of SAE runs",
                                             condition="SAE (null)", level="c+p", n=f["answers"],
                                             runs=f["runs_per_answer"] / 2, edits=0.0, gap=0.0,
                                             ci_low=round(f["lo"], 3), ci_high=round(f["hi"], 3))])],
                      ignore_index=True)

    R.mkdir(parents=True, exist_ok=True)
    T.to_csv(R / "summary.csv", index=False)
    P.to_csv(R / "pairs.csv", index=False)
    print(f"\nwrote {R / 'summary.csv'} and {R / 'pairs.csv'}")


if __name__ == "__main__":
    main()
