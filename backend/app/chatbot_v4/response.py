"""Global response controller; database results never go to a response LLM."""
from .comparison import compare

_TEXT={
 "english":{"clarify":"Please clarify which records, document, or time period you mean.","out":"That request is outside the read-only security assistant's capabilities.","db":"Database result","empty":"No matching records were found.","more":"See the complete data table.","unavailable":"I could not obtain a verified result.","doc":"Document evidence","partial":"These are separate evidence sources; a cross-source conclusion has not been verified.","report":"Report generated.","report_error":"The requested report format could not be generated."},
 "roman_urdu":{"clarify":"Zara clarify karein: kaun se records, document ya time period chahiye?","out":"Yeh request read-only security assistant ke scope mein nahi hai.","db":"Database ka result","empty":"Koi matching record nahi mila.","more":"Complete data table dekhein.","unavailable":"Verified result hasil nahi ho saka.","doc":"Document evidence","partial":"Yeh alag evidence sources hain; inka combined conclusion verify nahi hua.","report":"Report generate ho gayi.","report_error":"Requested report format generate nahi ho saka."},
 "urdu":{"clarify":"براہ کرم واضح کریں کہ کون سے ریکارڈ، دستاویز یا مدت مطلوب ہے۔","out":"یہ درخواست صرف پڑھنے والے سیکیورٹی اسسٹنٹ کے دائرہ کار سے باہر ہے۔","db":"ڈیٹا بیس کا نتیجہ","empty":"کوئی متعلقہ ریکارڈ نہیں ملا۔","more":"مکمل جدول دیکھیں۔","unavailable":"تصدیق شدہ نتیجہ حاصل نہیں ہو سکا۔","doc":"دستاویزی شواہد","partial":"یہ الگ شواہد ہیں؛ مشترکہ نتیجے کی تصدیق نہیں ہوئی۔","report":"رپورٹ بن گئی۔","report_error":"مطلوبہ فارمیٹ میں رپورٹ نہیں بن سکی۔"}
}

_FAILURE_TEXT={
 "english":{"permission":"I cannot show those records because access was denied. Specify the authorized fields you need.","provider":"The AI service is temporarily unavailable. Please try again.","clarify":"Please specify the records or fields you need.","connection":"The database connection is unavailable. Please try again."},
 "roman_urdu":{"permission":"Access deny hua hai. Sirf authorized fields specify karein jo aapko chahiye.","provider":"AI service abhi available nahi hai. Dobara try karein.","clarify":"Kaun se records ya fields chahiye, specify karein.","connection":"Database connection abhi available nahi hai. Dobara try karein."},
 "urdu":{"permission":"رسائی کی اجازت نہیں ملی۔ مطلوبہ مجاز فیلڈز واضح کریں۔","provider":"اے آئی سروس فی الحال دستیاب نہیں۔ دوبارہ کوشش کریں۔","clarify":"مطلوبہ ریکارڈ یا فیلڈز واضح کریں۔","connection":"ڈیٹا بیس کنکشن دستیاب نہیں۔ دوبارہ کوشش کریں۔"},
}

def _db_answer(db,language):
    t=_TEXT[language]
    if db.get("status")!="ok":
        kind=db.get("failure_kind")
        category=("permission" if db.get("status")=="denied" else
                  "provider" if kind in {"provider_transient","provider_or_generation"} else
                  "connection" if kind=="database_connection" else
                  "clarify" if db.get("status")=="clarification" else None)
        return _FAILURE_TEXT[language][category] if category else t["db"]+": "+t["unavailable"]
    rows,cols=db["rows"],db["columns"]
    if not rows:return t["db"]+": "+t["empty"]
    # Render any returned schema dynamically, without known business aliases
    # or entity-specific answers. Preserve original values and order.
    label=lambda c: c.replace("_"," ").strip().capitalize()
    if len(rows)==1:
        return t["db"]+": "+", ".join(f"{label(c)}: {rows[0].get(c)}" for c in cols)
    preview="\n".join("- "+", ".join(f"{label(c)}: {row.get(c)}" for c in cols) for row in rows[:10])
    return t["db"]+":\n"+preview+("\n"+t["more"] if len(rows)>10 else "")

def respond(state,gateway):
    u=state["understanding"];intent=u["intent"];t=_TEXT[u["language"]]
    db,doc=state.get("db") or {},state.get("doc") or {}
    report=state.get("report") or {};usage=dict(state.get("usage",{}))
    if intent=="GENERAL_CHAT" and u.get("recall"):
        history=(state.get("memory") or {}).get("history",[])
        labels={"english":"Conversation topics (requests, not verified answers):",
                "roman_urdu":"Ab tak ke conversation topics (sawalat, verified jawab nahi):",
                "urdu":"اب تک کی گفتگو کے موضوعات (سوالات، تصدیق شدہ جوابات نہیں):"}
        lines=[f'{item["turn"]}. {item["question"]} ({item["status"]})' for item in history]
        return {"answer":labels[u["language"]]+("\n"+"\n".join(lines) if lines else " — 0"),
                "status":"ok","usage":usage}
    if intent in {"GENERAL_CHAT","HELP","CLARIFICATION","OUT_OF_SCOPE"}:
        key={"GENERAL_CHAT":"greet","HELP":"help","CLARIFICATION":"clarify","OUT_OF_SCOPE":"out"}[intent]
        # The NLU model generates a fresh social/help/clarification response
        # in the same call. Static strings are only service/error fallbacks.
        answer=u.get("reply") or (u.get("clarification") if key=="clarify" else "")
        if key in {"greet","help"} and not answer:
            return {"answer":t["unavailable"],"status":"error","usage":usage}
        return {"answer":answer or t[key],"status":"clarification" if key=="clarify" else "out_of_scope" if key=="out" else "ok","usage":usage}
    sections=[]
    if intent in {"TEXT_TO_SQL","HYBRID_QUERY","REPORT_GENERATION"}:
        sections.append(_db_answer(db,u["language"]))
    if intent in {"TEXT_TO_DOCUMENTS","HYBRID_QUERY"}:
        sections.append(t["doc"]+": "+(doc["answer"] if doc.get("status")=="ok" else t["unavailable"]))
    comparison=None
    if intent=="HYBRID_QUERY":
        hybrid=state.get("hybrid_assurance") or {}
        comparison=hybrid.get("comparison")
        if hybrid.get("status")=="compared" and comparison:
            labels={"english":"Policy comparison","roman_urdu":"Policy ka muqabla","urdu":"پالیسی کا موازنہ"}
            sections.append(f'{labels[u["language"]]}: {comparison["met_count"]}/{comparison["total"]} groups meet the {comparison["direction"]} threshold {comparison["threshold"]}. '+ " ".join(f"[{i}]" for i in comparison["citation_indices"]))
            status="ok"
        elif hybrid.get("status")=="policy_filtered_query" and db.get("status")==doc.get("status")=="ok":
            comparison={"kind":"policy_filtered_query","citation_indices":hybrid["citation_indices"]}
            labels={"english":"Database selection uses the cited policy rule.","roman_urdu":"Database selection cited policy rule par based hai.","urdu":"ڈیٹا بیس کا انتخاب حوالہ شدہ پالیسی پر مبنی ہے۔"}
            sections.append(labels[u["language"]]+" "+" ".join(f"[{i}]" for i in hybrid["citation_indices"]))
            status="ok"
        else:
            # Legacy comparison remains for older injected fixture graphs.
            comparison=compare(state) if not state.get("execution_plan") else None
        if comparison and comparison.get("kind")=="scalar_policy_threshold":
            actual,threshold,gap=(comparison[k] for k in ("actual","threshold","gap"))
            bound=comparison["direction"]
            cites=" ".join(f"[{i}]" for i in comparison["citation_indices"])
            met=comparison["met"]
            if u["language"]=="urdu":
                conclusion=f"تصدیق شدہ موازنہ: اصل تعداد {actual}، {'کم از کم' if bound=='minimum' else 'زیادہ سے زیادہ'} حد {threshold}۔ {'حد پوری ہے' if met else f'حد سے فرق {gap} ہے'}۔ {cites}"
            elif u["language"]=="roman_urdu":
                conclusion=f"Verified comparison: actual count {actual}, {bound} policy limit {threshold}. {'Limit poori hai' if met else f'Limit se farq {gap} hai'}. {cites}"
            else:
                conclusion=f"Verified comparison: actual count {actual}; {bound} policy threshold {threshold}. "+("Threshold met." if met else f"Threshold not met; {'shortfall' if bound=='minimum' else 'excess'} of {gap}.")+f" {cites}"
            sections.append(conclusion);status="ok"
        elif not comparison:
            sections.append(t["partial"])
            status="partial" if "ok" in {db.get("status"),doc.get("status")} else "error"
        if report:
            sections.append(t["report"] if report.get("status")=="ok" else t["report_error"])
            if report.get("status")!="ok" and status=="ok":status="partial"
    elif intent=="REPORT_GENERATION":
        sections.append(t["report"] if report.get("status")=="ok" else t["report_error"])
        status="ok" if report.get("status")=="ok" else "partial" if db.get("status")=="ok" else "error"
    elif intent=="TEXT_TO_SQL":status="ok" if db.get("status")=="ok" else db.get("status","error")
    else:status="ok" if doc.get("status")=="ok" else doc.get("status","error")
    return {"answer":"\n\n".join(sections),"status":status,"usage":usage,"comparison":comparison}
