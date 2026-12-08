package com.hmdp.fault;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardOpenOption;
import java.util.Collections;
import java.util.Map;
import java.util.Properties;
import org.apache.ibatis.executor.Executor;
import org.apache.ibatis.mapping.MappedStatement;
import org.apache.ibatis.plugin.Interceptor;
import org.apache.ibatis.plugin.Intercepts;
import org.apache.ibatis.plugin.Invocation;
import org.apache.ibatis.plugin.Plugin;
import org.apache.ibatis.plugin.Signature;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/** Test-only timing observer: record SUCCESS only after the enclosing transaction commits. */
@Component
@Profile("fault-test")
@Intercepts(
    @Signature(
        type = Executor.class,
        method = "update",
        args = {MappedStatement.class, Object.class}))
public class CommitTraceInterceptor implements Interceptor {
  private final boolean enabled;
  private final Path output;

  @Autowired
  public CommitTraceInterceptor(
      @Value("${HMDP_FAULT_TRACE:false}") boolean enabled,
      @Value("${spring.datasource.url}") String url) {
    this(enabled, url, Paths.get("/evidence/commits.jsonl"));
  }

  CommitTraceInterceptor(boolean enabled, String url, Path output) {
    if (enabled && !url.contains("/hmdp_fault?")) {
      throw new IllegalArgumentException(
          "Commit tracing requires the isolated hmdp_fault database");
    }
    this.enabled = enabled;
    this.output = output;
  }

  @Override
  public Object intercept(Invocation invocation) throws Throwable {
    Object result = invocation.proceed();
    MappedStatement statement = (MappedStatement) invocation.getArgs()[0];
    if (enabled
        && statement.getId().equals("com.hmdp.mapper.SeckillReservationMapper.markSuccess")
        && ((Number) result).intValue() > 0) {
      long orderId = ((Number) ((Map<?, ?>) invocation.getArgs()[1]).get("orderId")).longValue();
      if (!TransactionSynchronizationManager.isActualTransactionActive()) {
        throw new IllegalStateException("SUCCESS must be part of the order transaction");
      }
      TransactionSynchronizationManager.registerSynchronization(
          new TransactionSynchronization() {
            @Override
            public void afterCommit() {
              record(orderId);
            }
          });
    }
    return result;
  }

  private synchronized void record(long orderId) {
    try {
      long committedAt = System.currentTimeMillis();
      Files.createDirectories(output.getParent());
      Files.write(
          output,
          Collections.singletonList(
              "{\"order_id\":\"" + orderId + "\",\"after_commit_ms\":" + committedAt + "}"),
          StandardCharsets.UTF_8,
          StandardOpenOption.CREATE,
          StandardOpenOption.APPEND);
    } catch (java.io.IOException failure) {
      throw new IllegalStateException("Unable to record isolated commit timing", failure);
    }
  }

  @Override
  public Object plugin(Object target) {
    return Plugin.wrap(target, this);
  }

  @Override
  public void setProperties(Properties properties) {}
}
