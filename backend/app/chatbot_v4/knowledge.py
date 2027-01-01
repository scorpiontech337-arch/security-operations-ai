"""Read-only vocabulary from the existing approved/provisional semantic registry.

No reference answers, sample SQL, rows or credential data are exposed to NLU.
V3 keeps its independent schema linker, authorization and planner.
"""
import re
from app.database.models import Role
from app.schema_catalog.service import load_catalog
from app.semantic_layer.definitions import DEFINITIONS, CONFIRMED
from app.text_to_sql.metrics import METRICS

def vocabulary(role):
    if role is None:
        return {}
    try:
        role=Role(role)
        catalog=load_catalog()
        allowed={t for t in catalog.table_names() if catalog.role_can_access_table(role,t)}
        visible={t:{c.name for c in catalog.visible_columns(role,t)} for t in allowed}
        def allowed_text(text):
            tokens=set(re.findall(r"[a-zA-Z_][a-zA-Z_0-9]*",text))
            if (tokens & set(catalog.table_names()))-allowed:
                return False
            return all(t in visible and c in visible[t] for t,c in re.findall(r"\b([a-z_][a-z_0-9]*)\.([a-z_][a-z_0-9]*)\b",text) if t in catalog.tables)
        terms=[]
        for entry in DEFINITIONS:
            if not allowed_text(entry.get("definition","")+" "+entry.get("sql_hint","")):
                continue
            # Inferred fixture facts must never be treated as approved business rules.
            item={"term":entry["term"],"aliases":entry.get("aliases",[]),"provenance":entry["provenance"]}
            if entry["provenance"]==CONFIRMED:
                item["meaning"]=entry["definition"]
            terms.append(item)
        metrics=[]
        for key,m in METRICS.items():
            tables={m.fact}|{x for route in m.routes for x in (route[0],route[2])}
            if tables<=allowed and allowed_text(" ".join([m.expression,*m.conditions,*m.keys.values()])):
                metrics.append({"term":key.replace("_"," "),"description":m.description,"provenance":"PROVISIONAL_METRIC"})
        return {"definitions":terms,"metrics":metrics}
    except (ValueError,OSError,KeyError):
        return {}
