WITH latest AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY updated_at DESC) AS rn
  FROM orders
)
SELECT store, COUNT(*) AS paid_orders, SUM(amount) AS revenue
FROM latest WHERE rn=1 AND state='paid'
GROUP BY store;
