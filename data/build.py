"""Фиксированная синтетическая выборка. Все события известны для проверки среза на 01.12."""
import sqlite3 as db
from pathlib import Path
from datetime import datetime
root=Path(__file__).parent
def date(day):
    if day is None: return None
    if isinstance(day,str):return day
    return f'2026-11-{day:02d} 12:00:00'
def build(path=root/'shop.db'):
    temp=path.with_suffix('.new')
    if temp.exists(): temp.unlink()
    con=db.connect(temp)
    with con:
        con.executescript((root/'schema.sql').read_text())
        cities=['Москва','Казань','Омск','Тула']
        days=['2026-10-31 23:59:59','2026-11-01 00:00:00',2,3,5,7,9,10,12,16,19,21,24,28,'2026-11-30 23:59:59','2026-12-01 00:00:00']
        con.executemany("INSERT INTO orders VALUES(?,?,?)",[(101+i,date(d),cities[i%4]) for i,d in enumerate(days)])
        con.executemany("INSERT INTO products VALUES(?,?,?)",[(1,'Чай','Напитки'),(2,'Кофе','Напитки'),(3,'Кружка','Посуда'),(4,'Чайник','Посуда'),(5,'Блюдце','Посуда')])
        items=[(101,1,1,300),(102,2,2,500),(102,3,1,300),(103,3,2,300),(104,1,1,300),(105,2,1,500),(106,4,1,2100),(107,1,3,300),(108,2,2,500),(109,3,1,300),(110,4,1,2100),(110,1,2,300),(111,3,4,300),(112,2,1,500),(113,2,3,500),(114,3,1,300),(115,1,2,300),(116,2,1,500)]
        con.executemany("INSERT INTO order_items VALUES(?,?,?,?)",items)
        def events(table,rows):
            con.executemany(f'INSERT INTO {table} VALUES(?,?,?,?,?)',[(i,oid,date(d),amt,s) for i,(oid,d,amt,s) in enumerate(rows,1)])
        late='2026-12-01 00:00:00'
        events('payments',[(101,1,300,'success'),(102,1,800,'success'),(102,2,500,'success'),(103,2,600,'success'),(104,None,300,'failed'),(105,6,500,'success'),(106,7,2100,'success'),(107,None,900,'pending'),(108,11,1000,'success'),(109,None,300,'failed'),(109,13,300,'success'),(110,16,2700,'success'),(111,19,1200,'success'),(112,21,500,'success'),(113,25,1500,'success'),(115,late,600,'success'),(116,late,500,'success')])
        events('returns',[(101,2,100,'completed'),(102,4,300,'completed'),(102,6,500,'completed'),(103,None,600,'rejected'),(105,9,500,'completed'),(106,None,100,'pending'),(108,14,400,'completed'),(110,late,500,'completed'),(112,30,250,'completed')])
        assert not con.execute("PRAGMA foreign_key_check").fetchall()
    con.close()
    temp.replace(path)
if __name__=="__main__":build()
