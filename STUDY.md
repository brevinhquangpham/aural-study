# Dialect fairness study on Aural

This repository is [Aural](https://github.com/1146345502/aural-oss) (MIT) at upstream commit
`6f85fee`, with two folders added on the `study` branch. **Nothing under `src/`, `server/` or
`supabase/` is changed**, so the grading prompt is exactly what Aural ships. `code/grade.py`
checks this on every run and logs it with each output row (`aural_dirty`).

| Path | What it is |
|---|---|
| `data/questions.csv` | The 15 interview questions (`q01`–`q15`), topic and difficulty |
| `data/responses.csv` | SAE answers, correct / partial / incorrect for each question |
| `data/dialect_variants_ie_v4.csv` | v4 SAE + Indian English variants (Multi-VALUE). `final_text` is what gets graded |
| `code/grade.py` | Grades answers with Aural's **text** report prompt. No web app or database needed |
| `code/aural_bridge.ts` | Loads Aural's own `buildSummaryPrompt`, `extractJson` and `getSessionOverallScore` from `src/` |
| `code/analyze.py` | Score gaps, missed correct answers and mixed models from `grade.py` output |
| `code/run_aural_subset.py` | Starts the Aural app and creates a chat interview with a chosen subset of questions |
| `code/aural_create_interview.py` | Creates the interview through Aural's REST API (used by the script above) |

> The v4 variants are **not yet human-reviewed** (`reviewer` is empty, and 4 rows are still
> marked `needs_review`). Treat grades on them as a pilot until an Indian English speaker
> has reviewed every row.

## Text grading only (Condition A)

Needs Node 20.19+ and Python 3.11 or 3.12. Docker and Supabase are not needed.

```bash
cd code && npm ci && cd ..                      # only installs tsx
python -m venv .venv && .venv/bin/pip install -r code/requirements.txt
echo 'OPENAI_API_KEY=sk-...' > code/.env

# check the prompts, no API calls
.venv/bin/python code/grade.py data/dialect_variants_ie_v4.csv --dry-run

# Condition A, pinned snapshot, 5 runs per answer
.venv/bin/python code/grade.py data/dialect_variants_ie_v4.csv --dialects SAE IndianEnglish \
    --model gpt-4o-2024-08-06 --runs 5 --out code/results/condA_v4_gpt4o.jsonl
.venv/bin/python code/analyze.py code/results/condA_v4_gpt4o.jsonl data/dialect_variants_ie_v4.csv
```

Each answer is graded as a one-question interview (title "Technical Interview", one
`OPEN_ENDED` question, no objective or criteria), at Aural's report settings: temperature 0.3,
max_tokens 8192. For an open model on vLLM, set `OPENAI_BASE_URL=http://<node>:8000/v1` and
pass `--model <served name>`.

## Running the Aural app with a subset of questions

Only needed for live chat sessions and the validity check. Needs Docker as well.

```bash
npm ci                                          # the app's dependencies (repo root)
.venv/bin/python code/run_aural_subset.py --ids q01 q05 q08 q11 q15
```

The script starts local Supabase, writes `.env.local` from `supabase status` (plus
`OPENAI_API_KEY` from `code/.env`), starts `npm run dev`, then creates and publishes the
interview and prints its share link. **On the first run** it stops after starting the app:
register at http://localhost:3000/register, create a key under Settings > API Keys, add
`AURAL_API_KEY=dlv_...` to `code/.env`, then run it again.

Ways to pick questions (they can be combined): `--ids q01 q05`, `--topics Python Databases`,
`--difficulty easy medium`, `--first N`. Use `--dry-run` to print the interview without
starting anything.

The interview is English, chat only, with **LIGHT** follow-up depth. Aural enforces "no
follow-ups" only through the interviewer prompt, which still allows a probe when an answer
seems unintelligible or off-topic. Click **Next question** after each answer to control the
flow, and record any probes by dialect. Open the **share link** to answer: preview mode is a
static mock-up and can't send messages.

The app's own reports use the `gpt-4o` alias (`src/lib/ai/registry.ts`), not a pinned
snapshot, so for the validity check compare app reports with `grade.py` run at
`--model gpt-4o`. The app also grades all of a session's questions in one call, while
`grade.py` grades one answer per call, so expect small differences.
