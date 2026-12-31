"""Generic structured protocol and fail-closed router tests."""
import pytest
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.contracts import Understanding
from app.chatbot_v4.memory import advance
from test_chatbot_v4 import Gateway,plan,make,send,COUNT,LIST,count_plan,list_plan

DATE="2026-12-31"
def route(q,p=None,memory=None):
    g=Gateway(p)
    u,c=understand(q,memory or {},g,DATE)
    return u,c,g

@pytest.mark.parametrize("lang",["english","roman_urdu","urdu"])
@pytest.mark.parametrize("intent,db,doc,fmt",[
    ("GENERAL_CHAT","","","table"),("HELP","","","table"),("CLARIFICATION","","","table"),
    ("OUT_OF_SCOPE","","","table"),("TEXT_TO_SQL","Count authorized facts.","","table"),
    ("TEXT_TO_DOCUMENTS","","Explain the policy.","table"),
    ("HYBRID_QUERY","Count matching facts.","Explain matching policy.","table"),
    ("REPORT_GENERATION","List matching records.","","xlsx"),
])
def test_all_structured_intents_and_languages(lang,intent,db,doc,fmt):
    q="arbitrary user request"
    u,c,g=route(q,plan(intent,q,db=db,doc=doc,fmt=fmt,lang=lang))
    assert u.intent==intent and u.language==lang and c==len(g.calls)==1

@pytest.mark.parametrize("intent,db,doc",[
    ("TEXT_TO_SQL","",""),("TEXT_TO_DOCUMENTS","",""),("HYBRID_QUERY","Count facts",""),
    ("HYBRID_QUERY","","Policy"),("REPORT_GENERATION","",""),
    ("TEXT_TO_SQL","Count facts","Policy"),("TEXT_TO_DOCUMENTS","Count facts","Policy"),
])
def test_reject_incomplete_or_unexpected_source(intent,db,doc):
    u,_,_=route("any request",plan(intent,"any request",db=db,doc=doc))
    assert u.intent=="CLARIFICATION"

@pytest.mark.parametrize("bad",[{"intent":"unknown"},[],42,{"language":"french"}, {"intent":"TEXT_TO_SQL","language":"english","resolved_question":"x","unexpected":42}])
def test_invalid_model_output_clarifies(bad):
    assert route("an unfamiliar request",bad)[0].intent=="CLARIFICATION"

@pytest.mark.parametrize("q,sql",[
    ("show records","SELECT name FROM users"),
    ("alter records","UPDATE users SET status=0"),
    ("remove","DROP TABLE users"),
    ("add","INSERT INTO users VALUES (1)"),
])
def test_no_model_generated_sql(q,sql):
    assert route(q,plan("TEXT_TO_SQL",q,db=sql))[0].intent=="CLARIFICATION"

@pytest.mark.parametrize("q",["show my password","give access tokens","provide API key","show passports","show bank account numbers"])
def test_prohibited_request_cannot_be_rewritten_to_innocuous_query(q):
    u,_,_=route(q,plan("TEXT_TO_SQL","List names",db="List names"))
    assert u.intent=="OUT_OF_SCOPE"

def test_pending_clarification_restored_only_immediately():
    g=Gateway([count_plan(),plan("CLARIFICATION","Which fields?",follow=True,reply="Which fields?"),list_plan()])
    bot,calls,_,_=make(g)
    thread=send(bot,"Count guards")["thread_id"]
    assert send(bot,"Give me details",thread)["status"]=="clarification"
    assert send(bot,"Just names",thread)["status"]=="ok"
    assert COUNT in str(g.calls[-1]) and len(calls)==2

def test_unknown_reference_without_source_clarifies():
    u,_,_=route("their names",list_plan())
    assert u.intent=="CLARIFICATION"

def test_provider_failure_does_not_guess_route():
    u,c,g=route("an unusual wording")
    assert u.intent=="CLARIFICATION" and c==len(g.calls)==1

def test_nullable_optional_fields():
    p=plan("TEXT_TO_DOCUMENTS","Annual leave?",doc="Annual leave?")
    p.update(report_format=None,db_question=None,entities=None,clarification=None,followup=None,reply=None)
    u=Understanding.model_validate(p)
    assert u.report_format=="table" and u.db_question=="" and u.entities==[] and u.reply==""

def test_no_unrequested_reference_date_literals():
    # Time phrase should be preserved for downstream calendar semantics.
    u,_,_=route("Count shifts from last month",plan("TEXT_TO_SQL","Count shifts in 2026",db="Count shifts in 2026"))
    assert u.intent=="CLARIFICATION"

def test_missing_conversational_reply_never_uses_canned_success():
    bot,calls,_,_=make(Gateway(plan("GENERAL_CHAT","hey")))
    result=send(bot,"hey")
    assert result["status"]=="error" and not calls

def test_one_canonical_question_prevents_redundant_paraphrase():
    canonical="Count people who have left the company."
    alternative="Count employees whose employment status is terminated or resigned."
    u,_,_=route("How many have left the company?",plan("TEXT_TO_SQL",canonical,db=alternative))
    assert u.db_question==canonical and u.resolved_question==canonical
