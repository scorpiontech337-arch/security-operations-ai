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
