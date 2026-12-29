## orders | table | orders | Заказы
orders(order_id, customer_id, created_at, city, channel, coupon_id). Город доставки, дата создания заказа, канал продажи (Сайт, Приложение, Маркетплейс). Включает неоплаченные заказы.
## customers | table | customers | Покупатели
customers(customer_id, registered_at, city, segment, source). Дата регистрации клиента, домашний город, сегмент покупателя, источник привлечения. Связь с orders по customer_id.
## products | table | products | Каталог товаров
products(product_id, sku, name, category_id, supplier_id, price_rub, weight_g). Название товара, артикул, розничная цена и вес в граммах. Поставщик и категория по соответствующим ключам.
## categories | table | categories | Категории товаров
categories(category_id, name, department). Название категории (например Посуда), отдел магазина. Связь с products по category_id.
## suppliers | table | suppliers | Поставщики
suppliers(supplier_id, name, city, lead_days). Название поставщика, город и срок поставки в днях. Связь с products по supplier_id.
## items | table | order_items | Состав заказа
order_items(order_id, product_id, qty, price_rub, discount_rub). Количество штук, цена за единицу и скидка за всю позицию. Стоимость позиции после скидки равна qty * price_rub - discount_rub. Названия товаров в products.
## coupons | table | coupons | Купоны
coupons(coupon_id, code, discount_pct, starts_at, ends_at). Промокод, процент скидки и срок действия. У заказа без купона orders.coupon_id IS NULL.
## payments | table | payments | Оплаты
payments(payment_id, order_id, method, paid_at, amount_rub, status). Способ оплаты, дата платежа, сумма. Успешные платежи имеют status='success', остальные failed или pending. Для оплаченных заказов достаточно одного успеха до среза.
## returns | table | returns | Возвраты
returns(return_id, order_id, reason, completed_at, amount_rub, status). Причина, дата завершения, сумма. Учитывай только завершённые возвраты со status='completed' до среза, если не запрошены pending или rejected.
## warehouses | table | warehouses | Склады
warehouses(warehouse_id, name, city, area_m2). Название склада, город и площадь в квадратных метрах. Связь с shipments по warehouse_id.
## shipments | table | shipments | Доставка заказов
shipments(shipment_id, order_id, warehouse_id, carrier, shipped_at, promised_at, delivered_at). Перевозчик, отгрузка со склада, обещанный срок, фактическое вручение. У недоставленной посылки delivered_at IS NULL. Опоздание при delivered_at > promised_at.
## reviews | table | reviews | Отзывы покупателей
reviews(review_id, order_id, product_id, rating, created_at). Оценка товара от 1 до 5 и дата отзыва. Для связи с позицией заказа используй одновременно order_id и product_id.
## share | metric | orders,payments,returns | Доля оплаченных заказов с возвратом
Процент возвратов за период создания заказов. Знаменатель считает уникальные заказы с успешной оплатой до среза. Числитель считает из них заказы с завершённым возвратом до среза, включая частичный. Проверь события отдельно через EXISTS. Не фильтруй возвраты в WHERE после LEFT JOIN, иначе потеряешь заказы без завершённого возврата. Процент округли до сотых, при нуле в знаменателе верни NULL через NULLIF.
## balance | metric | payments,returns | Деньги после возвратов
Чтобы посчитать остаток после возвратов, сначала сложи успешные платежи и завершённые возвраты отдельно по order_id до среза. Используй два отдельных CTE с SUM или два скалярных подзапроса. Прямой JOIN платежей с возвратами дублирует строки. Вычти вторую сумму из первой. Отсутствие возвратов даёт ноль рублей возврата.
## discount | metric | orders,order_items,coupons | Скидки по промокодам
Для суммы скидок по купонам сложи discount_rub по всем позициям заказов с купоном. Процент уже учтён в скидке каждой позиции.
## late | metric | shipments,warehouses | Просроченные доставки со склада
Доля опозданий среди доставленных посылок считается по дате вручения. Учитывай только полученные до среза посылки. Сравни delivered_at и promised_at.
## assortment | rule | products,categories,suppliers | Ассортимент поставщика
Для названий категорий и поставщиков товаров свяжи каталог с категориями по category_id и с поставщиками по supplier_id.
## rating | rule | reviews,products,categories | Рейтинг категории
Средняя оценка категории считается по отдельным отзывам на товары. Свяжи отзывы с каталогом по product_id и категории с каталогом по category_id.
## audience | rule | customers,orders | Заказы по сегментам клиентов
У покупателя бывает несколько заказов. Считай уникальные customer_id для числа клиентов и order_id для числа заказов. Сегмент и источник хранятся у покупателя.
## basket | rule | orders,order_items,products | Товары в заказах
Для состава заказов по названиям свяжи позиции с заказами по order_id и товарами по product_id. Для рейтинга популярных товаров по количеству заказанных штук группируй по product_id и суммируй qty. Период определяет orders.created_at.
## example_city | example | orders | География продаж
Число разных городов доставки. SELECT count(DISTINCT city) FROM orders
## example_cash | example | payments | Сумма оплат
Поступления по способу оплаты. SELECT method, sum(amount_rub) FROM payments WHERE status='success' AND paid_at<'2026-12-01' GROUP BY method
