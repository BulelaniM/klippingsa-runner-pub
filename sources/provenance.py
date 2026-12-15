"""Deterministic dependency graph. Root count is an upper bound, never proof."""
import hashlib
import re
from .core import canonical_url,epoch

ATTRIBUTION=r'(?:according to|reported by|reports? from|told|citing|statement (?:by|from)|courtesy of)\s+(?:the\s+)?'
UPSTREAM={'saps','south african police service','reuters','sapa','ana','associated press','afp','npa','siu'}

def words(text):return re.findall(r'\w+',str(text).casefold())
def shingles(text,n=5):
    tokens=words(text);return {' '.join(tokens[i:i+n]) for i in range(max(0,len(tokens)-n+1))}
def signature(text):return sorted(hashlib.sha256(s.encode()).hexdigest()[:16] for s in shingles(text))
def quotes(text):
    return [q for q in re.findall(r'["“](.*?)["”]',str(text),re.S) if len(words(q))>=12]

def build_graph(sources):
    nodes={};edges=[]
    for i,source in enumerate(sources):
        identity=source.get('source_id') or 'R'+str(i+1)
        text=source.get('article_excerpt') or source.get('body') or source.get('snippet','')
        links=[]
        for link in source.get('outbound_links',[]):
            try:links.append(canonical_url(link))
            except ValueError:continue
        entities=set(str(x).casefold() for x in source.get('cited_entities',[]))
        for name in UPSTREAM:
            if re.search(ATTRIBUTION+re.escape(name)+r'\b',text,re.I):entities.add(name)
        nodes[identity]={'id':identity,'canonical_url':canonical_url(source.get('url') or source['canonical_url']),
            'outlet':source.get('outlet',''),'publish_time':source.get('published_at'),
            'cited_entities':sorted(entities),'outbound_links':sorted(set(links)),
            'quote_fingerprints':signature(' '.join(quotes(text))), 'near_duplicate_signature':signature(text),
            'body_verified':source.get('verified_article_body') is True,'upstream':False,'_text':text}
    originals=list(nodes.values())
    def edge(b,a,why):
        if a!=b and not any(e['from']==b and e['to']==a for e in edges):edges.append({'from':b,'to':a,'reason':why})
    for b in originals:
        for entity in b['cited_entities']:
            if entity in UPSTREAM or any(x in entity for x in ('statement','exhibit','commission','court')):
                uid='upstream:'+hashlib.sha256(entity.encode()).hexdigest()[:14]
                nodes.setdefault(uid,{'id':uid,'canonical_url':None,'outlet':entity,'publish_time':None,
                    'cited_entities':[],'outbound_links':[],'quote_fingerprints':[],
                    'near_duplicate_signature':[],'body_verified':False,'upstream':True})
                edge(b['id'],uid,'SHARED_CREDITED_UPSTREAM')
        for a in originals:
            if a['id']==b['id']:continue
            if a['canonical_url'] in b['outbound_links']:edge(b['id'],a['id'],'OUTBOUND_LINK')
            outlet=a['outlet'].strip()
            if outlet and re.search(ATTRIBUTION+re.escape(outlet)+r'\b',b['_text'],re.I):edge(b['id'],a['id'],'NAMED_ATTRIBUTION')
            # Quote/copy edges point backward in time (stable ID breaks timestamp ties).
            ta,tb=epoch(a['publish_time']),epoch(b['publish_time'])
            earlier=(ta is not None and tb is not None and (ta,a['id'])<(tb,b['id']))
            if not earlier:continue
            qa,qb=set(a['quote_fingerprints']),set(b['quote_fingerprints'])
            if qa & qb:edge(b['id'],a['id'],'LONG_VERBATIM_QUOTE')
            sa,sb=set(a['near_duplicate_signature']),set(b['near_duplicate_signature'])
            if len(sa & sb)>=4 and len(sa & sb)/max(1,len(sa | sb))>=.65:
                edge(b['id'],a['id'],'LATER_NEAR_DUPLICATE')
    # Tarjan SCCs treat mutual citations as one dependency group, without recursion cycles.
    adj={n:sorted(e['to'] for e in edges if e['from']==n) for n in nodes}
    index={};low={};stack=[];active=set();components=[]
    def visit(n):
        index[n]=low[n]=len(index);stack.append(n);active.add(n)
        for m in adj[n]:
            if m not in index:visit(m);low[n]=min(low[n],low[m])
            elif m in active:low[n]=min(low[n],index[m])
        if low[n]==index[n]:
            group=[]
            while True:
                m=stack.pop();active.remove(m);group.append(m)
                if m==n:break
            components.append(sorted(group))
    for n in sorted(nodes):
        if n not in index:visit(n)
    comp={n:i for i,g in enumerate(components) for n in g}
    roots=[g for i,g in enumerate(components) if not any(comp[e['from']]==i and comp[e['to']]!=i for e in edges)]
    for n in nodes.values():n.pop('_text',None)
    return {'nodes':list(nodes.values()),'edges':edges,'root_groups':roots,'independent_root_count':len(roots),
        'confidence':'MEDIUM' if originals and all(n['body_verified'] for n in originals) else 'LOW',
        'count_is_upper_bound':True,'explanation':'Distinct detected dependency roots; undetected copying may inflate this count. It does not establish truth.'}

def claim_independence(dossier,graph):
    nodes={n['id']:n for n in graph.get('nodes',[])};adj={n:[] for n in nodes}
    for e in graph.get('edges',[]):adj[e['from']].append(e['to'])
    root_ids={n:i for i,g in enumerate(graph.get('root_groups',[])) for n in g}
    def roots(n,seen=None):
        seen=set() if seen is None else seen
        if n in seen:return set()
        seen.add(n);result={root_ids[n]} if n in root_ids else set()
        for m in adj.get(n,[]):result|=roots(m,seen)
        return result
    explanations=[]
    for claim in dossier.get('claims',[]):
        ids=claim.get('supporting_evidence_ids') or claim.get('source_ids',[])
        detected=set().union(*(roots(s) for s in ids)) if ids else set()
        explanations.append({'claim_id':claim['claim_id'],'detected_root_upper_bound':len(detected),
            'structurally_independent_support':len(detected)>=2 and all(nodes.get(s,{}).get('body_verified') for s in ids)})
    value=bool(explanations) and graph.get('confidence')=='MEDIUM' and all(e['structurally_independent_support'] for e in explanations)
    return value,{'claims':explanations,'explanation':'Computed source-dependency check only. Undetected syndication remains possible; this is not a truth finding.'}
