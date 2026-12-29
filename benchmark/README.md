# 100-question SQL challenge

- questions.md: 100 complex questions spanning ten operational domains.
- reference_draft.json: 100 independently authored draft SQL references,
  explicit output columns, ordering rules, and notes for ambiguous definitions.
- language_variants.json: ten Urdu and ten Roman Urdu equivalents.
- offline_reference_check.py: literal-only parsing of a private MariaDB dump
  into an in-memory SQLite shadow; removes sensitive columns, executes
  references, and reports counts only.
- replay_pipeline.py: real SQL engine/linker/validator with INJECTED reference
  SQL, not an actual language model. This is a pipeline integration test.
- score.py: original strict live scorer.
- live_audit.py: V3 resumable, aggregate-only private log with separate non-empty/empty/language breakdown. The supplied challenge is not held out for V3.

## Offline verification

```bash
bash scripts/verify_v2.sh --dump /private/path/to/business_dump.sql --as-of 2026-12-29
```

Without --dump only empty-schema execution is checked. SQLite is not MariaDB:
the shadow is a portable approximation, not a proof of MariaDB compatibility.
The offline checker never runs SQL supplied by the dump, persists row data or
prints query results. The uploaded dump was not committed.

## Live benchmark

Before scoring, an owner/SME must review all reference SQL and the interpretation
of every question. For example, "completed patrol" is inferred from an end
timestamp because the sample status field is synthetic, and "active" payroll
headcount is a current snapshot rather than historical headcount. Financial
aggregates assume the fixture has a common currency. Review in-scope statuses,
time boundaries, and business meaning before using these for real decisions.

Configure the read-only **test** MariaDB and provider in .env. Run:

```bash
PYTHONPATH=backend python benchmark/score.py --reference /private/reviewed.json --confirm-test-db --language all --as-of 2026-12-29
```

Use a frozen snapshot and an agreed reporting date. The scorer passes the
question, output column names and clarified business assumptions, never the
reference SQL or its rows, to the model. It compares whole rows including
duplicates and NULLs; column positions and ordered result rows (where needed)
are checked. Strict numeric comparison can yield false negatives for
equivalent presentations. Only successful reference-result comparisons count
as passes. Unscored, denied, clarification, invalid, truncated and error cases
are reported separately. The 100 English and 20 language variant cases are
not a held-out corpus for schema linking because the linker was improved using
this challenge. Create independently held-out questions for generalization.

The benchmark does not certify document retrieval, actual provider quality,
production security, or deployment performance.
