# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Lists which Multi-VALUE rule changed which words, for every answer in every variants file given.
# Output: review/rule_map.csv and review/rule_map.pdf.
# Pipeline: Stage 1 (make the answers): SAE answers -> Indian English variants -> review. Behind the rule counts in the report appendix.
#
# which multi-value rule changed which words, for each answer in each variants file
#   python code/make_rule_map.py v3=data/dialect_variants_ie_v3.csv v4=data/dialect_variants_ie_v4.csv
# -> review/rule_map.csv + review/rule_map.pdf
USAGE = "usage: make_rule_map.py label=variants.csv [label=variants.csv ...]"

import csv
import difflib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
from latex import tex  # noqa: E402

TOKEN = re.compile(r"\w+(?:['’]\w+)*|[^\w\s]")
NO_SPACE_BEFORE = set(".,;:!?)]}%'’-/")
NO_SPACE_AFTER = set("([{-/")
RATING = {1.0: "A", 0.6: "B", 0.3: "C", 0.0: "D"}

# Which words a deletion rule can remove
PRONOUNS = {
    "i",
    "you",
    "he",
    "she",
    "it",
    "we",
    "they",
    "me",
    "him",
    "her",
    "us",
    "them",
    "this",
    "that",
}
ARTICLES = {"a", "an", "the"}
BE_HAVE = {
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "am",
    "has",
    "have",
    "had",
    "'s",
    "'re",
}
PREPOSITIONS = {
    "of",
    "to",
    "in",
    "on",
    "at",
    "for",
    "with",
    "by",
    "from",
    "about",
    "into",
}
DELETION_KINDS = {
    "pronoun": PRONOUNS,
    "it_is": PRONOUNS | BE_HAVE,
    "det": ARTICLES,
    "article": ARTICLES,
    "copula": BE_HAVE,
    "aux": BE_HAVE,
    "preposition": PREPOSITIONS,
}
CLOSED_CLASS = PRONOUNS | ARTICLES | BE_HAVE | PREPOSITIONS


def join(tokens):
    out = ""
    for i, t in enumerate(tokens):
        if (
            i
            and t[0] not in NO_SPACE_BEFORE
            and tokens[i - 1][-1] not in NO_SPACE_AFTER
        ):
            out += " "
        out += t
    return out


def ewave_ratings(dialect="Indian English"):
    spec = importlib.util.find_spec("multivalue")
    if not spec or not spec.submodule_search_locations:
        venv = REPO.parent / "code" / ".venv" / "lib"
        hits = (
            list(venv.glob("python*/site-packages/multivalue")) if venv.exists() else []
        )
        if not hits:
            return {}
        res = hits[0] / "resources"
    else:
        res = Path(list(spec.submodule_search_locations)[0]) / "resources"
    names = json.loads((res / "feature_id_to_function_name.json").read_text())
    ratings = {}
    with open(res / "attestation_vectors.csv", newline="") as f:
        for row in csv.DictReader(f):
            w = float(row[dialect])
            for n in names.get(str(int(float(row["feature_id"]))), []):
                ratings[n] = RATING.get(w, "?")
    return ratings


def map_edits(source, final, rules):
    a, b = TOKEN.findall(source), TOKEN.findall(final)
    sm = difflib.SequenceMatcher(
        a=[t.lower() for t in a], b=[t.lower() for t in b], autojunk=False
    )
    chunks = [
        {
            "removed": join(a[i1:i2]),
            "added": join(b[j1:j2]),
            "names": [],
            "before": join(a[max(0, i1 - 4) : i1]),
            "after": join(a[i2 : i2 + 4]),
        }
        for op, i1, i2, j1, j2 in sm.get_opcodes()
        if op != "equal"
    ]
    unused = list(range(len(rules)))

    def words(t):
        return set(re.findall(r"\w+", t.lower()))

    # 1) rule output shows up in the added text
    for c in chunks:
        rest = c["added"].lower()
        if c["added"]:
            while rest.strip():
                k = next(
                    (
                        k
                        for k, i in enumerate(unused)
                        if rules[i].get("value") and rules[i]["value"].lower() in rest
                    ),
                    None,
                )
                if k is None:
                    break
                r = rules[unused.pop(k)]
                c["names"].append(r["type"])
                rest = rest.replace(r["value"].lower(), " ", 1)
        else:
            k = next(
                (k for k, i in enumerate(unused) if not rules[i].get("value")), None
            )
            if k is not None:
                c["names"].append(rules[unused.pop(k)]["type"])
                c["has_deletion"] = True

    # 2) MV sometimes logs extra words ("have enabled" when only "have" was added),
    # so just match on any shared word
    for c in chunks:
        if c["names"] or not c["added"]:
            continue
        k = next(
            (
                k
                for k, i in enumerate(unused)
                if rules[i].get("value")
                and words(c["added"]) & words(rules[i]["value"])
            ),
            None,
        )
        if k is not None:
            c["names"].append(rules[unused.pop(k)]["type"])

    # 3) two rules on the same word (data -> datums)
    stacked = []
    for i in list(unused):
        v = words(rules[i].get("value") or "")
        c = next(
            (c for c in chunks if c["names"] and v and v & words(c["added"])), None
        )
        if c is not None:
            c["names"].append(rules[i]["type"])
            unused.remove(i)

    # 4) deletions inside a rewritten span ("It works" -> "Is working")
    for i in list(unused):
        if rules[i].get("value"):
            continue
        kind = next(
            (v for k, v in DELETION_KINDS.items() if k in rules[i]["type"]),
            CLOSED_CLASS,
        )
        c = next(
            (
                c
                for c in chunks
                if (words(c["removed"]) - words(c["added"])) & kind
                and not c.get("has_deletion")
            ),
            None,
        )
        if c is not None:
            c["names"].append(rules[i]["type"])
            c["has_deletion"] = True
            unused.remove(i)

    edits = [
        {
            "rule": " + ".join(dict.fromkeys(c["names"])) or "unattributed",
            **{k: c[k] for k in ("removed", "added", "before", "after")},
        }
        for c in chunks
    ]
    # rules that fired but got undone/overwritten
    for i in unused:
        edits.append(
            {
                "rule": rules[i]["type"],
                "removed": "",
                "added": "",
                "before": "",
                "after": "",
                "note": "no visible change",
            }
        )
    return edits


def main():
    args = sys.argv[1:]
    if not args or any("=" not in x for x in args):
        sys.exit(USAGE)
    versions = [(x.split("=", 1)[0], Path(x.split("=", 1)[1])) for x in args]
    ratings = ewave_ratings()
    out = REPO / "review"
    out.mkdir(exist_ok=True)

    all_rows, sections = [], []
    for label, path in versions:
        rows = [
            r
            for r in csv.DictReader(open(path, newline=""))
            if r["dialect"] == "IndianEnglish"
        ]
        per_rule, n_unattr, n_invisible = Counter(), 0, 0
        blocks = []
        for r in rows:
            edits = map_edits(
                r["source_text"], r["final_text"], json.loads(r["rules"] or "[]")
            )
            lines = []
            for e in edits:
                rating = (
                    "/".join(
                        sorted({ratings.get(n, "?") for n in e["rule"].split(" + ")})
                    )
                    if e["rule"] != "unattributed"
                    else ""
                )
                note = e.get("note", "")
                all_rows.append(
                    {
                        "version": label,
                        "file": path.name,
                        "response_id": r["response_id"],
                        "correctness": r["correctness"],
                        "rule": e["rule"],
                        "ewave_rating": rating,
                        "sae_text": e["removed"],
                        "ie_text": e["added"],
                        "context_before": e["before"],
                        "context_after": e["after"],
                        "note": note,
                    }
                )
                for n in e["rule"].split(" + "):
                    per_rule[n] += 1
                n_unattr += e["rule"] == "unattributed"
                n_invisible += note == "no visible change"
                sep = "" if e["after"][:1] in ".,;:!?)" else " "
                change = r"\leavevmode" + (
                    r"\textit{no visible change}"
                    if note
                    else rf"{{\color{{grey}}{tex(e['before'])}}} "
                    + (rf"\del{{{tex(e['removed'])}}} " if e["removed"] else "")
                    + (rf"\ins{{{tex(e['added'])}}}" if e["added"] else "").rstrip()
                    + sep
                    + rf"{{\color{{grey}}{tex(e['after'])}}}"
                )
                lines.append(
                    rf"{tex(e['rule'].replace('_', ' '))} & {rating} & {change} \\"
                )
            blocks.append(
                rf"\subsection*{{{tex(r['response_id'])} \normalfont\small\color{{grey}}"
                rf"({tex(r['correctness'])}, {len([e for e in edits if not e.get('note')])} edits)}}"
                + (
                    r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{2.2in}p{0.3in}>{\raggedright\arraybackslash}p{4.6in}@{}}"
                    + "\n".join(lines)
                    + r"\end{longtable}"
                    if lines
                    else r"\textit{No changes.}\par"
                )
            )
        total = sum(v for k, v in per_rule.items() if k != "unattributed")
        summary = "\n".join(
            rf"{tex(k.replace('_', ' '))} & {ratings.get(k, '?') if k != 'unattributed' else ''} & {v} \\"
            for k, v in per_rule.most_common()
        )
        sections.append(
            r"\clearpage" + rf"\section*{{{tex(label)}: {tex(path.name)}}}"
            rf"{len(rows)} Indian English answers, {total} rule applications; "
            rf"{n_unattr} changed spans with no matching rule, {n_invisible} rules with no visible change.\par"
            r"\subsection*{Rules by count}\begin{longtable}{@{}lcr@{}}\toprule Rule & eWAVE & Count \\\midrule "
            + summary
            + r"\bottomrule\end{longtable}"
            r"\subsection*{Edits by answer}" + "\n".join(blocks)
        )

    with open(out / "rule_map.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
        w.writeheader()
        w.writerows(all_rows)

    doc = r"""\documentclass[10pt,letterpaper]{article}
\usepackage[margin=0.6in]{geometry}
\usepackage[T1]{fontenc}\usepackage[utf8]{inputenc}\usepackage{lmodern}\usepackage{microtype}
\usepackage{xcolor}\usepackage{longtable}\usepackage{booktabs}\usepackage{array}
\definecolor{del}{HTML}{B00020}\definecolor{ins}{HTML}{00703C}\definecolor{grey}{gray}{0.45}
\setlength{\parindent}{0pt}\setlength{\LTpre}{2pt}\setlength{\LTpost}{4pt}
\newlength\strikelen
\newcommand{\del}[1]{\leavevmode{\color{del}\settowidth{\strikelen}{#1}\rlap{\rule[0.55ex]{\strikelen}{0.6pt}}#1}}
\newcommand{\ins}[1]{{\color{ins}\bfseries #1}}
\begin{document}
{\Large\bfseries Where each Multi-VALUE rule was applied}\par\vspace{6pt}
For each Indian English answer: the rule, its eWAVE rating for Indian English
(A pervasive, B neither pervasive nor rare, C rare), and the change in context:
\del{SAE} \ins{IE}, with surrounding SAE words in grey. Locations are recovered by matching
each rule's output to the SAE/IE diff; ``unattributed'' spans are changes no recorded rule
explains (e.g.\ Multi-VALUE's surface clean-up or a revision).\par
""" + "\n".join(sections) + "\n\\end{document}\n"
    tex_path = out / "rule_map.tex"
    tex_path.write_text(doc)
    r = subprocess.run(
        [
            "latexmk",
            "-pdf",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-quiet",
            f"-outdir={out / 'build'}",
            str(tex_path),
        ],
        capture_output=True,
        text=True,
    )
    pdf = out / "build" / "rule_map.pdf"
    if r.returncode != 0 or not pdf.exists():
        sys.exit(f"LaTeX failed:\n{r.stdout[-3000:]}")
    shutil.copy(pdf, out / "rule_map.pdf")
    print(
        f"Wrote {out / 'rule_map.pdf'} and {out / 'rule_map.csv'} ({len(all_rows)} rows)"
    )


if __name__ == "__main__":
    main()
