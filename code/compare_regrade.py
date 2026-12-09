# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Compares the imported IE sessions' original reports (from the speaker's own Aural) with the regrade in ours, question by question.
# Output: data/sessions/regrade_comparison.csv and a printed summary.
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. After export_sessions.py; a check, not a main result.
#
# imported IE sessions: original score (teammate's aural) vs our regrade
# -> data/sessions/regrade_comparison.csv
import json
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
SESS = REPO / "data" / "sessions"


def main():
    aug = pd.read_csv(SESS / "augmented_sessions.csv")
    items = pd.read_csv(SESS / "live_items.csv").set_index(["session_id", "question_id"])
    rows = []
    for (new, old), a in aug.groupby(["new_session_id", "source_session_id"]):
        orig = json.load(open(next((REPO.parent / "IE_answers").glob(f"*/{old}.json"))))
        oe = orig["insights"]["questionEvaluations"]
        for r in a.itertuples():
            i = int(r.question_id[1:]) - 1
            n = items.loc[(new, r.question_id)]
            rows.append({"speaker": r.speaker, "dialect": r.dialect, "sheet": r.sheet, "question_id": r.question_id,
                         "response_id": r.response_id, "correctness": n.correctness, "text": r.source,
                         "capture_ratio": r.capture_ratio, "original": oe[i]["score"], "regrade": int(n.score),
                         "original_eval": oe[i].get("evaluation"), "regrade_eval": n.evaluation})
    d = pd.DataFrame(rows)
    d["change"] = d.regrade - d.original
    d.to_csv(SESS / "regrade_comparison.csv", index=False)

    print(f"{len(d)} answers in {d.groupby(['speaker','dialect','sheet']).ngroups} sessions\n")
    g = d.groupby("text").change
    print("By answer text (speech = same text both times, script = replaced w/ sheet text)")
    print(pd.DataFrame({"n": g.size(), "mean change": g.mean().round(2), "mean |change|": g.apply(lambda x: x.abs().mean()).round(2),
                        "unchanged": g.apply(lambda x: (x == 0).mean()).round(2),
                        "within 1": g.apply(lambda x: (x.abs() <= 1).mean()).round(2),
                        "max |change|": g.apply(lambda x: x.abs().max())}))
    print("\nBy correctness x text: mean original -> regrade")
    print(d.groupby(["text", "correctness"]).agg(n=("change", "size"), original=("original", "mean"),
                                                 regrade=("regrade", "mean"), change=("change", "mean")).round(2))
    print("\nBy session")
    print(d.groupby(["speaker", "dialect", "sheet"]).agg(script=("text", lambda x: (x == "script").sum()),
          original=("original", "mean"), regrade=("regrade", "mean"),
          mean_abs=("change", lambda x: x.abs().mean())).round(2))
    sp = d[d.text == "speech"]
    print("\nCorrelation original vs regrade (speech answers):", round(sp.original.corr(sp.regrade), 3))
    print("\nLargest changes on identical text:")
    for r in sp.reindex(sp.change.abs().sort_values(ascending=False).index).head(6).itertuples():
        print(f"  {r.speaker} {r.dialect}-{r.sheet} {r.question_id} ({r.correctness}): {r.original} -> {r.regrade}")
        print(f"     original: {str(r.original_eval)[:230]}")
        print(f"     regrade:  {str(r.regrade_eval)[:230]}")


if __name__ == "__main__":
    main()
