"""Запуск: python benchmark.py dev | test | report. Отдельно от сервера."""
import json,sys,math,statistics,time,hashlib
from retrieval import ROOT,Search,MODES
from generation import solve
from execution import run
E=ROOT/'eval'
def read(p):return json.loads(p.read_text(encoding="utf-8"))
def save(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
def gold(spec):
    if spec is None:return None,None
    if spec.startswith("metric:"):
        period=spec.split(':')[1]
        where={'first':"created_at>='2026-11-01' AND created_at<'2026-11-16'",'kazan':"city='Казань' AND created_at LIKE '2026-11-%'"}.get(period,f"created_at LIKE '{period}-%'")
        spec=f"""WITH pay AS (SELECT order_id FROM orders WHERE {where}
        INTERSECT SELECT order_id FROM payments WHERE status='success' AND paid_at<'2026-12-01'),
        ref AS (SELECT order_id FROM pay INTERSECT SELECT order_id FROM returns
        WHERE status='completed' AND completed_at<'2026-12-01'),
        cnt AS (SELECT (SELECT count(*) FROM ref) AS n,(SELECT count(*) FROM pay) AS d)
        SELECT n,d,round(100.0*n/nullif(d,0),2) FROM cnt"""
    r=run(spec)
    assert r['status'] in ['ok','empty'],r
    return spec,r['rows']
def equal(a,b,ordered):
    if len(a)!=len(b):return False
    def same(x,y):return x==y or (isinstance(x,(int,float)) and isinstance(y,(int,float)) and math.isclose(x,y,abs_tol=1e-6,rel_tol=0))
    left=list(b)
    for row in a:
        for i,other in enumerate(left[:1] if ordered else left):
            if len(row)==len(other) and all(map(same,row,other)):
                left.pop(i)
                break
        else:return False
    return True
def prepare():
    rows=[]
    for id_,cat,q,need,order,spec in read(E/'questions.json'):
        statement,ans=gold(spec)
        rows.append(dict(id=id_,category=cat,q=q,required=need.split(),ordered=bool(order),sql=statement,expected=ans,status="insufficient" if spec is None else "ready"))
    assert [r['expected'] for r in rows if r['id']=='D4']==[[[4,10,40.0]]]
    return rows
def hashes():
    return {f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in ['data/shop.db','corpus/cards.md','eval/questions.json','generation.py','retrieval.py','execution.py','benchmark.py']}
def summary(rows):
    out=[]
    for m in MODES:
        xs=[r for r in rows if r['mode']==m]
        if not xs:continue
        pos=[r for r in xs if r['category']!='missing']
        neg=[r for r in xs if r['category']=='missing']
        out.append(dict(mode=m,n=len(xs),correct=sum(r['correct'] for r in pos),answerable=len(pos),
            hit=sum(r['hit'] for r in pos) if m!='full' else None,refusals=sum(r['correct'] for r in neg),missing=len(neg),
            median_sec=round(statistics.median(r['seconds'] for r in xs),3),tokens=sum(r['tokens'] for r in xs)))
    return out
if __name__=="__main__":
    split=sys.argv[1]
    if split=='report':
        print(summary(read(E/'test.json')))
        sys.exit()
    assert split in ('dev','test')
    data=prepare()
    if split=='dev':
        save(E/'gold.json',data)
        save(E/'freeze.json',hashes())
    else:
        assert data==read(E/'gold.json') and hashes()==read(E/'freeze.json')
    s=Search()
    s.warm()
    dest=E/(split+'.json')
    rows=read(dest) if dest.exists() and '--resume' in sys.argv else []
    for i,question in enumerate(r for r in data if r['id'].lower().startswith(split[0])):
        for m in MODES[i%3:]+MODES[:i%3]:
            if any(r['id']==question['id'] and r['mode']==m for r in rows):continue
            r=solve(question['q'],m,s)
            r.update(id=question['id'],category=question['category'])
            if r['status'] in ['api_error','rate_limit','api_timeout']:
                with (E/'transport.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(r,ensure_ascii=False)+'\n')
                print(r['id'],m,r['status'],r['error'],flush=True)
                sys.exit(2)
            ans=question['expected']
            r['hit']=set(question['required'])<=set(r['retrieved']) if m!='full' and ans!=None else None
            r['correct']=r['status']=='insufficient' if ans is None else r['status'] in ('ok','empty') and not r['truncated'] and equal(r['rows'],ans,question['ordered']) and len(r['columns'])==len(run(question['sql'])['columns'])
            rows.append(r)
            save(dest,rows)
            print(r['id'],m,r['status'],r['correct'],r['hit'],r['tokens'],r['seconds'],flush=True)
            time.sleep(9)
    save(E/(split+'_summary.json'),summary(rows))
    print(summary(rows))
