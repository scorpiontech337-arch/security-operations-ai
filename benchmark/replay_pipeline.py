"""Offline engine plumbing replay, never an LLM accuracy measurement.

Inject reviewed/draft reference SQL using a fake planner, while running the
real schema linker, SQL validator and result verifier. Execute in a private
SQLite shadow. No business rows or SQL are printed.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
from unittest.mock import patch

from offline_reference_check import ROOT, CATALOG, shadow, mysql_subset, translate
from score import read_questions, compare


def main():
    from app.text_to_sql.engine import TextToSQLEngine
    from app.core.config import get_settings
    from app.text_to_sql import engine as engine_module
    from app.execution.service import ExecutionResult
    from app.database.models import Role
    from app.text_to_sql.linking import link_schema
    from app.text_to_sql.validator import validate_sql

    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump",type=Path)
    ap.add_argument("--as-of",type=date.fromisoformat,default=date.today())
    args=ap.parse_args()
    as_of=args.as_of.isoformat()
    refs=json.loads((ROOT/"reference_draft.json").read_text())
    questions=read_questions(ROOT/"questions.md")
    variants=json.loads((ROOT/"language_variants.json").read_text())
    conn=shadow(json.loads(CATALOG.read_text()),args.dump)
    mysql_subset(conn)
    counts=Counter()
    table_hits=table_total=complete=0
    language_counts=Counter()

    def execute(sql):
        cursor=conn.execute(translate(sql,as_of))
        cols=[x[0] for x in cursor.description]
        rows=cursor.fetchmany(501)
        return ExecutionResult(columns=cols,rows=[dict(zip(cols,r)) for r in rows[:500]],
                               row_count=min(len(rows),500),truncated=len(rows)>500)

    class ReplayGateway:
        def __init__(self,r,english):
            self.r=r
            self.english=english
        def chat(self,*,task,messages,**kwargs):
            if task=="routing":
                content=self.english
            else:
                content=json.dumps({"plan":{"intent":"list","expected_columns":self.r["columns"],
                                            "needs_clarification":False},"sql":self.r["sql"]})
            return {"choices":[{"message":{"content":content}}],"provider":"replay","model":"reference-replay"}

    try:
        with patch.object(engine_module,"execute_sql",execute):
            for i in range(1,101):
                ref=refs[str(i)]
                question=questions[i]
                validation=validate_sql(ref["sql"],Role.admin)
                if not validation.ok:
                    counts["invalid_reference"]+=1
                    continue
                needed=set(validation.tables);got=set(link_schema(question).tables)
                table_hits+=len(needed & got);table_total+=len(needed)
                complete+=needed<=got
                expected=execute(ref["sql"])
                if expected.truncated:
                    counts["reference_truncated"]+=1
                    continue
                cases=[("english",question)]
                cases+=list(variants.get(str(i),{}).items())
                for lang,q in cases:
                    test_engine=TextToSQLEngine(settings=get_settings().model_copy(update={"sql_v3_enabled":False}),gateway=ReplayGateway(ref,question))
                    test_engine.reference_date=as_of
                    outcome=test_engine.ask(q,role=Role.admin)
                    if outcome.status=="ok" and outcome.verification.get("verified"):
                        actual=ExecutionResult(columns=outcome.columns,rows=outcome.rows,row_count=len(outcome.rows))
                        status=compare(expected,actual,ordered=ref["ordered"])
                    else:
                        status=outcome.status
                    counts[status]+=1
                    language_counts[f"{lang}:{status}"]+=1
                    if status!="pass":
                        print(json.dumps({"id":i,"language":lang,"status":status}))
    finally: conn.close()
    print(json.dumps({"mode":"injected_reference_replay_NOT_LLM_accuracy",
                      "outcomes":dict(counts),"language_outcomes":dict(language_counts),
                      "schema_complete_questions":complete,"schema_expected_tables_retrieved":table_hits,
                      "schema_expected_tables_total":table_total}))
    return 0 if counts["pass"]==120 and complete==100 else 1


if __name__=="__main__":
    raise SystemExit(main())
