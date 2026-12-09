# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Small helper: escapes text for LaTeX. Imported by make_rule_map.py and make_review_sheets.py.
# Output: None (library module).
# Pipeline: Stage 1 (make the answers): SAE answers -> Indian English variants -> review. Helper only.
#
# latex escaping (used to live in make_script_sheets.py)
ESC = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "²": r"\textsuperscript{2}", "<": r"\textless{}", ">": r"\textgreater{}",
}


def tex(s):
    return "".join(ESC.get(ch, ch) for ch in s)
