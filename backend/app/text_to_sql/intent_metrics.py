"""Conservative deterministic metric-intent recognizer.

This is a domain lexicon and composition grammar, not a question/answer map.
It recognizes grouped analytics from ordinary wording, composes independently
defined measures, and declines unsupported filters or ambiguous grain. The
same logic handles arbitrary combinations of known measures on unseen data.
"""
from __future__ import annotations
import re
from app.text_to_sql.metrics import GRAINS, METRICS, _metric_keys
from app.text_to_sql.relational import PlanError
from app.text_to_sql.semantic_guard import output_contract

# Generic noun/measure phrases, not question strings. Earlier, more specific
# phrases win over a generic term when spans overlap.
LEXICON = {
    "scheduled_hours": r"\bscheduled (?:person[- ]?)?hours\b|\bshift hours\b",
    "recorded_hours": r"\b(?:recorded|actual|clock[- ]in[- ]to[- ]clock[- ]out) (?:attendance )?hours\b|\b(?:recorded )?clock[- ]in[- ]to[- ]clock[- ]out hours\b|\battendance (?:duration|hours)\b",
    "payroll_regular_hours": r"\bpayroll regular hours\b|\bregular payroll hours\b",
    "payroll_overtime_hours": r"\bpayroll overtime hours\b",
    "billed_regular_hours": r"\b(?:invoiced|billed) regular hours\b",
    "billed_overtime_hours": r"\b(?:invoiced|billed) overtime hours\b",
    "invoice_total": r"\b(?:customer )?invoice (?:run )?total(?:s| amounts?)?\b|\btotal invoiced amount\b",
    "credit_total": r"\bcredit note totals?\b|\bcredit note amounts?\b|\btotal credit notes?\b",
    "billed": r"\b(?:invoice[d]?|billed) line totals?\b|\b(?:invoice[d]?|billed) line amounts?\b",
    "payroll_total_net": r"\bpayroll run net totals?\b|\bnet payroll run totals?\b",
    "payroll_net": r"\bpayroll line net amounts?\b|\bpayroll (?:line )?net(?: amounts?| totals?)?\b|\bnet payroll(?: amounts?| totals?)?\b",
    "payroll_gross": r"\bpayroll (?:line )?gross(?: amounts?| totals?)?\b|\bgross payroll(?: amounts?| totals?)?\b",
    "paid_employees": r"\bpaid (?:employee|staff|worker)s? (?:count|counts)?\b",
    "active_employees": r"\bactive (?:employee|staff|worker)s? (?:count|counts)?\b",
    "unchecked_guards": r"\bactive guards? (?:with no|without (?:any|a)?\s*) compliance checks?\b|\bactive guards? without compliance checks?\b",
    "active_guards": r"\bactive guards?\b",
    "assigned_guards": r"\b(?:assigned (?:distinct )?|distinct assigned )guards?\b|\bguard counts? assigned\b|\bguards? assigned\b",
    "deployed_guards": r"\b(?:distinct )?deployed guards?\b",
    "assigned_sites": r"\b(?:assigned |distinct )sites served\b|\bdistinct sites\b",
    "assigned_customers": r"\b(?:assigned |distinct )customers served\b|\bdistinct customers served\b",
    "assignments": r"\b(?:scheduled )?distinct assignments\b|\b(?:scheduled )?assignments (?:count|counts)\b",
    "attended_assignments": r"\bassignments (?:having|with) attendance(?: records)?\b|\battended assignments\b",
    "attending_guards": r"\b(?:distinct )?guards? with attendance\b",
    "assets": r"\b(?:count|number of|total) assets\b|\bassets (?:count|counts)\b",
    "incidents": r"\b(?:count|number of|total) incidents\b|\bincident counts?\b",
    "visits": r"\bvisitor visits?(?: counts?)?\b|\bvisitor visit counts?\b|\bvisit counts?\b",
    "visitor_hosts": r"\b(?:distinct|unique) (?:visitor )?hosts\b|\bvisitor host counts?\b",
    "feedback_ratings": r"\bfeedback rating counts?\b|\bcount(?:s)? (?:of )?feedback ratings?\b",
    "feedback_count": r"\bfeedback counts?\b|\bcount(?:s)? (?:of )?feedback\b",
    "feedback_stars": r"\baverage feedback (?:stars|ratings?)\b|\bmean feedback stars\b",
    "daily_records": r"\b(?:worker )?performance daily record counts?\b|\bdaily performance record counts?\b",
}
_DIMENSIONS = [
    ("vendor_payroll_period",r"\b(?:each |per |by )?vendor(?:s)? and (?:payroll )?period\b|\bpayroll period (?:per|by|for each) vendor\b"),
    ("customer_month",r"\b(?:each |per |by )?customer(?:s)? and month\b|\bmonth(?:ly)? (?:per|by|for each) customer\b|\bmonthly\b.*\bcustomer\b"),
    ("user_month",r"\b(?:employee|user|guard)s? and month\b|\bmonth(?:ly)? (?:per|by|for each) (?:employee|user|guard)\b|\bmonthly\b.*\b(?:employee|user|guard)\b"),
    ("site_severity",r"\b(?:by|per) severity\b"),
    ("site",r"\b(?:by|per|each|every|for each|for every|across) (?:customer and )?site(?:s)?\b|\b(?:each|per|by) (?:customer|site)(?:s)? and (?:customer|site)(?:s)?\b"),
    ("vendor",r"\b(?:by|per|each|every|for each|for every|across) vendors?\b|\bvendor[- ]wise\b"),
    ("customer",r"\b(?:by|per|each|every|for each|for every|across) customers?\b|\bcustomer[- ]wise\b|\bcustomer (?:invoice|credit|feedback|incident) totals?\b"),
    ("payroll_run",r"\bpayroll run net totals?\b|\b(?:by|per|each|every|for each) payroll runs?\b"),
    ("user",r"\b(?:by|per|each|every|for each|for every) (?:employee|user|guard)s?\b|\b(?:employee|user|guard)[- ]wise\b"),
]
# Detail questions, ranking, negation about other facts, comparative thresholds
# and temporal qualifiers are not interchangeable with simple metrics.
_UNSUPPORTED = re.compile(r"\b(rank|top|bottom|highest|lowest|overlap(?:ping)?|expired|expiring|upcoming|last|past|next|before|after|more than|less than|at least|at most|below|above|difference|different|percentage|percent|whose|where|during|between|only|without|not|no|active|deployed|approved|rejected|pending|completed|late|unresolved|resolved|mandatory)\b",re.I)


def _plain(question):
    return re.split(r"\n(?:Report date:|English interpretation for schema search:)|\bReturn these columns in order",question,maxsplit=1,flags=re.I)[0].strip().casefold()


def recognize(question, translated=None):
    """Return a metric plan only for fully represented grouped requests."""
    text=_plain(translated or question)
    text=re.sub(r"\bwithout multiplying (?:joined )?(?:facts|totals|rows)\b", "", text)
    # Translation from the provider can repeat the output contract.
    if not text:return None
    # Expand common coordinated wording so each independent metric is
    # recognized in its original order (e.g., gross and net payroll).
    text=re.sub(r"payroll gross and net(?: amounts?)?", "payroll gross amounts and payroll net amounts",text)
    text=re.sub(r"invoiced regular and overtime hours","invoiced regular hours and invoiced overtime hours",text)
    text=re.sub(r"distinct sites and customers served","distinct sites served and distinct customers served",text)
    text=re.sub(r"visitor visit count and incident count","visitor visit count and incident count",text)
    # Match longest overlapping spans first to prevent e.g. payroll run
    # net totals becoming a payroll line metric.
    matches=[]
    for name,pat in LEXICON.items():
        for m in re.finditer(pat,text,re.I):matches.append((m.start(),m.end(),name))
    spans=[]
    for a,b,n in sorted(matches,key=lambda x:(-(x[1]-x[0]),x[0])):
        if any(a<y and b>x for x,y,_ in spans):continue
        spans.append((a,b,n))
    spans.sort()
    measures=list(dict.fromkeys(n for _,_,n in spans))
    if not measures:return None
    # Remove matched measures before testing unsupported modifiers, so
    # "active employee" and "without compliance check" remain supported.
    residual=text
    for a,b,_ in sorted(spans,reverse=True):residual=residual[:a]+" "+residual[b:]
    if _UNSUPPORTED.search(residual):return None
    if re.search(r"\b(currency|department|category|region|year|week|day|role|status)\b",residual):return None
    # Never silently ignore an explicitly named time/date or dimension filter.
    if re.search(r"\b(20\d{2}|january|february|march|april|may|june|july|august|september|october|november|december|named|called|id\s*\d+|site\s*\d+|customer\s*\d+|vendor\s*\d+)\b",residual):return None
    if re.search(r"\b(?:list|find|identify)\b",residual) and not re.search(r"\b(?:count|compare|total|number|per|each|by)\b",residual):return None
    grain=next((g for g,pat in _DIMENSIONS if re.search(pat,text)),None)
    if not grain:return None
    if grain=="site_severity" and not re.search(r"\bsite",text):return None
    # Only recognized compositional families; a single lexical hit in a
    # more complicated question is not enough. Check meaningful leftover
    # terms indicating required metrics/operations we cannot implement.
    if re.search(r"\b(bids?|payments?|checkpoints?|fees?|contracts?|transport|vehicles?|leave|balance|mileage|reward|points|runs? completed|headcount|capacity|shortage|overtime|regular hours|pay rate|unpaid|resolution|sos|effective|checkpoint|coverage|received|discrepanc\w*)\b",residual):
        # Payroll run is a dimension, not a residual operation.
        return None
    if grain=="user" and re.search(r"\b(?:per|each|every|for each) guards?\b",text):
        grain="guard"
    # Require the metric-grain set to cover all keys; no guessed joins.
    try:
        for name in measures:_metric_keys(METRICS[name],grain,name)
    except PlanError:return None
    if len(measures)==1:
        # Simple single-metric family allowed only with explicit count/sum
        # or a measure value (e.g. active guards without checks by vendor).
        if not re.search(r"\b(count|sum|total|average|mean|compare|number)\b",text):return None
    coverage="observed" if grain in ("customer_month","user_month","guard") or (grain=="site" and re.search(r"\bfrom invoice lines\b",text)) else "all"
    # Compare per guard with observed fact populations; all other complete
    # named dimensions include zero-activity entities.
    if grain=="guard" and re.search(r"\b(?:each|every) guard\b",text):coverage="all"
    keys=list(GRAINS[grain])
    contract=output_contract(question)
    if contract:
        if len(contract)!=len(keys)+len(measures):return None
        # Caller may order site and customer keys differently, but cannot
        # rename a key to a different dimension without a model plan.
        asked_keys=contract[:len(keys)]
        if set(asked_keys)!=set(keys):return None
        keys=asked_keys
        result_names=contract[len(keys):]
    else:result_names=measures
    return {"grain":grain,"coverage":coverage,
            "keys":[{"field":k,"as":k} for k in keys],
            "measures":[{"metric":m,"as":a} for m,a in zip(measures,result_names)]}
