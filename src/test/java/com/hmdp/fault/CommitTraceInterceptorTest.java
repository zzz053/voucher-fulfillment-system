package com.hmdp.fault;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Collections;
import org.apache.ibatis.builder.StaticSqlSource;
import org.apache.ibatis.executor.Executor;
import org.apache.ibatis.mapping.MappedStatement;
import org.apache.ibatis.mapping.SqlCommandType;
import org.apache.ibatis.plugin.Invocation;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

class CommitTraceInterceptorTest {
  @TempDir Path directory;

  @AfterEach
  void clear() {
    if (TransactionSynchronizationManager.isSynchronizationActive()) {
      TransactionSynchronizationManager.clearSynchronization();
    }
    TransactionSynchronizationManager.setActualTransactionActive(false);
  }

  private Invocation invocation() throws Exception {
    Executor executor = mock(Executor.class);
    when(executor.update(any(), any())).thenReturn(1);
    Configuration configuration = new Configuration();
    MappedStatement statement =
        new MappedStatement.Builder(
                configuration,
                "com.hmdp.mapper.SeckillReservationMapper.markSuccess",
                new StaticSqlSource(configuration, "UPDATE isolated"),
                SqlCommandType.UPDATE)
            .build();
    return new Invocation(
        executor,
        Executor.class.getMethod("update", MappedStatement.class, Object.class),
        new Object[] {statement, Collections.singletonMap("orderId", 123L)});
  }

  @Test
  void commitIsRecordedAfterCommitAndNotWhenSqlCompletes() throws Throwable {
    Path file = directory.resolve("commits.jsonl");
    TransactionSynchronizationManager.initSynchronization();
    TransactionSynchronizationManager.setActualTransactionActive(true);
    CommitTraceInterceptor trace =
        new CommitTraceInterceptor(true, "jdbc:mysql://mysql/hmdp_fault?x=1", file);
    trace.intercept(invocation());
    assertFalse(Files.exists(file));
    for (TransactionSynchronization callback :
        TransactionSynchronizationManager.getSynchronizations()) {
      callback.afterCommit();
    }
    assertTrue(
        new String(Files.readAllBytes(file), java.nio.charset.StandardCharsets.UTF_8)
            .contains("123"));
  }

  @Test
  void rollbackDoesNotProduceACommitTimestamp() throws Throwable {
    Path file = directory.resolve("commits.jsonl");
    TransactionSynchronizationManager.initSynchronization();
    TransactionSynchronizationManager.setActualTransactionActive(true);
    new CommitTraceInterceptor(true, "jdbc:mysql://mysql/hmdp_fault?x=1", file)
        .intercept(invocation());
    for (TransactionSynchronization callback :
        TransactionSynchronizationManager.getSynchronizations()) {
      callback.afterCompletion(TransactionSynchronization.STATUS_ROLLED_BACK);
    }
    assertFalse(Files.exists(file));
  }

  @Test
  void productionDatabaseCannotEnableTimingObserver() {
    assertThrows(
        IllegalArgumentException.class,
        () ->
            new CommitTraceInterceptor(
                true, "jdbc:mysql://mysql/hmdp?x=1", directory.resolve("bad")));
  }
}
