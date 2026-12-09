#!/usr/bin/env bash
# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Ablations 2 and 3: runs generate_dialects.py with one Multi-VALUE feature group at a time, and at four densities (site-prob 0.25-1).
# Output: data/ablations/features_<group>.csv and density_p<prob>.csv.
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Build step; graded by run_ablations.sh.
#
# ablations 2 (one feature group at a time) and 3 (density sweep)
# needs the multi-value venv in ../code/.venv, takes a couple hours on cpu
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-../code/.venv/bin/python}
GEN=../code/generate_dialects.py
IN=data/responses.csv
OUT=data/ablations
mkdir -p "$OUT"
export CUDA_VISIBLE_DEVICES=""

declare -A FEATURE_GROUPS=(
  [articles]="remove_det_definite remove_det_indefinite definite_for_indefinite_articles indefinite_for_definite_articles demonstrative_for_definite_articles indef_one definite_abstract double_determiners"
  [progressives]="progressives drop_aux_be_progressive"
  [plurals_agreement]="mass_noun_plurals regularized_plurals zero_plural zero_plural_after_quantifier plural_to_singular_human uninflect"
  [focus_like]="acomp_focusing_like quotative_like"
  [pronoun_drop]="null_referential_pronouns"
)

for g in articles progressives plurals_agreement focus_like pronoun_drop; do
  echo "== feature group: $g"
  # shellcheck disable=SC2086
  "$PY" "$GEN" "$IN" "$OUT/features_$g.csv" --dialects SAE IndianEnglish \
    --only-features ${FEATURE_GROUPS[$g]} --site-prob 1 --max-rules 6 --force
done

for p in 0.25 0.5 0.75 1; do
  echo "== density: site-prob $p"
  "$PY" "$GEN" "$IN" "$OUT/density_p${p}.csv" --dialects SAE IndianEnglish \
    --site-prob "$p" --max-rules 0 --force
done
