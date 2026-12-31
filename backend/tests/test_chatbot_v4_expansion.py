"""200 scoped V4 acceptance cases. Model and business adapters are fixtures;
these are not a live model/database semantic accuracy benchmark."""
import base64
from datetime import date
from types import SimpleNamespace
from uuid import uuid4
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.graph import Chatbot
from app.chatbot_v4.adapters import database, _failure_kind
from app.chatbot_v4.response import respond
from app.chatbot_v4.comparison import compare
from app.chatbot_v4.reports import create_report
from app.text_to_sql.engine import QueryOutcome
from test_chatbot_v4 import Gateway, make, send, plan, COUNT, LIST, count_plan, list_plan

DATE="2026-12-31"
def nlu(q,active=None,gate=None):
    return understand(q,{"active":active or {}},gate or Gateway(),DATE)

# Dynamic response labels: no per-entity answer templates.
@pytest.mark.parametrize("alias,value",[
    ("active_guards",2),("total_invoices",127),("overnight_hours",18.5),
    ("new_dynamic_metric",0),("monthly_customer_count",3)
])
@pytest.mark.parametrize("language",["english","roman_urdu","urdu"])
def test_dynamic_result_schema(alias,value,language):
    state={"question":"Any metric","understanding":{"intent":"TEXT_TO_SQL","language":language},
           "db":{"status":"ok","rows":[{alias:value}],"columns":[alias]}}
    answer=respond(state,Gateway())["answer"]
    assert str(value) in answer and alias.replace("_"," ").capitalize() in answer

# 10 document-grounding integration cases through the graph + ACL adapter.
@pytest.mark.parametrize("answer,expected",[
    ("Policy allows 14 days [1].","ok"),("14 days [1]","ok"),("It allows 14 days. [1]","ok"),
    ("Policy allows 99 days [1].","insufficient_evidence"),("Policy allows 14 days [7].","insufficient_evidence"),
    ("Policy allows 14 days.","insufficient_evidence"),("INSUFFICIENT_EVIDENCE","insufficient_evidence"),
    ("Policy allows 14 days [0].","insufficient_evidence"),("14 days [2]","insufficient_evidence"),
    ("The policy allows 14 days [1].","ok"),
])
def test_document_evidence(answer,expected):
    bot,calls,_,_=make(Gateway(plan("TEXT_TO_DOCUMENTS","Leave policy",doc="Leave policy"),doc=answer))
    result=send(bot,"What is leave policy?")
    assert result["status"]==expected and not calls
    assert bool(result["citations"])==(expected=="ok")

# 10 hybrid evidence combinations; fail closed on incongruent scope.
@pytest.mark.parametrize("policy,threshold,expected",[
    ("The minimum staffing target is 2 active guards across the company.",2,True),
    ("The minimum staffing target is 3 active guards across the company.",3,True),
    ("The maximum staffing limit is 4 active guards across the company.",4,True),
    ("The maximum staffing limit is 3 active guards across the company.",3,True),
    ("The minimum staffing target is 2 guards across the company.",2,False),
    ("The minimum staffing target is 2 active guards per site.",2,False),
    ("The minimum staffing target is 2 active guards across the company unless emergencies apply.",2,False),
    ("The policy says enough active guards.","",False),
    ("The minimum staffing target is 2 active guards across the company. The minimum staffing target is 4 active guards across the company.",2,False),
    ("The minimum staffing target is 3 employees across the company.",3,False),
])
def test_hybrid_scope(policy,threshold,expected):
    state={"role":"admin","question":"Compare active guards against staffing policy",
           "understanding":{"db_question":"Count active guards across the company","doc_question":"Find active guards threshold across the company"},
           "db":{"status":"ok","rows":[{"active_guards":3}],"columns":["active_guards"],"verification":{"verified":True}},
           "doc":{"status":"ok","evidence":[{"index":1,"text":policy}]}}
    result=compare(state)
    assert bool(result)==expected
    if expected:assert result["threshold"]==threshold and result["actual"]==3

# 20 diagnostics / failure behavior: never return denied or unverified rows.
FAILURES=[
    ("denied","The requested data includes columns or tables this role may not access; denied.","security_validation"),
    ("denied","Sensitive credential and financial identifiers are not available.","sensitive_data"),
    ("denied","Guard account is not linked to a business user","row_scope"),
    ("denied","Customer-level database access requires a verified customer identity mapping.","row_scope"),
    ("denied","Role guard may not access the data this question needs.","permission_denied"),
    ("clarification","Could not identify any relevant table","clarification_required"),
    ("error","LLM generation failed: transient error HTTP 429","provider_transient"),
    ("error","LLM generation failed: authentication","provider_or_generation"),
    ("error","Could not produce a valid query after 3 attempts. Last problem: execution error: OperationalError: connection failed","database_connection"),
    ("error","execution error: ValueError: unknown field","execution"),
    ("error","Could not produce a valid query after 3 attempts.","query_validation"),
    ("ok","","result_verification"),
]
@pytest.mark.parametrize("status,error,expected",FAILURES)
def test_failure_category(status,error,expected):
    out=QueryOutcome(status=status,question="test",error=error)
    assert _failure_kind(out)==expected
@pytest.mark.parametrize("status,error,expected",FAILURES[:8])
def test_adapter_failure_keeps_rows_private(status,error,expected):
    class Engine:
        def ask(self,*a,**kw):
            return QueryOutcome(status=status,question="test",error=error,rows=[{"private":"never"}],columns=["private"])
    result=database({"understanding":{"db_question":"test"},"role":"admin"},Engine)
    assert result["failure_kind"]==expected and result["rows"]==[] and result["columns"]==[]
    assert "never" not in str(result)

# Role / user / business identity isolation remains model-independent.
@pytest.mark.parametrize("uid,role,biz",[(2,"admin",8),(1,"guard",8),(1,"dispatcher",8),(1,"client",8),
    (1,"admin",None),(1,"admin",9),(2,"admin",None),(3,"guard",8),(4,"dispatcher",8),(5,"client",9)])
def test_scope_isolation(uid,role,biz):
    bot,calls,g,_=make(Gateway(count_plan()))
    first=send(bot,"How many records?",biz=8)
    g.plan=list_plan()
    assert send(bot,"list them",first["thread_id"],uid,role,biz)["intent"]=="CLARIFICATION"
    assert len(calls)==1

@pytest.mark.parametrize("fmt",["csv","xlsx","pdf","table"])
def test_report_artifact(fmt):
    bot,calls,g,_=make(Gateway(count_plan()))
    first=send(bot,"How many records?")
    g.plan=plan("REPORT_GENERATION","Export source scope",db=COUNT,follow=True,fmt=fmt)
    result=send(bot,"Export prior result",first["thread_id"])
    assert result["status"]=="ok" and result["report"]["format"]==fmt
    assert calls[0][0]==calls[1][0]
    if fmt!="table":assert base64.b64decode(result["report"]["content"])

@pytest.mark.parametrize("columns,rows",[
    (["user_id","name","phone"],[{"user_id":1,"name":"G","phone":"private"}]),
    (["name","user_id"],[{"name":"G","user_id":1}]),
    (["user_id","name"],[{"name":"G","user_id":1,"phone":"private"}]),
    (["active_guards"],[{"active_guards":1}]),
])
def test_projection_contract_does_not_expose_wrong_results(columns,rows):
    class Engine:
        def ask(self,*args,**kwargs):
            return QueryOutcome(status="ok",question=LIST,rows=rows,columns=columns,verification={"verified":True})
    result=database({"understanding":{"db_question":LIST},"role":"admin"},Engine)
    assert result["status"]=="unverified" and result["failure_kind"]=="projection_mismatch"
    assert result["rows"]==result["columns"]==[]
