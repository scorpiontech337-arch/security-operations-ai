"""Main V4 LangGraph with eight intents and compiled leaf subgraphs.
Execution state is ephemeral; separate memory graph persists minimized context.
"""
from datetime import date
from time import monotonic
from uuid import UUID,uuid4
from langgraph.graph import StateGraph,START,END
from app.llm.gateway import OpenRouterGateway
from app.text_to_sql.engine import TextToSQLEngine
from app.rag import service as rag
from app.core.config import get_settings
from .contracts import Turn
from .nlu import understand
from .adapters import database,documents
from .response import respond
from .reports import create_report
from .resilience import ResilientGateway,start_stats,finish_stats
from .memory import ConversationMemory,owner_thread,thread_lock,advance

def one_node(name,func):
    g=StateGraph(Turn)
    g.add_node(name,func);g.add_edge(START,name);g.add_edge(name,END)
    return g.compile()

class Chatbot:
    def __init__(self,saver,gateway=None,engine_factory=TextToSQLEngine,retriever=rag.retrieve,settings_factory=get_settings,clock=date.today):
        self.gateway=ResilientGateway(gateway or OpenRouterGateway(), min_interval=1.0 if gateway is None else 0.0)
        self.memory=ConversationMemory(saver)
        self.engine_factory=(lambda: TextToSQLEngine(gateway=self.gateway)) if engine_factory is TextToSQLEngine else engine_factory
        self.retriever=retriever
        self.settings_factory=settings_factory
        self.clock=clock
        self.graph=self._compile()

    def nlu(self,s):
        start=monotonic()
        u,calls=understand(s["question"],s.get("memory",{}),self.gateway,self.clock().isoformat(),role=s["role"])
        return {"understanding":u.model_dump(),"usage":{"nlu_calls":calls,"nlu_ms":round((monotonic()-start)*1000,2)}}

    def db(self,s):
        start=monotonic()
        result=database(s,self.engine_factory)
        return {"db":dict(result,elapsed_ms=round((monotonic()-start)*1000,2))}

    def doc(self,s):
        start=monotonic()
        result=documents(s,self.gateway,self.retriever,self.settings_factory)
        return {"doc":dict(result,elapsed_ms=round((monotonic()-start)*1000,2))}

    def response(self,s):
        start=monotonic()
        result=respond(s,self.gateway)
        result["usage"]["response_ms"]=round((monotonic()-start)*1000,2)
        return result

    def _compile(self):
        db=one_node("execute_v3",self.db);docs=one_node("retrieve_acl_evidence",self.doc)
        hybrid=StateGraph(Turn)
        hybrid.add_node("db_evidence",db);hybrid.add_node("doc_evidence",docs)
        hybrid.add_edge(START,"db_evidence");hybrid.add_edge("db_evidence","doc_evidence");hybrid.add_edge("doc_evidence",END)
        report=StateGraph(Turn)
        report.add_node("fresh_query",db)
        def render(s):
            start=monotonic()
            try:result=create_report(s["db"],s["understanding"]["report_format"])
            except Exception:result={"status":"error"}
            return {"report":dict(result,elapsed_ms=round((monotonic()-start)*1000,2))}
        report.add_node("render_file",render)
        report.add_edge(START,"fresh_query");report.add_edge("fresh_query","render_file");report.add_edge("render_file",END)
        g=StateGraph(Turn);g.add_node("language_understanding",self.nlu)
        routes={"TEXT_TO_SQL":db,"TEXT_TO_DOCUMENTS":docs,"HYBRID_QUERY":hybrid.compile(),"REPORT_GENERATION":report.compile()}
        for intent in ("GENERAL_CHAT","HELP","CLARIFICATION","OUT_OF_SCOPE"):
            routes[intent]=one_node("route_"+intent.lower(),lambda s:{})
        for key,node in routes.items():
            g.add_node(key,node);g.add_edge(key,"response")
        g.add_node("response",self.response);g.add_edge(START,"language_understanding")
        g.add_conditional_edges("language_understanding",lambda s:s["understanding"]["intent"],{k:k for k in routes})
        g.add_edge("response",END)
        return g.compile()

    def chat(self,*,user_id,role,business_user_id=None,thread_id=None,question):
        if not isinstance(question,str) or not question.strip() or len(question)>4000:
            raise ValueError("message must contain 1-4000 characters")
        start=monotonic()
        tid=UUID(str(thread_id)) if thread_id else uuid4()
        key=owner_thread(user_id,role,business_user_id,tid)
        with thread_lock(key):
            mem=self.memory.read(key)
            token=start_stats()
            try:
                state=self.graph.invoke({"question":question.strip(),"memory":mem,"user_id":user_id,"role":role,"business_user_id":business_user_id})
            finally:
                provider_stats=finish_stats(token)
            u=state["understanding"];db,doc=state.get("db",{}),state.get("doc",{})
            memory_status=state["status"]
            if u["intent"]=="HYBRID_QUERY" and db.get("status")==doc.get("status")=="ok":
                memory_status="ok"  # source scope only; conclusion remains partial
            if u["intent"]=="REPORT_GENERATION" and db.get("status")=="ok":
                memory_status="ok"  # verified scope remains usable even if rendering fails
            self.memory.save(key,advance(mem,question,u,memory_status))
            return {"thread_id":str(tid),"intent":u["intent"],"language":u["language"],"resolved_question":u["resolved_question"],"status":state["status"],"answer":state["answer"],
                    "data":db.get("rows",[]),"columns":db.get("columns",[]),"citations":doc.get("citations",[]),"report":state.get("report"),
                    "verification":{"database":db.get("verification"),"document":doc.get("assurance"),"db_status":db.get("status"),"doc_status":doc.get("status"),"db_failure_kind":db.get("failure_kind"),"doc_failure_kind":doc.get("failure_kind"),"comparison":state.get("comparison")},
                    "timing_ms":{"total":round((monotonic()-start)*1000,2),"nlu":state.get("usage",{}).get("nlu_ms",0),"database":db.get("elapsed_ms",0),"documents":doc.get("elapsed_ms",0),"report":(state.get("report") or {}).get("elapsed_ms",0),"response":state.get("usage",{}).get("response_ms",0)},
                    "usage":{"nlu_calls":state.get("usage",{}).get("nlu_calls",0),"sql":db.get("usage",{}),"document_calls":doc.get("usage",0),"response_calls":state.get("usage",{}).get("response_calls",0),"provider":provider_stats}}
