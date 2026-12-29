"""Strict live V3 benchmark with resumable, private aggregate-only logs.

Run on a frozen isolated read-only MariaDB snapshot, never production.
No credentials, database result rows or generated SQL are written by default.
The output contract is supplied to the engine; ground-truth SQL/rows are not.
"""
from __future__ import annotations
import argparse, collections, hashlib, json, os, re, time
from pathlib import Path
from score import ROOT, compare, read_questions
from app.core.config import get_settings
from app.database.models import Role
from app.execution.service import execute_sql, ExecutionResult
from app.text_to_sql.engine import TextToSQLEngine
from app.text_to_sql.validator import validate_sql


def fixed_date(sql, date):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date):raise ValueError("date must be YYYY-MM-DD")
    from datetime import date as dt
    dt.fromisoformat(date)
    return re.sub(r"\bCURRENT_DATE\b",f"'{date}'",re.sub(r"\bCURRENT_TIMESTAMP\b",f"'{date} 00:00:00'",sql,flags=re.I),flags=re.I)


def summarize(rows):
    groups={"overall":rows,"nonempty":[x for x in rows if x["expected_count"]>0],"empty":[x for x in rows if x["expected_count"]==0]}
    for name in ("english","urdu","roman_urdu"):groups[name]=[x for x in rows if x["language"]==name]
    return {k:{"cases":len(v),"statuses":dict(collections.Counter(x["status"] for x in v)),
               "pass_pct":round(100*sum(x["status"]=="pass" for x in v)/len(v),2) if v else None}
            for k,v in groups.items()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference",type=Path,required=True)
    p.add_argument("--as-of",required=True)
    p.add_argument("--language",choices=("all","english","urdu","roman_urdu"),default="all")
    p.add_argument("--confirm-test-db",action="store_true",required=True)
    p.add_argument("--output",type=Path,required=True,help="Private JSONL path OUTSIDE repository")
    p.add_argument("--interval",type=float,default=4.5)
    p.add_argument("--retry-rate-limit",action="store_true",help="Resume only provider-rate-limited cases; never re-score incorrect answers")
    args=p.parse_args()
    if args.interval<0:raise ValueError("interval must be nonnegative")
    if args.output.resolve().is_relative_to(ROOT.parent.resolve()):
        raise ValueError("Output must be outside the repository")
    ref=json.loads(args.reference.read_text()); qs=read_questions(ROOT/"questions.md")
    variants=json.loads((ROOT/"language_variants.json").read_text())
    cases=[(i,"english",q) for i,q in qs.items()]+[(int(i),l,q) for i,vs in variants.items() for l,q in vs.items()]
    cases=[x for x in cases if args.language in ("all",x[1])]
    # Resume contracts must match the exact suite and as-of date.
    suite=hashlib.sha256(args.reference.read_bytes()+(ROOT/"questions.md").read_bytes()+(ROOT/"language_variants.json").read_bytes()+args.as_of.encode()).hexdigest()
    latest={}
    if args.output.exists():
        for line in args.output.read_text().splitlines():
            x=json.loads(line)
            if x.get("suite")!=suite:raise ValueError("Output is for a different reference/snapshot date; use a new output")
            latest[x["id"],x["language"]]=x
    args.output.parent.mkdir(parents=True,exist_ok=True)
    os.umask(0o077)
    # Validate all reference SQL before scoring; error on invalid references.
    engine=TextToSQLEngine();expected={}
    for i,_,_ in cases:
        if i in expected:continue
        sql=fixed_date(ref[str(i)]["sql"],args.as_of)
        if not validate_sql(sql,Role.admin,engine.catalog).ok:raise ValueError(f"invalid reference {i}")
        ex=execute_sql(sql)
        if ex.truncated:raise ValueError(f"truncated reference {i}")
        expected[i]=ex
    with args.output.open("a",encoding="utf-8") as f:
        for i,l,q in cases:
            old=latest.get((i,l))
            if old and not (args.retry_rate_limit and old["status"]=="rate_limited"):continue
            ex=expected[i];r=ref[str(i)]
            prompt=q+"\nReport date: "+args.as_of+". Return these columns in order (IDs rather than names unless specified): "+", ".join(r["columns"])+". "+r.get("interpretation","")
            t=time.monotonic();outcome=TextToSQLEngine();outcome.reference_date=args.as_of
            try:
                o=outcome.ask(prompt,role=Role.admin)
                status=o.status
                if status=="ok":
                    status=compare(ex,ExecutionResult(rows=o.rows,columns=o.columns,row_count=len(o.rows)),ordered=r.get("ordered",False)) if o.verification.get("verified") else "unverified"
                elif "HTTP 429" in (o.error or ""):status="rate_limited"
                result={"status":status,"actual_count":len(o.rows) if o.status=="ok" else None,
                        "model":o.model,"assurance":o.verification.get("assurance"),"llm_calls":o.usage.get("llm_calls")}
            except Exception:
                result={"status":"evaluation_error","actual_count":None}
            result.update(suite=suite,id=i,language=l,expected_count=len(ex.rows),seconds=round(time.monotonic()-t,2))
            f.write(json.dumps(result)+"\n");f.flush();os.fsync(f.fileno())
            latest[i,l]=result;print(json.dumps(result),flush=True)
            if result["status"]=="rate_limited":
                print("Provider rate limit: stop, resume after cooling down.",flush=True);break
            time.sleep(args.interval)
    chosen=[latest[i,l] for i,l,_ in cases if (i,l) in latest]
    print(json.dumps({"planned":len(cases),"attempted":len(chosen),"results":summarize(chosen)},indent=2))
    return 0 if len(chosen)==len(cases) and all(x["status"]=="pass" for x in chosen) else 1

if __name__=="__main__":raise SystemExit(main())
