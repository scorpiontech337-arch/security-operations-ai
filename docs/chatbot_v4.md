# V4 chatbot foundation (additive development branch)

The V3 engine, existing chat API and frontend on main are frozen. This
branch only adds files. The standalone FastAPI entry point reuses the
existing authenticated identities and PostgreSQL checkpoint infrastructure.
It does not modify the legacy service or use alternate raw SQL execution.

## Run

After installing the existing backend requirements, configuring application
PostgreSQL (including migrations), business MariaDB, LLM and Qdrant as
appropriate:

```sh
cd backend
uvicorn app.chatbot_v4.main:app --host 127.0.0.1 --port 8001
```

Use the existing login endpoint, then POST /api/v4/chat with a bearer token:
```json
{"message":"How many active guards are there?"}
```
Reuse the returned UUID thread_id for subsequent turns:
```json
{"message":"unke names bhi batao","thread_id":"<returned UUID>"}
```
The authenticated identity, role, business-user mapping and UUID namespace
memory; clients cannot choose a role or user ID in their request. The API
uses a PostgreSQL advisory transaction lock and rejects a concurrent turn.
The standalone service has not yet been wired to the existing frontend.

## Graph and memory

Language understanding -> one of eight compiled intent subgraphs -> global
response controller. TEXT_TO_SQL passes the resolved question and the
authenticated role and business user ID to a new instance of the unchanged
V3 engine; all SQL safety controls remain inside it. No answer/data rows
are sent to a response LLM. For document questions, retrieval is permission
filtered and citation/number checks are applied. Hybrid queries return
separate evidence and explicitly say that the cross-source conclusion is
unverified. Tabular reports rerun the prior question; CSV/XLSX are supported
with formula escaping; PDF requires the existing fpdf2 dependency and
compatible text. No silent Unicode substitution.
 
A separate checkpoint graph persists the active resolved source question(s),
pending clarification, and eight recent turn metadata entries, not SQL,
result rows or report bytes. Greetings do not overwrite the current topic.
Failed requests/ambiguous questions clear the previous active scope.
New topic routing and follow-up resolution are handled by deterministic
fast paths and a structured NLU LLM call. Model-based filter/date/entity
understanding is not proven correct: ambiguity should fail closed and
requires a larger multilingual corpus. Fresh queries describe the previous
population, not an immutable snapshot of previous IDs. Role changes
isolate old context. Production retention/deletion policy, historical
retrieval, timezone rules, and multi-worker deployment validation remain
to be completed.

## Test

```sh
cd backend
PYTHONPATH=. python -m pytest --noconftest -q tests/test_chatbot_v4.py tests/test_langgraph_v2.py tests/test_v3_metrics.py
```

Before scratch workspace maintenance, 1,046 selected tests (17 V4, 5
legacy graph, 1,024 metric tests) passed; a real Gemini/MariaDB, in-memory
checkpoint smoke found 2 active guards, their two names and one unassigned
shift. The shift result was initially name-only. The source was reconstructed
after scratch cleanup and the final explicit shift projection guard is
not live-reverified. The restored code is syntax-checked; rerun the full
suite on the deployment dependencies. No production-wide accuracy claims,
actual PostgreSQL persistence integration, Qdrant corpus results, frontend
integration, or cross-source rule evaluator are certified at this point.

## V4 orchestration upgrade (2026-12-31)

This upgrade is limited to the V4 application, V4 tests, and this document.
The V3 SQL engine, semantic definitions, read-only execution service, and
legacy API remain unchanged.

- Roman Urdu shorthand and common help requests use local language/routing
  rules. The four-turn greeting/help/count/list flow requires no NLU LLM
  calls; the existing V3 planner still generates the database queries.
- Explicit list follow-ups over an identifiable prior population request
  only matching IDs and names, with an output contract. Grouped or unknown
  populations require clarification. No broader permissions, raw SQL
  bypass, or implicit sensitive-column selection is introduced.
- Active guard population follows the confirmed business definition:
  still-employed guard-role users, independent of employment stage (which
  includes probation). Legacy stored question wording is handled separately
  rather than silently changing its requested population.
- Clarifications of an existing scope can retain the verified source
  question for an immediate explicit names/list response. Failed DB queries,
  unrelated requests, and role changes must not reopen old scope.
- Database adapter distinguishes security validation, denied permissions,
  sensitive data, row scope, provider, connection, query validation, and
  result verification failures. No raw provider error or SQL is returned.
  Known output contracts are checked again at the V4 response boundary.
  Transient provider retries remain bounded; permissions are never retried
  with a different role or automatically bypassed.
- Known scalar count responses and short ID/name lists have deterministic
  localized rendering. Other results retain original labels and values.
  Per-stage timings are additive in the response's timing_ms field.
- Complex multilingual questions still use the structured NLU model;
  semantic accuracy on arbitrary follow-ups is not guaranteed. The global
  response controller still never sends DB rows to a response LLM.

### Verification

Run the scoped tests from the backend directory:

```sh
PYTHONPATH=. python -m pytest -q tests/test_chatbot_v4*.py tests/test_langgraph_v2.py tests/test_v3_metrics.py
```

The expansion suite contains 200 parameterized acceptance cases (40 language,
30 routing, 50 contextual list, 30 database/document/hybrid, 20 failure
diagnostics, 20 security/isolation, 10 report) and additional focused
regression tests. Most use fixture adapters, not live services. The full
scoped suite is not a measure of production semantic accuracy.

A live Gemini model test used the actual V3 SQL planning, catalog, validator,
and verification path in one V4 thread. The execution callable was replaced
only in the test process with read-only SQLite containing the relevant
users/roles fields from the supplied database dump; the app's PostgreSQL
checkpoint was replaced by LangGraph InMemorySaver. Fresh MariaDB/PostgreSQL
installation was blocked by package download errors. The restored data's
independent active guard reference was two rows; both generated queries
matched count and ID/name rows. All four turns passed, and no NLU provider
calls were needed. This does not certify a live MariaDB/PostgreSQL/Qdrant or
production deployment.
