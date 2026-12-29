"""Reconcile an existing sensitive-column catalog against a local SQL dump.

Only DDL metadata is emitted. INSERT payloads, sample values, host names,
source paths and row counts are not copied. Unclassified added columns
are denied pending owner classification.
"""
from __future__ import annotations
import argparse,json,re
from pathlib import Path

def reconcile(ddl: str, prior: dict) -> dict:
    old={t["name"]:t for t in prior["tables"]}
    tables={}
    for m in re.finditer(r"CREATE TABLE `([^\x60]+)` \(\n(.*?)\n\) ENGINE=",ddl,re.S):
        name,body=m.groups()
        previous=old.get(name,{})
        prev_cols={c["name"]:c for c in previous.get("columns",[])}
        cols=[]
        for c in re.finditer(r"^\s+`([^\x60]+)`\s+(.+?)(?:,)?$",body,re.M):
            cn,definition=c.groups()
            typ=definition.split(" NOT NULL",1)[0].split(" DEFAULT",1)[0].split(" NULL",1)[0]
            before=prev_cols.get(cn)
            sensitivity=before.get("sensitive",{}) if before else {"sensitive":True,"category":"unclassified","handling":"BLOCKED: review before exposure"}
            if name=="assistant_schema_documents":
                sensitivity={"sensitive":True,"category":"internal_metadata","handling":"BLOCKED"}
            # No column defaults / live SQL data / source metadata.
            cols.append({"name":cn,"type":before.get("type",typ) if before else typ,
                         "nullable":"NOT NULL" not in definition,"key":before.get("key") if before else None,
                         "comment":"","sensitive":sensitivity})
        tables[name]={"name":name,"columns":cols,"primary_key":[],"foreign_keys":[],"comment":"","row_count":0}
    for m in re.finditer(r"ALTER TABLE `([^\x60]+)`\s+(.*?);",ddl,re.S):
        name,body=m.groups()
        if name not in tables:continue
        pm=re.search(r"ADD PRIMARY KEY \(([^)]+)\)",body)
        if pm:tables[name]["primary_key"]=re.findall(r"`([^\x60]+)`",pm.group(1))
        for fm in re.finditer(r"ADD CONSTRAINT `([^\x60]+)` FOREIGN KEY \(([^)]+)\) REFERENCES `([^\x60]+)` \(([^)]+)\)",body):
            constraint,local,parent,remote=fm.groups()
            lc=re.findall(r"`([^\x60]+)`",local)
            rc=re.findall(r"`([^\x60]+)`",remote)
            if parent not in tables or len(lc)!=len(rc):raise ValueError("Invalid relationship in source DDL")
            tables[name]["foreign_keys"].append({"constraint":constraint,"columns":[{"column":a,"referenced_table":parent,"referenced_column":b} for a,b in zip(lc,rc)]})
    return {"database":"security_business","table_count":len(tables),
            "foreign_key_count":sum(len(t["foreign_keys"]) for t in tables.values()),
            "schema_only":True,"tables":list(tables.values())}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("dump",type=Path);p.add_argument("prior",type=Path);p.add_argument("output",type=Path)
    a=p.parse_args()
    out=reconcile(a.dump.read_text(encoding="utf-8"),json.loads(a.prior.read_text()))
    a.output.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Schema-only catalog: {out['table_count']} tables, {out['foreign_key_count']} constraints")
