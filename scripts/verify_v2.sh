#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/backend"
export JWT_SECRET="${JWT_SECRET:-$(python -c 'import secrets; print(secrets.token_hex(32))')}"
python -m compileall -q backend scripts benchmark
python -m pytest --noconftest -q \
  backend/tests/test_sql_validator.py backend/tests/test_permissions.py \
  backend/tests/test_relational_v2_stdlib.py backend/tests/test_schema_graph_v2_stdlib.py \
  backend/tests/test_validator_scope_v2.py backend/tests/test_grounding_v2_stdlib.py \
  backend/tests/test_langgraph_v2.py backend/tests/test_gateway_providers.py \
  backend/tests/test_config.py backend/tests/test_rerank.py
python -m unittest discover -s benchmark -p 'test_*.py'
python benchmark/offline_reference_check.py "$@"
python benchmark/replay_pipeline.py "$@"
