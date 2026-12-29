"""SQL validation and safety (spec §5.8).

SQLGlot AST inspection with the MySQL dialect (MariaDB-compatible):

- exactly one statement; the statement must be a SELECT (CTEs allowed only
  when they wrap a SELECT);
- any write/DDL node anywhere in the tree (INSERT/UPDATE/DELETE/DROP/
  ALTER/CREATE/MERGE/TRUNCATE/GRANT/LOAD DATA/SELECT INTO) rejects;
- dangerous functions (LOAD_FILE, SLEEP, BENCHMARK, GET_LOCK, ...) reject;
- every referenced table must exist in the catalog and be accessible to
  the caller's role; every referenced column must exist and pass the
  Phase 2 permission checks — hard-denied columns (password/token/secret)
  are rejected for EVERY role, sensitive columns for every role;
- LIMIT, when present, must be <= MAX_LIMIT.

Fails closed: an unparseable statement is rejected, never executed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from app.auth.permissions import check_column_access, check_table_access
from app.database.models import Role
from app.schema_catalog.service import Catalog, load_catalog

MAX_LIMIT = 1000

FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Alter, exp.Create,
    exp.Merge, exp.TruncateTable, exp.Grant, exp.Cache, exp.LoadData,
    exp.Into,  # SELECT ... INTO (writes / OUTFILE / DUMPFILE)
)
DENIED_FUNCTIONS = {
    "LOAD_FILE", "SLEEP", "BENCHMARK", "GET_LOCK", "RELEASE_LOCK",
    "IS_FREE_LOCK", "MASTER_POS_WAIT", "WAIT_FOR_EXECUTED_GTID_SET",
}


@dataclass
class ValidationResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    columns: list[tuple[str, str]] = field(default_factory=list)  # (table, column)


def _cte_names(tree: exp.Expression) -> set[str]:
    return {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}


def _referenced_tables(tree: exp.Expression, ctes: set[str]) -> list[str]:
    names: list[str] = []
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if name and name not in ctes and name not in names:
            names.append(name)
    return names


def validate_sql(sql: str, role: Role, catalog: Catalog | None = None) -> ValidationResult:
    catalog = catalog or load_catalog()
    errors: list[str] = []
    if not sql or not sql.strip():
        return ValidationResult(False, ["empty SQL"])
    try:
        statements = sqlglot.parse(sql, read="mysql")
    except Exception as exc:  # noqa: BLE001 - fail closed on any parse problem
        return ValidationResult(False, [f"SQL parse failed: {type(exc).__name__}"])
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return ValidationResult(False, [f"expected exactly one statement, got {len(statements)}"])
    tree = statements[0]

    # SELECT-only, at the root and everywhere in the tree.
    root = tree
    if isinstance(root, exp.With):
        root = root.this
    if not isinstance(root, (exp.Select, exp.Union, exp.Subquery)):
        errors.append(f"only SELECT statements are allowed, got {type(tree).__name__}")
    for node_type in FORBIDDEN_NODES:
        if list(tree.find_all(node_type)):
            errors.append(f"forbidden construct: {node_type.__name__}")
    for func in tree.find_all((exp.Anonymous, exp.Func)):
        name = ""
        if isinstance(func, exp.Anonymous):
            name = (func.this or "").upper()
        elif func.sql() and "(" in func.sql():
            name = func.sql().split("(", 1)[0].strip().upper()
        if name in DENIED_FUNCTIONS:
            errors.append(f"denied function: {name}")
    if errors:
        return ValidationResult(False, errors)

    # Star projections bypass per-column permission checks (SELECT * would
    # return hard-denied/sensitive columns unchecked) — reject them.
    # COUNT(*) and other aggregates remain allowed.
    for select in tree.find_all(exp.Select):
        for projection in select.expressions:
            node = projection.this if isinstance(projection, exp.Alias) else projection
            if isinstance(node, exp.Star) or (
                isinstance(node, exp.Column) and isinstance(node.this, exp.Star)
            ):
                errors.append(
                    "star projection (SELECT *) is not allowed: "
                    "name the columns explicitly"
                )
    if errors:
        return ValidationResult(False, errors)

    # Business connection is bound to one database; cross-database names
    # must never be resolved against the local catalog by basename.
    for table in tree.find_all(exp.Table):
        if table.db or table.catalog:
            errors.append("database-qualified tables are denied")
    for join in tree.find_all(exp.Join):
        if str(join.args.get("method") or "").upper() == "NATURAL":
            errors.append("NATURAL JOIN is denied; specify explicit join columns")
    if errors:
        return ValidationResult(False, errors)

    declared_ctes = _cte_names(tree)
    for name in _referenced_tables(tree, declared_ctes):
        if catalog.table(name) is None:
            return ValidationResult(False, [f"unknown table: {name}"])

    # Qualify a COPY of the AST to resolve real sources, derived columns,
    # CTEs and correlated references correctly. Never execute the rewrite.
    # A global alias map is unsafe when aliases repeat across SQL scopes.
    schema = {t.name: {c.name: "UNKNOWN" for c in t.columns}
              for t in catalog.tables.values()}
    try:
        qualified = qualify(tree.copy(), dialect="mysql", schema=schema,
                            expand_stars=False, identify=False,
                            quote_identifiers=False,
                            validate_qualify_columns=True)
        scopes = traverse_scope(qualified)
    except Exception as exc:
        return ValidationResult(False, [f"unknown column or ambiguous SQL scope: {type(exc).__name__}"])

    tables: list[str] = []
    columns: list[tuple[str, str]] = []
    try:
        for scope in scopes:
            for _, source in scope.selected_sources.values():
                if isinstance(source, Scope):
                    continue  # Each inner scope is validated independently.
                if not isinstance(source, exp.Table):
                    errors.append("unsupported source type")
                    continue
                name = source.name.lower()
                if name not in tables:
                    tables.append(name)
                if catalog.table(name) is None:
                    errors.append(f"unknown table: {name}")
                else:
                    decision = check_table_access(role, name)
                    if not decision.allowed:
                        errors.append(decision.reason)
            for col in scope.columns:
                qualifier = col.table.lower()
                col_name = col.name.lower()
                if not qualifier:
                    errors.append(f"unknown or unresolved column: {col_name}")
                    continue
                # A correlated reference can resolve to an enclosing scope.
                cursor = scope
                source = None
                while cursor is not None:
                    sources = {k.lower(): v[1] for k,v in cursor.selected_sources.items()}
                    if qualifier in sources:
                        source = sources[qualifier]
                        break
                    cursor = cursor.parent
                if isinstance(source, Scope):
                    # Qualification checks that this column is actually
                    # exported by the derived scope; inner inputs are checked.
                    if col_name not in {x.lower() for x in source.expression.named_selects}:
                        errors.append(f"unknown derived column: {qualifier}.{col_name}")
                    continue
                if not isinstance(source, exp.Table):
                    errors.append(f"unknown column source: {qualifier}.{col_name}")
                    continue
                real = source.name.lower()
                info = catalog.table(real)
                if info is None or not info.has_column(col_name):
                    errors.append(f"unknown column: {real}.{col_name}")
                    continue
                decision = check_column_access(role, real, col_name)
                if not decision.allowed:
                    errors.append(decision.reason)
                if (real,col_name) not in columns:
                    columns.append((real,col_name))
    except Exception as exc:
        return ValidationResult(False, [f"SQL scope inspection failed: {type(exc).__name__}"])

    if not tables:
        errors.append("no business table referenced")

    # LIMIT guardrail
    for limit in tree.find_all(exp.Limit):
        expr = limit.expression
        if expr is not None:
            try:
                value = int(expr.name)
                if value > MAX_LIMIT:
                    errors.append(f"LIMIT {value} exceeds maximum {MAX_LIMIT}")
            except (TypeError, ValueError):
                errors.append("LIMIT must be a literal integer")

    return ValidationResult(ok=not errors, errors=errors, tables=tables, columns=columns)
