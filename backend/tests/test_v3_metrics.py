"""1,000 seeded, populated-data metric regression checks.

The independently calculated Python oracle is not a SQL string or an LLM
completion. These are compiler tests, NOT natural-language accuracy tests.
"""
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
import json
import random
import sqlite3
import sys

import pytest

from app.database.models import Role
from app.schema_catalog.service import load_catalog
from app.text_to_sql.metrics import MetricCompiler, METRICS, GRAINS
from app.text_to_sql.relational import RelationalCatalog, PlanError
from app.text_to_sql.semantic_guard import join_issues, status_issues, projection_issues, verify_metrics
from app.text_to_sql.validator import validate_sql

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"benchmark"))
from offline_reference_check import shadow, mysql_subset, translate, CATALOG


@lru_cache
def compiler():
    c=load_catalog()
    return MetricCompiler(RelationalCatalog(c.filtered_schema(Role.admin,c.table_names())))


def fixture(seed):
    r=random.Random(seed)
    # Include dimension-only entities, repeated assignments, workers who
    # left, non-guard roles, paid/unpaid facts, NULL associations, and zeros.
    d={}
    d["customers"]=[(i,) for i in range(1,5)]
    d["sites"]=[(i,(i%3)+1) for i in range(1,6)]
    d["vendors"]=[(i,) for i in range(1,5)]
    d["users"]=[(i,r.choice([1,2,3,None]),r.choice([3,3,3,2]),r.choice([0,1,1])) for i in range(1,9)]
    d["shifts"]=[(i,r.randint(1,4),f"2026-10-{i:02d} 08:00:00",f"2026-10-{i:02d} 16:00:00",r.choice([0,30,60])) for i in range(1,7)]
    d["shift_assignments"]=[(i,r.randint(1,6),r.randint(1,8),r.choice(["deployed","other"])) for i in range(1,r.randint(3,14))]
    d["attendance_records"]=[]
    for i in range(1,r.randint(4,14)):
        dt=datetime(2026,10,r.randint(1,10),8)
        out=dt+timedelta(hours=r.randint(1,7)) if i%5 else None
        d["attendance_records"].append((i,r.randint(1,8),r.randint(1,4),dt.date().isoformat(),dt.isoformat(" "),out.isoformat(" ") if out else None,r.choice(["closed","approved","rejected"])))
    d["invoice_runs"]=[(i,r.randint(1,3),r.randint(0,2000),f"2026-10-{i:02d}") for i in range(1,5)]
    d["credit_notes"]=[(i,r.randint(1,3),r.randint(0,500)) for i in range(1,r.randint(1,7))]
    d["payroll_runs"]=[(i,r.randint(0,3000),f"2026-10-{i:02d}",f"2026-10-{i+5:02d}") for i in range(1,4)]
    d["payroll_lines"]=[(i,r.randint(1,2),r.randint(1,7),r.randint(0,1500),r.randint(0,1000),r.randint(1,30)) for i in range(1,r.randint(2,11))]
    d["assets"]=[(i,r.randint(1,4)) for i in range(1,r.randint(1,13))]
    d["site_incidents"]=[(i,r.randint(1,4),r.choice(["low","high"])) for i in range(1,r.randint(1,7))]
    d["site_incidents"]=[(i,site,sev,dict(d["sites"])[site]) for i,site,sev in d["site_incidents"]]
    d["visitor_logs"]=[(i,r.randint(1,4),r.randint(1,7),r.choice(["on_site","checked_out"]),"2026-10-01 08:00:00") for i in range(1,r.randint(1,10))]
    d["worker_feedback"]=[(i,r.randint(1,3),r.randint(1,7),r.randint(1,5)) for i in range(1,r.randint(1,10))]
    d["compliance_checks"]=[(i,r.randint(1,7)) for i in range(1,r.randint(1,8))]
    cols={"customers":"customer_id","sites":"site_id,customer_id","vendors":"vendor_id","users":"user_id,vendor_id,role_id,status",
        "shifts":"shift_id,site_id,starts_at,ends_at,break_minutes","shift_assignments":"shift_assignment_id,shift_id,user_id,status",
        "attendance_records":"attendance_record_id,user_id,site_id,work_date,clock_in_at,clock_out_at,status",
        "invoice_runs":"invoice_run_id,customer_id,total_amount,period_start","credit_notes":"credit_note_id,customer_id,total_amount",
        "payroll_runs":"payroll_run_id,total_net,period_start,period_end","payroll_lines":"payroll_line_id,payroll_run_id,user_id,gross_amount,net_amount,regular_hours",
        "assets":"asset_id,site_id","site_incidents":"site_incident_id,site_id,severity,customer_id","visitor_logs":"visitor_log_id,site_id,host_user_id,status,check_in_at",
        "worker_feedback":"worker_feedback_id,customer_id,user_id,stars","compliance_checks":"compliance_check_id,user_id"}
    c=shadow(json.loads(CATALOG.read_text()))
    # The shadow helper sets query_only; fixtures explicitly populate before
    # executing SELECT-only metric compiler code.
    c.execute("PRAGMA query_only=OFF")
    for table,rows in d.items():
        if rows:
            c.executemany(f"INSERT INTO {table} ({cols[table]}) VALUES ("+",".join(["?"]*len(rows[0]))+")",rows)
    c.commit();c.execute("PRAGMA query_only=ON");mysql_subset(c)
    return d,c


FAMILIES=[
 ("site",["assigned_guards","assets"],"all"),
 ("customer",["invoice_total","credit_total"],"all"),
 ("vendor",["payroll_gross","payroll_net"],"all"),
 ("customer",["feedback_stars","visits","incidents"],"all"),
 ("site_severity",["incidents","assigned_guards"],"all"),
 ("payroll_run",["payroll_total_net","payroll_net"],"all"),
 ("customer_month",["scheduled_hours","recorded_hours"],"observed"),
 ("user_month",["payroll_regular_hours","recorded_hours"],"observed"),
 ("vendor",["unchecked_guards","active_guards"],"all"),
 ("vendor_payroll_period",["paid_employees","active_employees"],"all"),
]


def oracle(d, family):
    sites=dict(d["sites"]);users={a:(v,role,st) for a,v,role,st in d["users"]}
    shifts={a:(site,i,o,b) for a,site,i,o,b in d["shifts"]}
    guards=defaultdict(set)
    for _,sh,u,_ in d["shift_assignments"]:
        if users[u][1]==3:guards[shifts[sh][0]].add(u)
    if family==0:
        return [(s,c,len(guards[s]),sum(a[1]==s for a in d["assets"])) for s,c in d["sites"]]
    if family==1:
        return [(c,sum(x[2] for x in d["invoice_runs"] if x[1]==c),sum(x[2] for x in d["credit_notes"] if x[1]==c)) for c, in d["customers"]]
    if family==2:
        return [(v,sum(x[3] for x in d["payroll_lines"] if users[x[2]][0]==v),sum(x[4] for x in d["payroll_lines"] if users[x[2]][0]==v)) for v, in d["vendors"]]
    if family==3:
        ans=[]
        for c, in d["customers"]:
            stars=[x[3] for x in d["worker_feedback"] if x[1]==c]
            ans.append((c,sum(stars)/len(stars) if stars else None,sum(sites[x[1]]==c for x in d["visitor_logs"]),sum(sites[x[1]]==c for x in d["site_incidents"])))
        return ans
    if family==4:
        out=[]
        for s,c in d["sites"]:
            severities={x[2] for x in d["site_incidents"] if x[1]==s} or {None}
            for sev in severities:out.append((s,c,sev,sum(x[1]==s and x[2]==sev for x in d["site_incidents"]),len(guards[s])))
        return out
    if family==5:
        return [(i,n,sum(x[4] for x in d["payroll_lines"] if x[1]==i)) for i,n,*_ in d["payroll_runs"]]
    if family in (6,7):
        a,b=defaultdict(float),defaultdict(float)
        if family==6:
            for _,sh,u,_ in d["shift_assignments"]:
                s,start,end,break_m=shifts[sh];a[sites[s],start[:7]]+=(datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/3600-break_m/60
        else:
            runs={i:start for i,_,start,_ in d["payroll_runs"]}
            for _,run,u,_,_,h in d["payroll_lines"]:a[u,runs[run][:7]]+=h
        for _,u,s,work,start,end,_ in d["attendance_records"]:
            if start and end:b[sites[s] if family==6 else u,work[:7]]+=(datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/3600
        return [(*key,a[key],b[key]) for key in set(a)|set(b)]
    if family==8:
        checked={x[1] for x in d["compliance_checks"]}
        return [(v,sum(v==x[1] and x[2]==3 and x[3]==1 and x[0] not in checked for x in d["users"]),
                   sum(v==x[1] and x[2]==3 and x[3]==1 for x in d["users"])) for v, in d["vendors"]]
    if family==9:
        return [(v,start,end,len({x[2] for x in d["payroll_lines"] if x[1]==run and users[x[2]][0]==v}),sum(x[1]==v and x[3]==1 for x in d["users"])) for v, in d["vendors"] for run,_,start,end in d["payroll_runs"]]
    raise AssertionError


def norm(rows):
    return sorted([tuple(round(v,8) if isinstance(v,float) else v for v in row) for row in rows],key=repr)


@pytest.mark.parametrize("seed",range(100))
@pytest.mark.parametrize("family",range(10))
def test_populated_metric_oracle(seed,family):
    grain,metrics,coverage=FAMILIES[family]
    p=compiler().compile({"grain":grain,"coverage":coverage,"measures":[{"metric":m,"as":m} for m in metrics]})
    d,c=fixture(seed)
    try:
        actual=c.execute(translate(p.sql,"2026-12-29").replace("<=>","IS")).fetchall()
        expected=oracle(d,family)
        assert norm(actual)==norm(expected)
        count=c.execute(translate(p.coverage_sql,"2026-12-29").replace("<=>","IS")).fetchone()[0]
        assert count==len(expected)
    finally:c.close()


@pytest.mark.parametrize("family",range(10))
def test_compiler_sql_permission_validation(family):
    grain,metrics,coverage=FAMILIES[family]
    p=compiler().compile({"grain":grain,"coverage":coverage,"measures":[{"metric":m,"as":m} for m in metrics]})
    assert validate_sql(p.sql,Role.admin).ok
    assert validate_sql(p.coverage_sql,Role.admin).ok


def test_reject_unsafe_or_unknown_metric_plan():
    c=compiler()
    for plan in [
        {"grain":"customer","measures":[{"metric":"invoice_total","as":"bad; DROP TABLE users"}]},
        {"grain":"customer","measures":[{"metric":"passwords","as":"x"}]},
        {"grain":"site","measures":[{"metric":"payroll_net","as":"x"}]},
        {"grain":"customer","measures":[{"metric":"invoice_total","as":"x"}],"filters":[{"field":"password","op":"=","value":"x"}]},
    ]:
        with pytest.raises((PlanError,KeyError)):c.compile(plan)


def test_semantic_fallback():
    cat=load_catalog()
    assert join_issues("SELECT v.vendor_id FROM vendors v JOIN sites s ON v.vendor_id=s.site_id",cat)
    assert not join_issues("SELECT s.site_id FROM sites s JOIN customers c ON s.customer_id=c.customer_id",cat)
    assert status_issues("SELECT a.attendance_record_id FROM attendance_records a WHERE a.status='closed'","recorded hours")
    assert not status_issues("SELECT a.attendance_record_id FROM attendance_records a WHERE a.status='closed'","closed attendance records")
    assert projection_issues("SELECT s.name AS site_id FROM sites s","Return these columns in order (IDs rather than names unless specified): site_id.")


@pytest.mark.parametrize("question,grain,names",[
    ("Show invoice totals and credit note amounts for every customer","customer",["invoice_total","credit_total"]),
    ("Compare gross payroll and net payroll by vendor","vendor",["payroll_gross","payroll_net"]),
    ("Compare recorded hours with scheduled hours by customer and month","customer_month",["recorded_hours","scheduled_hours"]),
    ("For every site, show count assets and distinct assigned guards","site",["assets","assigned_guards"]),
    ("Compare average feedback ratings and visitor visit counts per customer","customer",["feedback_stars","visits"]),
])
def test_unseen_intent_composition(question,grain,names):
    from app.text_to_sql.intent_metrics import recognize
    p=recognize(question)
    assert p and p["grain"]==grain
    assert [m["metric"] for m in p["measures"]]==names


@pytest.mark.parametrize("question",[
    "Rank the top 3 vendors by gross payroll",
    "Find employees whose attendance overlaps two shifts",
    "Compare invoice totals by customer in October 2026",
    "Compare invoice totals and credit note amounts by customer and currency",
    "For each vendor show active guards with expired mandatory checks",
    "Compare billed overtime hours with payroll overtime hours per guard over overlapping periods",
])
def test_complex_unsupported_intents_fall_back(question):
    from app.text_to_sql.intent_metrics import recognize
    assert recognize(question) is None


def test_engine_uses_local_metric_compiler_and_validates_frame(monkeypatch):
    from app.text_to_sql import engine as eng
    from app.execution.service import ExecutionResult
    d,c=fixture(42)
    class NoProvider:
        def chat(self,**kwargs):
            raise AssertionError("recognized English intent must not call provider")
    def execute(sql):
        cur=c.execute(translate(sql,"2026-12-29").replace("<=>","IS"))
        columns=[x[0] for x in cur.description]
        rows=[dict(zip(columns,r)) for r in cur.fetchall()]
        return ExecutionResult(rows=rows,columns=columns,row_count=len(rows))
    monkeypatch.setattr(eng,"execute_sql",execute)
    try:
        result=eng.TextToSQLEngine(gateway=NoProvider()).ask("Compare invoice totals and credit note amounts for every customer",role=Role.admin)
        assert result.status=="ok"
        assert result.verification["assurance"]=="compiled_metrics_and_frame_checked"
        assert norm([tuple(x.values()) for x in result.rows])==norm(oracle(d,1))
        assert result.usage["llm_calls"]==0
    finally:c.close()
