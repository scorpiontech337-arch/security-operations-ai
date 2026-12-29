"""V3 fact-grain metric compiler.

Only registered semantic metrics, named dimensions and FK-verified routes
are accepted. The model cannot supply SQL fragments, join predicates or
measure expressions. Each metric is aggregated independently before joining
to a common result frame. Registry defaults are provisional business rules
unless the owner has confirmed them (see docs/v3_accuracy.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.text_to_sql.relational import Edge, PlanError, RelationalCatalog, ident, literal


@dataclass(frozen=True)
class Metric:
    fact: str
    expression: str
    routes: tuple[tuple[str, str, str, str], ...]
    keys: dict[str, str]
    description: str
    conditions: tuple[str, ...] = ()
    missing: str = "0"
    time: str | None = None


# Aliases are table names; explicit directional paths preserve fact grain.
# Keys below are dimensions, not arbitrary user-controlled expressions.
def metric(fact, expression, keys, description, *, routes=(), conditions=(), missing="0", time=None):
    return Metric(fact, expression, tuple(routes), keys, description, tuple(conditions), missing, time)

SHIFT = ("shift_assignments", "shift_id", "shifts", "shift_id")
ASSIGNEE = ("shift_assignments", "user_id", "users", "user_id")
SHIFT_SITE = ("shifts", "site_id", "sites", "site_id")
ATT_SITE = ("attendance_records", "site_id", "sites", "site_id")
ATT_USER = ("attendance_records", "user_id", "users", "user_id")
PAY_RUN = ("payroll_lines", "payroll_run_id", "payroll_runs", "payroll_run_id")
PAY_USER = ("payroll_lines", "user_id", "users", "user_id")
BILL_USER = ("invoice_lines", "user_id", "users", "user_id")
BILL_RUN = ("invoice_lines", "invoice_run_id", "invoice_runs", "invoice_run_id")
BILL_SITE = ("invoice_lines", "site_id", "sites", "site_id")
VISIT_SITE = ("visitor_logs", "site_id", "sites", "site_id")
INC_SITE = ("site_incidents", "site_id", "sites", "site_id")
ASSET_SITE = ("assets", "site_id", "sites", "site_id")
GUARD = "users.role_id = 3"
ACTIVE = "users.status = 1"
ASSIGN_KEYS = {"site_id":"shifts.site_id", "customer_id":"sites.customer_id",
               "user_id":"shift_assignments.user_id", "vendor_id":"users.vendor_id"}
ASSIGN_ROUTES = (SHIFT, SHIFT_SITE, ASSIGNEE)
ATT_KEYS = {"site_id":"attendance_records.site_id", "customer_id":"sites.customer_id",
            "user_id":"attendance_records.user_id", "vendor_id":"users.vendor_id"}
PAY_KEYS = {"payroll_run_id":"payroll_lines.payroll_run_id", "user_id":"payroll_lines.user_id",
            "vendor_id":"users.vendor_id", "period_start":"payroll_runs.period_start",
            "period_end":"payroll_runs.period_end"}
BILL_KEYS = {"invoice_run_id":"invoice_lines.invoice_run_id","user_id":"invoice_lines.user_id",
             "site_id":"invoice_lines.site_id","customer_id":"invoice_runs.customer_id"}
USER_KEYS = {"user_id":"users.user_id","vendor_id":"users.vendor_id","department":"users.department"}

METRICS: dict[str, Metric] = {
 "assigned_guards": metric("shift_assignments","COUNT(DISTINCT shift_assignments.user_id)", ASSIGN_KEYS,"Distinct guard-role users assigned to shifts (not only active/deployed); vendor belongs to the guard.",routes=ASSIGN_ROUTES,conditions=(GUARD,),time="shifts.starts_at"),
 "deployed_guards": metric("shift_assignments","COUNT(DISTINCT shift_assignments.user_id)", ASSIGN_KEYS,"Distinct active currently employed deployed guards",routes=ASSIGN_ROUTES,conditions=(GUARD,ACTIVE,"shift_assignments.status = 'deployed'"),time="shifts.starts_at"),
 "assigned_sites": metric("shift_assignments","COUNT(DISTINCT shifts.site_id)", ASSIGN_KEYS,"Distinct sites reached by assigned guards",routes=ASSIGN_ROUTES,conditions=(GUARD,),time="shifts.starts_at"),
 "assigned_customers": metric("shift_assignments","COUNT(DISTINCT sites.customer_id)", ASSIGN_KEYS,"Distinct customers reached by assigned guards",routes=ASSIGN_ROUTES,conditions=(GUARD,),time="shifts.starts_at"),
 "assignments": metric("shift_assignments","COUNT(DISTINCT shift_assignments.shift_assignment_id)",ASSIGN_KEYS,"Distinct scheduled assignment records",routes=ASSIGN_ROUTES,time="shifts.starts_at"),
 "scheduled_hours": metric("shift_assignments","SUM((TIMESTAMPDIFF(MINUTE,shifts.starts_at,shifts.ends_at)-COALESCE(shifts.break_minutes,0))/60.0)",ASSIGN_KEYS,"Scheduled person-hours: one shift duration less break per assignment, not per shift",routes=ASSIGN_ROUTES,time="shifts.starts_at"),
 "shifts": metric("shifts","COUNT(DISTINCT shifts.shift_id)",{"site_id":"shifts.site_id","customer_id":"sites.customer_id","vendor_id":"shifts.vendor_id"},"Scheduled shift records",routes=(SHIFT_SITE,),time="shifts.starts_at"),
 "attended_assignments": metric("attendance_records","COUNT(DISTINCT attendance_records.shift_assignment_id)",ASSIGN_KEYS,"Distinct scheduled assignments with matching attendance, attributed to assigned shift site",routes=(("attendance_records","shift_assignment_id","shift_assignments","shift_assignment_id"),SHIFT,SHIFT_SITE,ASSIGNEE),time="attendance_records.work_date"),
 "attending_guards": metric("attendance_records","COUNT(DISTINCT attendance_records.user_id)",ATT_KEYS,"Distinct guard-role users with attendance",routes=(ATT_SITE,ATT_USER),conditions=(GUARD,),time="attendance_records.work_date"),
 "recorded_hours": metric("attendance_records","SUM(TIMESTAMPDIFF(MINUTE,attendance_records.clock_in_at,attendance_records.clock_out_at)/60.0)",ATT_KEYS,"Recorded clock-in/out duration, all statuses (not paid/approved hours)",routes=(ATT_SITE,ATT_USER),conditions=("attendance_records.clock_in_at IS NOT NULL","attendance_records.clock_out_at IS NOT NULL"),time="attendance_records.work_date"),
 "invoice_total": metric("invoice_runs","SUM(invoice_runs.total_amount)",{"customer_id":"invoice_runs.customer_id","invoice_run_id":"invoice_runs.invoice_run_id"},"Invoice run total",time="invoice_runs.period_start"),
 "credit_total": metric("credit_notes","SUM(credit_notes.total_amount)",{"customer_id":"credit_notes.customer_id","invoice_run_id":"credit_notes.invoice_run_id"},"Credit-note total",time="credit_notes.created_at"),
 "billed": metric("invoice_lines","SUM(invoice_lines.line_total)",BILL_KEYS,"Invoice line total amount",routes=(BILL_RUN,BILL_SITE,BILL_USER),time="invoice_runs.period_start"),
 "billed_regular_hours": metric("invoice_lines","SUM(invoice_lines.regular_hours)",BILL_KEYS,"Invoice line regular hours",routes=(BILL_RUN,BILL_SITE,BILL_USER),time="invoice_runs.period_start"),
 "billed_overtime_hours": metric("invoice_lines","SUM(invoice_lines.ot_hours)",BILL_KEYS,"Invoice line overtime hours",routes=(BILL_RUN,BILL_SITE,BILL_USER),time="invoice_runs.period_start"),
 "billed_users": metric("invoice_lines","COUNT(DISTINCT invoice_lines.user_id)",BILL_KEYS,"Distinct billed employees",routes=(BILL_RUN,BILL_SITE,BILL_USER),time="invoice_runs.period_start"),
 "payroll_total_net": metric("payroll_runs","SUM(payroll_runs.total_net)",{"payroll_run_id":"payroll_runs.payroll_run_id","period_start":"payroll_runs.period_start","period_end":"payroll_runs.period_end"},"Stored payroll run net total",time="payroll_runs.period_start"),
 "payroll_net": metric("payroll_lines","SUM(payroll_lines.net_amount)",PAY_KEYS,"Payroll line net amount",routes=(PAY_RUN,PAY_USER),time="payroll_runs.period_start"),
 "payroll_gross": metric("payroll_lines","SUM(payroll_lines.gross_amount)",PAY_KEYS,"Payroll line gross amount",routes=(PAY_RUN,PAY_USER),time="payroll_runs.period_start"),
 "payroll_regular_hours": metric("payroll_lines","SUM(payroll_lines.regular_hours)",PAY_KEYS,"Payroll line regular hours",routes=(PAY_RUN,PAY_USER),time="payroll_runs.period_start"),
 "payroll_overtime_hours": metric("payroll_lines","SUM(payroll_lines.ot_hours)",PAY_KEYS,"Payroll line overtime hours",routes=(PAY_RUN,PAY_USER),time="payroll_runs.period_start"),
 "paid_employees": metric("payroll_lines","COUNT(DISTINCT payroll_lines.user_id)",PAY_KEYS,"Distinct employees appearing in payroll lines",routes=(PAY_RUN,PAY_USER),time="payroll_runs.period_start"),
 "active_employees": metric("users","COUNT(DISTINCT users.user_id)",USER_KEYS,"Employees still working: users.status=1",conditions=(ACTIVE,)),
 "active_guards": metric("users","COUNT(DISTINCT users.user_id)",USER_KEYS,"Active guard-role employees",conditions=(ACTIVE,GUARD)),
 "unchecked_guards": metric("users","COUNT(DISTINCT users.user_id)",USER_KEYS,"Active guards with no compliance check of any type",conditions=(ACTIVE,GUARD,"NOT EXISTS (SELECT compliance_checks.compliance_check_id FROM compliance_checks WHERE compliance_checks.user_id = users.user_id)")),
 "assets": metric("assets","COUNT(DISTINCT assets.asset_id)",{"site_id":"assets.site_id","customer_id":"sites.customer_id"},"Assets based at their master site",routes=(ASSET_SITE,)),
 "incidents": metric("site_incidents","COUNT(DISTINCT site_incidents.site_incident_id)",{"site_id":"site_incidents.site_id","customer_id":"site_incidents.customer_id","severity":"site_incidents.severity"},"Site incidents (all severities/statuses; customer from incident site)",routes=(INC_SITE,),time="site_incidents.occurred_at"),
 "visits": metric("visitor_logs","COUNT(DISTINCT visitor_logs.visitor_log_id)",{"site_id":"visitor_logs.site_id","customer_id":"sites.customer_id"},"All logs with check-in timestamp, including checked-out visits",routes=(VISIT_SITE,),conditions=("visitor_logs.check_in_at IS NOT NULL",),time="visitor_logs.check_in_at"),
 "visitor_hosts": metric("visitor_logs","COUNT(DISTINCT visitor_logs.host_user_id)",{"site_id":"visitor_logs.site_id","customer_id":"sites.customer_id"},"Distinct visitor hosts across all checked-in visitor logs",routes=(VISIT_SITE,),conditions=("visitor_logs.check_in_at IS NOT NULL",),time="visitor_logs.check_in_at"),
 "feedback_count": metric("worker_feedback","COUNT(DISTINCT worker_feedback.worker_feedback_id)",{"site_id":"worker_feedback.site_id","customer_id":"worker_feedback.customer_id","user_id":"worker_feedback.user_id"},"Feedback record count",time="worker_feedback.created_at"),
 "feedback_ratings": metric("worker_feedback","COUNT(worker_feedback.stars)",{"site_id":"worker_feedback.site_id","customer_id":"worker_feedback.customer_id","user_id":"worker_feedback.user_id"},"Count of non-null feedback ratings",time="worker_feedback.created_at"),
 "feedback_stars": metric("worker_feedback","AVG(worker_feedback.stars)",{"site_id":"worker_feedback.site_id","customer_id":"worker_feedback.customer_id","user_id":"worker_feedback.user_id"},"Average feedback stars; NULL if no rating (not zero)",missing="NULL",time="worker_feedback.created_at"),
 "daily_records": metric("worker_performance_daily","COUNT(DISTINCT worker_performance_daily.worker_performance_daily_id)",{"user_id":"worker_performance_daily.user_id"},"Daily employee performance records",time="worker_performance_daily.work_date"),
}

# A grain names full key columns and the dimension anchoring zero-activity
# rows. Period/category dimensions are explicit, never inferred from IDs.
GRAINS = {
 "customer": ("customer_id",), "site": ("site_id","customer_id"),
 "vendor": ("vendor_id",), "user": ("user_id",), "guard": ("user_id",), "invoice_run": ("invoice_run_id",),
 "payroll_run": ("payroll_run_id",), "customer_month": ("customer_id","ym"),
 "user_month": ("user_id","ym"), "vendor_payroll_period": ("vendor_id","period_start","period_end"),
 "site_severity": ("site_id","customer_id","severity"),
}
ANCHORS = {"customer":("customers","customer_id"),"site":("sites","site_id"),"vendor":("vendors","vendor_id"),
           "user":("users","user_id"),"guard":("users","user_id"),"invoice_run":("invoice_runs","invoice_run_id"),"payroll_run":("payroll_runs","payroll_run_id")}
SPECIAL_BROADCAST = {"vendor_payroll_period": {"active_employees","active_guards"},
                     "site_severity": {"assigned_guards","deployed_guards","assets","shifts"}}


def _metric_keys(m: Metric, grain: str, name: str) -> dict[str,str]:
    keys=GRAINS[grain]
    if name in SPECIAL_BROADCAST.get(grain,set()):
        keys=tuple(k for k in keys if k not in ("period_start","period_end","severity"))
    result={}
    for k in keys:
        if k == "ym" and m.time:
            result[k]=f"DATE_FORMAT({m.time},'%Y-%m')"
        elif k=="customer_id" and grain in ("site","site_severity") and m.fact=="site_incidents":
            result[k]="sites.customer_id"
        elif k in m.keys:
            result[k]=m.keys[k]
        else:
            raise PlanError(f"metric {name} incompatible with grain {grain}")
    return result


@dataclass(frozen=True)
class CompiledMetrics:
    sql: str
    columns: tuple[str, ...]
    key_columns: tuple[str, ...]
    numeric_counts: tuple[str, ...]
    coverage_sql: str
    grain: str
    coverage: str


class MetricCompiler:
    def __init__(self, catalog: RelationalCatalog):
        self.catalog=catalog

    def _usable(self, m: Metric):
        for a, col, b, target in m.routes:
            if Edge(a,col,b,target) not in self.catalog.forward_edges:
                raise PlanError(f"metric route is not an authorized declared FK: {a}.{col} -> {b}.{target}")
        if m.fact not in self.catalog.columns:
            raise PlanError("metric fact not authorized")
        # The final SQL validator independently validates every projected,
        # filtered and correlated column, including registry expressions.

    def compile(self, plan: dict[str,Any]) -> CompiledMetrics:
        if not isinstance(plan,dict) or set(plan)-{"grain","coverage","keys","measures","order_by","limit","filters","date_range"}:
            raise PlanError("unsupported metric plan fields")
        grain=plan.get("grain")
        if grain not in GRAINS: raise PlanError("unknown metric grain")
        all_keys=GRAINS[grain]
        coverage=plan.get("coverage","all" if grain in ANCHORS or grain in SPECIAL_BROADCAST else "observed")
        if coverage not in ("all","observed") or (coverage=="all" and grain not in ANCHORS and grain not in SPECIAL_BROADCAST):
            raise PlanError("unsupported coverage for this grain")
        key_fields=plan.get("keys") or [{"field":k,"as":k} for k in all_keys]
        if not isinstance(key_fields,list) or {x.get("field") for x in key_fields} != set(all_keys) or len(key_fields)!=len(all_keys):
            raise PlanError("metric plan must return all grain keys exactly once")
        aliases={x["field"]:x["as"] for x in key_fields}
        for a in aliases.values(): ident(a)
        measures=plan.get("measures")
        if not isinstance(measures,list) or not 1<=len(measures)<=16: raise PlanError("invalid metric count")
        if any(not isinstance(x,dict) or set(x)!={"metric","as"} for x in measures): raise PlanError("invalid metric selector")
        if len({x["metric"] for x in measures})!=len(measures): raise PlanError("duplicate metric")
        out_names=list(aliases.values())+[x["as"] for x in measures]
        if len(set(out_names))!=len(out_names): raise PlanError("duplicate metric alias")
        for a in out_names:ident(a)
        ctes=[]; full_ctes=[]; metric_info=[]
        # Grain filters can target only known keys; exact comparisons on
        # identifiers, never untrusted SQL expressions.
        filters=plan.get("filters",[])
        if not isinstance(filters,list) or len(filters)>12: raise PlanError("invalid grain filters")
        def where_filters(prefix):
            parts=[]
            for f in filters:
                if not isinstance(f,dict) or set(f)!={"field","op","value"} or f["field"] not in all_keys or f["op"] not in ("=","!=","<",">","<=",">=") or f["value"] is None:
                    raise PlanError("unsupported grain filter")
                parts.append(f"{prefix}.{ident(f['field'])} {f['op']} {literal(f['value'])}")
            return (" WHERE "+" AND ".join(parts)) if parts else ""
        date_range=plan.get("date_range")
        if date_range is not None:
            from datetime import date
            if not isinstance(date_range,dict) or set(date_range)!={"start","end"}:raise PlanError("date_range must be half-open start/end")
            start,end=(date.fromisoformat(date_range[x]) for x in ("start","end"))
            if start>=end:raise PlanError("invalid date range")
        for i,s in enumerate(measures):
            name=s["metric"];m=METRICS.get(name)
            if not m:raise PlanError("unknown semantic metric")
            self._usable(m);keys=_metric_keys(m,grain,name)
            # Prune unused registry routes. Some fact rows have NULL optional
            # foreign keys; an unnecessary join would silently drop them.
            used=" ".join([m.expression,*m.conditions,*keys.values(),(m.time or "") if date_range else ""])
            need={t for t in self.catalog.columns if __import__("re").search(r"\b"+t+r"\.",used)}
            for a,_,b,_ in reversed(m.routes):
                if b in need:need.add(a)
            joins=[]
            for a,col,b,target in m.routes:
                if b in need:joins.append(f" JOIN {ident(b)} ON {ident(a)}.{ident(col)} = {ident(b)}.{ident(target)}")
            predicates=list(m.conditions)
            # Never let unknown dimension associations create phantom keys.
            predicates.extend(f"{e} IS NOT NULL" for k,e in keys.items() if k!="severity")
            if date_range:
                if not m.time:raise PlanError(f"metric {name} has no date grain")
                predicates.extend((f"{m.time} >= {literal(start.isoformat())}",f"{m.time} < {literal(end.isoformat())}"))
            a=f"m{i}"
            select=", ".join(f"{e} AS {ident(k)}" for k,e in keys.items())
            cte=f"{a} AS (SELECT {select}, {m.expression} AS metric_value FROM {ident(m.fact)}"+"".join(joins)
            if predicates:cte+=" WHERE "+" AND ".join(predicates)
            cte+=" GROUP BY "+", ".join(keys.values())+")"
            ctes.append(cte);metric_info.append((a,s,m,tuple(keys)))
            if tuple(keys)==all_keys:full_ctes.append(a)
        def keyselect(a,ks):return ", ".join(f"{a}.{ident(k)}" for k in ks)
        # All-dimension frames do not depend on fact existence.
        if coverage=="all" and grain in ANCHORS:
            table,key=ANCHORS[grain]
            if table not in self.catalog.columns or not set(all_keys)<=self.catalog.columns[table]:raise PlanError("anchor fields not authorized")
            frame="SELECT "+", ".join(ident(k) for k in all_keys)+" FROM "+ident(table)
            if grain=="guard":frame+=" WHERE role_id=3"
        elif coverage=="all" and grain=="vendor_payroll_period":
            frame="SELECT v.vendor_id, p.period_start, p.period_end FROM vendors v CROSS JOIN (SELECT DISTINCT period_start, period_end FROM payroll_runs) p"
        elif coverage=="all" and grain=="site_severity":
            frame="SELECT s.site_id,s.customer_id,z.severity FROM sites s LEFT JOIN (SELECT DISTINCT site_id,severity FROM site_incidents) z ON z.site_id=s.site_id"
        else:
            if not full_ctes:raise PlanError("observed frame requires at least one full-grain metric")
            frame=" UNION ".join(f"SELECT {keyselect(a,all_keys)} FROM {a}" for a in full_ctes)
            if grain=="guard":frame="SELECT k.user_id FROM ("+frame+") k JOIN users u ON u.user_id=k.user_id WHERE u.role_id=3"
        ctes.append("frame AS ("+frame+")")
        projection=[f"f.{ident(x['field'])} AS {ident(x['as'])}" for x in key_fields]
        joins=[]
        for a,s,m,keys in metric_info:
            # MySQL null-safe equality is required for the no-incident severity bucket.
            joins.append(f" LEFT JOIN {a} ON "+" AND ".join(f"{a}.{ident(k)} <=> f.{ident(k)}" for k in keys))
            x=f"{a}.metric_value";projection.append(f"{x if m.missing=='NULL' else 'COALESCE('+x+',0)'} AS {ident(s['as'])}")
        prefix="WITH "+", ".join(ctes)
        sql=prefix+" SELECT "+", ".join(projection)+" FROM frame f"+"".join(joins)+where_filters("f")
        orders=[]
        for o in plan.get("order_by",[]):
            if set(o)!={"by","direction"} or o["by"] not in out_names or o["direction"] not in ("ASC","DESC"):raise PlanError("invalid ordering")
            orders.append(ident(o["by"])+" "+o["direction"])
        if orders:sql+=" ORDER BY "+", ".join(orders)
        limit=plan.get("limit")
        if limit is not None:
            if type(limit) is not int or not 1<=limit<=500:raise PlanError("invalid metric limit")
            sql+=" LIMIT "+str(limit)
        coverage_sql=prefix+" SELECT COUNT(*) AS coverage_count FROM frame f"+where_filters("f")
        counts=tuple(s["as"] for _,s,m,_ in metric_info if m.expression.startswith("COUNT("))
        return CompiledMetrics(sql,tuple(out_names),tuple(aliases.values()),counts,coverage_sql,grain,coverage)


def metric_prompt(view: dict) -> str:
    """List only domain measures whose facts are relevant to this question."""
    lines=[]
    for name,m in METRICS.items():
        if m.fact not in view:continue
        compatible=[]
        for grain in GRAINS:
            try:_metric_keys(m,grain,name)
            except PlanError:continue
            compatible.append(grain)
        if compatible:lines.append(f"- {name}: {m.description}. Grains: {', '.join(compatible)}.")
    if not lines:return ""
    grains="; ".join(f"{k}={','.join(v)}" for k,v in GRAINS.items())
    return (
        "\nV3 SEMANTIC METRIC COMPILER (prefer when ALL requested measures and grain are covered):\n"
        "Return metric_plan instead of SQL: {\"grain\":\"customer\",\"coverage\":\"all\",\"keys\":[{\"field\":\"customer_id\",\"as\":\"customer_id\"}],"
        "\"measures\":[{\"metric\":\"invoice_total\",\"as\":\"invoice_total\"}],\"order_by\":[],\"filters\":[]}. "
        "Use every grain key exactly once; use the user's required output alias and order. All is every dimension row including zeros, observed is only keys with at least one fact. "
        "Use observed for explicitly matched/qualifying populations or monthly activity; all for comparisons for each dimension. "
        "Do not use metric_plan for unsupported measures, unrepresented filters, interval overlap, HAVING, ranking subsets, names or detail/list queries. "
        "A date_range may be specified only as {start: YYYY-MM-DD,end: YYYY-MM-DD} (exclusive end), when every metric has date meaning. "
        "Filters are exact grain-key predicates {field,op,value}. Do not silently drop any requirement. For a metric_plan set sql to empty string; do not also return relational_plan. "
        "Grains: "+grains+"\n"+"\n".join(lines)
    )
