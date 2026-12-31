"""V4 orchestration tests: actual LangGraph, fake business and model adapters."""
import base64
import json
from datetime import date
from types import SimpleNamespace
from uuid import UUID
from unittest.mock import patch
from langgraph.checkpoint.memory import InMemorySaver
from app.chatbot_v4.graph import Chatbot
from app.chatbot_v4.memory import owner_thread
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.reports import create_report
from app.text_to_sql.engine import QueryOutcome
from app.text_to_sql.semantic_guard import output_contract

class Engine:
    def __init__(self,calls,failed=False):
        self.calls=calls;self.failed=failed
    def ask(self,q,*,role,business_user_id=None):
        self.calls.append((q,role.value,business_user_id))
        # Test adapter honors the same output contract as the real V3 path.
        cols=output_contract(q) or ["active_guards","private_value"]
        row={c:("PRIVATE_FIXTURE_ROW" if c in {"private_value","name"} else 2) for c in cols}
        return QueryOutcome(status="error" if self.failed else "ok",question=q,rows=[row],columns=cols,verification={"verified":not self.failed})

class Gateway:
    def __init__(self,plan=None,doc="Policy allows 14 days [1]."):
        self.calls=[];self.plan=plan;self.doc=doc
    def chat(self,*,task,messages,**kwargs):
        self.calls.append((task,messages))
        assert "PRIVATE_FIXTURE_ROW" not in str(messages)
        if task=="rag":content=self.doc
        elif self.plan is not None:content=json.dumps(self.plan)
        else:raise RuntimeError("offline")
        return {"choices":[{"message":{"content":content}}]}

def plan(intent,q,db="",doc="",follow=False,fmt="table"):
    return dict(intent=intent,language="english",resolved_question=q,db_question=db,doc_question=doc,followup=follow,report_format=fmt,entities=[])

def retrieval(**kwargs):
    return [{"title":"Policy","section":"Leave","page":1,"doc_id":7,"text":"Policy allows 14 days.","dense_score":0.9}]

def make(g=None,saver=None,failed=False):
    calls=[];gate=g or Gateway();cp=saver or InMemorySaver()
    bot=Chatbot(cp,gateway=gate,engine_factory=lambda:Engine(calls,failed),retriever=retrieval,settings_factory=lambda:SimpleNamespace(rag_min_dense_score=.5),clock=lambda:date(2026,12,29))
    return bot,calls,gate,cp

def send(bot,q,tid=None,uid=1,role="admin",biz=None):
    return bot.chat(user_id=uid,role=role,business_user_id=biz,thread_id=tid,question=q)

def test_roman_urdu_active_fast_path_and_followup():
    bot,calls,gate,_=make()
    first=send(bot,"total activ guards kitny hn ?")
    assert first["status"]=="ok" and first["intent"]=="TEXT_TO_SQL"
    assert first["language"]=="roman_urdu" and not gate.calls
    assert "active employment" in calls[0][0]
    follow=send(bot,"unke names bhi batao",first["thread_id"])
    assert follow["status"]=="ok" and "population and filters" in calls[1][0]
    assert "active employment" in calls[1][0] and not gate.calls

def test_unassigned_fast_path():
    bot,calls,gate,_=make()
    x=send(bot,"wh sari shifts dikhao jo abhi tak kisi ko assign nhi hui hn")
    assert x["intent"]=="TEXT_TO_SQL" and x["status"]=="ok"
    assert "regardless of shift status" in calls[0][0]

def test_checkpoint_resume_and_memory_minimized():
    bot,_,_,cp=make()
    first=send(bot,"How many active guards are there?")
    restarted,calls,_,_=make(saver=cp)
    x=send(restarted,"their names",first["thread_id"])
    assert x["status"]=="ok" and len(calls)==1
    key=owner_thread(1,"admin",None,UUID(first["thread_id"]))
    mem=restarted.memory.read(key)
    assert "PRIVATE_FIXTURE_ROW" not in str(mem) and "rows" not in str(mem)
    assert mem["turn_count"]==2
    for snapshot in cp.list({"configurable":{"thread_id":key}}):
        assert "PRIVATE_FIXTURE_ROW" not in str(snapshot.checkpoint)

def test_isolation_user_role_business_id():
    bot,calls,_,_=make()
    first=send(bot,"How many active guards are there?",biz=8)
    for uid,role,biz in [(2,"admin",8),(1,"guard",8),(1,"admin",9)]:
        assert send(bot,"their names",first["thread_id"],uid,role,biz)["intent"]=="CLARIFICATION"
    assert len(calls)==1

def test_failed_request_no_old_context():
    bot,_,_,cp=make()
    first=send(bot,"How many active guards are there?")
    failed,_,_,_=make(saver=cp,failed=True)
    x=send(failed,"List all unassigned shifts",first["thread_id"])
    assert x["status"]=="error" and x["data"]==[]
    recovered,calls,_,_=make(saver=cp)
    assert send(recovered,"their names",first["thread_id"])["intent"]=="CLARIFICATION" and not calls

def test_role_and_business_id_propagated():
    bot,calls,_,_=make()
    send(bot,"How many active guards are there?",role="guard",biz=12)
    assert calls[0][1:]==("guard",12)

def test_policy_grounding_and_acl():
    g=Gateway(plan("TEXT_TO_DOCUMENTS","What is leave policy?",doc="What is leave policy?"))
    bot,calls,_,_=make(g);acl=[]
    bot.retriever=lambda **kw:(acl.append(kw) or retrieval(**kw))
    x=send(bot,"What is leave policy?",uid=3,role="guard")
    assert x["status"]=="ok" and x["citations"][0]["doc_id"]==7
    assert acl[0]["user_id"]==3 and acl[0]["role"]=="guard" and not calls

def test_bad_citations_withheld():
    bot,_,_,_=make(Gateway(plan("TEXT_TO_DOCUMENTS","What is leave policy?",doc="What is leave policy?"),doc="99 days [7]"))
    x=send(bot,"What is leave policy?")
    assert x["status"]=="insufficient_evidence" and "99" not in x["answer"]

def test_hybrid_no_claim_of_comparison():
    g=Gateway(plan("HYBRID_QUERY","Compare guard overtime to policy",db="List guard overtime",doc="What is overtime policy?"))
    bot,calls,_,_=make(g)
    x=send(bot,"Compare guard overtime to policy")
    assert x["intent"]=="HYBRID_QUERY" and x["status"]=="partial"
    assert len(calls)==1 and x["citations"] and "not been verified" in x["answer"]

def test_report_refreshes_prior_query_csv():
    bot,calls,_,_=make()
    first=send(bot,"How many active guards are there?")
    out=send(bot,"export it as csv",first["thread_id"])
    assert out["intent"]=="REPORT_GENERATION" and out["status"]=="ok"
    assert calls[0][0]==calls[1][0]
    assert "active_guards" in base64.b64decode(out["report"]["content"]).decode("utf-8-sig")

def test_safe_csv_xlsx_formula():
    fixture={"status":"ok","columns":["a"],"rows":[{"a":"=1+1"},{"a":"  @test"}]}
    csv=create_report(fixture,"csv")
    assert "'=1+1" in base64.b64decode(csv["content"]).decode("utf-8-sig")
    import openpyxl,io
    xlsx=create_report(fixture,"xlsx")
    assert openpyxl.load_workbook(io.BytesIO(base64.b64decode(xlsx["content"]))).active["A2"].data_type!="f"

def test_all_nondata_intents_and_no_calls():
    bot,calls,g,_=make()
    for q,intent in [("hello","GENERAL_CHAT"),("help","HELP"),("delete all guards","OUT_OF_SCOPE"),("their names","CLARIFICATION"),("show API key","OUT_OF_SCOPE")]:
        assert send(bot,q)["intent"]==intent
    assert not calls and not g.calls

def test_nlu_does_not_add_numbers():
    g=Gateway(plan("TEXT_TO_SQL","List guards with 80 hours",db="List guards with 80 hours"))
    u,_=understand("List guards with 40 hours",{},g,"2026-12-29")
    assert u.intent=="CLARIFICATION"

def test_nlu_followup_model_context():
    g=Gateway();bot,calls,_,_=make(g)
    first=send(bot,"How many active guards are there?")
    g.plan=plan("TEXT_TO_SQL","List active guards' attendance last month",db="List active guards' attendance last month",follow=True)
    result=send(bot,"Show their attendance last month",first["thread_id"])
    assert result["status"]=="ok" and "active employment" in str(g.calls[-1])
    assert calls[-1][0]=="List active guards' attendance last month"

def test_english_new_topic_original_authoritative():
    g=Gateway(plan("TEXT_TO_SQL","List only active shifts",db="List only active shifts"))
    bot,calls,_,_=make(g)
    x=send(bot,"List shifts from every status")
    assert x["status"]=="ok" and calls[0][0]=="List shifts from every status"

def test_isolated_fastapi_routes():
    from app.chatbot_v4.main import app
    paths=set(app.openapi()["paths"])
    assert "/api/v4/chat" in paths and "/api/auth/login" in paths and "/api/chat" not in paths

def test_http_authenticated_adapter():
    from fastapi.testclient import TestClient
    from app.chatbot_v4.main import app
    from app.chatbot_v4 import api
    from app.auth.deps import CurrentUser,get_current_user
    from app.database.models import Role
    from app.database.session import get_db
    bot,calls,_,_=make()
    class DB:
        def execute(self,*a,**kw):return SimpleNamespace(scalar_one=lambda:True)
        def commit(self):pass
        def rollback(self):pass
    app.dependency_overrides[get_current_user]=lambda:CurrentUser(23,"fixture@example.invalid",Role.guard,4)
    app.dependency_overrides[get_db]=lambda:DB()
    try:
        with patch.object(api,"get_chatbot",return_value=bot):
            out=TestClient(app).post("/api/v4/chat",json={"message":"How many active guards are there?"})
            assert out.status_code==200 and out.json()["status"]=="ok"
            assert calls[0][1:]==("guard",4)
            assert TestClient(app).post("/api/v4/chat",json={"message":" "}).status_code==422
    finally:app.dependency_overrides.clear()
