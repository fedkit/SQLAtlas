import argparse
import random
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "shop.db"
CITIES = ["Москва", "Казань", "Омск", "Тула", "Самара", "Уфа", "Пермь", "Тверь"]
CATALOG = [
    ("Напитки", "Продукты", "Чай", "Кофе"),
    ("Посуда", "Дом", "Кружка", "Чайник"),
    ("Текстиль", "Дом", "Плед", "Полотенце"),
    ("Свет", "Дом", "Лампа", "Торшер"),
    ("Спорт", "Досуг", "Мяч", "Коврик"),
    ("Туризм", "Досуг", "Рюкзак", "Термос"),
    ("Бумага", "Офис", "Блокнот", "Альбом"),
    ("Аксессуары", "Офис", "Пенал", "Органайзер"),
]
START = datetime(2026, 1, 1)
END = datetime(2026, 12, 1)


def catalog(db, rng, customers):
    db.executemany(
        "INSERT INTO customers VALUES (?,?,?,?,?)",
        [
            (
                i,
                str(START - timedelta(days=rng.randint(1, 730))),
                rng.choice(CITIES),
                rng.choice(["Новый", "Постоянный", "Премиум"]),
                rng.choice(["Поиск", "Реклама", "Рекомендация"]),
            )
            for i in range(1, customers + 1)
        ],
    )
    for i, city in enumerate(CITIES, 1):
        db.execute(
            "INSERT INTO warehouses VALUES (?,?,?,?)",
            (i, f"Склад {city}", city, rng.randint(8, 40) * 100),
        )
        for j in range(3):
            supplier = i + 8 * j
            db.execute(
                "INSERT INTO suppliers VALUES (?,?,?,?)",
                (supplier, f"Поставка {supplier}", city, rng.randint(1, 14)),
            )
    for i, (name, department, *_) in enumerate(CATALOG, 1):
        db.execute("INSERT INTO categories VALUES (?,?,?)", (i, name, department))
    prices = {}
    for i in range(1, 401):
        category = (i - 1) % 16 // 2 + 1
        name = CATALOG[category - 1][2 + (i - 1) % 2]
        if i > 16:
            name += f" {1 + (i - 1) // 16:02}"
        price = {2: 500, 3: 300}.get(i, rng.randint(10, 450) * 10)
        prices[i] = price
        db.execute(
            "INSERT INTO products VALUES (?,?,?,?,?,?,?)",
            (
                i,
                f"SKU{i:04}",
                name,
                category,
                rng.randint(1, 24),
                price,
                rng.randint(5, 300) * 10,
            ),
        )
    for i in range(1, 12):
        db.execute(
            "INSERT INTO coupons VALUES (?,?,?,?,?)",
            (
                i,
                f"SALE{i:02}",
                5 * (1 + i % 4),
                str(datetime(2026, i, 1)),
                str(datetime(2026, i + 1, 1)),
            ),
        )
    return prices


def control(db):
    db.executescript("""
        INSERT INTO orders VALUES
          (102, 1, '2026-11-01 00:00:00', 'Казань', 'Сайт', NULL),
          (110, 2, '2026-11-28 12:00:00', 'Омск', 'Сайт', NULL),
          (115, 3, '2026-11-30 23:59:59', 'Москва', 'Приложение', NULL);
        INSERT INTO order_items VALUES
          (102, 2, 2, 500, 0), (102, 3, 1, 300, 0), (110, 2, 1, 500, 0), (115, 3, 1, 300, 0);
        INSERT INTO payments VALUES
          (1, 102, 'Карта', '2026-11-01 12:00:00', 800, 'success'),
          (2, 102, 'СБП', '2026-11-02 12:00:00', 500, 'success'),
          (3, 110, 'Карта', '2026-11-28 12:10:00', 500, 'success'),
          (4, 115, 'СБП', '2026-12-01 00:00:00', 300, 'success');
        INSERT INTO returns VALUES
          (1, 102, 'Брак', '2026-11-04 12:00:00', 300, 'completed'),
          (2, 102, 'Отказ', '2026-11-06 12:00:00', 500, 'completed'),
          (3, 110, 'Отказ', '2026-12-01 00:00:00', 500, 'completed');
    """)


def order(db, rng, number, prices, customers):
    created = START + timedelta(seconds=rng.randrange((END - START).days * 86400))
    coupon = created.month if rng.random() < 0.25 else None
    discount = 5 * (1 + coupon % 4) if coupon else 0
    db.execute(
        "INSERT INTO orders VALUES (?,?,?,?,?,?)",
        (
            number,
            rng.randint(1, customers),
            str(created),
            rng.choice(CITIES),
            rng.choice(["Сайт", "Приложение", "Маркетплейс"]),
            coupon,
        ),
    )
    products = rng.sample(range(1, 397), rng.randint(1, 5))
    total = 0
    for product in products:
        qty = rng.randint(1, 4)
        cost = prices[product] * qty
        saving = cost * discount // 100
        total += cost - saving
        db.execute(
            "INSERT INTO order_items VALUES (?,?,?,?,?)",
            (number, product, qty, prices[product], saving),
        )

    method = rng.choice(["Карта", "СБП", "Баллы"])
    if rng.random() < 0.2:
        status = rng.choice(["pending", "failed"])
        db.execute(
            "INSERT INTO payments VALUES (NULL,?,?,NULL,?,?)",
            (number, method, total, status),
        )
        if rng.random() < 0.55:
            return
    paid = created + timedelta(minutes=rng.randint(1, 120))
    parts = [total]
    if rng.random() < 0.15:
        parts = [total // 2, total - total // 2]
    for part in parts:
        db.execute(
            "INSERT INTO payments VALUES (NULL,?,?,?,?,'success')",
            (number, method, str(paid), part),
        )
    shipped = paid + timedelta(hours=rng.randint(1, 24))
    if shipped >= END:
        return
    promised = shipped + timedelta(days=4)
    delivered = shipped + timedelta(hours=rng.randint(12, 132))
    db.execute(
        "INSERT INTO shipments VALUES (NULL,?,?,?,?,?,?)",
        (
            number,
            rng.randint(1, 8),
            rng.choice(["Почта", "Курьер", "Экспресс"]),
            str(shipped),
            str(promised),
            str(delivered) if delivered < END else None,
        ),
    )
    if delivered >= END:
        return
    reviewed = delivered + timedelta(days=rng.randint(1, 12))
    if reviewed < END and rng.random() < 0.35:
        db.execute(
            "INSERT INTO reviews VALUES (NULL,?,?,?,?)",
            (
                number,
                rng.choice(products),
                rng.choice([1, 2, 3, 4, 4, 5, 5, 5]),
                str(reviewed),
            ),
        )
    if rng.random() < 0.18:
        refunds = [total // 2, total - total // 2] if rng.random() < 0.2 else [total]
        for amount in refunds:
            date = delivered + timedelta(days=rng.randint(1, 14))
            status = (
                rng.choice(["completed"] * 8 + ["pending", "rejected"])
                if date < END
                else "pending"
            )
            db.execute(
                "INSERT INTO returns VALUES (NULL,?,?,?,?,?)",
                (
                    number,
                    rng.choice(["Брак", "Отказ", "Ошибка комплектации"]),
                    str(date) if status == "completed" else None,
                    amount,
                    status,
                ),
            )


def build(path=DB, orders=30000, seed=42):
    if orders < 3:
        raise ValueError("Для контрольных заказов нужно хотя бы три записи")
    rng = random.Random(seed)
    customers = max(3, orders // 3)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "shop.db"
        with closing(sqlite3.connect(temp)) as db:
            db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
            prices = catalog(db, rng, customers)
            control(db)
            for number in range(1000, 1000 + orders - 3):
                order(db, rng, number, prices, customers)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            db.commit()
        temp.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=30000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=DB)
    args = parser.parse_args()
    build(args.output, args.orders, args.seed)
