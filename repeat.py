"""Новая оценка в runs/, без записи поверх контрольной выборки проекта."""
import argparse, json, os, time, datetime
from benchmark import E, ROOT, prepare, hashes, save, summary, read, equal, run, solve, Search, MODES

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume",help="Имя папки запуска в runs, например 20261228-153000")
    parser.add_argument("--gap",type=int,default=16,help="Минимальная пауза между вызовами в секундах")
    args=parser.parse_args()
    if not os.getenv('GROQ_API_KEY'):
        parser.error('Для новых запросов задайте GROQ_API_KEY. Для офлайн-сверки используйте verify.py.')
    qset=prepare()
    assert qset==read(E/'gold.json') and hashes()==read(E/'freeze.json'), "Снимок эксперимента изменился"
    name=args.resume or datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    datetime.datetime.strptime(name,'%Y%m%d-%H%M%S')
    out=ROOT/'runs'/name
    if args.resume:
        assert (out/'freeze.json').exists() and read(out/'freeze.json')==hashes()
    else:
        out.mkdir(parents=True,exist_ok=False)
        save(out/'freeze.json',hashes())
    print(out,flush=True)
    s=Search()
    s.warm()
    for split in ['dev','test']:
        path=out/(split+'.json')
        rows=read(path) if path.exists() else []
        for i,q in enumerate(r for r in qset if r['id'].lower().startswith(split[0])):
            for m in MODES[i%3:]+MODES[:i%3]:
                if any(r['id']==q['id'] and r['mode']==m for r in rows):continue
                r=solve(q['q'],m,s)
                r.update(id=q['id'],category=q['category'])
                if r['status'] in {'rate_limit','api_error','api_timeout'}:
                    with (out/'transport.jsonl').open('a',encoding='utf-8') as f:
                        f.write(json.dumps(r,ensure_ascii=False)+'\n')
                    if r['status']=='rate_limit':
                        print(r['error'], 'После паузы продолжите вручную с --resume',name)
                        return 2
                ans=q['expected']
                r['hit']=set(q['required'])<=set(r['retrieved']) if m!='full' and ans is not None else None
                r['correct']=r['status']=='insufficient' if ans is None else (
                    r['status'] in ('ok','empty') and not r['truncated']
                    and equal(r['rows'],ans,q['ordered'])
                    and len(r['columns'])==len(run(q['sql'])['columns']))
                rows.append(r)
                save(path,rows)
                print(q['id'],m,r['status'],r['correct'],flush=True)
                time.sleep(max(args.gap,0))
        metrics=summary(rows)
        save(out/(split+'_summary.json'),metrics)
        print(metrics)
    return 0
if __name__=='__main__':raise SystemExit(main())
