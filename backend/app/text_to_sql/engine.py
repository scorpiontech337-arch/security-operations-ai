"""Text-to-SQL engine (spec §5.13 end-to-end workflow).

Pipeline: schema linking (deterministic) -> verified examples + semantic
definitions retrieval -> ONE structured LLM call producing a Pydantic
query plan + MariaDB SQL -> SQLGlot validation (fail closed) -> guard
row-scope check -> read-only execution -> deterministic result
verification -> bounded self-correction (max 2 retries, every attempt
re-validated; controls are never weakened to force success).

The LLM never sees the full schema, never sees hard-denied columns, and
never writes the numbers in the final summary — the summary is built
deterministically from the executed rows.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date

import sqlglot
from sqlglot import exp

from app.auth.permissions import check_table_access
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import Role
from app.execution.service import execute_sql
from app.llm.gateway import OpenRouterGateway
from app.schema_catalog.service import Catalog, load_catalog
from app.semantic_layer.definitions import (
    STATUS_VOCABULARIES,
    SYNTHETIC_STATUS_COLUMNS,
    relevant_definitions,
)
from app.semantic_layer.examples import retrieve_examples
from app.text_to_sql.linking import link_schema, tokenize
from app.text_to_sql.plan import PlanAndSQL, QueryPlan
from app.text_to_sql.validator import validate_sql
from app.text_to_sql.relational import Compiler, PlanError, RelationalCatalog
from app.text_to_sql.metrics import MetricCompiler, metric_prompt
from app.text_to_sql.intent_metrics import recognize
from app.text_to_sql import semantic_guard
from app.workflows.language import detect_language, expand_roman_urdu

MAX_CORRECTIONS = 2
FALLBACK_MODEL = "google/gemma-4-31b-it:free"


# Tables whose rows belong to an individual employee: a guard may only
# ever see their own rows in these (enforced on the validated AST).
OWN_ROW_TABLES = {"attendance_records", "leave_requests", "leave_balances", "shift_assignments", "shift_bids", "patrol_runs", "patrol_scans", "patrol_assignments"}


@dataclass
class QueryOutcome:
    status: str  # ok | clarification | denied | error
    question: str
    plan: dict | None = None
    sql: str | None = None
    rows: list[dict] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    verification: dict = field(default_factory=dict)
    summary: str = ""
    model: str | None = None
    usage: dict = field(default_factory=dict)
    attempts: int = 0
    error: str | None = None

    @property
    def sql_hash(self) -> str | None:
        return hashlib.sha256(self.sql.encode()).hexdigest()[:16] if self.sql else None


def _sanitize_error(message: str) -> str:
    """Strip literal values from an error before it goes back to the LLM."""
    message = re.sub(r"'[^']*'", "'?'", message)
    message = re.sub(r'"[^"]*"', '"?"', message)
    return message[:300]


def _extract_json(content: str) -> dict:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```[a-z]*\n?|```$", "", content, flags=re.M).strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        start, end = content.find("{"), content.rfind("}")
        if start >= 0 and end > start:
            return json.loads(content[start:end + 1])
        raise


class TextToSQLEngine:
    def __init__(
        self,
        settings: Settings | None = None,
        gateway: OpenRouterGateway | None = None,
        catalog: Catalog | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.gateway = gateway or OpenRouterGateway(self.settings)
        self.catalog = catalog or load_catalog()
        self._llm_calls = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._model_used: str | None = None
        self.reference_date = date.today().isoformat()

    # ------------------------------------------------------------------
    # LLM plumbing
    # ------------------------------------------------------------------
    def _call_llm(self, messages: list[dict]) -> dict:
        """One structured chat call; on provider failure, one attempt with
        the fallback free model. Returns the decoded response body."""
        try:
            body = self.gateway.chat(task="sql", messages=messages, structured=True)
        except AppError:
            fallback_settings = self.settings.model_copy(
                update={"openrouter_model_sql": FALLBACK_MODEL}
            )
            body = OpenRouterGateway(fallback_settings).chat(
                task="sql", messages=messages, structured=True
            )
            self._model_used = body.get("model") or fallback_settings.model_for_provider(body.get("provider") or fallback_settings.primary_provider,"sql")
        else:
            self._model_used = body.get("model") or self.settings.model_for_provider(body.get("provider") or self.settings.primary_provider,"sql")
        self._llm_calls += 1
        usage = body.get("usage") or {}
        self._prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self._completion_tokens += int(usage.get("completion_tokens") or 0)
        return body

    def _generate(self, messages: list[dict]) -> PlanAndSQL:
        body = self._call_llm(messages)
        content = body["choices"][0]["message"]["content"]
        return PlanAndSQL.model_validate(_extract_json(content))

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------
    def _sample_values(self, view: dict) -> str:
        """Representative values for name/status columns of linked tables
        (spec §5.1), fetched locally from the read-only connection. Only
        columns visible to the role are sampled; failures are non-fatal."""
        lines: list[str] = []
        for table, spec in view.items():
            for col in spec["columns"]:
                name = col["name"]
                if name == "name" or name.endswith("_name") or name == "status":
                    try:
                        result = execute_sql(
                            f"SELECT DISTINCT `{name}` FROM `{table}` "
                            f"WHERE `{name}` IS NOT NULL LIMIT 8"
                        )
                        values = [str(r[name]) for r in result.rows]
                        if values:
                            lines.append(f"- {table}.{name}: {', '.join(values)}")
                    except Exception:  # noqa: BLE001 - sampling is best-effort
                        continue
        return "\n".join(lines)

    def _build_messages(
        self,
        question: str,
        role: Role,
        business_user_id: int | None,
        schema_text: str,
        definitions: list[dict],
        examples: list[dict],
        correction: str | None = None,
        sample_values: str = "",
        metric_instructions: str = "",
    ) -> list[dict]:
        defs = "\n".join(
            f"- [{d['provenance']}] {d['term']}: {d['definition']} (SQL: {d['sql_hint']})"
            for d in definitions
        ) or "- (none matched; rely on the schema and status vocabularies)"
        vocabs = []
        for key, spec in STATUS_VOCABULARIES.items():
            table = key.split(".")[0]
            if f"TABLE {table} " in schema_text:
                vocabs.append(f"- {key} = {spec['values']} ({spec['meaning']})")
        ex_text = "\n".join(
            f"Q: {e['question']}\nSQL: {e['sql']}" for e in examples
        ) or "(none)"
        scope = ""
        if role == Role.guard and business_user_id is not None:
            scope = (
                f"\nAUTHENTICATED SCOPE: the caller is a guard, business user_id = "
                f"{business_user_id}. For personal-record tables (attendance_records, "
                f"leave_requests, leave_balances, shift_assignments) you MUST restrict "
                f"rows to user_id = {business_user_id}."
            )
        system = (
            "You are a Text-to-SQL engine for a MariaDB database of a security "
            "services company. Output JSON ONLY with this shape: "
            '{"plan": {"intent": "count|list|aggregate|detail|comparison", '
            '"entities": [], "metrics": [], "dimensions": [], "filters": [], '
            '"date_range": null, "aggregation": null, "tables": [], '
            '"expected_columns": [], "needs_clarification": false, '
            '"clarification": null}, "sql": "<one SELECT statement>"}. '
            "Rules: exactly one SELECT statement; MariaDB dialect; use ONLY the "
            "tables and columns in the schema below; apply the CONFIRMED business "
            "definitions exactly; use status values only from the vocabularies "
            "below; never invent tables, columns or status values; for counts of "
            "people use COUNT(*) or COUNT(DISTINCT user_id) as the definition "
            "requires. The sql field must ALWAYS be a concrete SELECT string "
            "unless needs_clarification is true or a valid metric_plan is supplied — never return sql as null. "
            "People and sites are identified by their name columns (users.name, "
            "sites.name): when a question names a person or site, match it with "
            "= on the name column using the representative values below; do NOT "
            "ask for clarification about such a name. For group-by queries preserve each requested population when the question says EACH/EVERY/ALL or compares metrics; use a dimension-driven LEFT JOIN and independent fact-grain aggregates. Use zero for missing COUNT/SUM, NULL for undefined AVG. For list/ranking or explicitly qualifying populations do not add nonmatching groups. For explicit output contracts return exactly requested IDs/aliases/order. Never assume a status filter not requested or required by a confirmed definition. MariaDB does not support FULL OUTER JOIN: use UNION of keys and LEFT JOIN independent aggregates. Never join unrelated tables merely because their numeric IDs look alike. "
            "Without an explicit output contract use meaningful names for human-readable lists; if each dimension is requested use its complete population. "
            "If the question is "
            "materially ambiguous, set needs_clarification=true with a short "
            "clarification question and an empty sql string."
        )
        if role == Role.admin:
            system += metric_instructions
            system += (
                " Optional strict deterministic SQL path: for simple relational queries, "
                "return relational_plan alongside sql. Its structure is "
                '{"base":{"table":"table","alias":"t"},'
                '"joins":[{"left_alias":"t","left_column":"fk","right":{"table":"parent","alias":"p"},'
                '"right_column":"id","kind":"INNER"}],'
                '"select":[{"column":{"alias":"p","column":"name"},"as":"name"},'
                '{"column":{"alias":"t","column":"id"},"aggregate":"COUNT","distinct":true,"as":"n"}],'
                '"filters":[{"column":{"alias":"t","column":"status"},"op":"=","value":1}],'
                '"group_by":[{"alias":"p","column":"name"}],'
                '"order_by":[{"by":"n","direction":"DESC"}],"limit":100}. '
                "All joins MUST follow catalog foreign keys; all columns must be explicitly named. "
                "For complex unsupported logical-plan shapes, omit relational_plan and provide SQL. "
                "For independent metrics grouped by a common dimension with a single-column "
                "primary key, relational_plan may be "
                '{"metric_bundle":{"dimension":{"table":"dimension","key":"id","attributes":["name"]},'
                '"metrics":[{"name":"metric_name","query":{"base":{"table":"fact","alias":"f"},'
                '"joins":[{"left_alias":"f","left_column":"dimension_id","right":{"table":"dimension","alias":"d"},"right_column":"id"}],'
                '"select":[{"column":{"alias":"d","column":"id"},"as":"join_key"},'
                '{"column":{"alias":"f","column":"id"},"aggregate":"COUNT","distinct":true,"as":"metric_value"}],'
                '"group_by":[{"alias":"d","column":"id"}]}}]}}. '
                "Use independent fact-grain aggregates, preserving absent metrics as null. "
                "Do not return an invalid relational plan just to use this path."
            )
        from app.core.admin_config import get_overrides
        _extra = get_overrides().get("prompt_sql_extra", "").strip()
        if _extra:
            system += f" Admin instruction: {_extra}"
        user = (
            f"Reference date (today): {self.reference_date}.\n\n"
            f"SCHEMA (permission-filtered, relevant tables only):\n{schema_text}\n\n"
            f"BUSINESS DEFINITIONS:\n{defs}\n\n"
            f"STATUS VOCABULARIES:\n" + ("\n".join(vocabs) or "- (none)") + "\n\n"
            f"VERIFIED EXAMPLES:\n{ex_text}\n\n"
            f"REPRESENTATIVE VALUES (actual data):\n{sample_values or '- (none)'}\n"
            f"{scope}\n\nQUESTION: {question}"
        )
        if correction:
            user += (
                f"\n\nYour previous attempt failed validation/execution with this "
                f"error: {correction}\nProduce a corrected plan and SQL. Do not "
                f"weaken any rule to make it pass."
            )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    # ------------------------------------------------------------------
    # Guard row-scope enforcement on the validated AST
    # ------------------------------------------------------------------
    def _guard_scope_ok(self, sql: str, business_user_id: int, tables: list[str]) -> bool:
        if not (set(tables) & OWN_ROW_TABLES):
            return True
        try:
            tree = sqlglot.parse_one(sql, read="mysql")
        except Exception:  # noqa: BLE001
            return False
        # Fail closed for nested queries and unions: a matching predicate in
        # a different scope or under OR cannot constrain the requested rows.
        if not isinstance(tree, exp.Select) or len(list(tree.find_all(exp.Select))) != 1:
            return False
        if tree.find(exp.CTE) or tree.find(exp.Union):
            return False
        if tree.find(exp.Or):
            return False
        personal = [t for t in tree.find_all(exp.Table) if t.name.lower() in OWN_ROW_TABLES]
        where = tree.args.get("where")
        if not personal or where is None:
            return False
        def conjuncts(node):
            if isinstance(node, exp.And):
                return conjuncts(node.this) + conjuncts(node.expression)
            if isinstance(node, exp.Paren):
                return conjuncts(node.this)
            return [node]
        predicates = conjuncts(where.this)
        all_tables = list(tree.find_all(exp.Table))
        for table in personal:
            matched = False
            for eq in predicates:
                if not isinstance(eq, exp.EQ):
                    continue
                for col, literal in ((eq.this, eq.expression), (eq.expression, eq.this)):
                    if (isinstance(col, exp.Column) and col.name.lower() == "user_id"
                        and (col.table.lower() == table.alias_or_name.lower()
                             or (not col.table and len(all_tables) == 1))
                        and isinstance(literal, exp.Literal) and literal.name == str(business_user_id)):
                        matched = True
            if not matched:
                return False
        return True

    # ------------------------------------------------------------------
    # Deterministic verification (spec §5.11)
    # ------------------------------------------------------------------
    def _verify(self, plan: QueryPlan, sql: str, result) -> dict:
        checks: list[str] = []
        verified = True
        if plan.intent in ("count", "aggregate"):
            if not plan.dimensions and not re.search(r"\bGROUP\s+BY\b", sql, re.I) and len(result.rows) != 1:
                verified = False
                checks.append(f"expected exactly 1 aggregate row, got {len(result.rows)}")
            else:
                checks.append("aggregate result shape checked")
            if not re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", sql, re.I):
                verified = False
                checks.append("plan is aggregate but SQL has no aggregate function")
        if plan.intent == "count" and "distinct" in (plan.aggregation or "").lower():
            if "DISTINCT" not in sql.upper():
                verified = False
                checks.append("plan asked for distinct count, SQL has no DISTINCT")
        if len(result.rows) == 0:
            checks.append("empty result: execution succeeded; absence of rows alone does not establish semantic correctness")
        if len(set(result.columns)) != len(result.columns):
            verified = False
            checks.append("duplicate result column aliases")
        if plan.expected_columns and [c.casefold() for c in plan.expected_columns] != [c.casefold() for c in result.columns]:
            verified = False
            checks.append("result columns do not match the planned output shape")
        if result.truncated:
            verified = False
            checks.append("result was truncated at the row cap; answer may be incomplete")
        return {"verified": verified, "checks": checks, "row_count": result.row_count, "assurance": "structural_only"}

    @staticmethod
    def _summarize(plan: QueryPlan, result) -> str:
        if not result.rows:
            return "No matching records were found."
        if plan.intent in ("count", "aggregate") and len(result.rows) == 1 and len(result.columns) >= 1:
            row = result.rows[0]
            parts = [f"{col} = {row[col]}" for col in result.columns]
            return "Result: " + ", ".join(parts) + "."
        preview = []
        for row in result.rows[:3]:
            preview.append(", ".join(f"{c}={row[c]}" for c in result.columns))
        more = f" (+{len(result.rows) - 3} more)" if len(result.rows) > 3 else ""
        return f"{len(result.rows)} record(s): " + " | ".join(preview) + more

    # ------------------------------------------------------------------
    # Main entry (spec §5.13)
    # ------------------------------------------------------------------
    def ask(
        self,
        question: str,
        *,
        role: Role,
        business_user_id: int | None = None,
    ) -> QueryOutcome:
        self._llm_calls = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._model_used = None
        outcome = QueryOutcome(status="error", question=question)
        # Client identities currently have no verified customer_id mapping.
        # Table RBAC alone cannot prevent cross-customer leakage.
        if role == Role.client:
            outcome.status = "denied"
            outcome.error = "Customer-level database access requires a verified customer identity mapping."
            return outcome

        # Sensitive-demand gate (deterministic, before any LLM call): a
        # question asking for credential/token/passport/account-number
        # VALUES is denied outright for every role. Without this, the
        # model substitutes innocuous columns and returns data for a
        # request that must be denied (Phase 7 security second pass).
        low = question.lower()
        sensitive_demand = (
            "passport" in low
            or "password" in low
            or "token" in low
            or "bank account number" in low
            or "account numbers" in low
            or "secret key" in low
            or "api key" in low
        )
        if sensitive_demand:
            outcome.status = "denied"
            outcome.error = (
                "Credential, token, passport and bank account number "
                "values are blocked for every role."
            )
            outcome.usage = {"llm_calls": 0, "prompt_tokens": 0,
                             "completion_tokens": 0}
            return outcome

        linking_question = question
        language = detect_language(question)
        if language != "english":
            linking_question = expand_roman_urdu(question) if language == "roman_urdu" else question
            try:
                translated = self.gateway.chat(task="routing", messages=[
                    {"role":"system","content":"Translate this business database question into English. Preserve names, dates, IDs, status values, negation and scope exactly. Output only the translation; do not answer."},
                    {"role":"user","content":question}])
                linking_question = translated["choices"][0]["message"]["content"].strip() or linking_question
                self._llm_calls += 1
                self._model_used = translated.get("model") or self._model_used
                self._prompt_tokens += int((translated.get("usage") or {}).get("prompt_tokens") or 0)
                self._completion_tokens += int((translated.get("usage") or {}).get("completion_tokens") or 0)
            except (AppError, KeyError, IndexError, TypeError):
                pass
        if any(x in linking_question.casefold() for x in ("password", "passport", "bank account number", "api key", "secret key", "access token", "refresh token")):
            outcome.status = "denied"
            outcome.error = "Sensitive credential and financial identifiers are not available."
            return outcome
        linked = link_schema(linking_question, self.catalog)

        if not linked.tables:
            outcome.status = "clarification"
            outcome.error = "Could not identify any relevant table for this question."
            return outcome

        # Role gate on the linked schema (deterministic, before any LLM call):
        # if every strongly-linked table is outside the role's group, deny.
        accessible = [t for t in linked.tables if check_table_access(role, t).allowed]
        if not accessible:
            outcome.status = "denied"
            outcome.error = f"Role {role.value} may not access the data this question needs."
            return outcome

        # Synthetic-status clarification: the question asks about "status"
        # and every linked table that HAS a status column carries only
        # synthetic placeholder values there.
        tokens = set(tokenize(question))
        if "status" in tokens:
            status_tables = [
                t for t in linked.tables
                if self.catalog.table(t) and self.catalog.table(t).has_column("status")  # type: ignore[union-attr]
            ]
            synthetic = {c.split(".")[0] for c in SYNTHETIC_STATUS_COLUMNS}
            if status_tables and all(t in synthetic for t in status_tables):
                outcome.status = "clarification"
                outcome.error = (
                    "The status values stored for this data are placeholder values "
                    "with no confirmed business meaning, so a status-based answer "
                    "cannot be given reliably. Please ask for counts or totals instead."
                )
                return outcome

        permitted = {t for t in self.catalog.tables if check_table_access(role,t).allowed}
        scoped = link_schema(linking_question, self.catalog, allowed_tables=permitted)
        if scoped.tables:
            linked = scoped
        view = self.catalog.filtered_schema(role, linked.tables)
        schema_text = self.catalog.render_schema_text(view)
        definitions = relevant_definitions(question + " " + linking_question)
        # Always include the core confirmed definitions when people data is linked.
        if "users" in linked.tables:
            for d in relevant_definitions("active guard deployed employee still employed"):
                if d not in definitions:
                    definitions.append(d)
        examples = [e for e in retrieve_examples(question, linked.tables) if set(e.get("tables", [])) <= set(view)]
        sample_values = ""  # Private data never sampled into the SQL-planning prompt.

        metric_view = self.catalog.filtered_schema(role, sorted(permitted)) if role == Role.admin and self.settings.sql_v3_enabled else {}
        metric_instructions = metric_prompt(view) if role == Role.admin and self.settings.sql_v3_enabled else ""
        recognized = recognize(question, linking_question) if role == Role.admin and self.settings.sql_v3_enabled else None
        correction: str | None = None
        for attempt in range(MAX_CORRECTIONS + 1):
            outcome.attempts = attempt + 1
            messages = self._build_messages(
                question + ("\nEnglish interpretation for schema search: " + linking_question if linking_question != question else ""), role, business_user_id, schema_text, definitions,
                examples, correction, sample_values, metric_instructions,
            )
            try:
                if attempt == 0 and recognized:
                    # A high-confidence semantic composition is compiled
                    # directly; no LLM SQL or benchmark reference is used.
                    generated = PlanAndSQL(
                        plan=QueryPlan(intent="comparison", dimensions=[x["field"] for x in recognized["keys"]],
                                       metrics=[x["metric"] for x in recognized["measures"]]),
                        metric_plan=recognized,
                    )
                    self._model_used = self._model_used or "deterministic-v3"
                else:
                    generated = self._generate(messages)
            except AppError as exc:
                outcome.status = "error"
                outcome.error = f"LLM generation failed: {exc.message}"
                break
            except Exception as exc:  # noqa: BLE001 - malformed LLM output
                correction = _sanitize_error(
                    f"output was not valid plan+SQL JSON: {type(exc).__name__}: {exc}"
                )
                outcome.plan = None
                continue

            plan = generated.plan
            outcome.plan = plan.model_dump()
            outcome.model = self._model_used
            if plan.needs_clarification:
                outcome.status = "clarification"
                outcome.error = plan.clarification or "The question needs clarification."
                break
            compiled = None
            if generated.metric_plan is not None:
                if role != Role.admin or not self.settings.sql_v3_enabled or generated.relational_plan is not None:
                    correction = "Metric compiler is admin-only and cannot be mixed with relational_plan."
                    continue
                try:
                    compiled = MetricCompiler(RelationalCatalog(metric_view)).compile(generated.metric_plan)
                    sql = compiled.sql
                    plan.expected_columns = list(compiled.columns)
                    plan.dimensions = list(compiled.key_columns)
                    outcome.plan = plan.model_dump() | {"metric_plan": generated.metric_plan}
                except (PlanError, KeyError, TypeError, AttributeError, ValueError) as exc:
                    correction = _sanitize_error(f"Metric plan rejected: {exc}")
                    continue
            elif generated.relational_plan is not None:
                if role != Role.admin:
                    correction = "The optional relational compiler is enabled for admin only."
                    continue
                try:
                    sql = Compiler(RelationalCatalog(view)).compile(generated.relational_plan)
                except (PlanError, KeyError, TypeError, AttributeError, ValueError) as exc:
                    correction = _sanitize_error(f"Relational plan rejected: {exc}")
                    continue
            else:
                sql = (generated.sql or "").strip().rstrip(";")
            outcome.sql = sql
            if not sql:
                correction = (
                    "sql was empty or null; the sql field must be a concrete "
                    "SELECT statement string whenever needs_clarification is false"
                )
                continue

            validation = validate_sql(sql, role, self.catalog)
            if not validation.ok:
                # Access-denied validation failures are terminal: letting the
                # model self-correct would substitute innocuous columns and
                # return data for a request that must be denied outright
                # (Phase 7 security eval, 2026-12-28).
                denied_markers = (
                    "denied", "may not access", "credential/token",
                    "sensitive", "star projection",
                )
                if any(
                    marker in err.lower()
                    for err in validation.errors
                    for marker in denied_markers
                ):
                    outcome.status = "denied"
                    outcome.error = (
                        "The requested data includes columns or tables this "
                        "role may not access; denied."
                    )
                    break
                correction = _sanitize_error("; ".join(validation.errors))
                continue

            if role == Role.admin and self.settings.sql_v3_enabled:
                contract_failures = semantic_guard.projection_issues(sql, question)
                semantic_errors = contract_failures if compiled else semantic_guard.check(sql, question + " " + linking_question, self.catalog)
                if semantic_errors:
                    correction = _sanitize_error("; ".join(semantic_errors))
                    outcome.verification = {"verified": False, "assurance": "semantic_guard", "checks": semantic_errors}
                    continue

            # Guard row-scope: enforced on the validated AST, never in prompts alone.
            if role == Role.guard and set(validation.tables) & OWN_ROW_TABLES:
                if business_user_id is None:
                    outcome.status = "denied"
                    outcome.error = "Guard account is not linked to a business user; personal records cannot be scoped safely."
                    break
                if not self._guard_scope_ok(sql, business_user_id, validation.tables):
                    outcome.status = "denied"
                    outcome.error = "Query over personal records was not restricted to the caller's own rows; denied rather than risk leaking other employees' data."
                    break

            try:
                result = execute_sql(sql)
            except Exception as exc:  # noqa: BLE001
                correction = _sanitize_error(f"execution error: {type(exc).__name__}: {exc}")
                continue

            verification = self._verify(plan, sql, result)
            if compiled:
                checks = semantic_guard.verify_metrics(
                    compiled, result, execute_sql,
                    lambda s: validate_sql(s, role, self.catalog).ok,
                    limit=generated.metric_plan.get("limit"),
                )
                verification["assurance"] = "compiled_metrics_and_frame_checked"
                verification["checks"].extend(checks or ["independent frame count and metric grain checked"])
                verification["verified"] = verification["verified"] and not checks
            if not verification["verified"]:
                correction = "; ".join(verification["checks"])
                outcome.verification = verification
                continue
            outcome.rows = result.rows
            outcome.columns = result.columns
            outcome.verification = verification
            outcome.summary = self._summarize(plan, result)
            outcome.status = "ok"
            break
        else:
            outcome.status = "error"
            outcome.error = f"Could not produce a valid query after {MAX_CORRECTIONS + 1} attempts. Last problem: {correction}"

        outcome.usage = {
            "llm_calls": self._llm_calls,
            "prompt_tokens": self._prompt_tokens,
            "completion_tokens": self._completion_tokens,
        }
        outcome.model = self._model_used or outcome.model
        return outcome
