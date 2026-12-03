"""Make a review PDF that shows exactly what Multi-VALUE changed in each Indian English answer.

    python code/make_review_sheets.py data/dialect_variants_ie_v4.csv
    python code/make_review_sheets.py data/dialect_variants_ie_v3.csv

Writes review/<variants name>.pdf (and the .tex next to it).

Why: when reading the IE text on its own, it is hard to tell a dialect feature from a
technical mistake. The SAE source settles it:
  - Text that is the same as the SAE source is the original answer. Any technical
    error in it is intentional (partial and incorrect answers are wrong on purpose).
  - Only the marked words are Multi-VALUE edits, so those are the only words to judge:
    is each one natural Indian English, and does it leave the technical meaning alone?

Each answer shows one line with the edits in place: removed SAE words in red strikethrough,
added IE words in green bold, everything else unchanged. Below it: the rules that fired, the
automatic check flags, and boxes to tick. Transfer the decisions into the variants CSV
(reviewer, meaning_preserved, natural, revised_text).

For reviewers only. Correctness labels are shown here, but must never appear on the
speakers' script sheets.
"""
import argparse
import csv
import difflib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
from make_script_sheets import tex  # noqa: E402  (same LaTeX escaping)

TOKEN = re.compile(r"\w+(?:['’]\w+)*|[^\w\s]")
NO_SPACE_BEFORE = set(".,;:!?)]}%'’-/")
NO_SPACE_AFTER = set("([{-/")

PREAMBLE = r"""\documentclass[10.5pt,letterpaper]{article}
\usepackage[margin=0.7in]{geometry}
\usepackage[T1]{fontenc}
\usepackage[utf8]{inputenc}
\usepackage{lmodern}
\usepackage{microtype}
\usepackage{xcolor}
\usepackage{enumitem}
\usepackage{amssymb}
\usepackage{fancyhdr}
\definecolor{del}{HTML}{B00020}
\definecolor{ins}{HTML}{00703C}
\definecolor{grey}{gray}{0.4}
\definecolor{boxgrey}{gray}{0.94}
\setlength{\parindent}{0pt}
\newlength\strikelen
\newcommand{\del}[1]{\leavevmode{\color{del}\settowidth{\strikelen}{#1}\rlap{\rule[0.55ex]{\strikelen}{0.6pt}}#1}}
\newcommand{\ins}[1]{{\color{ins}\bfseries #1}}
\pagestyle{fancy}\fancyhf{}\renewcommand{\headrulewidth}{0pt}
"""


def join(tokens):
    """Rebuild text from tokens with normal spacing; yields (text_with_leading_space)."""
    out, prev = [], None
    for t in tokens:
        space = "" if prev is None or t[0] in NO_SPACE_BEFORE or (prev and prev[-1] in NO_SPACE_AFTER) else " "
        out.append(space + t)
        prev = t
    return out


def inline_diff(src, var):
    """LaTeX for the variant with deletions and insertions marked against the source."""
    a, b = TOKEN.findall(src), TOKEN.findall(var)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    pieces, n_edits = [], 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            pieces.append(tex("".join(join(a[i1:i2])).strip()))
            continue
        n_edits += 1
        if i2 > i1:
            # one \del per word, so a long deletion can still break across lines
            pieces.append(" ".join(r"\del{" + tex(w) + "}" for w in "".join(join(a[i1:i2])).split()))
        if j2 > j1:
            pieces.append(r"\ins{" + tex("".join(join(b[j1:j2])).strip()) + "}")
    text = " ".join(p for p in pieces if p)
    text = re.sub(r" (?=[.,;:!?)])", "", text)  # no space before punctuation
    text = re.sub(r" ?(?<!\\)([-/]) ?", r"\1", text)  # hyphens and slashes stay attached
    return text, n_edits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("variants", help="dialect variants CSV")
    ap.add_argument("--dialect", default="IndianEnglish")
    ap.add_argument("--out", default=str(REPO / "review"))
    args = ap.parse_args()

    rows = [r for r in csv.DictReader(open(args.variants, newline="")) if r["dialect"] == args.dialect]
    if not rows:
        sys.exit(f"No {args.dialect} rows in {args.variants}")
    name = Path(args.variants).stem

    blocks, total = [], Counter()
    for r in rows:
        diff, n_edits = inline_diff(r["source_text"], r["final_text"])
        try:
            feats = json.loads(r.get("features") or "{}")
        except json.JSONDecodeError:
            feats = {}
        total.update(feats)
        feat_txt = ", ".join(f"{k.replace('_', ' ')} ×{v}" for k, v in sorted(feats.items())) or "none"
        flags = []
        if r.get("needs_review") == "True":
            flags.append("needs review")
        if r.get("failed_checks"):
            flags.append("failed checks: " + r["failed_checks"].replace(";", ", "))
        if r.get("changed") == "False":
            flags.append("NO CHANGE: same as SAE, write an IE version by hand")
        if r.get("revised_text", "").strip():
            flags.append("already has a revised_text")
        flag_txt = (r"\par{\small\color{del}\bfseries " + tex("; ".join(flags)) + "}") if flags else ""
        blocks.append(
            r"\begin{minipage}{\linewidth}"
            rf"\textbf{{{tex(r['response_id'])}}}\quad{{\small\color{{grey}}{tex(r['correctness'])} answer"
            rf"\quad$\cdot$\quad {n_edits} edit{'s' if n_edits != 1 else ''}}}\par\vspace{{3pt}}"
            r"\colorbox{boxgrey}{\parbox{\dimexpr\linewidth-2\fboxsep}{\linespread{1.25}\selectfont " + diff + r"}}\par"
            rf"\vspace{{2pt}}{{\small\color{{grey}}Rules: {tex(feat_txt)}}}" + flag_txt + r"\par\vspace{3pt}"
            r"{\small $\square$ every marked edit is natural Indian English\qquad"
            r"$\square$ technical meaning unchanged\qquad $\square$ needs a revision}\par"
            r"{\small Notes / revision: \rule{5.4in}{0.4pt}}"
            r"\end{minipage}\par\vspace{12pt}")

    summary = ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in total.most_common())
    doc = (PREAMBLE
           + rf"\fancyfoot[L]{{\small\color{{grey}}Review: {tex(name)}}}\fancyfoot[R]{{\small\color{{grey}}\thepage}}"
           + r"\begin{document}"
           + rf"{{\Large\bfseries Dialect review: {tex(name)}}}\hfill{{\small\color{{grey}}{date.today().isoformat()}}}\par\vspace{{8pt}}"
           r"\textbf{How to read this.} Each answer is shown once, with Multi-VALUE's edits marked against the "
           r"SAE source: \del{removed} \del{SAE} \del{words} and \ins{added Indian English words}. Unmarked text is exactly "
           r"the SAE answer, so any technical mistake in it is \emph{intentional} (partial and incorrect answers "
           r"are wrong on purpose) and is not your concern. Judge only the marked edits:"
           r"\begin{itemize}[itemsep=0pt,topsep=2pt]"
           r"\item Is each edit something an Indian English speaker would naturally say?"
           r"\item Does any edit change the technical meaning (a fact, a number, a negation, a term, who does what)?"
           r"\item Does an edit break the sentence (a dropped word that leaves it ungrammatical in any variety)?"
           r"\end{itemize}"
           r"If an edit fails, write the fix as a full revised answer that keeps every claim of the original, "
           r"including the wrong ones in partial and incorrect answers.\par\vspace{4pt}"
           rf"{{\small\color{{grey}}Rules used across all {len(rows)} answers: {tex(summary)}.}}"
           r"\par\vspace{10pt}\hrule\vspace{10pt}"
           + "\n".join(blocks) + r"\end{document}" + "\n")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tex_path = out / f"{name}.tex"
    tex_path.write_text(doc)
    r = subprocess.run(["latexmk", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "-quiet",
                        f"-outdir={out / 'build'}", str(tex_path)], capture_output=True, text=True)
    pdf = out / "build" / f"{name}.pdf"
    if r.returncode != 0 or not pdf.exists():
        sys.exit(f"LaTeX failed:\n{r.stdout[-3000:]}")
    shutil.copy(pdf, out / pdf.name)
    print(f"Wrote {out / pdf.name} ({len(rows)} answers)")


if __name__ == "__main__":
    main()
