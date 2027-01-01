"""Non-executable semantic scope reconciliation with source-span checks.

The model interprets language; trusted code carries forward explicitly scoped
constraints. Keys are dynamic labels, not a catalog of known questions.
"""
import re
import unicodedata

def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

def sourced(span, text):
    return bool(span.strip()) and normalize(span) in normalize(text)

_NUM = re.compile(r"(?<!\w)\d+(?:[.,]\d+)*(?!\w)")

def grounded_meaning(meaning,evidence):
    # A vocabulary definition or relative-date translation may introduce
    # implementation literals. Preserve the user's exact span rather than
    # passing unsupported literals into V3. The canonical request is still
    # independently checked for invented numbers by NLU.
    if set(_NUM.findall(meaning))-set(_NUM.findall(evidence)):
        return evidence
    return meaning

def reconcile(current, proposed, prior=None):
    """Merge only evidenced deltas. Return a new immutable-by-convention scope.

    Prior verified constraints are kept unless explicitly replaced/removed.
    Evidence establishes provenance, not proof of translation equivalence.
    """
    prior = prior or {}
    population = prior.get("population","")
    if proposed.population:
        if proposed.population != population:
            if not sourced(proposed.population_evidence, current):
                raise ValueError("Unanchored population change")
            population = grounded_meaning(proposed.population,proposed.population_evidence)
    elif proposed.population_evidence:
        raise ValueError("Population evidence without population")
    constraints = {c["key"]:dict(c) for c in prior.get("constraints",[])}
    seen=set()
    replacements={c.key:c for c in proposed.constraints}
    for item in proposed.remove:
        if item.key in seen or item.key not in constraints:
            raise ValueError("Unknown or duplicate removal")
        seen.add(item.key)
        replacement=replacements.get(item.key)
        if replacement is not None:
            # Remove+replace is an atomic update when the replacement has
            # current evidence. The old removal's text adds no authority.
            if not sourced(replacement.evidence,current):
                raise ValueError("Unanchored replacement")
            continue
        if not sourced(item.evidence,current):
            raise ValueError("Unanchored removal")
        del constraints[item.key]
    removed_only=seen-set(replacements)
    seen=set(removed_only)
    for item in proposed.constraints:
        if item.key in seen:
            raise ValueError("Duplicate constraint")
        seen.add(item.key)
        inherited=constraints.get(item.key)
        # Some providers echo an inherited slot rather than returning a pure
        # delta. Accept only an exact semantic/provenance echo without changing
        # the prior value; a changed condition still requires CURRENT evidence.
        if inherited and normalize(item.meaning)==normalize(inherited["meaning"]) and normalize(item.evidence)==normalize(inherited["evidence"]):
            continue
        if not sourced(item.evidence,current):
            raise ValueError("Unanchored constraint")
        constraints[item.key] = dict(item.model_dump(),meaning=grounded_meaning(item.meaning,item.evidence))
    if len(constraints)>16:
        raise ValueError("Excessive scope")
    return {"population":population,"constraints":list(constraints.values())}

def preserve(question, scope):
    """Carry missing scope into the natural-language request, never SQL."""
    parts=[]
    if scope.get("population") and not sourced(scope["population"],question):
        parts.append("Population: "+scope["population"])
    for item in scope.get("constraints",[]):
        if not sourced(item["meaning"],question):
            parts.append(item["meaning"])
    if parts:
        return question.rstrip()+" Retain these scope requirements: "+"; ".join(parts)+"."
    return question
