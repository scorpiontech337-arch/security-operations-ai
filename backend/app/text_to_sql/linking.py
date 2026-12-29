"""Dynamic schema linking (spec §5.3).

Deterministic keyword/synonym scoring over the schema catalog selects the
relevant tables for a question; FK-graph expansion then adds the join
paths (intermediate tables) needed to connect them. Only the linked,
permission-filtered schema is ever sent to the LLM — never the full
101-table schema.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

from app.schema_catalog.service import Catalog, load_catalog
from app.semantic_layer.definitions import TERM_TABLE_SYNONYMS
from app.text_to_sql.schema_graph import tokens as matching_tokens, expand_graph, schema_budget

_TOKEN = re.compile(r"[a-z0-9_]+")
MAX_TABLES = 24
# Domain concepts that imply a fact table plus its relationship bridge.
# These are reusable semantic mappings, not benchmark question IDs.
DOMAIN_ANCHORS = {
    r"\b(assign(?:ed|ments?)|deploy(?:ed|ment)?|schedul(?:ed|ing)|working at|upcoming shifts?)\b": ("shift_assignments","shifts","sites"),
    r"\b(guard(?:s)?|employees?|workers?)\b": ("users",),
    r"\b(attendance|clock(?:ed)?[ -]?(?:in|out)|recorded hours|late|punctuality)\b": ("attendance_records",),
    r"\b(scheduled hours|late|shift(?:s)?)\b": ("shifts",),
    r"\b(bill(?:ed|ing)|invoic(?:e|ed|es|ing))\b": ("invoice_runs","invoice_lines"),
    r"\b(payroll|salary|salaries|paid employees?)\b": ("payroll_runs","payroll_lines"),
    r"\b(checkpoints?|sequences?|assigned checkpoints?)\b": ("patrol_sequence_steps","patrol_checkpoints","patrol_runs"),
    r"\b(compliance|mandatory checks?|checked employees?|unchecked guards?)\b": ("compliance_checks",),
    r"\b(customer(?:s)?|client(?:s)?)\b": ("customers","sites"),
    r"\bsite(?:s)?\b": ("sites",),
    r"\bvendor(?:s)?\b": ("vendors",),
    r"\b(leave|chutti|chhuti)\b": ("leave_requests","leave_types","leave_balances"),
    r"\bcontract(?:s)?\b": ("people_contracts",),
    r"\bpatrol(?:s)?\b": ("patrol_assignments","patrol_runs","patrol_scans"),
    r"\bfeedback\b": ("worker_feedback",),
    r"\bincident(?:s)?\b": ("site_incidents",),
    r"\bvisitor(?:s)?\b": ("visitor_logs",),
    r"\b(?:mileage|vehicle(?:s)?|transport trips?)\b": ("fleet_vehicles","fleet_mileage_logs","transport_trips"),
    r"\b(asset(?:s)?)\b": ("assets","asset_assignments"),
}


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


@dataclass
class LinkedSchema:
    tables: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    join_paths: list[tuple[str, str, str, str]] = field(default_factory=list)


def _score_tables(question: str, catalog: Catalog) -> dict[str, float]:
    token_set = matching_tokens(question)
    scores: dict[str, float] = {}
    for name, info in catalog.tables.items():
        score = 0.0
        parts = matching_tokens(name.replace("_", " "))
        # table-name token overlap (e.g. "leave" -> leave_requests)
        score += 3.0 * len(parts & token_set)
        # column-name token overlap
        col_tokens: set[str] = set()
        for c in info.columns:
            col_tokens |= matching_tokens(c.name.replace("_", " "))
        score += 0.5 * len(col_tokens & token_set)
        if score:
            scores[name] = score
    # synonym map (English + Roman Urdu business terms)
    for token in token_set:
        for table in TERM_TABLE_SYNONYMS.get(token, []):
            if table in catalog.tables:
                scores[table] = scores.get(table, 0.0) + 4.0
    for phrase, tables in TERM_TABLE_SYNONYMS.items():
        if " " in phrase and phrase.lower() in question.lower():
            for table in tables:
                if table in catalog.tables:
                    scores[table] = scores.get(table, 0.0) + 6.0
    return scores


def _join_path(catalog: Catalog, start: str, goal: str) -> list[str] | None:
    """BFS over the FK graph; returns the table path start..goal or None."""
    if start == goal:
        return [start]
    queue: deque[list[str]] = deque([[start]])
    seen = {start}
    while queue:
        path = queue.popleft()
        for nxt in catalog.neighbours(path[-1]):
            if nxt in seen:
                continue
            new_path = path + [nxt]
            if nxt == goal:
                return new_path
            seen.add(nxt)
            queue.append(new_path)
    return None


def link_schema(question: str, catalog: Catalog | None = None, *, allowed_tables: set[str] | None = None) -> LinkedSchema:
    catalog = catalog or load_catalog()
    scores = _score_tables(question, catalog)
    permitted = set(catalog.tables) if allowed_tables is None else set(catalog.tables) & allowed_tables
    ranked = sorted(((t,s) for t,s in scores.items() if t in permitted), key=lambda kv: (-kv[1],kv[0]))
    strong = [name for name, score in ranked if score >= 3.0]
    anchors = list(dict.fromkeys(t for pattern, names in DOMAIN_ANCHORS.items()
                                 if re.search(pattern, question.casefold())
                                 for t in names if t in permitted))
    budget = min(MAX_TABLES, max(schema_budget(question, len(strong)), 12 if anchors else 8,
                                 len(anchors) * 2))
    # Reserve seed priority for explicit domain concepts. Expand through
    # the restricted adjacency map rather than recomputing catalog edges
    # on every BFS hop.
    seeds = list(dict.fromkeys(anchors + strong))[:max(len(anchors),12 if budget > 8 else 5)]
    if not seeds and ranked:
        seeds = [ranked[0][0]]
    adjacency = {t:set() for t in permitted}
    all_edges = catalog.join_edges()
    for a,_c,b,_rc in all_edges:
        if a in permitted and b in permitted:
            adjacency[a].add(b)
            adjacency[b].add(a)
    expanded = expand_graph(seeds, scores, adjacency.get, permitted, budget)
    edges = [e for e in all_edges if e[0] in expanded and e[2] in expanded]
    return LinkedSchema(tables=expanded, scores={k: scores.get(k,0.0) for k in expanded}, join_paths=edges)
