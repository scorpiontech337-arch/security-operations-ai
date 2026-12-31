import pytest
from app.chatbot_v4.resilience import ResilientGateway,start_stats,finish_stats
from app.llm.gateway import _TransientError
from app.core.errors import AppError
from app.chatbot_v4.comparison import compare
from app.chatbot_v4.nlu import understand
from app.chatbot_v4.response import respond
from test_chatbot_v4 import Gateway

class Flaky:
    def __init__(self,errors):self.errors=list(errors);self.calls=0
    def chat(self,**kwargs):
        self.calls+=1
        if self.errors:raise self.errors.pop(0)
        return {"ok":True}

def wrapper(f):
    now=[0.0]
    def wait(d):now[0]+=d
    return ResilientGateway(f,delays=(4,12),clock=lambda:now[0],wait=wait),now

def test_shared_provider_retry_only_transient():
    f=Flaky([_TransientError("HTTP 429"),_TransientError("HTTP 503")])
    g,now=wrapper(f);token=start_stats()
    try:assert g.chat(task="sql")=={"ok":True}
    finally:stats=finish_stats(token)
    assert f.calls==3 and now[0]>=16 and stats=={"calls":3,"retries":2,"transient_errors":2}

def test_no_retry_auth_error():
    f=Flaky([AppError("HTTP 401")]);g,_=wrapper(f)
    with pytest.raises(AppError):g.chat(task="routing")
    assert f.calls==1

def test_bounded_exhaustion():
    f=Flaky([_TransientError("HTTP 429")]*4);g,_=wrapper(f)
    with pytest.raises(_TransientError):g.chat(task="rag")
    assert f.calls==3

def state(text="The minimum staffing target is 7 active guards across the company."):
    return {"role":"admin","question":"Compare active guards with the minimum policy",
      "understanding":{"intent":"HYBRID_QUERY","language":"english","db_question":"Count active guards across the company","doc_question":"What is the active guards threshold across the company?"},
      "db":{"status":"ok","columns":["active_guards"],"rows":[{"active_guards":4}],"verification":{"verified":True}},
      "doc":{"status":"ok","answer":"The policy sets a target. [1]","evidence":[{"index":1,"text":text}]}}

def test_grounded_hybrid_actual_threshold_and_gap():
    s=state();out=compare(s)
    assert out["actual"]==4 and out["threshold"]==7 and out["gap"]==3 and not out["met"]
    response=respond(s,Gateway())
    assert response["status"]=="ok" and "shortfall of 3" in response["answer"] and response["comparison"]["citation_indices"]==[1]

@pytest.mark.parametrize("text",[
    "The minimum staffing target is 7 active guards per site.",
    "The minimum staffing target is 7 employees across the company.",
    "The minimum staffing target is 7 active guards across the company unless emergencies apply.",
    "The minimum staffing target is 7 active guards across the company. The minimum staffing target is 8 active guards across the company.",
    "The policy mentions a minimum staffing target but no number.",
])
def test_hybrid_abstains_on_unmatched_or_conflicting_policy(text):
    assert compare(state(text)) is None

def test_hybrid_abstains_on_unverified_or_role_scoped():
    s=state();s["role"]="guard";assert compare(s) is None
    s=state();s["db"]["verification"]["verified"]=False;assert compare(s) is None
    s=state();s["understanding"]["db_question"]="How many active guards at site 1?";assert compare(s) is None
