# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Ablation 5: makes a harmless standard-English rewrite of the SAE answers (contractions only) for the noise floor.
# Output: data/ablations/floor_contractions.csv.
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Build step; graded by run_ablations.sh.
#
# ablation 5: contractions only rewrite of the SAE answers (noise floor)

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_noise_controls import COLUMNS, row, word_edits  # noqa: E402

CONTRACT = {
    "do not": "don't",
    "does not": "doesn't",
    "did not": "didn't",
    "is not": "isn't",
    "are not": "aren't",
    "was not": "wasn't",
    "were not": "weren't",
    "cannot": "can't",
    "can not": "can't",
    "will not": "won't",
    "would not": "wouldn't",
    "should not": "shouldn't",
    "could not": "couldn't",
    "has not": "hasn't",
    "have not": "haven't",
    "had not": "hadn't",
    "it is": "it's",
    "that is": "that's",
    "there is": "there's",
    "what is": "what's",
    "I am": "I'm",
    "I would": "I'd",
    "I will": "I'll",
    "I have": "I've",
    "you are": "you're",
    "they are": "they're",
    "we are": "we're",
}
EXPAND = {v: k for k, v in CONTRACT.items() if k != "can not"}


def keep_case(src, dst):
    return dst[0].upper() + dst[1:] if src[0].isupper() else dst


def rewrite(text, table):
    pat = re.compile(
        r"\b("
        + "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))
        + r")\b",
        re.IGNORECASE,
    )
    lower = {k.lower(): v for k, v in table.items()}
    rules = []

    def sub(m):
        new = keep_case(m.group(0), lower[m.group(0).lower()])
        rules.append(
            {
                "type": "contract" if "'" in new else "expand",
                "from": m.group(0),
                "to": new,
            }
        )
        return new

    return pat.sub(sub, text), rules


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "variants",
        help="variants CSV whose SAE rows are rewritten (e.g. data/dialect_variants_ie_v4.csv)",
    )

    p.add_argument("out")
    p.add_argument("--force", action="store_true")
    args = p.parse_args()

    if Path(args.out).exists() and not args.force:
        sys.exit(f"{args.out} exists (use --force)")

    sae = [r for r in csv.DictReader(open(args.variants)) if r["dialect"] == "SAE"]
    out = []

    for r in sae:
        src = r["final_text"]
        base = {**{c: r.get(c, "") for c in COLUMNS}, "source_text": src}
        text, rules = rewrite(src, CONTRACT)

        if not rules:
            text, rules = rewrite(src, EXPAND)

        e = word_edits(src, text)
        out.append(row(base, "SAE", src, 0, 0, [], ""))
        out.append(row(base, "Contractions", text, e, e, rules, ""))

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)

    ch = [r for r in out if r["dialect"] == "Contractions" and r["changed"]]
    kinds = {}
    for r in ch:
        for x in json.loads(r["rules"]):
            kinds[x["type"]] = kinds.get(x["type"], 0) + 1
    print(
        f"wrote {args.out}: {len(ch)}/{len(sae)} answers changed "
        f"({sum(r['correctness'] != 'incorrect' for r in ch)} correct/partial), "
        f"{sum(r['word_edits'] for r in ch)} word edits, {kinds}"
    )


if __name__ == "__main__":
    main()
