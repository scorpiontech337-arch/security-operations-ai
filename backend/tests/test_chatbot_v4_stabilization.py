"""Regression tests for the production risk-based V4 policy.
Invented fixtures exercise behavior, not benchmark-specific routing.
"""
from datetime import date
from types import SimpleNamespace
from langgraph.checkpoint.memory import InMemorySaver
from app.chatbot_v4.adapters import database_advanced
from app.chatbot_v4.graph import Chatbot
from app.chatbot_v4.memory import advance
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.verification import review_intent, requires_semantic_review
from app.chatbot_v4.advanced_rag import PolicyProposal
from test_chatbot_v4 import plan,send,Gateway
from test_chatbot_v4_advanced import Scripted,Engine,outcome,state,approved

DATE="2027-01-01"

def test_production_simple_result_not_blocked_by_optional_llm():
    s=state("Count assets");g=Scripted([]);calls=[]
    e=Engine([outcome()],calls)
    r=database_advanced(s,g,lambda:e,risk_based=True)
    assert r["status"]=="ok" and len(calls)==1 and not g.calls
    assert r["verification"]["semantic_review"]=="not_required_simple_query"
    assert r["verification"]["structural_assurance"]=="structural_only"

def test_complex_query_still_independently_reviewed():
    s=state("List facilities without assets")
    o=outcome("SELECT f.name FROM facilities f LEFT JOIN assets a ON a.facility_id=f.id WHERE a.id IS NULL",cols=["name"],rows=[])
    g=Scripted([("verification",approved())]);calls=[]
    r=database_advanced(s,g,lambda:Engine([o],calls),risk_based=True)
    assert r["status"]=="ok" and r["verification"]["semantic_review"]=="model_reviewed"

def test_unsound_complex_query_not_released():
    s=state("List facilities and equipment counts")
    o=outcome("SELECT f.name,COUNT(*) FROM facilities f JOIN assets a ON a.facility_id=f.id GROUP BY f.name")
    g=Scripted([("verification",{"verdict":"uncertain","reason":"join","correction":None})])
    r=database_advanced(s,g,lambda:Engine([o],[]),risk_based=True)
    assert r["status"]=="unverified" and not r["rows"]

def test_denial_not_bypassed_by_risk_policy():
    r=database_advanced(state(),Scripted([]),lambda:Engine([outcome(status="denied")],[]),risk_based=True)
    assert r["status"]=="denied" and not r["rows"]

def test_hybrid_query_never_skips_review_even_simple_sql():
    assert requires_semantic_review(state(intent="HYBRID_QUERY"),outcome())

def test_standalone_report_preserves_validated_route_and_does_not_rewrite():
    u=plan("REPORT_GENERATION","Export asset names",db="List asset names",fmt="pdf")
    s=state("Export asset names to PDF",intent="REPORT_GENERATION");s["understanding"]=u
    g=Scripted([])
    actual,a=review_intent(s,g,DATE,stabilized=True)
    assert actual==u and not g.calls

def test_hybrid_nlu_plan_preserved_without_reviewer():
    s=state("Compare facility equipment to rule",intent="HYBRID_QUERY",doc="Find equipment rule")
    s["understanding"]["execution_mode"]="independent"
    u,a=review_intent(s,Scripted([]),DATE,stabilized=True)
    assert a["mode"]=="independent" and u["intent"]=="HYBRID_QUERY"

def test_failed_intent_scope_is_not_verified_evidence():
    u=plan("TEXT_TO_SQL","List damaged assets",db="List damaged assets")
    u["semantic"]={"population":"assets","constraints":[{"key":"condition","meaning":"damaged","evidence":"damaged"}]}
    old=advance({}, "List damaged assets",u,"unverified",stabilized=True)
    assert not old["active"] and not old["topics"] and old["failed_topic"]["request_scope"]["db_question"]=="List damaged assets"
    q="Those damaged assets, only today"
    proposed=plan("TEXT_TO_SQL","List assets today",db="List assets today",follow=True)
    proposed.update(request_context=True,semantic={"population":"","constraints":[{"key":"period","meaning":"today","evidence":"today"}]})
    r,_=understand(q,old,Gateway(proposed),DATE,stabilized=True)
    assert r.intent=="TEXT_TO_SQL" and "damaged" in r.db_question
    proposed["request_context"]=False
    assert understand(q,old,Gateway(proposed),DATE,stabilized=True)[0].intent=="CLARIFICATION"

def test_no_failed_scope_on_denial():
    u=plan("TEXT_TO_SQL","List assets",db="List assets")
    assert not advance({}, "List assets",u,"denied",stabilized=True)["failed_topic"]

def test_production_stabilized_graph_uses_one_nlu_call_and_v3_result():
    q="Count equipment"
    g=Scripted([("routing",plan("TEXT_TO_SQL",q,db=q))])
    calls=[]
    e=Engine([outcome("SELECT COUNT(*) AS metric FROM equipment",cols=["metric"],rows=[{"metric":4}])],calls)
    bot=Chatbot(InMemorySaver(),gateway=g,engine_factory=lambda:e,advanced=True,stabilized=True,clock=lambda:date(2027,1,1))
    r=send(bot,q)
    assert r["status"]=="ok" and r["data"]==[{"metric":4}] and len(g.calls)==1

def test_numeric_policy_threshold_type_compatibility():
    p=PolicyProposal.model_validate({"status":"supported","rule":{"metric":"equipment","operator":"minimum","threshold":5,"unit":"items","scope":"per facility","evidence":{"index":1,"quote":"Minimum 5 items."},"db_question":"List facilities below 5 items"}})
    assert p.rule.threshold=="5"

def test_provider_prose_negative_reason_does_not_turn_into_acceptance():
    from app.chatbot_v4.verification import SQLReview
    import pytest
    r=SQLReview.model_validate({"verdict":"revise","reason":"The relationship is missing.","correction":"Check the relationship records"})
    assert r.verdict=="revise" and r.reason=="other"
    with pytest.raises(ValueError):
        SQLReview.model_validate({"verdict":"accept","reason":"There is a missing relationship.","correction":None})

def test_repair_uses_v3_and_reviews_again_after_model_correction():
    s=state("List facilities without equipment")
    bad=outcome("SELECT f.name FROM facilities f JOIN assets a ON a.facility_id=f.id",cols=["name"],rows=[])
    good=outcome("SELECT f.name FROM facilities f LEFT JOIN assets a ON a.facility_id=f.id WHERE a.id IS NULL",cols=["name"],rows=[])
    calls=[]
    g=Scripted([("verification",{"verdict":"revise","reason":"Missing absences in results","correction":"Find facilities without any associated equipment"}),("verification",approved())])
    e=Engine([bad,good],calls)
    r=database_advanced(s,g,lambda:e,risk_based=True)
    assert r["status"]=="ok" and len(calls)==2 and r["verification"]["semantic_review"]=="model_reviewed"

def test_repair_refuses_new_quoted_status_and_preserves_original_scope():
    from app.chatbot_v4.verification import safe_repair
    s=state("List facilities without equipment")
    assert not safe_repair(s,"List facilities with status 'closed'",strict_literals=True)
    assert safe_repair(s,"Find facilities without any associated equipment",strict_literals=True)


def test_policy_violation_predicate_normalized_only_with_explicit_quoted_bound():
    from app.chatbot_v4.advanced_rag import PolicyRule
    import pytest
    base={"metric":"equipment","operator":"less than","threshold":"5","unit":"items","scope":"per facility","evidence":{"index":1,"quote":"Each facility needs at least 5 items."},"db_question":"List facilities below 5 items"}
    assert PolicyRule.model_validate(base).operator=="minimum"
    base["evidence"]["quote"]="Each facility has 5 items."
    with pytest.raises(ValueError):PolicyRule.model_validate(base)


def test_generic_structural_repair_cannot_bypass_final_review():
    s=state("Count assets")
    bad=outcome("SELECT COUNT(*) FROM assets",status="error")
    bad.error="Could not produce a valid query after 3 attempts"
    good=outcome("SELECT COUNT(*) AS assets FROM assets")
    g=Scripted([("verification",{"verdict":"uncertain","reason":"other","correction":None}),("verification",{"verdict":"uncertain","reason":"filter","correction":None})])
    e=Engine([bad,good],[])
    r=database_advanced(s,g,lambda:e,risk_based=True)
    assert not r["rows"]
    assert len(g.calls)==2 and r["status"]=="unverified"
