# V4 generic model-driven chatbot

The V3 Text-to-SQL engine, existing legacy API, semantic definitions and
frontend on main remain frozen. V4 is a separate orchestration service.
No production user-question examples, entity-specific question routes,
spelling dictionaries, predefined database requests, expected SQL or
business answers exist in the V4 NLU/response/controller logic.

## Run

With the existing backend dependencies, application PostgreSQL migrations,
read-only business MariaDB, model provider and Qdrant configured:

```sh
cd backend
uvicorn app.chatbot_v4.main:app --host 127.0.0.1 --port 8001
```

Use the existing authenticated login, then POST to `/api/v4/chat` with the
bearer token and a JSON message. Reuse the returned `thread_id` UUID for
subsequent turns. Authenticated identity, role and business-user mapping
namespace memory; clients cannot select their role. PostgreSQL advisory
transaction locking rejects simultaneous turns for the same owner thread.

## Architecture

1. Every incoming message, including greeting and help, goes through the
   same structured NLU model call. It returns language, one of eight
   intents, independent or contextual source questions, requested report
   format, and (only for non-data requests) an optional conversational reply.
2. Trusted code verifies the typed response, source requirements, reference
   availability and numeric preservation. Single-source intents use the one
   canonical resolved question, not a second paraphrase. Invalid output or model failure
   fails closed to clarification; there is no question-specific fallback.
3. The unchanged V3 engine receives the model-rewritten natural-language
   database request and authenticated authorization parameters. It generates,
   validates and executes SQL. V4 does not write SQL or bypass validation.
4. The document adapter uses authorized retrieval and evidence grounding;
   hybrid orchestration obtains both sources independently. A general
   numeric evidence comparator only verifies directly matching scalar,
   explicit metric/scope thresholds, otherwise marks the conclusion partial.
5. A report re-executes the source scope. Formula-safe CSV/XLSX and supported
   PDF/table generation remain available.
6. A global response controller renders actual returned columns and values
   generically, without entity-specific answers or count aliases. Normal
   conversational replies come from the NLU model, not canned replies.
   Fixed status/error messages, intent enums, authentication and safety
   rules are retained. No database rows are sent to a response model.
7. The separate checkpoint graph stores only the last verified source
   question(s), requested scope, immediately pending clarification and
   recent intent/status metadata. It never stores result rows or SQL in
   conversational memory. A query is executed afresh rather than replaying
   historical data. Failed queries cannot become verified context.

## Tests and scope

Run:

```sh
PYTHONPATH=. python -m pytest -q tests/test_chatbot_v4*.py tests/test_langgraph_v2.py tests/test_v3_metrics.py
```

The generic design replaces tests asserting the former fixed natural-language
fast paths with structured-model contract, isolation, data projection,
numeric preservation, response, retry, grounding and report tests.
Fixtures may contain explicit example inputs and expected behavior; no
fixture is imported by production. The scoped suite is not a live semantic
accuracy benchmark.

On 2026-12-31, the live Gemini model routed all four original same-thread
messages (greeting, help, data count, follow-up list). The real V3 planner
and validator generated two SELECTs, independently matched to the count
and list in the restored database dump. Database execution used only a
read-only SQLite projection of relevant dump tables with InMemorySaver;
MariaDB/PostgreSQL package installation was blocked by download errors.
This is not a live MariaDB or production deployment certification.
The model-driven design also adds provider latency to greeting/help.
Complex unseen requests and actual deployment integration still require
independent end-to-end evaluation against business data and documents.
