# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Ablation 1: makes typo and word-order noise versions of each SAE answer with the same number of changed words as its IE version.
# Output: data/ablations/noise_v4.csv and noise_v3.csv.
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Build step; graded by run_ablations.sh.
#
# Ablation 1: non-dialect noise controls

import argparse
import csv
import difflib
import json
import os
import random
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GLOBAL_PROTECTED = [
    "time complexity",
    "constant time",
    "constant expected time",
    "data structure",
]
KEEP_WORDS = set(
    "not no never none nothing neither nor cannot n't if because unless until but so or than "
    "only all every before after while since then".split()
)
PREPOSITIONS = [
    "in",
    "on",
    "at",
    "of",
    "for",
    "to",
    "from",
    "with",
    "by",
    "into",
    "about",
    "over",
]
KEYBOARD = {
    c: n
    for row in ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    for i, c in enumerate(row)
    for n in [row[max(i - 1, 0)] + row[min(i + 1, len(row) - 1)]]
}
TOKEN = re.compile(r"\S+")
COLUMNS = [
    "response_id",
    "question_id",
    "correctness",
    "dialect",
    "source_text",
    "variant_text",
    "changed",
    "n_rules",
    "word_edits",
    "target_edits",
    "features",
    "rules",
    "seed",
    "checks_passed",
    "failed_checks",
    "needs_review",
    "reviewer",
    "meaning_preserved",
    "natural",
    "revised_text",
    "final_text",
]


def word_edits(a, b):
    sm = difflib.SequenceMatcher(a=a.split(), b=b.split(), autojunk=False)
    return sum(
        max(i2 - i1, j2 - j1)
        for op, i1, i2, j1, j2 in sm.get_opcodes()
        if op != "equal"
    )


def protected_spans(text, terms):
    spans = [
        m.span()
        for m in re.finditer(r"```.*?```|`[^`\n]+`|\bO\([^()\n]*\)|\d", text, re.S)
    ]
    for t in sorted({t for t in terms if t}, key=len, reverse=True):
        pat = r"[\s-]+".join(re.escape(w) for w in re.split(r"[\s-]+", t))
        spans += [m.span() for m in re.finditer(rf"(?<!\w){pat}(?!\w)", text, re.I)]
    return spans


def tokens(text, spans):
    out = []
    for m in TOKEN.finditer(text):
        s, e = m.span()
        core = m.group().strip(".,;:!?()\"'").lower()
        if (
            any(s < pe and ps < e for ps, pe in spans)
            or core in KEEP_WORDS
            or "n't" in core
        ):
            continue
        out.append((s, e, m.group()))
    return out


def split_punct(word):
    m = re.match(r"^([\"'(]*)(.*?)([.,;:!?)\"']*)$", word)
    return m.group(1), m.group(2), m.group(3)


def typo(word, rng):
    pre, core, post = split_punct(word)
    i = rng.randrange(1, len(core) - 1)  # keep first and last letter
    op = rng.choice(["swap", "drop", "double", "neighbour"])
    if op == "swap":
        core = core[:i] + core[i + 1] + core[i] + core[i + 2 :]
    elif op == "drop":
        core = core[:i] + core[i + 1 :]
    elif op == "double":
        core = core[:i] + core[i] + core[i:]
    else:
        c = core[i].lower()
        core = core[:i] + rng.choice(KEYBOARD.get(c, c)) + core[i + 1 :]
    return pre + core + post


def make_typos(text, k, spans, rng):
    cands = [
        t
        for t in tokens(text, spans)
        if re.fullmatch(r"[A-Za-z]{4,}", split_punct(t[2])[1])
    ]
    chosen = sorted(rng.sample(cands, min(k, len(cands))), reverse=True)
    for s, e, w in chosen:
        new = typo(w, rng)
        while new == w:
            new = typo(w, rng)
        text = text[:s] + new + text[e:]
    return text, [{"type": "typo", "value": w} for _, _, w in chosen]


def make_word_order_noise(text, k, spans, rng):
    src, rules, tries = text, [], 0

    while tries < 300:
        budget = k - word_edits(src, text)

        if budget <= 0:
            break
        tries += 1
        toks = tokens(text, spans)
        preps = [t for t in toks if split_punct(t[2])[1].lower() in PREPOSITIONS]
        pairs = [
            (a, b)
            for a, b in zip(toks, toks[1:])
            if text[a[1] : b[0]] == " "
            and not re.search(r"[.,;:!?]$", a[2])
            and split_punct(a[2])[1].lower() != split_punct(b[2])[1].lower()
        ]

        if budget >= 2 and pairs and (not preps or rng.random() < 0.5):
            (s1, e1, w1), (s2, e2, w2) = rng.choice(pairs)
            p1, c1, q1 = split_punct(w1)
            p2, c2, q2 = split_punct(w2)
            if c1[:1].isupper() and c1 != "I":
                c1, c2 = c1.lower(), c2[:1].upper() + c2[1:]
            text = text[:s1] + p1 + c2 + q1 + " " + p2 + c1 + q2 + text[e2:]
            rules.append({"type": "adjacent_swap", "value": f"{w1} {w2}"})

        elif preps:
            s, e, w = rng.choice(preps)
            pre, core, post = split_punct(w)
            new = rng.choice([p for p in PREPOSITIONS if p != core.lower()])
            new = new.capitalize() if core[:1].isupper() else new
            text = text[:s] + pre + new + post + text[e:]
            rules.append({"type": "wrong_preposition", "value": w})

        else:
            break
    return text, rules


def row(base, dialect, text, edits, target, rules, seed, flags=()):
    return {
        **base,
        "dialect": dialect,
        "variant_text": text,
        "final_text": text,
        "changed": text.strip() != base["source_text"].strip(),
        "n_rules": edits,
        "word_edits": edits,
        "target_edits": target,
        "features": json.dumps(
            {r["type"]: sum(x["type"] == r["type"] for x in rules) for r in rules}
        ),
        "rules": json.dumps(rules),
        "seed": seed,
        "checks_passed": not flags,
        "failed_checks": ";".join(flags),
        "needs_review": bool(flags),
        "reviewer": "",
        "meaning_preserved": "",
        "natural": "",
        "revised_text": "",
    }


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "variants",
        help="SAE + IndianEnglish variants CSV to match (e.g. data/dialect_variants_ie_v4.csv)",
    )
    p.add_argument("output")
    p.add_argument("--responses", default=str(REPO / "data" / "responses.csv"))
    p.add_argument(
        "--dialect",
        default="IndianEnglish",
        help="the dialect whose edit counts are matched",
    )
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--force", action="store_true")
    args = p.parse_args()

    if os.path.exists(args.output) and not args.force:
        p.error(f"{args.output} exists; pass --force")
    resp = {r["response_id"]: r for r in csv.DictReader(open(args.responses))}
    V = list(csv.DictReader(open(args.variants)))
    sae = {r["response_id"]: r for r in V if r["dialect"] == "SAE"}
    dia = {r["response_id"]: r for r in V if r["dialect"] == args.dialect}

    out = []
    for rid, s in sae.items():
        src = s["final_text"]
        d = dia[rid]
        k = word_edits(src, d["final_text"])
        terms = resp[rid].get("protected_terms", "").split("|") + GLOBAL_PROTECTED
        spans = protected_spans(src, terms)
        base = {k2: s[k2] for k2 in ["response_id", "question_id", "correctness"]}
        base["source_text"] = src
        out.append(row(base, "SAE", src, 0, 0, [], ""))
        out.append(
            {
                **row(base, args.dialect, d["final_text"], k, k, json.loads(d.get("rules") or "[]"), d.get("seed", "")),
                "n_rules": d["n_rules"],
                "features": d["features"],
                "changed": d["changed"],
                "needs_review": d["needs_review"],
                "failed_checks": d.get("failed_checks", ""),
                "checks_passed": d.get("checks_passed", ""),
            }
        )
        seed = f"{args.seed}:{rid}"
        rng = random.Random(seed)
        t, rules = make_typos(src, k, spans, rng)
        e = word_edits(src, t)
        out.append(row(base, "Typos", t, e, k, rules, seed, ["edit_count_off"] if e != k else []))
        t, rules = make_word_order_noise(src, k, spans, rng)
        e = word_edits(src, t)
        # swaps are 2 edits so can be off by 1
        out.append(row(base, "WordOrderNoise", t, e, k, rules, seed, ["edit_count_off"] if abs(e - k) > 1 else []))

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)

    print(f"wrote {len(out)} rows to {args.output}")
    by = {}
    for r in out:
        by.setdefault(r["dialect"], []).append(r)
    for dname, rows in by.items():
        if dname == "SAE":
            continue
        we = [word_edits(r["source_text"], r["final_text"]) for r in rows]
        tg = [int(r["target_edits"]) for r in rows]
        off = sum(r["needs_review"] in (True, "True") for r in rows)
        print(
            f"  {dname:15s} mean word edits {sum(we) / len(we):.2f} (target {sum(tg) / len(tg):.2f}), flagged {off}"
        )


if __name__ == "__main__":
    main()
