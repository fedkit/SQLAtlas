"""Независимая сверка контрольной метрики и сохранённых прогонов без сети."""
import json,sqlite3,tempfile
from pathlib import Path
from benchmark import prepare,hashes,read,summary,equal,E
from execution import run,DB
from data.build import build
from retrieval import cards
def verify():
    snapshot=read(E/'freeze.json')
    assert all(v==snapshot[k] for k,v in hashes().items() if k!='data/shop.db')
    with tempfile.TemporaryDirectory() as t:
        copy=Path(t)/'again.db'
        build(copy)
        with sqlite3.connect(copy) as a,sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True) as db:
            assert list(a.iterdump())==list(db.iterdump())
            cut='2026-12-01 00:00:00'
            created={i for i,d,_ in db.execute('select * from orders') if d.startswith('2026-11')}
            paid=created & {i for _,i,d,amt,s in db.execute('select * from payments') if s=='success' and d<cut}
            returned=paid & {i for _,i,d,amt,s in db.execute('select * from returns') if s=='completed' and d<cut}
            assert len(created)==14 and len(paid)==10 and returned=={102,105,108,112}
            print("Independent check:",sorted(paid),sorted(returned),100*len(returned)/len(paid))
        a.close(); db.close()
    assert run("select * from orders limit 0")['status']=='empty'
    assert run("select order_id from orders; select * from payments")['status']=='blocked'
    assert run("drop table orders")['status']=='blocked'
    assert run("select * from elsewhere")['status']=='blocked'
    assert run("select missing_col from orders")['status']=='sql_error'
    assert run("select * from orders",limit=3)['truncated']
    assert run("select count(*) from orders a, orders b, orders c, orders d",timeout=0)['status']=='timeout'
    assert equal([[2],[1],[2]],[[2],[2],[1]],False)
    assert not equal([[2],[1]],[[1],[2]],True)
    assert not equal([[2],[2]],[[2],[1]],False)
    assert equal([[1.0000001]],[[1]],True)
    questions=prepare()
    assert questions==read(E/'gold.json')
    mapping={q['id']:q for q in questions}
    for split,n in [('dev',12),('test',42)]:
        records=read(E/(split+'.json'))
        assert len({(r['mode'],r['id']) for r in records})==len(records)==n
        for r in records:
            q=mapping[r['id']]
            assert set(r['sources'])<=set(r['retrieved'])<=set(x['source_id'] for x in cards())
            if r['status'] in ('ok','empty'):
                out=run(r['sql'])
                assert out['rows']==r['rows'] and out['columns']==r['columns']
            if q['expected'] is None:
                assert r['correct']==(r['status']=='insufficient')
            elif r['status'] in ('ok','empty'):
                assert r['correct']==(equal(out['rows'],q['expected'],q['ordered']) and len(out['columns'])==len(run(q['sql'])['columns']))
            else: assert not r['correct']
        assert summary(records)==read(E/(split+'_summary.json'))
        print(split,n,'records OK')
if __name__=='__main__':verify()
