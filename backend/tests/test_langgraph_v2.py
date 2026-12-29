"""In-memory real LangGraph routing; retrieval and LLM are explicitly faked."""
import json
import re
from pathlib import Path
from unittest.mock import patch

from langgraph.checkpoint.memory import InMemorySaver
from app.core.errors import NotConfiguredError
from app.text_to_sql.engine import QueryOutcome
from app.workflows import graph as g

class TestEngine:
    __test__=False
    def ask(self, question, *, role, business_user_id=None):
        return QueryOutcome(status="ok",question=question,rows=[{"guards":2}],
                            columns=["guards"],summary="2 guards",
                            verification={"verified":True},usage={"llm_calls":0})

class Gateway:
    def __init__(self,answer): self.answer=answer
    def chat(self,*,task,messages,**kwargs):
        if task=="routing":
            raise NotConfiguredError("offline")
        return {"choices":[{"message":{"content":self.answer}}]}

def fixture_retrieval(**kwargs):
    return [{"doc_id":1,"title":"Synthetic policy","section":"Leave","page":1,
             "text":"Annual leave is 14 days.","dense_score":0.95}]

def chat(workflow,message,conversation_id=1):
    return workflow.chat(user_id=1,user_email="fixture@example.invalid",role="admin",
                         business_user_id=None,conversation_id=conversation_id,message=message)

def test_challenge_all_routes_database():
    root=Path(__file__).resolve().parents[2]
    questions=re.findall(r"^\d+\. (.+)$",(root/"benchmark"/"questions.md").read_text(),re.M)
    w=g.ChatWorkflow(gateway=Gateway(""),engine=TestEngine())
    result=[w.node_supervisor({"resolved_question":q,"detected_language":"english"})["route"] for q in questions]
    assert result==["database"]*100

def test_graph_database_and_memory():
    with patch.object(g,"get_checkpointer",return_value=InMemorySaver()):
        w=g.ChatWorkflow(gateway=Gateway("2 guards"),engine=TestEngine())
        response=chat(w,"How many active guards are there?")
        assert response["route"]=="database"
        assert response["data"]==[{"guards":2}]
        assert response["verification"]["draft_accepted"]
        follow=chat(w,"Hello",1)
        assert follow["route"]=="general"
        assert follow["data"]==[]

def test_graph_grounded_document():
    with patch.object(g,"get_checkpointer",return_value=InMemorySaver()), patch.object(g.rag_service,"retrieve",side_effect=fixture_retrieval):
        w=g.ChatWorkflow(gateway=Gateway("Annual leave is 14 days [1]."),engine=TestEngine())
        answer=chat(w,"What does the leave policy say about annual leave?")
        assert answer["route"]=="documents"
        assert answer["citations"][0]["doc_id"]==1
        assert answer["verification"]["draft_accepted"]

def test_graph_hallucination_falls_back_to_cited_excerpt():
    with patch.object(g,"get_checkpointer",return_value=InMemorySaver()), patch.object(g.rag_service,"retrieve",side_effect=fixture_retrieval):
        w=g.ChatWorkflow(gateway=Gateway("Annual leave is 99 days [7]."),engine=TestEngine())
        answer=chat(w,"What does the leave policy say about annual leave?")
        assert "99" not in answer["answer"]
        assert answer["citations"][0]["doc_id"]==1
        assert answer["verification"]["draft_accepted"] is False


def test_db_response_is_local_and_does_not_send_rows_to_provider():
    class NoProvider:
        def chat(self,**kwargs):raise AssertionError("database-only response should not call provider")
    with patch.object(g,"get_checkpointer",return_value=InMemorySaver()):
        w=g.ChatWorkflow(gateway=NoProvider(),engine=TestEngine())
        response=chat(w,"How many active guards are there?")
        assert response["data"]==[{"guards":2}]
        assert response["verification"]["response_mode"]=="deterministic_db"
        assert response["usage"]["workflow_llm_calls"]==0
        assert "2" in response["answer"]
