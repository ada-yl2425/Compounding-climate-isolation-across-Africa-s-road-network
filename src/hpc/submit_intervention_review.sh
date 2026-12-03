#!/bin/bash -l
# Submit only after the isolated physical-road unit suite passes.
set -euo pipefail
: "${AFRICA_CODE_ROOT:?}" "${RUN_ROOT:?}" "${PYTHON_BIN:?}" "${NETWORK_JOB:?}" "${SPEED_FINAL_JOB:?}" "${PHYSICAL_ROADS:?}" "${CITIES:?}" "${SPEED_ROOT:?}" "${REGISTRY:?}" "${CLIMATE_REGISTRY:?}"
export PYTHONPATH="$AFRICA_CODE_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
if [[ "${AFRICA_LEGACY_MODULES:-0}" == 1 ]]; then
  module load geopandas/0.14.2-foss-2023a python-igraph/0.11.4-foss-2023a Arrow/16.1.0-gfbf-2023b
fi
cd "$AFRICA_CODE_ROOT"
"$PYTHON_BIN" -m pytest -q test/test_physical_interventions.py test/test_intervention_gate.py test/test_physical_percolation.py test/test_future_physical_rankings.py
"$PYTHON_BIN" -m hpc.physical_interventions tasks --output "$RUN_ROOT/config" --random-repetitions 100
mkdir -p "$RUN_ROOT/logs"
cd "$RUN_ROOT/logs"
COMMON="AFRICA_CODE_ROOT=$AFRICA_CODE_ROOT,RUN_ROOT=$RUN_ROOT,PYTHON_BIN=$PYTHON_BIN"
SCORES="$RUN_ROOT/results/intervention_scores/physical_road_scores.parquet"
BASELINE="$RUN_ROOT/results/intervention_scores/baseline.json"
SCORE_JOB=$(qsub -W "depend=afterok:$NETWORK_JOB" -v "$COMMON,PHYSICAL_ROADS=$PHYSICAL_ROADS,CITIES=$CITIES" "$AFRICA_CODE_ROOT/src/hpc/pbs_physical_intervention_score.pbs")
ARRAY_JOB=$(qsub -J '0-25%4' -W "depend=afterok:$SCORE_JOB" -v "$COMMON,SCORES=$SCORES,CITIES=$CITIES,BASELINE=$BASELINE,TASK_TABLE=$RUN_ROOT/config/intervention_tasks.txt" "$AFRICA_CODE_ROOT/src/hpc/pbs_physical_intervention_array.pbs")
SUMMARY_JOB=$(qsub -W "depend=afterok:$ARRAY_JOB" -v "$COMMON" "$AFRICA_CODE_ROOT/src/hpc/pbs_physical_intervention_summary.pbs")
FUTURE_JOB=$(qsub -J '0-6%2' -W "depend=afterok:$SCORE_JOB:$SPEED_FINAL_JOB" -v "$COMMON,SCORES=$SCORES,SPEED_ROOT=$SPEED_ROOT,REGISTRY=$REGISTRY,CLIMATE_REGISTRY=$CLIMATE_REGISTRY" "$AFRICA_CODE_ROOT/src/hpc/pbs_future_physical_rankings.pbs")
printf 'SCORE_JOB=%s\nINTERVENTION_ARRAY_JOB=%s\nSUMMARY_JOB=%s\nFUTURE_ARRAY_JOB=%s\nRUN_ROOT=%s\n' "$SCORE_JOB" "$ARRAY_JOB" "$SUMMARY_JOB" "$FUTURE_JOB" "$RUN_ROOT"
