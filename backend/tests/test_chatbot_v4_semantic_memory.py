"""Phase 1–3 generic scope/knowledge and checkpoint regression tests."""
import pytest
from app.chatbot_v4.contracts import SemanticScope
from app.chatbot_v4.semantics import reconcile, preserve
from app.chatbot_v4.knowledge import vocabulary
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.memory import advance
from test_chatbot_v4 import Gateway, make, send, plan

DATE="2026-12-31"

def scope(population="", evidence="", constraints=None, remove=None):
    return dict(population=population,population_evidence=evidence,
                constraints=constraints or [],remove=remove or [])

def item(key,meaning,evidence):
    return dict(key=key,meaning=meaning,evidence=evidence)

def structured(q,sem,follow=False,**more):
    return dict(plan("TEXT_TO_SQL",q,db=q,follow=follow),semantic=sem,**more)

@pytest.mark.parametrize("population,source,meaning",[
    ("equipment","broken","not functioning"),
    ("contracts","expiring","ending soon"),
    ("incidents","unresolved","not resolved"),
    ("vehicles","unserviced","not serviced"),
])
def test_generic_scope_inheritance(population,source,meaning):
    initial=reconcile(f"Count {source} {population}",SemanticScope(**scope(population,population,[item("condition",meaning,source)])))
    next_scope=reconcile("Only last week",SemanticScope(**scope(constraints=[item("time","last week","last week")])),initial)
    assert next_scope["population"]==population
    assert {c["meaning"] for c in next_scope["constraints"]}=={meaning,"last week"}
    assert meaning in preserve("List them",next_scope)

def test_explicit_replace_and_remove():
    old=reconcile("open items at west",SemanticScope(**scope("items","items",[item("status","open","open"),item("area","west","west")])))
    new=reconcile("closed instead, any area",SemanticScope(**scope(constraints=[item("status","closed","closed")],remove=[dict(key="area",evidence="any area")])),old)
    assert [c["meaning"] for c in new["constraints"]]==["closed"]

@pytest.mark.parametrize("value",[
    scope("unrelated","nonexistent"),
    scope(constraints=[item("a","unrequested","absent span")]),
    scope(remove=[dict(key="missing",evidence="list")]),
    scope(constraints=[item("dup","a","list"),item("dup","b","list")]),
])
def test_unsourced_or_duplicate_delta_rejected(value):
    with pytest.raises(ValueError):
        reconcile("list",SemanticScope(**value))

def test_same_thread_scope_inherited_by_adapter():
    first=structured("Count unresolved incidents",scope("incidents","incidents",[item("condition","unresolved","unresolved")]))
    second=structured("List incidents from last week",scope(constraints=[item("period","last week","last week")]),True)
    g=Gateway([first,second])
    bot,calls,_,_=make(g)
    tid=send(bot,"Count unresolved incidents")["thread_id"]
    result=send(bot,"Only last week",tid)
    assert result["status"]=="ok" and "unresolved" in calls[-1][0] and "last week" in calls[-1][0]

def test_invented_context_id_cannot_route():
    p=structured("List incidents",scope(),True,context_turn=99)
    u,_=understand("list them",{"active":{"db_question":"Count incidents"}},Gateway(p),DATE)
    assert u.intent=="CLARIFICATION"

def test_explicit_prior_topic_resolution():
    a=structured("List damaged devices",scope("devices","devices",[item("condition","damaged","damaged")]))
    b=structured("Count vehicles",scope("vehicles","vehicles"))
    c=structured("Count devices",scope(),True,context_turn=1)
    bot,calls,_,_=make(Gateway([a,b,c]))
    tid=send(bot,"List damaged devices")["thread_id"]
    send(bot,"Count vehicles",tid)
    assert send(bot,"Earlier devices, count them",tid)["status"]=="ok"
    assert "damaged" in calls[-1][0] and "vehicles" not in calls[-1][0]

def test_recall_is_not_a_database_query_and_no_rows():
    first=structured("Count devices",scope("devices","devices"))
    recall=dict(plan("GENERAL_CHAT","What have we discussed?",reply="ignored"),recall=True)
    bot,calls,g,_=make(Gateway([first,recall]))
    tid=send(bot,"Count devices")["thread_id"]
    r=send(bot,"What did we discuss?",tid)
    assert r["intent"]=="GENERAL_CHAT" and "Count devices" in r["answer"] and len(calls)==1
    assert "PRIVATE_FIXTURE_ROW" not in str(r)

def test_failed_topic_not_verified_and_only_explicit_retry():
    old=advance({}, "Count devices", structured("Count devices",scope("devices","devices")), "error")
    assert not old["active"] and not old["topics"] and old["failed_topic"]["question"]=="Count devices"
    p=structured("Count devices",scope(),True)
    assert understand("them",old,Gateway(p),DATE)[0].intent=="CLARIFICATION"
    p["retry_topic"]=True
    assert understand("retry that request",old,Gateway(p),DATE)[0].intent=="TEXT_TO_SQL"

def test_bounded_history_and_restricted_text():
    p=plan("GENERAL_CHAT","test",reply="hello")
    mem={}
    for i in range(35):
        mem=advance(mem,f"test {i}",p,"ok")
    mem=advance(mem,"password hidden-credential",plan("OUT_OF_SCOPE","denied"),"out_of_scope")
    assert len(mem["history"])==24 and "hidden-credential" not in str(mem)

def test_knowledge_provenance_and_no_sql_or_rows():
    admin=vocabulary("admin")
    assert admin["definitions"] and admin["metrics"]
    assert all("sql_hint" not in x for x in admin["definitions"])
    assert all("meaning" not in x for x in admin["definitions"] if x["provenance"]!="CONFIRMED")
    guard=vocabulary("guard")
    assert not any(x["term"]=="payroll total" for x in guard.get("definitions",[]))
    assert not any("payroll" in x["term"] for x in guard.get("metrics",[]))
    assert vocabulary("unknown")=={}

def test_provider_nested_optional_nulls():
    # Gemini can emit null for an optional empty collection.
    p=structured("Count assets",dict(population="assets",population_evidence="assets",constraints=[],remove=None))
    u,_=understand("Count assets",{},Gateway(p),DATE)
    assert u.intent=="TEXT_TO_SQL" and u.semantic.remove==[]

def test_turn_index_cannot_authorize_numeric_filter():
    p=structured("List devices with ID 9",scope(),True)
    u,_=understand("List them",{"active":{"turn":9,"db_question":"Count devices","semantic":scope("devices","devices")}},Gateway(p),DATE)
    assert u.intent=="CLARIFICATION"

def test_inferred_implementation_literal_in_scope_not_forwarded():
    p=structured("Count available equipment",scope("equipment","equipment",
        [item("availability","available (status = 1)","available")]))
    u,_=understand("Count available equipment",{},Gateway(p),DATE)
    assert u.intent=="TEXT_TO_SQL"
    assert u.semantic.constraints[0].meaning=="available"
    assert "status = 1" not in u.db_question

def test_provider_echoed_prior_constraint_is_idempotent_not_an_edit():
    old=reconcile("List broken assets",SemanticScope(**scope("assets","assets",[item("condition","broken","broken")])))
    same=reconcile("Show their names",SemanticScope(**scope("assets","their",[item("condition","broken","broken")])),old)
    assert same==old
    with pytest.raises(ValueError):
        reconcile("Show their names",SemanticScope(**scope(constraints=[item("condition","working","broken")])),old)

def test_replacement_with_redundant_removal_is_atomic():
    old=reconcile("List broken assets",SemanticScope(**scope("assets","assets",[item("condition","broken","broken")])))
    new=reconcile("Working instead",SemanticScope(**scope(constraints=[item("condition","working","Working")],remove=[dict(key="condition",evidence="broken")])),old)
    assert [x["meaning"] for x in new["constraints"]]==["working"]

def test_exact_unused_source_echo_normalized_only_for_structured_request():
    p=structured("Count assets",scope("assets","assets"))
    p["doc_question"]=p["db_question"]
    assert understand("Count assets",{},Gateway(p),DATE)[0].intent=="TEXT_TO_SQL"
    p["doc_question"]="What is the asset policy?"
    assert understand("Count assets",{},Gateway(p),DATE)[0].intent=="CLARIFICATION"
