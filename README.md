# Security Operations AI — V2 development milestone

A security-services AI assistant with FastAPI, React, LangGraph, MariaDB
Text-to-SQL, document retrieval, spreadsheet analysis, and conversation memory.
Based on the owner's existing security-company assistant source. This is a
**development checkpoint, not a production-certified release**.

## V2 changes

- Schema-only catalog reconciled against the supplied DDL: 100 tables,
  159 foreign-key constraints. No business database rows are included.
- Adaptive schema linker selects complete FK paths with a role-filtered graph.
- Optional structured relational compiler for administrators: verified FK joins,
  typed filters, grain checks, fan-out rejection, independent metric CTEs.
- English, Urdu and Roman Urdu query-normalization improvements.
- Fail-closed internal-table restrictions, guard personal-row checks and
  result verification; no live sample rows in planning prompts.
- Existing document RAG, spreadsheet workflow, authentication and admin UI
  retained; these paths need full integration/regression testing.

## Run locally

```bash
bash scripts/install_linux.sh --check
bash scripts/install_linux.sh --system
bash scripts/install_linux.sh
# configure .env with private credentials and LLM provider keys
bash scripts/setup_databases.sh /private/path/to/business_dump.sql
bash scripts/start.sh
bash scripts/status.sh
```

Open http://127.0.0.1:8000 after readiness checks. See
[deployment](docs/deployment.md) and [architecture](docs/architecture.md).
Use an isolated test database and read-only business DB credentials.
Keep the database dump, documents, credentials, private benchmarks and
evaluation outputs out of this public repository.

## Verification

```bash
PYTHONPATH=backend python -m unittest discover -s backend/tests -p 'test_*_v2_stdlib.py' -v
python -m compileall -q backend scripts
```

The local checks exercise the compiler using synthetic SQLite fixtures, not
the real MariaDB instance or model. Live LLM/SQL, document retrieval,
frontend builds and end-to-end accuracy are **not verified for V2**.
The historical evaluation corpus and outputs are intentionally not included.
The objective is high measured accuracy, not a guarantee of 100% accuracy.
Use a held-out corpus and independently reviewed reference SQL; report
failures, denials, clarification and unscored cases separately.

See the [100-question draft challenge and scorer](benchmark/README.md). Ten draft reference queries are included; all references require independent review before scoring.

Refer to [current limitations](docs/known_limitations.md).
