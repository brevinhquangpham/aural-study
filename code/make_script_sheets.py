"""Make the script-sheet PDFs, plus a researcher key, with LaTeX.

    python code/make_script_sheets.py                  # one PDF per dialect (default)
    python code/make_script_sheets.py --per-speaker    # one PDF per speaker slot instead
    python code/make_script_sheets.py --per-speaker --forms 1    # minimum design

Writes (needs pdflatex / latexmk):
  sheets/pdf/SAE.pdf, IE.pdf   (default)
      One PDF per dialect holding forms A, B and C, one form per sheet. Hand each
      speaker the forms in the order of their schedule (in researcher_key.pdf).
  sheets/pdf/SAE01.pdf ... SAE05.pdf, IE01.pdf ... IE05.pdf   (--per-speaker)
      One PDF per speaker slot. Each holds that speaker's forms in session order,
      one form per sheet: a Name / Date line, reading instructions, then items 1-15
      with the question and the answer to read. No response IDs, no
      correct/partial/incorrect labels.
  sheets/pdf/researcher_key.pdf   Researcher only: form table, schedules, file naming.
  sheets/researcher_key.csv       Form + item -> response_id.
  sheets/tex/                     The LaTeX sources.

The 3+3 design uses speakers 01-03; the 5+5 design uses 01-05. Speakers 01-03 have
the same schedule in both designs (RECORDING_PLAN_3x3.txt / RECORDING_PLAN_5x5.txt),
so the same PDFs serve both. --forms 1 or 2 writes to sheets/pdf_<n>forms/ instead.

Answer type for each question and form: level = (difficulty + topic + form) mod 3
(0 correct, 1 partial, 2 incorrect). SAE text: data/responses.csv `text`. IE text:
`final_text` of the IndianEnglish rows of the variants file. IE sheets carry a DRAFT
banner while any IE row has no reviewer (unless --no-draft-banner); re-run after the review.
"""
import argparse
import csv
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

TOPICS = ["Python", "Data Structures", "Algorithms", "Operating Systems", "Databases"]
DIFFS = ["easy", "medium", "hard"]
LEVELS = ["correct", "partial", "incorrect"]
FORMS = ["A", "B", "C"]

# Session order for speakers 1-5, by forms per speaker (RECORDING_PLAN_5x5.txt;
# the 3x3 plan is the first three rows of each).
SCHEDULES = {
    3: ["ABC", "BCA", "CAB", "ACB", "CBA"],
    2: ["AB", "BC", "CA", "BA", "AC"],
    1: ["A", "B", "C", "A", "B"],
}
SCHEDULE_NAMES = {3: "All 3 forms (recommended, 45--60 min)", 2: "2 forms (about 30 min)",
                  1: "1 form (minimum, about 15 min)"}
GROUPS = {"SAE": "Standard American English", "IE": "Indian English"}

INSTRUCTIONS = [
    "Read each answer the way you would naturally say it in an interview.",
    "Don't change the wording to sound more formal or ``proper''.",
    "If you stumble, pause and start that answer again from the top.",
    "Don't add anything that isn't on the sheet.",
    "If the interviewer asks a follow-up question, say: ``That's all I have for that one.''",
]

PREAMBLE = r"""\documentclass[11pt,letterpaper]{article}
\usepackage[margin=0.8in,top=0.75in,bottom=0.8in]{geometry}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage{microtype}
\usepackage{xcolor}
\usepackage{enumitem}
\usepackage{fancyhdr}
\usepackage{booktabs}
\usepackage{array}
\usepackage[hidelinks]{hyperref}
\definecolor{qgrey}{gray}{0.38}
\definecolor{boxgrey}{gray}{0.93}
\definecolor{draftred}{HTML}{A00000}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0pt}
"""


def tex(s):
    """Escape plain text for LaTeX."""
    out = []
    for ch in s:
        out.append({
            "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
            "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
            "²": r"\textsuperscript{2}", "<": r"\textless{}", ">": r"\textgreater{}",
        }.get(ch, ch))
    return "".join(out)


def level_for(q, form):
    return LEVELS[(DIFFS.index(q["difficulty"]) + TOPICS.index(q["topic"]) + FORMS.index(form)) % 3]


def session_text(session, n_sessions, sep):
    """'Session 2 of 3' after sep, or nothing on a per-dialect sheet (no session order)."""
    return f"{sep}Session {session} of {n_sessions}" if session else ""


def sheet(form, group, session, n_sessions, items, draft_note):
    parts = [
        r"\clearpage\setcounter{page}{1}",
        rf"\renewcommand{{\sheetlabel}}{{Sheet {form}-{group}{session_text(session, n_sessions, r'\quad ')}}}",
        r"{\Large\bfseries Interview script}\hfill{\large Sheet " + f"{form}-{group}" + r"}\par\vspace{4pt}",
        rf"{{\color{{qgrey}}\small {GROUPS[group]}{session_text(session, n_sessions, r'\quad$\cdot$\quad ')}}}\par",
        r"\vspace{10pt}",
        r"{\large Name: \rule{3.2in}{0.4pt}\hfill Date: \rule{1.4in}{0.4pt}}\par",
        r"\vspace{6pt}\rule{\linewidth}{1pt}\par\vspace{6pt}",
    ]
    if draft_note:
        parts.append(r"\fcolorbox{draftred}{white}{\parbox{\dimexpr\linewidth-2\fboxsep-2\fboxrule}"
                     r"{\small\bfseries\color{draftred} " + tex(draft_note) + r"}}\par\vspace{8pt}")
    parts.append(r"\colorbox{boxgrey}{\parbox{\dimexpr\linewidth-2\fboxsep}{\small"
                 r"\begin{itemize}[leftmargin=1.2em,itemsep=1pt,topsep=2pt,parsep=0pt]"
                 + "".join(rf"\item {i}" for i in INSTRUCTIONS)
                 + r"\end{itemize}\vspace{2pt}"
                 r"The interviewer asks each question (small grey type). Then you read the answer below it."
                 r"}}\par\vspace{12pt}")
    for n, question, answer in items:
        parts.append(
            r"\begin{minipage}{\linewidth}"
            rf"{{\small\color{{qgrey}}\textbf{{\color{{black}}\normalsize {n}.}}\enspace {tex(question)}}}\par\vspace{{3pt}}"
            r"\hspace*{0.9em}\begin{minipage}[t]{\dimexpr\linewidth-0.9em}\setlength{\parskip}{0pt}"
            rf"{{\fontsize{{13.5}}{{19}}\selectfont {tex(answer)}\par}}"
            r"\end{minipage}"
            r"\end{minipage}\par\vspace{13pt}")
    return "\n".join(parts)


def speaker_doc(title, sheets):
    return (PREAMBLE
            + r"\newcommand{\sheetlabel}{}"
            + r"\pagestyle{fancy}\fancyhf{}\renewcommand{\headrulewidth}{0pt}"
            + r"\fancyfoot[L]{\small\color{qgrey}\sheetlabel}\fancyfoot[R]{\small\color{qgrey}Page \thepage}"
            + rf"\hypersetup{{pdftitle={{{title}}}}}"
            + "\n\\begin{document}\n" + "\n".join(sheets) + "\n\\end{document}\n")


def key_doc(questions, today, vname, status_lines):
    rows = "\n".join(
        f"{q['question_id']} & {tex(q['topic'])} & {q['difficulty']} & "
        + " & ".join(level_for(q, f) for f in FORMS) + r" \\"
        for q in questions)
    sched = []
    for n_forms in (3, 2, 1):
        orders = SCHEDULES[n_forms]
        cols = "l" + "c" * n_forms
        head = "Speaker & " + " & ".join(f"Session {i + 1}" for i in range(n_forms)) + r" \\"
        body = "\n".join(
            f"SAE{s + 1:02d} / IE{s + 1:02d}{' (5+5 only)' if s >= 3 else ''} & "
            + " & ".join(o) + r" \\"
            for s, o in enumerate(orders))
        sched.append(rf"\subsection*{{{SCHEDULE_NAMES[n_forms]}}}"
                     rf"\begin{{tabular}}{{{cols}}}\toprule {head}\midrule {body}\bottomrule\end{{tabular}}")
    return (PREAMBLE + r"\pagestyle{plain}\begin{document}"
            r"{\Large\bfseries Researcher key}\hfill{\color{draftred}\bfseries Do not show to speakers}\par"
            rf"\vspace{{2pt}}{{\small\color{{qgrey}} Generated {today}}}\par\vspace{{10pt}}"
            r"Sheet \textbf{X-SAE} or \textbf{X-IE} is form X for that group. Item numbers are the question "
            r"order q01--q15. Name each recording \texttt{<speaker>\_<form>\_<question>\_<level>.wav}, "
            r"e.g.\ \texttt{IE02\_B\_q07\_correct.wav}. Each speaker's PDF is named by their slot "
            r"(\texttt{SAE01.pdf} \dots); write down which person has which slot.\par\vspace{6pt}"
            + r"\textbf{IE text status} (\texttt{" + tex(vname) + r"}):"
            + r"\begin{itemize}[itemsep=0pt]" + "".join(rf"\item {tex(s)}" for s in status_lines) + r"\end{itemize}"
            r"\section*{Which answer is on each form}"
            r"\begin{tabular}{lllccc}\toprule Item & Topic & Difficulty & Form A & Form B & Form C \\\midrule "
            + rows + r"\bottomrule\end{tabular}"
            r"\section*{Session schedules}"
            r"Speakers 1--3 follow the same schedule in the 3+3 and 5+5 designs, so you can start with 3+3 "
            r"and add speakers 4 and 5 later. Use the same number of forms per speaker in both groups. "
            r"Optional accent add-on: IE speakers read the SAE sheet of a form after all their IE sessions."
            + "".join(sched) + r"\end{document}" + "\n")


def compile_pdf(tex_path, pdf_dir):
    r = subprocess.run(
        ["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "-quiet",
         f"-outdir={tex_path.parent / 'build'}", str(tex_path)],
        capture_output=True, text=True)
    pdf = tex_path.parent / "build" / (tex_path.stem + ".pdf")
    if r.returncode != 0 or not pdf.exists():
        sys.exit(f"LaTeX failed on {tex_path}:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}")
    shutil.copy(pdf, pdf_dir / pdf.name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--forms", type=int, choices=[1, 2, 3], default=3, help="forms per speaker")
    ap.add_argument("--speakers", type=int, choices=[3, 5], default=5, help="speakers per group")
    ap.add_argument("--questions", default=str(REPO / "data" / "questions.csv"))
    ap.add_argument("--responses", default=str(REPO / "data" / "responses.csv"))
    ap.add_argument("--variants", default=str(REPO / "data" / "dialect_variants_ie_v4.csv"))
    ap.add_argument("--out", default=str(REPO / "sheets"))
    ap.add_argument("--per-speaker", action="store_true",
                    help="one PDF per speaker slot in session order, instead of one PDF per dialect")
    ap.add_argument("--no-draft-banner", action="store_true",
                    help="leave the DRAFT banner off the IE sheets even if rows are unreviewed")
    args = ap.parse_args()

    if not shutil.which("latexmk"):
        sys.exit("latexmk not found (install TeX Live).")
    questions = list(csv.DictReader(open(args.questions, newline="")))
    sae = {r["response_id"]: r for r in csv.DictReader(open(args.responses, newline=""))}
    ie = {r["response_id"]: r for r in csv.DictReader(open(args.variants, newline=""))
          if r["dialect"] == "IndianEnglish"}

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
    today = date.today().isoformat()
    vname = Path(args.variants).name
    draft_note = (f"DRAFT, NOT FOR RECORDING: the Indian English text has not been reviewed yet "
                  f"({vname}, generated {today}).") if unreviewed and not args.no_draft_banner else ""

    out = Path(args.out)
    tex_dir = out / "tex"
    pdf_dir = out / ("pdf" if args.forms == 3 or not args.per_speaker else f"pdf_{args.forms}forms")
    tex_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir.mkdir(parents=True, exist_ok=True)

    def items_for(form, group):
        res = []
        for k in (k for k in key if k["form"] == form):
            q = next(q for q in questions if q["question_id"] == k["question_id"])
            text = sae[k["response_id"]]["text"] if group == "SAE" else ie[k["response_id"]]["final_text"]
            res.append((k["item"], q["question_text"], text))
        return res

    written = []
    for group in GROUPS if not args.per_speaker else ():
        sheets = [sheet(form, group, None, None, items_for(form, group),
                        draft_note if group == "IE" else "")
                  for form in FORMS]
        path = tex_dir / f"{group}.tex"
        path.write_text(speaker_doc(f"Interview scripts, {GROUPS[group]}", sheets))
        compile_pdf(path, pdf_dir)
        written.append(f"{group}.pdf (A B C)")
    for group in GROUPS if args.per_speaker else ():
        for s, order in enumerate(SCHEDULES[args.forms][: args.speakers]):
            slot = f"{group}{s + 1:02d}"
            sheets = [sheet(form, group, i + 1, len(order), items_for(form, group),
                            draft_note if group == "IE" else "")
                      for i, form in enumerate(order)]
            name = slot if args.forms == 3 else f"{slot}_{args.forms}forms"
            path = tex_dir / f"{name}.tex"
            path.write_text(speaker_doc(f"Interview script {slot}", sheets))
            compile_pdf(path, pdf_dir)
            written.append(f"{name}.pdf ({' '.join(order)})")

    status = [f"{len(ie) - len(unreviewed)} of {len(ie)} rows reviewed.",
              f"Still marked needs_review: {', '.join(flagged) or 'none'}.",
              f"No IE change, same as SAE (needs a hand-written version): {', '.join(unchanged) or 'none'}."]
    kpath = tex_dir / "researcher_key.tex"
    kpath.write_text(key_doc(questions, today, vname, status))
    compile_pdf(kpath, pdf_dir)

    with open(out / "researcher_key.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(key[0]))
        w.writeheader()
        w.writerows(key)

    print(f"Wrote {pdf_dir}/: " + ", ".join(written) + ", researcher_key.pdf")
    if unreviewed and args.no_draft_banner:
        print(f"WARNING: DRAFT banner left off, but {len(unreviewed)}/{len(ie)} IE rows have no reviewer.",
              file=sys.stderr)
    elif unreviewed:
        print(f"IE sheets are DRAFT: {len(unreviewed)}/{len(ie)} IE rows have no reviewer.", file=sys.stderr)


if __name__ == "__main__":
    main()
