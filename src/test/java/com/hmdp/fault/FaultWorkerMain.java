package com.hmdp.fault;

import com.hmdp.HmDianPingApplication;
import org.springframework.boot.SpringApplication;

/** 仅供实验驱动启动的独立 JVM；生产可执行 Jar 不包含本类与文件探针。 */
public final class FaultWorkerMain {
  private FaultWorkerMain() {}

  public static void main(String[] args) {
    SpringApplication app = new SpringApplication(HmDianPingApplication.class);
    app.setAdditionalProfiles("fault-test");
    app.run(args);
  }
}
