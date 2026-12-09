# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Checks whether what speakers said matched the sheet they read: word error rate per answer, and whether each IE edit was kept, reverted to SAE or lost.
# Output: data/sessions/reading_fidelity.csv and reading_fidelity_edits.csv, plus printed tables.
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. After export_sessions.py; a check on the live data.
#
# how close were the transcripts to the sheets people read?
# WER vs sheet for every answer, and for IE answers whether each dialect edit was
# kept (IE wording), reverted (said the SAE wording) or other (lost/misheard)
import csv
import difflib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from export_sessions import load_script_candidates, norm  # noqa: E402
from inject_json import assign_turns, user_turns  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SESS = REPO / "data" / "sessions"


def toks(s):
    return re.sub(r"[^a-z0-9' ]", " ", (s or "").lower().replace("-", " ")).split()


def wer(ref, hyp):
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    errs = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")
    return errs / max(len(ref), 1)


def matched(a, b):
    out = set()
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        out.update(range(blk.a, blk.a + blk.size))
    return out


def classify_edits(sae, ie, said):
    S, I, T = toks(sae), toks(ie), toks(said)
    mI, mS = matched(I, T), matched(S, T)
    res = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, S, I, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        ie_side, sae_side = I[j1:j2], S[i1:i2]
        ie_ok = all(j in mI for j in range(j1, j2)) if ie_side else None
        sae_present = all(i in mS for i in range(i1, i2)) if sae_side else None
        if op == "delete":  # e.g. dropped article
            cls = "reverted" if sae_present else "kept"
            # neighbours missing too -> just lost
            if not sae_present and (i1 > 0 and (i1 - 1) not in mS) and (i2 < len(S) and i2 not in mS):
                cls = "other"
        elif ie_ok:
            cls = "kept"
        elif sae_present:
            cls = "reverted"
        else:
            cls = "other"
        res.append({"op": op, "sae": " ".join(sae_side), "ie": " ".join(ie_side), "class": cls})
    return res


def main():
    key = {(r["form"], r["question_id"]): r["response_id"] for r in csv.DictReader(open(REPO / "sheets_v3/researcher_key.csv"))}
    sae_txt = {r["response_id"]: r["text"] for r in csv.DictReader(open(REPO / "data/responses.csv"))}
    v3 = {r["response_id"]: r for r in csv.DictReader(open(REPO / "data/dialect_variants_ie_v3.csv")) if r["dialect"] == "IndianEnglish"}
    cands = load_script_candidates()

    sessions = []
    seen = set()
    # old inject_augmented.py sessions
    aug = SESS / "augmented_sessions.csv"
    if aug.exists():
        for r in pd.read_csv(aug).drop_duplicates("source_session_id").itertuples():
            path = next((REPO.parent / "IE_answers").glob(f"*/{r.source_session_id}.json"))
            sessions.append((r.speaker, r.dialect, r.sheet, r.source_session_id[:8], user_turns(path)))
            seen.add(r.source_session_id)
    # inject_json.py sessions (only the tagged ones)
    inj = SESS / "injected_json.csv"
    if inj.exists():
        for r in csv.DictReader(open(inj)):
            if r.get("dialect") and r.get("sheet") and r["source_session_id"] not in seen:
                sessions.append((r["speaker"], r["dialect"], r["sheet"], r["source_session_id"][:8],
                                 user_turns(r["source_json"])))
                seen.add(r["source_session_id"])
    live = pd.read_csv(SESS / "live_sessions.csv")
    tr = defaultdict(list)
    for line in open(SESS / "transcripts.jsonl"):
        m = json.loads(line)
        if m["role"] == "USER":
            tr[m["sessionId"]].append(m["content"])
    # c5f07529 = injected script, no speech
    for r in live[(live.dialect == "SAE") & (live.speaker != "IE01") & (live.session != "c5f07529")].itertuples():
        sessions.append((r.speaker, "SAE", r.sheet, r.session, tr[r.session_id]))

    arows, erows = [], []
    for speaker, dialect, sheet, sess, turns in sessions:
        byq = assign_turns(turns, cands)
        for i in range(1, 16):
            qid = f"q{i:02d}"
            rid = key[(sheet, qid)]
            said = " ".join(byq.get(qid, []))
            ref = v3[rid]["final_text"] if dialect == "IE" else sae_txt[rid]
            ref_t, said_t = toks(ref), toks(said)
            row = {"speaker": speaker, "dialect": dialect, "sheet": sheet, "session": sess, "question_id": qid,
                   "response_id": rid, "words_sheet": len(ref_t), "words_said": len(said_t),
                   "wer_vs_sheet": round(wer(ref_t, said_t), 3), "captured": len(said_t) >= 0.8 * len(ref_t)}
            if dialect == "IE" and v3[rid]["changed"] == "True":
                row["wer_vs_sae"] = round(wer(toks(sae_txt[rid]), said_t), 3)
                for e in classify_edits(sae_txt[rid], ref, said):
                    erows.append({**{k: row[k] for k in ("speaker", "sheet", "session", "question_id", "response_id")},
                                  "captured": row["captured"], **e})
            arows.append(row)
    A, E = pd.DataFrame(arows), pd.DataFrame(erows)
    A.to_csv(SESS / "reading_fidelity.csv", index=False)
    E.to_csv(SESS / "reading_fidelity_edits.csv", index=False)

    print("Word error rate of the transcript against the sheet (answers at least 80% captured)")
    c = A[A.captured]
    print(c.groupby(["dialect", "speaker"]).agg(answers=("wer_vs_sheet", "size"), median_WER=("wer_vs_sheet", "median"),
                                               mean_WER=("wer_vs_sheet", "mean"), exact=("wer_vs_sheet", lambda x: (x == 0).mean()))
          .round(3).to_string())
    print("\nAnswers under 80% captured:", A.groupby(["dialect", "speaker"]).captured.apply(lambda x: (~x).sum()).to_dict())
    ie = c[c.dialect == "IE"].dropna(subset=["wer_vs_sae"])
    print(f"\nIE transcripts closer to the IE sheet than to the SAE answer: {(ie.wer_vs_sheet < ie.wer_vs_sae).mean():.0%} "
          f"(median WER vs IE {ie.wer_vs_sheet.median():.3f}, vs SAE {ie.wer_vs_sae.median():.3f})")
    print("\nIE edits: did the dialect wording survive? (answers at least 80% captured)")
    ce = E[E.captured]
    print(pd.crosstab(ce.speaker, ce["class"], margins=True))
    print((pd.crosstab(ce.speaker, ce["class"], normalize="index") * 100).round(1))
    print("\nMost common reverted edits (SAE wording said instead of IE):")
    rv = ce[ce["class"] == "reverted"]
    print(rv.assign(edit=rv.sae + "  ->  " + rv.ie).edit.value_counts().head(15).to_string())
    print("\nExamples of 'other':")
    print(ce[ce["class"] == "other"].assign(edit=lambda x: x.sae + "  ->  " + x.ie).edit.value_counts().head(8).to_string())


if __name__ == "__main__":
    main()
