package com.hmdp.fault;

import com.hmdp.reliability.FailureProbe;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Collections;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicBoolean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;

/** 仅在独立故障 JVM 的测试 classpath 中存在；用文件确认准确崩溃窗口。 */
@Component
@Profile("fault-test")
public class FileFailureProbe implements FailureProbe {
  private final AtomicBoolean reached = new AtomicBoolean();
  private final String target = System.getenv("HMDP_FAULT_POINT");

  public FileFailureProbe(@Value("${spring.datasource.url}") String url) {
    if (!url.contains("/hmdp_fault?")) {
      throw new IllegalArgumentException("故障探针只能使用 hmdp_fault 隔离数据库");
    }
  }

  @Override
  public void reach(String point, String identity) {
    if (!point.equals(target) || !reached.compareAndSet(false, true)) {
      return;
    }
    Path root = Paths.get("/evidence").toAbsolutePath().normalize();
    try {
      Files.createDirectories(root);
      Files.write(
          root.resolve(point + ".json"),
          Collections.singletonList(
              "{\"point\":\""
                  + point
                  + "\",\"identity\":\""
                  + identity
                  + "\",\"at\":"
                  + System.currentTimeMillis()
                  + "}"),
          StandardCharsets.UTF_8);
      new CountDownLatch(1).await();
    } catch (IOException failure) {
      throw new IllegalStateException("无法记录隔离故障窗口", failure);
    } catch (InterruptedException stopped) {
      Thread.currentThread().interrupt();
      throw new IllegalStateException("隔离故障探针被中断", stopped);
    }
  }
}
