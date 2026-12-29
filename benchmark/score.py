"""Read-only challenge scorer. No query rows, SQL, provider secrets or errors
are emitted. Use the same frozen synthetic database for both query paths.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re
import time
from datetime import date

ROOT = Path(__file__).resolve().parent


def atom(value):
    if value is None:
        return ("null", "")
    if isinstance(value, bool):
        return ("bool", str(value))
    if isinstance(value, (int, float, Decimal)):
        d = Decimal(str(value))
        return ("number", str(d.normalize()))
    return ("text", str(value))


def compare(expected, actual, *, ordered=False):
    """Strict full-row comparison including nulls and duplicate rows.
    Columns are compared by position to permit alternative SQL aliases.
    Set ordered=True for questions requiring an ordered result.
    """
    if expected.truncated or actual.truncated:
        return "truncated"
    if len(expected.columns) != len(actual.columns):
        return "column_mismatch"
    if len(set(expected.columns)) != len(expected.columns) or len(set(actual.columns)) != len(actual.columns):
        return "duplicate_columns"
    def matrix(result):
        return [tuple(atom(row[col]) for col in result.columns) for row in result.rows]
    left, right = matrix(expected), matrix(actual)
    return "pass" if (left == right if ordered else Counter(left) == Counter(right)) else "wrong_result"


def read_questions(path):
    lines = re.findall(r"^(\d+)\. (.+)$", path.read_text(encoding="utf-8"), re.M)
    items = {int(i): q for i, q in lines}
    if len(lines) != 100 or set(items) != set(range(1,101)):
        raise ValueError("challenge must contain exactly IDs 1 through 100")
    return items


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True,
                        help="Owner-reviewed JSON object keyed by question ID; each value contains sql and optional ordered.")
    parser.add_argument("--confirm-test-db", action="store_true", required=True)
    parser.add_argument("--language", choices=("english","urdu","roman_urdu","all"), default="english")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    prompts = read_questions(ROOT / "questions.md")
    refs = json.loads(args.reference.read_text())
    variants = json.loads((ROOT / "language_variants.json").read_text())
    cases = []
    if args.language in ("english", "all"):
        cases.extend((i, "english", q) for i,q in prompts.items())
    for i, versions in variants.items():
        for language, q in versions.items():
            if args.language in (language, "all"):
                cases.append((int(i),language,q))
    as_of = args.as_of.isoformat()

    from app.text_to_sql.engine import TextToSQLEngine
    from app.text_to_sql.validator import validate_sql
    from app.execution.service import execute_sql
    from app.database.models import Role
    engine = TextToSQLEngine()
    engine.reference_date = as_of
    counts = Counter()
    for i, language, question in cases:
        ref = refs.get(str(i))
        result = "unscored"
        started = time.monotonic()
        if ref:
            try:
                ref_sql = re.sub(r"\bCURRENT_TIMESTAMP\b", f"'{as_of} 00:00:00'", ref["sql"], flags=re.I)
                ref_sql = re.sub(r"\bCURRENT_DATE\b", f"'{as_of}'", ref_sql, flags=re.I)
                valid = validate_sql(ref_sql, Role.admin, engine.catalog)
                if not valid.ok:
                    result = "invalid_reference"
                else:
                    expected = execute_sql(ref_sql)
                    if expected.truncated:
                        result = "truncated_reference"
                    else:
                        # Give the shape and interpretation, not the SQL or expected rows.
                        contract = ref.get("columns") or expected.columns
                        interpretation = ref.get("interpretation", "")
                        question = (question + "\nReport date: " + as_of +
                                    ". Return these columns in order (IDs rather than names unless specified): " +
                                    ", ".join(contract) + ". " + interpretation)
                        outcome = engine.ask(question, role=Role.admin)
                        if outcome.status != "ok":
                            result = outcome.status
                        elif not outcome.verification.get("verified"):
                            result = "unverified"
                        else:
                            from app.execution.service import ExecutionResult
                            actual = ExecutionResult(rows=outcome.rows, columns=outcome.columns,
                                                     row_count=len(outcome.rows))
                            result = compare(expected, actual, ordered=ref.get("ordered",False))
            except Exception:
                result = "evaluation_error"
        counts[result]+=1
        print(json.dumps({"id":i,"language":language,"status":result,"seconds":round(time.monotonic()-started,2)}),flush=True)
    attempted = len(cases) - counts["unscored"]
    print(json.dumps({"total":len(cases),"outcomes":dict(counts),
                      "passed_of_all":counts["pass"],
                      "attempted":attempted,
                      "attempted_pass_pct":round(100*counts["pass"]/attempted,2) if attempted else None}))
    return 0 if counts["pass"]==len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
