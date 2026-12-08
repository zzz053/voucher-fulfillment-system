-- Existing task and audit records keep nullable context; no historical result is invented.
ALTER TABLE tb_business_outbox ADD COLUMN shop_id BIGINT NULL;
ALTER TABLE tb_seckill_reservation ADD COLUMN claim_mode VARCHAR(16) NULL;
ALTER TABLE tb_operation_audit
  ADD COLUMN business_success TINYINT NULL,
  ADD COLUMN business_result VARCHAR(32) NULL;
