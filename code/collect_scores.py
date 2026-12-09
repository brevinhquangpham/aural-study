# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Gathers every live question score, the grader's comment and the matching Condition A score into one place for browsing.
# Output: data/sessions/all_scores.xlsx and all_question_scores.csv.
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. After export_sessions.py.
#
# put all the live scores + cond A scores into data/sessions/all_scores.xlsx
# run export_sessions.py --matched-script first
# usable = COMPLETED and all 15 questions scored
import csv
import json
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
SESS = REPO / "data" / "sessions"
CONDA = REPO.parent / "code" / "results"
N_QUESTIONS = 15


def main():
    sessions = pd.read_csv(SESS / "sessions.csv")
    qs = pd.read_csv(SESS / "question_scores.csv")
    questions = pd.read_csv(REPO / "data" / "questions.csv")

    sessions["usable"] = (sessions["status"] == "COMPLETED") & (sessions["n_question_evals"] >= N_QUESTIONS)
    sessions["session"] = sessions["session_id"].str[:8]
    label = dict(zip(sessions["session_id"], sessions["session"] + " " + sessions["participant_name"].fillna("")))

    # cond A scores
    conda = []
    for ver, fname in [("v4", "condA_v4_gpt4o_items.csv"), ("v3", "condA_v3_gpt4o_items.csv")]:
        p = CONDA / fname
        if p.exists():
            d = pd.read_csv(p)
            d["version"] = ver
            conda.append(d)
    conda = pd.concat(conda, ignore_index=True) if conda else pd.DataFrame()

    def conda_score(rid, script):
        if conda.empty or pd.isna(rid):
            return None
        dialect = "SAE" if script == "SAE" else "IndianEnglish"
        ver = "v3" if script == "IE_v3" else "v4"
        m = conda[(conda["response_id"] == rid) & (conda["dialect"] == dialect) & (conda["version"] == ver)]
        return round(float(m["score"].iloc[0]), 2) if len(m) else None

    qs = qs.merge(sessions[["session_id", "session", "participant_name", "created_at", "usable"]],
                  on="session_id", how="left")
    qs["question_id"] = qs["question_index"].map(lambda i: f"q{int(i):02d}")
    qs = qs.merge(questions[["question_id", "topic", "difficulty"]], on="question_id", how="left")
    qs["condA_score"] = [conda_score(r, s) for r, s in zip(qs["matched_response_id"], qs["matched_script"])]
    qs["live_minus_condA"] = (qs["score"] - qs["condA_score"]).round(2)
    qcols = ["session", "participant_name", "created_at", "usable", "mode", "question_id", "topic",
             "difficulty", "question", "score", "evaluation", "matched_response_id", "matched_script",
             "matched_correctness", "match_similarity", "condA_score", "live_minus_condA", "session_id"]
    qs = qs[qcols].sort_values(["created_at", "question_id"])

    usable = qs[qs["usable"]]
    grid = usable.pivot_table(index="question_id", columns="session", values="score", aggfunc="first")
    grid.columns = [label[sessions.loc[sessions["session"] == c, "session_id"].iloc[0]] for c in grid.columns]
    grid = questions.set_index("question_id")[["topic"]].join(grid)
    grid.loc["mean"] = grid.drop(columns="topic").mean().round(2)

    bycorr = (usable.groupby(["session", "participant_name", "matched_correctness"])
              .agg(n=("score", "size"), live=("score", "mean"), condA=("condA_score", "mean"))
              .round(2).reset_index())
    bycorr["live_minus_condA"] = (bycorr["live"] - bycorr["condA"]).round(2)

    scols = ["session", "participant_name", "mode", "status", "created_at", "completed_at", "duration_s",
             "n_messages", "n_user_turns", "n_question_evals", "overall_score", "usable", "session_id"]
    out = SESS / "all_scores.xlsx"
    with pd.ExcelWriter(out, engine="openpyxl") as xw:
        sessions[scols].to_excel(xw, sheet_name="Sessions", index=False)
        qs.to_excel(xw, sheet_name="Question scores", index=False)
        grid.to_excel(xw, sheet_name="Score grid")
        bycorr.to_excel(xw, sheet_name="By correctness", index=False)
        if not conda.empty:
            conda[["version", "response_id", "question_id", "correctness", "dialect", "score", "score_sd",
                   "n_runs"]].to_excel(xw, sheet_name="Condition A", index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "B2"
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col[:60])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)
    qs.to_csv(SESS / "all_question_scores.csv", index=False)
    print(f"{len(sessions)} sessions ({int(sessions['usable'].sum())} usable), {len(qs)} question scores -> {out}")
    print(grid.to_string())
    print()
    print(bycorr.to_string(index=False))


if __name__ == "__main__":
    main()
