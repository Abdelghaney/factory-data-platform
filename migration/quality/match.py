"""Character edit distance. Scores are similarities, not probabilities."""
from .rules import norm

def distance(a,b):
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        row=[i]
        for j,y in enumerate(b,1):
            row.append(min(prev[j]+1,row[-1]+1,prev[j-1]+(x!=y)))
        prev=row
    return prev[-1]

def rank(city,mapping):
    source=norm(city)
    scores={}
    for (domain,alias),(canonical,state) in mapping.items():
        if domain!='city' or state!='ACTIVE' or not alias:
            continue
        score=1-distance(source,alias)/max(len(source),len(alias))
        scores[canonical]=max(score,scores.get(canonical,0))
    return sorted(scores.items(),key=lambda p:(-p[1],p[0]))[:2]

