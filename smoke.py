"""Проверка интерфейса и четырёх сценариев в режиме без ключа и сети."""
import os
os.environ.pop('GROQ_API_KEY',None)
from pathlib import Path
from streamlit.testing.v1 import AppTest
app=AppTest.from_file(str(Path(__file__).with_name('app.py')),default_timeout=30).run()
assert not app.exception
for key,n in [('D1',14),('D3',10),('D4',1),('T13',0)]:
    app.button(key=key).click().run()
    next(b for b in app.button if b.label=='Повторить SQL').click().run()
    assert not app.exception
    res=app.session_state['res']
    assert res['id']==key and len(res['rows'])==n
    if key=='D4':
        assert res['rows']==[[4,10,40.0]]
        assert any('orders, payments' in c.value for c in app.caption)
    if key=='T13':assert res['status']=='insufficient' and not res['sql']
    print(key,res['status'],n)
