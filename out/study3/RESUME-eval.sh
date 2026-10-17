#!/bin/bash
# Resume the study-3 evaluation paused 2026-10-16 20:40 BST. T0s evaluated with
# AA_T0_SHARED=1 since START=1792159767 (2026-10-16 15:09 BST) and failing any check
# are re-evaluated alone afterwards (amendment pending).
cd ~/Documents/repos/agent-abstractions
LOG=out/study3/full-run.log; START=1792159767
{ echo "=== eval resume (AA_T0_SHARED=1, workers 10) $(date)"
  AA_T0_SHARED=1 PYTHONUNBUFFERED=1 caffeinate -ims uv run aa chain evaluate --all --study 3 --workers 10
  echo "=== eval done rc=$? $(date)"
  R=$(uv run python scripts/study3_t0_recheck.py $START); echo "$R" > out/study3/t0-recheck-alone.txt
  echo "=== T0 recheck alone: $(echo "$R" | grep -c .) steps $(date)"
  [ -n "$R" ] && PYTHONUNBUFFERED=1 caffeinate -ims uv run aa chain evaluate --study 3 --workers 1 --force $R
  echo "=== T0 recheck done rc=$? $(date)"
  uv run aa tables3 --runs runs3 --out out/study3; echo "=== tables rc=$? $(date)"; } >> $LOG 2>&1
