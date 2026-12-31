"""Generic, conservative numeric threshold evidence check.

The metric name is taken from the verified database column, never from
a business-entity allowlist or a database question template. Exact matching
is intentionally conservative; unsupported evidence remains partial.
"""
import re
from decimal import Decimal,InvalidOperation

# A document evidence grammar, not a user-question dispatch pattern.
_THRESHOLD=re.compile(
    r"\b(?:the )?(minimum|maximum) (?:[a-z]+ ){0,8}(?:target|requirement|limit|threshold)"
    r"(?: is| of|:)?\s+(\d[\d,]*(?:\.\d+)?)\s+([^.;\n]+)[.;]",re.I
)
_CONDITIONAL=re.compile(r"\b(?:unless|except|if|temporary|temporarily|effective|until|subject to)\b",re.I)

def _normalize(text):
    return " ".join(re.findall(r"[a-z0-9]+",str(text).casefold()))

def _metric(label):
    # Standard aggregate alias words, independent of database/schema.
    words=_normalize(label).split()
    while words and words[0] in {"count","total","number","distinct","of"}:words.pop(0)
    while words and words[-1] in {"count","total"}:words.pop()
    return " ".join(words)

def compare(state):
    db=state.get("db") or {}
    doc=state.get("doc") or {}
    u=state.get("understanding") or {}
    if state.get("role")!="admin" or db.get("status")!="ok" or doc.get("status")!="ok":
        return None
    if not db.get("verification",{}).get("verified"):return None
    rows,columns=db.get("rows",[]),db.get("columns",[])
    if len(rows)!=1 or len(columns)!=1:return None
    column=columns[0]
    subject=_metric(column)
    # Exact aggregate label + scope must be supported by both source queries;
    # no inferred entity synonyms or implicit company-wide comparison.
    dbq=_normalize(u.get("db_question",""))
    docq=_normalize(u.get("doc_question",""))
    if not subject or not re.search(r"\b"+re.escape(subject)+r"\b",dbq) or not re.search(r"\b"+re.escape(subject)+r"\b",docq):
        return None
    value=rows[0].get(column)
    if isinstance(value,bool) or value is None:return None
    try:actual=Decimal(str(value))
    except InvalidOperation:return None
    if not actual.is_finite() or actual<0:return None
    matches=[]
    for chunk in doc.get("evidence",[]):
        text=chunk.get("text","")
        if _CONDITIONAL.search(text):return None
        for m in _THRESHOLD.finditer(text):
            direction,num,description=m.groups()
            desc=_normalize(description)
            # Description must include the exact verified metric and any
            # scoped qualifiers verbatim in BOTH independently routed queries.
            if desc==subject: scope=""
            elif desc.startswith(subject+" "):scope=desc[len(subject):].strip()
            else:continue
            if not scope or dbq!=f"count {subject} {scope}" or not re.search(r"\b"+re.escape(scope)+r"\b",docq):
                continue
            matches.append((direction.lower(),Decimal(num.replace(",","")),chunk["index"],scope))
    unique={(a,b,d) for a,b,_,d in matches}
    if len(unique)!=1:return None
    direction,threshold,scope=next(iter(unique))
    indices=sorted({i for a,b,i,d in matches if (a,b,d)==(direction,threshold,scope)})
    met=actual>=threshold if direction=="minimum" else actual<=threshold
    gap=max(Decimal(0),threshold-actual if direction=="minimum" else actual-threshold)
    def number(x):return int(x) if x==x.to_integral_value() else float(x)
    return {"kind":"scalar_policy_threshold","actual":number(actual),"threshold":number(threshold),
            "direction":direction,"entity":subject,"scope":scope,"met":met,"gap":number(gap),
            "citation_indices":indices}
