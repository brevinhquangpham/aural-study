# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Starts Aural locally in one command: Supabase in Docker, writes .env.local, starts the web app, creates and publishes the study interview, then keeps the app running.
# Output: A running Aural at http://localhost:3000 and the interview share link (printed).
# Pipeline: Stage 4 (Condition B, live sessions): run Aural -> record/import sessions -> export -> analyse. First step of the live sessions.
#
# starts supabase + aural locally and makes an interview with some of the questions
#   python code/run_aural_subset.py --ids q01 q05 q08 q11 q15
#   python code/run_aural_subset.py --difficulty easy --first 3
# needs AURAL_API_KEY in code/.env (register at localhost:3000, Settings > API Keys)
# LIGHT follow ups is only enforced by the prompt, so hit "Next question" after each answer
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from aural_create_interview import add_selection_args, build_payload, create_interview, select_questions

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ENV_LOCAL = REPO / ".env.local"

# supabase cli 3.x breaks on aural's config.toml
SUPABASE_CLI = "supabase@2.122.1"


def read_env_file(path):
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    return env


def run(cmd, **kw):
    print(f"$ {' '.join(cmd)}", file=sys.stderr)
    return subprocess.run(cmd, cwd=REPO, **kw)


def supabase_env():
    r = run(["npx", "--yes", SUPABASE_CLI, "status", "-o", "env"], capture_output=True, text=True)
    return read_env_text(r.stdout) if r.returncode == 0 else None


def read_env_text(text):
    env = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith(("#", " ")):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"')
    return env


def ensure_supabase():
    if not shutil.which("docker"):
        sys.exit("need docker")
    env = supabase_env()
    if not env or "API_URL" not in env:
        if run(["npx", "--yes", SUPABASE_CLI, "start"]).returncode != 0:
            sys.exit("supabase start failed")
        env = supabase_env()
    if not env or "API_URL" not in env:
        sys.exit("couldn't read supabase status")
    return env


def ensure_env_local(sb, base_url):
    if ENV_LOCAL.exists():
        return
    anon = sb.get("PUBLISHABLE_KEY") or sb.get("ANON_KEY")
    secret = sb.get("SECRET_KEY") or sb.get("SERVICE_ROLE_KEY")
    if not (anon and secret):
        sys.exit(f"`supabase status` printed no publishable/secret keys: {sorted(sb)}")
    openai_key = os.environ.get("OPENAI_API_KEY") or read_env_file(HERE / ".env").get("OPENAI_API_KEY", "")
    if not openai_key:
        print("warning: no OPENAI_API_KEY, add it to .env.local", file=sys.stderr)
    lines = [
        "# from run_aural_subset.py",
        f"NEXT_PUBLIC_SUPABASE_URL={sb['API_URL']}",
        f"SUPABASE_URL={sb['API_URL']}",
        f"NEXT_PUBLIC_SUPABASE_ANON_KEY={anon}",
        f"SUPABASE_ANON_KEY={anon}",
        f"SUPABASE_SERVICE_ROLE_KEY={secret}",
        f"DATABASE_URL={sb.get('DB_URL', 'postgresql://postgres:postgres@127.0.0.1:54322/postgres')}",
        f"NEXT_PUBLIC_APP_URL={base_url}",
        f"OPENAI_API_KEY={openai_key}",
    ]
    ENV_LOCAL.write_text("\n".join(lines) + "\n")
    ENV_LOCAL.chmod(0o600)
    print(f"Wrote {ENV_LOCAL}", file=sys.stderr)


def app_up(base_url):
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/login", timeout=5):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def start_app(base_url, timeout=240):
    if not (REPO / "node_modules").exists():
        sys.exit("Run `npm ci` in the repo root first.")
    proc = subprocess.Popen(["npm", "run", "dev"], cwd=REPO)
    print("waiting for app...", file=sys.stderr)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            sys.exit("npm run dev died")
        if app_up(base_url):
            return proc
        time.sleep(3)
    proc.terminate()
    sys.exit(f"app not up after {timeout}s")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://localhost:3000")
    ap.add_argument("--title", default="Technical Interview")
    add_selection_args(ap)
    ap.add_argument("--no-publish", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="print the interview and exit; start nothing")
    args = ap.parse_args()

    rows = select_questions(args)
    print(f"Questions ({len(rows)}): {' '.join(r['question_id'] for r in rows)}", file=sys.stderr)
    if args.dry_run:
        interview, questions = build_payload(rows, args.title)
        print(json.dumps({"interview": interview, "questions": questions}, indent=2))
        return

    proc = None
    if not app_up(args.base_url):
        sb = ensure_supabase()
        ensure_env_local(sb, args.base_url)
        proc = start_app(args.base_url)
    else:
        print(f"App already running at {args.base_url}", file=sys.stderr)

    try:
        key = os.environ.get("AURAL_API_KEY") or read_env_file(HERE / ".env").get("AURAL_API_KEY")
        if not key or not key.startswith("dlv_"):
            print(f"\nno AURAL_API_KEY - register at {args.base_url}/register, make a key in "
                  "Settings > API Keys, put it in code/.env and rerun", file=sys.stderr)
        else:
            iv_id, url = create_interview(args.base_url, key, rows, args.title, not args.no_publish)
            print(f"\nCreated interview {iv_id}")
            print(f"Edit:   {args.base_url}/interviews/{iv_id}")
            if url:
                print(f"Share:  {url}")
        if proc:
            print("\nrunning, ctrl-c to stop", file=sys.stderr)
            proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc and proc.poll() is None:
            proc.terminate()


if __name__ == "__main__":
    main()
