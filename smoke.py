import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

from benchmark import E, read

os.environ.pop("GROQ_API_KEY", None)
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
app = AppTest.from_file(
    str(Path(__file__).with_name("app.py")), default_timeout=30
).run()
assert not app.exception
saved = {(r["mode"], r["id"]): r for r in read(E / "dev.json") + read(E / "test.json")}
demo = read(E / "demo.json")
questions = read(E / "gold.json")


def submit():
    next(b for b in app.button if b.label == "Выполнить").click().run()
    assert not app.exception
    result = app.session_state["result"]
    if result["sql"]:
        assert app.code[-1].value == result["sql"]
    if result["status"] == "ok":
        assert app.table or app.dataframe
    return result


for entry in [demo, saved["linked", "D4"], saved["linked", "T13"]]:
    app.button(key=entry["id"]).click().run()
    assert app.selectbox[0].value == entry["question"]
    assert submit()["status"] == entry["status"]

for mode in ["linked", "dense", "bm25"]:
    app.radio[2].set_value(mode).run()
    records = [r for (m, _), r in saved.items() if m == mode]
    if mode == "linked":
        records.append(demo)
    assert app.selectbox[0].options == [r["question"] for r in records]
    for original in records:
        app.selectbox[0].set_value(original["question"]).run()
        result = submit()
        for field in ("rows", "status", "sql"):
            assert result[field] == original[field]
    print(mode, len(records))

app.radio[1].set_value("Эталон").run()
for case in questions:
    app.selectbox[0].set_value(case["q"]).run()
    result = submit()
    assert result["sql"] == case["sql"]
    if case["sql"]:
        assert result["rows"] == case["expected"]
    else:
        assert not app.code
print("Эталон", len(questions))

app.radio[1].set_value("Новый запрос").run()
assert next(b for b in app.button if b.label == "Выполнить").disabled
app.radio[0].set_value("Таблицы").run()
for table in app.selectbox[0].options:
    app.selectbox[0].select_index(app.selectbox[0].options.index(table)).run()
    assert not app.exception
    assert "ORDER BY rowid" in app.code[-1].value
app.radio[0].set_value("Эксперимент").run()
assert not app.exception and len(app.table) == 4
assert list(app.table[2].value["Все три формулировки"]) == [
    "16 из 20",
    "7 из 20",
    "10 из 20",
    "1 из 20",
]
assert all(app.table[3].value["С сортировкой"] <= app.table[3].value["Все четыре базы"])
for k in (3, 5, 10, 20):
    app.radio[-1].set_value(k).run()
    assert f"Recall@{k}" in app.table[0].value.columns
    assert len(app.table[0].value) == 4
app.slider[0].set_value(2.0).run()
app.slider[1].set_value(0.0).run()
assert not app.exception
for key in ["D4", "T20", "T19", "T13"]:
    app.button(key=key).click().run()
    assert app.radio[0].value == "Вопросы"
    assert app.text_area[0].value == next(r["q"] for r in questions if r["id"] == key)
    assert not app.exception
print("Интерфейс проверен")
