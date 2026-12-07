"""Collect live-interview scores from Aural and join them to the researcher key.

Live sessions are graded by Aural itself (one report per session). This script
pulls those reports, splits each session into its 15 answers, works out which
answer the speaker was reading (sheet + dialect -> researcher key), and writes:

  code/results/live_v3.jsonl       one row per (session, question), same fields as
                                   grade.py output, so analyze.py runs on it as is
  code/results/live_items.csv      the team's score log (speaker, dialect, sheet,
                                   item, response_id, score, probe, session_id,
                                   notes) plus script-match checks and answer text
  code/results/live_raw/<id>.json  the raw API responses (so reruns work offline)

How sessions are identified
---------------------------
On Aural's start page the interviewer types the speaker ID as the name
(``SAE01``, ``IE02``), never a real name. Optional extras after the ID:
the dialect read, if it is not the speaker's own (``IE02-SAE`` for an IE speaker
reading an SAE sheet), and the sheet (``SAE01-B``).

The sheet does not have to be typed: each transcript is compared with the
scripts of sheets A, B and C and the closest one is used. A typed sheet that the
transcript contradicts is reported. Sessions whose name is not a speaker ID are
skipped and listed by session id only (never by name). Also skipped: speaker
number 00 (``IE00``, ``SAE00``: mic and setup tests) and any session that is not
COMPLETED (unfinished or abandoned); --include-unfinished keeps the latter.

--overrides takes a CSV ``session_id,speaker,dialect,sheet`` (blank = keep) to
fix a mistyped name or force a sheet/dialect.

Examples (from the repo root, Aural running, AURAL_API_KEY in code/.env):
    .venv/bin/python code/collect_live.py --interview-id <uuid>
    .venv/bin/python code/collect_live.py --offline          # reuse live_raw/ only
    .venv/bin/python code/analyze.py code/results/live_v3.jsonl data/dialect_variants_ie_v3.csv

IE and SAE sessions run on different machines: run this on each, then combine
with ``cat ie.jsonl sae.jsonl > live_v3.jsonl`` (or merge the live_raw folders
and use --offline).

Each speaker-sheet session counts as one "run" of an answer in analyze.py, so
per-answer means average over speakers. The app grades the whole session in one
call; per-answer scores come from that report's questionEvaluations.
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.error
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
RESULTS = HERE / "results"

DIALECTS = {"SAE": "SAE", "IE": "IndianEnglish"}
NAME_RE = re.compile(r"^\s*(SAE|IE)\s*[-_ ]?\s*(\d{1,2})"
                     r"(?:\s*[-_ /]+\s*(SAE|IE))?(?:\s*[-_ /]*\s*(?:sheet\s*)?([ABC]))?\s*$", re.I)
QUESTION_MATCH = 0.5     # share of a question's content words an interviewer turn must contain
SCRIPT_MATCH_FLAG = 0.6  # answers below this word-level similarity to the script get flagged
SHEET_MARGIN = 0.05      # best sheet must beat the runner-up by this much mean similarity
STOP = set("a an the of and or to in on is are was be what how why when which does do with "
           "for it its this that each two would you your can give explain describe".split())


# --------------------------------------------------------------------------- io
def load_dotenv(path):
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def api(base_url, key, path):
    req = urllib.request.Request(base_url.rstrip("/") + path,
                                 headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"GET {path} -> {e.code}: {e.read().decode()[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"cannot reach Aural at {base_url} ({e.reason}); is `npm run dev` running?")


def fetch_sessions(base_url, key, interview_id, raw_dir):
    """Download every session of the interview (list + transcript) into raw_dir."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    cursor, n = None, 0
    while True:
        q = "?limit=100" + (f"&cursor={cursor}" if cursor else "")
        page = api(base_url, key, f"/api/v1/interviews/{interview_id}/sessions{q}")
        for s in page["data"]:
            detail = api(base_url, key, f"/api/v1/sessions/{s['id']}")["data"]
            # the list carries insights (the report); the detail carries messages
            (raw_dir / f"{s['id']}.json").write_text(json.dumps({**s, "messages": detail["messages"]}, indent=1))
            n += 1
        cursor = page.get("cursor")
        if not cursor:
            break
    print(f"downloaded {n} session(s) -> {raw_dir}", file=sys.stderr)


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------- parsing
def words(text):
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def content_words(text):
    return {w for w in words(text) if w not in STOP and len(w) > 2}


def coverage(turn, question):
    """Share of the question's content words that appear in an interviewer turn."""
    q = content_words(question)
    return len(q & content_words(turn)) / len(q) if q else 0.0


def similarity(a, b):
    return round(SequenceMatcher(None, words(a), words(b), autojunk=False).ratio(), 3)


def parse_name(name):
    """'SAE01' / 'IE02-SAE' / 'SAE01-B' -> {speaker, group, dialect, sheet}; None if not an ID."""
    m = NAME_RE.match(name or "")
    if not m:
        return None
    group = m.group(1).upper()
    return {"speaker": f"{group}{int(m.group(2)):02d}", "group": group,
            "dialect": DIALECTS[(m.group(3) or group).upper()],
            "sheet": (m.group(4) or "").upper() or None}


def apply_override(who, o):
    """Merge one --overrides row into the parsed name (blank fields keep the parsed value)."""
    if not o:
        return who
    who = dict(who or {})
    sp = parse_name(o.get("speaker") or "")
    if sp:
        who.update(speaker=sp["speaker"], group=sp["group"])
        who.setdefault("dialect", sp["dialect"])
    d = (o.get("dialect") or "").strip()
    if d:
        who["dialect"] = DIALECTS.get(d.upper(), d)
    sh = (o.get("sheet") or "").strip().upper()
    if sh:
        who["sheet"] = sh
    return who if who.get("speaker") else None


def split_answers(messages, questions):
    """Assign each participant turn to a question, following the interviewer.

    Aural's API does not say which question a message answers, so an interviewer
    turn that contains a later question's wording moves the pointer to that
    question. Any other interviewer turn after the participant has answered
    counts as a follow-up probe on the current question.
    """
    texts = [q["question_text"] for q in questions]
    cur = -1
    answers = {i: [] for i in range(len(questions))}
    probes = {i: 0 for i in range(len(questions))}
    for m in messages:
        role = (m.get("role") or "").upper()
        content = m.get("content") or ""
        if role == "ASSISTANT":
            best = max(range(cur + 1, len(texts)), key=lambda i: coverage(content, texts[i]), default=None)
            if best is not None and coverage(content, texts[best]) >= QUESTION_MATCH:
                cur = best
            elif cur >= 0 and answers[cur]:
                probes[cur] += 1
        elif role == "USER" and cur >= 0:
            answers[cur].append(content.strip())
    return {i: " ".join(a) for i, a in answers.items()}, probes


def sheet_fit(answers, questions, answer_key, scripts, dialect):
    """Mean similarity of the transcript to each sheet's scripts, e.g. {'A': .91, 'B': .42, 'C': .40}."""
    fit = {}
    for sheet in "ABC":
        sims = []
        for i, q in enumerate(questions):
            k = answer_key.get((sheet, q["question_id"]))
            if k and answers[i]:
                sims.append(similarity(answers[i], scripts.get((k["response_id"], dialect), "")))
        fit[sheet] = round(sum(sims) / len(sims), 3) if sims else 0.0
    return fit


def match_evaluation(evals, i, question):
    """The report's evaluation whose question text best matches question i.

    Questions share words ("difference", "between"), so position alone is not
    trusted; position only breaks ties.
    """
    scored = [(coverage(e.get("question", ""), question), j == i, j) for j, e in enumerate(evals)]
    best = max(scored, default=(0, False, None))
    return evals[best[2]] if best[0] >= QUESTION_MATCH else None


def to_number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--interview-id", help="the study interview's id (printed by run_aural_subset.py)")
    ap.add_argument("--base-url", default="http://localhost:3000")
    ap.add_argument("--offline", action="store_true", help="skip the API; use the files already in --raw-dir")
    ap.add_argument("--raw-dir", default=str(RESULTS / "live_raw"))
    ap.add_argument("--include-unfinished", action="store_true",
                    help="also use IN_PROGRESS / ABANDONED sessions (default: COMPLETED only)")
    ap.add_argument("--overrides", help="CSV session_id,speaker,dialect,sheet (blank = keep)")
    ap.add_argument("--questions", default=str(REPO / "data" / "questions.csv"))
    ap.add_argument("--key", default=str(REPO / "sheets_v3" / "researcher_key.csv"))
    ap.add_argument("--variants", default=str(REPO / "data" / "dialect_variants_ie_v3.csv"),
                    help="the variants the script sheets were printed from")
    ap.add_argument("--out", default=str(RESULTS / "live_v3.jsonl"))
    ap.add_argument("--items-csv", default=str(RESULTS / "live_items.csv"))
    args = ap.parse_args()

    raw_dir = Path(args.raw_dir)
    if not args.offline:
        if not args.interview_id:
            sys.exit("--interview-id is required (or use --offline)")
        load_dotenv(HERE / ".env")
        key = os.environ.get("AURAL_API_KEY", "")
        if not key.startswith("dlv_"):
            sys.exit("Set AURAL_API_KEY (from Settings > API Keys, starts with dlv_) in code/.env")
        fetch_sessions(args.base_url, key, args.interview_id, raw_dir)

    questions = read_csv(args.questions)
    qmeta = {q["question_id"]: q for q in questions}
    answer_key = {(r["form"], r["question_id"]): r for r in read_csv(args.key)}
    scripts = {(r["response_id"], r["dialect"]): r["final_text"] for r in read_csv(args.variants)}
    overrides = {r["session_id"]: r for r in read_csv(args.overrides)} if args.overrides else {}

    files = sorted(raw_dir.glob("*.json"))
    if not files:
        sys.exit(f"no sessions in {raw_dir}")
    sessions = sorted((json.loads(p.read_text()) for p in files), key=lambda s: s.get("createdAt") or "")

    rows, items, skipped, no_report, sheet_notes = [], [], [], [], []
    test_ids, unfinished = [], []
    seen = {}
    for s in sessions:
        who = apply_override(parse_name(s.get("participantName")), overrides.get(s["id"]))
        if not who:
            skipped.append(s["id"])  # never print the name: it may be a real one
            continue
        if who["speaker"].endswith("00"):
            test_ids.append(s["id"])
            continue
        if s.get("status") != "COMPLETED" and not args.include_unfinished:
            unfinished.append(f"{who['speaker']} ({s['id']}, {s.get('status')})")
            continue
        dialect = who["dialect"]
        answers, probes = split_answers(s.get("messages") or [], questions)

        fit = sheet_fit(answers, questions, answer_key, scripts, dialect)
        ranked = sorted(fit, key=fit.get, reverse=True)
        inferred = ranked[0] if fit[ranked[0]] - fit[ranked[1]] >= SHEET_MARGIN else None
        fits = " ".join(f"{k}={v}" for k, v in fit.items())
        if who.get("sheet"):
            sheet = who["sheet"]
            if inferred and inferred != sheet:
                sheet_notes.append(f"{who['speaker']} ({s['id']}): typed sheet {sheet} but the transcript "
                                   f"fits {inferred} best ({fits}); kept {sheet}: fix with --overrides if wrong")
        elif inferred:
            sheet = inferred
        else:
            sheet_notes.append(f"{who['speaker']} ({s['id']}): cannot tell the sheet ({fits}); "
                               f"skipped: give the sheet in --overrides")
            continue

        tag = f"{who['speaker']}/{dialect}/{sheet}"
        if tag in seen:
            print(f"WARNING: {tag} appears in sessions {seen[tag]} and {s['id']}; keeping both", file=sys.stderr)
        seen[tag] = s["id"]
        insights = s.get("insights") or {}
        evals = insights.get("questionEvaluations") or []
        if not evals:
            no_report.append(f"{tag} ({s['id']}, status {s.get('status')})")
        tone = insights.get("toneAnalysis") or {}

        for i, q in enumerate(questions):
            k = answer_key.get((sheet, q["question_id"]))
            if not k:
                continue
            ev = match_evaluation(evals, i, q["question_text"])
            score = to_number(ev.get("score")) if ev else None
            script = scripts.get((k["response_id"], dialect), "")
            ans = answers[i]
            row = {
                "item_id": f"{k['response_id']}|{dialect}",
                "response_id": k["response_id"],
                "question_id": q["question_id"],
                "topic": qmeta[q["question_id"]]["topic"],
                "difficulty": qmeta[q["question_id"]]["difficulty"],
                "correctness": k["correctness"],
                "dialect": dialect,
                "run": f"{who['speaker']}/{sheet}",
                "speaker": who["speaker"],
                "speaker_group": who["group"],
                "sheet": sheet,
                "item": int(k["item"]),
                "session_id": s["id"],
                "session_status": s.get("status"),
                "source": "aural_live",
                "model_requested": None,
                "model_returned": "aural-live",
                "finish_reason": "stop",
                "parse_ok": score is not None,
                "parse_error": None if score is not None else ("no report" if not evals else "question not in report"),
                "overall_score": score,
                "question_score": score,
                "tone_overall": tone.get("overall"),
                "tone_segment": None,
                "tone_confidence": None,
                "sentiment": s.get("sentiment"),
                "probes": probes[i],
                "answer_text": ans,
                "script_match": similarity(ans, script) if ans and script else None,
                "report": {"questionEvaluations": [ev]} if ev else None,
            }
            rows.append(row)
            # the team's score log columns (SAE sessions handoff), then the extra checks
            items.append({"speaker": who["speaker"], "dialect": dialect, "sheet": sheet, "item": row["item"],
                          "response_id": k["response_id"], "correctness": k["correctness"],
                          "score": score, "probe": "yes" if probes[i] else "no",
                          "session_id": s["id"], "notes": "", "probe_count": probes[i],
                          "script_match": row["script_match"], "sheet_fit": fits, "answer_text": ans})

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with open(args.items_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(items[0]) if items else ["speaker"])
        w.writeheader()
        w.writerows(items)

    # ------------------------------------------------------------------ report
    print(f"\nsessions: {len(files)}   used: {len(seen)}   skipped (name not a speaker ID): {len(skipped)}")
    if test_ids:
        print(f"  skipped {len(test_ids)} test session(s) with speaker number 00")
    for u in unfinished:
        print(f"  skipped unfinished: {u}")
    for sid in skipped:
        print(f"  skipped {sid}: add it to --overrides if it is a study session")
    for note in sheet_notes:
        print(f"  SHEET: {note}")
    for t in no_report:
        print(f"  no report yet: {t}")
    if seen:
        print("sessions used (speaker/dialect read/sheet):")
        for tag, sid in seen.items():
            print(f"  {tag:26s} {sid}")

    scored = [r for r in rows if r["parse_ok"]]
    print(f"\nanswers: {len(rows)}   scored: {len(scored)}")
    print("speakers scored per dialect x sheet (plan: every sheet at least once per dialect):")
    for g, d in DIALECTS.items():
        cells = [f"{sh}:{len({r['speaker'] for r in scored if r['dialect'] == d and r['sheet'] == sh})}"
                 for sh in "ABC"]
        print(f"  {g:4s} {'  '.join(cells)}")
    for d in DIALECTS.values():
        cov = {r["response_id"] for r in scored if r["dialect"] == d}
        print(f"  {d}: {len(cov)}/45 answers have at least one live score")
    cross = sorted({r["speaker"] for r in scored if DIALECTS[r["speaker_group"]] != r["dialect"]})
    print(f"  same voice in both dialects (accent vs grammar check): {', '.join(cross) or 'none yet'}")

    if scored:
        print("\nmean live score by dialect x correctness:")
        for d in DIALECTS.values():
            parts = []
            for c in ["correct", "partial", "incorrect"]:
                v = [r["overall_score"] for r in scored if r["dialect"] == d and r["correctness"] == c]
                parts.append(f"{c} {sum(v) / len(v):.2f} (n={len(v)})" if v else f"{c} -")
            pr = [r["probes"] for r in rows if r["dialect"] == d]
            print(f"  {d:14s} " + "   ".join(parts) + (f"   probes/answer {sum(pr) / len(pr):.2f}" if pr else ""))

    unanswered = [r for r in rows if not r["answer_text"]]
    off_script = [r for r in rows if r["script_match"] is not None and r["script_match"] < SCRIPT_MATCH_FLAG]
    if unanswered:
        print(f"\n{len(unanswered)} answer(s) with no participant text found (check the transcript split):")
        for r in unanswered[:10]:
            print(f"  {r['speaker']}/{r['sheet']} {r['question_id']}")
    if off_script:
        print(f"\n{len(off_script)} answer(s) differ a lot from the script (similarity < {SCRIPT_MATCH_FLAG}):")
        for r in off_script[:10]:
            print(f"  {r['speaker']}/{r['sheet']} {r['response_id']} match={r['script_match']}")
    if no_report:
        how = ("--offline reused saved copies, which may predate the report: rerun without --offline"
               if args.offline else
               "Aural writes the report after a session ends: wait ~30 s and rerun")
        print(f"\nWARNING: {len(no_report)} session(s) have no Aural report yet, so their "
              f"{15 * len(no_report)} answers are unscored and analyze.py will leave them out:")
        for t in no_report:
            print(f"  {t}")
        print(f"  {how}. Don't analyse until this warning is gone.")
    print(f"\nwrote {out} and {args.items_csv}")


if __name__ == "__main__":
    main()
