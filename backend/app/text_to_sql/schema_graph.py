"""Dependency-free schema selection primitives for the V2 planner."""
from __future__ import annotations
from collections import deque
import re

_WORD=re.compile(r"[^\W_]+",re.UNICODE)
STOP={"a","an","the","to","of","for","by","at","from","and","or","with","without","is","are","show","give","list","how","many","each","every","all","total","number","count","name","names"}

def tokens(value: str) -> set[str]:
    result=set()
    for word in _WORD.findall(value.casefold()):
        if word in STOP:continue
        result.add(word)
        if len(word)>4 and word.endswith("ies"):
            result.add(word[:-3]+"y")
        elif len(word)>3 and word.endswith("s") and not word.endswith("ss"):
            result.add(word[:-1])
        elif len(word)>2:
            result.add(word+"s")
    return result

def shortest_path(neighbours, start, goal, permitted):
    if start not in permitted or goal not in permitted:return None
    q=deque([(start,)])
    seen={start}
    while q:
        path=q.popleft()
        if path[-1]==goal:return list(path)
        for nxt in sorted(set(neighbours(path[-1])) & permitted):
            if nxt not in seen:
                seen.add(nxt);q.append(path+(nxt,))
    return None

def expand_graph(seeds, scores, neighbours, permitted, budget):
    """Never slice through a joining path; keep disconnected seeds explicit."""
    if budget<1:return []
    out=[]
    for seed in seeds:
        if seed not in permitted or seed in out:continue
        if not out:
            out.append(seed);continue
        paths=[p for base in out if (p:=shortest_path(neighbours,base,seed,permitted))]
        paths.sort(key=lambda p:(len([x for x in p if x not in out]),len(p),tuple(p)))
        additions=[x for x in paths[0] if x not in out] if paths else [seed]
        if len(out)+len(additions)<=budget:out.extend(additions)
    for base in tuple(out):
        for nb in sorted(set(neighbours(base)) & permitted,key=lambda t:(-scores.get(t,0),t)):
            if scores.get(nb,0)>=3 and nb not in out and len(out)<budget:out.append(nb)
    return out

def schema_budget(question, strong_seed_count):
    q=question.casefold()
    complexity=strong_seed_count>=6 or sum(q.count(x) for x in (","," and "," per "," for each "," compare "," rank "," across "," overlap "))>=3
    return 24 if complexity else 8
