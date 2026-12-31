"""V4 generic orchestration: fixture model, not production question rules."""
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
        cols=output_contract(q) or ["metric","private_value"]
        row={c:("PRIVATE_FIXTURE_ROW" if c in {"private_value","name"} else 2) for c in cols}
        return QueryOutcome(status="error" if self.failed else "ok",question=q,rows=[row],columns=cols,verification={"verified":not self.failed})

class Gateway:
    def __init__(self,plan=None,doc="Policy allows 14 days [1]."):
        self.calls=[];self.plan=plan;self.doc=doc
    def chat(self,*,task,messages,**kwargs):
        self.calls.append((task,messages))
        assert "PRIVATE_FIXTURE_ROW" not in str(messages)
        if task=="rag":content=self.doc
        elif self.plan is not None:
            if isinstance(self.plan,list):p=self.plan.pop(0)
            elif callable(self.plan):p=self.plan(json.loads(messages[-1]["content"]))
            else:p=self.plan
            content=json.dumps(p)
        else:raise RuntimeError("offline")
        return {"choices":[{"message":{"content":content}}]}

def plan(intent,q,db="",doc="",follow=False,fmt="table",lang="english",reply=""):
    return dict(intent=intent,language=lang,resolved_question=q,db_question=db,doc_question=doc,followup=follow,report_format=fmt,entities=[],reply=reply)

def retrieval(**kwargs):
    return [{"title":"Policy","section":"Leave","page":1,"doc_id":7,"text":"Policy allows 14 days.","dense_score":0.9}]

def make(g=None,saver=None,failed=False):
    calls=[];gate=g or Gateway();cp=saver or InMemorySaver()
    bot=Chatbot(cp,gateway=gate,engine_factory=lambda:Engine(calls,failed),retriever=retrieval,settings_factory=lambda:SimpleNamespace(rag_min_dense_score=.5),clock=lambda:date(2026,12,31))
    return bot,calls,gate,cp

def send(bot,q,tid=None,uid=1,role="admin",biz=None):
    return bot.chat(user_id=uid,role=role,business_user_id=biz,thread_id=tid,question=q)

COUNT="Count currently employed guards."
LIST="List identifiers and names of the same currently employed guards. Return these columns in order: user_id, name."
def count_plan():return plan("TEXT_TO_SQL",COUNT,db=COUNT)
def list_plan():return plan("TEXT_TO_SQL",LIST,db=LIST,follow=True,lang="roman_urdu")

def test_model_driven_same_thread():
    g=Gateway([plan("GENERAL_CHAT","hi",reply="Hello!"),plan("HELP","help",lang="roman_urdu",reply="Madad kar sakta hoon."),count_plan(),list_plan()])
    bot,calls,_,_=make(g)
    first=send(bot,"hi")
    thread=first["thread_id"]
    out=send(bot,"tm meri help kesy kr skty ho",thread)
    assert out["language"]=="roman_urdu" and out["answer"]=="Madad kar sakta hoon."
    send(bot,"tmhary pass kitny active guards hn?",thread)
    follow=send(bot,"mjhy unki list dikhao",thread)
    assert follow["status"]=="ok" and calls[-1][0]==LIST
    assert len(g.calls)==4 and COUNT in str(g.calls[-1])
    assert follow["columns"]==["user_id","name"]

def test_checkpoint_resume_and_memory_minimized():
    bot,_,_,cp=make(Gateway(count_plan()))
    first=send(bot,"How many guards are employed?")
    restarted,calls,g,_=make(Gateway(list_plan()),saver=cp)
    x=send(restarted,"unki list",first["thread_id"])
    assert x["status"]=="ok" and len(calls)==1 and COUNT in str(g.calls)
    key=owner_thread(1,"admin",None,UUID(first["thread_id"]))
    mem=restarted.memory.read(key)
    assert "PRIVATE_FIXTURE_ROW" not in str(mem) and "rows" not in str(mem)
    assert mem["turn_count"]==2
    for snapshot in cp.list({"configurable":{"thread_id":key}}):
        assert "PRIVATE_FIXTURE_ROW" not in str(snapshot.checkpoint)

def test_isolation_user_role_business_id():
    bot,calls,g,_=make(Gateway(count_plan()))
    first=send(bot,"How many guards?",biz=8)
    g.plan=list_plan()
    for uid,role,biz in [(2,"admin",8),(1,"guard",8),(1,"admin",9)]:
        assert send(bot,"their names",first["thread_id"],uid,role,biz)["intent"]=="CLARIFICATION"
    assert len(calls)==1

def test_failed_request_no_old_context():
    bot,_,_,cp=make(Gateway(count_plan()))
    first=send(bot,"How many active guards are there?")
    q="List unassigned shifts"
    failed,_,_,_=make(Gateway(plan("TEXT_TO_SQL",q,db=q)),saver=cp,failed=True)
    assert send(failed,q,first["thread_id"])["status"]=="error"
    recovered,calls,g,_=make(Gateway(list_plan()),saver=cp)
    assert send(recovered,"their names",first["thread_id"])["intent"]=="CLARIFICATION"
    assert not calls and COUNT not in str(g.calls)

def test_role_and_business_id_propagated():
    bot,calls,_,_=make(Gateway(count_plan()))
    send(bot,"How many guards?",role="guard",biz=12)
    assert calls[0][1:]==("guard",12)

def test_policy_grounding_and_acl():
    g=Gateway(plan("TEXT_TO_DOCUMENTS","Leave policy?",doc="Leave policy?"))
    bot,calls,_,_=make(g);acl=[]
    bot.retriever=lambda **kw:(acl.append(kw) or retrieval(**kw))
    x=send(bot,"What is leave policy?",uid=3,role="guard")
    assert x["status"]=="ok" and x["citations"][0]["doc_id"]==7
    assert acl[0]["user_id"]==3 and acl[0]["role"]=="guard" and not calls

def test_bad_citations_withheld():
    bot,_,_,_=make(Gateway(plan("TEXT_TO_DOCUMENTS","Leave policy?",doc="Leave policy?"),doc="99 days [7]"))
    x=send(bot,"What is leave policy?")
    assert x["status"]=="insufficient_evidence" and "99" not in x["answer"]

def test_hybrid_no_claim_of_unsupported_comparison():
    q="Compare guard overtime to policy"
    bot,calls,_,_=make(Gateway(plan("HYBRID_QUERY",q,db="List guard overtime",doc="What is overtime policy?")))
    x=send(bot,q)
    assert x["intent"]=="HYBRID_QUERY" and x["status"]=="partial"
    assert len(calls)==1 and x["citations"] and "not been verified" in x["answer"]

def test_report_refreshes_prior_query_csv():
    g=Gateway([count_plan(),plan("REPORT_GENERATION","Export prior population",db=COUNT,follow=True,fmt="csv")])
    bot,calls,_,_=make(g)
    first=send(bot,"How many guards?")
    out=send(bot,"export it as csv",first["thread_id"])
    assert out["intent"]=="REPORT_GENERATION" and out["status"]=="ok"
    assert calls[0][0]==calls[1][0]
    assert "metric" in base64.b64decode(out["report"]["content"]).decode("utf-8-sig")

def test_safe_csv_xlsx_formula():
    fixture={"status":"ok","columns":["a"],"rows":[{"a":"=1+1"},{"a":"  @test"}]}
    csv=create_report(fixture,"csv")
    assert "'=1+1" in base64.b64decode(csv["content"]).decode("utf-8-sig")
    import openpyxl,io
    xlsx=create_report(fixture,"xlsx")
    assert openpyxl.load_workbook(io.BytesIO(base64.b64decode(xlsx["content"]))).active["A2"].data_type!="f"

def test_nondata_and_unused_source_fields():
    g=Gateway(plan("HELP","help",db="List all employees",reply="Ask about authorized records."))
    bot,calls,_,_=make(g)
    assert send(bot,"help")["answer"]=="Ask about authorized records."
    assert not calls and len(g.calls)==1

def test_nlu_does_not_add_numbers():
    g=Gateway(plan("TEXT_TO_SQL","List guards with 80 hours",db="List guards with 80 hours"))
    u,_=understand("List guards with 40 hours",{},g,"2026-12-31")
    assert u.intent=="CLARIFICATION"

def test_independent_query_authoritative_and_numbers():
    q="Count shifts in 2025"
    g=Gateway(plan("TEXT_TO_SQL",q,db=q))
    u,c=understand(q,{"active":{"db_question":"List guards in 2024"}},g,"2026-12-31")
    assert u.db_question==q and not u.followup and c==1
    g.plan=plan("TEXT_TO_SQL","Count shifts in 2024",db="Count shifts in 2024")
    assert understand(q,{"active":{"db_question":"List guards in 2024"}},g,"2026-12-31")[0].intent=="CLARIFICATION"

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
    bot,calls,_,_=make(Gateway(count_plan()))
    class DB:
        def execute(self,*a,**kw):return SimpleNamespace(scalar_one=lambda:True)
        def commit(self):pass
        def rollback(self):pass
    app.dependency_overrides[get_current_user]=lambda:CurrentUser(23,"fixture@example.invalid",Role.guard,4)
    app.dependency_overrides[get_db]=lambda:DB()
    try:
        with patch.object(api,"get_chatbot",return_value=bot):
            out=TestClient(app).post("/api/v4/chat",json={"message":"How many guards?"})
            assert out.status_code==200 and out.json()["status"]=="ok"
            assert calls[0][1:]==("guard",4)
            assert TestClient(app).post("/api/v4/chat",json={"message":" "}).status_code==422
    finally:app.dependency_overrides.clear()
