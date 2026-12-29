"""Conservative citation and numeric grounding checks.

These checks reject unsupported citation indices and newly introduced numbers.
They do not prove semantic entailment; that requires reviewed QA benchmarks.
"""
from __future__ import annotations
import re

MARKER = re.compile(r"\[(\d+)\]")
NUMBER = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def numbers(text: str) -> set[str]:
    values=set()
    for value in NUMBER.findall(text or ""):
        value=value.replace(",","").lstrip("+")
        if "." in value:
            value=value.rstrip("0").rstrip(".")
        values.add(value)
    return values


def evidence_check(answer: str, chunks: list[dict], *, extra_numbers: set[str] | None=None):
    if not answer.strip():
        return False, [], {"empty answer"}
    indices=sorted({int(x) for x in MARKER.findall(answer)})
    if chunks and not indices:
        return False, [], {"missing document citation"}
    if any(i<1 or i>len(chunks) for i in indices):
        return False, [], {"invalid document citation"}
    supported=set(extra_numbers or ())
    for index in indices:
        supported.update(numbers(chunks[index-1].get("text") or ""))
    extra=numbers(MARKER.sub("",answer))-supported
    return not extra, indices, extra
