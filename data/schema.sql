PRAGMA foreign_keys=ON;
CREATE TABLE orders(order_id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, city TEXT NOT NULL);
CREATE TABLE products(product_id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, category TEXT NOT NULL);
CREATE TABLE order_items(order_id INTEGER REFERENCES orders, product_id INTEGER REFERENCES products, qty INTEGER NOT NULL CHECK(qty>0), price_rub INTEGER NOT NULL, PRIMARY KEY(order_id, product_id));
CREATE TABLE payments(payment_id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL REFERENCES orders,paid_at TEXT, amount_rub INTEGER NOT NULL,status TEXT CHECK(status IN ('success','failed','pending')));
CREATE TABLE returns(return_id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL REFERENCES orders,completed_at TEXT,amount_rub INTEGER NOT NULL, status TEXT CHECK(status IN ('completed','pending','rejected')));
