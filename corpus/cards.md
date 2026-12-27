## orders | table | orders | Заказы
Номера заказов, созданных за период. Заказ, город и дата создания. orders(order_id PK, created_at TEXT, city TEXT). Одна строка на заказ, включая неоплаченные. У заказа может быть много позиций, платежей и возвратов, все через order_id.
## payments | table | payments,orders | Платежи
Оплаты заказов. Успешные платежи, оплаченные заказы, отбор по дате оплаты. payments(payment_id PK, order_id FK→orders.order_id, paid_at TEXT, amount_rub INTEGER, status TEXT). Одна попытка на строку. Успешный платёж — success, отклонённый — failed, ожидающий — pending. Момент оплаты paid_at для успеха. Возможны несколько оплат.
## returns | table | returns,orders | Возвраты
Возвраты заказов. Какие заказы имели возврат, сумма возвращённых денег. returns(return_id PK, order_id FK→orders.order_id, completed_at TEXT, amount_rub INTEGER, status TEXT). Одна операция на строку. Завершённый возврат completed, отклонённый rejected, ожидающий pending. Возможны частичные и повторные возвраты.
## products | table | products | Каталог
Товары и категории. products(product_id PK, name TEXT, category TEXT). Одна строка на товар. Товар может отсутствовать в продажах. Связь с позициями по product_id.
## items | table | order_items,products,orders | Позиции
Состав заказа, товары и количество. order_items(order_id FK→orders.order_id, product_id FK→products.product_id, qty INTEGER, price_rub INTEGER). Строка на пару заказ–товар. Стоимость позиции qty * price_rub. Названия и категории в products.
## share | metric | orders,payments,returns | Доля оплаченных заказов с возвратом
Процент заказов с завершённым возвратом среди оплаченных. Период по orders.created_at. Знаменатель — уникальные order_id с хотя бы одной успешной оплатой до границы снимка. Числитель — из них с хотя бы одним завершённым возвратом до этой же границы. Не ограничивай даты событий снизу. EXISTS или COUNT(DISTINCT ...). Доля в процентах round(100.0 * числитель / NULLIF(знаменатель,0),2), при нуле NULL.
## bounds | rule | orders,payments,returns | Границы дат
Период создания заказов включает начало и исключает начало следующего периода. Снимок ограничивает также время успешного платежа и завершения возврата. Сравнивай значения TEXT в ISO-формате.
## group | rule | payments,returns | Повторы сумм
Платежи и возвраты могут давать несколько строк на заказ. При подсчёте сумм сначала агрегируй каждую таблицу операций отдельно по order_id. Суммы в целых рублях.
## example_city | example | orders | Пример группировки
Сколько разных городов в октябре? SELECT count(DISTINCT city) FROM orders WHERE created_at >= '2026-10-01' AND created_at < '2026-11-01'
## example_catalog | example | products | Пример фильтра
Поиск по началу названия товара. SELECT name FROM products WHERE name LIKE 'Т%' ORDER BY name
## example_cash | example | payments | Пример суммы
Объём принятых платежей до начала осени. SELECT sum(amount_rub) FROM payments WHERE status='success' AND paid_at<'2026-09-01'

