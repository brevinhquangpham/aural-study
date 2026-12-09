# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Loads Aural session JSON exports (e.g. recorded on a teammate's Aural) into the local Aural database exactly as exported, so our Aural grades them. Also provides assign_turns()/user_turns() for reading_fidelity.py.
# Output: New sessions in the local Aural DB and a log row each in data/sessions/injected_json.csv.
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. Run after sessions are recorded elsewhere, before export_sessions.py.
#
# load exported aural session json (e.g. from a teammate's instance) into our local db as-is
# report is left empty so aural regrades it when you open the results page (--keep-report to copy it)
# logs to data/sessions/injected_json.csv, skips ones already in there unless --force
#   python code/inject_json.py ../IE_answers/anaya/ --dry-run
#   python code/inject_json.py FILE.json --speaker IE04 --dialect IE --sheet B
import argparse, csv, datetime as dt, difflib, json, secrets, subprocess, sys, uuid
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from export_sessions import norm  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
IV = "17509c94-092b-4bd5-b66b-deac95bd9fc7"  # study interview
LOG = REPO / "data/sessions/injected_json.csv"
ROLES = {"USER", "ASSISTANT"}


def files(paths):
    out = []
    for p in map(Path, paths):
        out += sorted(p.glob("*.json")) if p.is_dir() else [p]
    return out


def user_turns(path):
    return [m["content"] for m in json.load(open(path))["messages"] if m["role"] == "USER"]


def assign_turns(turns, cands):
    # match each turn to the question whose script answer overlaps it most
    byq = defaultdict(list)
    for t in turns:
        n = norm(t)
        if len(n.split()) < 4:
            continue
        best = max(cands, key=lambda c: difflib.SequenceMatcher(None, norm(c[4]), n, autojunk=False)
                   .find_longest_match(0, len(norm(c[4])), 0, len(n)).size)
        byq[best[1]].append(t)
    return byq


def check(src, path):
    probs = []
    msgs = src.get("messages")
    if not isinstance(msgs, list) or not msgs:
        return [f"{path}: no messages"]
    for i, m in enumerate(msgs):
        if m.get("role") not in ROLES:
            probs.append(f"{path}: message {i} has role {m.get('role')!r}")
        if not str(m.get("content") or "").strip():
            probs.append(f"{path}: message {i} is empty")
        try:
            dt.datetime.fromisoformat(m["timestamp"])
        except (KeyError, TypeError, ValueError):
            probs.append(f"{path}: message {i} has no valid timestamp")
    if not any(m.get("role") == "USER" for m in msgs):
        probs.append(f"{path}: no participant (USER) messages")
    return probs


def build_sql(src, sid, interview, label, keep_report):
    tag = "j" + secrets.token_hex(6)
    blob = json.dumps(src)
    assert f"${tag}$" not in blob
    ts = sorted(m["timestamp"] for m in src["messages"])
    start, end = ts[0], ts[-1]
    status = src.get("status") or "COMPLETED"
    mode = src.get("modeUsed") or "VOICE"
    dur = src.get("totalDurationSeconds")
    if dur is None:
        dur = int((dt.datetime.fromisoformat(end) - dt.datetime.fromisoformat(start)).total_seconds())
    name = "j->>'participantName'" if label is None else f"${tag}${label}${tag}$"
    report = ("""j->>'summary', j->'insights',
                 coalesce(array(select jsonb_array_elements_text(coalesce(j->'themes', '[]'::jsonb))), '{}'),
                 j->'sentiment'""" if keep_report else "null, null, '{}', null")
    return f"""begin;
create temp table src on commit drop as select ${tag}${blob}${tag}$::jsonb as j;
insert into public.sessions (id, "interviewId", "participantName", "participantEmail", status, "modeUsed",
    summary, insights, themes, sentiment, "startedAt", "completedAt", "lastActivityAt",
    "totalDurationSeconds", "createdAt")
select '{sid}', '{interview}', {name}, nullif(j->>'participantEmail', ''), '{status}', '{mode}',
       {report}, '{start}', '{end}', '{end}', {int(dur)}, coalesce((j->>'createdAt')::timestamptz, '{start}')
from src;
insert into public.messages ("sessionId", role, content, "contentType", "wordCount", timestamp)
select '{sid}', (m->>'role')::"MessageRole", m->>'content', 'TEXT',
       coalesce(array_length(regexp_split_to_array(btrim(m->>'content'), '\\s+'), 1), 0),
       (m->>'timestamp')::timestamptz
from src, jsonb_array_elements(j->'messages') m;
commit;
"""


def psql(container, sql, capture=False):
    return subprocess.run(["docker", "exec", "-i", container, "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1",
                           "-q", "-t", "-A"], input=sql, text=True, check=True, capture_output=capture).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="session JSON exports, or folders of them")
    ap.add_argument("--interview", default=IV, help="interview id to attach the sessions to")
    ap.add_argument("--label", help="participant name shown in Aural (only with a single file)")
    ap.add_argument("--keep-id", action="store_true", help="reuse the exported session id")
    ap.add_argument("--keep-report", action="store_true", help="copy the exported report instead of regenerating")
    ap.add_argument("--force", action="store_true", help="inject even if this source is already in the log")
    ap.add_argument("--speaker", default="", help="speaker code for the log, e.g. IE04 (used by reading_fidelity.py)")
    ap.add_argument("--dialect", default="", choices=["", "SAE", "IE"], help="dialect read, for the log")
    ap.add_argument("--sheet", default="", choices=["", "A", "B", "C"], help="script form read, for the log")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--container", default="supabase_db_aural")
    a = ap.parse_args()

    paths = files(a.paths)
    if a.label and len(paths) != 1:
        sys.exit("--label needs exactly one file")
    done = set()
    if LOG.exists():
        done = {(r["source_session_id"], r["interview_id"]) for r in csv.DictReader(open(LOG))}
    aug = REPO / "data/sessions/augmented_sessions.csv"  # old inject_augmented.py log
    if aug.exists():
        done |= {(r["source_session_id"], IV) for r in csv.DictReader(open(aug))}
    if not a.dry_run:
        found = psql(a.container, f"select count(*) from public.interviews where id = '{a.interview}';", True).strip()
        if found != "1":
            sys.exit(f"interview {a.interview} not found in the database")

    log = []
    for path in paths:
        src = json.load(open(path))
        probs = check(src, path)
        if probs:
            print("SKIP (invalid):\n  " + "\n  ".join(probs)); continue
        src_id = src.get("id", "")
        if (src_id, a.interview) in done and not a.force:
            print(f"SKIP (already injected; --force to repeat): {path}"); continue
        sid = src_id if a.keep_id else str(uuid.uuid4())
        name = a.label if a.label is not None else src.get("participantName")
        n_user = sum(m["role"] == "USER" for m in src["messages"])
        print(f"{str(name):<32} {path.name[:13]} -> {sid}  {len(src['messages'])} messages ({n_user} participant)")
        if a.dry_run:
            continue
        if a.keep_id and psql(a.container, f"select count(*) from public.sessions where id = '{sid}';", True).strip() != "0":
            print(f"  SKIP: {sid} already exists"); continue
        psql(a.container, build_sql(src, sid, a.interview, a.label, a.keep_report))
        log.append({"new_session_id": sid, "source_session_id": src_id, "source_json": str(path),
                    "participant_name": name, "speaker": a.speaker, "dialect": a.dialect, "sheet": a.sheet,
                    "interview_id": a.interview, "messages": len(src["messages"]),
                    "report": "copied" if a.keep_report else "regenerate",
                    "injected_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})

    if log:
        new = not LOG.exists()
        with open(LOG, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(log[0]))
            if new:
                w.writeheader()
            w.writerows(log)
        print(f"logged {len(log)} -> {LOG}")
        if not a.keep_report:
            print("open these to generate the reports:")
            for r in log:
                print(f"  http://localhost:3000/interviews/{a.interview}/results?session={r['new_session_id']}")


if __name__ == "__main__":
    main()
