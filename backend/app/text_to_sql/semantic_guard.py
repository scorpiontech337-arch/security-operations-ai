"""V3 conservative business checks for model-authored SQL fallback.

These checks catch demonstrable relationship and status mistakes. They do
not certify semantic accuracy; unsupported shapes remain model-generated.
"""
from __future__ import annotations

import re
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import Scope, traverse_scope


def _edge_pairs(catalog):
    edges={((a,c),(b,d)) for a,c,b,d in catalog.join_edges()}
    endpoints={}
    for a,c,b,d in catalog.join_edges():
        endpoints.setdefault((a,c),set()).add((b,d))
    return edges,endpoints


def join_issues(sql, catalog):
    try:
        tree=sqlglot.parse_one(sql,read="mysql")
        scopes=traverse_scope(tree)
    except Exception:
        return []  # syntax validator handles parse failures
    edges,targets=_edge_pairs(catalog)
    # These are explicit, schema-evident but not declared FKs in this
    # database release. Never infer arbitrary similarly numbered IDs.
    for a,c,b,d in (("patrol_runs","site_id","sites","site_id"),
                    ("patrol_scans","site_id","sites","site_id")):
        if catalog.table(a) and catalog.table(b) and catalog.table(a).has_column(c) and catalog.table(b).has_column(d):
            edges.add(((a,c),(b,d)))
    issues=[]
    for scope in scopes:
        mapping={a.lower():s[1].name.lower() for a,s in scope.selected_sources.items() if isinstance(s[1],exp.Table)}
        for join in scope.expression.args.get("joins") or []:
            condition=join.args.get("on")
            if condition is None:continue
            for eq in condition.find_all(exp.EQ):
                a,b=eq.this,eq.expression
                if not isinstance(a,exp.Column) or not isinstance(b,exp.Column):continue
                t1=mapping.get(a.table.lower());t2=mapping.get(b.table.lower())
                if not t1 or not t2 or a.table.lower()==b.table.lower():continue
                p=(t1,a.name.lower());q=(t2,b.name.lower())
                # Direct FK, same physical key, or two FKs to the same
                # parent key. Other comparisons require an explicit,
                # reviewed relationship rather than matching numeric IDs.
                valid=(p==q or (p,q) in edges or (q,p) in edges or bool(targets.get(p,set())&targets.get(q,set())))
                if not valid:
                    issues.append(f"join {p[0]}.{p[1]} = {q[0]}.{q[1]} is not a declared relationship or common FK target")
    return list(dict.fromkeys(issues))


# These status values are frequently hallucinated as additional filters.
# Accept only if the user's language-normalized question actually requests
# the corresponding state; clocks, assignments and counts alone do not
# imply a closed/on_site/deployed filter.
_STATUS_INTENT={
 "closed":r"\b(closed|closure)\b",
 "on_site":r"\b(currently (on.?site|checked in|present)|still checked in|without checkout|without check.?out|not checked out|on.?site)\b",
 "deployed":r"\b(deployed|deployment|posted|currently deployed)\b",
 "approved":r"\b(approved|approval|authorized|authorised)\b",
 "rejected":r"\b(rejected|rejection|declined)\b",
 "pending":r"\b(pending|awaiting|unapproved)\b",
}
def status_issues(sql, question):
    q=question.casefold()
    if "status" in q:return []
    try:tree=sqlglot.parse_one(sql,read="mysql")
    except Exception:return []
    problems=[]
    for eq in tree.find_all(exp.EQ):
        for col,val in [(eq.this,eq.expression),(eq.expression,eq.this)]:
            if not isinstance(col,exp.Column) or col.name.lower()!="status" or not isinstance(val,exp.Literal) or not val.is_string:continue
            value=val.this.casefold()
            pattern=_STATUS_INTENT.get(value)
            if pattern and not re.search(pattern,q):
                problems.append(f"unrequested status filter '{value}'; do not substitute a status for the requested facts")
    return list(dict.fromkeys(problems))


def output_contract(question):
    """Explicit caller-provided column ordering, not model-generated labels."""
    match=re.search(r"return (?:these|the following) columns in order(?:\s*\([^)]*\))?\s*:\s*([\w, ]+)(?:[.\n]|$)",question,re.I)
    if not match:return None
    cols=[x.strip() for x in match.group(1).split(",")]
    if not cols or not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",x) for x in cols):return None
    return cols


def projection_issues(sql,question):
    cols=output_contract(question)
    if not cols:return []
    try:tree=sqlglot.parse_one(sql,read="mysql")
    except Exception:return []
    if not isinstance(tree,exp.Select):return []
    issues=[]
    if [x.casefold() for x in tree.named_selects]!=[x.casefold() for x in cols]:
        issues.append("projection must exactly match the caller's requested output columns and order: "+", ".join(cols))
    if re.search(r"IDs rather than names",question,re.I):
        for item in tree.expressions:
            node=item.this if isinstance(item,exp.Alias) else item
            out=item.alias_or_name.casefold()
            if isinstance(node,exp.Column) and node.name.casefold()=="name" and "name" not in out:
                issues.append(f"output {out} requires the identifier, not the name string")
    return issues


def check(sql, question, catalog):
    return join_issues(sql,catalog)+status_issues(sql,question)+projection_issues(sql,question)


def verify_metrics(compiled, result, execute, validate, *, limit=None):
    """Independently count the intended frame and check key/metric invariants.
    This detects missing/duplicated groups; it is not an oracle for business intent.
    """
    problems=[]
    if tuple(result.columns)!=compiled.columns:
        problems.append("metric output columns differ from the compiled contract")
    keys=[tuple(r.get(c) for c in compiled.key_columns) for r in result.rows]
    if len(keys)!=len(set(keys)):problems.append("duplicate metric grain keys")
    for r in result.rows:
        for c in compiled.numeric_counts:
            v=r.get(c)
            if not isinstance(v,(int,float)) or isinstance(v,bool) or v<0 or int(v)!=v:
                problems.append("count metric is not a nonnegative integer")
                break
    try:
        if not validate(compiled.coverage_sql):raise ValueError("coverage validation failed")
        expected=execute(compiled.coverage_sql)
        n=expected.rows[0]["coverage_count"]
        if limit is not None:n=min(n,limit)
        if n!=len(result.rows):problems.append(f"independent frame count disagrees: expected {n}, got {len(result.rows)}")
    except Exception:
        problems.append("independent frame coverage could not be verified")
    return list(dict.fromkeys(problems))
