"""Create the study interview in a running Aural instance from data/questions.csv.

Usage (from the repo root):
    AURAL_API_KEY=dlv_... python code/aural_create_interview.py [--ids q01 q05] [--dry-run]

Settings: English, chat only, LIGHT follow-ups (0 follow-ups in Aural's prompt),
follow-up probing on short answers off, open-ended questions in the order chosen.
code/run_aural_subset.py uses this module to start Aural and create the interview
in one step.
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DEFAULT_QUESTIONS = REPO / "data" / "questions.csv"


def call(base_url, key, method, path, body=None):
    req = urllib.request.Request(
        base_url.rstrip("/") + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} -> {e.code}: {e.read().decode()}")


def add_selection_args(ap):
    ap.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    ap.add_argument("--ids", nargs="+", metavar="QID",
                    help="only these question IDs, in this order (e.g. --ids q01 q05 q12)")
    ap.add_argument("--topics", nargs="+", help="only these topics (e.g. Python Databases)")
    ap.add_argument("--difficulty", nargs="+", choices=["easy", "medium", "hard"])
    ap.add_argument("--first", type=int, metavar="N", help="keep only the first N after filtering")


def select_questions(args):
    with open(args.questions, newline="") as f:
        rows = list(csv.DictReader(f))
    if args.topics:
        wanted = {t.lower() for t in args.topics}
        rows = [r for r in rows if r["topic"].lower() in wanted]
    if args.difficulty:
        rows = [r for r in rows if r["difficulty"] in args.difficulty]
    if args.ids:
        by_id = {r["question_id"]: r for r in rows}
        missing = [q for q in args.ids if q not in by_id]
        if missing:
            sys.exit(f"Unknown or filtered-out question IDs: {', '.join(missing)}")
        rows = [by_id[q] for q in args.ids]
    if args.first:
        rows = rows[: args.first]
    if not rows:
        sys.exit("No questions left after filtering.")
    return rows


def build_payload(rows, title):
    interview = {
        "title": title,
        "language": "en",
        "chatEnabled": True,
        "voiceEnabled": False,
        "videoEnabled": False,
        "followUpDepth": "LIGHT",
        "aiTone": "PROFESSIONAL",
        "antiCheatingEnabled": False,
    }
    questions = [
        {"text": r["question_text"], "type": "OPEN_ENDED", "order": i,
         "required": True, "followUpEnabled": False}
        for i, r in enumerate(rows)
    ]
    return interview, questions


def create_interview(base_url, key, rows, title, publish=True):
    """Create (and publish) the interview. Returns (interview_id, share_url or None)."""
    interview, questions = build_payload(rows, title)
    iv = call(base_url, key, "POST", "/api/v1/interviews", interview)["data"]
    call(base_url, key, "POST", f"/api/v1/interviews/{iv['id']}/questions", questions)
    url = None
    if publish:
        url = call(base_url, key, "POST", f"/api/v1/interviews/{iv['id']}/publish")["data"].get("url")
    return iv["id"], url


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://localhost:3000")
    ap.add_argument("--title", default="Technical Interview")
    add_selection_args(ap)
    ap.add_argument("--no-publish", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rows = select_questions(args)
    print(f"Using {len(rows)} questions: {' '.join(r['question_id'] for r in rows)}", file=sys.stderr)

    if args.dry_run:
        interview, questions = build_payload(rows, args.title)
        print(json.dumps({"interview": interview, "questions": questions}, indent=2))
        return

    key = os.environ.get("AURAL_API_KEY")
    if not key or not key.startswith("dlv_"):
        sys.exit("Set AURAL_API_KEY to a key from Settings > API Keys (starts with dlv_).")

    iv_id, url = create_interview(args.base_url, key, rows, args.title, not args.no_publish)
    print(f"Created interview {iv_id}")
    print(f"Edit:    {args.base_url}/interviews/{iv_id}")
    if url:
        print(f"Share:   {url}")


if __name__ == "__main__":
    main()
