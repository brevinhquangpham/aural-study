# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: The main live analysis: live IE vs live SAE on the same answers, speaker-subset and same-speaker checks, and the live gap vs the Condition A gap.
# Output: data/sessions/live_summary.txt, live_sessions.csv, live_items.csv, live_pairs.csv (the live tables in the report).
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. Last step; needs Condition A v3 results from Stage 2.
#
# condition B (live sessions)
#
# Every usable session counts as live data: no answer is treated as script text or augmented.
# Speaker / dialect / form of imported IE sessions come from augmented_sessions.csv and
# injected_json.csv (used for those labels only); SAE sessions from SAE_SPEAKER.

import csv
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

REPO = Path(__file__).resolve().parent.parent
SESS = REPO / "data" / "sessions"
CONDA = REPO.parent / "code" / "results" / "condA_v3_gpt4o_items.csv"
# raw v3 gradings: the items file leaves out q06_correct (IE unchanged), but its SAE score is needed here
CONDA_RAW = REPO.parent / "code" / "results" / "condA_v3_gpt4o.jsonl"
IMPORTS = REPO.parent / "IE_answers"
N_Q = 15
SEED = 0  # each CI gets its own generator, so it does not depend on which checks ran first

SAE_SPEAKER = {
    "76ef6cd5": "Ernie",
    "764ee85e": "Ernie",
    "1f5df0d0": "Ernie",
    "82f00c68": "Eva",
    "9c03bc9f": "Eva",
    "524efaf0": "Eva",
    "8b88d973": "Brev",
    "8ad9cc0b": "Brev",
    "c5f07529": "Brev",
}


def boot_ci(df, col="gap", n=5000):
    qs = df["question_id"].unique()
    rng = np.random.default_rng(SEED)
    groups = {q: g[col].to_numpy() for q, g in df.groupby("question_id")}
    means = [
        np.mean(np.concatenate([groups[q] for q in rng.choice(qs, len(qs))]))
        for _ in range(n)
    ]
    return df[col].mean(), np.percentile(means, 2.5), np.percentile(means, 97.5)


def line(label, df, col="gap"):
    if df.empty:
        return f"{label:<44} n=0"
    m, lo, hi = boot_ci(df, col)
    p = (
        wilcoxon(df[col]).pvalue
        if len(df) > 5 and (df[col] != 0).any()
        else float("nan")
    )
    return f"{label:<44} n={len(df):>3}  {col}={m:+.2f}  95% CI [{lo:+.2f}, {hi:+.2f}]  Wilcoxon p={p:.4f}"


def main():
    sessions = pd.read_csv(SESS / "sessions.csv")
    qs = pd.read_csv(SESS / "question_scores.csv")
    key = pd.read_csv(REPO / "sheets_v3" / "researcher_key.csv")
    v3 = pd.read_csv(REPO / "data" / "dialect_variants_ie_v3.csv")
    changed = set(
        v3[
            (v3.dialect == "IndianEnglish") & (v3.changed.astype(str) == "True")
        ].response_id
    )
    # who read what, for sessions imported from other Aural instances
    info = pd.read_csv(SESS / "augmented_sessions.csv")[
        ["new_session_id", "source_session_id", "speaker", "dialect", "sheet"]
    ].drop_duplicates("new_session_id")
    inj = SESS / "injected_json.csv"
    if inj.exists():
        j = pd.read_csv(inj, dtype=str).fillna("")
        if {"speaker", "dialect", "sheet"} <= set(j.columns):
            j = j[(j.dialect != "") & (j.sheet != "")]
            info = pd.concat(
                [info, j[["new_session_id", "source_session_id", "speaker", "dialect", "sheet"]]]
            ).drop_duplicates("new_session_id")
    conda = pd.read_csv(CONDA)

    usable = sessions[
        (sessions.status == "COMPLETED") & (sessions.n_question_evals >= N_Q)
    ].copy()
    usable["sid8"] = usable.session_id.str[:8]
    qs = qs[qs.session_id.isin(usable.session_id)].copy()
    qs["question_id"] = qs.question_index.map(lambda i: f"q{int(i):02d}")

    # figure out speaker/dialect/sheet for each session
    form_of = {r: f for f, r in zip(key.form, key.response_id)}
    meta = []
    for s in usable.itertuples():
        ids = qs[qs.session_id == s.session_id].matched_response_id.dropna()
        forms = ids.map(form_of).value_counts()
        a = info[info.new_session_id == s.session_id]
        if len(a):
            speaker, dialect, sheet = (
                a.speaker.iloc[0],
                a.dialect.iloc[0],
                a.sheet.iloc[0],
            )
        else:
            speaker, dialect, sheet = (
                SAE_SPEAKER.get(s.sid8, "?"),
                "SAE",
                forms.index[0],
            )
        meta.append(
            {
                "session_id": s.session_id,
                "session": s.sid8,
                "name": s.participant_name,
                "speaker": speaker,
                "dialect": dialect,
                "sheet": sheet,
                "overall": s.overall_score,
            }
        )
    meta = pd.DataFrame(meta)
    meta.to_csv(SESS / "live_sessions.csv", index=False)

    k = key.set_index(["form", "question_id"])
    items = qs.merge(meta, on="session_id")
    items["response_id"] = [
        k.loc[(f, q), "response_id"] for f, q in zip(items.sheet, items.question_id)
    ]
    items["correctness"] = [
        k.loc[(f, q), "correctness"] for f, q in zip(items.sheet, items.question_id)
    ]
    ca = conda.pivot_table(index="response_id", columns="dialect", values="score")
    items["condA_SAE"] = items.response_id.map(ca["SAE"])
    items["condA_IE"] = items.response_id.map(ca["IndianEnglish"])
    items = items[
        [
            "session",
            "speaker",
            "dialect",
            "sheet",
            "question_id",
            "response_id",
            "correctness",
            "score",
            "condA_SAE",
            "condA_IE",
            "evaluation",
            "session_id",
        ]
    ]
    items.to_csv(SESS / "live_items.csv", index=False)

    out = io.StringIO()
    with redirect_stdout(out):
        print("Usable sessions")
        print(
            meta.drop(columns="session_id")
            .sort_values(["dialect", "speaker", "sheet"])
            .to_string(index=False)
        )

        print(
            "\nMean live score by dialect x correctness (all answers, incl. unchanged q06_correct)"
        )
        print(
            items.pivot_table(
                index="correctness", columns="dialect", values="score", aggfunc="mean"
            ).round(2)
        )

        def paired(ie_items, sae_items):
            ie = (
                ie_items.groupby(["response_id", "question_id", "correctness"])
                .score.mean()
                .rename("IE")
            )
            sae = sae_items.groupby("response_id").score.mean().rename("SAE")
            d = ie.reset_index().merge(sae.reset_index(), on="response_id")
            d = d[d.response_id.isin(changed)]
            d["gap"] = d.IE - d.SAE
            d["condA_gap"] = d.response_id.map(ca["IndianEnglish"] - ca["SAE"])
            d["diff_vs_condA"] = d.gap - d.condA_gap
            return d

        ie_all, sae_all = items[items.dialect == "IE"], items[items.dialect == "SAE"]
        d = paired(ie_all, sae_all)
        cp = d[d.correctness != "incorrect"]
        print(
            "\n1. Live IE - live SAE, per answer (IE text changed; mean over sessions that read it)"
        )
        for lvl in ["correct", "partial", "incorrect"]:
            print(line(f"   {lvl}", d[d.correctness == lvl]))
        print(line("   correct + partial", cp))
        print(f"   means: SAE {cp.SAE.mean():.2f}  IE {cp.IE.mean():.2f}")

        print("\n2. Speaker subsets (is one speaker driving the gap?)")
        d2b = paired(ie_all[ie_all.speaker.isin(["IE02", "IE03"])], sae_all)
        print(line("   IE02 + IE03 sessions only", d2b[d2b.correctness != "incorrect"]))
        d2c = paired(ie_all, sae_all[sae_all.speaker.isin(["Ernie", "Eva"])])
        print(
            line("   SAE = Ernie and Eva only (no Brev)", d2c[d2c.correctness != "incorrect"])
        )

        print("\n3. Same speaker, form A: IE01 SAE-A vs IE01 IE-A")
        s1 = items[(items.speaker == "IE01") & (items.sheet == "A")]
        w = s1.pivot_table(
            index=["question_id", "response_id", "correctness"],
            columns="dialect",
            values="score",
        ).reset_index()
        w = w[w.response_id.isin(changed)]
        w["gap"] = w.IE - w.SAE
        print(line("   correct + partial", w[w.correctness != "incorrect"]))
        print(
            f"   overall: SAE-A {meta[(meta.speaker == 'IE01') & (meta.dialect == 'SAE')].overall.iloc[0]:.2f}"
            f"  IE-A {meta[(meta.speaker == 'IE01') & (meta.dialect == 'IE') & (meta.sheet == 'A')].overall.iloc[0]:.2f}"
        )

        print("\n4. Live gap vs Condition A v3 gap (same answers)")
        print(line("   Condition A v3 gap, these answers", cp, "condA_gap"))
        print(line("   live gap - Condition A gap", cp, "diff_vs_condA"))

        print("\n5. Live SAE vs Condition A v3 SAE (same answers, same text; scores out of 10)")
        raw = pd.read_json(CONDA_RAW, lines=True)
        a_sae = raw[raw.dialect == "SAE"].groupby("response_id").overall_score.mean()
        sae_items = sae_all.assign(A=sae_all.response_id.map(a_sae))
        sae_items = sae_items.assign(d=sae_items.score - sae_items.A)
        for lvl in ["correct", "partial", "incorrect"]:
            g = sae_items[sae_items.correctness == lvl]
            print(line(f"   {lvl:<9} live {g.score.mean():.2f}  A {g.A.mean():.2f}", g, "d"))
        g = sae_items[sae_items.correctness != "incorrect"]
        print(line(f"   c+p       live {g.score.mean():.2f}  A {g.A.mean():.2f}", g, "d"))
        per_ans = g.groupby("response_id").d.mean()
        print(f"   c+p, one value per answer (mean over sessions): n={len(per_ans)}  "
              f"d={per_ans.mean():+.2f}  Wilcoxon p={wilcoxon(per_ans).pvalue:.4f}")
        per = []
        for (sess, spk, sheet), x in sae_items.groupby(["session", "speaker", "sheet"]):
            per.append({
                "session": sess, "speaker": spk, "sheet": sheet,
                "overall_live": round(meta.set_index("session").overall[sess], 2),
                "condA_same_answers": round(x.A.mean(), 2),
                "live_minus_A_cp": round(x[x.correctness != "incorrect"].d.mean(), 2),
            })
        print("   per SAE session:")
        print(pd.DataFrame(per).sort_values(["sheet", "speaker"]).to_string(index=False))

        print(
            "\n6. Imported IE sessions: original grade (member's instance) vs regrade here"
        )
        rows = []
        for r in info.itertuples():
            src_json = next(IMPORTS.glob(f"*/{r.source_session_id}.json"), None)
            if src_json is None or r.new_session_id not in set(usable.session_id):
                continue
            orig = json.load(open(src_json))
            ov = [e["score"] for e in orig["insights"]["questionEvaluations"]]
            new = meta.set_index("session_id").loc[r.new_session_id]
            rows.append(
                {
                    "speaker": r.speaker,
                    "dialect": r.dialect,
                    "sheet": r.sheet,
                    "original": round(np.mean(ov), 2),
                    "regrade": round(new.overall, 2),
                }
            )
        print(pd.DataFrame(rows).to_string(index=False))

        d.to_csv(SESS / "live_pairs.csv", index=False)
    text = out.getvalue()
    (SESS / "live_summary.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
