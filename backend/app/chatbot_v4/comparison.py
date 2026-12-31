"""Conservative deterministic cross-source count/threshold comparison.

Only single, company-wide scalar counts and explicitly scoped minimum/
maximum policy sentences are supported. The source sentence must come from
an ACL-filtered, cited retrieved passage, not a generated answer. Unsupported,
conflicting, or differently scoped evidence stays partial.
"""
import re
from decimal import Decimal,InvalidOperation
from .nlu import _ACTIVE_COUNT

_ENTITY=r"(?:active (?:guards?|employees?)|(?:guards?|employees?|sites?|shifts?))"
_SCOPE=r"(?:across the company|company-wide|companywide|throughout the company|for the entire company|in total)"
_THRESHOLD=re.compile(rf"\b(?:the )?(minimum|maximum) (?:[a-z]+ ){{0,3}}(?:target|requirement|limit|threshold)(?: is| of|:)?\s+(\d[\d,]*)\s+({_ENTITY})\s+({_SCOPE})\s*(?:[.;]|$)",re.I)
_QUERY=re.compile(rf"^(?:how many|count(?: the)?|return(?: the)?)\s+({_ENTITY})(?:\s+(?:count|are there|in total|across the company|company-wide))?[?. ]*$",re.I)
_ACTIVE=re.compile(r"^How many guards have an active account and active employment status\?[ ]*$",re.I)
_COMPARISON=re.compile(r"\b(?:compare|against|versus|meet|compliant|compliance)\b",re.I)

def _entity(text):
    return text.lower().strip().rstrip("s")

def compare(state):
    u=state.get("understanding",{})
    db=state.get("db",{});doc=state.get("doc",{})
    if state.get("role")!="admin" or db.get("status")!="ok" or doc.get("status")!="ok":
        return None
    if not db.get("verification",{}).get("verified") or not _COMPARISON.search(state.get("question","")):
        return None
    q=u.get("db_question","")
    match=_QUERY.fullmatch(q)
    target="active guard" if _ACTIVE.fullmatch(q) or q==_ACTIVE_COUNT else _entity(match.group(1)) if match else None
    if target is None:
        return None
    rows=db.get("rows",[]);columns=db.get("columns",[])
    if len(rows)!=1 or len(columns)!=1:return None
    col=columns[0]
    if not re.search(r"(?:count|total|guards?|employees?|sites?|shifts?)",col,re.I):return None
    value=rows[0].get(col)
    if isinstance(value,bool) or value is None:return None
    try:actual=Decimal(str(value))
    except InvalidOperation:return None
    if not actual.is_finite() or actual<0 or actual!=actual.to_integral_value():return None
    thresholds=[]
    # Only exact statements in cited retrieved passages qualify; any
    # contradictory or qualified policy text is treated as unresolved.
    for ch in doc.get("evidence",[]):
        text=ch.get("text","")
        for m in _THRESHOLD.finditer(text):
            direction,num,entity,_=m.groups()
            if _entity(entity)!=target:continue
            # Do not treat exceptions/conditions or ambiguous effective dates
            # as unconditional thresholds.
            if re.search(r"\b(?:unless|except|if|temporary|temporarily|effective|until|per site|per shift)\b",text,re.I):return None
            thresholds.append((direction.lower(),int(num.replace(",","")),ch["index"]))
    unique={(a,b) for a,b,_ in thresholds}
    if len(unique)!=1:return None
    direction,threshold=next(iter(unique))
    # Respect the user's requested type of bound, when specified.
    question=state.get("question","").lower()
    if ("minimum" in question and direction!="minimum") or ("maximum" in question and direction!="maximum"):return None
    indices=sorted({i for a,b,i in thresholds if (a,b)==(direction,threshold)})
    actual=int(actual)
    met=actual>=threshold if direction=="minimum" else actual<=threshold
    return {"kind":"scalar_policy_threshold","actual":actual,"threshold":threshold,"direction":direction,
            "entity":target,"met":met,"gap":max(0,threshold-actual if direction=="minimum" else actual-threshold),
            "citation_indices":indices}
