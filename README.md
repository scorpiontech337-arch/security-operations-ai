# Security Operations AI — V2 validated development milestone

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

After installing dependencies, reproduce the offline checks:

```bash
bash scripts/verify_v2.sh --dump /private/path/to/business_dump.sql --as-of 2026-12-29
```

See the [100-question challenge and scorer](benchmark/README.md) and
[verification report](docs/evaluation_summary.md). All 100 draft references
executed against an in-memory SQLite shadow of the supplied dump and pass
SQLGlot validation. Selected backend tests: 89/89; benchmark tests: 10/10.
Pipeline replay: 120/120 (injected SQL plus mocked translation), not model
accuracy. Schema linking and English database routing cover all 100 challenge
questions, which were used to tune the system.

The live LLM/MariaDB and actual document corpus have not been evaluated.
The client SQL role is denied until verified customer-level row scoping is
implemented. See [current limitations](docs/known_limitations.md).
