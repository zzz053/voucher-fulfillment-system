-- Read-only inspection. Execute against the explicitly selected existing business database.
SELECT DATABASE() AS selected_database;
SELECT version,description,success FROM flyway_schema_history ORDER BY installed_rank;
SELECT v.id,v.title,v.pay_value,v.status,s.stock,s.begin_time,s.end_time,
       a.total_stock,a.has_published
FROM tb_voucher v JOIN tb_seckill_voucher s ON s.voucher_id=v.id
LEFT JOIN tb_seckill_activity a ON a.voucher_id=v.id
ORDER BY v.id;
SELECT state,COUNT(*) AS requests FROM tb_seckill_reservation GROUP BY state;
SELECT kind,state,COUNT(*) AS tasks FROM tb_business_outbox GROUP BY kind,state;
SELECT COUNT(*) AS orders_without_type_snapshot FROM tb_voucher_order
WHERE voucher_type_snapshot IS NULL;
-- V10-only columns can be inspected after successful migration:
-- SELECT claim_mode,state,COUNT(*) FROM tb_seckill_reservation GROUP BY claim_mode,state;
