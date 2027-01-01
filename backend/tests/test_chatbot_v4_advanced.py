"""Phase 4–6: independent gates and orchestration, with scripted adapters only."""
import json
from datetime import date
from types import SimpleNamespace
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from app.chatbot_v4.graph import Chatbot
from app.chatbot_v4.adapters import database_advanced
from app.chatbot_v4.advanced_rag import (GroundedAnswer,checked_claims,documents_advanced,derive_policy)
from app.chatbot_v4.orchestration import compare_groups,plan_execution
from app.chatbot_v4.verification import review_intent,safe_repair
from app.text_to_sql.engine import QueryOutcome
from test_chatbot_v4 import plan,send

class Scripted:
    def __init__(self,steps):
        self.steps=list(steps);self.calls=[]
    def chat(self,*,task,messages,**kw):
        self.calls.append((task,messages))
        assert "PRIVATE_ROW_SENTINEL" not in str(messages)
        expected,value=self.steps.pop(0)
        assert task==expected
        return {"choices":[{"message":{"content":json.dumps(value)}}]}

def audit(mode="direct",**extra):
    return dict(verdict="accept",correction=None,mode=mode,**extra)
def approved():
    return dict(verdict="accept",reason="none",correction=None)
def outcome(sql="SELECT COUNT(*) AS assets FROM assets",status="ok",cols=None,rows=None):
    return QueryOutcome(status=status,question="test",sql=sql,columns=cols or ["assets"],
        rows=rows if rows is not None else [{"assets":3}],verification={"verified":status=="ok","assurance":"structural_only"})

class Engine:
    def __init__(self,values,calls):self.values=values;self.calls=calls
    def ask(self,q,*,role,business_user_id=None):
        self.calls.append((q,role.value,business_user_id));return self.values.pop(0)

def state(q="Count assets",intent="TEXT_TO_SQL",doc="",db=None):
    return {"question":q,"role":"admin","user_id":12,"business_user_id":None,"memory":{},
            "understanding":plan(intent,q,db=q if db is None else db,doc=doc)}

def bot(steps,values,retriever=lambda **kw:[]):
    calls=[];g=Scripted(steps);engine=Engine(values,calls)
    return Chatbot(InMemorySaver(),gateway=g,engine_factory=lambda:engine,retriever=retriever,
        settings_factory=lambda:SimpleNamespace(rag_min_dense_score=.3,rag_top_k=8),clock=lambda:date(2027,1,1),advanced=True),g,calls

def test_advanced_graph_verifies_and_preserves_data_privacy():
    q="List assets"
    b,g,calls=bot([("routing",plan("TEXT_TO_SQL",q,db=q)),("verification",approved())],
        [outcome("SELECT name FROM assets",cols=["name"],rows=[{"name":"PRIVATE_ROW_SENTINEL"}])])
    r=send(b,q)
    assert r["status"]=="ok" and r["verification"]["database"]["semantic_review"]=="model_reviewed"
    assert r["data"][0]["name"]=="PRIVATE_ROW_SENTINEL" and len(calls)==1
    assert r["verification"]["execution_plan"]["steps"]==["db"]

def test_semantic_sql_retry_only_through_original_engine():
    q="Count assets";s=state(q)
    first=outcome("SELECT COUNT(*) FROM assets")
    corrected=outcome("SELECT COUNT(DISTINCT asset_id) AS assets FROM assets")
    g=Scripted([("verification",dict(verdict="revise",reason="grain",correction="Count distinct assets")),("verification",approved())])
    calls=[];e=Engine([first,corrected],calls)
    r=database_advanced(s,g,lambda:e)
    assert r["status"]=="ok" and r["verification"]["semantic_retry"]==1 and len(calls)==2
    assert calls[1][0]=="Count distinct assets"

@pytest.mark.parametrize("correction",["SELECT name FROM assets","Count assets with ID 99","Show passwords",None])
def test_unsafe_or_unavailable_repair_withholds_rows(correction):
    g=Scripted([("verification",dict(verdict="revise",reason="filter",correction=correction))])
    calls=[];e=Engine([outcome()],calls)
    r=database_advanced(state(),g,lambda:e)
    assert r["status"]=="unverified" and not r["rows"] and len(calls)==1

def test_denial_never_audited_or_retried():
    g=Scripted([]);calls=[];e=Engine([outcome(status="denied")],calls)
    r=database_advanced(state(),g,lambda:e)
    assert r["status"]=="denied" and not g.calls and len(calls)==1

def test_intent_correction_validated_by_original_contract():
    s=state("Count assets",intent="CLARIFICATION")
    g=Scripted([("verification",dict(verdict="revise",mode="direct",correction=plan("TEXT_TO_SQL","Count assets with ID 99",db="Count assets with ID 99")))])
    u,a=review_intent(s,g,"2027-01-01")
    assert u["intent"]=="CLARIFICATION"

def test_followup_review_can_recover_prior_population():
    q="Only today";previous={"turn":1,"intent":"TEXT_TO_SQL","db_question":"List unavailable equipment",
      "semantic":{"population":"equipment","constraints":[{"key":"availability","meaning":"unavailable","evidence":"unavailable"}]}}
    s=state(q,intent="CLARIFICATION");s["memory"]={"active":previous,"topics":[previous]}
    correction=plan("TEXT_TO_SQL","List equipment today",db="List equipment today",follow=True)
    correction.update(context_turn=1,semantic=dict(population="",constraints=[dict(key="period",meaning="today",evidence="today")]))
    g=Scripted([("verification",dict(verdict="revise",correction=correction,mode="direct"))])
    u,a=review_intent(s,g,"2027-01-01")
    assert u["intent"]=="TEXT_TO_SQL" and "unavailable" in u["db_question"]

TEXT="The minimum equipment requirement is 5 units per facility."
CHUNK={"doc_id":1,"chunk_id":9,"title":"Equipment policy","page":1,"text":TEXT,"dense_score":.9}
def claim(text="The minimum equipment requirement is 5 units per facility.",quote=TEXT):
    return {"status":"supported","claims":[{"text":text,"evidence":[{"index":1,"quote":quote}]}]}
@pytest.mark.parametrize("value",[
    claim("The minimum is 10 units."),claim("Minimum is 5 units.","nonexistent quote"),
    {"status":"conflicting","claims":[]},claim("Claim [2] is true.")])
def test_claim_grounding_rejects_unsupported(value):
    assert checked_claims(GroundedAnswer.model_validate(value),[CHUNK]) is None

def test_document_claim_independent_review_and_acl():
    s=state("What does equipment policy require?",intent="TEXT_TO_DOCUMENTS",db="",doc="What does equipment policy require?")
    g=Scripted([("rag",claim()),("verification",{"verdict":"supported"})]);calls=[]
    r=documents_advanced(s,g,lambda **kw:(calls.append(kw) or [CHUNK]),lambda:SimpleNamespace(rag_min_dense_score=.3,rag_top_k=8))
    assert r["status"]=="ok" and r["citations"][0]["doc_id"]==1 and calls[0]["user_id"]==12

def test_entailment_conflict_withheld():
    s=state("Policy?",intent="TEXT_TO_DOCUMENTS",db="",doc="Policy?")
    g=Scripted([("rag",claim()),("verification",{"verdict":"conflicting"})])
    r=documents_advanced(s,g,lambda **kw:[CHUNK],lambda:SimpleNamespace(rag_min_dense_score=.3,rag_top_k=8))
    assert r["status"]=="insufficient_evidence" and not r["citations"]

def test_hybrid_policy_dependency_stops_before_db_on_missing_document():
    q="Which facilities violate the equipment requirement?"
    u=plan("HYBRID_QUERY",q,db="List facility equipment violations",doc="Find equipment requirement")
    b,g,calls=bot([("routing",u),("verification",audit("policy_first"))],[])
    r=send(b,q)
    assert r["status"]=="error" and not calls and not r["data"]
    assert r["verification"]["execution_plan"]["steps"]==["doc","policy","db","combine"]

def test_policy_first_uses_exact_quote_and_review_before_db():
    q="Which facilities violate the equipment minimum?"
    u=plan("HYBRID_QUERY",q,db="List facilities below the equipment minimum",doc="Find equipment minimum")
    rule={"status":"supported","rule":{"metric":"equipment","operator":"minimum","threshold":"5","unit":"units","scope":"per facility",
          "evidence":{"index":1,"quote":TEXT},"db_question":"List facilities with fewer than 5 equipment units"}}
    b,g,calls=bot([("routing",u),("verification",audit("policy_first")),("rag",claim()),
        ("verification",{"verdict":"supported"}),("planning",rule),("verification",{"verdict":"supported"}),("verification",approved())],
        [outcome("SELECT name FROM facilities",cols=["name"],rows=[{"name":"A"}])],lambda **kw:[CHUNK])
    r=send(b,q)
    assert r["status"]=="ok" and "fewer than 5" in calls[0][0]
    assert r["verification"]["comparison"]["kind"]=="policy_filtered_query"
    assert "5" not in r["resolved_question"]

def test_policy_rule_rejects_unquoted_or_conditional_threshold():
    s=state("Find policy violations",intent="HYBRID_QUERY",doc="Find policy")
    s["doc"]={"status":"ok","assurance":"claim_quotes_and_model_entailment_review","evidence":[{"index":1,"text":TEXT+" Except temporary sites."}]}
    assert derive_policy(s,Scripted([])) is None

def test_group_compare_local_values_no_result_rows_sent_to_model():
    s=state("Compare equipment per facility",intent="HYBRID_QUERY",doc="Find equipment minimum")
    s["db"]={"status":"ok","verification":{"semantic_review":"model_reviewed"},"columns":["facility","equipment"],
        "rows":[{"facility":"PRIVATE_ROW_SENTINEL","equipment":4},{"facility":"B","equipment":7}]}
    s["doc"]={"status":"ok","assurance":"claim_quotes_and_model_entailment_review","evidence":[{"index":1,"text":TEXT}]}
    g=Scripted([("planning",{"status":"supported","metric_column":"equipment","group_columns":["facility"],"threshold":"5","direction":"minimum",
       "evidence":{"index":1,"quote":TEXT}}),("verification",{"verdict":"supported"})])
    r=compare_groups(s,g)
    assert r["met_count"]==1 and r["total"]==2 and r["groups"][0]["met"] is False

def test_dynamic_plan_bounded_and_report_requires_explicit_export():
    u=plan("HYBRID_QUERY","Compare",db="Count assets",doc="Find requirements",fmt="pdf")
    assert plan_execution(u,audit("independent"))["steps"]==["db","doc","combine"]
    assert plan_execution(u,audit("policy_first",export_requested=True))["steps"]==["doc","policy","db","combine","report"]

def test_intent_review_empty_optional_provider_fields():
    from app.chatbot_v4.verification import IntentReview
    r=IntentReview.model_validate({"verdict":"accept","correction":{},"mode":None,"export_requested":None})
    assert r.correction is None and r.mode=="direct" and not r.export_requested


def test_independent_query_never_rewritten_by_optional_reviewer():
    s=state("Count all assets")
    g=Scripted([])
    u,a=review_intent(s,g,"2027-01-01")
    assert u==s["understanding"] and not g.calls

def test_provider_singleton_wrapper_is_validated():
    from app.chatbot_v4.verification import structured, SQLReview
    g=Scripted([("verification",[approved()])])
    assert structured(g,"review",{},SQLReview).verdict=="accept"
    g=Scripted([("verification",[approved(),approved()])])
    with pytest.raises(ValueError):structured(g,"review",{},SQLReview)


def test_claim_provider_alias_does_not_bypass_grounding():
    value=claim()
    value["claims"][0]["claim"]=value["claims"][0].pop("text")
    assert checked_claims(GroundedAnswer.model_validate(value),[CHUNK]) is not None
    value["claims"][0]["text"]="Conflicting text"
    with pytest.raises(ValueError):GroundedAnswer.model_validate(value)
