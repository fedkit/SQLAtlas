"""Единый экран SQLAtlas. Кнопка запуска всегда отделена от выбора примера."""
import json,os,html,time
import streamlit as st
import pandas as pd
import sqlglot
from retrieval import Search,cards,ROOT
from generation import solve
from execution import run

st.set_page_config(page_title="SQLAtlas · Аналитика магазина",page_icon="🔹",layout="wide",initial_sidebar_state="collapsed")
st.markdown("""<style>
.stApp{background:#f5f7fc;color:#102747}
header[data-testid="stHeader"]{background:transparent}
.block-container{max-width:1230px;padding-top:2.5rem;padding-bottom:3rem}
[data-testid="stMainBlockContainer"]{max-width:1230px}
[data-testid="stMetricValue"]{font-weight:650;color:#1243b5}
.stButton button{min-height:44px;font-weight:600}
div[data-testid="stVerticalBlockBorderWrapper"]{background:white}
.hero{font-size:38px;letter-spacing:-1.6px;font-weight:800;line-height:1.2}
.hero span{color:#154cdc}
.ctx{font:600 13px/1.6 system-ui;color:#465977;margin:3px 0 16px}
.label{font-size:12px;letter-spacing:1.3px;font-weight:750;color:#2856b4;margin:0 0 6px}
@media(min-width:950px){.status{text-align:right;margin-top:8px;color:#405675;font-size:15px}}
</style>""",unsafe_allow_html=True)
def load(name):
    p=ROOT/f'eval/{name}.json'
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
@st.cache_resource
def index():return Search()

cases={x[0]:x[2] for x in load("questions")}
labels={"dense":"По смыслу · E5","bm25":"По словам · BM25","full":"Весь корпус"}
demo={"D1":"Заказы ноября","D3":"Оплаченные заказы","D4":"Доля возвратов","T13":"Валовая маржа"}
saved=load('dev')+load('test')
docs={x['source_id']:x for x in cards()}
ss=st.session_state
ss.setdefault("q",cases['D4'])
def choose(key):
    ss.q=cases[key]
    ss.pop('res',None)
def clear():ss.pop('res',None)

left,right=st.columns([1,1])
left.markdown('<div class="hero">SQL<span>Atlas</span></div><div class="ctx">ИНТЕРНЕТ-МАГАЗИН　 /　 SQLite　 /　 ТОЛЬКО ЧТЕНИЕ</div>',unsafe_allow_html=True)
right.markdown('<div class="status">Срез на 30 ноября 2026 года, конец дня по Москве<br>Синтетические данные · 5 таблиц · RUB</div>',unsafe_allow_html=True)
with st.container(border=True):
    modecol,livecol=st.columns([1.2,1])
    mode=modecol.radio("Документы для Qwen",list(labels),format_func=labels.get,horizontal=True,on_change=clear)
    replay=livecol.radio("Способ запуска",["Новый запрос","Сохранённый прогон"],horizontal=True,index=0 if os.getenv('GROQ_API_KEY') else 1,on_change=clear)=="Сохранённый прогон"
    for col,(id_,title) in zip(st.columns(4),demo.items()):
        col.button(title,key=id_,width='stretch',on_click=choose,args=(id_,))
    q=st.text_area("Вопрос аналитика",key="q",height=88,max_chars=850,on_change=clear)
    go,meta=st.columns([1,2.4],vertical_alignment="center")
    submit=go.button("Повторить SQL" if replay else "Выполнить запрос",type="primary",width="stretch",disabled=not q.strip())
    meta.caption("Без API. Доступны точные формулировки из сохранённых экспериментов." if replay else "Qwen 3.8 27B через Groq · один вызов на вопрос. Не вводите конфиденциальные данные.")

if submit:
    if replay:
        r=next((x.copy() for x in saved if x["question"]==q.strip() and x["mode"]==mode),None)
        if r:
            if r["status"] in ("ok","empty"):
                r.update(run(r["sql"]))
            ss.res=r
        else:st.warning("Такого вопроса нет в журнале. Выберите один из четырёх примеров.")
    else:
        with st.spinner("Подбираю документы, запрашиваю SQL и проверяю результат…"):
            ss.res=solve(q.strip(),mode,index())

if 'res' in ss and ss.res['question']==q.strip() and ss.res['mode']==mode:
    r=ss.res
    status=r['status']
    if replay: st.info("Архив ответа Qwen. "+("SQL заново выполнен в SQLite." if status in ('ok','empty') else "Показан сохранённый статус без вызова модели."))
    names={'ok':'Запрос выполнен','empty':'Запрос выполнен, строк нет','insufficient':'Недостаточно данных','clarify':'Нужно уточнение','timeout':'Тайм-аут SQL','blocked':'SQL отклонён','sql_error':'Ошибка SQL','bad_source':'Ошибка ссылки','api_error':'Ошибка API','rate_limit':'Лимит запросов','api_timeout':'Тайм-аут модели','format_error':'Ошибка формата'}
    with st.container(border=True):
        a,b=st.columns([1.5,1],vertical_alignment="center")
        a.subheader(names.get(status,status))
        b.caption(("Время в архиве" if replay else "Время ответа")+f" {r['seconds']:.2f} с　 /　 {r['tokens']} токенов　 /　 {len(r['retrieved'])} ист.")
        if r['error']:st.error(r['error'])
        if status=='ok':
            if len(r["rows"])==1 and len(r["columns"])<=4:
                for col,label,value in zip(st.columns(len(r["columns"])),r["columns"],r["rows"][0]):
                    names_ru={"returned_count":"С возвратом","paid_count":"Оплачено","percentage":"Доля возвратов"}
                    shown="NULL" if value is None else str(value)
                    if label=="percentage" and isinstance(value,(int,float)):shown=f"{value:g}%".replace(".",",")
                    col.metric(names_ru.get(label,label),shown)
            else:
                df=pd.DataFrame(r["rows"],columns=r["columns"])
                if not df.columns.is_unique:df.columns=[str(i+1)+'. '+c for i,c in enumerate(df.columns)]
                st.caption(f"Строк в результате: {len(df)}" + ("+" if r['truncated'] else ""))
                st.dataframe(df,hide_index=True,width='stretch',height=min(280,37*len(df)+42))
            if r['truncated']:st.warning('Показаны только первые 100 строк.')
        if status=='empty':st.info("Нет записей, которые соответствуют условиям фильтра.")
        if r['explanation']:st.write(r['explanation'])
        query,context=st.columns([1.25,1])
        with query:
            if r['sql']:
                st.markdown("**SQL модели**")
                try:pretty=sqlglot.transpile(r['sql'],read='sqlite',write='sqlite',pretty=True)[0]
                except Exception:pretty=r['sql']
                st.code(pretty,language='sql',wrap_lines=True)
                with st.expander("Исходный текст без форматирования"):st.code(r['sql'],language='sql',wrap_lines=True)
            else:st.caption("Запрос к базе не выполнялся.")
        with context:
            st.markdown("**Контекст в порядке выдачи**")
            if status in ("ok","empty"):
                tree=sqlglot.parse_one(r["sql"],read="sqlite")
                aliases={c.alias.lower() for c in tree.find_all(sqlglot.exp.CTE)}
                used={t.name.lower() for t in tree.find_all(sqlglot.exp.Table)}-aliases
                known={d["tables"][0] for d in docs.values() if d['type']=='table' and d['source_id'] in r['retrieved']}
                absent=sorted(used-known)
                if absent:
                    st.caption("В SQL есть таблицы без отдельной карточки в выдаче ("+", ".join(absent)+"). Поля могут встречаться в правилах или примерах. Проверьте раздел «Схема базы и правила магазина».")
                elif used:
                    st.caption("Для всех таблиц запроса в контексте есть отдельные карточки.")
            for n,key in enumerate(r["retrieved"],1):
                d=docs[key]
                with st.expander(f"{n}. {d['title']}"+("  ·  ссылка модели" if key in r['sources'] else "")):
                    st.caption(d["address"]+" / "+d["type"])
                    st.text(d["text"])
        st.download_button("Скачать ответ JSON",json.dumps(r,ensure_ascii=False,indent=2),"answer.json","application/json")
else:
    st.caption('Выберите пример или задайте свой вопрос. В ответе появятся результат, SQL и источники.')

with st.expander("Как проверить расчёт доли возвратов"):
    st.write("В ноябре создано 14 заказов. У 10 есть успешный платёж до 1 декабря. Из них заказы 102, 105, 108 и 112 имеют завершённый возврат. Доля составляет 4 / 10 = 40%.")
    st.write("У заказа 102 две оплаты и два возврата. При соединении всех событий по номеру заказа получаются четыре строки. В расчёте доли этот заказ нужно посчитать один раз.")
    st.code("orders 1 ── N payments\n       1 ── N returns\n       1 ── N order_items N ── 1 products",language=None)
    st.caption("Правило периода действует для отчёта. В базе специально сохранены контрольные события на границе 1 декабря.")
with st.expander("Сравнение на 14 отложенных вопросах"):
    stats=load("test_summary")
    if stats:
        raw=load('test')
        shared=set.intersection(*[{r['id'] for r in raw if r['mode']==m and r['tokens']>0} for m in labels])
        usage={m:sum(r['tokens'] for r in raw if r['mode']==m and r['id'] in shared) for m in labels}
        st.table(pd.DataFrame([{'Контекст':labels[t['mode']],'Результат SQL':f"{t['correct']} / 12",
                'Все источники в топ-5':(f"{t['hit']} / 12" if t['hit'] is not None else 'Без поиска'),
                'Верные отказы':f"{t['refusals']} / 2",'Медиана, с':round(t['median_sec'],2),'Токены':usage[t['mode']]} for t in stats]))
        st.caption("Сравнение зафиксированного прогона. Учитываем повторы строк и порядок, когда его требует вопрос.")
        st.caption(f"Расход токенов сопоставлен на {len(shared)} общих вопросах с известным расходом во всех режимах. Ошибки API учитываются в точности и задержке.")
    else:st.caption("Сводка появится после завершения эксперимента.")
with st.expander("Схема базы и правила магазина"):
    st.code((ROOT/'data/schema.sql').read_text(),language="sql",wrap_lines=True)
    for d in docs.values():st.markdown("**"+d['title']+"**");st.text(d['text'])
