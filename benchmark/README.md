# Running the challenge

100 draft questions are in questions.md. reference_draft.json includes ten
starter reference queries, **not approved answers**. Before evaluating, a
database subject-matter expert must independently review the prompt, output
columns in order, join grain, predicates and business status definitions,
fix ambiguous questions and supply all 100 references. Freeze the database
snapshot and date-dependent windows. A draft score is not a validated score.

After configuring a separate read-only test database and LLM provider:

```bash
PYTHONPATH=backend python benchmark/score.py --reference /private/reviewed.json --confirm-test-db
```

The scorer executes approved reference SELECTs and the engine's answer against
the same database. It compares complete rows (including duplicates and nulls),
with an optional ordering requirement. It outputs only aggregate status and
timing, not row contents. Unscored, denied, invalid, truncated and failed cases
never count toward the 100 successful answers. Strict column position and
numeric comparison can yield false negatives for equivalent presentations;
inspect such cases privately. This tests the SQL engine, not the LangGraph
routing, multilingual answer surface or document RAG. Evaluate those separately.
