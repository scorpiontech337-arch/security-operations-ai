"""Global response controller; database results never go to a response LLM."""
import re
from .nlu import _GREETING, _ACTIVE_COUNT, _LEGACY_ACTIVE_COUNT
from .comparison import compare

_TEXT={
 "english":{"greet":"Hello! How can I help with security operations?","help":"Ask me about authorized database records, company documents, combined evidence, or reports.","clarify":"Please clarify which records, document, or time period you mean.","out":"That request is outside the read-only security assistant's capabilities.","db":"Database result","empty":"No matching records were found.","more":"See the complete data table.","unavailable":"I could not obtain a verified result.","doc":"Document evidence","partial":"These are separate evidence sources; a cross-source conclusion has not been verified.","report":"Report generated.","report_error":"The requested report format could not be generated."},
 "roman_urdu":{"greet":"Assalam-o-Alaikum! Security operations mein kya madad chahiye?","help":"Database records, company documents, combined evidence ya reports ke bare mein pooch sakte hain.","clarify":"Zara clarify karein: kaun se records, document ya time period chahiye?","out":"Yeh request read-only security assistant ke scope mein nahi hai.","db":"Database ka result","empty":"Koi matching record nahi mila.","more":"Complete data table dekhein.","unavailable":"Verified result hasil nahi ho saka.","doc":"Document evidence","partial":"Yeh alag evidence sources hain; inka combined conclusion verify nahi hua.","report":"Report generate ho gayi.","report_error":"Requested report format generate nahi ho saka."},
 "urdu":{"greet":"السلام علیکم! سیکیورٹی آپریشنز میں کیسے مدد کروں؟","help":"مجاز ڈیٹا بیس ریکارڈ، کمپنی کی دستاویزات یا رپورٹس کے بارے میں پوچھیں۔","clarify":"براہ کرم واضح کریں کہ کون سے ریکارڈ، دستاویز یا مدت مطلوب ہے۔","out":"یہ درخواست صرف پڑھنے والے سیکیورٹی اسسٹنٹ کے دائرہ کار سے باہر ہے۔","db":"ڈیٹا بیس کا نتیجہ","empty":"کوئی متعلقہ ریکارڈ نہیں ملا۔","more":"مکمل جدول دیکھیں۔","unavailable":"تصدیق شدہ نتیجہ حاصل نہیں ہو سکا۔","doc":"دستاویزی شواہد","partial":"یہ الگ شواہد ہیں؛ مشترکہ نتیجے کی تصدیق نہیں ہوئی۔","report":"رپورٹ بن گئی۔","report_error":"مطلوبہ فارمیٹ میں رپورٹ نہیں بن سکی۔"}
}

# Count phrasing is restricted to known count aliases; unknown metrics keep
# their actual labels and values. No response model sees database rows.
_COUNT_TEXT={
 "english":{"active_guards":"There are {n} active guards.","total_guards":"There are {n} guards in total.","deployed_guards":"There are {n} deployed guards."},
 "roman_urdu":{"active_guards":"Hamare paas currently {n} active guards hain.","total_guards":"Total {n} guards hain.","deployed_guards":"Currently {n} deployed guards hain."},
 "urdu":{"active_guards":"اس وقت {n} فعال گارڈ ہیں۔","total_guards":"کل {n} گارڈ ہیں۔","deployed_guards":"اس وقت {n} تعینات گارڈ ہیں۔"},
}
_FAILURE_TEXT={
 "english":{"permission":"I cannot show those records because access was denied. Specify the authorized fields you need.","provider":"The AI service is temporarily unavailable. Please try again.","clarify":"Please specify the records or fields you need.","connection":"The database connection is unavailable. Please try again."},
 "roman_urdu":{"permission":"Access deny hua hai. Sirf authorized fields specify karein jo aapko chahiye.","provider":"AI service abhi available nahi hai. Dobara try karein.","clarify":"Kaun se records ya fields chahiye, specify karein.","connection":"Database connection abhi available nahi hai. Dobara try karein."},
 "urdu":{"permission":"رسائی کی اجازت نہیں ملی۔ مطلوبہ مجاز فیلڈز واضح کریں۔","provider":"اے آئی سروس فی الحال دستیاب نہیں۔ دوبارہ کوشش کریں۔","clarify":"مطلوبہ ریکارڈ یا فیلڈز واضح کریں۔","connection":"ڈیٹا بیس کنکشن دستیاب نہیں۔ دوبارہ کوشش کریں۔"},
}

def _db_answer(db,language,question):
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
    if len(rows)==len(cols)==1:
        alias=cols[0]
        value=rows[0].get(alias)
        template=_COUNT_TEXT[language].get(alias)
        scope_ok=(alias=="active_guards" and question in {_ACTIVE_COUNT,_LEGACY_ACTIVE_COUNT}) or (alias=="total_guards" and question=="How many guards are there in total?") or (alias=="deployed_guards" and question=="How many deployed guards are there?")
        if scope_ok and template and type(value) is int and value>=0:return template.format(n=value)
    if cols==["user_id","name"] or cols==["name","user_id"]:
        preview="\n".join(f"- {row.get('name')} (ID: {row.get('user_id')})" for row in rows[:10])
        return t["db"]+":\n"+preview+("\n"+t["more"] if len(rows)>10 else "")
    preview=" | ".join(", ".join(f"{c}={r.get(c)}" for c in cols) for r in rows[:3])
    return t["db"]+": "+preview+("\n"+t["more"] if len(rows)>3 else "")

def respond(state,gateway):
    u=state["understanding"];intent=u["intent"];t=_TEXT[u["language"]]
    db,doc=state.get("db") or {},state.get("doc") or {}
    report=state.get("report") or {};usage=dict(state.get("usage",{}))
    if intent in {"HELP","CLARIFICATION","OUT_OF_SCOPE"}:
        key={"HELP":"help","CLARIFICATION":"clarify","OUT_OF_SCOPE":"out"}[intent]
        return {"answer":t[key],"status":"clarification" if key=="clarify" else "ok" if key=="help" else "out_of_scope","usage":usage}
    if intent=="GENERAL_CHAT":
        if re.fullmatch(_GREETING,state["question"],re.I):
            return {"answer":t["greet"],"status":"ok","usage":usage}
        try:
            usage["response_calls"]=1
            body=gateway.chat(task="response",messages=[{"role":"system","content":"Respond briefly to conversation only in the requested language. Do not provide company facts, policy, personal records or SQL. If business data is needed, ask for clarification."},{"role":"user","content":f"Language: {u['language']}\nMessage: {state['question']}"}])
            answer=body["choices"][0]["message"]["content"].strip()
            if answer and len(answer)<=2000:return {"answer":answer,"status":"ok","usage":usage}
        except Exception:pass
        return {"answer":t["greet"],"status":"ok","usage":usage}
    sections=[]
    if intent in {"TEXT_TO_SQL","HYBRID_QUERY","REPORT_GENERATION"}:
        sections.append(_db_answer(db,u["language"],u.get("db_question","")))
    if intent in {"TEXT_TO_DOCUMENTS","HYBRID_QUERY"}:
        sections.append(t["doc"]+": "+(doc["answer"] if doc.get("status")=="ok" else t["unavailable"]))
    comparison=None
    if intent=="HYBRID_QUERY":
        comparison=compare(state)
        if comparison:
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
        else:
            sections.append(t["partial"])
            status="partial" if "ok" in {db.get("status"),doc.get("status")} else "error"
    elif intent=="REPORT_GENERATION":
        sections.append(t["report"] if report.get("status")=="ok" else t["report_error"])
        status="ok" if report.get("status")=="ok" else "partial" if db.get("status")=="ok" else "error"
    elif intent=="TEXT_TO_SQL":status="ok" if db.get("status")=="ok" else db.get("status","error")
    else:status="ok" if doc.get("status")=="ok" else doc.get("status","error")
    return {"answer":"\n\n".join(sections),"status":status,"usage":usage,"comparison":comparison}
