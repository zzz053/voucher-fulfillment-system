package com.hmdp.entity;

import lombok.Data;

/** 秒杀持久资格；订单、用户与券的身份必须在重放时保持一致。 */
@Data
public class SeckillReservation {
  private Long orderId;
  private Long voucherId;
  private Long userId;
  private String state;
  /** FREE 表示新入口已确认免费；历史在途请求保持 null，按旧订单兼容处理。 */
  private String claimMode;

  private int attempts;
  private String reason;
}
