# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Ablation 4: copies Aural's src/ and patches the grading prompt (no tone instruction; 'grade content only' rule; both).
# Output: ablations/prompt_variants/<name>/src/ (used with grade.py --aural-dir).
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Build step; graded by run_ablations.sh.
#
# ablation 4: copies src/ into prompt_variants/<name>/ and patches summary.ts
# no_tone = remove tone instruction + toneAnalysis, content_only = add "don't grade grammar" rule
# use with grade.py --aural-dir ablations/prompt_variants/<name>

import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "ablations" / "prompt_variants"
SUMMARY = Path("src/lib/ai/prompts/summary.ts")

CONTENT_ONLY = (
    "\\n\\nSCORING RULE: Every score must reflect technical content only: whether the "
    "participant's ideas are correct, complete and relevant. Do not lower any score for "
    "grammar, dialect, regional or nonstandard English, word choice, accent or fluency."
)


def no_tone(src):
    src, n = re.subn(r"(?m)^  const toneInstruction = `.*`;$", '  const toneInstruction = "";', src)
    assert n == 1, "toneInstruction not found"
    src, n = re.subn(
        r',\n  "toneAnalysis": \{.*?\n  \}(?=\$\{questionEvalJsonField\})', "", src, flags=re.S
    )
    assert n == 1, "toneAnalysis schema block not found"
    return src


def content_only(src):
    anchor = "${toneInstruction}${researchInstruction}${languageInstruction}"
    assert src.count(anchor) == 1, "instruction list anchor not found"
    return src.replace(anchor, anchor + CONTENT_ONLY)


VARIANTS = {
    "no_tone": [no_tone],
    "content_only": [content_only],
    "no_tone_content_only": [no_tone, content_only],
}


def main():
    for name, patches in VARIANTS.items():
        dst = OUT / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(REPO / "src", dst / "src")
        shutil.copy2(REPO / "tsconfig.json", dst / "tsconfig.json")
        path = dst / SUMMARY
        text = path.read_text()
        for patch in patches:
            text = patch(text)
        path.write_text(text)
        print(f"{name}: {path.relative_to(REPO)}", file=sys.stderr)


if __name__ == "__main__":
    main()
