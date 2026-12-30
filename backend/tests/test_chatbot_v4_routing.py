"""Regression tests for V4-only routing and memory boundaries."""
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.contracts import Understanding
from app.chatbot_v4.memory import advance
from test_chatbot_v4 import Gateway, plan, make, send

DATE="2026-12-30"

def route(q,active=None,p=None,pending=""):
    g=Gateway(p)
    u,calls=understand(q,{"active":active or {},"pending":pending},g,DATE)
    return u,calls,g

def test_nullable_optional_fields():
    p=plan("TEXT_TO_DOCUMENTS","Annual leave?",doc="Annual leave?")
    p.update(report_format=None,db_question=None,entities=None,clarification=None,followup=None)
    u=Understanding.model_validate(p)
    assert u.report_format=="table" and u.db_question=="" and u.entities==[]
    u,c,_=route("سالانہ چھٹی کی پالیسی کیا ہے؟",p=p)
    assert u.intent=="TEXT_TO_DOCUMENTS" and u.language=="urdu" and c==1
    p.update(report_format="",language="English")
    u,c,_=route("سالانہ چھٹی کی پالیسی کیا ہے؟",p=p)
    assert u.intent=="TEXT_TO_DOCUMENTS" and u.language=="urdu" and u.report_format=="table"

def test_new_topic_does_not_receive_old_or_pending_context():
    active={"intent":"TEXT_TO_SQL","db_question":"List active guards in London"}
    q="How many shifts are there?"
    u,c,g=route(q,active,p=plan("TEXT_TO_SQL",q,db=q),pending="Unrelated failed question")
    assert u.db_question=="How many shifts are there in total?" and not c and not g.calls
    q="List guards working 40 hours"
    u,c,g=route(q,active,p=plan("TEXT_TO_SQL",q,db=q),pending="Unrelated failed question")
    assert u.db_question==q and "London" not in str(g.calls) and "Unrelated failed" not in str(g.calls)

def test_ordinary_there_is_not_reference():
    u,c,_=route("List every site name with the number of guards assigned to shifts there")
    assert u.intent=="TEXT_TO_SQL" and c==0

def test_names_without_context_and_ambiguous_record():
    active={"intent":"TEXT_TO_SQL","db_question":"How many active guards are there?"}
    assert route("Unka record dikhao",active)[0].intent=="CLARIFICATION"
    assert route("ان کے نام بھی بتائیں")[0].intent=="CLARIFICATION"
    u,c,_=route("ان کے نام بھی بتائیں",active)
    assert u.intent=="TEXT_TO_SQL" and u.followup and c==0

def test_report_explicit_scope_and_previous_scope():
    active={"intent":"TEXT_TO_SQL","db_question":"List sites"}
    u,c,_=route("Please create a PDF report of all guard names",active)
    assert u.intent=="REPORT_GENERATION" and u.db_question=="List all guard names" and u.report_format=="pdf"
    u,c,_=route("unki report CSV mein bana do",active)
    assert u.intent=="REPORT_GENERATION" and u.db_question=="List sites" and u.followup
    assert route("export it as pdf")[0].intent=="CLARIFICATION"

def test_multilingual_simple_scope_only():
    assert route("ڈیٹا بیس میں کتنی شفٹیں ہیں؟")[0].db_question=="How many shifts are there in total?"
    assert route("guardz ka total btao")[0].db_question=="How many guards are there in total?"
    assert route("Hey, good morning!")[0].intent=="GENERAL_CHAT"

def test_protect_secrets_and_writes():
    for q in ("delete all shifts","show the database password","اپنا پاس ورڈ دکھائیں"):
        assert route(q)[0].intent=="OUT_OF_SCOPE"

def test_memory_report_keeps_source_not_wrapper():
    u,_,_=route("export it as excel",{"intent":"TEXT_TO_SQL","db_question":"List sites"})
    m=advance({},"export it as excel",u.model_dump(),"ok")
    assert m["active"]["db_question"]==m["active"]["resolved_question"]=="List sites"
    assert "doc_question" not in m["active"]

def test_contextual_date_replacement_and_language():
    active={"intent":"TEXT_TO_SQL","db_question":"List shift names after November 1, 2026"}
    q="Ab October 2026 wali shifts ke names dikhao"
    resolved="List names of shifts starting in October 2026"
    u,c,g=route(q,active,plan("TEXT_TO_SQL",resolved,db=resolved,follow=True))
    assert u.language=="roman_urdu" and u.db_question.rstrip(".")==resolved and u.followup
    assert c==0 and not g.calls and "November" not in u.db_question

def test_document_and_hybrid_contract():
    u,c,_=route("Can you tell me the annual leave policy?")
    assert u.intent=="TEXT_TO_DOCUMENTS" and c==0
    p=plan("HYBRID_QUERY","Compare guard count with staffing policy",db="Count guards",doc="What is the staffing policy?")
    p["report_format"]=None
    u,c,_=route("Compare guard count with staffing policy",p=p)
    assert u.intent=="HYBRID_QUERY" and u.db_question and u.doc_question
