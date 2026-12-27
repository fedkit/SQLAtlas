PRAGMA foreign_keys = ON;

CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    registered_at TEXT NOT NULL,
    city TEXT NOT NULL,
    segment TEXT NOT NULL,
    source TEXT NOT NULL
);

CREATE TABLE suppliers (
    supplier_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    city TEXT NOT NULL,
    lead_days INTEGER NOT NULL CHECK (lead_days > 0)
);

CREATE TABLE categories (
    category_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    department TEXT NOT NULL
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    sku TEXT UNIQUE NOT NULL,
    name TEXT UNIQUE NOT NULL,
    category_id INTEGER NOT NULL REFERENCES categories,
    supplier_id INTEGER NOT NULL REFERENCES suppliers,
    price_rub INTEGER NOT NULL CHECK (price_rub > 0),
    weight_g INTEGER NOT NULL CHECK (weight_g > 0)
);

CREATE TABLE coupons (
    coupon_id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    discount_pct INTEGER NOT NULL CHECK (discount_pct BETWEEN 1 AND 99),
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL CHECK (ends_at > starts_at)
);

CREATE TABLE orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers,
    created_at TEXT NOT NULL,
    city TEXT NOT NULL,
    channel TEXT NOT NULL,
    coupon_id INTEGER REFERENCES coupons
);

CREATE TABLE order_items (
    order_id INTEGER NOT NULL REFERENCES orders,
    product_id INTEGER NOT NULL REFERENCES products,
    qty INTEGER NOT NULL CHECK (qty > 0),
    price_rub INTEGER NOT NULL CHECK (price_rub > 0),
    discount_rub INTEGER NOT NULL CHECK (discount_rub BETWEEN 0 AND qty * price_rub),
    PRIMARY KEY (order_id, product_id)
);

CREATE TABLE payments (
    payment_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders,
    method TEXT NOT NULL,
    paid_at TEXT,
    amount_rub INTEGER NOT NULL CHECK (amount_rub > 0),
    status TEXT NOT NULL CHECK (status IN ('success','failed','pending')),
    CHECK ((status = 'success') = (paid_at IS NOT NULL))
);

CREATE TABLE returns (
    return_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders,
    reason TEXT NOT NULL,
    completed_at TEXT,
    amount_rub INTEGER NOT NULL CHECK (amount_rub > 0),
    status TEXT NOT NULL CHECK (status IN ('completed','pending','rejected')),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

CREATE TABLE warehouses (
    warehouse_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    city TEXT NOT NULL,
    area_m2 INTEGER NOT NULL CHECK (area_m2 > 0)
);

CREATE TABLE shipments (
    shipment_id INTEGER PRIMARY KEY,
    order_id INTEGER UNIQUE NOT NULL REFERENCES orders,
    warehouse_id INTEGER NOT NULL REFERENCES warehouses,
    carrier TEXT NOT NULL,
    shipped_at TEXT NOT NULL,
    promised_at TEXT NOT NULL,
    delivered_at TEXT,
    CHECK (delivered_at >= shipped_at)
);

CREATE TABLE reviews (
    review_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    created_at TEXT NOT NULL,
    UNIQUE (order_id, product_id),
    FOREIGN KEY (order_id, product_id) REFERENCES order_items
);

CREATE INDEX orders_date ON orders(created_at, city);
CREATE INDEX orders_customer ON orders(customer_id);
CREATE INDEX items_product ON order_items(product_id);
CREATE INDEX payment_order ON payments(order_id, status, paid_at);
CREATE INDEX return_order ON returns(order_id, status, completed_at);
CREATE INDEX shipment_warehouse ON shipments(warehouse_id);
CREATE INDEX review_product ON reviews(product_id);
