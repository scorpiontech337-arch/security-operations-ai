# V4 phases 1–3: semantic interpretation, memory and knowledge

These are V4-only additions. They do not change V3 generation, validation,
SQL compilation, model config, execution, RBAC, or the eight intents.

## Phase 1: structured semantics
The NLU result can carry an optional structured semantic scope with a
population and dynamically named constraint slots. Changes/removals must
cite exact spans of the current message. On follow-ups, existing constraints
are merged by trusted code; absent deltas preserve them. Numeric predicates
must be present in the current or referenced request, not turn IDs or
knowledge metadata. The resolved natural-language request carries any
missing scope requirements into the existing V3 engine. It is never SQL.

This identifies lost filters, but a source span cannot establish translation
equivalence or validate the resulting SQL. It is not an independent semantic
verification system (Phase 4). Provider responses with optional nulls are
normalized; malformed populated data still fails closed. The original
structured response without semantic scope remains compatible with existing
callers/checkpoints; it does not receive deterministic scope reconciliation.
Hybrid planning remains independent, rather than applying the same constraints
blindly to both data sources.

## Phase 2: scoped conversation memory
The current thread retains the last 24 user topic descriptions/statuses and
up to 12 structured verified scope snapshots, isolated by user/role/business
identity/thread. It may select an explicitly referenced verified topic.
A failed request can be explicitly retried as a request only; its results
are never considered verified. Generic failed follow-ups still clarify rather
than falling back to unrelated previous results. General-chat recall renders
the stored topics/statuses programmatically, without a database query.
No result rows, documents, generated answers or report bytes are checkpointed.
Restricted requests are omitted from topic history. Thread retention and
deletion policies remain a production security task.

## Phase 3: read-only business vocabulary
The model receives role-filtered terms from the frozen existing semantic
registry and metric descriptions. Confirmed definitions retain provenance;
inferred fixture-derived definitions are terms only, and metric meanings
remain provisional. No example question/SQL, raw rows or SQL hints are
passed to NLU. The model must not use vocabulary as authority to invent
filters or infer facts. V3 is still the only database execution path.

## Test protocol
Run `python scripts/regression_gate.py` plus a matched live evaluation
against the Phase 0 reference. New tests in
`backend/tests/test_chatbot_v4_semantic_memory.py` exercise generic
populations, constraint inheritance and removal, unsupported source spans,
explicit topic selection, failure/retry, recall, privacy boundaries,
provider optional-field format and role-filtered knowledge.

A staging branch may contain a candidate before the live gate is clear.
Do not merge/release it on the basis of passing fixture tests alone.
