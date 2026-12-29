"""Strict, read-only relational plan compiler for the V2 SQL path.

No text from users or the LLM is interpolated as a SQL expression. All
identifiers and join edges are checked against a permission-filtered
catalog; values are emitted via conservative SQL literal serialization.
This deliberately supports a bounded logical-plan subset. Unsupported
queries must be clarified or separately planned, never silently weakened.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import re
from typing import Any


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_AGG = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
_COMPARE = {"=", "!=", "<", "<=", ">", ">="}
_MAX_TABLES = 32


class PlanError(ValueError):
    pass


def ident(value: str) -> str:
    if not isinstance(value, str) or not _IDENT.fullmatch(value):
        raise PlanError("Invalid SQL identifier")
    return "`" + value + "`"


def literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        import math
        if not math.isfinite(value):
            raise PlanError("Nonfinite numeric literal")
        return repr(value)
    if isinstance(value, str):
        # MariaDB/MySQL hex representation avoids SQL-mode-dependent
        # backslash or quote escaping, including arbitrary Unicode.
        return "CONVERT(X'" + value.encode("utf-8").hex() + "' USING utf8mb4)"
    raise PlanError("Unsupported literal type")


@dataclass(frozen=True)
class Edge:
    source: str
    column: str
    target: str
    target_column: str

    def reversed(self):
        return Edge(self.target, self.target_column, self.source, self.column)


class RelationalCatalog:
    def __init__(self, view: dict):
        self.columns = {
            t: {c["name"] for c in s["columns"]}
            for t, s in view.items()
        }
        self.primary_keys = {
            t: set(s.get("primary_key", [])) for t, s in view.items()
        }
        self.edges = set()
        self.forward_edges = set()
        for table, spec in view.items():
            for fk in spec.get("foreign_keys", []):
                edge = Edge(table, fk["column"], fk["referenced_table"], fk["referenced_column"])
                if (edge.column in self.columns[table]
                    and edge.target_column in self.columns.get(edge.target, set())):
                    self.forward_edges.add(edge)
                    self.edges.update((edge, edge.reversed()))

    def path(self, start: str, end: str) -> list[Edge]:
        if start not in self.columns or end not in self.columns:
            raise PlanError("Table is not permitted")
        if start == end:
            return []
        adjacency = defaultdict(list)
        for edge in sorted(self.edges, key=lambda x:(x.source,x.target,x.column,x.target_column)):
            adjacency[edge.source].append(edge)
        queue = deque([(start, [])])
        distance = {start: 0}
        paths = []
        while queue:
            table, path = queue.popleft()
            if len(path) > distance.get(end, 10**6):
                continue
            if table == end:
                paths.append(path)
                continue
            for e in adjacency[table]:
                n = len(path)+1
                if n <= distance.get(e.target,10**6):
                    distance[e.target] = n
                    queue.append((e.target, path+[e]))
        if not paths:
            raise PlanError("No permitted relationship path")
        if len(paths) != 1:
            raise PlanError("Ambiguous relationship path; choose explicit role-labelled join edges")
        return paths[0]


class Compiler:
    """Compile explicit aliases, approved equijoins and structured metrics.

    All references are validated, and aggregation over multiple independent
    reverse-FK branches is rejected rather than returning inflated totals.
    """

    def __init__(self, catalog: RelationalCatalog):
        self.catalog = catalog

    def compile(self, plan: dict) -> str:
        if not isinstance(plan, dict):
            raise PlanError("Expected logical plan object")
        if "metric_bundle" in plan:
            return self._compile_bundle(plan)
        allowed = {"base", "joins", "select", "filters", "group_by", "order_by", "limit"}
        if set(plan) - allowed:
            raise PlanError("Unsupported logical-plan construct")
        base = plan["base"]
        aliases = {}
        from_clause = self._table(base, aliases)
        joins = plan.get("joins", [])
        if len(joins) + 1 > _MAX_TABLES:
            raise PlanError("Too many joined relations")
        fanouts = []
        for j in joins:
            old = j["left_alias"]
            if old not in aliases:
                raise PlanError("Join must follow an existing relation")
            right = j["right"]
            a = right["alias"]
            relation = self._table(right, aliases)
            edge = Edge(aliases[old], j["left_column"], aliases[a], j["right_column"])
            if edge not in self.catalog.edges:
                raise PlanError("Join is not an approved foreign-key edge")
            if edge not in self.catalog.forward_edges:
                fanouts.append((old, a))
            kind = j.get("kind","INNER").upper()
            if kind not in {"INNER","LEFT"}:
                raise PlanError("Unsupported join kind")
            from_clause += f" {kind} JOIN {relation} ON {ident(old)}.{ident(edge.column)} = {ident(a)}.{ident(edge.target_column)}"

        select = plan.get("select", [])
        if not select:
            raise PlanError("Projection cannot be empty")
        outputs = set()
        projections = []
        dimensions = []
        aggregates = False
        for item in select:
            alias = item["as"]
            if alias in outputs:
                raise PlanError("Duplicate output alias")
            outputs.add(alias)
            ag = item.get("aggregate")
            if ag:
                aggregates = True
                ag = ag.upper()
                if ag not in _AGG:
                    raise PlanError("Unsupported aggregate")
                col = self._ref(item["column"], aliases)
                distinct = "DISTINCT " if item.get("distinct", False) else ""
                projections.append(f"{ag}({distinct}{col}) AS {ident(alias)}")
            else:
                expression = self._ref(item["column"], aliases)
                dimensions.append(expression)
                projections.append(f"{expression} AS {ident(alias)}")
        # Even one reverse relation can multiply a parent-level measure.
        # The current conservative subset permits only COUNT DISTINCT in
        # fan-out queries; other metrics require independently grouped plans.
        if aggregates and fanouts:
            if any(i.get("aggregate") and (i["aggregate"].upper() != "COUNT" or not i.get("distinct"))
                   for i in select):
                raise PlanError("Potential fan-out: pre-aggregate at the metric grain first")
        group = [self._ref(r, aliases) for r in plan.get("group_by",[])]
        if aggregates and set(dimensions) - set(group):
            raise PlanError("Nonaggregate output requires a matching GROUP BY")
        if group and set(dimensions) - set(group):
            raise PlanError("Projection not grouped")
        sql = "SELECT " + ", ".join(projections) + " FROM " + from_clause
        filters = [self._filter(f, aliases) for f in plan.get("filters", [])]
        if filters:
            sql += " WHERE " + " AND ".join(filters)
        if group:
            sql += " GROUP BY " + ", ".join(group)
        ordering = []
        for o in plan.get("order_by", []):
            if o["by"] not in outputs:
                raise PlanError("Order by must reference an output alias")
            direction = o.get("direction","ASC").upper()
            if direction not in {"ASC","DESC"}:
                raise PlanError("Invalid order")
            ordering.append(ident(o["by"])+" "+direction)
        if ordering:
            sql += " ORDER BY " + ", ".join(ordering)
        if "limit" in plan:
            limit = plan["limit"]
            if type(limit) is not int or not 1 <= limit <= 500:
                raise PlanError("Invalid result limit")
            sql += " LIMIT " + str(limit)
        return sql

    def _compile_bundle(self, plan):
        """Independent metric aggregation at exactly one dimension PK grain."""
        if set(plan) != {"metric_bundle"}:
            raise PlanError("Metric bundle cannot mix with other plan types")
        bundle = plan["metric_bundle"]
        if set(bundle) - {"dimension", "metrics", "order_by", "limit"}:
            raise PlanError("Unsupported bundle construct")
        dim = bundle["dimension"]
        table, key = dim["table"], dim["key"]
        if self.catalog.primary_keys.get(table) != {key}:
            raise PlanError("Bundle key must be the dimension's single-column primary key")
        attributes = dim.get("attributes", [])
        if len(set(attributes)) != len(attributes) or key in attributes:
            raise PlanError("Duplicate dimension columns")
        for field in attributes:
            if field not in self.catalog.columns[table]:
                raise PlanError("Unauthorized dimension attribute")
        metrics = bundle.get("metrics",[])
        if not 1 <= len(metrics) <= 24:
            raise PlanError("Invalid metric count")
        ctes, joins = [], []
        outputs = {key, *attributes}
        projected = [f"`d`.{ident(key)} AS {ident(key)}"] + [f"`d`.{ident(a)} AS {ident(a)}" for a in attributes]
        for i, metric in enumerate(metrics):
            if set(metric) != {"name","query"}:
                raise PlanError("Malformed metric")
            name, query = metric["name"], metric["query"]
            if name in outputs:
                raise PlanError("Duplicate metric output")
            outputs.add(name)
            if set(query) & {"metric_bundle","order_by","limit"}:
                raise PlanError("Metric subplans must not truncate or nest")
            selectors = query.get("select", [])
            dims = [a for a in selectors if not a.get("aggregate")]
            aggs = [a for a in selectors if a.get("aggregate")]
            if len(dims) != 1 or len(aggs) != 1 or dims[0]["as"] != "join_key" or aggs[0]["as"] != "metric_value":
                raise PlanError("Metric needs exactly join_key and metric_value fields")
            relation_map = {query["base"]["alias"]: query["base"]["table"]}
            relation_map.update({j["right"]["alias"]:j["right"]["table"] for j in query.get("joins",[])})
            k = dims[0]["column"]
            if relation_map.get(k["alias"]) != table or k["column"] != key or query.get("group_by") != [k]:
                raise PlanError("Metric is not grouped at the selected dimension grain")
            sql = self.compile(query)
            alias = f"m_{i}"
            ctes.append(f"{ident(alias)} AS ({sql})")
            joins.append(f" LEFT JOIN {ident(alias)} ON {ident(alias)}.`join_key` = `d`.{ident(key)}")
            projected.append(f"{ident(alias)}.`metric_value` AS {ident(name)}")
        sql = "WITH " + ", ".join(ctes) + " SELECT " + ", ".join(projected) + " FROM " + ident(table) + " AS `d`" + "".join(joins)
        orders = []
        for item in bundle.get("order_by",[]):
            direction = item.get("direction","ASC").upper()
            if item["by"] not in outputs or direction not in {"ASC","DESC"}:
                raise PlanError("Invalid bundle order")
            orders.append(ident(item["by"])+" "+direction)
        if orders:
            sql += " ORDER BY " + ", ".join(orders)
        if "limit" in bundle:
            limit=bundle["limit"]
            if type(limit) is not int or not 1 <= limit <= 500:
                raise PlanError("Invalid bundle limit")
            sql += " LIMIT " + str(limit)
        return sql

    def _table(self, item, aliases):
        table, alias = item["table"], item["alias"]
        if table not in self.catalog.columns or alias in aliases:
            raise PlanError("Unauthorized table or duplicate alias")
        aliases[alias] = table
        return ident(table) + " AS " + ident(alias)

    def _ref(self, item, aliases):
        a,c = item["alias"],item["column"]
        if a not in aliases or c not in self.catalog.columns[aliases[a]]:
            raise PlanError("Unknown or unauthorized column")
        return ident(a)+"."+ident(c)

    def _filter(self, f, aliases):
        col = self._ref(f["column"], aliases)
        op = f["op"].upper()
        if op in {"IS NULL","IS NOT NULL"}:
            return col+" "+op
        if op in {"IN","NOT IN"}:
            values=f.get("value")
            if not isinstance(values,list) or not values or len(values)>100 or any(v is None for v in values):
                raise PlanError("Invalid list predicate")
            return col+" "+op+" ("+", ".join(literal(v) for v in values)+")"
        if op not in _COMPARE or f.get("value") is None:
            raise PlanError("Unsupported comparison; use IS NULL explicitly")
        return col+" "+op+" "+literal(f["value"])
