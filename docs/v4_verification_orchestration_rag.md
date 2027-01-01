# V4 phases 4–6: independent review, dynamic routing and grounded evidence

The default production V4 application uses the advanced path; V3 source,
schema registry, authorization, query compiler, and execution paths are frozen.
Older injected test fixtures can still use the compatibility path; the new
advanced tests explicitly exercise the default production graph with scripted
provider responses and injected read-only adapters. No benchmark questions,
answers or SQL are in runtime code.

## Phase 4: semantic review
A distinct verification-task model call reviews the original user message
against NLU and scoped prior topics when context is ambiguous, the route is
unresolved, or cross-source/report planning is required. An already validated
ordinary request is not rewritten by a second model unnecessarily. A proposed
correction is validated through the same original
NLU contract, including source-backed scope deltas and numeric restrictions.
A deny cannot be reversed by the reviewer. Greetings/capability requests
do not invoke a data tool. Invalid/uncertain reviews clarify.

After successful V3 execution, a second verification-task model sees the
SQL, requested scope, projected column names and row count, not result rows.
It checks population, relationships, temporal logic, grouping and output
meaning. One bounded retry can use a natural-language correction through
the unchanged V3 engine; a failed structural query may receive one fresh
attempt requesting explicit projection aliases. Every V3 validation and
permission check still applies. Denied results are never retried. A failed
or uncertain semantic review withholds result rows and reports. This is an
additional model-based assurance, not independent ground-truth proof or
a guarantee that an empty result is correct. Provider cost/latency increases.

## Phase 5: LangGraph bounded dynamic execution
The eight external intents are unchanged. A validated review selects a
finite graph plan from typed nodes (DB, documents, policy dependency,
comparison, report). Conditional graph edges advance the plan; compiled
leaf subgraphs run the frozen engine and document service. Independent hybrid
requests can use both evidence sources; policy-dependent requests retrieve
the policy first and stop if evidence is unavailable or unsupported. An
explicit hybrid export may render the database evidence after successful
comparison, labeled as database evidence, not a complete narrative report.
The original NLU question, not a freshly derived policy threshold, is
checkpointed for later turns. No model-generated tool names or SQL are
executed directly. The graph executes steps serially for bounded coordination.

## Phase 6: grounded documents and hybrid reasoning
Existing RAG retrieval remains role/owner filtered at Qdrant, with additional
bounded canonical/original-language retrieval (where applicable),
deduplication and reranking. Each answer is built from structured claims,
exact passage quotations and deterministic claim-specific numeric/citation
checks, then independently reviewed for entailment, conditions, version
conflict and applicability. No policy answer is fabricated if retrieval,
evidence or review fails. Version dates are included when present in retrieval
metadata; the existing store does not supply authoritative version metadata,
so applicability review remains conservative and no full version management
system is claimed.

A policy-dependent task supports only an unconditional numerical min/max
rule with cited quote, metric, scope, unit and independently reviewed
natural-language database request. It must stop before querying if evidence
is unavailable, conflicting, qualitative or conditional. Independent hybrid
comparisons support scalar and grouped numeric thresholds via reviewed
column mappings and exact quoted thresholds; actual calculations operate
locally on database rows, never sending row values to the provider. Failure
to establish equivalence returns separate evidence/partial status.
Multi-condition rule engines and unrestricted policy interpretation remain
outside this bounded feature.

## Validation
Run the Phase 0 gate and independently review a matched live regression
run before release. Existing MySQL/Qdrant availability limitations apply.
Synthetic passages can test the document generation/review path, but do
not establish real company-policy retrieval accuracy. Keep the candidate
in draft until live and infrastructure checks succeed. Do not relax existing
projections or authorization to make tests pass.
