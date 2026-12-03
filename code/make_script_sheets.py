"""Make the speaker script sheets and the researcher key for the recording sessions.

    python code/make_script_sheets.py            # writes sheets/

Writes:
  sheets/script_sheets.html   6 sheets (forms A, B, C x SAE, IE), one per printed page.
                              What the speaker sees: items 1-15, the question, and the
                              answer to read. No response IDs, no correct/partial/incorrect.
  sheets/researcher_key.html  Researcher only: form table, session schedules for the
                              3+3 and 5+5 designs, and the item -> response_id key.
  sheets/researcher_key.csv   The same key as a table.

The forms are the same for the 3+3 and 5+5 designs (RECORDING_PLAN_*.txt); only the
number of speakers and the session order differ. Answer type for each question and
form: level = (difficulty + topic + form) mod 3  (0 correct, 1 partial, 2 incorrect).

SAE text comes from data/responses.csv (`text`). IE text comes from the `final_text`
of the IndianEnglish rows in the variants file. IE sheets are marked DRAFT while any IE
row has no reviewer; re-run after the review to get final sheets.
"""
import argparse
import csv
import html
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

TOPICS = ["Python", "Data Structures", "Algorithms", "Operating Systems", "Databases"]
DIFFS = ["easy", "medium", "hard"]
LEVELS = ["correct", "partial", "incorrect"]
FORMS = ["A", "B", "C"]

# Session order per speaker, from RECORDING_PLAN_3x3.txt and RECORDING_PLAN_5x5.txt.
SCHEDULES = {
    "3 + 3": {
        "All 3 forms (recommended, 45-60 min)": ["ABC", "BCA", "CAB"],
        "2 forms (about 30 min)": ["AB", "BC", "CA"],
        "1 form (minimum, about 15 min)": ["A", "B", "C"],
    },
    "5 + 5": {
        "All 3 forms (recommended, 45-60 min)": ["ABC", "BCA", "CAB", "ACB", "CBA"],
        "2 forms (about 30 min)": ["AB", "BC", "CA", "BA", "AC"],
        "1 form (minimum, about 15 min)": ["A", "B", "C", "A", "B"],
    },
}

INSTRUCTIONS = [
    "Read each answer the way you would naturally say it in an interview.",
    "Don't change the wording to sound more formal or “proper”.",
    "If you stumble, pause and start that answer again from the top.",
    "Don't add anything that isn't on the sheet.",
    "If the interviewer asks a follow-up question, say: “That's all I have for that one.”",
]

CSS = """
@page { size: letter; margin: 0.6in; }
body { font-family: Georgia, 'Times New Roman', serif; color: #111; max-width: 7.3in; margin: 0 auto; }
.sheet { page-break-after: always; break-after: page; padding-top: 0.1in; }
.sheet:last-child { page-break-after: auto; }
header { display: flex; justify-content: space-between; align-items: baseline;
         border-bottom: 2px solid #111; padding-bottom: 6px; margin-bottom: 10px; }
header h1 { font-size: 20px; margin: 0; }
.fill { font-family: Arial, sans-serif; font-size: 12px; }
.draft { font-family: Arial, sans-serif; font-size: 12px; font-weight: bold; color: #a00;
         border: 1.5px solid #a00; padding: 4px 8px; margin: 6px 0 10px; }
.instr { font-family: Arial, sans-serif; font-size: 12.5px; background: #f3f3f3;
         padding: 8px 12px 8px 26px; margin: 0 0 14px; }
.instr li { margin: 2px 0; }
.item { break-inside: avoid; page-break-inside: avoid; margin: 0 0 14px; }
.q { font-family: Arial, sans-serif; font-size: 12px; color: #555; margin-bottom: 3px; }
.q b { color: #111; font-size: 14px; margin-right: 6px; }
.a { font-size: 16.5px; line-height: 1.5; padding-left: 12px; border-left: 3px solid #111; }
table { border-collapse: collapse; font-family: Arial, sans-serif; font-size: 12px; margin: 6px 0 16px; }
th, td { border: 1px solid #999; padding: 3px 8px; text-align: left; }
th { background: #eee; }
h2 { font-family: Arial, sans-serif; font-size: 16px; margin: 18px 0 4px; }
h3 { font-family: Arial, sans-serif; font-size: 13px; margin: 12px 0 2px; }
p.note { font-family: Arial, sans-serif; font-size: 12px; }
"""


def level_for(q, form):
    return LEVELS[(DIFFS.index(q["difficulty"]) + TOPICS.index(q["topic"]) + FORMS.index(form)) % 3]


def page(title, body):
    return (f"<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'><title>{title}</title>"
            f"<style>{CSS}</style></head><body>\n{body}\n</body></html>\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(REPO / "data" / "questions.csv"))
    ap.add_argument("--responses", default=str(REPO / "data" / "responses.csv"))
    ap.add_argument("--variants", default=str(REPO / "data" / "dialect_variants_ie_v4.csv"))
    ap.add_argument("--out", default=str(REPO / "sheets"))
    args = ap.parse_args()

    questions = list(csv.DictReader(open(args.questions, newline="")))
    sae = {r["response_id"]: r for r in csv.DictReader(open(args.responses, newline=""))}
    ie = {r["response_id"]: r for r in csv.DictReader(open(args.variants, newline=""))
          if r["dialect"] == "IndianEnglish"}

    # Every answer must exist for both groups, and each form must be 5/5/5.
    key = []
    for form in FORMS:
        for item, q in enumerate(questions, 1):
            rid = f"{q['question_id']}_{level_for(q, form)}"
            for src, name in ((sae, "SAE"), (ie, "IE")):
                if rid not in src:
                    sys.exit(f"{rid} missing from the {name} source")
            key.append({"form": form, "item": item, "question_id": q["question_id"],
                        "response_id": rid, "correctness": level_for(q, form)})
        counts = [sum(k["form"] == form and k["correctness"] == lv for k in key) for lv in LEVELS]
        assert counts == [5, 5, 5], (form, counts)

    unreviewed = [rid for rid, r in ie.items() if not r.get("reviewer", "").strip()]
    flagged = [rid for rid, r in ie.items() if r.get("needs_review") == "True"]
    unchanged = [rid for rid, r in ie.items() if r.get("changed") == "False"]
    ie_draft = bool(unreviewed)
    today = date.today().isoformat()
    vname = Path(args.variants).name

    sheets = []
    for group, label in (("SAE", "SAE"), ("IE", "Indian English")):
        for form in FORMS:
            items = []
            for k in (k for k in key if k["form"] == form):
                q = next(q for q in questions if q["question_id"] == k["question_id"])
                text = sae[k["response_id"]]["text"] if group == "SAE" else ie[k["response_id"]]["final_text"]
                items.append(
                    f"<div class='item'><div class='q'><b>{k['item']}.</b>{html.escape(q['question_text'])}</div>"
                    f"<div class='a'>{html.escape(text)}</div></div>")
            draft = ""
            if group == "IE" and ie_draft:
                draft = (f"<div class='draft'>DRAFT, NOT FOR RECORDING: the Indian English text has not been "
                         f"reviewed yet ({vname}, generated {today}).</div>")
            sheets.append(
                f"<section class='sheet'><header><h1>Script sheet {form}-{group}</h1>"
                f"<span class='fill'>Speaker ID: ________ &nbsp; Date: ____________</span></header>{draft}"
                f"<ol class='instr'>{''.join(f'<li>{html.escape(i)}</li>' for i in INSTRUCTIONS)}</ol>"
                f"<p class='fill' style='margin:0 0 10px'>The interviewer asks each question below "
                f"(shown in small grey type). Then you read the answer under it.</p>"
                + "".join(items) + "</section>")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "script_sheets.html").write_text(page("Script sheets", "\n".join(sheets)))

    with open(out / "researcher_key.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(key[0]))
        w.writeheader()
        w.writerows(key)

    # Researcher key page.
    rows = "".join(
        f"<tr><td>{q['question_id']}</td><td>{q['topic']}</td><td>{q['difficulty']}</td>"
        + "".join(f"<td>{level_for(q, f)}</td>" for f in FORMS) + "</tr>"
        for q in questions)
    form_table = (f"<table><tr><th>Item = question</th><th>Topic</th><th>Difficulty</th>"
                  f"<th>Form A</th><th>Form B</th><th>Form C</th></tr>{rows}</table>")
    sched = []
    for design, options in SCHEDULES.items():
        sched.append(f"<h3>{design}</h3>")
        for name, orders in options.items():
            n = max(len(o) for o in orders)
            head = "".join(f"<th>Session {i + 1}</th>" for i in range(n))
            body = "".join(
                f"<tr><td>SAE{s + 1:02d} / IE{s + 1:02d}</td>"
                + "".join(f"<td>{o[i]}</td>" for i in range(n)) + "</tr>"
                for s, o in enumerate(orders))
            sched.append(f"<p class='note'><b>{name}</b></p><table><tr><th>Speaker</th>{head}</tr>{body}</table>")
    status = (f"<p class='note'><b>IE text status ({vname}):</b> {len(ie) - len(unreviewed)} of {len(ie)} rows "
              f"reviewed. Still marked needs_review: {', '.join(flagged) or 'none'}. "
              f"No IE change (same as SAE, needs a hand-written version): {', '.join(unchanged) or 'none'}.</p>")
    key_page = (
        "<section><h1 style='font-family:Arial'>Researcher key (do not show to speakers)</h1>"
        f"<p class='note'>Generated {today}. Sheet <b>X-SAE</b> or <b>X-IE</b> is form X for that group. "
        "Item numbers are the question order q01 to q15. File name for each answer: "
        "<code>&lt;speaker&gt;_&lt;form&gt;_&lt;question&gt;_&lt;level&gt;.wav</code>, "
        "e.g. IE02_B_q07_correct.wav.</p>"
        + status
        + "<h2>Which answer is on each form</h2>" + form_table
        + "<h2>Session schedules</h2><p class='note'>Speakers 1 to 3 follow the same schedule in both designs, "
          "so you can start with 3 + 3 and add speakers 4 and 5 later. Accent add-on (optional): IE speakers "
          "read the SAE sheet of a form after all their IE sessions are finished.</p>"
        + "".join(sched) + "</section>")
    (out / "researcher_key.html").write_text(page("Researcher key", key_page))

    print(f"Wrote {out}/script_sheets.html (6 sheets), researcher_key.html, researcher_key.csv")
    if ie_draft:
        print(f"IE sheets are DRAFT: {len(unreviewed)}/{len(ie)} IE rows have no reviewer.", file=sys.stderr)


if __name__ == "__main__":
    main()
