package com.hmdp.reliability;

import com.hmdp.entity.Voucher;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.springframework.data.redis.core.RedisCallback;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

/** 入口执行状态的只读采样；最终资格仍由 Lua 判定。 */
@Component
public class ActivityAvailability {
  private final StringRedisTemplate redis;

  public ActivityAvailability(StringRedisTemplate redis) {
    this.redis = redis;
  }

  public void enrich(List<Voucher> vouchers) {
    List<Voucher> activities = new ArrayList<>();
    for (Voucher voucher : vouchers) {
      voucher.setExecutionStock(null).setUnavailableReason(null);
      voucher.setActivityState("NOT_APPLICABLE");
      voucher.setOrderable(Integer.valueOf(1).equals(voucher.getStatus()));
      if (Integer.valueOf(1).equals(voucher.getType())) {
        voucher.setOrderable(false).setActivityState("MISSING");
        if (!Long.valueOf(0).equals(voucher.getPayValue())) {
          voucher.setUnavailableReason("UNSUPPORTED_PAID_SECKILL");
        } else {
          activities.add(voucher);
        }
      }
    }
    if (activities.isEmpty()) {
      return;
    }
    try {
      List<Object> rows =
          redis.executePipelined(
              (RedisCallback<Object>)
                  connection -> {
                    for (Voucher voucher : activities) {
                      connection.hGetAll(bytes("seckill:activity:" + voucher.getId()));
                      connection.get(bytes("seckill:stock:" + voucher.getId()));
                    }
                    return null;
                  });
      for (int i = 0; i < activities.size(); i++) {
        apply(activities.get(i), rows.get(i * 2), rows.get(i * 2 + 1));
      }
    } catch (RuntimeException unavailable) {
      for (Voucher voucher : activities) {
        voucher.setOrderable(false).setActivityState("UNAVAILABLE");
        voucher.setExecutionStock(null).setUnavailableReason("EXECUTION_UNAVAILABLE");
      }
    }
  }

  private byte[] bytes(String value) {
    return value.getBytes(StandardCharsets.UTF_8);
  }

  private void apply(Voucher voucher, Object configuration, Object stock) {
    if (!(configuration instanceof Map) || ((Map<?, ?>) configuration).isEmpty()) {
      voucher.setUnavailableReason("ACTIVITY_NOT_PUBLISHED");
      return;
    }
    Map<?, ?> activity = (Map<?, ?>) configuration;
    String state = String.valueOf(activity.get("state"));
    voucher.setActivityState(state);
    if (!"FREE".equals(activity.get("claimMode"))) {
      voucher.setUnavailableReason("ACTIVITY_REQUIRES_RECOVERY");
      return;
    }
    if (!"ACTIVE".equals(state)) {
      voucher.setUnavailableReason("ACTIVITY_NOT_READY");
      return;
    }
    try {
      long now = System.currentTimeMillis();
      long begin = Long.parseLong(String.valueOf(activity.get("begin")));
      long end = Long.parseLong(String.valueOf(activity.get("end")));
      long remaining = Long.parseLong(String.valueOf(stock));
      voucher.setExecutionStock(remaining);
      if (!Integer.valueOf(1).equals(voucher.getStatus())) {
        voucher.setUnavailableReason("VOUCHER_OFF_SHELF");
      } else if (now < begin) {
        voucher.setUnavailableReason("ACTIVITY_NOT_STARTED");
      } else if (now > end) {
        voucher.setUnavailableReason("ACTIVITY_ENDED");
      } else if (remaining <= 0) {
        voucher.setUnavailableReason("SOLD_OUT");
      } else {
        voucher.setOrderable(true);
      }
    } catch (NumberFormatException corrupt) {
      voucher.setUnavailableReason("EXECUTION_DATA_INVALID");
    }
  }
}
