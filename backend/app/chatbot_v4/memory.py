"""Checkpoint minimized conversation context, never query result rows."""
from uuid import UUID
import re
from threading import Lock
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from .contracts import Memory

class MemoryState(TypedDict,total=False):
    memory: Memory

def owner_thread(user_id: int, role: str, business_user_id: int | None, thread_id: UUID) -> str:
    return f"chat-v4:{user_id}:{role}:{business_user_id}:{thread_id}"

class ConversationMemory:
    def __init__(self,saver):
        graph=StateGraph(MemoryState)
        graph.add_node("save",lambda state:{"memory":state["memory"]})
        graph.add_edge(START,"save")
        graph.add_edge("save",END)
        self.graph=graph.compile(checkpointer=saver)

    @staticmethod
    def config(key):
        return {"configurable":{"thread_id":key}}

    def read(self,key):
        state=self.graph.get_state(self.config(key))
        return state.values.get("memory",{}) if state.values else {}

    def save(self,key,memory):
        self.graph.invoke({"memory":memory},self.config(key))

_LOCKS=[Lock() for _ in range(128)]

def thread_lock(key):
    return _LOCKS[hash(key)%len(_LOCKS)]

_PRIVATE = re.compile(r"password|passport|credential|secret|token|api[ -]?key|bank account",re.I)

def safe_history_text(question,intent):
    if intent=="OUT_OF_SCOPE" or _PRIVATE.search(question):
        return "[restricted request omitted]"
    return question[:500]

def advance(old: Memory, question: str, understood: dict, status: str, *, stabilized=False) -> Memory:
    intent=understood["intent"]
    active=old.get("active",{})
    pending=""
    pending_scope={}
    turn=old.get("turn_count",0)+1
    topics=list(old.get("topics",[]))
    failed_topic={}
    if intent in {"TEXT_TO_SQL","TEXT_TO_DOCUMENTS","HYBRID_QUERY","REPORT_GENERATION"}:
        if status=="ok":
            active={k:understood[k] for k in ("intent","resolved_question","db_question","doc_question","report_format","entities") if k in understood}
            if intent=="REPORT_GENERATION":
                active["resolved_question"]=active.get("db_question","")
            # Minimize optional text and remove empty/stale source fields.
            active={k:v for k,v in active.items() if v not in ("",None,[])}
            if understood.get("semantic"):
                active["semantic"]=understood["semantic"]
                active["turn"]=turn
                topics=(topics+[dict(active)])[-12:]

        else:
            active={}
            pending=question[:2000]
            # Keep the attempted topic, never a result, and only permit an
            # explicitly anchored retry. Denied requests are not retryable.
            if status not in {"denied","out_of_scope"} and not _PRIVATE.search(question):
                failed_topic={"turn":turn,"question":safe_history_text(question,intent)}
                if stabilized:
                    # Previously validated intent only. No result fields,
                    # citations, generated SQL, policy thresholds or errors.
                    request_scope={k:understood[k] for k in ("intent","resolved_question","db_question","doc_question","report_format","entities","semantic") if understood.get(k)}
                    if _PRIVATE.search(str(request_scope)):
                        request_scope={}
                    if request_scope:
                        failed_topic["request_scope"]=request_scope
    elif intent=="CLARIFICATION":
        # Preserve verified source context only for an explicit ambiguous
        # follow-up, not for a failed query or an unrelated clarification.
        if understood.get("followup"):
            pending_scope=active or old.get("pending_scope",{})
            if stabilized:
                failed_topic=old.get("failed_topic",{})
        active={}
        pending=question[:2000]
    elif intent=="OUT_OF_SCOPE":
        active={}
    recent=(old.get("recent",[])+[{"intent":intent,"status":status,"language":understood.get("language","english"),"followup":bool(understood.get("followup"))}])[-8:]
    history=(old.get("history",[])+[{"turn":turn,"question":safe_history_text(question,intent),"intent":intent,"status":status}])[-24:]
    return {"active":active,"pending":pending,"pending_scope":pending_scope,"recent":recent,
            "turn_count":turn,"history":history,"topics":topics,"failed_topic":failed_topic}
