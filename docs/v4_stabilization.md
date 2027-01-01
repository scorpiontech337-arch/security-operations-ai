# V4 stabilization candidate

The Phase 4–6 draft remains unmerged. This candidate restores the validated
single-source path for low-complexity queries without modifying the V3 engine,
authorization, query validator, semantic registry, schema catalog or execution
service. It is a regression correction, not a release certificate.

- A successful V3 single-table query without joins, nested queries, grouping,
  windows or policy dependency keeps the original assurance. It does **not**
  receive a new model-verification label. Complex SQL and hybrid queries
  retain independent review. Denials, projection mismatches, and failed
  upstream verification still withhold data. A model-approved query is not
  ground-truth proof.
- A validated ordinary NLU route or standalone report is not routinely
  rewritten by another model. The NLU emits typed hybrid planning metadata.
  Ambiguous scope may still be reviewed. Hybrid policy filtering must use
  quoted evidence; independent comparisons still require both verified
  sources.
- Request context from a failed, non-denied turn is stored separately from
  successful topic scope. An explicit model-identified reference to that
  failed request can recover intent and re-query the source, not its results.
  No database result rows or derived policy thresholds are checkpointed.
- Existing language detection helps disambiguate Urdu script and Latin-script
  Roman Urdu. Provider numeric policy thresholds are normalized to decimal
  strings and still checked against exact quotes. A bounded retry for a
  concrete failed generation retains the original user scope.
- Provider calls are coordinated at a minimum interval in the stabilized
  path. Existing authentication, ACL and fail-closed handling remain intact.

The default built-in engine uses this stabilization policy. The prior strict
review path remains selectable with `stabilized=False`; injected fixture
engines can explicitly select `stabilized=True` to exercise production
policy. Existing baseline tests are retained, and new tests exercise the
risk-based path explicitly.

Release gates: regression inventory and frozen-source hashes must match;
compare the same live thread against source data and exercise unseen cases,
including no evidence and denied requests. SQLite shadow executions are not
a native MariaDB/MySQL or real Qdrant integration certificate. No live
provider percentage guarantees accuracy on untested questions.

Complex-query repair additionally accepts a provider's bounded prose reason
only for negative verdicts, never as a positive decision. The reviewer sees
authorized related schema metadata, not row values. Repair prompts preserve
original scope, reject newly quoted literals, and every modified candidate
must undergo final independent review. Policy comparison operator aliases
are normalized only for an explicit inclusive bound in the quoted passage;
exact quote and independent rule checks still apply.
