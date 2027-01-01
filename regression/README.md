# Permanent regression protocol (Phase 0)

This change is test infrastructure only. No application code, V3 SQL logic,
production prompts, schemas or permissions have been modified.

## Before editing

1. Branch from the reviewed V4 head (never develop on main).
2. Run the offline gate on the original commit:
   `python scripts/regression_gate.py --output /private/before`.
3. For behavioral changes, record live baseline evidence on a read-only
   test database, fixed clock, stable model/settings, same role and fixed
   document corpus. Do not reset the conversation between its turns.
4. Preserve V3's frozen Git objects; the pinned set also covers the semantic
   registry, schema catalog, execution and authorization files. Any change
   requires explicit owner approval and a separately reviewed baseline change.

## After editing

Run `python scripts/regression_gate.py --output /private/after`.
It rejects changed frozen paths, uncommitted edits to frozen files, missing
baseline tests, skipped tests, failed tests, duplicate test IDs and pytest errors.
New passing V4 tests are welcome. Baseline is the 1,274 successful offline
tests at 7104525; one initial setup failure (missing JWT_SECRET) was resolved
by setting a disposable test-only signing secret before the clean baseline.
The runner supplies an ephemeral signing secret and blanks provider API keys.

The GitHub Actions workflow runs the offline gate for V4 pull requests and
pushes. Configure the repository's branch protection to REQUIRE the
`offline-regression` status check and require human review of changes to
this gate, its baseline or workflow. Merely committing a workflow does not
enforce branch protection. Never weaken tests or change the baseline to
hide a regression.

## Live release evidence (separate from CI)

`live_questions.json` contains the 20 user-provided conversation turns,
not runtime routing rules. `live_reference.json` captures the previous
reviewed result categories (7 pass, 4 partial, 6 fail, 3 blocked), without
private data, credentials or response contents. The earlier run was Gemini
against SQLite reconstructed from the supplied MySQL dump, not live MySQL.
It is a development benchmark, not a production accuracy claim.

For a comparable retest, use the same snapshot fingerprint, model, role and
reference date, run all cases in one new isolated thread, keep raw SQL,
answers and evidence private, and have an independent reviewer adjudicate
each result against reference queries and business rules. Pass requires
semantic correctness (not merely equal counts). If data or services are
unavailable mark the case BLOCKED, not PASS. A verified clarification can be
appropriate; evaluate it against the actual ambiguity and prior turns.

The reviewer supplies a private JSON in the same shape as
`live_reference.json`, with candidate commit, `reviewer` (reviewer identity),
`same_thread: true`, and per-case PASS/PARTIAL/FAIL verdicts. Run on a clean
committed candidate:

```sh
python scripts/regression_gate.py --require-live --live-candidate /private/reviewed-candidate.json
```

This refuses missing/blocked verdicts, different scope, missing cases and
lower verdicts than the reference. It checks reviewed evidence metadata;
it does not itself execute the provider or establish reviewer trust.
A PASS here means no measured regression, not all known issues resolved.
For production release require a separate clean run on actual MySQL,
PostgreSQL and Qdrant with the approved policies, independently authored
held-out scenarios, adversarial and cross-user security, frontend/API
integration and concurrent-user/latency testing. Track known failures
explicitly; never call blocked cases successful. Compare old vs new
using matched infrastructure, dates and model, and keep an approved rollback
commit. No releasing changes with new unresolved regressions.

## Deliberate limits

This initial gate covers the existing service-independent suite. It does
not run infrastructure-dependent tests, certify live model output, enforce
GitHub repository settings, or prove the absence of unknown bugs. No raw
company database, private documents, logs, credentials or checkpoints are
included. Keep all run artifacts under ignored eval-results or a private path.
