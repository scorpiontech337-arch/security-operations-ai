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
MAX_TABLES = 8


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
    budget = schema_budget(question, len(strong))
    seeds = strong[:12 if budget > 8 else 5] or ([ranked[0][0]] if ranked else [])
    expanded = expand_graph(seeds, scores, catalog.neighbours, permitted, budget)
    edges = [e for e in catalog.join_edges() if e[0] in expanded and e[2] in expanded]
    return LinkedSchema(tables=expanded, scores={k: scores.get(k,0.0) for k in expanded}, join_paths=edges)
