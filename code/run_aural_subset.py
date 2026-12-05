"""Start Aural locally and create a chat interview with a subset of the study questions.

Steps, each skipped if already done:
  1. start local Supabase (Docker)            npx supabase@2.122.1 start
  2. write .env.local from `supabase status`  + OPENAI_API_KEY from code/.env
  3. start the web app                        npm run dev  (http://localhost:3000)
  4. create + publish the interview           via Aural's REST API (needs AURAL_API_KEY)
  5. print the share link, then keep the app running until Ctrl-C

Examples (from the repo root):
    python code/run_aural_subset.py --ids q01 q05 q08 q11 q15
    python code/run_aural_subset.py --topics Python Databases --title "Pilot"
    python code/run_aural_subset.py --difficulty easy --first 3
    python code/run_aural_subset.py --ids q01 q02 --dry-run   # show the interview, start nothing

AURAL_API_KEY (starts with dlv_) comes from the environment or code/.env. It only
exists once you have registered at http://localhost:3000/register and created a
key under Settings > API Keys; on the first run the script starts the app and
stops there with that instruction.

Follow-ups: the interview uses LIGHT depth (0 follow-ups), but Aural enforces it
only through the interviewer prompt. Click "Next question" after each answer to
guarantee the flow, and log any probes the interviewer still asks.
"""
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

# Supabase CLI 3.x (Nov 2026) rejects Aural's supabase/config.toml ("inbucket ... is no
# longer supported"). Pin the last 2.x release instead of editing Aural's config.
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
        sys.exit("Docker is not installed or not on PATH; local Supabase needs it.")
    env = supabase_env()
    if not env or "API_URL" not in env:
        if run(["npx", "--yes", SUPABASE_CLI, "start"]).returncode != 0:
            sys.exit("`supabase start` failed; see its output above. "
                     "(If it mentions Docker: is the daemon running and are you in the docker group?)")
        env = supabase_env()
    if not env or "API_URL" not in env:
        sys.exit("Could not read `supabase status -o env`.")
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
        print("WARNING: no OPENAI_API_KEY in the environment or code/.env; "
              "the interviewer and reports won't work until you add it to .env.local", file=sys.stderr)
    lines = [
        "# Written by code/run_aural_subset.py from `supabase status`. Edit freely.",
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
        return True  # server answered
    except Exception:
        return False


def start_app(base_url, timeout=240):
    if not (REPO / "node_modules").exists():
        sys.exit("Run `npm ci` in the repo root first.")
    proc = subprocess.Popen(["npm", "run", "dev"], cwd=REPO)
    print("Waiting for the app (the first compile takes a while)...", file=sys.stderr)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            sys.exit("`npm run dev` exited early; see its output above.")
        if app_up(base_url):
            return proc
        time.sleep(3)
    proc.terminate()
    sys.exit(f"App did not answer at {base_url} within {timeout}s.")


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
            print(
                "\nNo AURAL_API_KEY yet. One-time setup:\n"
                f"  1. Register at {args.base_url}/register and sign in\n"
                "  2. Settings > API Keys > create a key (starts with dlv_)\n"
                "  3. Add AURAL_API_KEY=dlv_... to code/.env and re-run this script\n",
                file=sys.stderr,
            )
        else:
            iv_id, url = create_interview(args.base_url, key, rows, args.title, not args.no_publish)
            print(f"\nCreated interview {iv_id}")
            print(f"Edit:   {args.base_url}/interviews/{iv_id}")
            if url:
                print(f"Share:  {url}   <- open this to run a chat session (preview mode can't send answers)")
        if proc:
            print("\nApp is running. Ctrl-C to stop it (Supabase keeps running: `npx supabase@2.122.1 stop`).",
                  file=sys.stderr)
            proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc and proc.poll() is None:
            proc.terminate()


if __name__ == "__main__":
    main()
