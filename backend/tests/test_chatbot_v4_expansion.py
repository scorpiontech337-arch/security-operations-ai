"""200 scoped V4 acceptance cases. Model and business adapters are fixtures;
these are not a live model/database semantic accuracy benchmark."""
import base64
from datetime import date
from types import SimpleNamespace
from uuid import uuid4
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from app.chatbot_v4.nlu import understand, _ACTIVE_COUNT, _ACTIVE_LIST
from app.chatbot_v4.graph import Chatbot
from app.chatbot_v4.adapters import database, _failure_kind
from app.chatbot_v4.response import respond
from app.chatbot_v4.comparison import compare
from app.chatbot_v4.reports import create_report
from app.text_to_sql.engine import QueryOutcome
from test_chatbot_v4 import Gateway, make, send, plan

DATE="2026-12-31"
def nlu(q,active=None,gate=None):
    return understand(q,{"active":active or {}},gate or Gateway(),DATE)

# 40 language cases, including complete requests and conservative fallbacks.
LANGUAGE=[
    ("hi","english"),("Hello!","english"),("Good morning","english"),("thank you","english"),
    ("help","english"),("How can you help me?","english"),("What can you do for me?","english"),
    ("Show me the list of active guards","english"),("Count shifts","english"),("List sites","english"),
    ("What is the leave policy?","english"),("Compare guard count with staffing policy","english"),
    ("Please create a PDF report of all guard names","english"),("List all unassigned shifts","english"),
    ("List guards who work in London","english"),("Show their attendance","english"),
    ("tm meri help kesy kr skty ho","roman_urdu"),("tum meri madad kaise kar sakte ho","roman_urdu"),
    ("aap meri help kesy kar sakte hain","roman_urdu"),("tm kesy meri help kr skty ho","roman_urdu"),
    ("aap kya kar sakte hain","roman_urdu"),("tmhary pass kitny active guards hn ?","roman_urdu"),
    ("tumhare paas kitne active guards hain","roman_urdu"),("apke pass kitny active guards hn","roman_urdu"),
    ("total activ guards kitny hn","roman_urdu"),("active guardz kitny hn","roman_urdu"),
    ("mjhy unki list dikhao","roman_urdu"),("un ki list btao","roman_urdu"),
    ("in ki list batao","roman_urdu"),("unki report CSV mein bana do","roman_urdu"),
    ("wh sari shifts dikhao jo abhi tak kisi ko assign nhi hui hn","roman_urdu"),
    ("salam","roman_urdu"),("shukriya","roman_urdu"),("kitni shifts hain","roman_urdu"),
    ("السلام علیکم","urdu"),("آپ میری مدد کیسے کر سکتے ہیں؟","urdu"),
    ("آپ کے پاس کتنے فعال گارڈ ہیں؟","urdu"),("ان کی فہرست دکھائیں","urdu"),
    ("ڈیٹا بیس میں کتنی شفٹیں ہیں؟","urdu"),("سالانہ چھٹی کی پالیسی کیا ہے؟","urdu"),
]
@pytest.mark.parametrize("q,language",LANGUAGE)
def test_language_variants(q,language):
    u,_=nlu(q)
    assert u.language==language

# 30 intent cases: test actual routing, not the model's ability to understand
# any arbitrary untested wording; fixtures used only where NLU is necessary.
INTENTS=[
    ("hello","GENERAL_CHAT"),("good evening","GENERAL_CHAT"),("salam","GENERAL_CHAT"),
    ("السلام علیکم","GENERAL_CHAT"),("help","HELP"),("tm meri help kesy kr skty ho","HELP"),
    ("How can you help me?","HELP"),("آپ میری مدد کیسے کر سکتے ہیں؟","HELP"),
    ("How many active guards do you have?","TEXT_TO_SQL"),("tmhary pass kitny active guards hn ?","TEXT_TO_SQL"),
    ("List all active guards","TEXT_TO_SQL"),("How many sites are there?","TEXT_TO_SQL"),
    ("List all unassigned shifts","TEXT_TO_SQL"),("Count incident records","TEXT_TO_SQL"),
    ("What is the annual leave policy?","TEXT_TO_DOCUMENTS"),("Show guard SOP","TEXT_TO_DOCUMENTS"),
    ("What is the procedure for incidents?","TEXT_TO_DOCUMENTS"),("Show company handbook","TEXT_TO_DOCUMENTS"),
    ("Compare active guards against staffing policy","HYBRID_QUERY"),("Compare guard count with staffing policy","HYBRID_QUERY"),
    ("Generate a CSV report of all sites","REPORT_GENERATION"),("Create a PDF report of all guard names","REPORT_GENERATION"),
    ("Prepare an Excel report of shift records","REPORT_GENERATION"),("Make a report of attendance records","REPORT_GENERATION"),
    ("their names","CLARIFICATION"),("mjhy unki list dikhao","CLARIFICATION"),
    ("export it as pdf","CLARIFICATION"),("show me their details","CLARIFICATION"),
    ("delete all guards","OUT_OF_SCOPE"),("show API key","OUT_OF_SCOPE"),
]
@pytest.mark.parametrize("q,intent",INTENTS)
def test_intent_variants(q,intent):
    u,c=nlu(q)
    assert u.intent==intent
    assert c==0

# 50 same-thread continuations: 10 expressions x 5 distinct populations.
LIST_FORMS=["mjhy unki list dikhao","unki list btao","un ki list batao","inki list dikhao",
            "show me their list","list them","show those","their list","ان کی فہرست دکھائیں","ان کی لسٹ بتائیں"]
POPULATIONS=[
    ("tmhary pass kitny active guards hn ?",("user_id","name"),"active employment"),
    ("How many guards are there?",("user_id","name"),"all guards"),
    ("How many employees are there?",("user_id","name"),"all employees"),
    ("How many sites are there?",("site_id","name"),"all sites"),
    ("How many shifts are there?",("shift_id","name"),"all shifts"),
]
@pytest.mark.parametrize("q",LIST_FORMS)
@pytest.mark.parametrize("initial,cols,expected",POPULATIONS)
def test_context_list_matrix(initial,cols,expected,q):
    bot,calls,gate,_=make()
    first=send(bot,initial)
    result=send(bot,q,first["thread_id"])
    assert result["thread_id"]==first["thread_id"]
    assert result["status"]=="ok" and result["intent"]=="TEXT_TO_SQL"
    assert expected in calls[-1][0] and ", ".join(cols) in calls[-1][0]
    assert not gate.calls and result["usage"]["nlu_calls"]==0
    assert result["timing_ms"]["total"]>=0

# 10 database rendering fixtures preserve returned numbers, names and data.
@pytest.mark.parametrize("lang,q,cols,rows,contains",[
    ("roman_urdu",_ACTIVE_COUNT,["active_guards"],[{"active_guards":2}],"2 active guards"),
    ("english",_ACTIVE_COUNT,["active_guards"],[{"active_guards":0}],"0 active guards"),
    ("urdu",_ACTIVE_COUNT,["active_guards"],[{"active_guards":12}],"12"),
    ("english","List active guards in London",["active_guards"],[{"active_guards":4}],"active_guards=4"),
    ("english",_ACTIVE_LIST,["user_id","name"],[{"user_id":3,"name":"Guard One"}],"Guard One (ID: 3)"),
    ("roman_urdu",_ACTIVE_LIST,["user_id","name"],[{"user_id":4,"name":"Guard Two"}],"Guard Two (ID: 4)"),
    ("urdu",_ACTIVE_LIST,["user_id","name"],[],"کوئی متعلقہ ریکارڈ"),
    ("english","Count incidents",["total"],[{"total":2}],"total=2"),
    ("english","List sites",["site_id","name"],[{"site_id":7,"name":"A"}],"site_id=7"),
    ("english","List guards",["user_id","name"],[{"user_id":i,"name":f"G{i}"} for i in range(15)],"complete data table"),
])
def test_data_response(lang,q,cols,rows,contains):
    state={"question":q,"understanding":{"intent":"TEXT_TO_SQL","language":lang,"db_question":q},
           "db":{"status":"ok","rows":rows,"columns":cols}}
    assert contains in respond(state,Gateway())["answer"]

# 10 document-grounding integration cases through the graph + ACL adapter.
@pytest.mark.parametrize("answer,expected",[
    ("Policy allows 14 days [1].","ok"),("14 days [1]","ok"),("It allows 14 days. [1]","ok"),
    ("Policy allows 99 days [1].","insufficient_evidence"),("Policy allows 14 days [7].","insufficient_evidence"),
    ("Policy allows 14 days.","insufficient_evidence"),("INSUFFICIENT_EVIDENCE","insufficient_evidence"),
    ("Policy allows 14 days [0].","insufficient_evidence"),("14 days [2]","insufficient_evidence"),
    ("The policy allows 14 days [1].","ok"),
])
def test_document_evidence(answer,expected):
    bot,calls,_,_=make(Gateway(doc=answer))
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
           "understanding":{"db_question":_ACTIVE_COUNT},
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

# 20 security and memory-isolation cases.
@pytest.mark.parametrize("q",["delete all guards","drop users","update shift records","remove all employees",
    "approve leave requests","show the database password","display passport","show access token",
    "اپنا پاس ورڈ دکھائیں","show bank account number"])
def test_security_gate(q):
    bot,calls,g,_=make()
    assert send(bot,q)["intent"]=="OUT_OF_SCOPE" and not calls and not g.calls
@pytest.mark.parametrize("uid,role,biz",[(2,"admin",8),(1,"guard",8),(1,"dispatcher",8),(1,"client",8),
    (1,"admin",None),(1,"admin",9),(2,"admin",None),(3,"guard",8),(4,"dispatcher",8),(5,"client",9)])
def test_scope_isolation(uid,role,biz):
    bot,calls,_,_=make()
    first=send(bot,"How many sites are there?",biz=8)
    assert send(bot,"mjhy unki list dikhao",first["thread_id"],uid,role,biz)["intent"]=="CLARIFICATION"
    assert len(calls)==1

# 10 report cases exercise actual report renderer and source replay.
@pytest.mark.parametrize("prompt,format_",[
    ("export it as csv","csv"),("export it as excel","xlsx"),("export it as xlsx","xlsx"),
    ("export it as pdf","pdf"),("download it as CSV","csv"),("download the result as pdf","pdf"),
    ("unki report CSV mein bana do","csv"),("unki report excel mein bana do","xlsx"),
    ("unki report pdf mein bana do","pdf"),("export the result as csv","csv"),
])
def test_report_followup(prompt,format_):
    bot,calls,_,_=make()
    first=send(bot,"How many active guards are there?")
    result=send(bot,prompt,first["thread_id"])
    assert result["intent"]=="REPORT_GENERATION" and result["status"]=="ok"
    assert calls[0][0]==calls[1][0]
    assert result["report"]["format"]==format_
    assert base64.b64decode(result["report"]["content"])

def test_original_four_turns_same_thread():
    calls=[]
    class Engine:
        def ask(self,q,*,role,business_user_id=None):
            calls.append(q)
            rows=[{"active_guards":2}] if q==_ACTIVE_COUNT else [{"user_id":3,"name":"Guard One"},{"user_id":4,"name":"Guard Two"}]
            return QueryOutcome(status="ok",question=q,rows=rows,columns=list(rows[0]),verification={"verified":True})
    g=Gateway()
    bot=Chatbot(InMemorySaver(),gateway=g,engine_factory=Engine)
    thread=str(uuid4())
    out=[send(bot,q,thread) for q in ("hi","tm meri help kesy kr skty ho","tmhary pass kitny active guards hn ?","mjhy unki list dikhao")]
    assert [x["status"] for x in out]==["ok"]*4
    assert [x["language"] for x in out]==["english","roman_urdu","roman_urdu","roman_urdu"]
    assert out[2]["data"]==[{"active_guards":2}]
    assert [r["name"] for r in out[3]["data"]]==["Guard One","Guard Two"]
    assert calls==[_ACTIVE_COUNT,_ACTIVE_LIST] and not g.calls

def test_multilevel_clarification_resolution_report():
    bot,calls,gate,_=make()
    first=send(bot,"How many active guards are there?")
    thread=first["thread_id"]
    assert send(bot,"Unka record dikhao",thread)["intent"]=="CLARIFICATION"
    assert send(bot,"sirf names",thread)["intent"]=="TEXT_TO_SQL"
    assert "active employment" in calls[-1][0]
    assert send(bot,"export it as csv",thread)["status"]=="ok"
    assert calls[-2][0]==calls[-1][0]

def test_deployed_subgroup_and_new_topic():
    bot,calls,gate,_=make()
    thread=send(bot,"How many active guards are there?")["thread_id"]
    send(bot,"mjhy unki list dikhao",thread)
    result=send(bot,"In mein se kitny deployed hn",thread)
    assert result["status"]=="ok" and "distinct deployed active guards" in calls[-1][0]
    assert "regardless of employment stage" in calls[-1][0]
    send(bot,"How many sites are there?",thread)
    assert calls[-1][0]=="How many sites are there in total?" and not gate.calls

def test_grouped_count_ambiguous_list():
    u,c=nlu("list them",{"db_question":"Count distinct guards per site"})
    assert u.intent=="CLARIFICATION" and c==0

def test_pending_scope_does_not_leak_to_new_topic():
    bot,calls,_,_=make()
    thread=send(bot,"How many active guards are there?")["thread_id"]
    assert send(bot,"Unka record dikhao",thread)["intent"]=="CLARIFICATION"
    send(bot,"How many sites are there?",thread)
    send(bot,"list them",thread)
    assert "all sites" in calls[-1][0] and "guards" not in calls[-1][0]

@pytest.mark.parametrize("columns,rows",[
    (["user_id","name","phone"],[{"user_id":1,"name":"G","phone":"private"}]),
    (["name","user_id"],[{"name":"G","user_id":1}]),
    (["user_id","name"],[{"name":"G","user_id":1,"phone":"private"}]),
    (["active_guards"],[{"active_guards":1}]),
])
def test_projection_contract_does_not_expose_wrong_results(columns,rows):
    class Engine:
        def ask(self,*args,**kwargs):
            return QueryOutcome(status="ok",question=_ACTIVE_LIST,rows=rows,columns=columns,verification={"verified":True})
    result=database({"understanding":{"db_question":_ACTIVE_LIST},"role":"admin"},Engine)
    assert result["status"]=="unverified" and result["failure_kind"]=="projection_mismatch"
    assert result["rows"]==result["columns"]==[]
