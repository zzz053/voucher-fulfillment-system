# 用 SpringGraph 学习黑马点评

可以接入，适合把代码位置、Spring 分层、接口入口和候选调用关系串起来阅读。它是项目旁的开发工具，不参与 Java 应用运行。源码、索引和界面服务均在本机；本接入关闭 SpringGraph 使用遥测。Web UI 使用上游的 CDN 图形库，因此首次显示图形仍需网络。

## 已接入的入口

- 图谱页面：<http://127.0.0.1:4000>。当前已在后台启动，仅监听本机。
- Codex MCP：项目内 `.codex/config.toml` 的 `hm_dianping_springgraph`，提供通用代码图查询；用户全局 Codex 配置未修改。
- 索引目录：`.springgraph/`，已加入 Git 忽略；包含通用代码图 `springgraph.db`、实验性 Spring 语义图 `springkg.db`、工具源码及本地日志。
- AI 阅读约定：项目根目录 `AGENTS.md`。查询结果仍需结合源码验证。

Codex 已能通过命令行读取此项目的 MCP 配置；当前聊天的工具列表不会因写入配置自动证明连接成功。重新启动 Codex 应用后，在本项目的新聊天中查看 MCP 是否连接，再提问。项目级配置遵循 [OpenAI 官方 MCP 文档](https://developers.openai.com/codex/mcp/)。当前配置中的路径是 `D:\hm-dianping`，搬迁目录后需要同步调整 `.codex/config.toml`。

## 日常使用

在 `D:\hm-dianping` 的 PowerShell 中执行：

```powershell
# 启动后台看图服务；然后打开 http://127.0.0.1:4000
node tools/springgraph/run.mjs start

# 代码改动后更新两层索引，再刷新图谱页面
node tools/springgraph/run.mjs index

# 查看索引状态
node tools/springgraph/run.mjs status

# 查询并显示源码，不要求 Java、MySQL 或 Redis 正在运行
node tools/springgraph/run.mjs explore "ShopController searchShops ShopServiceImpl" --max-files 3

# 校验 Java 文件覆盖、MCP 握手、真实源码查询和 Web 架构 API
node tools/springgraph/verify.mjs

# 停止本工具启动的后台页面服务
node tools/springgraph/run.mjs stop
```

也可以运行 `npm --prefix tools/springgraph run web` 在前台启动界面，结束时按 Ctrl+C；前台和后台服务选择一种，避免占用同一 4000 端口。若被其他程序占用，前台可改用 `node tools/springgraph/run.mjs web --port 4001`。

MCP 默认关闭文件监听。代码修改后请显式更新索引；图中的关系由索引生成，即使查询工具展示了当前磁盘源码，旧的关系也可能过期。

## 推荐的学习方式

先用图找入口和源码，再阅读业务 Wiki，最后对照测试解释边界。图中的 `calls`、`references`、`implements` 含义不同，箭头不能直接当作请求运行顺序。

| 学习主题 | 建议搜索的符号 | 接着阅读 |
| --- | --- | --- |
| 登录与身份 | `UserController login UserServiceImpl RefreshTokenInterceptor` | `wiki/04-登录权限与签到.md` |
| 店铺搜索 | `ShopController searchShops ShopServiceImpl` | `wiki/03-架构代码与数据库.md`、`ShopSearchBoundaryTest` |
| 缓存 | `CacheClient queryShopDetail CacheChangeProjector` | `wiki/05-五层缓存与一致性.md` |
| 秒杀 | `VoucherOrderController SeckillServiceImpl RedisScripts` | `wiki/08-秒杀Lua与RedisStream.md` |
| 可靠消息 | `BusinessOutboxServiceImpl OutboxRelayServiceImpl RocketMqTransport` | `wiki/09-RocketMQ可靠消息.md` |
| 行为分析 | `KafkaBehaviorTransport BehaviorAggregationServiceImpl` | `wiki/10-Kafka行为分析与热榜.md` |

例如，在 Codex 新聊天中提问：

> 用本项目的 SpringGraph 查询 `ShopController.searchShops` 和 `ShopServiceImpl.searchShops`。先解释输入参数，再按源码讲调用和返回值，给出文件位置。遇到 Mapper XML、继承 CRUD 或异步消费时继续核对源码，说明哪些边是静态推断。最后给我一道可以通过现有测试验证的练习，先不要修改业务代码。

页面上保持“架构”模式，先搜索一个 Controller，点击节点看详情和源码；再切换“通用”观察方法级符号。全项目节点很多，一次学习一条业务路径更容易理解。

## 实测边界

2026-11-12 的首次可用索引包含 210 个文件、3,934 个节点和 7,701 条边；其中 171 个 Java 源码/测试文件。后续加入本接入脚本并重建后，统计会变化，以 `.springgraph/verification.json` 为准。

上游 README 描述了四个 `spring_*` 工具和完整的 Endpoint → SQL → Table 语义链，但本项目实测不满足这个覆盖度：

- 当前源码中的参数注解带有括号，语义层的正则方法解析会漏接口；首次语义索引只有 24 个端点，通用图中有 67 个 route 节点。两者统计口径不同，24 不能作为本项目接口总数。
- 本项目通过 `@MapperScan` 注册 Mapper；接口方法通常没有方法体，也没有显式 `public`。上游语义 seeder 未正确处理这些形式，本项目 SQL 关联结果为 0，不能据此判断没有 SQL。
- MyBatis-Plus 继承的 CRUD、泛型接口派发、Redis Lua、Stream、MQ、Canal、定时器和事务提交时序，都需要阅读源码、XML、Lua 和测试。图谱不是运行时调用追踪，也不能证明业务正确。
- `/api` 是部署入口的代理前缀；查 Java 路由时通常使用 `/shop/search` 这样的 Controller 路径。

因此默认启用通用代码图 MCP，将 `hm_dianping_spring_semantic` 保留为关闭状态。它的四个工具只有在进一步验证覆盖后才适合依赖；若自行启用，请保留上述证据边界。静态图中的空结果和断链，都应回到源文件核对。

## 为什么采用固定源码版

核对的 [上游仓库](https://github.com/jinglonglong/springgraph) 提交为 `f9b30577a4f735012326f715d6dc2a66f66e5404`。npm 发布的 1.0.4 平台包没有包含这里试用的 Spring 专用模块，所以本接入固定源码提交并构建所需模块。

可重建安装命令：

```powershell
npm --prefix tools/springgraph run setup
node tools/springgraph/run.mjs index
```

安装需要 Git、PowerShell 7（`pwsh`）、Node.js 22.5 以上且低于 25（当前验证为 24.14.1）、npm 和网络。使用 Node 的内置 SQLite，不需要 Neo4j 或额外数据库。

`setup.ps1` 会固定提交、安装锁定依赖、修正上游 MCP 说明字符串的一对未转义反引号，并构建通用引擎、shared、community、core、mcp。上游可选 runtime/config 解析模块的全量 TypeScript 构建有类型错误，不纳入此接入；这里的构建通过不代表上游全仓通过。

工具源码及其 Git 元数据分开放在 `.springgraph/upstream` 和 `.springgraph/upstream-git`，防止它被扫描器当作嵌套仓库再次索引。强制 `SPRINGGRAPH_NO_GIT=1`，读取当前工作目录中的未提交/未跟踪源文件；仅传上游的 `--no-git` 在本次版本中未生效。构建时增加工具内部的 npm 自引用链接，用于工作区模块解析。

本接入没有增加 Maven 依赖，也没有修改 `pom.xml` 或业务源码。移除接入时，先停止图谱服务，移除项目 `.codex/config.toml` 中这两个服务器配置，再按需删除 `tools/springgraph` 和 `.springgraph`，并移除对应的 Git 忽略规则和 `AGENTS.md` 图谱说明。
