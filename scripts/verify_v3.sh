#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/backend${PYTHONPATH:+:$PYTHONPATH}"
python -m compileall -q backend scripts benchmark
python -m pytest --noconftest -q \
 backend/tests/test_v3_metrics.py backend/tests/test_sql_validator.py backend/tests/test_permissions.py \
 backend/tests/test_relational_v2_stdlib.py backend/tests/test_schema_graph_v2_stdlib.py \
 backend/tests/test_validator_scope_v2.py backend/tests/test_gateway_providers.py \
 backend/tests/test_langgraph_v2.py benchmark/test_score.py benchmark/test_reference.py
python benchmark/offline_reference_check.py "$@"
