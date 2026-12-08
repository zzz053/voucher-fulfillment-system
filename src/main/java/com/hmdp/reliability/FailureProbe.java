package com.hmdp.reliability;

/** 可选测试同步接缝；正常运行没有实现 Bean，也没有公开调试接口。 */
public interface FailureProbe {
  void reach(String point, String identity);
}
