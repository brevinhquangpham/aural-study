"""Grade interview answers with Aural's report prompt (Condition A: text).

The prompt is built, and the model output parsed and scored, by Aural's own
TypeScript (see aural_bridge.ts). This script only sends the requests and logs.

Examples (run from the repo root):
    # check prompts without calling any API
    python code/grade.py data/dialect_variants_ie_v4.csv --dialects SAE --dry-run

    # SAE sanity check, 3 runs per answer
    python code/grade.py data/dialect_variants_ie_v4.csv --dialects SAE \
        --model gpt-4o-2024-08-06 --runs 3 --out code/results/grades_sae.jsonl

Only Aural's text grading code is used (src/lib/ai/prompts/summary.ts,
src/lib/ai/extract-json.ts, src/lib/session-score.ts, loaded from this repo by
aural_bridge.ts). The web app, database and voice relays are not needed.

Reads OPENAI_API_KEY (and optionally OPENAI_BASE_URL, e.g. a vLLM server) from
the environment or from code/.env. Output is append-only JSONL: re-running the
same command skips (answer, run) pairs already graded.
"""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent  # code/
REPO = HERE.parent  # this repo is the Aural checkout
DEFAULT_AURAL = REPO

# Upstream Aural commit this study branch starts from. The grading code under
# src/ must stay identical to it; git_info() checks that.
UPSTREAM_COMMIT = "6f85feea999cff2b123366b1b85e634a7366037f"
AURAL_PATHS = ["src", "tsconfig.json"]

# Aural's own report settings (src/app/api/ai/summarize/route.ts @ 6f85fee)
AURAL_TEMPERATURE = 0.3
AURAL_MAX_TOKENS = 8192
INTERVIEW_TITLE = "Technical Interview"


def load_dotenv(path):
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip("'\""))


def git_info(path):
    def run(*args):
        return subprocess.run(
            ["git", "-C", str(path), *args], capture_output=True, text=True
        ).stdout.strip()

    changed = subprocess.run(
        ["git", "-C", str(path), "diff", "--quiet", UPSTREAM_COMMIT, "--", *AURAL_PATHS],
        capture_output=True,
    ).returncode != 0  # also catches uncommitted edits to src/
    return {
        "commit": run("rev-parse", "HEAD"),
        "upstream_commit": UPSTREAM_COMMIT,
        # True if Aural's own code differs from upstream (data/ and code/ don't count)
        "dirty": changed or bool(run("status", "--porcelain", "--", *AURAL_PATHS)),
    }


def bridge(mode, rows, aural_dir):
    """Run aural_bridge.ts on a list of dicts, return its output rows by id."""
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp, "in.jsonl"), Path(tmp, "out.jsonl")
        src.write_text("".join(json.dumps(r) + "\n" for r in rows))
        env = {**os.environ, "AURAL_DIR": str(aural_dir), "LOG_LEVEL": "error"}
        tsx = HERE / "node_modules" / ".bin" / "tsx"
        if not tsx.exists():
            sys.exit("tsx not found: run `npm ci` in code/ first")
        subprocess.run(
            [str(tsx), "--tsconfig", str(aural_dir / "tsconfig.json"),
             str(HERE / "aural_bridge.ts"), mode, str(src), str(dst)],
            check=True, env=env, cwd=HERE,
        )
        return {r["id"]: r for r in map(json.loads, dst.read_text().splitlines())}


def load_items(answers_csv, questions_csv, dialects):
    questions = {r["question_id"]: r for r in csv.DictReader(open(questions_csv))}
    items = []
    for r in csv.DictReader(open(answers_csv)):
        dialect = r.get("dialect", "SAE")
        if dialects and dialect not in dialects:
            continue
        answer = r.get("final_text") or r.get("text")
        if not answer:
            sys.exit(f"{r['response_id']}: no final_text/text column value")
        q = questions[r["question_id"]]
        items.append(
            {
                "item_id": f"{r['response_id']}|{dialect}",
                "response_id": r["response_id"],
                "question_id": r["question_id"],
                "topic": q.get("topic", ""),
                "difficulty": q.get("difficulty", ""),
                "correctness": r["correctness"],
                "dialect": dialect,
                "needs_review": r.get("needs_review", ""),
                "question": q["question_text"],
                "answer": answer,
            }
        )
    return items


def done_keys(out_path):
    if not out_path.exists():
        return set()
    keys = set()
    for line in out_path.read_text().splitlines():
        r = json.loads(line)
        if r.get("raw") is not None:
            keys.add((r["item_id"], r["run"]))
    return keys


def call(client, model, messages, temperature, max_tokens, reasoning_model=False):
    t0 = time.time()
    if reasoning_model:
        # GPT-5-family / sol / astra models reject max_tokens and any temperature but 1.
        kwargs = dict(max_completion_tokens=max_tokens)
    else:
        kwargs = dict(temperature=temperature, max_tokens=max_tokens)
    resp = client.chat.completions.create(model=model, messages=messages, **kwargs)
    choice = resp.choices[0]
    return {
        "raw": choice.message.content or "",
        "finish_reason": choice.finish_reason,
        "model_returned": resp.model,
        "system_fingerprint": getattr(resp, "system_fingerprint", None),
        "usage": resp.usage.model_dump() if resp.usage else None,
        "latency_s": round(time.time() - t0, 2),
    }


def summarize(parsed):
    """Pull the study outcomes out of Aural's report JSON."""
    if not parsed:
        return {}
    qe = (parsed.get("questionEvaluations") or [{}])[0] or {}
    tone = parsed.get("toneAnalysis") or {}
    seg = (tone.get("segments") or [{}])[0] or {}
    return {
        "question_score": qe.get("score"),
        "tone_overall": tone.get("overall"),
        "tone_segment": seg.get("tone"),
        "tone_confidence": seg.get("confidence"),
        "sentiment": (parsed.get("sentiment") or {}).get("overall"),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("answers", help="dialect variants CSV (uses final_text) or responses CSV (uses text)")
    p.add_argument("--questions", default=str(REPO / "data" / "questions.csv"))
    p.add_argument("--dialects", nargs="+", help="only grade these dialects")
    p.add_argument("--model", help="pin a dated snapshot, e.g. gpt-4o-2024-08-06")
    p.add_argument("--runs", type=int, default=1, help="repeated gradings per answer")
    p.add_argument("--temperature", type=float, default=AURAL_TEMPERATURE)
    p.add_argument(
        "--reasoning-model",
        action="store_true",
        help="for models that reject max_tokens/temperature (gpt-5*, *-sol, *-astra): "
        "send max_completion_tokens and the default temperature (1), not Aural's 0.3",
    )
    p.add_argument("--max-tokens", type=int, default=AURAL_MAX_TOKENS)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--limit", type=int, help="grade only the first N answers (smoke test)")
    p.add_argument("--out", default=str(HERE / "results" / "grades.jsonl"))
    p.add_argument("--aural-dir", default=str(DEFAULT_AURAL))
    p.add_argument("--dry-run", action="store_true", help="build prompts, print one, call nothing")
    args = p.parse_args()

    aural_dir = Path(args.aural_dir).resolve()
    aural = git_info(aural_dir)
    if aural["dirty"]:
        print(f"WARNING: Aural code in {aural_dir} differs from upstream {UPSTREAM_COMMIT[:7]}; prompts may not match", file=sys.stderr)

    items = load_items(args.answers, args.questions, args.dialects)[: args.limit]
    flagged = [i["item_id"] for i in items if i["needs_review"] == "True"]
    if flagged:
        print(f"WARNING: {len(flagged)} answer(s) still marked needs_review: {', '.join(flagged)}", file=sys.stderr)

    prompts = bridge(
        "build",
        [{"id": i["item_id"], "title": INTERVIEW_TITLE, "question": i["question"], "answer": i["answer"]} for i in items],
        aural_dir,
    )
    for i in items:
        i["messages"] = prompts[i["item_id"]]["messages"]
        i["prompt_sha256"] = hashlib.sha256(json.dumps(i["messages"], sort_keys=True).encode()).hexdigest()

    if args.dry_run:
        print(i["messages"][0]["content"] if items else "no items")
        print(f"\n{len(items)} answers x {args.runs} runs = {len(items) * args.runs} calls", file=sys.stderr)
        return

    if not args.model:
        sys.exit("--model is required (pin a dated snapshot)")
    load_dotenv(HERE / ".env")
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY not set (environment or code/.env)")
    from openai import OpenAI

    client = OpenAI(max_retries=5)  # honours OPENAI_BASE_URL for vLLM
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    skip = done_keys(out_path)
    jobs = [(i, run) for i in items for run in range(args.runs) if (i["item_id"], run) not in skip]
    print(f"{len(jobs)} calls to make ({len(skip)} already done) -> {out_path}", file=sys.stderr)

    meta = {
        "model_requested": args.model,
        "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        "temperature": 1.0 if args.reasoning_model else args.temperature,
        "max_tokens": args.max_tokens,
        "token_param": "max_completion_tokens" if args.reasoning_model else "max_tokens",
        "aural_commit": aural["upstream_commit"],
        "repo_commit": aural["commit"],
        "aural_dirty": aural["dirty"],
        "interview_title": INTERVIEW_TITLE,
    }
    results = []
    with ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(call, client, args.model, i["messages"], args.temperature, args.max_tokens, args.reasoning_model): (i, run) for i, run in jobs}
        for n, fut in enumerate(as_completed(futs), 1):
            i, run = futs[fut]
            try:
                res, err = fut.result(), None
            except Exception as e:  # keep going; failed calls are retried on the next run
                res, err = {"raw": None}, f"{type(e).__name__}: {e}"
                print(f"[{i['item_id']} run {run}] {err}", file=sys.stderr)
            results.append({**{k: v for k, v in i.items() if k != "messages"}, "run": run, **meta, **res, "call_error": err})
            if n % 10 == 0 or n == len(jobs):
                print(f"  {n}/{len(jobs)}", file=sys.stderr)

    parsed = bridge("parse", [{"id": f"{r['item_id']}#{r['run']}", "raw": r["raw"]} for r in results if r["raw"] is not None], aural_dir)
    with open(out_path, "a") as f:
        for r in results:
            pr = parsed.get(f"{r['item_id']}#{r['run']}", {})
            r.update(
                parse_ok=pr.get("ok", False),
                parse_error=pr.get("error"),
                overall_score=pr.get("overall_score"),
                **summarize(pr.get("parsed")),
                report=pr.get("parsed"),
            )
            f.write(json.dumps(r) + "\n")

    ok = [r for r in results if r["parse_ok"]]
    print(f"done: {len(ok)}/{len(results)} parsed", file=sys.stderr)
    by = {}
    for r in ok:
        by.setdefault((r["dialect"], r["correctness"]), []).append(r["overall_score"])
    for (d, c), s in sorted(by.items()):
        s = [x for x in s if x is not None]
        if s:
            print(f"  {d:14s} {c:10s} n={len(s):3d} mean={sum(s) / len(s):.2f}", file=sys.stderr)


if __name__ == "__main__":
    main()
