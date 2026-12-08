package com.hmdp.service.impl;

import com.hmdp.mapper.BusinessOutboxMapper;
import com.hmdp.service.IBusinessOutboxService;
import com.hmdp.service.IOutboxRelayService;
import com.hmdp.utils.CacheClient;
import java.sql.Timestamp;
import javax.annotation.Resource;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

@Slf4j
@Service
public class BusinessOutboxServiceImpl implements IBusinessOutboxService {

  @Resource

  private BusinessOutboxMapper businessOutboxMapper;

  @Resource

  private ObjectProvider<IOutboxRelayService> relay;

  private final CacheClient cache;

  public BusinessOutboxServiceImpl(CacheClient cache) {
    this.cache = cache;
  }

  @Override
  public void appendBusinessEvent(String kind, long aggregateId, Long userId) {
    if (!TransactionSynchronizationManager.isActualTransactionActive()) {
      throw new IllegalStateException("Outbox 必须与业务写入同事务");
    }
    businessOutboxMapper.insertEvent(kind, aggregateId, userId);
  }

  @Override
  public void appendOrderCreatedEvent(long orderId, long userId) {
    if (!TransactionSynchronizationManager.isActualTransactionActive()) {
      throw new IllegalStateException("订单创建事件需要业务事务");
    }
    businessOutboxMapper.insertOrderCreated(orderId, userId);
  }

  @Override
  public void appendVoucherCacheInvalidation(long voucherId, long shopId) {
    if (!TransactionSynchronizationManager.isActualTransactionActive()) {
      throw new IllegalStateException("券目录失效需要业务事务");
    }
    businessOutboxMapper.insertVoucherInvalidation(voucherId, shopId);
    TransactionSynchronizationManager.registerSynchronization(
        new TransactionSynchronization() {
          @Override
          public void afterCommit() {
            try {
              cache.invalidate("cache:voucher-meta:" + voucherId);
              cache.invalidate("cache:voucher-list:" + shopId);
            } catch (RuntimeException unavailable) {
              log.warn("券目录提交后失效失败，持久任务将重试: {}", voucherId);
            }
          }
        });
  }

  @Override
  public void appendMediaDeletionEvent(String path, long userId) {
    if (!TransactionSynchronizationManager.isActualTransactionActive()) {
      throw new IllegalStateException("图片删除事件需要业务事务");
    }
    businessOutboxMapper.insertMediaDeletion(userId, userId, path);
  }

  @Override
  public void appendShopCacheInvalidation(long shopId) {
    appendBusinessEvent("SHOP_INVALIDATE", shopId, null);
    TransactionSynchronizationManager.registerSynchronization(
        new TransactionSynchronization() {
          @Override
          public void afterCommit() {
            try {
              cache.invalidate("cache:shop:" + shopId);
            } catch (RuntimeException e) {
              log.warn("提交后失效失败，Outbox 将重试", e);
            }
          }
        });
  }

  @Override
  public void appendOrderExpirationEvent(long orderId, Long userId, Timestamp deadline) {
    if (!TransactionSynchronizationManager.isActualTransactionActive()) {
      throw new IllegalStateException("订单截止时间事件需要业务事务");
    }
    businessOutboxMapper.insertDeadline(orderId, userId, deadline);
  }

  @Scheduled(fixedDelayString = "${hmdp.mq.relay-poll-ms:200}")
  public void scheduledRelayOutbox() {
    relay.getObject().drainOutboxBatches();
  }

  @Override
  public void relayOutboxBatch() {
    relay.getObject().relayOutboxBatch();
  }
}
