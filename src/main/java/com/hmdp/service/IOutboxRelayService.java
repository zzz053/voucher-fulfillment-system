package com.hmdp.service;

import com.hmdp.entity.BusinessOutboxTask;
import java.util.List;

/** 持久业务任务的租约认领与投递；网络发送在认领事务提交之后执行。 */
public interface IOutboxRelayService {
  List<BusinessOutboxTask> claimOutboxBatch(String leaseOwner);

  void relayOutboxBatch();

  /** 连续排空待投递批次，避免满批后等待下一次定时轮询。 */
  void drainOutboxBatches();

  /** 事务提交后的非阻塞唤醒，降低新入队 Outbox 任务的拾取延迟。 */
  void triggerAsyncRelay();

  void redriveUnconsumedEvents();

  void refreshMetrics();
}
