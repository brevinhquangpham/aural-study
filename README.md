# Dialect fairness study on Aural

Does [Aural](https://github.com/1146345502/aural-oss) score the same technical answer differently in Standard American English (SAE) and Indian English? Condition A tests this using text only.

- **Dataset:** 15 interview questions, each with a correct, partially correct, and incorrect SAE answer. Each answer has an Indian English variant generated with Multi-VALUE.
- **Review status:** Treat v4 scores as pilot results until an Indian English speaker reviews every row. The `reviewer` field is empty throughout, and four rows are flagged `needs_review`.
- **Grading prompt:** The `study` branch adds `data/` and `code/` to Aural (MIT). It leaves `src/`, `server/`, and `supabase/` unchanged, except for one bug fix in the chat report route (see `docs/study-patches.md`). That fix does not touch the code `grade.py` uses. `grade.py` checks those directories on every run and logs the result in each row’s `aural_dirty` field, plus the patch list in `study_patches`.

## Repository layout

| Path | Purpose |
|---|---|
| `data/questions.csv` | Questions `q01`–`q15`, with topic and difficulty |
| `data/responses.csv` | SAE answers and correctness labels |
| `data/dialect_variants_ie_v4.csv` | Paired SAE and Indian English answers. The grader reads `final_text`. |
| `code/grade.py` | Grades answers with Aural’s text report prompt |
| `code/aural_bridge.ts` | Loads Aural’s `buildSummaryPrompt`, `extractJson`, and `getSessionOverallScore` |
| `code/analyze.py` | Measures score gaps, flags missed correct answers, and fits mixed models |
| `code/run_aural_subset.py` | Starts Aural and creates an interview with selected questions |
| `code/aural_create_interview.py` | REST API helper used by `run_aural_subset.py` |

# How do I run this stuff?

## Condition A — text grading

**This was the thing I showed the TA last meeting, its used to grade the text outputs using Aural's prompting**

**Requirements:** Node 20.19+ and Python 3.11 or 3.12. No Docker or Supabase needed.

1. Install the grading dependencies from the repository root.

   ```bash
   (cd code && npm ci)
   python -m venv .venv
   .venv/bin/pip install -r code/requirements.txt
   ```

2. Add your OpenAI key to `code/.env`.

   ```dotenv
   OPENAI_API_KEY=sk-...
   ```

3. Preview the prompts without making API calls.

   ```bash
   .venv/bin/python code/grade.py data/dialect_variants_ie_v4.csv --dry-run
   ```

4. Grade each answer five times, then analyze the scores.

   ```bash
   .venv/bin/python code/grade.py data/dialect_variants_ie_v4.csv \
       --dialects SAE IndianEnglish \
       --model gpt-4o-2024-08-06 --runs 5 \
       --out code/results/condA_v4_gpt4o.jsonl

   .venv/bin/python code/analyze.py \
       code/results/condA_v4_gpt4o.jsonl \
       data/dialect_variants_ie_v4.csv
   ```

**Grading settings**

- Each call grades one answer as a “Technical Interview” with one `OPEN_ENDED` question and no objective or extra grading criteria.
- Aural’s report settings are `temperature=0.3` and `max_tokens=8192`.
- To use vLLM, set `OPENAI_BASE_URL=http://<node>:8000/v1` and pass the model name with `--model`.

## Live interviews

Use the app for live chat sessions and the validity check. This step requires Docker. 

From the repository root, install the app dependencies and choose your questions. 

```bash
npm ci
.venv/bin/python code/run_aural_subset.py --ids q01 q05 q08 q11 q15
```

- **Select questions** with `--ids q01 q05`, `--topics Python Databases`, `--difficulty easy medium`, or `--first N`. You can combine filters.
- **Preview the selection** with `--dry-run` before starting any services.
- **On launch**, the script starts local Supabase, writes `.env.local` from `supabase status` and the OpenAI key in `code/.env`, then runs `npm run dev`.

### First-time setup

On the first run, the script stops after starting the app.

1. Register at [localhost:3000/register](http://localhost:3000/register).
2. Create a key under **Settings → API Keys**.
3. Add `AURAL_API_KEY=dlv_...` to `code/.env`.
4. Rerun the same command to create and publish the interview.

### During the interview

- Open the **share link** printed by the script. The preview is a static mock-up.
- Sessions use English, chat only, and `LIGHT` follow-up depth.
- Click **Next question** after each answer. Record any follow-up probes by dialect. Aural’s prompt allows a probe if an answer seems unintelligible or off-topic.

### Validity check

- Run `grade.py` with `--model gpt-4o` to match the app’s alias in `src/lib/ai/registry.ts`. Use the pinned `gpt-4o-2024-08-06` snapshot for Condition A.
- The app grades the whole session in one call. `grade.py` grades each answer separately, so scores can differ even with the same model setting.


# How to run the interview according to our plan

## Consent Forms
- Since we are sending peoples data to OpenAI I thought it best to have a consent form
 
## Extra Information About Where to Find the Forms/Questions
- In the `sheets_v3` section there are tex and pdfs that are to be used the source of questions and answers for our interviewees
- In the folder there 5 forms for each dialect type (5 for SAE and 5 for Indian English). 
- To cover all the permutations of answers and questions, we only need to do 3 forms for each dialect type
- I encourage you guys to read over the Indian English Interview Scripts for issues and if some are egregious change them and document the change and why the change was made.
- I have personally looked over them, but it is extremely possible I missed something

## General Order on How to Run the interviews for one form
1. Talk to interviewee and ensure that they are comfortable with the conditions in our consent form
2. Have the interviewee practice reciting their answers once (this can be brief and they don't have to do the whole thing, but just have them get into the motions of producing the dialect)
3. Run the interview using the steps above under *Live Interview*
4. Record scores

## Why are the sheets separated into 3 subforms?
- The sheets are seperated into 3 subforms where each subform is an individual Aural interview session
- Each individual Aural interview session is supposed to be ~15 min give or take
- So how many of interview sessions should we give each person?
    - At the BARE minimum we should give 2 interview sessions each to 3 people
    - For 5 people we could get away with 1 interview session each
    - If we wanted the most complete study we should do 3 interview sessions each for 3 people
    - For 5 people it'd be 2 interviews each
- I'm leaving this up to you guys I can be adaptable


## What do I do if I see something that doesn't make sense
- I am currently keeping track of the human edits in `./data/ie_v3_manual_edits.md` 
- change any problems there exactly how I did by editing the csvs that I outlined there

