# TradeResearch — 上下文

> 领域语言、架构概览、开发约定。供 Agent 和开发者参考。  
> 架构决策记录见 `docs/adr/`；因子研究架构的审计证据、缺陷清单与改进队列见
> [2026-09-30 因子研究架构审计](docs/audits/factor-research-architecture-audit-2026-09-30.md)。

TradeResearch 以 Manager 的 Run/Job 生命周期管理研究与回测；Alpha Rust 负责因子计划，
Nautilus 负责行情回放、撮合、持仓和账本。Lightweight Charts 是 React 界面的渲染底座，
Highcharts 按入口逐步退出。
依赖、迁移顺序、署名与回退约束见 [ADR-161](docs/adr/161-react-chart-workbench-lightweight-charts.md)。

---

## 这是什么

TradeResearch 是面向期货及多资产类别的量化研究与交易平台，目前支持中国期货市场，
并可扩展到多品种、多频率、多数据源。它提供：

- **因子测试** — 多因子 IC 分析 + 分组收益回测
- **多因子分析** — 相关性矩阵、因子合成、IC 热力图、分层回测
- **自定义因子编辑器** — 可视化 DAG 编辑器 + 代码编辑器
- **价格查看器** — 原始 OHLCV / 价格序列可视化
- **因子计算** — Alpha 拥有表达式与算子语义，并用 Rust 计划执行；自定义因子由平台持久化

开发环境约定见 `docs/development-environment.md`；当前标准环境为 Conda `GTHT`。

---

## 领域概念

### Research Workspace / Run / Job / Agent WorkflowRun

异步研究不归浏览器页面所有。`session_uuid` 只负责认证，`page_uuid`/`view_uuid` 只用于
当前 UI/runtime 隔离；`workspace_id` 只标识稳定的研究工作上下文，不声明因子家族、
具体因子或因子集合。可编辑的试验草稿配置可以归档在该上下文中，但它不是研究对象
范围。一次冻结配置属于 `run_id`，具体
回测、IC、因子评估或类型分析属于独立 `job_id`。关闭页面不会取消任务，取消只能显式
发生。worker 只接收可序列化 RunSpec 和 planning 后冻结的 ExecutionPlan，不读取页面运行时
对象或 `page_factors`。Web 与 CLI 统一通过 `/api/test-authoring/workspaces`、`/api/runs`、
`/api/jobs` 管理生命周期。SQLite 只保存低频权威事实；实时 progress/SSE 和行情缓存
属于单机 job daemon 内存，完整曲线/明细属于显式保留的文件 artifact。完整决策见
ADR-037、ADR-038、ADR-039。

Agent 批量研究的 ref 预检、独立台账与断点恢复见
[研究矩阵跑批](docs/agents/research-batch-experiments.md)。

Workspace、Research、ReportBranch 和 Run 正交：Workspace 是可变执行配置环境；Research
是协作根对象；ReportBranch 是报告正文的一条版本线；Run 冻结一次研究/回测输入；Job
记录实际执行。Agent 工作流复用现有对话、Profile runtime、ResearchRun 和 Job，不要求图结构、
节点义务或固定执行拓扑。普通研究、报告、ReportBranch、Run、Job 与因子数据各自独立保存。
Research Graph 已由 ADR-156 定义为一次性移除范围，不是当前产品能力；它的历史状态不迁移。
见 [ADR-156](docs/adr/156-retire-research-graph-agent-workflow.md)。

ReportBranch 的稳定身份、跨 Profile/服务器访问和 Report 章节协作按 ADR-149、ADR-154
演进，不以执行 Workspace 或服务器位置作为内容身份。保护样本和统计约束须独立证明价值，
并归 Research/Run 的可选合同；不得依赖 Graph 路径。

样本用途通过 Run 的可选 `sample_use` 合同表达，分开声明 `purpose` 与 `protection`；
`open` validation 不自动成为一次性 holdout，`sealed` 比较冻结比较 ID 和完整 RunSpec 成员哈希，
并在同一写事务内按 owner、日期范围和精确产品成员检查历史暴露。这个合同只约束样本访问，
不代替真实执行的统计方法或研究判断。新 Run、Evidence 和报告不要求 TrialPlan；历史
TrialPlan 记录保留只读读取路径，不再提供创建或绑定入口。细节见
[ADR-157](docs/adr/157-run-sample-use-without-trial-plan.md)。

### Agent Assistance Document

需要智能体协助填写的页面注册一个版本化结构文档及其 schema、导出、校验和原子导入
Adapter。Profile Agent 通过短期页面通道一次读取或替换完整文档，不逐字段操作 DOM。
测试页面文档中的 `configuration` 与随后 RunSpec 冻结的 `configuration` 使用同一结构；
RunSpec 只额外增加不可变身份、解析结果和执行元数据。其他页面分别使用因子家族、因子或
辅助分析草稿文档。导入必须携带页面 revision，冲突时不得覆盖用户的新修改。

### IC 核心测试与附加分析

IC 的一个核心测试单元由产品范围、冻结因子、前瞻收益期、入场 Delay、IC
方法和收益定义共同确定。批量选择会显式展开为核心测试矩阵并按内容地址去重；
产品范围仍是 Job 边界，矩阵单元不是 Job。滚动统计、分期诊断、重采样、
分组组合与持有期半衰期属于消费核心结果的附加分析，权威表示是后端注册的
类型化无环图，界面树只负责展示。图像、表格和保留策略属于输出请求，不是分析
节点。RunSpec 在界面统一显示为“运行配置”，冻结上述执行语义而不冻结界面
排序、聚合和折叠状态。完整决策见 ADR-132、ADR-133。

### 查看因子序列

`factor_evaluation` 是与 IC、回测平行的测试类型，不属于“单因子测试”或“单因子
家族测试”容器。它冻结一个因子引用、一个产品范围及数据源/时间配置，生成可保留的
因子序列 Job 结果。测试台、因子详情入口、智能体辅助文档和 CLI 均使用同一个测试
类型与 RunSpec；Job 结果页由 React `web/app/src/components/job-detail.tsx` 组合，
因子序列图表位于 `web/app/src/components/factor-results.tsx`。完整决策见 ADR-143。

### 因子 (Factor)

从市场数据（价格、成交量、持仓量）计算出的量化信号。用于预测未来收益或对品种排序。每个因子是 `FactorFamily` 的子类。

因子名前缀对应类别：

| 前缀 | 类别 | 示例 |
|------|------|------|
| **Mm** | 动量/趋势 | `MmRet`、`MmRSI`、`MmMACD`、`MmTrend`、`MmDMI`、`MmMABreak` |
| **Oi** | 持仓量 | `OiChgRat`、`OiChgRatio`、`OiHedgePressure`、`OiNetBuild`、`OiPriceDiv` |
| **Vl** | 波动率 | `VlATR`、`VlCV`、`VlRetStd`、`VlVolRatio`、`VlYZ`、`VlGK` |
| **Vp** | 量价关系 | `VpAmihud`、`VpLiquidity`、`VpTurnoverAccel`、`VpVolPriceCorr` |

### 品种 (Product)

可交易的期货合约（如某个商品期货品种）。定义在 `sources/LocalCNFutures/CNFutures.py`。品种被组织为 `CategoryTree`（板块 × 夜盘时段）。每个品种对每种可用 `DataFreq` 有一个 `DataMeta` 实例（如 `product.MIN1`、`product.DAY1`）。

### 冻结产品范围 (Frozen Product Scope)

一次 Run 使用的产品选择属于 configuration 的共享不可变对象。分析与策略只引用
selection ID；`shared.product_selections` 保存唯一的规范路径，现场产品分类保存完整
定义，已有分类保存稳定元数据与定义哈希。数据源由配置中的稳定 ID 引用；字段映射、
命名方案、能力声明和在线状态属于执行版本的数据源注册表，不复制进 RunSpec。完整决策见 ADR-116。产品定义与提交时精确成员快照见 [ADR-148](docs/adr/148-product-definitions-and-submission-snapshots.md)。

### 行情数据源声明 (Market Data Source Declaration)

每个 `sources/<Source>` 模块负责声明自己的可见运行位置、支持产品、数据形态、采样方式、频率、市场深度、交付方式、当前可用性和执行适配器。Manager、客户端目录、可用性审计与测试配置只投影这份声明，不按数据源名称猜测能力，也不在界面或服务层为某个供应商硬编码 MIN1、DAY1、L2 或实时/历史语义。历史 K 线 provider 与实时 connector 可以属于同一声明，但只有具备历史执行适配器的成员才能进入历史 IC/回测数据源选择器。

Nautilus 行情适配器由具体数据源成员声明，并对该成员的物理列、时间戳单位、bar 时间语义、交易日历需求和产品范围负责。通用注册器只校验并冻结来源声明，不内置某供应商的列名或日期规则。当前 LocalCNFutures 合约 DAY1 的 `TRADING_DAY` 是日期标签，结算价列和交易日收盘时间来自该来源的适配器；这些语义不能推定为其他来源的通用能力。新来源必须声明并验证自己的适配器，才能进入 Nautilus 执行链。

研究执行以数据源的稳定身份 key 加产品、频率、字段和日期范围标识所选行情输入。同一数据源内部的行情可以追加、修订或实时变化；新计算应读取该源当前提供的数据，不得因源内数据更新而要求平台冻结旧字节。数据源自身管理数据版本、保留、刷新与缓存失效；平台不要求统一 immutable revision、内容哈希或 DataSnapshotManifest。Availability profile 记录某次检查中的 source 身份与覆盖观察，不代表行情内容快照或逐字节可重放。只有当数据源自己提供历史版本读取能力时，才可使用该源自己的版本引用。详见 [ADR-158](docs/adr/158-source-identity-and-source-managed-market-data.md)。

### 因子族 (FactorFamily)

含参数的表达式模板。两种使用方式：

1. **声明式（推荐）** — 子类重写 `factor_expr()` 静态方法，返回 `FactorExpr` 表达式树。参数从 `ParamRef` 节点自动收集。
2. **命令式** — 直接传入 `expr=` 和 `extra_params=`。

核心方法：`get_factor(**params)` → 已解析的 `Factor`。IC、因子序列与回测是独立 Research Job；FactorFamily 不提供旧的一键分组回测入口。

### 已解析因子 (Factor)

参数全部解析后的 `FactorFamily` — 不再含有 `ParamRef`。由 `FactorFamily.get_factor()` 创建。其表达式树被剥离外层 SignalAlign/Neg 后分为：
- `_func_expr`：含取反的纯因子逻辑
- `_source_expr`：不含取反的因子逻辑

计算结果缓存在 `_source_data`（原始高频数据，未对齐）和 `_data`（信号对齐后）。继承 `UniqueObject` — 相同 structural key = 同一实例。

### 表达式树 (FactorExpr)

规范图类型、算子别名与表达式身份由 Alpha 的 `alpha.factor` 管理，位于
`vendor/py-alpha-lib/py-binding/python/alpha/factor/`。TradeResearch 的
`tools/factors/authoring.py` 只组合公共作者 API；具体适配器位于
`tools/factors/adapters/alpha/`，绑定本地 `DataColumn`、Bundle `DataColumnRef`、产品频率、窗口单位
及展示信息。Alpha 仍拥有节点、算子语义和别名；TradeResearch 不另行实现因子数学。图由 Alpha 编译为 Rust 计划，再返回研究所需的
"品种 × 时间" 结果。

### 因子执行后端 (Factor Execution Backend)

Alpha FactorExpr 是唯一作者接口，执行方式属于编译器后端：

- **Batch backend**：Alpha 计划对完整历史区间计算；TradeResearch 负责冻结输入并绑定数据源列。
- **Incremental backend**：Alpha 的有状态 Rust kernel 随行情或完整横截面逐 Bar 更新，
  Nautilus Actor 发布结果供策略消费。

增量数值状态的唯一实现是 `alpha-algo::FactorPlanKernel`；Alpha 的表达式与算子
按 `alpha.factor/expression/`、`alpha.factor/operators/`、`alpha.factor/compiler/`
分层，TradeResearch 的增量计划编译、状态执行和数据源输入绑定分别位于
`tools/factors/adapters/alpha/planning/incremental.py`、
`tools/factors/adapters/alpha/execution/compiler.py` + `execution/incremental.py` 与
`tools/factors/adapters/alpha/inputs/`。批量根执行与共享 DAG 缓存在
`tools/factors/adapters/alpha/execution/batch.py`；产品联合时间轴在
`tools/factors/adapters/alpha/inputs/timeline.py`。Alpha 评估会话与来源频率选择
位于 `tools/factors/adapters/alpha/evaluation/`；旧的通用 `tools/factors/evaluation/` 层级已移除。
实际内置家族回测中，
Nautilus Rust Catalog/DataEngine 将 Bar 分发给共享 FactorActor，原生策略借用
发布结果，不经过 Python 因子回调。`native/traderesearch_nautilus_runtime/` 将
alpha 的 `adapters/nautilus`（包含阈值/分组公共策略）与 Nautilus 组合为
同一个扩展，不让 Nautilus core 依赖因子库。行情读取、
撮合、持仓、费用及账本仍由 Nautilus 管理。状态及验收边界见
[ADR-180](docs/adr/180-factor-boundary-input-and-shared-session-windows.md)。正式回测使用 Alpha Rust
因子计划与 Nautilus 撮合，不走已退役的旧 Python 回测执行器；旧 Job worker 的切换状态见
[ADR-162](docs/adr/162-nautilus-execution-and-results.md)。

逐点、固定 Shift、有限 Rolling 和横截面算子可以拥有两种等价 Implementation；
不支持增量 kernel 的算子必须在编译阶段报错，不得静默调用 batch backend。依赖
Order、Fill、Position 或 Ledger 的路径状态不是市场 FactorExpr，应实现为策略状态、
Risk Module 或 Analyzer。`NextReturns` 是事后评价 label，不得进入因果回测信号图。
完整决策见 ADR-022。

### 信号对齐 (SignalAlign)

原始因子值在数据源频率（如 1 分钟）下计算，然后对齐到信号频率（如日频）。
`scope_anchor` 决定信号网格的相位：盘中可从作用域起点、终点或冻结的本地时钟生成；
日频默认锚定冻结交易日收盘，也可用 `daily_basepoint` 指定日内时钟。
`basepoint=last/first` 分别选择目标前最后一个或当前区间第一个已观测值；
`include_current=false` 排除时间戳恰好等于目标的值。`partial=emit` 只对已关闭的有限作用域
生效，不能把有限输入批次的末尾当成收盘。`end_session_skip` 仅在确实观察到配置的间隔后
重置基于观测 Bar 的采样节奏。

交易日标签只能分组，不能证明交易日已经收盘；空 `TradingDayScope` 必须从冻结日历取得
session 边界。缺少边界时，`scope_anchor=end` 和未指定时钟的盘中日频采样必须 fail closed，
不能用当前前缀的末行推断收盘。日频源（`source_freq=1D`）可直接按源日线采样，但每个交易日
必须恰有一根源 Bar。这样批量预计算与增量回放都不会因未来 Bar 到达而重定已发信号。

数值采样由 Alpha 的 Rust 矩阵 Plan 与 Rust 增量 Plan 执行；两者都只使用目标时刻及以前
可用的源值。TradeResearch 可在回测中选预计算或逐事件增量模式，不能落回 Python 算子计算。

### 策略意图 Policy (Strategy Intent Policy)

StrategyBook 为每个 strategy 解析一个 Strategy Intent Policy。Policy 把已对齐因子和
当前策略状态转换为目标权重或显式订单增量意图；分组、阈值状态和多空组合是平行的
内置 Policy。选择、入场或退出状态不直接表示下单数量，默认订单管线始终用目标仓位
减当前仓位得到交易增量。实时回放与预计算 Adapter 必须执行同一种 Policy 语义。

### 横截面选择计划 (Cross-sectional Selection Plan)

可编译的策略选择计划由 `screen`、`rank`、`split`、`top`、`bottom` 等通用工具组成。
事件 Adapter 用于逐步审计，向量化 Adapter 用于批量加速；两者必须输出相同 membership。
分组 Policy 是标准选择计划加调仓和分配工具的内置组合。`product_mask` 始终在完整分桶后
取交集，不参与 screen 或重新排名。

### 异步产品窗口 (Session-aware Window)

产品组中的品种可能拥有不同日夜盘时段；统一面板因此会包含某些品种原始数据不存在的填充位置。当前没有权威计划时段来源，因此窗口语义以原始观测为准：

- `observed_mask` / `data_present_mask`：原始数据在该产品、该时点确实存在 bar；默认交易位置判断只依赖该 mask。
- 同 `observed_mask` 的产品组沿用普通固定 bars 的 `shift` / `rolling` 快路径。
- 不同 `observed_mask` 的产品组把各列已观测位置压紧后，按各产品换算出的 bars 分组矩阵计算，再将结果散回原索引。

`DataMeta.day_periods` 继续用于将日倍数与盘中余量解析为每个产品的窗口 bars。真实缺失 bar 与非交易位置在缺少计划时段数据契约时均视为未观测位置。完整决策见 ADR-007。

### 派生市场数据产物 (Derived Market Artifact)

主力展期、复权连续、次主连和期限结构由数据源注册为
`(provider, artifact_name, variant)`。核心 coordinator 统一负责跨平台锁、
staging 原子发布、依赖顺序、后台 ensure，以及 SQLite 状态/覆盖元数据；
大型时序事实继续存 Parquet。`roller_info` 表达连续合约选择与复权，
`term_structure:listed_contracts` 表达每日真实合约到期曲线，二者不可混用。
数据源拥有独立 source/artifact storage root。完整决策见 ADR-016。
LocalCNFutures 已完成迁移；运行时只读 provider-scoped canonical path，不再探测
旧全局目录、旧文件名，也不保留一次性迁移脚本。

### 因子数据缓存

去重层：相同表达式树（按 `structural_key`）产生相同结果 — 只算一次，全局复用。
- `Factor._source_data`：表达式求值的原始结果（高频，未对齐）
- `Factor._data`：信号对齐后的结果
- `alpha.factor.IntermediateResults`：显式选择的中间输出引用；按节点身份查询，按运行隔离
- `FactorEvaluationSession.results`：仅持有当前可交互的 `FactorRunResult`；IC scratch 因子及被同 alias 新结果替换的旧因子必须及时释放

### 中间因子 (Intermediate Factor)

因子树中的命名子表达式。`as_intermediate(name)` 是 alpha 的非计算节点注解，
不改变计算身份或自动保存历史；规则是相同名称必须映射到同一节点身份，否则报错。
公式排版、嵌套参数作用域、模板/参数值公式与各层查询索引均由 alpha 提供。
TradeResearch 仅适配字段、管理版本和显示结果。显式请求的中间输出与根结果在
同一 DAG 中计算；流式查询只保留最近帧，批量图表/IC 必须显式收集所需序列，
不得跨品种、时间范围或独立运行复用结果。

### 参数空间 (Parameter Space)

一个因子族的所有可调参数的取值域。由 `ordered_param_deps`（含 `$F`、`$Rev`、`$P` 等）定义维度，每个维度有默认值和取值范围。参数空间的每一点对应一个具体的因子配置（一组参数值），通过 `get_factor(**params)` 实例化。

### 向量化批量计算 (Vectorized Batch Evaluate)

不将参数配置逐个 `resolve → Factor → evaluate`，而是在表达式层面将 `ParamRef` 替换为 `ConstExpr(np.array([...]))`，使 `evaluate()` 的返回 DataFrame 天然携带参数维度（shape: 参数数 × 品种 × 时间）。算子层（RollingOp、ShiftOp）通过广播机制支持数组 window/periods。详见 ADR-004。

---

## 架构总览

```
start_server.py          ← 入口：Flask + Waitress + 热插拔重载
│
├─ server/               ← HTTP 层（Flask Blueprints）
│  ├─ auth.py            ← 登录/登出/会话
│  ├─ admin.py           ← 用户与机构管理
│  ├─ modules/
│  │  ├─ single_factor_test/  ← IC、分组回测与研究任务执行 API
│  │  ├─ custom_factors/      ← 因子领域内部实现（公开入口见 /api/factor-library）
│  │  ├─ products/cn_futures/ ← 期货领域内部实现（公开入口见 /api/product-library）
│  │  ├─ shared/              ← 共享工具
│  │  └─ templates/           ← 运行配置模板 API
│  └─ services/          ← 业务逻辑（无 Flask 依赖）
│     ├─ factor_registry.py   ← FactorFamily 加载 + 三级缓存
│     ├─ product_tree.py      ← CategoryTree → Fancytree JSON
│     ├─ data_dictionary.py   ← 全量字段清单（SOE 合规审计）
│     ├─ accounts.py          ← 用户账号 CRUD
│     ├─ user_storage.py      ← 用户级文件存储
│     ├─ runtime_state.py     ← 当前用户上下文
│     ├─ api_response.py      ← 统一响应格式
│     ├─ http_auth.py         ← HTTP 认证中间件
│     └─ manager/services/technical_docs.py ← Manager 7998 的公开技术文档编译器
│
├─ tools/                ← 核心引擎（无 Flask，无 HTTP）
│  ├─ factors/
│  │  ├─ FactorFamily.py     ← 含参数因子模板
│  │  ├─ Factors.py (Factor) ← 已解析因子 + 运行缓存
│  │  ├─ authoring.py        ← 面向因子源码的 TradeResearch 公共作者 API
│  │  ├─ adapters/alpha/     ← TradeResearch 数据边界到 Alpha FactorExpr 的适配实现
│  │  ├─ evaluation/         ← Alpha 计划输入绑定、求值会话与结果适配
│  │  └─ Parameters.py       ← 因子专用参数类型
│  ├─ data/
│  │  ├─ DataColumn.py       ← 枚举：O/H/L/C/V/TO/OI/…（含 DataColumnMeta）
│  │  ├─ DataFreq.py         ← 频率枚举（1m、5m、1h、1d、…）
│  │  ├─ DataMeta.py         ← Product×Freq DataFrame 封装 + IdleResourceManager 缓存
│  │  └─ DataSource.py       ← 数据源注册表
│  ├─ products/
│  │  ├─ Product.py          ← 品种基类
│  │  ├─ Futures.py          ← 期货扩展
│  │  ├─ AdjustableTermStructure.py ← 期限结构支持
│  │  ├─ product_utils.py    ← 品种辅助工具
│  │  └─ categories/         ← 分类树基础设施
│  ├─ parameters/            ← 通用参数系统
│  └─ base/
│     ├─ UniqueObject.py     ← 按 alias 全局单例
│     ├─ IdleResourceManager.py ← TTL DataFrame 缓存（5 分钟闲置 → 回收）
│     └─ User.py             ← 用户模型
│
├─ factor_family_sources ← 公共 FactorFamily 源码的 SQLite 注册表
├─ sources/              ← 数据源实现
│  └─ LocalCNFutures/    ← 本地中国期货数据管线
├─ static/               ← Manager 共享图标、配置与第三方资源
├─ Settings.py           ← 全局配置（日期、路径、比例等）
└─ docs/
   ├─ adr/               ← 架构决策记录
   └─ agents/            ← Agent 技能配置（issue 跟踪器、triage、领域文档）
```

---

## 因子引擎约定

### 表达式树模式

- **声明式因子**：`factor_expr()` 返回 `FactorExpr`，参数自动收集
- **ParamRef**（`$F`、`$Rev`、`$P`）由 `FactorFamily._resolve_expr_params()` 解析为 `ConstExpr` / `ColumnRef`
- **SignalAlign** 在信号频率上包裹已解析表达式，反转因子再包裹 `Neg()`
- **Factor.__new__** 剥离外层 SignalAlign/Neg 得到 `_func_expr`（含取反）和 `_source_expr`（不含取反）

### 缓存策略

1. `_factor_family_cache` — 公共因子全局单例（线程安全）
2. `_custom_factor_cache` — 自定义因子按用户缓存，键为 `(username, id)`
3. `_chinese_names_cache` — 因子描述一次性加载
4. 本次运行 shared cache 按 `structural_key` 去重；alpha `IntermediateResults` 只保留显式请求的输出引用，流式仅最新帧。旧 `_intermediate_factor_data` 不再写入
5. `IdleResourceManager` — DataFrame 缓存，5 分钟 TTL，namespace=`datameta`

IC / 分组测试结果的保留边界见 ADR-008：保留最新图表与分组详情所需结果，不保留内部 scratch 或重跑后被替换的大表；页面暂时未显示不等于可删除提交。

单因子页面中的产品提交运行时状态以 `page_uuid` 隔离；提交增删改排与列表同步不得跨页返回或修改 `FactorEvaluationSession`。完整决策见 ADR-009。

### 命名约定

- 冻结对象使用带版本的 `factor:v2`、`factor-family:v2` 或 `factor-set:v2` 引用；alias 只是展示和解析输入，
  不是持久身份。
- 尚未冻结的运行时因子/因子族使用 `runtime-factor:*` 或 `runtime-factor-family:*` 名称，具体 owner 由显式
  `owner_ref` 或运行时上下文决定。
- 内部运行时上下文仍接受 `$COMMON` 作为公共 owner 的历史别名，但新的冻结引用和公共对象登记统一使用
  `public`；不能从对象名称反推 owner。

---

> 任务跟踪以 [GitHub Issues](https://github.com/maix00/FactorTester/issues) 为准。

### 因子集合历史

因子集合的逻辑登记与成员冻结版本分离；新增、移除成员记录分页事件，退出登记不清除历史。历史成员通过集合权限读取精确源码版本，不能从历史重新投影当前因子目录。见 [ADR-153](docs/adr/153-factor-set-membership-history.md)。
