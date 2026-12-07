# ADR-188：执行节点、来源安装与可移植数据需求

状态：拓扑及身份合同确定；中立匹配合同与部署环境修正已实施，远程调度尚未实施。
跟踪 #448；取代 ADR-187 将 Manager server_id 当作缓存设备身份的单节点假设。
审计基线 215b2619b，2026-10-28 Asia/Taipei；工作区有其他所有者的未提交修改。

## 用户确定的拓扑

一个 Manager 管理本机或远程的执行节点。执行节点安装测试服务与数据源，不要求另起
Manager。不同执行节点安装的同一 Bundle 是不同数据源，包括同一物理主机上的两个
独立节点。Bundle 包的逻辑 ID 不因换机而改名；具体来源身份包含节点与安装身份。
RunSpec 与具体来源解耦，以同一产品、同一 Bar 类型的数据需求匹配兼容安装。

| 身份 | 责任与生命周期 |
|---|---|
| manager_id / authority | 认证、权限、Job 权威与调度控制域 |
| node_id | 稳定执行环境身份；独立节点不得共用，不从 IP/端口/hostname 推导 |
| service_id + deployment_ref | 节点内服务及其准确实现版本；端口仅为路由属性 |
| bundle_id + version + metadata fingerprint | 包及适配实现元数据；不是行情内容摘要 |
| installation_id + node_id + authority + owner | 节点上的安装；同包多安装显式区分 |
| source_ref | 安装及 member 的稳定引用，包更新不改变安装身份 |
| storage domain | 同内核、同底层文件及可信缓存的作用域；既不等于 Manager，也不等于节点 |

客户端、Manager、服务与执行节点有各自的发布和升级周期；版本号不要求全网相同，
客户端版本差异本身不能改变用户所在的 Manager/节点拓扑。远程执行按协议与能力
兼容性选择节点，并冻结实际执行节点的构建身份；仅在同一进程内要求 native 扩展
与 Nautilus 核心库 ABI 相容。当前远程调度能力状态见本 ADR 状态与验收记录。

同一主机可以有不同节点，共享缓存域也不会合并来源身份。Docker Desktop 虚拟机与
macOS 原生进程属于不同内核域。声明相同 storage domain 不能自动证明物理页共享。
Compose 使用 TR_EXECUTION_NODE_ID 声明节点，TR_SHARED_STORAGE_ID 映射缓存 device；
FACTORTESTER_SERVER_ID 继续只表示现有控制权威。未执行部署或改写现存环境文件。

## RunSpec、匹配与执行冻结

RunSpec 的 BarRequirement 只保存规范产品引用、instrument-independent Bar spec、
价格口径、Bar 时间/可用时刻合同、所需字段与输入区间（包括 warmup）。它不含 Bundle、
节点、本地路径或源修订。相同需求在不同节点具有相同 requirement_ref。

同一产品及 Bar spec 构成候选等价基础；raw/复权、LAST/BID/ASK、Bar 起止/可用时刻不一致
不得冒充相同语义。Bar spec 使用来源声明的规范完整类型，不能只比较 MIN1 显示标签。
匹配不验证价格逐字节相等，也不因匹配成功自动复用另一来源的缓存。

1. 既有认证的服务投影提供当前可用、授权可见的安装与能力元数据；目录不实例化插件、
   不读远程路径、不查询全部行情。元数据覆盖未知时不作为可直接执行候选。
2. 平台按测试类型、节点、产品、Bar 语义、字段与覆盖范围过滤；未知或不足的覆盖需要
   源侧有限预检后重新规划，不在这里猜测覆盖或静默选另一个来源。
3. 显式选择具体 source_ref。多个兼容来源都保留；重复身份/不兼容选择拒绝，不能按
   名称或列表第一项回退。选择与 RunSpec 分开进入 ExecutionPlan。
4. BoundBarInput 保存原需求、服务部署与安装包版本/指纹。执行端在加载前按当前已授权
   投影重新核对。包升级、部署变化、离线、覆盖缩小使原计划失效。
5. 每轮读回执记录源自己提供的观察修订及读取范围。可变行情依 ADR-158 由源管理；不强制
   引入跨运行字节冻结。来源若提供快照则按其专有引用处理。

traderesearch_data/execution.py 是标准库中立合同，匹配仅运行于规划/执行准入阶段，
不进入逐 Bar 路径；不新增数据库、注册中心、调度器或另一个行情加载器。权限过滤及
注册真实性由现有 Manager/队列接入负责，调用纯合同函数不授予权限。

## 后续实施顺序与验收

本批尚未把新合同接入正在修改的 RunSpec 编译器、实际分发或前端，不把新增类当作
远程拓扑已运行。现有 FrozenBundleInput 仍是旧接线；后续用本合同替换来源选择职责，
只保留源专有 mapping/related-members 回执，不能长期并存两套安装匹配权威。

1. 在现有节点/服务注册上区分 manager/node/service/deployment，并投影安装清单；更新
   必须带版本、心跳期限和撤销语义。Owner/权限变化时使候选及未执行计划失效。
2. RunSpec 编译输出需求，ExecutionPlan 绑定具体安装；预览、提交、重试及 worker
   加载共用上述合同。每种输入需全部匹配，不能只因测试类型兼容就接受服务。
3. 复用 Celery/RabbitMQ 和现有 Job 权威提供认证的领取、输入/源码获取、状态和结果
   提交。远程节点不能挂载 Manager SQLite；跨节点传输须明确记账与授权。
4. 把 host memory admission 与缓存租约放到已存在的 dispatch 生命周期；排队只有弱
   提示。不可变结果跨运行复用另需完整图、参数、输入与时钟身份；可变状态不共享。
5. 在两个独立节点（可以同主机）验收：同包来源 ref 不同，RunSpec hash 相同，显式
   重绑后结果一致；相同端口不冲突；离线/升级/权限变化不静默切换；包/数据修订语义分开。
   最后验证无额外 Manager、无远程 SQLite 依赖及峰值资源预算，再另行授权部署。

本批聚焦合同测试验证节点隔离、跨节点需求可移植、包升级后的计划失效、价格/时间/
字段/覆盖不一致拒绝与显式选择；Compose 检查只验证静态环境配置，不等于容器实测。

## 2026-10-28 接线进展（不是全项完成）

执行注册/Job RPC 使用 Keycloak client credentials + introspection，不使用转移节点的
自定义签名注册。服务 token 分别绑定 node_id/manager_id、API audience 与 scopes；
联邦 execution 的 principal 必须在该服务客户端的显式委托清单中，提交另需 submit scope。
旧 transfer 认证只保留给既有文件/对象传输，不能作为 execution 的降级认证。
服务令牌内省缓存上限 256 条、最长 5 秒，权限检查在每次调用执行；控制面调用不进入
逐 Bar 计算热路径。不同 realm 的通用 token exchange 不作已支持假设。

平台控制面提供联邦 execution targets、preview、submit；发现不要求远端已有业务端口，
不读取 Bundle 字节或逐一实例化插件。RunSpec 需求与 source selection 分离，预览绑定摘要
用于提交复核，worker 在加载前检查本地安装及实际 adapter/book type。节点只持私有元数据，
不挂载 Manager Job 数据库。既有 outbox/leases、Celery/RabbitMQ、报告权威继续复用。
远程 chart 通过节点 HTTP 读取、点数/字节预算约束，无同名本地 fallback。

真实隔离验收：Keycloak 26.0、RabbitMQ、独立 Celery worker、原生 Nautilus 公共策略，
T/TL 两个产品各 10,000 根 1m Bar（2024-01-02 至 2024-03-05，含预热），3 策略共享
1 FactorActor，无 Python factor per-Bar callback。两个 Manager/节点注册分别运行的
RunSpec hash 和成交摘要一致。Manager A 客户端经真实 B peer HTTP 完成目录、预览、
提交并运行成功；预览与提交 hash 一致，903 订单、5 报告附件摘要校验。
这不是公网验收、原研报复现或完整容量验收；目录和输入 fixture 预先准备，worker 时间
不包含安装与原始 catalog staging。采样 RSS 也不等于分配器精确峰值或全宿主总内存。

## 基础设施取舍

复用 Keycloak 认证/组/机构与受限管理员能力；复用 RabbitMQ 的确认、ACL、Federation/
Shovel（只在独立 broker 确有跨域投递需求时配置）。不新增消息中转器。Globus Compute
具备 endpoint/worker、任务执行和结果回传、资源/身份隔离能力，但依赖其托管服务，
与已用 Celery 重叠；只核对能力，不引入依赖。

参考：[Keycloak](https://www.keycloak.org/securing-apps/token-exchange)、
[RabbitMQ](https://www.rabbitmq.com/docs/federation)、
[Globus endpoints](https://globus-compute.readthedocs.io/en/main/endpoints/endpoints.html)。

仍需独立收尾：用户/组/机构层级的细粒度资源授权和 `/app` 管理 UI、可下载桌面节点的
签名发布、旧用户/页面/UniqueNameObject 权威的有序移除、实际本机/公网 Docker 发布，
以及 host aggregate admission/长回测容量。操作员 execution-node Compose 不能冒充
已经完成客户端安装功能。用户已新增本机/公网 Docker 配置部署授权；本 ADR 不授予
额外 Git 集成或迁移权限。

自动匹配是显式选择模式，当前限制在用户选择的一个 Manager 控制域内；按在线、权限、
全部产品/Bar/字段/输入覆盖共同匹配，使用稳定 route/source 顺序选取，不伪装成负载优化。
无完整匹配明确拒绝；预览展示实际绑定，提交复核绑定摘要，不把匹配失败当成手动模式。
手动指定节点则只显示其测试类型。三个前端入口按用户要求为执行位置、配置、结果。
新节点 Job 的读取/取消也走 Manager 控制面，复用现有 owner-scoped handlers；尚未接入
通用远程 SSE，前端明确使用既有轮询 fallback。真实 Keycloak HTTP 验证了结果/附件清单
读取与另一用户的 403，自动/手动任务的 RunSpec 与成交摘要对账一致。

## 2026-10-28：单一配置文档到真实远程策略执行

ExecutionPlan v2 是唯一可编辑文档，内含 RunSpec 意图和执行选择；工作区 payload_json
只是存储编码。自动位置解析使用同一产品组、时间与 Bundle 选择生成绑定，前端原子更新
文档和灰态位置，保存后重读仍保持同一绑定。提交重新匹配并校验绑定 hash；变化则拒绝，
不静默换节点。实际执行的冻结 RunSpec 会补全版本、策略来源和编译后的执行参数，
不应把编辑意图与冻结对象的字节相等作为验收条件。

`verify_remote_node_job --saved-plan --federated --automatic` 已包含真实保存/重读 API、
`prepare_run_context` 冻结、Keycloak、跨 Manager HTTP、RabbitMQ/Celery、Nautilus 与
CouchDB 报告回读。两产品各 10,000 根分钟 Bar，2024-01-02 至 2024-03-05，3 策略、
1 FactorActor，903 订单；worker 启动至结果回读 2.5174 秒，采样峰值 458244096 bytes。
成交校验与旧验收一致。回执 `/tmp/tr-saved-plan-20261028-p/receipt.json`。
这是隔离进程的真实策略链路测试，非部署后浏览器端到端验收，也非原研报完整预热验收。
发现并修复仅有公共模板绑定时漏编译，以及去重后的 Venue/路由读取缺口。

## 2026-11-04：显式来源准入盘点（#443）

`python -m scripts.server.execution_node_inventory` 读取明确给定的 Bundle 清单、
安装身份和至多64条产品绑定，再调用所选成员声明的 `execution_inventory`。
通用入口不理解 Parquet，也不自动探测网络来源；API、数据库和流式来源由其自身
实现检查。安装版本/指纹不一致时，在激活源代码前拒绝。

LocalCNFutures 的 ContractMIN1 实现只读取所选物理合约的 Parquet footer，
累计 footer 上限8MiB、单文件1024 row groups；未知统计、错误时间单位、缺文件、
路径越界及超限均逐对象报告，不创建可用 offer，不删除原对象。报告保留
Manager/节点/owner/installation/Bundle/member/product 全部身份。覆盖只是 footer
边界，不证明中间无缺口，也不证明历史交易规则、换月或原研报回测已经可运行。
DAY1 未由该 inventory 实现声明。

输出是 dry-run 候选，复用现有 `BarOffer` 和 `runtime_adapters` 格式，未创建新注册或
同步协议，不自动写运行节点描述、不写 Keycloak、不在心跳或列表读取时重复盘点。
注册节点的使用权限仍由 Keycloak 中的精确 execution_node 资源决定；Manager 管理权限
不能替代节点 use 权限。缺少资源时应显式配置和审查授权，禁止在心跳中恢复被撤销的授权。

## 2026-11-06：跨来源换月比例输入与 Rust 预计算验收（#443）

换月比例的输入身份独立于信号 Bar 来源。冻结执行绑定逐列保留 Bundle/version/fingerprint、
member、installation、Manager、node 与产品/连续序列身份；Manager 按 Job owner、attempt、
活动状态及唯一绑定校验后，只向该列绑定的在线节点请求有界历史面板。信号节点与比例列
节点可以不同，不能根据同名 Bundle、列 token 或节点顺序回退到别的来源。Bundle reader
负责返回其声明列的指定合约、日期区间和值，Manager 汇聚不重写来源数据。

读取按列批量发生，不进入逐 Bar 热路径。单次面板上限 4 MiB、累计 32 MiB、累计 100,000
行、128 个精确列引用；目标合约与日期区间由冻结换月路由及因子历史需求限定。普通数值
列直接读取前一可用交易日；复合 FactorParam 先由 Rust 面板计划一次求值，Nautilus 接收
最终 transition。运行时持续因子仍走 Alpha/Nautilus Rust 路径；Python 负责来源访问、边界
校验和构造有限输入，不执行因子算术。

本轮真实 LocalCNFutures T/TL 样本均实际发生 2403→2406 换月，并验收两个方案：
GenerateMain 默认（前复权、旧合约换月日收盘 / 新合约上一交易日收盘）直接读一个 CLOSE
面板；可参数化复合方案使用向后复权、Alpha FactorParam `SETTLE * 2` 作分子，以及新合约
上一交易日 `CLOSE` 作分母。每个场景均有 14 根信号 Bar、2 个物理合约、42 根执行 Bar；
默认方案每次换月只读取 60 行/约 5.1 KB，不做比例因子求值；复合方案读两份面板共
120 行/约 10.1 KB，Alpha Rust 计划只求值一次。两个方案都直接用 Alpha DSL 构造因子图；
预计算在 Nautilus 回放前生成 14 行因子值，增量模式在回放中计算。三次样本的增量/预计算
时间（秒，p50/p95）为：T 默认 `0.0582/0.1804`、`0.0516/0.0553`，T 复合
`0.0470/0.0471`、`0.0499/0.0512`；TL 默认 `0.0484/0.0485`、`0.0492/0.0579`，TL 复合
`0.0460/0.0488`、`0.0512/0.0541`。进程峰值 RSS 为 `1090502656` 字节（约 1.02 GiB）。
每组三样本的 p95 是最大观测值，OS 页缓存未控制；该窗口不构成全量回测容量或线上 p95
承诺。默认轨迹 SHA-256：T
`92e696a6ef25a5417f27e0a686d6f55a0f48d1b6fb089f3712421f877d6f53a1`，TL
`403178d86cd91207065be07eec58591b6769749f6089d7673ee88a71a0b771a1`；复合轨迹：T
`226c660dbca0b8dbe05b9fc4290000ee60056ce3e7080545ae9e1d5b6c1eccb8`，TL
`25ddf0ae41251a22a839fa3e6df95f94a23f19f3c5c2ec4eb3b628537c5a69cf`。四个场景的两模式
轨迹、订单与成交均一致。真实交易输出来自 NautilusTrader 2.0.0rc8；RunSpec 集成测试
覆盖冻结因子解析、Manager 精确绑定读取、Alpha Rust 比例计划到 Nautilus 回放入口的传递，
跨节点 HTTP 使用受控 Client 模拟两个 Bundle/节点，不代表物理分离节点间的端到端联网验收；
本次真实 T/TL 行情仍来自本机单 Bundle。

这项验收扩展了已经存在的 Bridge Alpha Rust 预计算路径，并没有把预计算首次加入 Bridge。
旧回测框架仍被多个活动研究、Job、策略与记账模块导入；T/TL 换月等价测试不足以证明
账户结算、费用、保证金、容量限制、分组调度和历史 Job 行为已全部迁移。移除整个旧框架
仍须逐项补充 Nautilus 等价覆盖并迁移这些活动调用；不得用删除目录、拒绝配置或本节的
局部等价结果冒充完成退役。旧换月回执比例字段及 LocalCNFutures 的源端比例预取已从新
Bridge 路径移除，历史冻结结果读取不依赖该字段。

### 2026-11-15：旧回测路径退役状态

上面关于活动模块仍导入旧框架的内容是 2026-11-06 的历史状态，已由 ADR-162 的
2026-11-11 退役记录取代，不是当前删除门槛。当前代码树已移除旧 Python 回测源码和测试、
旧因子算子包及旧 Manager 前端入口；`tests/server/test_backtest_retirement.py` 明确检查这些
模块和目录不可导入。旧版回测 RunSpec 只保留只读拒绝边界，不会转入旧执行器。

`server.modules.single_factor_test` 仍承载当前 IC、因子分析、配置和 Job API；命名空间仍在
不表示旧回测框架仍在运行。历史 T/TL Job 的完整因子与订单账本差分仍未验收：公网 Manager
已能读取原 Job 的附件清单，但本轮 7997 文件读取遇到 TLS EOF，未取得完整附件内容。该历史
数据验收未完成，不改变旧执行路径已经退役的代码事实，也不能被当前本机回放替代。
