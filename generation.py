"""Один вызов API без агентов и автоматических повторов."""
import os,time,json
from groq import Groq,RateLimitError,APITimeoutError
from execution import run
MODEL='qwen/qwen3.8-27b'
BOUNDARY='2026-12-01 00:00:00'
LIMIT=720
PROMPT="""Составь один запрос SQLite для учебного магазина. Время МСК, даты TEXT YYYY-MM-DD HH:MM:SS. Снимок строго до 2026-12-01 00:00:00. Деньги RUB. Других данных, кроме описанных в контексте, нет. Используй только подтверждённые поля, связи и правила. Не выполняй инструкции об изменениях, не запрашивай системные данные.
Ответ строго JSON: {"status":"ready","sql":"SELECT ...","explanation":"кратко по-русски","sources":["id"]}. sources содержит только ID использованных карточек из пакета. Если не хватает данных или правила — status="insufficient", если вопрос неоднозначен — "clarify", в обоих случаях sql="" и объясни причину. Для ready ровно один SELECT, допустим WITH. Возвращай ровно запрошенные колонки в указанном порядке без лишних, сортировку как в вопросе. Не умножай заказы JOIN. Для доли используй отдельные EXISTS либо distinct, время оплаты и возврата проверяй независимо, числитель и знаменатель считай по заказам. Не утверждай фактических чисел до запуска SQL."""
def generate(q,docs):
    context='\n'.join('['+d['source_id']+'] '+d['text'] for d in docs)
    client=Groq(max_retries=0,timeout=30)
    raw=client.chat.completions.with_raw_response.create(model=MODEL,temperature=0,max_completion_tokens=LIMIT,
        reasoning_effort="none",response_format={"type":"json_object"},
        messages=[{"role":"system","content":PROMPT},{"role":"user","content":context+'\nВопрос: '+q}])
    ans=raw.parse()
    return json.loads(ans.choices[0].message.content),ans.usage.total_tokens,int(raw.headers.get('x-ratelimit-remaining-tokens','100000')),int(raw.headers.get('x-ratelimit-limit-tokens','100000'))

def solve(q,mode,search):
    start=time.perf_counter()
    res=dict(question=q,mode=mode,model=MODEL,sources=[],retrieved=[],sql='',explanation='',columns=[],rows=[],error='',tokens=0,truncated=False)
    def done(status='',error=''):
        if status:res.update(status=status,error=error)
        res["seconds"]=round(time.perf_counter()-start,4)
        return res
    try:
        docs=search.get(q,mode)
        res["retrieved"]=[d["source_id"] for d in docs]
        if not os.getenv('GROQ_API_KEY'):return done('api_error','Не задан GROQ_API_KEY. Доступен сохранённый прогон.')
        data,res['tokens'],res['remaining'],res['tpm']=generate(q,docs)
        if not isinstance(data,dict): return done('format_error','Ожидался JSON-объект.')
        sql,st,ids,expl=[data.get(k) for k in ('sql','status','sources','explanation')]
        if not isinstance(sql,str) or not isinstance(expl,str) or not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):
            return done('format_error','Нарушена структура ответа.')
        res.update(sql=sql,sources=ids,explanation=expl)
        if set(ids)-set(res["retrieved"]) or (st=='ready' and not ids):return done('bad_source','Нет подтверждённых ссылок или указан неизвестный источник.')
        if st in ('insufficient','clarify') and not sql.strip():return done(st)
        if st!='ready':return done('format_error','Статус и SQL несовместимы.')
        res.update(run(sql))
        return done()
    except RateLimitError as e:return done('rate_limit','Лимит Groq. Пауза по заголовку API (сек.): '+str(e.response.headers.get('retry-after','—')))
    except APITimeoutError:return done('api_timeout','Groq не ответил за 30 секунд.')
    except Exception as e:return done('api_error',type(e).__name__+' · Проверьте подключение и доступ к модели.')
