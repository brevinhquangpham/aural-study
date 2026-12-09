# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Exports every Aural session from the local Supabase DB and (with --matched-script) matches each answer to the script answer that was read.
# Output: data/sessions/: sessions.csv, question_scores.csv, transcripts.jsonl, transcripts/, reports/.
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. Feeds every live analysis below.
#
# dump all aural sessions from the local db
import argparse
import csv
import difflib
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "data" / "sessions"


def psql_json(container, sql):
    cmd = ["docker", "exec", container, "psql", "-U", "postgres", "-At", "-c", sql]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()
    return json.loads(out) if out else []


def overall_score(insights):
    for key in ("questionEvaluations", "criteriaEvaluations"):
        vals = [e.get("score") for e in (insights or {}).get(key) or []]
        vals = [v for v in vals if isinstance(v, (int, float))]
        if vals:
            return round(sum(vals) / len(vals), 3), key
    return None, None


def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower())


def load_script_candidates():
    cands = []
    for r in csv.DictReader(open(REPO / "data" / "responses.csv")):
        cands.append(
            (r["response_id"], r["question_id"], r["correctness"], "SAE", r["text"])
        )
    for name, tag in [
        ("dialect_variants_ie_v3.csv", "IE_v3"),
        ("dialect_variants_ie_v4.csv", "IE_v4"),
    ]:
        p = REPO / "data" / name
        if not p.exists():
            continue
        for r in csv.DictReader(open(p)):
            if r.get("dialect") != "SAE" and r.get("changed") == "True":
                cands.append(
                    (
                        r["response_id"],
                        r["question_id"],
                        r["correctness"],
                        tag,
                        r.get("final_text") or r["variant_text"],
                    )
                )
    return cands


def match_script(user_msgs, cands):
    byq = defaultdict(list)
    for text in user_msgs:
        t = norm(text)
        if len(t.split()) < 4:
            continue
        best = max(
            cands,
            key=lambda c: difflib.SequenceMatcher(None, norm(c[4]), t, autojunk=False)
            .find_longest_match(0, len(norm(c[4])), 0, len(t))
            .size,
        )
        byq[best[1]].append(text)
    out = {}
    for qid, turns in byq.items():
        said = norm(" ".join(turns))
        ranked = sorted(
            (
                (
                    difflib.SequenceMatcher(
                        None, norm(c[4]), said, autojunk=False
                    ).ratio(),
                    c,
                )
                for c in cands
                if c[1] == qid
            ),
            key=lambda x: -x[0],
        )
        ratio, c = ranked[0]
        out[qid.lower()] = {
            "response_id": c[0],
            "correctness": c[2],
            "script": c[3],
            "similarity": round(ratio, 3),
            "words_said": len(said.split()),
        }
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--container", default="supabase_db_aural")
    ap.add_argument("--interview", help="only this interview id (default: all)")
    ap.add_argument("--matched-script", action="store_true")
    args = ap.parse_args()

    where = f"where s.\"interviewId\" = '{args.interview}'" if args.interview else ""
    sessions = psql_json(
        args.container,
        f"""
        select coalesce(json_agg(x order by x."createdAt"), '[]') from (
          select s.id, s."interviewId", i.title as interview_title, s.status, s."modeUsed",
                 s."participantName", s."participantEmail", s."createdAt", s."startedAt",
                 s."completedAt", s."totalDurationSeconds", s.summary, s.themes, s.sentiment,
                 s.insights, s."modeSwitches"
          from public.sessions s join public.interviews i on i.id = s."interviewId" {where}) x;""",
    )
    messages = psql_json(
        args.container,
        f"""
        select coalesce(json_agg(x order by x."sessionId", x."timestamp"), '[]') from (
          select m."sessionId", m.role, m."contentType", m.content, m."questionId", m."isFollowUp",
                 m."timestamp", q."order" as question_order
          from public.messages m
          join public.sessions s on s.id = m."sessionId"
          left join public.questions q on q.id = m."questionId" {where}) x;""",
    )

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "reports").mkdir(exist_ok=True)
    cands = load_script_candidates() if args.matched_script else None
    msgs_by_session = defaultdict(list)
    for m in messages:
        msgs_by_session[m["sessionId"]].append(m)

    srows, qrows = [], []
    for s in sessions:
        ins = s.get("insights") or {}
        score, source = overall_score(ins)
        sid = s["id"]
        user_text = [
            m["content"]
            for m in msgs_by_session[sid]
            if m["role"] == "USER" and m["contentType"] == "TEXT"
        ]
        srows.append(
            {
                "session_id": sid,
                "interview_id": s["interviewId"],
                "interview_title": s["interview_title"],
                "status": s["status"],
                "mode": s["modeUsed"],
                "participant_name": s["participantName"],
                "created_at": s["createdAt"],
                "completed_at": s["completedAt"],
                "duration_s": s["totalDurationSeconds"],
                "n_messages": len(msgs_by_session[sid]),
                "n_user_turns": len(user_text),
                "has_report": bool(s.get("summary")),
                "overall_score": score,
                "score_source": source,
                "n_question_evals": len(ins.get("questionEvaluations") or []),
                "tone_overall": (ins.get("toneAnalysis") or {}).get("overall"),
            }
        )
        matched = match_script(user_text, cands) if cands else {}
        for i, e in enumerate(ins.get("questionEvaluations") or []):
            qid = f"q{i + 1:02d}"
            mrow = matched.get(qid, {})
            qrows.append(
                {
                    "session_id": sid,
                    "mode": s["modeUsed"],
                    "question_index": i + 1,
                    "question": e.get("question"),
                    "score": e.get("score"),
                    "evaluation": e.get("evaluation") or e.get("feedback"),
                    "matched_response_id": mrow.get("response_id"),
                    "matched_script": mrow.get("script"),
                    "matched_correctness": mrow.get("correctness"),
                    "match_similarity": mrow.get("similarity"),
                }
            )
        report = {
            k: s.get(k)
            for k in (
                "id",
                "status",
                "modeUsed",
                "summary",
                "themes",
                "sentiment",
                "insights",
            )
        }
        (OUT / "reports" / f"{sid}.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False)
        )

    def write_csv(path, rows):
        if not rows:
            path.write_text("")
            return
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    write_csv(OUT / "sessions.csv", srows)
    write_csv(OUT / "question_scores.csv", qrows)
    with open(OUT / "transcripts.jsonl", "w") as f:
        for m in messages:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")

    tdir = OUT / "transcripts"
    tdir.mkdir(exist_ok=True)
    for s, row in zip(sessions, srows):
        sid = s["id"]
        lines = [
            f"Session:     {sid}",
            f"Interview:   {s['interview_title']} ({s['interviewId']})",
            f"Mode:        {s['modeUsed']}    Status: {s['status']}",
            f"Participant: {s['participantName']}",
            f"Started:     {s['createdAt']}    Completed: {s['completedAt']}",
            f"Overall:     {row['overall_score']}  ({row['n_question_evals']} question scores)",
            "",
        ]
        for m in msgs_by_session[sid]:
            who = "Participant" if m["role"] == "USER" else "Interviewer"
            text = (
                m["content"] if m["contentType"] == "TEXT" else f"[{m['contentType']}]"
            )
            if who == "Interviewer":  # voice turns have weird spacing
                text = re.sub(r"\s{2,}", " ", text)
            lines.append(f"[{(m['timestamp'] or '')[11:19]}] {who}: {text}")
        (
            tdir / f"{s['createdAt'][:10]}_{s['modeUsed'].lower()}_{sid[:8]}.txt"
        ).write_text("\n".join(lines) + "\n")
    print(
        f"{len(srows)} sessions, {len(qrows)} question scores, {len(messages)} messages -> {OUT}"
    )


if __name__ == "__main__":
    main()
