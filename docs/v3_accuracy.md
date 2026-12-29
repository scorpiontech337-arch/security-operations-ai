# V3 deterministic hybrid Text-to-SQL

## What changed

V2's 120-case live audit (100 English + 10 Urdu + 10 Roman Urdu) scored
98/120 exact matches (81.67%); non-empty results were 42/63 (66.67%).
V3 targets the observed relationship, coverage, duration, and aggregation
errors, not SQL text reproduction. The original submitted MariaDB dump and
all row-level test outputs remain private.

### Runtime architecture

1. Existing language detection / translation and permission-filtered schema
   graph resolve entities. The confirmed owner rules for guard role, active
   employment and deployment remain authoritative.
2. A conservative compositional lexicon recognizes high-confidence grouped
   analytic intent. It chooses named metrics and a grain, not a stored SQL
   answer. Unrepresented requests fall back to a model-generated logical plan
   or the validated SQL path.
3. The model may also produce a structured `metric_plan` for supported grains.
   The metric registry defines independently reusable fact-grain measures,
   their explicit declared-FK paths, date basis and NULL/zero policy. No
   model-supplied SQL fragments are interpolated by the compiler.
4. Each measure is grouped separately; result frames include all dimension
   rows or only observed groups as requested. Site/severity and
   vendor/payroll-period grains are explicit special cases. Known metric
   amounts never join independent fact tables before aggregation.
5. SQLGlot security validation remains mandatory, even for compiled queries.
   The raw-SQL fallback rejects unsupported physical-table join equality,
   unrequested status predicates and explicit output-contract mismatches.
   Two schema-evident patrol site links are provisional exceptions to the
   declared-FK guard. Admin-only compiler path; other roles retain existing
   access and personal-row checks. Customer-level scoping is still not
   implemented and remains denied.
6. Compiled results check unique grain keys, nonnegative integral counts,
   output columns and an independently executed frame count. A failure
   follows the existing bounded correction loop. Fallback SQL results
   carry a **structural_only** assurance label, not semantic certification.
7. LangGraph renders database-only answers locally from executed values;
   hybrid document responses are generated separately and then combined.
   Raw database rows are not sent to the LLM response writer. Context
   rewriting sends recent user questions rather than assistant data rows.
   The API exposes the database assurance level in verification metadata.

### Metric semantics requiring owner review

- "Assigned" means guard-role users assigned to a shift, distinct within the
  requested grain. "Deployed" additionally requires confirmed status rules.
- Scheduled **person-hours** count each assignment's shift duration minus
  break. Recorded attendance hours use timestamps across all states;
  approved/paid hours are different business measures.
- Payroll month uses period start; attendance month uses work date.
- "Active employee" refers to current employment snapshot, not historical
  employment during a payroll period.
- Visitors means logged check-ins (whether or not subsequently checked out).
- Counts and additive amounts with no facts return zero; undefined average
  rating remains NULL. Currency-sensitive totals assume a common currency;
  multi-currency questions are not yet covered by the deterministic registry
  and should be clarified or analyzed by currency before business use.
- "Each vendor" includes zero-activity vendors. The draft benchmark Q08
  counts only participating vendors. This known difference is kept as a
  strict benchmark failure and requires owner confirmation; do not change the
  score or omit zero-activity vendors just to match that draft.
- A source relationship represents real association, never a coincidence of
  unrelated numeric IDs or a status inferred from an unrelated workflow.

### Safety and limits

Use isolated read-only business credentials and verify schema drift before
deploying. Set `SQL_V3_ENABLED=false` to disable V3 metric routing and
semantic fallback checks while retaining the existing SELECT-only validator
and RBAC. This is a rollback switch, not a certification of V2 correctness.

The compiler does not cover every complex SQL shape (arbitrary periods,
filters outside registered grains, ranked subsets, interval overlap,
arbitrary recursive/hierarchical queries, historical population snapshots).
The LLM can still make business mistakes in the fallback. Never treat
structural verification, empty results, or synthetic compiler checks as a
production accuracy guarantee. Actual document RAG, full authenticated
PostgreSQL/Qdrant/Redis integration and frontend deployment require
separate acceptance tests. No automatic learning from unverified model
outputs; the existing reviewed example registry stays a curated source.

## Reproduce tests

```bash
bash scripts/verify_v3.sh --dump /private/path/business_dump.sql --as-of 2026-12-29
PYTHONPATH=backend python benchmark/live_audit.py \
  --reference benchmark/reference_draft.json --confirm-test-db \
  --as-of 2026-12-29 --language all --output /private/v3_audit.jsonl
# If HTTP 429 stops a run, cool down and resume ONLY the rate-limited cases:
PYTHONPATH=backend python benchmark/live_audit.py \
  --reference benchmark/reference_draft.json --confirm-test-db \
  --as-of 2026-12-29 --language all --output /private/v3_audit.jsonl --retry-rate-limit
```

The 1,000 independently computed Python-oracle synthetic regression cases
span ten metric families and 100 seeded populated fixtures. They test
compiler semantics, not model intent accuracy. Additional tests exercise
unseen paraphrases, invalid plans, permissions, semantic fallback and
engine coverage verification. Live evaluations use the supplied snapshot
and draft review contracts; they are not an unseen holdout because the
failure families informed development. A separately reviewed, populated
held-out NL suite is still required before production acceptance.

## Live evaluation — 2026-12-29

Private snapshot restored to MariaDB 11.8.9 (100 tables, 159 declared
foreign-key relationships); 100/100 reference SQL statements executed.
Gemini 3.1 Flash-Lite was used for translation and model fallback.
The engine received the draft output contract and interpretation but not
the independent reference SQL or expected rows. Strict comparison counted
all cases including errors; only HTTP 429 cases were retried.

| Measure | V2 | V3 |
| --- | ---: | ---: |
| Overall, 120 questions | 98/120 (81.67%) | 102/120 (85.00%) |
| English | 83/100 | 87/100 |
| Urdu | 7/10 | 6/10 |
| Roman Urdu | 8/10 | 9/10 |
| Non-empty reference results | 42/63 (66.67%) | 54/63 (85.71%) |
| Empty reference results | 56/57 (98.25%) | 48/57 (84.21%) |

V3: 102 exact matches, 13 strict mismatches, 5 errors. The deterministic
metric compiler produced 20 exact matches among 21 executed metric cases;
one mismatch reflects a population interpretation (all vendors versus
vendors with assignments). It is still scored as a failure. The final
minor unsupported-intent guard and default-enabled feature flag were
regression-tested; a complete subsequent live run was not performed.
Local verification: 1,110 selected tests passed, including 1,000 seeded
compiler checks; all 100 reference statements also execute in the
private SQLite shadow. The live benchmark is not a held-out test or
production certification. Actual supplier/tenant authorization and
document corpus QA remain separate acceptance gates.
