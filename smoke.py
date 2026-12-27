import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

from benchmark import E, read

os.environ.pop("GROQ_API_KEY", None)
app = AppTest.from_file(
    str(Path(__file__).with_name("app.py")), default_timeout=30
).run()
assert not app.exception
saved = {(r["mode"], r["id"]): r for r in read(E / "dev.json") + read(E / "test.json")}


def submit():
    next(b for b in app.button if b.label == "Выполнить").click().run()
    assert not app.exception
    return app.session_state["result"]


for mode in ["linked", "dense", "bm25"]:
    app.radio[1].set_value(mode).run()
    for key in ["D4", "T20", "T19", "T13"]:
        app.button(key=key).click().run()
        result = submit()
        original = saved[mode, key]
        assert result["rows"] == original["rows"]
        assert result["status"] == original["status"]
        assert result["sql"] == original["sql"]
    print(mode)

app.radio[0].set_value("Эталон").run()
app.button(key="D4").click().run()
assert submit()["rows"] == [[223, 2336, 9.55]]
app.radio[0].set_value("Новый запрос").run()
assert next(b for b in app.button if b.label == "Выполнить").disabled
for table in app.selectbox[0].options:
    app.selectbox[0].select_index(app.selectbox[0].options.index(table)).run()
    assert not app.exception
print("Интерфейс проверен")
