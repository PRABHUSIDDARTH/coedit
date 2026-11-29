#!/usr/bin/env bash
# C3 and C4 of docs/doclm/V3_PLAN.md: train v3, apply the registered variant rule, evaluate once.
# Needs a free GPU. It does not stop or start any other process: free the GPU yourself first.
# Safe to rerun after an interruption: finished steps are skipped, training resumes from its last
# checkpoint, evaluation skips replies already saved.
#
#   bash scripts/doclm/run_v3_gpu.sh smoke   # dev3 only: four-adapter switching, v2 in v3's slot
#   bash scripts/doclm/run_v3_gpu.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

PY="$HOME/doclm-env/bin/python"
BASE="$HOME/doclm-models/Phi-4-mini-instruct"
DATA="$HOME/doclm-data/v3"
RUN="$HOME/doclm-runs/v3-lora"
VARIANT="$HOME/doclm-runs/v3-lora-e3"
EVAL="$HOME/doclm-runs/v3-eval"
CHOSEN="$EVAL/CHOSEN_ADAPTER.txt"
NEEDED_MIB=10000

free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1)
if ((free < NEEDED_MIB)); then
  echo "STOP: only ${free} MiB of GPU memory is free; ${NEEDED_MIB} MiB are needed." >&2
  echo "Processes on the GPU:" >&2
  nvidia-smi --query-compute-apps=pid,used_memory,process_name --format=csv >&2
  exit 4
fi
(cd "$DATA" && sha256sum -c --quiet SHA256SUMS)

if [[ "${1:-}" == smoke ]]; then
  out="$HOME/doclm-runs/v3-smoke/$(date +%Y%m%d-%H%M%S)"
  echo "smoke output: $out"
  exec "$PY" -B scripts/doclm/eval3_run.py smoke --data "$DATA/dev.jsonl" --model "$BASE" \
    --v1c-adapter "$HOME/doclm-runs/v1c-lora/adapter" \
    --v2-adapter "$HOME/doclm-runs/v2-lora/adapter" --out-dir "$out"
fi
[[ $# -eq 0 ]] || { echo "usage: $0 [smoke]" >&2; exit 2; }
mkdir -p "$EVAL"

train() { # out-dir epochs
  if [[ -f "$1/adapter/adapter_config.json" ]]; then
    echo "already trained: $1"
    return
  fi
  mkdir -p "$1"
  local started=$SECONDS sampler status=0
  echo "training start: $(date -Is)" | tee -a "$1/train.log"
  # whole-GPU memory once a second, desktop processes included
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 1000 >>"$1/vram_mib.log" &
  sampler=$!
  "$PY" -B scripts/doclm/train_lora.py --data "$DATA" --model "$BASE" --out "$1" \
    --epochs "$2" 2>&1 | tee -a "$1/train.log" | grep -E '^(GPU|train |rows|step |DONE)' || status=$?
  kill "$sampler"
  wait "$sampler" 2>/dev/null || true
  echo "training end: $(date -Is) (pipeline exit $status)" | tee -a "$1/train.log"
  echo "peak whole-GPU memory sampled: $(sort -n "$1/vram_mib.log" | tail -1) MiB" |
    tee -a "$1/train.log"
  ((status == 0)) || return "$status"
  echo "wall-clock including loading: $((SECONDS - started)) s" | tee -a "$1/train.log"
}

summary() { # out-dir key
  "$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' \
    "$1/train_summary.json" "$2"
}

if [[ ! -f "$CHOSEN" ]]; then
  train "$RUN" 2
  pick="$RUN"
  if [[ "$(summary "$RUN" best_step)" == "$(summary "$RUN" total_steps)" ]]; then
    echo "variant triggered: the planned run's best checkpoint is its final step"
    train "$VARIANT" 3
    pick=$("$PY" -I -c 'import sys; a,b,x,y=sys.argv[1:]; print(b if float(y)<float(x) else a)' \
      "$RUN" "$VARIANT" "$(summary "$RUN" best_eval_loss)" "$(summary "$VARIANT" best_eval_loss)")
  else
    echo "variant not triggered"
  fi
  # fixed here, before any model sees eval3
  echo "$pick/adapter" >"$CHOSEN"
fi
V3=$(<"$CHOSEN")
echo "v3 = $V3"

run_set() { # name data hash-file
  if [[ -f "$EVAL/$1/REPORT.txt" ]]; then
    echo "already evaluated: $1"
    return
  fi
  "$PY" -B scripts/doclm/eval3_run.py set --name "$1" --data "$2" --hash-file "$3" \
    --model "$BASE" --v1c-adapter "$HOME/doclm-runs/v1c-lora/adapter" \
    --v2-adapter "$HOME/doclm-runs/v2-lora/adapter" --v3-adapter "$V3" --out-dir "$EVAL/$1"
}

# eval2 goes first: eval3 is run once, so the harness must first give base, v1c and v2 their
# recorded eval2 means again
run_set eval2 "$HOME/doclm-data/v2/eval2.jsonl" docs/doclm/EVAL2_HASH.txt
if ! grep -q 'means reproduced: YES' "$EVAL/eval2/REPORT.txt"; then
  echo "STOP: eval2 means for base, v1c and v2 were not reproduced; eval3 has not been run." >&2
  exit 5
fi
run_set eval3 "$DATA/eval3.jsonl" docs/doclm/EVAL3_HASH.txt

if [[ ! -f "$EVAL/heldout/REPORT.txt" ]]; then
  "$PY" -B scripts/doclm/eval3_run.py heldout --data scripts/doclm/data/heldout.v1.jsonl \
    --model "$BASE" --v3-adapter "$V3" \
    --v2-outputs "$HOME/doclm-runs/v2-lora/heldout_outputs.v2.jsonl" --out-dir "$EVAL/heldout"
fi

"$PY" -B scripts/doclm/eval3_run.py verdict --eval3 "$EVAL/eval3" --eval2 "$EVAL/eval2" \
  --heldout "$EVAL/heldout" --out "$EVAL/VERDICT.txt"
