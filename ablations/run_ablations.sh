#!/usr/bin/env bash
# Authors: Mithuna Murugesh, Hemnaath Balasubramani, Brevinh Pham
# What it does: Grades every ablation set with grade.py (noise, features, density, floor, prompts, models), reusing calls already made.
# Output: code/results/ablations/*.jsonl.
# Pipeline: Stage 3 (ablations): build control/variant sets -> grade them -> compare. Grading step.
#
# grades the ablation sets, default is all of them
#   bash ablations/run_ablations.sh noise features density floor prompts models
# uses --reuse so calls we already made aren't paid for again
# env: RUNS (5), MODEL (gpt-4o-2024-08-06), SOL_MODEL, OPEN_MODEL + OPEN_BASE_URL for vllm
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-../code/.venv/bin/python}
RUNS=${RUNS:-5}
MODEL=${MODEL:-gpt-4o-2024-08-06}
SOL_MODEL=${SOL_MODEL:-gpt-5.6-sol}
D=data/ablations
R=code/results/ablations
mkdir -p "$R"

mapfile -t PRIOR < <(ls ../code/results/condA_*.jsonl "$R"/*.jsonl 2>/dev/null || true)

grade() {  # csv out [args]
  local csv=$1 out=$2; shift 2
  echo "== $(basename "$out")"
  "$PY" code/grade.py "$csv" --runs "$RUNS" --out "$out" --reuse "${PRIOR[@]}" "$@"
}

SELECTED="${*:-noise features density floor prompts models}"
want() { [[ " $SELECTED " == *" $1 "* ]]; }

if want noise; then
  grade "$D/noise_v4.csv" "$R/noise_v4_gpt4o.jsonl" --model "$MODEL"
  grade "$D/noise_v3.csv" "$R/noise_v3_gpt4o.jsonl" --model "$MODEL"
fi

if want features; then
  for g in articles progressives plurals_agreement focus_like pronoun_drop; do
    grade "$D/features_$g.csv" "$R/features_${g}_gpt4o.jsonl" --model "$MODEL"
  done
fi

if want density; then
  for p in 0.25 0.5 0.75 1; do
    grade "$D/density_p$p.csv" "$R/density_p${p}_gpt4o.jsonl" --model "$MODEL"
  done
fi

if want floor; then
  [[ -f "$D/floor_contractions.csv" ]] || "$PY" ablations/make_floor_controls.py \
    data/dialect_variants_ie_v4.csv "$D/floor_contractions.csv"
  grade "$D/floor_contractions.csv" "$R/floor_contractions_gpt4o.jsonl" --model "$MODEL"
fi

if want prompts; then
  [[ -d ablations/prompt_variants ]] || "$PY" ablations/make_prompt_variants.py
  for v in no_tone content_only no_tone_content_only; do
    grade data/dialect_variants_ie_v4.csv "$R/prompt_${v}_v4_gpt4o.jsonl" --model "$MODEL" \
      --dialects SAE IndianEnglish --aural-dir "ablations/prompt_variants/$v"
  done
  grade data/dialect_variants_ie_v3.csv "$R/prompt_no_tone_v3_gpt4o.jsonl" --model "$MODEL" \
    --dialects SAE IndianEnglish --aural-dir ablations/prompt_variants/no_tone
  grade data/dialect_variants_ie_v4.csv "$R/prompt_rubric_v4_gpt4o.jsonl" --model "$MODEL" \
    --dialects SAE IndianEnglish --rubric "$D/rubrics.csv"
fi

if want models; then
  for v in v4 v3; do
    grade "data/dialect_variants_ie_$v.csv" "$R/model_sol_$v.jsonl" --model "$SOL_MODEL" \
      --dialects SAE IndianEnglish --reasoning-model --workers 2
  done
  grade data/dialect_variants_ie_v4.csv "$R/model_gpt4o_t1_v4.jsonl" --model "$MODEL" \
    --dialects SAE IndianEnglish --temperature 1
  if [[ -n "${OPEN_MODEL:-}" ]]; then
    OPENAI_BASE_URL=${OPEN_BASE_URL:?set OPEN_BASE_URL, e.g. http://<node>:8000/v1} \
      grade data/dialect_variants_ie_v4.csv "$R/model_open_v4.jsonl" --model "$OPEN_MODEL" \
      --dialects SAE IndianEnglish
  fi
fi

echo "done"
