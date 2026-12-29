"""Private, in-memory SQLite shadow of a MariaDB dump for reference SQL smoke checks.

This checks identifier resolution and execution against a portable subset, not
MariaDB compatibility or semantic correctness. No database rows are output.
Only literal INSERT tuples are parsed; SQL from the dump is never executed.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, date
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parent
CATALOG = ROOT.parent / "docs" / "schema_catalog.json"
INSERT = re.compile(r"^INSERT INTO `([A-Za-z0-9_]+)`\s*\(([^)]*)\)\s*VALUES\s*", re.M | re.I)
TOKEN = re.compile(r"\s*(?:('(?:[^'\\]|\\.|'')*')|(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?)|(NULL)|([(),;]))", re.S | re.I)
ESCAPES = {"0":"\0","b":"\b","n":"\n","r":"\r","t":"\t","Z":"\x1a"}
IDENT = re.compile(r"^[a-zA-Z0-9_]+$")


def identifier(value):
    if not IDENT.fullmatch(value):
        raise ValueError("Invalid schema identifier")
    return '"' + value + '"'


def tuples(source, offset):
    """Parse a strictly limited MariaDB VALUES list without executing SQL."""
    row = None
    pos = offset
    expect_value = False
    while match := TOKEN.match(source, pos):
        pos = match.end()
        quoted, number, null, punctuation = match.groups()
        if punctuation == "(" and row is None:
            row=[];expect_value=True
        elif punctuation == ")" and row is not None and not expect_value:
            yield row
            row=None
        elif punctuation == ",":
            if row is not None:
                if expect_value: raise ValueError("Invalid separator")
                expect_value=True
        elif punctuation == ";" and row is None:
            return
        elif row is not None and expect_value:
            if quoted is not None:
                lexical = quoted[1:-1]
                value = re.sub(r"\\(.)|('')",lambda m: ESCAPES.get(m[1],m[1]) if m[1] is not None else "'",lexical,flags=re.S)
            elif number is not None:
                value = float(number) if any(x in number for x in ".eE") else int(number)
            elif null is not None:
                value = None
            else:
                raise ValueError("Unsupported value token")
            row.append(value);expect_value=False
        else:
            raise ValueError("Malformed tuple")
    raise ValueError("Unterminated or unsupported INSERT")


def safe_column(c):
    category=(c.get("sensitive") or {})
    name=c["name"].casefold()
    return not category.get("sensitive") and not any(x in name for x in ("password","token","secret"))


def affinity(col):
    kind=col["type"].casefold()
    if re.match(r"(tinyint|smallint|mediumint|bigint|int|integer|bit|year)",kind):
        return "INTEGER"
    if re.match(r"(decimal|numeric|float|double|real)",kind):
        return "REAL"
    return "TEXT"


def shadow(catalog, dump=None):
    conn=sqlite3.connect(":memory:")
    schema={t["name"]:{c["name"]:c for c in t["columns"] if safe_column(c)} for t in catalog["tables"]
            if t["name"] not in {"assistant_schema_documents","password_reset_tokens","schema_migrations"}}
    for name,columns in schema.items():
        if columns:
            conn.execute("CREATE TABLE "+identifier(name)+" ("+
                         ",".join(identifier(k)+" "+affinity(v) for k,v in columns.items())+")")
    if dump is not None:
        source=dump.read_text(encoding="utf-8-sig")
        for m in INSERT.finditer(source):
            table=m[1]
            if table not in schema:
                continue
            names=[x.strip().strip("`") for x in m[2].split(",")]
            chosen=[(i,c) for i,c in enumerate(names) if c in schema[table]]
            if not chosen:
                continue
            insert="INSERT INTO "+identifier(table)+" ("+",".join(identifier(c) for _,c in chosen)+") VALUES ("+",".join("?" for _ in chosen)+")"
            for row in tuples(source,m.end()):
                if len(row)!=len(names):
                    raise ValueError("INSERT width mismatch")
                conn.execute(insert,[row[i] for i,_ in chosen])
    conn.commit()
    conn.execute("PRAGMA query_only=ON")
    return conn


def mysql_subset(conn):
    def diff(unit,a,b):
        if a is None or b is None:return None
        try:
            seconds=(datetime.fromisoformat(str(b))-datetime.fromisoformat(str(a))).total_seconds()
            return int(seconds/{"MINUTE":60,"DAY":86400,"SECOND":1,"HOUR":3600}[unit.upper()])
        except (ValueError,KeyError):return None
    conn.create_function("TIMESTAMPDIFF",3,diff)
    conn.create_function("YEAR",1,lambda v:int(str(v)[:4]) if v is not None else None)
    conn.create_function("DATE_FORMAT",2,lambda v,f: datetime.fromisoformat(str(v)).strftime(f) if v is not None else None)
    conn.create_function("GREATEST",-1,lambda *x:None if any(v is None for v in x) else max(x))


def translate(sql, as_of):
    sql=re.sub(r"TIMESTAMPDIFF\((MINUTE|DAY|SECOND|HOUR),",r"TIMESTAMPDIFF('\1',",sql,flags=re.I)
    sql=re.sub(r"\bCURRENT_TIMESTAMP\b",f"'{as_of} 00:00:00'",sql,flags=re.I)
    return re.sub(r"\bCURRENT_DATE\b",f"'{as_of}'",sql,flags=re.I)


def run(refs, conn, as_of):
    mysql_subset(conn)
    counts=Counter()
    for i in range(1,101):
        try:
            cur=conn.execute(translate(refs[str(i)]["sql"],as_of))
            cols=[x[0] for x in cur.description]
            if len(cols)!=len(set(cols)):
                raise ValueError("Duplicate result columns")
            cur.fetchall()
            status="executed"
        except (sqlite3.Error,ValueError,KeyError) as exc:
            # Do not print SQL, exception detail or data from the database.
            status="error"
            print(json.dumps({"id":i,"status":status,"error_type":type(exc).__name__}))
        counts[status]+=1
    return dict(counts)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump",type=Path,help="Owner-provided local SQL dump; omit to validate empty schema")
    ap.add_argument("--as-of",type=date.fromisoformat,default=date.today())
    args=ap.parse_args()
    refs=json.loads((ROOT/"reference_draft.json").read_text())
    catalog=json.loads(CATALOG.read_text())
    conn=shadow(catalog,args.dump)
    try: counts=run(refs,conn,args.as_of.isoformat())
    finally:conn.close()
    print(json.dumps({"mode":"private_dump_shadow" if args.dump else "empty_schema","results":counts}))
    return 0 if counts.get("executed")==100 else 1


if __name__=="__main__":
    raise SystemExit(main())
