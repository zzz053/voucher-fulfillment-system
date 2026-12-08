# 本地商户优惠券活动与可靠履约系统

基于 Spring Boot + MySQL + Redis + Caffeine + RocketMQ 的本地生活营销优惠券后端工程项目。项目以**高并发限量券的可靠受理、异步履约、崩溃恢复、精确补偿与多级缓存一致性**为核心主线，同时保留商户搜索、普通付费券（模拟支付与超时关单）、探店社区与签到等本地生活完整业务闭环。

> **架构与验证立场**：核心演示默认收敛为 `Spring Boot + MySQL + Redis + Caffeine + RocketMQ`；Memcached、Canal 与 Kafka 作为受控对照实验与可选扩展层按配置启用。所有正确性、故障恢复与性能结论均绑定隔离环境下的真实运行号与 SHA-256 收据，不将模拟支付表述为真实收款，不将单机隔离部署表述为多机高可用。

---

## 核心架构

```mermaid
flowchart TB
  UI["桌面前端 / 体验验证页 / 管理员核对"] --> WEB["Nginx"]
  WEB --> API["Spring Boot API (身份 / 白名单权限 / Lua 限流 / 双维度审计)"]
  API --> READ["店铺与券目录查询"]
  READ --> L1["RequestScope + Caffeine (256 桶 + 命名空间世代)"]
  L1 --> L2["Redis (版本 + 锁 owner 回填栅栏)"]
  READ --> DB[("MySQL 8 (业务事实 / 订单快照 / 预约 / Outbox / Inbox)")]
  API --> LUA["seckill.lua (校验 FREE / 时段 / 一人一资格 / 库存)"]
  LUA --> STREAM[("Redis Stream (多 worker 消费 + XCLAIM pending 接管)")]
  STREAM --> HANDOFF["单事务登记预约与履约 Outbox"]
  HANDOFF --> DB
  DB --> RELAY["Outbox Relay (短事务 SKIP LOCKED 租约 + owner 条件写回)"]
  RELAY --> MQ["RocketMQ 5.3"]
  MQ --> WORK["消费端同事务 Inbox 去重 + 正式建单 + 末尾热点扣库"]
  WORK --> DB
  DB -.可选扩展: binlog.-> CDC["Canal CDC"]
  WORK -.可选扩展: 行为分析.-> KAFKA["Kafka 去重分钟聚合"]
  L1 -.可选对照: 共享缓存层.-> MC["Memcached (经压测未默认启用)"]
```

---

## 三大核心工程亮点

### 1. 限量券受理与履约解耦、精确补偿与延迟调优
- **明确受理契约**：[seckill.lua](src/main/resources/seckill.lua) 原子校验活动发布状态、时段、`FREE` 契约、一人一资格与库存后写 Redis Stream 并返回受理号；后台通过 [SeckillServiceImpl](src/main/java/com/hmdp/service/impl/SeckillServiceImpl.java) 持久化预约状态机（`PROCESSING / SUCCESS / REVIEW / FAILED`），结合订单快照隔离队列等待与历史查询期间的商品改价。
- **失败隔离与精确补偿**：持续异常进入 `REVIEW` 保留预占而不自动回补，防止误释已落库库存；管理员对账确认失败后，[seckill-compensate.lua](src/main/resources/seckill-compensate.lua) 严格校验原 `(userId, voucherId, orderId)` 幂等释放原资格，杜绝旧失败单释放用户新资格。
- **消费延迟瓶颈定位与优化**：通过多 worker Stream 消费、MQ 预约与 Outbox 单事务合并、将 `tb_seckill_voucher` 热点扣库后置至事务末尾缩短 InnoDB 行锁、Outbox 连续排空与提交后合并唤醒，在同服务器同资源下将 100 单落库延迟显著压低（见下表）。

### 2. 事务 Outbox/Inbox 可靠消息与真实进程崩溃恢复
- **短事务租约认领与 owner 保护**：业务事实与 `tb_business_outbox` 同事务落库；[OutboxRelayServiceImpl](src/main/java/com/hmdp/service/impl/OutboxRelayServiceImpl.java) 与 [BusinessOutboxMapper.xml](src/main/resources/mapper/BusinessOutboxMapper.xml) 使用 `FOR UPDATE SKIP LOCKED` 短事务认领并提交租约，外部投递在事务外执行，发送结果与长批续约严格校验 `lease_owner`。
- **同事务幂等消费**：[BusinessEventServiceImpl](src/main/java/com/hmdp/service/impl/BusinessEventServiceImpl.java) 在同一事务内完成 `tb_message_inbox` 去重、业务状态更新与唯一 `ORDER_CREATED` 登记；通过测试专用隔离探针验证了 3 次真实 `SIGKILL`（退出码 137）、Broker 断连与重复投递下的完整收敛。

### 3. 多层缓存一致性治理与受控压测“做减法”
- **防旧回填与局部失效**：[cache-fill.lua](src/main/resources/cache-fill.lua) 原子核验加载前版本与锁 `owner` 阻断并发旧回填；[CacheClient](src/main/java/com/hmdp/utils/CacheClient.java) 将 Caffeine 本地失效从全局世代收敛为固定 **256 桶世代 + 命名空间世代**，结合事务内 `VOUCHER_INVALIDATE` Outbox 与 Pub/Sub 失效通知（通知遗漏由 5s 本地 TTL 收敛）。
- **四模式同代码受控对比**：支持 `off / redis / local-redis / full` 切换，以 37 组 3 轮交替 JMeter 实测验证默认收敛为 `local-redis` 并否决了额外 Memcached 层的默认引入。

---

## 可追溯验证证据汇总

详细指标、边界与运行号索引见 [测试、压测与故障报告](docs/升级优化/04-测试压测与故障报告.md)：

| 验证维度 | 实测结果（全部绑定源码清单与运行号） | 证据入口 |
| --- | --- | --- |
| **自动化回归** | **27 类 107 项 Java 回归全通过**（0 失败/错误/跳过）+ Checkstyle 0 违规 + 前端 15/15 通过 | [20261208-opt-regression](docs/benchmarks/20261208-opt-regression/summary.json) |
| **秒杀落库延迟优化**（同服务器 100 库存 / 200 用户 / 32 线程） | Direct P50 `9,709→2,878 ms`（**-70.4%**）、P99 `14,514→6,612 ms`（**-54.4%**）；MQ P50 `11,033→5,398 ms`（**-51.1%**）、P99 `15,323→7,921 ms`（**-48.3%**）；0 超卖、0 异常；单用户高频触发 **23,836 次 429 限流**仅成单 1 笔 | [baseline-direct](docs/benchmarks/20261208-srv-seckill-baseline-direct/direct/summary.json)、[opt-direct](docs/benchmarks/20261208-srv-seckill-opt-direct/direct/summary.json)、[baseline-mq](docs/benchmarks/20261208-srv-seckill-baseline-mq/mq/summary.json)、[opt-mq](docs/benchmarks/20261208-srv-seckill-opt-mq/mq/summary.json) |
| **6 类进程故障演练** | **6/6 全通过**（含 `stream-read`、`order-committed`、`outbox-claimed` **3 次真实 `SIGKILL` 退出码 137** + Broker 断连 + 重复投递 + REVIEW 精确补偿），恢复后均 `pending=0`、`group_lag=0`、订单/事件/库存严格一致 | [20261208-srv-faults-opt](docs/benchmarks/20261208-srv-faults-opt/completed.json) |
| **37 组稳态缓存对照**（3 轮交替，0 错误） | `local-redis` 全场景胜出：单实例 32 并发 `1,295.37 QPS`（+25.9% vs `redis`）、64 并发 P50 `92→18 ms`（QPS +28.6%）、持续写 2次/秒仍保持 **89.7%** JVM 命中率（回源 -63.8%）、双实例 `3,288.03 QPS`（P50 `1 ms`）；`full`（+Memcached）单节点反降 ~24% 且 P99 恶化至 `178~191 ms`，证实收敛策略 | [20261208-srv-cache-core-steady](docs/benchmarks/20261208-srv-cache-core-steady/overview.md) |
| **256 桶局部失效探针** | 1 次受控更新触发 2 次版本递增与 4 次桶推进，异桶热点 Key 保留本地命中 | [20261208-srv-cache-invalidation-opt](docs/benchmarks/20261208-srv-cache-invalidation-opt/single-write-repeated-invalidation/result.json) |

---

## 技术栈与运行边界

| 分类 | 核心默认组件 | 可选扩展 / 实验对照 |
| --- | --- | --- |
| 后端与数据 | Java 8、Spring Boot 2.3.12、MyBatis-Plus 3.4.3、MySQL 8、Flyway (V1~V10) | — |
| 缓存与协调 | RequestScope、Caffeine 2.9.3、Redis 7、Redisson 3.13.6 | Memcached 1.6、Canal 1.1.8 |
| 消息与分析 | Redis Stream、RocketMQ 5.3.2 | Kafka 3.9.1（行为事件去重与分钟热榜） |
| 观测与交付 | Actuator、Micrometer、Prometheus、Docker Compose、Nginx、Vue 2 桌面与体验页 | JMeter 5.6.3 受控实验脚本 |

**明确边界**：当前为单体应用 + 单 Redis + 单副本消息隔离部署；普通付费券采用模拟支付；同机压测用于受控配置对照，不外推生产集群容量。

---

## 快速启动

### 核心演示环境（推荐，默认 `local-redis` + RocketMQ）

```bash
docker volume create hm-dianping_maven-cache
docker compose -p hm-dianping -f dev/docker-compose.core.yml up -d
docker compose -p hm-dianping -f dev/docker-compose.core.yml logs -f java
```

- 桌面首页：`http://127.0.0.1:8080/`
- 体验验证与运营核对页：`http://127.0.0.1:8080/experience.html`
- 直接 Java API：`http://127.0.0.1:8081` · 健康检查：`http://127.0.0.1:8081/actuator/health`

扩展环境（开启 Memcached + Canal + Kafka）使用 `dev/docker-compose.extended.yml`；全量隔离回归使用：

```bash
docker compose -p hmdp-test -f dev/docker-compose.test.yml run --rm test
```

---

## 文档导航

- **升级优化与求职证据总索引**：[docs/升级优化/README.md](docs/升级优化/README.md)
  - [01-业务规则与问题清单](docs/升级优化/01-业务规则与问题清单.md)
  - [02-架构与设计决策](docs/升级优化/02-架构与设计决策.md)
  - [03-源码学习与问题笔记](docs/升级优化/03-源码学习与问题笔记.md)
  - [04-测试压测与故障报告](docs/升级优化/04-测试压测与故障报告.md)
  - [05-运行演示与排障手册](docs/升级优化/05-运行演示与排障手册.md)
  - [06-简历与面试材料](docs/升级优化/06-简历与面试材料.md)
- **源码学习全册（13 章 + 附录）**：[wiki/README.md](wiki/README.md)
- **课程原版对比基线**：[docs/黑马点评原版对比与升级优化基线.md](docs/黑马点评原版对比与升级优化基线.md)
- **代码图谱学习**：[tools/springgraph/README.md](tools/springgraph/README.md)
