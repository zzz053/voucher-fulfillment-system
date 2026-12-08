package com.hmdp.reliability;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.hmdp.entity.Voucher;
import java.util.Collections;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.data.redis.core.RedisCallback;
import org.springframework.data.redis.core.StringRedisTemplate;

class ActivityAvailabilityTest {
  @Test
  @SuppressWarnings("unchecked")
  void unavailableRedisDoesNotAdvertiseAClaimableActivity() {
    StringRedisTemplate redis = mock(StringRedisTemplate.class);
    when(redis.executePipelined(any(RedisCallback.class)))
        .thenThrow(new DataAccessResourceFailureException("isolated outage"));
    Voucher voucher = new Voucher().setId(1L).setType(1).setStatus(1).setPayValue(0L).setStock(100);
    new ActivityAvailability(redis).enrich(Collections.singletonList(voucher));
    assertFalse(voucher.getOrderable());
    assertEquals("EXECUTION_UNAVAILABLE", voucher.getUnavailableReason());
    assertEquals(100, voucher.getStock());
  }
}
