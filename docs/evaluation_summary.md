# V2 verification report — 2026-12-29

Local testing with the supplied private dump (not committed), a SQLite shadow,
SQLGlot 27.29.0 and installed Python service dependencies:

| Check | Result |
| --- | --- |
| Reference SQL coverage | 100 / 100 drafted |
| SQLite empty schema reference execution | 100 / 100 |
| SQLite private dump reference execution | 100 / 100 |
| SQLGlot role/admin validation of references | 100 / 100 |
| Schema linker complete table recall on challenge | 100 / 100 (previous 81 / 100) |
| Table-instance recall across questions | 356 / 356 (previous 93.54%) |
| LangGraph deterministic English database routing | 100 / 100 |
| Pipeline replay with injected reference SQL | 120 / 120 (100 English, 10 Urdu, 10 Roman Urdu) |
| Selected backend tests | 89 / 89 |
| Benchmark tests | 10 / 10 |

The pipeline replay injects the reference SQL through a fake planner and uses
SQLite, so it is **not LLM or MariaDB answer accuracy**. The reference SQL is
drafted and executed but not independently approved by a business SME. The
100-question set was used to tune the schema linker and is not held out.

Actual end-to-end text-to-SQL accuracy: **not measured**. No configured
provider credentials or MariaDB server were available. Real document Q&A,
PostgreSQL persistence, vector model/index, full frontend build, concurrency
and deployment also remain unverified. A pytest/AnyIO deprecation warning was
observed; it did not fail the selected tests.
