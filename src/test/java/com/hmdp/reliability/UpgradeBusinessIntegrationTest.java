package com.hmdp.reliability;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.hmdp.dto.Result;
import com.hmdp.dto.UserDTO;
import com.hmdp.entity.Voucher;
import com.hmdp.entity.VoucherOrder;
import com.hmdp.service.IVoucherOrderService;
import com.hmdp.service.IVoucherService;
import com.hmdp.service.impl.SeckillServiceImpl;
import com.hmdp.utils.CacheClient;
import com.hmdp.utils.UserHolder;
import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;

@SpringBootTest(
    webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
    properties = {
      "citylens.reliability.scheduling-enabled=false",
      "hmdp.cdc.enabled=false",
      "hmdp.mq.enabled=false"
    })
class UpgradeBusinessIntegrationTest {
  private static final long SKU = 920101;
  private static final long USER = 1010;
  @Autowired JdbcTemplate jdbc;
  @Autowired org.springframework.data.redis.core.StringRedisTemplate redis;
  @Autowired CacheClient cache;
  @Autowired IVoucherService vouchers;
  @Autowired IVoucherOrderService orders;
  @Autowired SeckillServiceImpl seckill;
  @Autowired TestRestTemplate http;

  @BeforeEach
  void isolate() {
    assertEquals("hmdp_optimization_test", jdbc.queryForObject("SELECT DATABASE()", String.class));
    UserDTO user = new UserDTO();
    user.setId(USER);
    UserHolder.saveUser(user);
    jdbc.update("DELETE FROM tb_business_outbox");
    jdbc.update("DELETE FROM tb_voucher_order WHERE voucher_id=?", SKU);
    jdbc.update("DELETE FROM tb_seckill_reservation WHERE voucher_id=?", SKU);
    jdbc.update("DELETE FROM tb_seckill_activity WHERE voucher_id=?", SKU);
    jdbc.update("DELETE FROM tb_seckill_voucher WHERE voucher_id=?", SKU);
    jdbc.update("DELETE FROM tb_voucher WHERE id=?", SKU);
    jdbc.update(
        "INSERT INTO tb_voucher(id,shop_id,title,rules,pay_value,actual_value,type,status) "
            + "VALUES(?,1,'upgrade','original rules',0,100,1,1)",
        SKU);
    jdbc.update(
        "INSERT INTO tb_seckill_voucher(voucher_id,stock,begin_time,end_time) "
            + "VALUES(?,3,TIMESTAMPADD(HOUR,-1,NOW()),TIMESTAMPADD(DAY,1,NOW()))",
        SKU);
    jdbc.update("INSERT INTO tb_seckill_activity(voucher_id,total_stock) VALUES(?,3)", SKU);
    redis.delete(
        Arrays.asList(
            "seckill:activity:" + SKU,
            "seckill:stock:" + SKU,
            "seckill:order:" + SKU,
            "seckill:requests:" + SKU));
    redis.delete("stream.orders");
    redis.execute(
        (org.springframework.data.redis.core.RedisCallback<Object>)
            connection ->
                connection.execute(
                    "XGROUP",
                    "CREATE".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    "stream.orders".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    "g1".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    "0".getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    "MKSTREAM".getBytes(java.nio.charset.StandardCharsets.UTF_8)));
    cache.invalidate("cache:voucher-list:1");
    cache.invalidate("cache:voucher-meta:" + SKU);
  }

  @AfterEach
  void clearUser() {
    UserHolder.removeUser();
  }

  private Voucher fixture(long price) {
    return new Voucher()
        .setShopId(1L)
        .setTitle("upgrade-created")
        .setRules("rules")
        .setPayValue(price)
        .setActualValue(100L)
        .setStock(3)
        .setBeginTime(LocalDateTime.now().minusHours(1))
        .setEndTime(LocalDateTime.now().plusHours(1));
  }

  @SuppressWarnings("unchecked")
  private Voucher listed(long id) {
    return ((List<Voucher>) vouchers.queryVoucherOfShop(1L).getData())
        .stream().filter(v -> v.getId() == id).findFirst().get();
  }

  @Test
  void paidNewActivityRejectedButPreviouslyAcceptedOrderStillFulfils() {
    assertFalse(vouchers.createSeckillVoucher(fixture(10)).getSuccess());
    jdbc.update("UPDATE tb_voucher SET pay_value=10 WHERE id=?", SKU);
    assertFalse(seckill.publishActivity(SKU).getSuccess());
    long id = 92010101;
    jdbc.update(
        "INSERT INTO tb_seckill_reservation(order_id,voucher_id,user_id) VALUES(?,?,?)",
        id,
        SKU,
        USER);
    orders.persistSeckill(new VoucherOrder().setId(id).setVoucherId(SKU).setUserId(USER));
    assertEquals("SUCCESS", seckill.queryReservationState(id));
    assertEquals(
        1,
        jdbc.queryForObject("SELECT status+0 FROM tb_voucher_order WHERE id=?", Integer.class, id));
  }

  @Test
  void executionReadinessOverridesDatabaseStockAndLegacyConfigurationFailsClosed() {
    assertFalse(listed(SKU).getOrderable());
    assertTrue(seckill.publishActivity(SKU).getSuccess());
    assertTrue(listed(SKU).getOrderable());
    redis.opsForHash().delete("seckill:activity:" + SKU, "claimMode");
    assertFalse(seckill.publishActivity(SKU).getSuccess());
    assertEquals("ACTIVITY_REQUIRES_RECOVERY", listed(SKU).getUnavailableReason());
    assertTrue(seckill.recoverActivity(SKU).getSuccess());
    redis.opsForValue().set("seckill:stock:" + SKU, "0");
    Voucher soldOut = listed(SKU);
    assertFalse(soldOut.getOrderable());
    assertEquals("SOLD_OUT", soldOut.getUnavailableReason());
    assertEquals(3, soldOut.getStock());
    assertEquals(0L, soldOut.getExecutionStock());
  }

  @Test
  void creatingVoucherInvalidatesAlreadyCachedCatalogWithoutCdc() {
    vouchers.queryVoucherOfShop(1L);
    Result result = vouchers.createVoucher(fixture(0));
    assertTrue(result.getSuccess());
    long id = ((Number) result.getData()).longValue();
    assertNotNull(listed(id));
    assertEquals(
        1L,
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM tb_business_outbox "
                + "WHERE kind='VOUCHER_INVALIDATE' AND aggregate_id=? AND shop_id=1",
            Long.class,
            id));
  }

  @Test
  void freeAdmissionContractSurvivesCatalogPriceChangeBeforeDelivery() {
    assertTrue(seckill.publishActivity(SKU).getSuccess());
    Result accepted = orders.seckillVoucher(SKU);
    assertTrue(accepted.getSuccess());
    long id = ((Number) accepted.getData()).longValue();
    List<org.springframework.data.redis.connection.stream.MapRecord<String, Object, Object>> rows =
        redis
            .opsForStream()
            .read(
                org.springframework.data.redis.connection.stream.Consumer.from("g1", "upgrade"),
                org.springframework.data.redis.connection.stream.StreamReadOptions.empty().count(1),
                org.springframework.data.redis.connection.stream.StreamOffset.create(
                    "stream.orders",
                    org.springframework.data.redis.connection.stream.ReadOffset.lastConsumed()));
    jdbc.update("UPDATE tb_voucher SET pay_value=10 WHERE id=?", SKU);
    org.springframework.test.util.ReflectionTestUtils.invokeMethod(
        seckill, "handleOrderStreamMessage", rows.get(0));
    assertEquals("FREE", seckill.queryReservationClaimMode(id));
    assertEquals(
        0L,
        jdbc.queryForObject(
            "SELECT pay_value_snapshot FROM tb_voucher_order WHERE id=?", Long.class, id));
    assertEquals(
        2,
        jdbc.queryForObject("SELECT status+0 FROM tb_voucher_order WHERE id=?", Integer.class, id));
  }

  @Test
  void activityTimeAndPublicFailureReasonAreBusinessSafe() {
    assertTrue(seckill.publishActivity(SKU).getSuccess());
    redis
        .opsForHash()
        .put(
            "seckill:activity:" + SKU, "begin", String.valueOf(System.currentTimeMillis() + 60000));
    assertEquals("ACTIVITY_NOT_STARTED", listed(SKU).getUnavailableReason());
    redis.opsForHash().put("seckill:activity:" + SKU, "begin", "0");
    redis.opsForHash().put("seckill:activity:" + SKU, "end", "1");
    assertEquals("ACTIVITY_ENDED", listed(SKU).getUnavailableReason());
    redis.opsForHash().put("seckill:activity:" + SKU, "state", "PAUSED");
    assertEquals("ACTIVITY_NOT_READY", listed(SKU).getUnavailableReason());
    jdbc.update(
        "INSERT INTO tb_seckill_reservation(order_id,voucher_id,user_id,state,reason) "
            + "VALUES(?,?,?,?,?)",
        92010103,
        SKU,
        USER,
        "REVIEW",
        "SQL_SECRET_INTERNAL");
    assertFalse(
        String.valueOf(seckill.queryReservationStatus(92010103, USER).getData())
            .contains("SQL_SECRET_INTERNAL"));
    assertFalse(seckill.queryReservationStatus(92010103, 1012).getSuccess());
  }

  @Test
  @SuppressWarnings("unchecked")
  void historicalSnapshotsSurviveVoucherChangeAndRemoval() {
    jdbc.update("UPDATE tb_voucher SET type=0,pay_value=20 WHERE id=?", SKU);
    long id = ((Number) orders.orderOrdinaryVoucher(SKU).getData()).longValue();
    jdbc.update(
        "UPDATE tb_voucher SET type=1,pay_value=0,title='changed',shop_id=2 WHERE id=?", SKU);
    Map<String, Object> detail = (Map<String, Object>) orders.queryMyOrder(id).getData();
    assertEquals("upgrade", detail.get("voucherTitle"));
    assertEquals(20L, detail.get("payValue"));
    assertEquals(1L, detail.get("shopId"));
    jdbc.update("DELETE FROM tb_voucher WHERE id=?", SKU);
    assertEquals("upgrade", ((Map<?, ?>) orders.queryMyOrder(id).getData()).get("voucherTitle"));
    assertTrue(orders.cancelUnpaidOrdinaryOrder(id).getSuccess());
    List<Map<String, Object>> mine =
        (List<Map<String, Object>>) orders.queryMyOrders(1, false).getData();
    assertTrue(
        mine.stream()
            .anyMatch(
                row ->
                    String.valueOf(id).equals(row.get("order_id"))
                        && "upgrade".equals(row.get("title"))));
  }

  @Test
  void duplicateSeckillFulfilmentCreatesOnlyOneCreationEvent() {
    long id = 92010102;
    jdbc.update(
        "INSERT INTO tb_seckill_reservation(order_id,voucher_id,user_id) VALUES(?,?,?)",
        id,
        SKU,
        USER);
    VoucherOrder order = new VoucherOrder().setId(id).setVoucherId(SKU).setUserId(USER);
    orders.persistSeckill(order);
    orders.persistSeckill(order);
    assertEquals(
        1L,
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM tb_business_outbox " + "WHERE idempotency_key=?",
            Long.class,
            "order-created:" + id));
    assertEquals(
        2,
        jdbc.queryForObject(
            "SELECT stock FROM tb_seckill_voucher WHERE voucher_id=?", Integer.class, SKU));
    assertEquals(
        0L,
        jdbc.queryForObject(
            "SELECT COUNT(*) FROM tb_business_outbox "
                + "WHERE aggregate_id=? AND kind='ORDER_PAID'",
            Long.class,
            id));
  }

  @Test
  void auditDistinguishesBusinessRejectionFromHttpSuccessAndRecordsForbiddenWrite() {
    Map<String, String> identity = new HashMap<>();
    identity.put("id", String.valueOf(USER));
    identity.put("nickName", "upgrade");
    redis.opsForHash().putAll("login:token:upgrade-admin", identity);
    HttpHeaders headers = new HttpHeaders();
    headers.set("authorization", "upgrade-admin");
    String path = "/ops/seckill/requests/92999999/fail";
    ResponseEntity<Result> response =
        http.exchange(path, HttpMethod.POST, new HttpEntity<>(null, headers), Result.class);
    assertEquals(200, response.getStatusCodeValue());
    assertFalse(response.getBody().getSuccess());
    Map<String, Object> row =
        jdbc.queryForMap(
            "SELECT http_status,business_success,business_result "
                + "FROM tb_operation_audit WHERE path=? ORDER BY id DESC LIMIT 1",
            path);
    assertEquals(200, row.get("http_status"));
    assertEquals(0, ((Number) row.get("business_success")).intValue());
    assertEquals("REJECTED", row.get("business_result"));
    identity.put("id", "1012");
    redis.opsForHash().putAll("login:token:upgrade-visitor", identity);
    headers.set("authorization", "upgrade-visitor");
    assertEquals(
        403,
        http.exchange(path, HttpMethod.POST, new HttpEntity<>(null, headers), Result.class)
            .getStatusCodeValue());
  }
}
