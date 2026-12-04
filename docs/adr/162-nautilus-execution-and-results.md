# ADR-162 — NautilusTrader 执行内核与 FactorTester 控制面

状态：作为 Issue #443 的目标架构执行；生产切换和发布仍按独立验收与授权处理。

## 决策

每台服务器一个 FactorTester Manager（7998）继续拥有认证、用户、研究对象、
Run/Job、服务发现、配额、报告挂载和 Web/CLI 入口。Manager 管理的业务端口
只提供数据和执行 API，不启动第二个 Manager、控制库或任务权威状态。本机
内网最终仅运行 `feat` 对应的一个业务实例；公网最终仅运行 `main` 对应的
8000 业务实例。过渡期间若已有历史 Job 指向旧端口，Manager 仍须能读取其
冻结结果；停止旧端口不等于删除 Job 或迁移其身份。不得为了实验长期增加
业务端口或部署版本。

NautilusTrader 是目标交易领域内核。它拥有 `Instrument`/`FuturesContract`、
行情事件与 Parquet catalog、历史回测、实时行情上的模拟成交、订单/持仓/
账户/风控及实盘执行适配器。并行 BacktestNode/LiveNode 每进程至多一个，
每个执行进程设硬内存和 CPU 上限；Manager 和 Web 进程不装载整段行情。
连续期货的换月输入由数据供应者提供，NautilusTrader 不负责发现中国期货
主力合约；连续行情不等于可以直接下单的合约。

`alpha.factor` 是因子表达式、参数、算子及 Rust 批量/增量执行的唯一所有者。
TradeResearch 负责带来源身份的 `DataColumnRef`、Bundle/member 能力解析、参数
冻结、RunSpec 和历史研究对象；它不得继续实现第二套因子算子或旧回测执行框架。
NautilusTrader 负责行情事件、订单、撮合、账户、持仓和风险等交易生命周期。
回测策略由 NautilusTrader 的 `on_bar`/`on_data` 驱动，在同一执行进程内消费
alpha Rust 因子运行时发布的值；浏览器不重算因子，也不把完整因子矩阵作为交易
权威信号。预计算因子只用于撮合开始前的 Rust 批量执行与逐层验收，不引入第二套
算子实现。
回测 RunSpec 以 Nautilus `Venue` 为账户配置边界：每个配置的 Venue 创建一份
模拟账户，持有独立的初始余额、订单、持仓和撮合状态。多个策略可以绑定同一
Venue 并共享这份账户状态；一个 Strategy 也可以向多个 Venue 路由订单。
策略与 Venue 是多对多路由关系，策略不是账户所有者。Nautilus `Portfolio`
提供按 Venue/Account 查询账户和组合状态，不会把各 Venue 的现金自动合并成
可跨场所使用的资金池。

### 测试生成物

每种测试类型注册自己的可选生成物，并声明支持运行时生成、事后生成或两者。
Web 和 CLI 使用同一注册表，服务端按当前测试类型和请求阶段校验。
新配置默认不选生成物，用户逐项选择。回测报告、订单、成交、持仓、账户、
换手率和因子序列各有独立选择，所选身份保存到 RunSpec。
同一输出的下载格式和完整性回执随该输出登记。Job 状态与运行摘要由任务系统维护。

### Nautilus 连续期货能力与 FactorTester 边界（2026-11-05）

Nautilus 上游已经支持连续期货 `RequestBars`/`SubscribeBars`：调用方提供按时间
排序的换月表（真实合约 ID、换月时刻、前后价格），引擎按合约切分输入并支持
前/后向价差与比例调整。该能力可用于 FactorTester 后续替换兼容的数据拼接路径，
不应重复实现一套通用 Nautilus 连续 Bar 引擎。固定源码也包含此能力，见
[`continuous_futures.md`](../../vendor/nautilus_trader/docs/concepts/continuous_futures.md)。

上游明确把换月表留给调用方：它不发现主力、不选换月合约，也不推断换月价格。
转换字段含生效时刻，但没有独立的历史可知/发布时间；所以仅选择 `FORWARD_RATIO`
或其他调整模式，不能证明转换表在当时已经可知。比例模式还会将价格与因子转为
`f64`，高精度品种的结果可能不同于 Decimal 运算。正式点时回测仍需 FactorTester
保留来源、有效时刻、观测时刻、Bundle/member 身份，并在策略信号到达时检查路由
可用性。上游限制与精度说明见固定源码的连续期货文档。

FactorTester 的因果连续产品身份、不同数据源成员的来源绑定，以及将连续信号
路由到真实到期合约的订单/持仓，属于上层数据与策略适配。LocalCNFutures 目前
已有供应商预先计算的连续序列；该路径保留来源给出的序列，不等同于调用 Nautilus
调整器。获得可审计的点时换月表后，可再对比上游连续 Bar 路径与当前预计算路径的
逐 Bar 结果、精度和内存/耗时，再决定是否切换。

### 连续价格列与复权策略合同

连续序列身份、复权算子语义和本次执行策略是三个不同部分。连续序列 ref 标识
主连/次主连、来源、Bundle/member、节点与产品；方向、价格口径、比例分子和分母
属于 `alpha.factor` 拥有的算子及 `FactorParam` 图。TradeResearch 的 RunSpec 只冻结
所选因子引用及解析后的参数依赖，并冻结回测 `factor_mode`（`precomputed` 或
`incremental`）；不得在本地旧 FactorExpr 层再定义复权算子。预计算模式可选择默认
关闭的 Bundle 复权列复用权限，但只允许精确匹配算子参数与来源身份的列，不改变
复权公式。实际采用的列或计算路径写入执行回执。

因子定义可以声明默认的数据列 ref；FactorParam 也可引用另一列或嵌套因子表达式。
复合算子的输出属于 alpha 因子依赖图，不伪装成旧枚举成员或用显示别名拼成新列名。

连续合约复权算子的语义与计算由 alpha vendor 的
`alpha.factor.ContinuousAdjustmentExpr`、`ContinuousAdjustmentOperator` 和 Rust
FactorPlan 所有；它不是 Nautilus split/dividend 算子。TradeResearch bridge 负责把
typed source/ref、比例输入计划和换月时钟绑定到运行，而不在本地做逐 Bar 价格运算。
TradeResearch 的 `ColumnAdjustmentExpr` 本地算子类已移除；原生 `OA/HA/LA/CA` 与
显式 `adjust_column` 都构造 Alpha 的 `ContinuousAdjustmentExpr`。唯一保留的
`tools/factors/adapters/adjustment.py` 只把 Bundle/原生列身份绑定成 TradeResearch
`ColumnRef`，随后直接调用 Alpha factory，不持有运算语义、策略或展示逻辑。冻结参数、
结构身份、公式展示和 Rust 计划均由 Alpha 节点负责。

因子定义默认值直接遵循 `LocalCNFutures/scripts/generate_main.py`：比例调整，
用前一活动合约区间末收盘价 `END_CLOSE` 除以新合约前一交易日收盘价 `PREV_CLOSE`；
因果方向锚定首个合约，将已观察到的转换比例累乘到新合约及后续区间。回测通过
RunSpec 的 `factor_mode` 选择因子预计算或事件增量计算；RunSpec 不再保存复权政策。
复用 Bundle 已复权列由 Alpha 调整算子的 `reuse_source_data` 输入控制，默认 `false`。
启用时必须精确匹配来源 Bundle/member、执行节点、列 ref 与方向、价格口径、锚点、
比例选择器及 provenance。预计算采用已复权列时，Alpha 编译器、Manager 来源绑定和
Worker 输入规划使用同一个匹配判断，该分支无需绑定或读取换月比例输入。
纸面模拟/实盘固定事件增量计算与 Nautilus 原生 Rust 实时复权，即使 Bundle 提供历史复权列也不把它当作实时结果。所有路径缺少输入时
明确阻止，不猜测、不静默回退。

数据列引用是版本化 typed ref，而不是 `DataColumn` 固定枚举的封闭集合。它至少
绑定来源 authority、Bundle/member、执行节点、产品/连续序列 ref、来源列 key、数据类型
及复权策略。旧 `DataColumn` 字符串仍可读并映射到兼容引用。不同来源或节点上的同名
列、同名品种和连续序列保持不同身份。来源通过能力描述声明额外列及其时点/复权语义；
前端从服务端 schema 和能力清单渲染选项，不维护本地枚举副本。

Bridge 在汇聚复权比例输入时保留连续序列身份：typed ref 带有 `series_ref` 时，必须
与目标信号的完整序列 ref 精确匹配，不能剥掉 `::` 后的变体后缀来合并主连、次主连或
不同复权口径。未限定连续序列的实物合约列可按精确 `product_ref` 共享给同一底层品种的
连续信号；来源节点、Bundle 和列的完整 typed ref 仍各自独立校验。
多个连续信号若确实共用同一实物输入，Bridge 可在列 typed ref、冻结 source ref、合约集合
与历史日期窗口完全相同的条件下复用已读面板；不同来源、合约集合或窗口不得共用缓存。
行数、字节数和 Manager 读取次数按实际唯一面板计量，避免序列变体重复读取挤占 Job 预算。

回测以 `factor_mode` 冻结预计算或事件增量；复权算子可在因子图内选择默认的 Rust
计算，或显式复用符合完整 typed identity/policy 的 Bundle 列。无独立的
`allow_bundle_adjusted_data` RunSpec 字段。纸面模拟和实盘不展示回测模式选择，固定为
事件增量因子与 Nautilus Rust 实时复权；任何历史复权源列都不能替代实时更新。

因子预计算与事件增量因子必须在同一冻结因子/参数、数据列 ref 和复权策略下得到
相同值；两种真实计算模式均在 Rust 因子运行时执行，预计算只表示在回测撮合开始前
批量求出本次运行的因子值。最新合约锚定的前复权依赖未来转换，只能用于明确标记的事后研究，不能作为
因果回测、模拟盘或实盘策略信号。若当前 native adapter 不能消费某种来源列或嵌套 ref，
必须在编译阶段给出精确 blocker；不能把其压平成普通 `CLOSE` 并宣称语义相同。

当前桥接已接通 Alpha Rust 预计算、事件增量计划、因子 trace 消费和 Nautilus 撮合回放；
`factor_warmup.mode=auto` 会在源数据暂存前由 Alpha 因子图推导所需历史，并把预热与正式
绩效区间分开。复权算子自身及换月比例输入计划由 Alpha vendor 提供；Nautilus Rust
运行时应用事件复权。历史 IC 批计划从行情所选成员读取换月前后的价格输入，由
Alpha Rust 在同一计算图中完成比例累乘与因子计算。LocalCNFutures 从 GenerateMain
的换月清单读取旧合约末收盘与新合约前收盘，按交易日映射到分钟序列，对该批次共享
已读取的换月输入。实际规划节点固定每个品种和频率选中的成员以及换月清单版本，
读取者在同一个打开的文件上验证版本并读取。结果回执记录成员、策略、覆盖品种数
和实际输入的 SHA-256。
精确匹配且显式允许复用的已复权列可直接进入批计划。仍需用已保存 Manager Job 核对完整冻结配置、费用、
资金、样本区间和报告；一份诊断策略的真实源验收不替代这些历史结果。

`factor_warmup` 只约束数据源必须提供的历史范围，不改变因子表达式的窗口语义。Alpha
默认要求完整滚动窗口；窗口尚未完整时结果为 NaN。只有冻结表达式显式设置较小的
`min_periods`，才允许使用部分窗口值。自动预热先按 Alpha 的嵌套依赖计算所需历史，
再从对应来源读取；不得用填值或延续上一个结果来伪造预热完成。

本 Issue 固定的 FactorTester Nautilus fork 提交 `fd9b4e1` 名为
“Expose native replay and Arrow normalization hooks”：其改动把 `merge_streams`、
`stream_chunks` 与 `cast_record_batch_to_schema` 设为公开，并给分块回放增加输入界限；
它没有修改连续期货算法。核对的 Nautilus `develop` 源码仍把这些 helper 设为私有。
这些是 FactorTester 将分 Bundle/来源暂存后的有界 Arrow 数据流送入 native engine、
同时只构建所需扩展模块所需的低层接线。上游没有公开这组接口是已验证的代码事实；
尚无维护者说明或上游 PR，不能把原因归于上游拒绝或断言其设计意图。若要去掉 fork，
后续应比较上游支持的 Catalog/BacktestNode 扩展点是否能达到相同来源隔离、内存上限
和性能，再决定提出通用 API 或改用现有公共接口。

### 上游更新与 TradeResearch fork 同步流程

Nautilus 上游版本不是永久架构常量。每次依赖更新应按当时受维护的上游分支或
发行版评估新能力；不能在代码、能力目录或本 ADR 的规范性决策里把某一个历史
标签（例如 `v2.0.0rc7`）写成永久目标。为了可复现，**每个实际构建**仍须使用
不可变的上游基线 commit 和 FactorTester fork commit；标签只作来源说明，不能代替
commit，也不能成为运行时功能判断条件。

在旧运行路径退役、依赖更新或发布准备的安全检查点，重查当时的正式 release 与
fork 差异，优先复用上游扩展点。盘点必须从实际 merge-base 覆盖全部自有提交和文件，
不能只取最近几个补丁。同名函数还须核实可见性（例如 crate-private 不等于下游可用）、
默认行为与资源代价。候选标签和已验证 pin 分开记录，静态名称比较不能代替真实回放。
2026-12-04 的一次完整盘点及明确的未验证条件见
[上游与 fork 评估](../audits/443-nautilus-rc10-assessment-2026-12-04.md)；
其中候选版本只属于该次证据，不是以后的规范目标。

更新按独立依赖任务执行：

1. 在隔离 Nautilus worktree 记录当前 submodule SHA、fork 与官方 upstream 的
   merge-base、双方提交清单；fetch 官方 upstream 后，按当时支持的目标平台、
   Python/Rust 工具链和本项目依赖选择候选上游 commit，并记录选择日期与依据。
2. 对照候选 commit 与 fork 现有差异，逐项标明：已被上游覆盖、仍是 FactorTester
   适配、或发生语义冲突。通过合并上游 commit 保留双方历史；不得用 reset、强推
   或直接替换整个 submodule 来消除差异。发现上游已实现同名功能时，先比较边界、
   精度、事件时序和错误行为，再决定是否删去本地补丁。
3. 更新 fork 后重新核对 Python stubs、Rust 公共/私有接口、Cargo feature、依赖锁、
   wheel 导出表和 FactorTester 能力矩阵。Nautilus 连续期货能力的候选替换还须验证
   来源可知时刻、多个 series 身份、数据源/节点绑定、真实合约订单路由与 Decimal
   精度；只证明 Bar 可以生成不代表回测语义兼容。
4. 在受限资源预算内构建目标平台产物；运行受影响的 Rust、Python 桥接和回测聚焦
   验收。用同一真实 T/TL 输入核对逐 Bar/成交/费用/资金曲线，并报告冷/热耗时、
   峰值 RSS、Cargo target 和 wheel 字节数。性能或资源退化须在切换 submodule 前解决。
5. 验收记录保存本次上游仓库与 commit、可选标签、FactorTester fork commit、仍保留
   的本地补丁、Cargo.lock 摘要、目标平台/工具链、wheel 摘要、测试和性能回执；
   将根仓库 vendor gitlink 更新到已验收的 fork commit。保留上一个可用 gitlink 与
   对应构建产物作为回退点；回退只恢复本次任务拥有的 submodule 指针，不清理用户
   数据或其他构建缓存。构建缓存身份与空间策略见 ADR-179、ADR-189。

本 ADR 初始验收的 NautilusTrader 源码基线中，每个 `BacktestEngine.add_venue` 注册一个
模拟账户和一套场所撮合状态。一个 RunSpec 使用一个 BacktestEngine，并把行情
与每个 `InstrumentId` 只注册一次；策略按产品的真实 Venue 路由订单。同一
Venue 下的多个策略因此共享余额、保证金、撮合器和流动性消耗，不能各自配置
互相冲突的撮合规则。不同 Venue 各有账户与撮合状态，但行情源仍是同一份输入，
不按策略复制。Venue 初始余额需显式合计到 RunSpec 总资金；目前只支持基础币种，
多 Venue 不会把总资金重复复制到每个账户。

标准 Strategy API 没有跨 Venue 现金转账方法。回测 `SimulationModule` 能为其
所属的一个 Venue 账户提交余额调整，但这只是单账户调整原语，不是跨 Venue
原子转账。当前 RunSpec 不定义自动或策略驱动的跨 Venue 调拨。实盘转账只有在
券商 API 与 Nautilus 对应适配器明确支持时才能执行；策略下单路由本身不等于
资金转账。模拟交易和实盘沿用 Strategy/订单执行接口，但其账户映射来自 Live
ExecutionClient 与适配器：同一 Venue 可以存在多个客户端，账户隔离能力须按
具体适配器和路由验证，不能从回测“一 Venue 一模拟账户”推导为实盘永远一对一。

因子节点只有在相同冻结表达式、参数、产品和时间可用性合同下，才可由一个
共享发布者计算一次并向多个策略分发只读值。回测共享一份行情批次和单一引擎，
避免为账户/策略复制行情和撮合状态；不同 Venue 保留 Nautilus 必需的独立账户
与撮合对象。独立参数试验的账户配置必须显式建成不同 Venue 才会得到独立模拟
账户，但不得伪造 Venue 名称来复制交易所流动性。

### FactorExpr 算子目录的所有权（2026-11-15）

FactorExpr 算子目录属于 Alpha，与表达式 API 同仓维护。目录仅用于算子发现和
CLI 帮助，不定义计算语义；TradeResearch 不再保存第二份算子目录。现有
`/api/factor-library/families/operators` Manager API 保留为 CLI 的兼容入口，并
从 Alpha 的 presentation catalog 读取目录。React 因子编辑器没有旧可视化算子
面板的调用，因此此 API 不构成新 Web UI 的依赖。

现有 ADR-143 策略库是唯一持久策略目录，继续保留所有者、共享权限、不可变
版本、配置内临时策略和 Run 冻结引用。分组/多空、因子阈值、因子交叉等
内置策略作为可版本化的模板进入同一个目录；模板版本保存规则、因子引用、
参数模式和执行能力，不伪装成用户上传的 Python 源码。用户可用已冻结因子
配置声明式策略，也可提交符合 NautilusTrader `Strategy` 合同的自定义代码。
已保存的旧 `Strategy` 源码按明确迁移映射导入，或作为只读历史内容展示；这不要求
保留旧执行/编辑入口，也不能仅改类名后宣称语义等价。Web 策略库、回测配置和交易台共用同一策略修订选择器与能力状态；
CLI 使用同一 API。源码脚手架与静态审查直接使用 NautilusTrader 的 Strategy 回调合同。
旧 TradeResearch Actor 的隐式 UUID、带上下文参数的回调及返回意图适配已退役，历史库源码仍可查阅。
回测、模拟盘、实盘加载同一冻结策略修订，按环境绑定
不同数据、账户、执行和风险配置；缺实时数据、经纪商适配、交易权限或风险
校验时，实盘运行不可用。策略库版本不含实盘凭据或运行中的账户余额。
产品/数据源 UI 应投影 NautilusTrader 的合约与 catalog 可用性，不长期双写
一套交易合约或行情目录。研究分类与数据授权是平台元数据，不是
NautilusTrader 的 `Instrument` 或 Parquet 文件。仍被保存 Job 引用的历史配置、结果
和来源身份保留只读读取合同；没有活动模板或生产消费者的旧 authoring/执行功能不因
历史目录曾存在而继续保留。

回测结果优先使用 NautilusTrader 的 ReportProvider 和 Plotly HTML tearsheet，
包括订单、成交、持仓、账户、权益、回撤和统计。它们作为 Job 生成物保存，
HTML 通过受认证的结果查看器以隔离沙箱加载，并保留引擎版本、数据源、窗口、
因子及成本配置的来源清单。FactorTester 只补 NautilusTrader 未提供的
因子序列、样本内外比较、研究聚合等视图；不要再次计算另一套账本。

旧的 Python `project_net_returns` 投影器没有接入 Job 生成物生产路径，已在
Issue #443 移除。Job 详情仍按名称读取历史 `net_returns`/
`net_return_series` 生成物元数据，报告目录也保留对应标签；这些是已保存结果的
只读兼容，不构成运行时计算路径。只有出现明确的历史数据迁移计划后，才可再移除该读取兼容。

交易工作台由 FactorTester 提供。模拟盘和实盘共用行情、订单、持仓、
账户和风险布局，但状态来源、环境标签、权限及操作命令严格分离；
未配置数据/执行适配器时明确显示不可用，不制造虚假的实时状态。
左侧功能入口单列「交易台」，其内部在模拟盘与实盘之间切换。交易台设置
管理行情连接、券商/柜台适配器与账户映射；每项连接显示环境、权限、健康、
最近对账时间和可用操作。切换模式不能复用另一模式的待提交订单或确认态，
实盘下单有独立的服务端权限与风险检查；连接信息不显示凭据明文。
TradingView Trading Platform 无授权，继续使用已引入的开源
Lightweight Charts 作为实时图表底座。图表只读取后端投影，不得拥有
订单或余额的权威状态。实盘下单必须由服务端验证账户、品种、价格、
数量和风险；浏览器不得直接持有柜台凭据。

NautilusTrader 原生 `nautilus` CLI 用于 catalog、数据库和开发运维，不能
替代 FactorTester 面向用户的因子、产品组、Run/Job、生成物和权限命令。
FactorTester CLI 继续通过 Manager API 访问统一状态；交易命令以后增加
薄适配器，转成同一 NautilusTrader 后端命令，Web 与 CLI 不各自实现撮合。
NautilusTrader CLI 不与 GNOME 的 `/usr/bin/nautilus` 混用，执行时固定
使用部署清单提供的绝对路径，并记录当次实际构建身份。

## 数据与任务合同

一次 Run 冻结产品成员、实际可交易合约、数据源身份及可获取的源版本、
时间范围、bar 结束时刻、交易日历、换月表、FactorExpr 版本、策略意图、
费用/滑点/保证金/撮合精度和引擎版本。源不提供字节版本时不得声称完全
可重放；结果页显式说明源可能被更新。`ts_event`、`ts_init`、bar 结束时间
及 signal available-at 不得互相替代。主力连续行情只用于研究/信号，
实际订单需映射到当时可交易合约。

行情 adapter contract 由具体 `DataSourceMember` 提供；通用 Nautilus source
registry 仅校验并解析该契约，不维护供应商名称、列映射或时间语义白名单。
例如 LocalCNFutures 的合约 DAY1 term-structure 文件以 `TRADING_DAY` 日期标签
索引，并在其来源适配器中映射结算价，再用该来源的交易日历得到事件时刻。
此实现只声明 LocalCNFutures 能力，不代表 Nautilus 或其他 FactorTester 来源
都具有相同列、结算价或交易日历。RunSpec 冻结选中的 adapter 身份；不能通过
已验证契约的来源成员必须在提交前失败关闭。

分钟内层因子只在其完整周期的结束事件后更新；外层频率在下一次更新前
只能读取最后一个已完成内层周期的值。日度节点按交易日历给出的真实收盘
时刻发布，不把日期零点或尚未结束的日 K 线当成可用值。NautilusTrader 在
策略回调之后仍可能于相同时间戳撮合零延迟新订单，因此策略意图须明确
最早可执行事件或配置有依据的延迟；不能仅凭 `ts_event <= 当前时间` 就
断言没有同根 K 线的未来成交。回测结果记录信号的生成、可用和首次可执行
时间，并以真实 T/TL 数据逐项核对。

本 ADR 初始验收的 NautilusTrader 源码基线在外部 Bar 的 OHLC 依次更新撮合簿后才
调用 `on_bar`，普通零延迟市价单会立即按当前簿撮合。FactorTester 在 Nautilus
撮合器中接通 `AT_THE_OPEN` 市价单：策略在已完成的 Bar 回调中发出信号并提交
订单，撮合器保存待开盘单，在下一根外部 Bar 的原生 open 撮合腿执行；不额外
合成 QuoteTick，也不构造无限深度。旧数据中秒/毫秒混用要先按原字段语义归一
到纳秒并保留来源，不能把这种编码偏差当成新引擎的交易控制。

开盘腿使用 NautilusTrader 从该 Bar 总成交量分配出的本腿成交量，并由
`liquidity_consumption` 让同一开盘腿上的订单共享可用量；撮合继续走现有
FillModel，因此滑点可沿用 Nautilus 模型。这个路径对 OHLC Bar 的四段成交量
分配进行限制，**不等同于可配置的整根 Bar 参与率上限**；RunSpec 当前仍拒绝把
旧 `participation_rate` 静默映射为该机制。执行报告按 Nautilus 的 Bar 到达/处理
时间记录成交事件，同时使用 open 腿的价格，不伪造早于完整 Bar 到达的事件时间。
需要真实价差、开盘竞价、完整 Bar 参与率或排队精度时，必须接入对应报价/深度或
另行扩展容量规则。Bar 按小批次送入，不另存 Quote 面板，也不在前一根 `on_bar`
中读取下一根 Bar。集成验证见 `tests/server/test_nautilus_bridge_bar_timing.py`、
`tests/server/test_nautilus_catalog_replay.py` 和 Nautilus 子模块的
`crates/execution/tests/integration/matching_engine.rs`；它们不证明中国期货开盘
竞价或真实盘口容量，也不代表通用 Job worker 已接通。

ADR 初始实现曾拒绝日度 `SignalAlign`。截至 2026-11-12，Alpha Rust batch
plan 与 stateful incremental plan 已共享这套采样语义，TradeResearch adapter
只绑定数据列和日历输入。有限 session 可用 `scope_anchor=start/end` 固定网格；
日频可以用冻结交易日收盘或明确的日内时钟。`basepoint=first/last` 选择目标
区间内最早/最新的因果可用值，`include_current=false` 排除时间戳恰好等于
目标的 Bar，`partial=emit` 只在有限 scope 的结束事件产生未完成尾段；无权威
收盘事件的无 scope 流会将其按 `drop` 处理。观测 Bar cadence 的 gap reset
只在配置的缺口实际到达后生效。上述组合不得从有限输入边界推断未来收盘，
也不得采样目标时刻之后的行情。

验收覆盖了 start/end 锚点 × first/last × include/exclude current × drop/emit：
Alpha Rust batch 映射与增量状态逐项对照，逐前缀及未来值扰动检查因果性；
TradeResearch host adapter 另有同一 16 组组合的 batch/live Rust integration
测试。日频有限 session 的 `daily_basepoint`/`scope_anchor` × first/last ×
include/exclude current × drop/emit 也有 16 组 Alpha Rust batch/stateful 对照、
逐前缀和未来值扰动测试。日内时钟有 TradeResearch 实时增量与 Alpha Rust
runtime 测试；observed-bar gap cadence 有 Alpha Rust batch/incremental 对照测试。
其他因子节点仍须逐项通过 Alpha batch/incremental 能力检查；
不支持时必须明确失败，不能静默改用 Python 数学或预计算信号。分钟/日度边界、
夜盘、缺失 K 线、样本内外切分和同时间戳撮合仍按真实回放验收，不能由本节
合成信号测试替代。

现有 T/TL 的 Python 结果仅是待解释基线。迁移验收逐层比较原始行情、
嵌套因子、跨频映射、信号、订单、成交、费用、保证金和收益；
先确定差异原因，再决定哪一实现正确。商品期货和实盘不得代替国债期货
研究复现。仅有 OHLCV 时使用有声明的 bar 撮合假设，不推断 L2 排队。

### 随时间变化的交易规则

中国期货的价格跳动、合约乘数、限价下单量、开仓/平仓/平今手续费及多空
保证金须来自数据源登记的权威历史记录，按事件时刻与交易日冻结，并保存
生效时间、公告及数据版本。最新快照、从成交记录反推的交易时段和缺失字段
都不能充当历史规则。费用由实际成交时刻选择；订单创建时刻不能代替成交
时刻。交易时段与逐日结算政策也要有独立的历史版本来源。

具体合约的乘数在运行前逐合约核验并冻结。本机 2026-10-15 的 FieldHistory
快照中，T、TL 在本轮 2025-02 至 2026-05 的区间内均只有 10,000 的
基线记录，没有乘数变更；这不是公网 Job 的数据版本证明，也不能推广到
其他品种。同一具体合约若出现不同乘数，先拒绝运行并核实合约定义；
不在回测中动态切换持仓乘数。

本 ADR 初始验收的 NautilusTrader 源码基线中，`BacktestEngine.add_instrument` 对同一合约 ID
仍会新建撮合器。隔离引擎实验证实旧挂单可能保留在缓存中却再不成交；
已有持仓的保证金不会因重登记自动重估。因此可变交易规则事件必须在
回放边界**原子**处理：先结束更早事件，按新精度保留合法旧单并以可审计
事件取消不合法旧单，按生效前已完成的可信行情刷新初始/维持保证金及
账户状态，最后放行同一时刻的行情和新订单。预校验失败须保持旧状态并
中止该 Run；提交期间失败不能继续使用可能只更新一部分的状态。若内核
无法事务回滚规则事件，任何
持久化或回调失败必须使本次回测不可恢复地中止并丢弃运行态，禁止继续撮合
或导出正式结果。

分工以现有扩展点为先：FactorTester 冻结规则及生效时间，利用原有
`FeeModel` 在真实成交时刻选费率；逐笔开仓/平仓/平今类别必须由执行账本
明确给出，不能由买卖方向猜测。同一 ID 的 Instrument 更新需要内核保留
撮合器而非重建；任务分支仅针对这一缺口加了最小修正，并复用已有的
`OrderMatchingEngine::update_instrument`。已有持仓的保证金重估与账户事件
尚未完成，FactorTester 在此期间继续拒绝这类切换。不能靠重复调用
`add_instrument`、直接改缓存或以最新字段覆盖历史来绕开拒绝。
有关实测与待完成验收见 Issue #443。

费用时间轴只在费率变化时保留一条规则；若后续行情快照首次观察到
费率变化的时间晚于公告中的精确生效时间，执行前拒绝该时间轴，不能把
变化误推迟到行情时刻。只有交易日、没有精确时刻的变化尚缺权威交易时段
边界映射，也不能被猜成自然日零点。现有流式冻结入口可使费用时间轴只
保留变化点，避免在内存中保留每根 Bar 的 14 字段快照；
`freeze_fee_schedule_from_history` 进一步只在历史规则精确生效时刻、
交易日切换及区间端点查规则，行情事件仅顺序扫描。仓库合成基准的
1,000 个事件、两条费率版本中，逐事件冻结的单个热样本为
16,396.819 ms，稀疏冻结三个热样本的中位数为 71.238 ms；
该比值只反映小型规则表的 Python 冻结开销，不是整场回测加速比。
同一稀疏路径顺序扫描 100,000 个合成事件的三个热样本中位数为
1,297.278 ms，进程峰值约 138 MB（含 Python、pandas 和规则表）。
真实 T/TL 多合约数据的耗时、峰值内存及源字段完整性仍属切换前
验收门槛。

目录转换的本地数据基线由 `tests/benchmarks/bench_nautilus_catalog_staging.py`
测得：Apple arm64、Python 3.13.9、NT 2.0.0rc7，每次使用新进程和临时
catalog，丢弃首样本，各测 3 个热样本。输入为仓库外的真实
`CFFEX_F_T_2403.parquet`（10,965 根、548,228 bytes）与
`CFFEX_F_TL_2406.parquet`（27,285 根、1,337,803 bytes）；比较每批 512
根和 4,096 根。4,096 根批量在 T/TL 上的中位转换时间分别为 221.021/528.413 ms，
512 根时为 249.454/621.804 ms，分别快约 11%/15%；目录字节减少约 47%/46%。
峰值 RSS 为 4,096 根时约 184/197 MiB，512 根时约 183/204 MiB，未见批量扩大
造成的明显内存增长。因此边界默认采用 4,096 根；
调用者仍可按内存预算调小批量。该测试用占位合约元数据，只验证数据读取、
分批写入与回读成本，不验证交易结果，也不代表完整 Job、生产 p95 或多合约
峰值；正式迁移还须在权威历史字段和真实运行配置下复测。

手续费回调的第一轮隔离基线使用仓库脚本
`tests/benchmarks/bench_nautilus_historical_fees.py`：Apple arm64、Python 3.13.9、
NT 2.0.0rc7，每次新建引擎，首样本丢弃；10,000 根合成 1m Bar、同一合约
10,000 笔交替市价成交、3 个样本。本轮重跑内置零费模型中位 317.744 ms，
FactorTester 历史零费模型中位 340.864 ms，分别约 273.3/273.3 MB 峰值 RSS。
这只量化最密集成交情况下的 Python 回调开销，不是 T/TL 真实数据峰值、
生产 p95 或浏览器耗时；真实冻结数据和资金/持仓事件仍须单独验收。

历史费率工作路径现由 Nautilus 的 Rust FeeModel 执行。冻结时，配置的
`execution.settings.historical_fee_schedules` 按 Venue 和实盘合约 ID 提供
`[effective_ns, multiplier, [[open_money, open_volume], [close_money, close_volume],
[close_today_money, close_today_volume]]]`。金额和乘数使用精确十进制文本。
各 Venue 的 `schedule_ref` 是其合约映射的 `fee-schedule:sha256:` 内容标识，
由 `native_fee_schedule_ref` 计算。冻结体保存规范化费率表，执行计划引用 RunSpec
的哈希。回放校验交易场所、全部撮合合约、内容哈希和费率合约乘数。
采用可移植的执行计划时，可以只冻结费率内容引用。选定节点在行情收据校验后，
通过同一安装实例及其声明的历史规则成员生成表。节点、Bundle 指纹、合约范围
或费率哈希发生变化时退出执行。Manager 只校验引用，历史规则由执行节点读取。


本机 Worker 用实际 T/TL 分钟行情验证增量、预计算两条路径。除固定测试费率外，
也读取本地 FieldHistory 的 CFFEX 公告，以实盘合约行情收据的观察时钟冻结费率，
逐笔校对成交手续费。公告验收只读原始库，使用 2024-01-02 的 T2403 和 TL2406，
独立按成交量、成交价及平今库存计算预期费用。独立性能复测使用 Apple arm64、Python 3.14、10,000 根
合成 1m Bar 和 10,000 笔成交，分别启动进程并丢弃首次样本，保留各三个样本。
内置零费、Python 参考回调、Rust 历史费率中位耗时为 422.798、453.884、421.004 ms。
这些数据覆盖费率执行路径。提交前自动生成费率引用、动态保证金和原始 T/TL Job 对账仍需验收。

## 回测配置迁移合同

配置能力的权威流向为 **当次已验收 Nautilus fork 构建的 API/配置类型 → FactorTester 能力目录与 RunSpec 编译器 → 前端**。前端只能呈现当前服务返回的能力目录；不能自行维护第二份 Nautilus 参数列表，也不能凭旧字段名称推断等价语义。RunSpec 冻结解析后的参数值和实际执行构建身份（包括 fork commit/产物摘要），供该次运行重放；这不是要求所有客户端、Manager 与执行节点使用同一个上游版本。执行器必须消费这些冻结值；不能消费的参数应标明 `unsupported` 并阻止提交，服务进程负责的运维选项应标明 `service-owned`，不得伪装成用户可选配置。

ExecutionPlan v2 的部署选择指向 Manager、执行节点和 Bundle；它不让客户端指定引擎实现。当前服务器把其中的回测统一编译为 Nautilus 外层执行合同（当前 v4），并将 bridge 适配投影合同版本（当前 v3）写入 RunSpec。两种合同版本分别由单一常量驱动，入库、预览和 Job 规划必须接受相同版本；旧的无 ExecutionPlan 回测配置仍按历史只读边界处理。

分组回测的旧 `ApplicationSettings` 页面声明和 executable-module 字段投影已退役：`tools/testers/backtest/applications.py` 与 `tools/testers/backtest/settings/` 不再是生产配置来源，旧 Python 回测框架也已从生产执行路径移除。当前客户端 RunSpec 字段由 `nautilus_configuration_registry` 提供；策略、因子和产品范围编辑走 Manager workspace 配置 API，并在提交时冻结。下表保留旧字段到 Nautilus/TradeResearch 执行能力的盘点用途，不再充当前端 schema。历史 Job 的配置与已保存结果继续走只读读取路径；这不要求保留或重建旧执行器。

策略政策现在只由版本化策略模板及各自 binding 冻结。旧顶层 `factor_role_bindings` 和策略参数别名不再是另一种 authoring API：默认值标记为不参与执行，非默认值指向对应模板的 binding。当前活动模板覆盖横截面分组与阈值策略。旧 Term Carry 策略设置没有活动模板或执行消费者，因而不作为本次必须迁移的产品能力；历史配置/Job 仍按只读合同处理，通用期限结构数据和因子算子继续保留。

执行计划为每个策略实例冻结明确的 `signal` 因子引用，并独立保留排名、筛选、仓位、入场和退出角色。
旧草稿只在提供的因子别名唯一匹配本次冻结因子时转换；Worker 在解析因子与读取行情之前校验角色。
新计划统一使用 `strategy_families`。早期含有规范角色的单策略计划仍可按原格式回放。

`BacktestEngine.add_venue` 是 Venue 配置能力面；执行语义另列能力映射。当前 RunSpec 的 `execution_timing=next_bar_open` 由 FactorTester Bar 回调适配为 Nautilus `TimeInForce.AT_THE_OPEN`，并有真实引擎合成成交测试；Nautilus `ExecutionEngineConfig.position_cost_basis` 与 `position_cost_basis_by_instrument` 承载全局 FIFO/LIFO/HIFO/加权平均及稀疏 Instrument 例外。DMTM 的默认、适用产品和例外冻结在 RunSpec。已绑定官方结算价格与规则快照的 Worker 任务使用原生结算事件完成现金入账及成本重置；Manager 在校验节点与数据源丛绑定后向该节点请求结算覆盖。能力目录、RunSpec 审查字段和前端都应显示各自状态，不能把“字段已冻结”当成“执行已支持”。契约测试对照固定 submodule 的 Python stub、RunSpec 映射及执行器构造调用；Rust 配置结构里存在、但 Python 执行入口未暴露的字段不自动算作可用能力。其余 Nautilus 配置类型仍须按同一流向逐项盘点。

现有 `group_test` 表单不能只更换数据源。下表逐一覆盖
`tools/testers/backtest/modules/*` 中公开的 `FieldDefinition`、
`tools/testers/backtest/modules/group/settings.py` 和
`tools/testers/settings/applications.py` 中的提交选项。同名字段可能被策略内层
覆盖，须先解析有效配置再提交。候选列表仅供编辑，不直接传给执行器。

| 字段键 | NautilusTrader / FactorTester 归属与提交门槛 |
|---|---|
| `engine`, `engine_mode` | 引擎选择收敛为 NautilusTrader；旧引擎值或未能完整解析的模式拒绝新 Job；历史 Job 仍可读。 |
| `counterparty_profile` | 经纪商预设字段、注册表和自动展开已退役。非空旧值按 `unsupported` 阻止新 Job，必须显式冻结 Venue 费用/保证金规则；历史 Job 仍可读。 |
| `data_source_mode`, `data_source`, `freq_mode`, `freq_fixed`, `historical_field_policy` | FactorTester 解析数据源权限、历史字段与覆盖，冻结实际 catalog、`InstrumentId`、`BarType`，映射 `BacktestDataConfig`。源不存在、缺必需字段、严格历史规则缺失或自动选择无法唯一确定时拒绝。 |
| `product_path_candidates`, `product_path_selection`, 策略内 `productMask`、分类/产品组 | FactorTester 冻结成员与连续主力到可交易合约映射；NautilusTrader 接收真实合约。缺规格、成员、换月表或合约映射时拒绝。 |
| `start_date`, `end_date`, `time_precision`, `start_time`, `end_time`, `timezone`, `evaluation_split` | FactorTester 将交易日或精确时刻转成 UTC，映射 `BacktestRunConfig.start/end` 与数据查询边界；样本切分仍是研究合同。交易日收盘、时区或切分不明确时拒绝。 |
| `signal_freq`, `basepoint`, `daily_basepoint`, `end_session_skip`, `end_session_gap`, `calendar_frequency`, `bar_open_visibility_delay`, `bar_end_visibility_delay` | FactorTester 事件时钟与 `ts_event/ts_init` 可用时刻适配器驱动 NautilusTrader 回调。引擎有 Bar 回调、指标更新和定时器，但没有可替代嵌套因子可用时刻的全局开关；夜盘、跨频因果、bar 内可见性未对照的组合拒绝。 |
| `factor_candidates`, `factor_source_selections`, `factor_set_selections`, 策略模板 `factor_roles`, `factor_mode`, `factor_warmup` | 回测在预计算和事件增量之间选择；两个模式都由 Alpha Rust 因子计划计算，预计算先批量生成整段因子值再启动 Nautilus 撮合回放。`factor_warmup.mode=auto` 根据冻结因子图的嵌套窗口向 Alpha 查询所需历史，先作为数据覆盖要求解析，再确定正式绩效区间；custom 只能显式延长数据起点，disabled 仅用于诊断且不产生正式绩效。数据源复权列复用是复权算子的参数 `reuse_source_data`，默认关闭，只有精确匹配 typed ref、Bundle/member、执行节点及完整复权策略时才可复用。纸面模拟/实盘固定为事件增量与 Nautilus Rust 实时复权，不展示回测模式选项。 |
| 策略模板中的 `split_count`, `group_index`, `screen_rule`, `screen_lower`, `screen_upper`, `position_policy`, `rebalance_trigger`, `allocation_policy`, `sizing_transform`, `volatility_lookback`, `volatility_warmup`, `quantity_rounding_policy` | 横截面分组参数由不可变 group strategy revision 冻结，筛选、成员、权重和目标在 Rust family adapter 中处理；真实 T/TL policy matrix 覆盖其活动策略配置。RunSpec 顶层别名已退役，默认值不参与执行，非默认值必须改用策略 binding。 |
| 阈值模板中的 `threshold_mode`, `entry_threshold`, `exit_threshold`, `quantile_entry`, `quantile_exit`, `side_mode`, `quantity_rounding_policy` 与 `entry`/`exit` 因子角色 | 不可变 threshold strategy revision 支持 absolute 与 cross-section quantile、独立入场/退出因子；分位数目标由 Alpha/Nautilus Rust family adapter 计算。真实 T/TL 回放用独立线性分位数 oracle 核对时间戳目标、订单和成交，并比较 `incremental` / `precomputed`。这些策略参数不进入 RunSpec 顶层。 |
| `target_margin_utilization`, `max_margin_utilization`, `margin_utilization_tolerance` | 历史全局保证金覆写尚未映射到有版本的逐 Instrument 规则与 Venue 账户合同；当前活动策略模板不暴露这些参数，不能把它们误认为已支持的 group policy。 |
| `initial_capital_major`, `base_currency`, `venues`, `strategy_venue_bindings` | RunSpec 固定 Nautilus 原生 Venue、账户类型、OMS 类型、每个 Venue 的 `starting_balances`，以及策略到 Venue 的多对多路由。每个回测 Venue 一份模拟账户；全 Run 使用一个 BacktestEngine，共享行情输入。同 Venue 策略共用账户与撮合状态。Venue 初始余额之和必须等于总资金；跨币种估值及跨 Venue 现金划转当前不支持。 |
| `margin_mode`, `fixed_margin_ratio`, `collateral_fraction`, `margin_call_mode`, `liquidation_target_buffer`, `margin_custom_product_fields` | NautilusTrader 已有 `MARGIN` 账户、`StandardMarginModel`/`LeveragedMarginModel` 及 `liquidation_enabled/liquidation_trigger_ratio`；优先复用。历史保证金变动和旧缓冲/追缴模式仍须逐事件对照，不能假定参数名称相似即等价。 |
| `fee_mode`, `transaction_fee_source`, `fixed_fee_rate`, `fee_custom_product_fields`, `slippage_mode`, `slippage_bps` | Venue 的内置 `fee_model/fill_model` 覆盖固定及按手数等模型；自定义 `FeeModel` 有逐笔回调，但回调未直接收到成交时间。Nautilus 的概率滑点/单跳滑点不等于 FactorTester 旧的固定 bps 滑点，当前 RunSpec 不接受未映射的 `slippage_mode/slippage_bps`；需选用或实现与旧语义一致的 FillModel 并冻结参数后才能启用。平今/平昨与随时间变化的费率须冻结有效期规则，并证明模型在成交时选用正确版本；其他历史字段变动用带事件时刻的 Instrument/规则更新验证。缺历史规则不能拿最新值替代。 |
| `order_type`, `matching_model`, `volume_execution_price_basis`, `liquidity_mode`, `participation_rate` | 订单与合约最小量映射 NautilusTrader；L2/L3 数据、`liquidity_consumption` 和填单模型可限制可见深度。Bar 有模拟分配成交量，`VolumeSensitiveFillModel` 的 Python 绑定却没有近期量状态更新接口；不能据此宣称已实现按当根 Bar 成交量固定百分比参与。无逐笔/盘口量时，要么采用声明过的上一根量预算，要么明确标为未支持。 |
| `accounting_mode`, `cost_basis_method`, `daily_mark_to_market_enabled`, `use_int_position`, `trading_rule_custom_product_fields`, `force_close_before_expiry`, `rollover_policy`, `rollover_before_expiry` | `cost_basis_method` 已冻结为版本化逐品种政策，并映射 Nautilus `ExecutionEngineConfig.position_cost_basis` / `position_cost_basis_by_instrument`；支持加权平均、FIFO、LIFO、HIFO 默认值及稀疏例外。DMTM 的 Auto/Custom 资格、默认和例外也冻结；Basic 默认关闭。Worker 使用权威来源提供的合约、交易日和官方结算价生成的 `InstrumentClose(DailySettlement)`，完成变动保证金入账及持仓成本重置。常规 Manager 提交从该节点绑定的来源解析这项输入。 |
| `custom_product_fields`, `equity_compute_live` | 自定义合约/有效时段字段先归一化进 Instrument 与规则适配器；净值实时写入变成结果投影/保留选项，不改变最终权益。未知覆写字段拒绝。 |

旧草稿中的全局容量、OHLC 分配及受支持的手续费选项，在配置冻结时转换到各 Venue。Job 执行只读取各 Venue 的冻结配置与明确的 FeeModel，历史 RunSpec 的同名全局字段不会覆盖已经冻结的参数。

物理合约 Catalog 可以接收独立的结算价输入。写入前核对结算文件 SHA-256、规则快照引用和所需交易日，逐笔按规则和日历生成 Nautilus `InstrumentClose(DailySettlement)`。只在声明启用的合约上调度该流，并将结算来源哈希及规则引用写进 Catalog 回执。策略 Worker 可消费任务计划预先冻结的物理合约结算输入，校验价格来源哈希、规则引用、交易日以及逐笔结算价格和时点的摘要。结算流仅进入策略的交易回放。DAY1 行情中的结算观察值保留在回执中。只有带来源哈希及结算规则引用的官方输入才写成原生结算事件。结算事件必须在合约有效期内，且位于当日已收录 Bar 的末尾到下一交易日首个区间之间。Manager 自动从执行位置绑定的数据源丛解析和冻结这项输入的路径仍待接通。 Worker 在原生回放前按回执的结算事件数限制读取规模，比对 Nautilus 解码后的合约、事件类型、价格与两个时钟。正式回测窗口以外的结算事件会被拒绝，即使事件哈希和冻结输入一致。

逐合约结算输入纳入冻结 RunSpec 的摘要。规划和 Worker 都核对该覆盖清单；Worker 将逐合约资料摘要、交易日和规则快照引用传给绑定数据源丛成员的 Catalog loader。LocalCNFutures 从该成员的 `nautilus_settlement_input` 集成取得读取函数。函数接收 `pin`、`rule_set_ref`、`start_ns` 和 `end_ns`，并返回 `SettlementCatalogInput`。Loader 核对来源摘要、规则引用和交易日，生成原生事件后再核对逐笔摘要。null pin 表示已冻结为不适用；空交易日清单表示有结算资格、但正式窗口内没有结算事件。目标 Manager 通过已认证的市场数据节点服务请求该成员登记的 `nautilus_settlement_plan`。节点将同一安装成员的产品要求一并交给规划函数，只返回规则快照引用和逐合约摘要。Local 数据源丛已登记这两个提供方。正式生产仍须安装可核验的权威日历快照。

LocalCNFutures 的规则快照位于数据源丛的派生产物目录 `settlement_rules/`。
`active` 指向 `settlement-rules:sha256:<digest>`，同目录的 `<digest>.json`
按文件字节核验。版本 1 按产品登记覆盖日期、时区、交易所日历或通知来源及逐交易日
的开收市时刻与结算资格。版本 2 还要求每个合资格交易日注明带时区的
`available_at`，原生结算事件在该时点入账。中金所的[结算细则](https://www.cffex.com.cn/u/cms/www/202501/071747590uho.pdf)
规定日终结算在收市后进行，该规则本身无法提供精确的历史可用时刻。Worker 按 RunSpec 引用直接重读对应快照。来源规划器从
冻结窗口的连续行情只投影时间、交易日与合约映射，使用真实合约生命周期裁剪官方
结算窗口。Manager 与 Worker 使用相同的 Alpha 自动预热需求，预热历史只扩展读取窗口。其余行情和因子仍由独立执行阶段读取。

版本 2 可用 `contract_sessions` 按完整合约 UID 覆盖指定交易日的开盘、收盘、资格及
结算价可用时刻。[中金所 T 合约交易细则](https://www.e-cffex.com.cn/u/cms/www/202007/08152235b2ys.pdf)
和[中金所 TL 合约交易细则](https://np-newsimg.dfcfw.com/download/A2_cms_f_20230414214217120692?abc9304.pdf=&direct=1)
都区分普通交易日和到期合约最后交易日的连续竞价收市。Local 在 2024-03-08 的
T2403、TL2403 原始月分片和衍生合约数据中均读到相同的 135 条 11:30 后分钟行，
其中 T2403 的成交量字段合计 44，全部在 15:15 行。Local 按合约生命周期日期截断
物理行情至 11:30，并在最后一根 Bar 后发布 Nautilus 原生收市状态。独立的结算价
可用时刻仍由冻结日历决定。

动态生成的 `fee_custom_product_fields`、`margin_custom_product_fields`、
`trading_rule_custom_product_fields` 也必须校验。策略 Hook、附加源码和运行时输入
须冻结；旧 Python 策略入口不能未经迁移就作为 NautilusTrader 策略运行。
Run 选项中的 `task_name`、`acting_profile_ref`、`retention_mode`、
`output_requests` 仍由 Manager 管。旧 Python 执行器的 `step_mode`、
`performance_profile`、`margin_execution_profile` 没有 Nautilus 执行端消费者，
因此从设置表单、CLI、Run/重试请求和新 Job 投影中移除；残留请求显式拒绝。
历史 Job 的 step 标记列只作为存储兼容数据保留，不再参与调度、运行身份或公开摘要。
Swift 的 `execution_target`/本地代码包在本机缺少可用运行时、所需能力或数据权限时，
只拒绝该本机执行请求；不能仅因客户端与 Manager 或远程执行节点的 Nautilus 版本号
不同而破坏既定拓扑或拒绝连接。Manager/任务计划应按服务协议、能力与节点执行包约束
选择兼容的执行节点，并冻结该节点实际运行构建；Nautilus 核心库与其 native 扩展的
ABI 匹配只在各自执行进程内校验。`service_port` 只能指向既定单业务实例。

界面建议收敛为研究范围与数据、因子与策略、资金与账户、费用/撮合/风险、
结果与审计五个主区域，复杂覆写在高级区有条件展开。提交前展示完整的
“有效执行配置”，逐项标注“NT 原生 / FT 适配 / 未支持”，服务端重复验证，
不允许隐藏但仍生效的旧字段被静默丢弃。T/TL 验收必须逐层比对因子、信号、
订单、成交、费用、保证金、权益及样本内外，不只看最终收益率。

T/TL 冻结证据的当前界限：本地研究稿
`/Users/maxdeux/Documents/GTHT/reports/ft_ht_duration_T_TL.md` 记录研究范围
2024-01-02 至 2026-05-27、样本内截止 2025-06-30、样本外始于
2025-07-01，但其回测章节仍标“待跑”。
`ft_run/ft_dayscope_index.json` 中 DFP:10d 的冻结引用为
`factor:v2:nupERUpfhFNGFIB4AT3UfJiJaTRbaC0r5V1nUU9R6aM`，别名包含
`TsDurDevDayScope`、内层 `SgChgDurDay` / `SgChgPct`、`M:0.6`、
`B:1`、`N:250d` 和外层 `N:10d`、`$F:30m`。
`run/matrix_results_all.json` 中 T 10d Job `48e49b3569804312a47b2333ca6804cf`
及 TL 10d Job `31b43a58677d43f5bcab41e1d81c9ddc` 为成功状态，
但该摘要不含 Job 冻结配置、数据源字节版本或逐层因子值；不能据此认定
二者使用了上述引用、确切样本分割或已复现原研报。取得权威 Job 快照后
才建立逐层 T/TL oracle 与 NautilusTrader 差异回归。

源侧多合约验证（2026-11-04）。本机实际分钟读取器分别读取 T 和 TL 各
147,390 根 Bar，各识别 10 次主力切换。映射于首根新区间 Bar 收盘时可见，
比区间开端晚 60 秒。20 次观测时刻均有新旧合约共有的下一分钟区间。
这是对两份行情的时间覆盖核对，尚需定义同一时刻事件排序和实际成交规则。

连续价格复权（2026-11-04）。每次换月的价格比率为旧合约区间末收盘价除以
新合约前收盘价。因果后复权因子从首个合约起累乘；前复权因子由后复权因子
除以当前序列末端因子得到，从而满足 `旧末收盘 × 旧因子 = 新前收盘 × 新因子`。
旧实现把后续比率按相反方向相乘。本机现存连续元数据中的 T、TL 各 10 个
2024-01 至 2026-05 换月边界，前复权均出现跳变，最大分别为 0.413061%、
0.979408%；按上述公式在内存重算后 20 个边界均连续，后复权边界也连续。
增量追加测试确认因果后复权历史因子不变。现存派生文件尚未重建，仍含旧因子；
按新 schema 重建后方可作为信号输入。本次不重写规范原始 Parquet。该修正只保证
价格边界连续，不证明主力映射在历史当时已可知，也不允许连续序列作为可交易合约。

`stage_contract_catalogs` 可按合约 UID 输出多个目录，并按整批消耗 Bar 预算。
旧消费者仍拒绝同一品种的多个合约。本机用 2024-02-19 至 2024-02-22
的真实 T/TL 数据暂存 2403 和 2406 合约，共 2,040 根 Bar、四份目录。
单次暂存约 1.19 秒，进程峰值约 937 MiB，包含产品与交易规格初始化。
目前构建合约规格仍取用品种目录的主力归属区间，旧合约在切换后仍有实际
行情却被暂存区间排除。要支持真实换月，应分别冻结物理合约交易期限、
主力归属区间和映射可用时刻，随后验证新旧合约同时可成交的窗口。

随后将暂存边界改为来源库记录的上市日、最后交易日和请求区间的交集，
按交易所本地日期解释。主力归属记录只参与选择合约，缺少物理期限记录时
暂存报错。对同一窗口重跑，四个合约均保留完整四个交易日、各 1,020 根
分钟 Bar，旧合约在主力切换后仍有独立行情。逐合约换月成交与连续序列
复权的时点验证属于后续执行验收。

以上 NT 可用入口来自当次已验收的 Nautilus fork checkout
`vendor/nautilus_trader/python/nautilus_trader/backtest/__init__.pyi`
（`BacktestDataConfig`、`BacktestRunConfig`、`BacktestVenueConfig`、
`BacktestEngine.add_venue/add_strategy`）与
`vendor/nautilus_trader/python/nautilus_trader/execution/__init__.pyi`
（`FillModel`、`FeeModel`）。可扩展入口**不等于**已实现中国期货平今费、
逐日结算或旧撮合语义。

## 分阶段实施与回退

1. 按本 ADR 的上游同步流程选择当时受维护且满足平台/接口要求的上游 commit，
   将其合并进 FactorTester fork；根仓库 submodule 指向已验收的 fork commit。
   隔离构建环境生成可校验的 wheel/二进制，生产主机不在每次发布时重编整个上游。
   检查 LGPL-3.0 和第三方许可。在任务 worktree 做离线合成验证；实际服务
   验收使用本机 `feat` 的唯一业务实例，不新增长期端口；首个切片仅输出
   能力及一项真实的 NautilusTrader 报告，无下单能力。
2. 把中国期货 T/TL 合约及历史数据只转换一次进独立 catalog；记录
   count、时间/合约覆盖、数据质量、转换耗时、峰值 RSS 和磁盘字节。
   跑一个冻结因子策略及原生报告，并接入现有 Job 生成物/结果查看器。
3. 接入真实行情到 NautilusTrader sandbox；构建 FactorTester 模拟盘界面，
   校验订单生命周期、断线、恢复、账本和图表。无真实订单通道。
4. 完成中国期货执行适配、柜台回报/对账和风险联锁后，才允许实盘界面
   提交订单。旧 Python 回测执行器已于 2026-11-11 退役；实盘生产切换与旧数据迁移
   仍是独立操作，分别按生产发布流程授权。

旧 Python/其他回测框架已按生产导入方、活动冻结配置和只读 Job 合同盘点后退役；
精确历史 T/TL Job 差分继续作为结果等价验收项，但不要求恢复无人调用的旧执行器。
数据或结果仍被引用时不删除其读取合同，删除执行代码不意味着可删除用户 Job 生成物。
任一阶段验收失败，回退到先前的 `feat`/`main` 应用版本，Manager、控制库和历史 Job 不变。

## 依据与边界

以下是早期隔离切片的历史基线，不代表后续发布必须采用该版本：当时选用上游标签
`v2.0.0rc7`、提交 `55c0e82053142bce3a5cba4de4221d3929c2d3bc`。Mac M4、Python 3.13.9、
预编译 wheel、12 根合成分钟 K 线的单次热导入实验中，回测约 0.195 秒、
原生报告导出约 0.199 秒，进程峰值 RSS 约 214 MiB；五份报告约 4.83 MB，
含两笔成交及账户保证金变化。该实验由
`tests/server/test_nautilus_bridge_integration.py` 复现，只证明桥接可用，
不能作为中国国债期货真实数据的性能或收益结论。后续 fork 更新应按下文方法
选择并记录当次上游基线，而不是继续固定此历史标签。真实 T/TL 迁移前需补充
数据规模、冷/热缓存、重复样本、内存和交易语义对照。

- NautilusTrader 官方提供 BacktestNode、SandboxExecutionClient、LiveNode、
  ReportProvider 和 Plotly tearsheet；开源路线不包含完整 Web 交易后台。
- 一进程同时运行多个 Nautilus 节点不受支持；工作进程隔离和资源硬限额
  是部署合同，不因为内核由 Rust 编写就自动省略。
- TradingView Trading Platform 是另行许可的交易界面，本项目无该许可。
- 现有 ADR-037/038/161 的 Run/Job 权威性、单 Manager 与开源图表边界
  在迁移前继续生效；本 ADR 的新目标通过各阶段验收后替代其中的执行
  内核归属，而非立即使历史决策失效。

## 公网原研报 Job 冻结输入回读（2026-11-04）

在授权的公网 Manager 隔离 CLI 会话中只读回读了四个已有 Job；会话结束后已
注销、撤销 OIDC refresh token 并删除临时目录。Job 均为 `succeeded`，这只是
旧结果基线，不代表 NautilusTrader 复现：

| 产品/窗口 | Job | Run | Annual Return | Sharpe | Max Drawdown |
|---|---|---|---:|---:|---:|
| T / 20d | `b9f55303ad454ccc85df3de83cb114ef` | `adba2cbd164a4ed4aa79026df3f613d8` | 2.9336% | 1.6503 | 0.8420% |
| TL / 20d | `4cc0b3ef8407403ba5eb2932d9ecda73` | `69bfb0bf14294655b7ad66e195ec11a4` | 3.7688% | 0.6794 | 6.1801% |
| T / 10d | `7f115a04a7df4551982f8c8dac34c99e` | `8d63663d5b054161a932eda7de2594e3` | 2.8116% | 1.3435 | 1.2613% |
| TL / 10d | `a48b865b2fae454bbd8f54a4bae3d1de` | `c1d5be86e0b34b72885dfe0cf1e46d55` | 7.4611% | 1.1585 | 6.5154% |

四项使用 `Asia/Shanghai`、30m 因子频率、1d 信号频率、2025-02-03 至
2026-05-27、260d 固定预热、1e8 CNY 初始资金、无限流动性和零滑点；费用、
保证金及交易字段均为 `auto`。T 的目标/最大保证金利用率分别为 2%/3%，TL
为 3.5%/4.5%。`evaluation_split` 为空，因此这些 Job 本身没有冻结报告稿所述
2025-06-30 样本内切分。20d 主因子 ref 为
`factor:v2:gZRo7V8xzFJ8sxJU7KWdPX6OdYlDt4_v41N_LkT6x0c`，嵌套信号依赖
`TsDurDev`、`SgChgDurDay`、`SgChgPct`，参数包括 `N=250d`、`M=0.6`、
`B=1`、`$F=30m` 和外层 `N=20d`；10d Job 使用同一冻结根结构而外层 `N=10d`。

T Job 的已解析行情需求同时列出连续产品 `T.CFE` 与 2503、2506、2509、2512、
2603、2606、2609 七个物理合约；TL 同样列连续产品与七个合约。这证明旧计划
选择了两类输入，但不证明其 Nautilus 因子 actor 与策略执行器已分离。Job 计划
及运行时诊断对七个合约均记录了缺少权威生命周期字段，并使用 LocalCNFutures
coverage inference。因而旧结果不可作为点时主力路由、历史交易费率或保证金的
权威 oracle。Job 的完整因子调度表为 2,702 行，边界 2025-02-05 至 2026-05-27；
只覆盖本地数据已有的终点，不含 2026-05-28 之后观察。

## 双数据面回测验收合同（2026-11-04）

信号 actor 只订阅 source-owned 连续信号 catalog；策略订阅逻辑产品的信号更新，
但只在列出的物理合约 instrument 上计算持仓和提交订单。每份换月映射同时携带
`effective_at` 与可审计的 `observed_at`；有效时间不等于可知时间，路由需同时满足
`effective_at <= signal.available_at` 与 `observed_at <= signal.available_at`。收到新路由后先将旧合约目标归零，
并按物理合约下一可执行 open 调整新合约目标。连续 signal instrument 必须与
所有执行 instrument 不同；缺少映射或时间证据时在开引擎前拒绝。

T/TL 信号默认使用因果复权链：每次 roll 的比率为旧合约前一已完成收盘价除以
新合约前一已完成收盘价；累计比率只乘在新合约及后续序列上，已完成历史不随
未来合约追加而改变。物理成交价格、费用、乘数、最小手数、保证金和结算规则
按各自物理合约和事件时刻读取，不能把连续价格直接成交，也不能用 front-adjusted
历史值产生交易信号。

本机现存数据覆盖 2024-01-02 至 2026-05-27，T/TL 每品种各 147,390 根分钟 Bar、
各 10 次主力切换；更正的递推只在内存验证过，规范派生文件尚未重建。已有映射
字段未提供独立的历史发布时刻。因此首轮真实验收需保留 `mapping_ref` 与来源的
实际时间依据；若只能构造 coverage inference，结果仅为诊断回放，不得报告为
原研报收益复现。全样本重建或生产 Job 仍须独立授权。

## 有界 native 扩展与真实输入路由诊断（2026-11-05）

FactorTester 专用扩展已从 Nautilus 聚合 `nautilus-pyo3` 改为只组合所需核心模块，
不注册未使用的交易所适配器。单 job 本机构建完成并安装；target 目录高水位
2,968 MiB、进程树 RSS 汇总高水位 1,280 MiB，耗时 2 分 15 秒，均在 3 GiB 上限内。
构建器和扩展 Python 模块表面 10 项聚焦检查通过；真实 T/TL 同文件扇出与 route-enabled
诊断见 [ADR-186](186-multi-contract-catalog-references.md)、
[`bench_nautilus_routed_real_series.py`](../../tests/server/bench_nautilus_routed_real_series.py)
和 [`bench_nautilus_real_roll_route.py`](../../tests/server/bench_nautilus_real_roll_route.py)。

这不是原研报的收益复现：诊断窗口只有 8 分钟，映射可知时刻仍取首个 Bar 观测，
费用/账户设置为回放诊断值，没有覆盖实际换月状态，也未对照既有原 Job 的订单、
费用、保证金或资金曲线。本机只有 App-managed `traderesearch-manager`；其当前安装的
`login --help` 仍只提供旧用户名/密码选项，无法按现行 Keycloak 设备授权流程登录。使用
桌面已接受的证书在独立临时目录验证 TLS 后，`status` 返回 `401 login required`；未使用
密码登录，也未覆盖既有会话。浏览器自动化本轮超时，因此没有重新读取 Manager Job；继续
使用上方 2026-11-04 已归档的旧 Job 冻结摘要，不能将其称为本轮复核。

portable Catalog staging 消费冻结 execution binding 中每个产品路径的 Manager、node、
所选 source ref、Bundle installation、member 与 adapter 身份，验证本地 Bundle 版本/指纹；
同一产品有多个可用 Bundle 时只暂存冻结选中的来源。相同用户、相同
执行节点上的多个安装按 installation/member 分组顺序暂存，共享 Bar 预算，并将
installation ref 保留为 CatalogSet authority；跨节点或跨用户输入拒绝。若多个来源为同一
物理合约提供行情，也会在进入 Nautilus 前拒绝，避免重复 instrument feed。当前聚焦的
staging/RunSpec/集成测试 50 项通过，其中多 Bundle 预算与冲突覆盖为合成 loader 测试；
多来源合并要求 loader 返回带来源身份的 typed CatalogSet。真实 T/TL 路由仍只验收一个
本机 Local Bundle。跨节点 Data I/O、真实 Manager Job 读回、重复物理合约的显式来源选择
策略与原 Job 收益对照尚未验收。

## 旧回测测试退役门槛（2026-11-05）

旧测试按可观察语义迁移，不按测试数量或文件名一并删除。Nautilus/Alpha 上游测试
覆盖其内核语义；TradeResearch 的数据来源、冻结配置、物理合约路由和报告合同由
根仓库桥接测试覆盖。上游已有撮合或账户测试，不能替代根仓库对适配边界的验证。

| 旧测试语义 | 上游语义覆盖 | 根仓库等价覆盖或当前缺口 |
|---|---|---|
| Bar/市场事件排序、策略生命周期、撮合和订单终态 | `vendor/nautilus_trader/python/tests/unit/backtest/test_backtest_engine_surface.py`、`vendor/nautilus_trader/crates/execution/tests/integration/matching_engine.rs` | `tests/server/test_nautilus_catalog_replay.py`、`tests/server/test_nautilus_bridge_bar_timing.py` |
| 手续费、历史交易规则、持仓 offset、日结和保证金 | `vendor/nautilus_trader/crates/backtest/tests/integration/fee_model.rs`、`vendor/nautilus_trader/python/tests/unit/portfolio/test_portfolio.py` | `tests/server/test_nautilus_bridge_historical_fees.py`、`tests/server/test_nautilus_bridge_historical_rule_events.py`、`tests/server/test_nautilus_bridge_position_offsets.py`、`tests/server/test_nautilus_bridge_dmtm.py` |
| 到期关闭与连续信号的物理合约换月 | `vendor/nautilus_trader/crates/execution/tests/integration/matching_engine.rs` 中的 expiry cases | `tests/server/test_nautilus_bridge_roll_route.py`：用真实 BacktestEngine 验证 `CONTRACT_EXPIRED` 关闭与换月先平旧仓、再开新仓；本地来源如何把最后交易日转成关闭时点仍需独立验收 |
| Alpha 因子图、批量/增量 Rust 算子、warmup | `vendor/py-alpha-lib/py-binding/python/tests/test_batch_signal_term.py`、`test_factor_warmup.py`、`vendor/py-alpha-lib/alpha-algo/src/algo/factor_plan.rs` | `tests/server/test_nautilus_strategy_family_replay.py`、`tests/server/test_nautilus_factor_warmup.py` 及 `tests/factors/` 的 Alpha API 对照测试 |
| 产品组、阈值策略、多策略共享因子和产品范围 | Alpha 上游覆盖因子/截面算子；Nautilus 上游覆盖撮合/账户；策略意图属于 TradeResearch 语义 | `tests/server/test_nautilus_strategy_family_replay.py`、`tests/server/test_nautilus_strategy_families.py` 与 `tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py`。Rust 按 Nautilus 权益、执行 Bar 收盘、合约乘数与 Instrument 最小手数换算原生数量；group 的 `position_policy`、`rebalance_trigger`、`allocation_policy` 及 sizing/volatility 参数现随策略定义冻结，由 Rust family adapter 执行，不增加顶层 RunSpec 开关 |
| RunSpec、数据源节点/Bundle 身份、费用/资金配置拒绝规则 | 不属于 Nautilus 上游职责 | `tests/server/test_nautilus_bridge_config.py`、`test_nautilus_bridge_run_spec.py`、`test_nautilus_catalog_staging.py` |

2026-11-07 的有界真实源矩阵覆盖完整可用 LocalCNFutures T/TL 主力序列与上市合约（2024-01 至 2026-05），30 个 group policy case 分别运行 `incremental` 与 `precomputed`，共 60 次 Nautilus 回放；所有 case 的 Alpha 因子 trace、订单语义和成交语义在两种模式间一致。矩阵还检查物理合约路由、非空筛选结果、风险拒单和撮合前一次 Rust 批量预计算。观测峰值 RSS 约 2.08 GB，临时产物峰值 40,191,374 字节并在运行结束后删除。此矩阵证明当前两个因子执行模式在这些策略配置下相互一致；它没有把旧自建引擎的逐 Bar 意图、旧订单/账本结果或原始 T/TL Job 做差分。差分缺口限制我们对历史结果的等价声明，不构成保留已退役执行器或重做当前没有模板的旧功能的理由；历史 Job 读回仍单独验收。

2026-11-05 新增的换月与合约关闭桥接测试分别先于旧测试删除提交：
`52abdaefc`、`4ebd5bbe6`。旧 `tests/backtest/**` 与旧执行器随后已退役；保留在
新入口中的策略语义继续由上表对应的 Alpha/Nautilus/bridge 测试覆盖，没有活动模板或
生产消费者的旧专属选项不再作为逐项迁移门槛。桥接层早已有
`factor_mode=precomputed` 的两阶段执行：Alpha Rust 因子计划先批量生成序列，之后
Nautilus 单独回放撮合；`incremental` 则随行情事件更新同一 Rust 计划。此前把预计算
路径说成不存在是不准确的。仍须逐项验证 RunSpec 到 Alpha 计划、Bundle 输入和回放
消费的完整接线及当前产品语义，不凭旧字段名称推断等价，也不以兼容性拒绝代替迁移。

连续合约复权的价格比例只在来源报告的合约切换事件上取样。来源适配器为该事件提供
冻结的分子和分母；Nautilus Rust 聚合器按选定的方向累计 ratio/spread 并转换后续 Bar。
复合 FactorExpr 比例输入在这些切换采样点经 Alpha Rust 计划求值并缓存，不在每个
分钟 Bar 上重算，也不由 Python 计算价格比值。2026-11-06 使用本机 LocalCNFutures
真实 T/TL 主力序列与上市合约，在 Nautilus BacktestEngine 上完成了四组有界验收：
GenerateMain 默认比例，以及后向调整、结算价乘二/新合约前收盘的复合比例；每组各跑
3 次增量和 3 次预计算。每个窗口覆盖 14 个信号 Bar、42 个回放 Bar 和两个实际合约，
四组均得到相同的增量/预计算时间戳因子 trace、3 个订单及完全一致的成交；预计算均在
撮合前执行一次 Alpha Rust 批处理并产出 14 行，增量模式不执行预计算，撮合各执行一遍。
源读取报告约 10.1 MB，最终暂存 catalog 约 30 KB，暂存耗时 0.32--0.76 秒，进程峰值
RSS 为 1,049,886,720 字节；每个临时 catalog/report/trace 目录都在运行结束时删除。
回放计时为三次样本且 OS page cache 未控制：增量 p95 为 45--195 ms，预计算 p95 为
48--55 ms。验收环境为 macOS 26.5 arm64、Python 3.14.0、NautilusTrader 2.0.0rc8
（本仓 fork `fd9b4e1`）。这是单一 Local Bundle 上的真实源诊断策略，不是已保存 Manager
Job 的完整策略/费率/资金复现，也不覆盖跨 Bundle 或跨节点比例输入；这些仍须单独验收。
2026-11-07 从公网 Manager 只读核对到历史 T/TL Job：T `185e2647d1264a8b83f06866ddc53789`
与 TL `c43ac500483c4b7da23aee9d59f1229a` 均成功，使用同一因子 ref、相同正式日期
`2025-02-03` 至 `2026-05-27`，各有 2702 行收益序列，源码 revision 均为
`f1eaeae57bf4806f7a9ed6e0a7bd954fbe18e7cf`。冻结配置并非同参数对照：T 的配置 revision
305、目标/最大保证金利用率 `0.02/0.03`；TL revision 322、`0.035/0.045`。因此两份 Job
用于历史来源与冻结配置核对，不能作为直接数值等价或性能 A/B；保留的策略分析与净值产物
也没有可用于重放比较的完整因子值/逐笔交易序列。公网登录和 7997 下载均使用端点绑定证书，
验收后已撤销隔离凭据并删除本地副本。

2026-11-10 再次通过当前 App-managed Manager CLI 读取上述两个公网 Job 与保留产物。
两 Job 均为成功状态，输入因子源码 hash 相同；各自的 `strategy_analysis_source` 与
`equity_curve_data` 均可读取，收益/净值时间戳各 2,702 行。策略分析记录 `target_trace_available`
及基于 `fill_audit` 的换手摘要（T 66 个、TL 62 个观测），但没有可重放的完整因子值、
逐笔委托/成交记录或完整目标持仓序列。因此净值曲线可作为后续精确冻结配置回放的数值对照，
当前仍不足以做旧引擎逐单、逐账户等价证明。两 Job 的保证金目标/上限不同，不能互相作为
同参数对照。此次读取还确认其产物清单只有产品范围快照、因子源码、策略分析和净值报告/数据；
不会把摘要的 fill-audit 计数误写成已取得逐笔成交明细。第一次短期令牌在注销前过期；随后
重新完成同一只读范围的设备授权，Manager CLI 注销成功，并将其目标地址恢复为本机内网 Manager。
官方语义说明：
[NautilusTrader Continuous Futures](https://nautilustrader.io/docs/latest/concepts/continuous_futures/)。

2026-11-07 增量执行验收：原生扩展按一个 Cargo 作业、3 GiB target/RSS 上限构建；target 峰值
3068 MiB、进程树 RSS 峰值 1306 MiB。真实 LocalCNFutures T/TL 主力序列与物理合约的
4 组有界换月测试，以及 group/threshold、账户数量和增量/预计算对照共 62 项通过；另有
3 项正式策略计划冻结测试通过。T/TL 各使用 14 个信号 Bar、42 个回放 Bar，覆盖 2403→2406
换月和 GenerateMain 默认比例、结算价乘二的复合比例。每种因子模式各运行 3 次；所有组的
Rust 因子 trace、物理合约下单顺序和成交完全一致，撮合前 Alpha 预计算一次并生成 14 行，
事件增量模式无预计算且只进行一遍撮合回放。三样本 nearest-rank p95（OS page cache 未控制）
为增量 34.2–125.5 ms、预计算 37.4–47.4 ms；进程峰值 RSS 为 1,093,795,840 字节。
这是有界本地诊断输入，不是原 Manager Job 完整收益复现；上表列出的策略字段、跨 Bundle/
跨节点比例输入和完整历史结果等价仍未验收。该验收使用了桥接层已有的两阶段预计算路径；
它不是本轮新建的功能。

2026-11-10 离线重跑同一有界真实源矩阵：T/TL 各覆盖 GenerateMain 默认比例与
`SETTLEMENT_PRICE * 2` 复合比例；每例 14 个信号 Bar、42 个撮合 Bar，预计算和增量
模式各运行三次。四例的 14 行 Alpha trace、订单与成交均一致；预计算模式每例只做
一次 Rust 因子预计算，增量模式不预计算。macOS 26.5 arm64、Python 3.14.0、
NautilusTrader 2.0.0rc8，进程峰值 RSS 1,090,338,816 字节；临时 catalog 为
30,206/30,544 字节，测试结束已删除。三样本 p50/p95（OS page cache 未控制）：

| 品种/比例 | 增量 p50 / p95 | 预计算 p50 / p95 |
|---|---:|---:|
| T / GenerateMain 默认 | 45.2 / 191.4 ms | 45.8 / 52.3 ms |
| T / 结算价乘二 | 40.0 / 42.4 ms | 44.5 / 46.8 ms |
| TL / GenerateMain 默认 | 40.8 / 44.2 ms | 48.7 / 50.3 ms |
| TL / 结算价乘二 | 44.9 / 45.0 ms | 45.7 / 55.9 ms |

T 默认比例的增量 p95 由单个 191.4 ms 样本决定；三次样本不足以证明稳定 p95。
该回放仍是换月窗口诊断，不是完整 T/TL 历史收益或旧引擎逐笔等价对照。

2026-11-10 全历史策略矩阵复验：本机 LocalCNFutures Bundle 的完整可用 T/TL
因果复权 MIN1 序列与 22 个上市合约/路由，覆盖 2024-01-01 至 2026-05-28；
每个连续品种各有 147,390 根信号 Bar。30 个策略定义展开为 60 个
`group_index` 配置，每项分别运行 `incremental` 和桥接预计算 `precomputed`，
共 120 次 Nautilus BacktestEngine 回放、每种模式 60 次、每种模式累计处理
69,247,800 根数据 Bar。60 组的 Alpha 因子 trace、订单语义与成交语义全部一致；
两种模式各产生 1,139 个订单、1,111 笔成交，执行 instrument 全部属于冻结的
物理合约，9 类筛选策略都产生了订单。增量模式预计算 0 次，预计算模式恰好
60 次；预计算因子每例最多 147,390 行、7,664,280 字节。

数据暂存耗时 29.344 秒；Nautilus 回放时间合计：增量 137.865 秒，预计算
174.650 秒；OS page cache 未控制，每个配置只运行一次，不据此报告 p95。
staged catalog 为 11,196,411 字节，临时目录峰值为 40,191,027 字节，进程峰值
RSS 为 2,076,262,400 字节；均低于本轮 3 GiB RSS 与 512 MiB 临时产物上限，
临时产物在结束时已删除。验收通过了真实行情、真实上市合约与 Nautilus 原生撮合，
但策略信号、资金和费用是诊断配置，不是原 Manager T/TL Job 的冻结配置复现，
也没有与旧自建回测引擎做逐 Bar/账本差分。该矩阵本身不构成原 Job 结果等价证据；
随后旧执行器依据生产无调用方及历史结果只读可读而选择性退役，原 Job 的精确收益/账本
差分仍单独标记为未验收。

2026-11-11 全历史阈值策略补充验收：在上述 60 个横截面分组用例之外，增加当前活动
阈值模板 `cross_section_quantile`（entry 0.8、exit 0.6、long/short）的 T/TL 真实回放。
仍使用 2024-01-01 至 2026-05-28 的完整本地因果 MIN1 序列、22 个真实上市合约与冻结
路由；增量和 Alpha 预计算各处理 1,154,130 根数据 Bar、各发布 147,390 个信号，分别
耗时 77.853/77.690 秒。两种模式各产生 148,278 笔订单和 148,170 笔成交；因子 trace
哈希、按订单关联后的成交语义和独立阈值目标 oracle 一致。预计算仅执行一次，生成
147,390 行、10,317,300 字节。进程峰值 RSS 3,068,657,664 字节，临时产物峰值
105,315,561 字节，测试结束已删除。验收账本逐原生订单/成交记录流式写出并逐行做语义
摘要，不建立全历史 pandas 报表或 CSV 行对象列表。该用例验证当前策略和桥接路径，不是
旧引擎或原 Manager Job 的收益复现；未进入活动策略模板的旧专属行为仍不要求移植。

2026-11-12 单阈值案例重跑复核了相同窗口与结果：增量/预计算分别耗时 72.845/73.556
秒，trace 哈希均为 `0572ec0972cf09613a342237c7e18e21344ec3a564dbb5a123a5d21f4cb3ba9`；
订单、成交数及阈值 oracle 与前次相同。此次峰值 RSS 为 3,341,991,936 字节，暂存
Catalog 为 11,196,411 字节，临时产物峰值 105,315,559 字节并在退出时删除。它是同一
案例的一次非受控缓存重跑，不足以判定 RSS 回归或稳定分位数；记录该差异供后续容量
分析，不宣称完整策略矩阵或旧 Job 收益等价。

### 2026-11-11：选择性退役旧 Python 回测框架

提交 `b191f9008` 从仓库移除了 `tools/testers/backtest/**` 与 `tests/backtest/**`。生产源码没有旧包的
导入方；Manager 新 Job 只绑定 Nautilus 执行器。旧框架中的独立 Python 行情事件循环、
模块注册表、策略钩子、订单/持仓/账本与结果存储实现不再作为产品能力保留，也不逐个
搬进新目录。当前配置合同和 React 表单仍由 `tools.testers.settings` 提供；相关 schema、
RunSpec、设置面板和字段合同测试移入 `tests/testers/settings/`，没有随旧执行器一起删除。
FieldHistory 的有效历史规则现在由 Bundle 声明和 Nautilus `trading_fields` adapter 消费，
因此删除了只给旧 `MarketData` 预载 DataFrame 的接口测试。

甄别准则是“当前冻结配置、生产 API 或保存 Job 是否仍依赖”，而不是“旧目录里是否曾有
测试”。当前 RunSpec 中已有的策略、费用、物理合约路由和报告语义继续由 Alpha Rust、
Nautilus 和 TradeResearch bridge 测试；旧模块专属的实验选项、插件接口和测试样例不承诺
兼容。Nautilus 自有撮合、账户与订单状态标准不由已退役的 Python 实现决定。没有被当前
契约表达的旧行为不会靠 Python fallback 暗中保留。

历史 Job 仍走通用存储读取：`GET /api/jobs/{id}` 读取冻结配置，`GET /api/jobs/{id}/result`
直接返回持久化的 `result_summary`；旧 runner 路径不能重试、继续或批准。新增的合成 v4
Job 回归验证成功结果读回与只读生命周期。它不证明原公网 T/TL Job 已经按冻结配置在
Nautilus 重放：目前可用的历史产物缺少完整因子、逐笔订单/成交和目标持仓轨迹，之前的
本机 T/TL 矩阵也是诊断配置。因此原 Job 的精确收益/账本差分仍标为未验收，不作为继续
保留一个无人调用的旧执行器的理由；旧实现仍可从删除前的 Git commit 临时恢复用于专项
取证。本次没有修改线上 Job 或业务数据；代码回退使用 `git revert` 恢复对应提交。


### 2026-11-07：逐项退役的算子与历史需求适配

- 删除不再有生产调用方的 Python `rolling_mad.py`、`rolling_skew.py`、
  `rolling_statistics.py`。MAD 的非有限值、部分窗口及标签保持测试迁到
  Alpha 公共 Rust plan；benchmark 也使用 Alpha，OLS 对照仅保留在测试目录。
- 旧 `RunWindowModule` 的纯历史需求推断迁到 `tools/factors/warmup.py`，
  研究诊断和共享预热配置直接依赖因子模块。旧模块只调用该适配器，
  不再拥有另一份历史需求推断实现。四个结构窗口测试移到因子测试目录。
- 当时的退役边界：截至 2026-11-07，旧回归状态测试和实现暂留，因为逐 bar OLS
  对照发现 Rust 增量回归在近线性短窗口的残差标准差/t 值精度差异。后续已将回归
  batch/incremental 计算接到 Alpha Rust plan，并保留独立 OLS oracle 与缺失 Bar、短窗口
  测试（见 `tests/factors/test_rolling_regression.py`、
  `tests/factors/test_factor_incremental_rolling_statistics.py`）；此历史记录不再是保留
  Python 数学路径或旧回测 Runner 的条件。
- 变更可通过对应 #443 本地提交整体 revert 恢复，不涉及数据或 Job 迁移。

### 2026-11-07：业务规则所有权与热路径

策略规则仍由 TradeResearch 拥有：分组筛选、目标权重/数量、调仓触发、换月路由、
历史交易日历及中国期货费用/结算口径都属于本产品的冻结策略或来源合同。把它们
整体搬入 Nautilus fork 会将应用语义耦合到上游版本，增加每次同步上游时的冲突面，
也不能单凭语言变化证明更快。Alpha vendor 拥有通用因子表达式、因子算子和批量/
增量 Rust 计算；Nautilus 上游拥有通用行情事件、订单、撮合、持仓、账户和报告机制。

性能边界按运行时而非规则名称划分：解析/验证和 schema 转换可在 Python 执行一次，
随后冻结为不可变、类型化的策略计划；逐 Bar 因子、筛选、截面排序/分配、换月输入
聚合及其他高频规则应留在 Alpha Rust、Nautilus Rust，或 TradeResearch 的
`traderesearch_nautilus_runtime` Rust 适配层。热循环中不得逐 Bar 往返 Python↔Rust，
重建 DataFrame/Arrow 面板，或重复解析同一配置。Rust 适配只计算策略意图并提交
Nautilus 原生订单，不得另建撮合、填单、账户或账本语义，也不得改变撮合器标准。

只有在代表性 T/TL 数据和生产目标规模上记录 CPU 时间、每 Bar/每策略耗时、吞吐、
分配次数、峰值 RSS、冷/热缓存状态及样本数后，才按实测瓶颈把仍在 Python 的热段
下沉到 Rust。可配置的通用能力优先调用 Nautilus/Alpha 上游 API；当缺少通用扩展点
且基准表明确有收益时，才增加范围窄、可重放、有等价测试的 Rust 补丁。中国期货
或产品特有的规则留在 TradeResearch 契约中，避免将业务策略写进通用 vendor。

旧 Python 回测框架与 Python 因子数学路径已经移除。后续迁移和退役门槛针对仍在用的能力：
RunSpec→冻结计划→Alpha Rust 执行→Nautilus 撮合的真实 T/TL 当前策略须有逐层对照，
历史 Job 的配置/结果须保持只读可读；未进入活动模板、生产 API 或保存 Job 需求的旧
选项可以明确排除，不要求实现无消费者的等价功能。旧 Web 页面与路由已按 React 替代
与显式兼容资源白名单单独验收。

2026-11-07 继续移除了 `tools/factors/expr/pointwise.py` 中的 Python DataFrame/NumPy
因子执行核及表达式构造阶段的数值常量折叠；Rust plan adapter 仅保留操作名 schema，
计算由 Alpha Rust plan 执行。`CategoryBoolRef` 也改为共享 Alpha Rust 计划，只有在
返回边界恢复公开的 bool dtype。`tests/factors` 515 项及 Nautilus family/bridge 87 项
通过。仓库中没有另一套旧 Python 数学执行引擎：`TradeResearchFactorExpr` 继承 Alpha
的规范 `FactorExpr`，TradeResearch 子类/节点只绑定 Bundle 列、参数和日历输入；
`alpha_plan_spec` 是输入 lowering 适配器，最终调用 Alpha `to_plan_spec`，不是兼容
编译器。组合表达式由 Alpha Rust plan 执行；列读取和常量只在输入/返回边界处理，
不支持的组合节点 fail closed，不回退到 Python 运算。2026-11-10 对别名 codec 的
解析、渲染和值空间拆分进入 Alpha `factor/identity/aliases/`；宿主旧保存源码导入改写
仍是持久化兼容边界，不执行旧数学算子。旧回测 Runner、旧策略/账本实现已移除，历史
Job 配置与结果继续由通用只读读取路径提供。

2026-11-11 移除了 `tools/factors/FactorTester.py`、独立 state wrapper 与通用 task
dispatch。仍被因子序列、IC 和诊断图表使用的页/worker 级结果缓存以
`tools/factors/adapters/alpha/evaluation/session.py::FactorEvaluationSession` 表示；它负责绑定数据范围、
产品选择与 `FactorRunResult` 生命周期，不是回测执行器或订单/账本框架。实际回测仍只走
Alpha/Nautilus Job。新页面序列化使用 `evaluation_session_serial`；模板摘要读取旧的
`factor_tester_serial` 仅为已保存快照兼容，不再生成旧字段。没有调用方的通用分发、筛选、
同步标记和辅助查询已删除；现存图表/IC 数据读取继续由会话提供，不另造一套缓存协议。

历史分组策略分析的补充任务入口和 Python 报告计算已退役。历史任务仍可列出，已保存的分析结果与生成物继续按原身份读取。当前回测的生成物由用户逐项选择，随 Nautilus Job 执行生成。 历史回测通用报告生成器也已退役，通用的事后生成接口只支持注册为可事后生成的 IC 输出。 补充任务在创建事务中写入当前部署的派发 outbox，
由 Celery 按补充适配器执行。自定义分析提交源码按 SHA-256 冻结；校验输入文件大小后再流式计算摘要。 历史净值、回撤和明细的读取声明由 `report_outputs/historical_backtest` 维护。现有 IC 序列绘图只处理 IC 数值。

Alpha 批计算和 Nautilus 多因子计划在同一上下文中共享表达式节点的绑定结果。可执行的批计划直接检查数据源绑定，诊断阶段才再次解析失败表达式。本机 arm64、Python 3.14.0，内存单产品 2,048 根 Bar、16 个输出和 13 层共享滚动图，预热 3 次后各取 10 次含计划及批执行样本。中位数从 6.658 ms 降至 5.796 ms，范围分别为 6.586–7.071 ms 和 5.704–6.162 ms。这组数据只衡量内存批路径，不含读取、回放或远程传输。

### 2026-11-12：移除旧设置解析路径

设置清单直接由 `ApplicationSettings` 和 `ApplicationSettingsRegistry` 生成。旧
`BacktestSettingRegistry`、只服务旧执行器的 `resolve_group_settings` 及其引擎默认值已删除；
没有生产调用方的惰性应用工厂也已移除。IC/因子分析与 group_test 的 Nautilus 执行配置
仍使用两个通用注册表实例，因为 Nautilus 专用编辑器具有独立的字段能力审计合同，不能错误地
并入通用设置审计。历史模板和工作区的转换由离线命令 `tools.migrations.migrate_research_configurations` 调用，
历史快照键与转换逻辑位于 `tools/migrations/research_configurations`。React 模板库使用
Manager 的分页摘要和带修订号的套用接口，旧模板 Blueprint 与页面摘要已移除。

同日，因子类型分析的 RunSpec/会话编排移出 `tools/factors/tester_calc`。
`FactorTypeAnalyzer`、参照因子目录和相关性计算仍由计算模块维护。
后续把因子序列、因子类型分析和信号时程诊断归入 `server/jobs/factor_analysis`，
删除两种分析的旧页面同步求值入口。Job 在隔离会话中通过同一个 RunSpec 解析器
重建冻结的目标因子和参数依赖。因子类型分析的参照因子仍由参照因子目录选择。
IC 的执行、参数与结果投影归入 `server/jobs/ic_analysis`，由既有的 Job runner 加载。
回放入口每次从冻结的数据源丛请求暂存 Catalog；预建 Catalog 只能通过独立的诊断回放接口使用。

IC、前向收益、因子类型和分位数组合分析已迁入 `tools/analytics/factor_analysis`，
生产 Job 和报告均使用该路径。Alpha 表达式负责因子求值；统计分析和报表不提供回测入口。
冻结因子的会话、预热和数据覆盖检查由 `server/jobs/factor_inputs` 管理，窗口规则由
`server/jobs/planning/run_window.py` 提供。共享 Blueprint 已移除页内提交、排序、
删除和 `/get_products`；产品树经 Manager 分页读取，历史快照继续按原身份读取。
正式 HTTP 接口归入 `server/modules/research`。工作区与配置模板、运行输入和
Job 生成物能力各由相应路由模块提供，现有 HTTP 路径和请求方法沿用。
冻结 RunSpec 随 Job 保留来源 Manager 身份。指定其它 Manager 时，读取走已登记的
同侪控制端点与当前 Keycloak 读授权，由目标 realm 持有人查找并校验内容哈希。
指定来源无记录返回 404，来源与 RunSpec 哈希不符返回服务错误；不会在本机按同一哈希补读。

### 2026-11-13：全历史 T/TL 策略矩阵复验

在 macOS 26.5 arm64、Python 3.14.0、NautilusTrader 2.0.0rc8、py-alpha-lib 0.3.1 上，
重跑 `tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py` 的完整 61 项矩阵，窗口为
2024-01-01 至 2026-05-28；输入是本机 LocalCNFutures Bundle 的 T/TL 因果复权 MIN1
序列各 147,390 根，以及 22 个真实挂牌合约和冻结路由。每种模式各完成 61 次 Engine
回放、70,401,930 根 Bar；Alpha 因子轨迹、订单、成交均逐案一致，各模式分别生成
149,417 个订单和 149,281 笔成交，9 类筛选策略都有交易，成交 instrument 均属于冻结的
物理合约。预计算恰执行 61 次，单案最多 147,390 行、10,317,300 字节。

catalog 暂存用时 31.833 秒；回放累计增量 227.873 秒、预计算 267.338 秒。单案增量
p50/p95 为 2.385/3.076 秒，预计算为 3.031/3.614 秒；最慢案例分别约 80.8 秒。该矩阵
的轻量滚动因子下，预计算总耗时高约 17%，因此 `precomputed` 是明确的执行模式选择，
不是默认更快的承诺。staged catalog 为 11,196,418 字节，临时产物峰值为
105,315,566 字节，进程峰值 RSS 为 2,866,692,096 字节（约 2,732 MiB / 2.67 GiB）；
均未超过 512 MiB 临时产物与 3 GiB RSS 预算，临时目录在退出后删除。OS page cache
未控制。该矩阵使用诊断因子、账户及费用配置，不是原 Manager T/TL Job 的冻结配置或
历史收益/账本复现；原 Job 逐层差分仍未验收。

### 2026-11-13：移除外部回测框架环境引导

旧执行器目录退役后，仓库仍保留一个可执行脚本 `scripts/setup_backtest_envs.py`，用于
分别创建 Backtrader、Qlib 与 Zipline 的 Conda 环境；这会让开发者误以为这些框架仍是
受支持的回测路径。脚本和对应的 `environments/{backtrader,qlib,zipline}.yml` 清单已移除。
`tests/server/test_backtest_retirement.py` 覆盖这些入口不再存在。此清理只移除未使用的
环境引导代码，不改变 Nautilus 执行路径，也不代表原历史 T/TL Job 的逐层差分验收已经完成。

### 2026-11-13：SignalAlign 双增量模式因果矩阵

`tests/factors/test_factor_incremental_signal.py` 的 TradeResearch 编译入口测试覆盖
`scope_anchor`（start/end）、`basepoint`（first/last）、`include_current` 和 `partial`
的 16 种组合。每种组合将 Alpha Rust batch 结果与 `backtest`、`live` 两种 Alpha Rust
增量执行逐行比较，并对每个历史前缀替换全部未来 Bars，验证两种增量模式和 batch 都不改变
此前输出。此次聚焦运行该文件 31 项测试通过；这是参数语义与因果性的合成契约验证，不是
真实 T/TL 行情性能基准或历史 Job 结果复现。

### 2026-11-13：公网历史 T/TL Job 可用性核查

使用隔离的公网 Manager CLI 会话只读核对候选 Job
`42a824ca70ff44a891e99cf67b400e85` 及其结果 artifact。Manager 状态为 succeeded，冻结
执行计划列有 T/TL 共 22 个物理合约，运行窗口为 2024-01-02 至 2026-05-27；但产物只有
一个 `SgChgDur T 五分位1` 结果组。权益曲线有 4,912 个时间点且所有值均为初始资金
100,000,000；结果组中的持仓、名义金额、保证金曲线为空，fill turnover 为零观测，策略
分析产物的 instruments 与 market rules 也为空。虽有 `target_trace_available` 标记，以上
持仓和成交证据仍不足以将该 Job 当作实际 T/TL 撮合回放或旧/新框架账本对照样本。

该只读核查没有修改 Job、服务或业务数据。这个候选不改变此前“原 Job 精确收益/账本差分
尚未验收”的结论；不能用 Job 成功状态或冻结的合约列表替代逐 Bar 因子、目标、订单和成交
对照。此次另行运行的本地 T/TL quantile 策略测试通过，但它仍是合成 Catalog 的 Nautilus
Engine 对照，不是上述公网 Job 的复现。

### 2026-11-13：T/TL 阈值分位单模式容量复验

为区分单个 Job 与同进程连续比较两种模式的 RSS，验收脚本增加
`--factor-mode incremental|precomputed` 单模式选项；默认仍执行双模式并做 parity 检查。
在同一 2024-01-01 至 2026-05-28 的真实 LocalCNFutures 窗口、22 个挂牌合约上，分别以
独立进程运行阈值分位案例。两次都处理 1,154,130 根 Bar、发布 147,390 次信号，各产生
148,278 笔订单和 148,170 笔成交；独立目标 oracle 均通过，因子轨迹 SHA-256 均为
`0572ec0972cf09613a342237c7e18e21344ec3a564dbb5a123a5d21f4cb3ba9`。增量耗时 76.814 秒、
峰值 RSS 2,716,893,184 字节；预计算耗时 111.116 秒、峰值 RSS 2,589,458,432 字节，
预计算一次生成 147,390 行、10,317,300 字节。两者单独运行均低于 3 GiB RSS；暂存
Catalog 约 11.2 MB，临时产物峰值约 105.3 MB，运行退出后目录已删除。OS page cache
未控制，每种模式各一次，不报告 p95。

此前把增量和预计算连续放在同一进程的单案例 parity 运行峰值为 3,408,969,728 字节；
该累计高水位不能代表单模式 Job。单模式选项输出 `factor_trace_order_fill_parity: null`
是有意的：跨模式差分仍由默认双模式验收负责，每种单模式运行继续独立比较因子输出、
订单与成交和目标 oracle。本结果验证实际 T/TL 桥接和策略，不替代原公网 Job 的冻结
配置收益/账本复现。

### 2026-11-14：公网研究来源与 Job 样本再核对

在公网 `/app` 的研究台找到研究记录“高频时间维度因子复现与筛选（国债期货 T/TL）”。
记录说明指向兴业证券《基于高频时间维度的国债期货择时因子及个股 CTA 研究》，以 T/TL
为标的，样本内为 2024-01-02 至 2025-06-30，样本外为 2025-07-01 至 2026-05-27。
该记录的“研究报告”和“证据”页均为空，因此目前没有可直接冻结的报告正文或附属证据对象。

公网 Job `42a824ca70ff44a891e99cf67b400e85` 的冻结范围含 22 个 T/TL 物理合约，另含两个
连续产品引用；但结果只有“SgChgDur T 五分位1”一组，`turnover_observations=0`、总收益为零，
不能作为成交回放样本。另核的 Job `42efde27daac4cde805834faa3e30d79` 只有 8 个 T 产品
（7 个物理合约和 `T.CFE`）且有 2,871 个换手观测；Job `4a7b7185a4fa4d099f6a04eed861c1d7`
只有 8 个 TL 产品（7 个物理合约和 `TL.CFE`）。它们可证明单品种历史产物存在，但不构成
原报告要求的 T/TL 联合成交基准。

本次 7998 Manager 查询可读 Job 详情和附件清单；通过本机信任链验证的 HTTPS 访问公网
7997 附件下载端点时，TLS 握手返回 EOF。五个小型元数据/交易附件均未下载，未关闭证书校验，
也未创建新的公网 Job。原研报 Job 的逐层复现与成交对照仍未验收。

同轮分页复核了公网 449 条跨服务器 Job 元数据，找到已完成的
`7be1ba3614714f00a49fb42ee7fbe89a`：其组名为“TsPaperCombo T 五分位5”，运行窗口为
2025-07-01 至 2026-05-27，结果摘要有 1,721 个换手观测。它是有实际成交统计的 T 单品种
候选，并非原研报要求的 T/TL 联合样本；Job 摘要与列表不能替代 7997 上的逐时轨迹、订单和
成交附件。本次 Manager 分页遇到一次 7998 TLS EOF 后重试成功，未修改 Job 或服务。

### 2026-11-15：公网验收通道复测

公网 7998 的证书与本机 Keychain 中为 `101.133.144.27` 保存的完整证书指纹一致；隔离
Manager CLI 只在本轮进程使用该证书和直连设置，未关闭 TLS 校验。两轮 Keycloak 设备页
均显示授权成功，但 CLI 在设备码换取令牌时收到 TLS EOF，未保存会话令牌。对同一 token
端点发送无效设备码的只读诊断请求，以及用仓库 CLI 的同一 `request_json` 传输代码发送该
请求，均正常返回 `invalid_grant`；因此该现象尚不能归因到端点整体不可达或某个具体服务
故障。公网 7997 仍在 TLS 握手阶段 EOF，附件不可读。
未创建 Job、未修改服务，也未获得可读附件；原研报 T/TL 逐层差分继续未验收。客户端
签名更新器检查在 30 秒内超时，`latest_version` 为空，因此本轮不能声称安装客户端已是最新。

### 2026-11-15：桥接预计算路径范围澄清

曾将 Nautilus 描述为只有 Actor 随行情逐 Bar 求值，并据此说缺少“历史区间在 Rust 中预计算、
再交给撮合”的第二阶段；这不适用于 TradeResearch 已接好的 bridge。`replay/factor_precompute.py`
通过组合原生扩展的 `attach_factor_precompute` 执行有界 Alpha Rust 预计算，随后同一 Run 再进入
Nautilus 交易回放，预计算结果交给 native 策略消费。ADR-180 记录的真实 T/TL policy matrix 已
逐案比较 `incremental` 与 `precomputed` 的因子轨迹、订单和成交；跨 Bundle、跨节点的比例来源
汇聚也已有冻结绑定与 Rust 计划测试。这里未完成的是公网历史 T/TL Job 的冻结配置、附件及账本
逐层读回，不是 bridge 预计算功能本身。后续验收报告须保持这两个范围的区分。

### 2026-11-15：公网 Job 附件数据通道复验

后续隔离会话确认，公网完整证书 SHA-256 与本机 Keychain 已信任证书相同：
`2A:DD:BE:DF:57:23:4F:BC:2E:E7:86:B0:B2:C3:9F:D6:66:5F:5B:01:88:C3:93:AD:DC:6F:AC:79:78:EC:F0:45`。
活动 App CLI 的默认 CA 未包含此证书；只在临时 CLI 进程设置匹配的 Keychain 导出证书和显式
本机 HTTP 代理后，Keycloak 设备登录与 `status --json` 主体核验成功。此前一次因默认 CA 不信任
证书、另一次因代理连接 EOF 而失败，不能据此判断浏览器/设备不同或 Keycloak 本身不可达。

7998 `jobs show` 再次确认历史 T `185e2647d1264a8b83f06866ddc53789` 与 TL
`c43ac500483c4b7da23aee9d59f1229a` 均成功、源码 revision 同为
`f1eaeae57bf4806f7a9ed6e0a7bd954fbe18e7cf`、运行窗口同为 2025-02-03 至 2026-05-27；
冻结配置 revision 分别为 305/322，目标保证金利用率分别为 0.02/0.035。两 Job 各列出七个
保留附件，包括产品范围快照、两份因子源码、策略分析源、净值报告/数据与回执；清单没有
逐笔成交或完整因子 trace 附件。

Manager `server health` 报告控制面 `ok`、7997 `data_plane.running=true`，客户端端口为 7997；
但本机通过代理请求 `https://101.133.144.27:7997/` 得到 TLS `SSL_ERROR_SYSCALL`，直连则在
TLS 建连阶段超时。对既有 `equity_curve_data` 请求短期下载能力后，CLI 也在 7997 阶段 EOF；
本轮没有取得附件字节。这个观测说明当前客户端到数据面端口的网络路径不可用，不能推断
服务器上的 7997 进程已停止。

隔离 refresh token 已向 Keycloak 撤销，临时配置、证书副本和会话文件均已删除；没有创建或
修改 Job、服务或业务数据，也没有恢复缺失附件。原公网 T/TL Job 的逐层因子、目标、订单、
成交与账本对照仍未验收；本地真实 T/TL bridge 回放矩阵不替代该历史 Job 的冻结配置复现。

### 2026-11-15：公网 T/TL 净值序列的有界读回

随后用同一隔离 CLI 身份通过 Manager 7998 的只读 JSON artifact query 读取既有
`equity_curve_data`，没有发起 7997 文件下载，也没有在本地保存原始 artifact。该接口每个序列
最多返回 2,000 点；分别按中间时间戳切成 1,352 和 1,350 点两段，两段的 Manager 投影均报告
`visible_points == returned_points`，拼接后 2,702 个时间戳唯一，并与总点数相等。两个 Job 的
净值初始值均为 100,000,000：T Job `185e2647d1264a8b83f06866ddc53789` 终值
103,150,216（累计收益 +3.150216%，最大回撤 -1.027420%）；TL Job
`c43ac500483c4b7da23aee9d59f1229a` 终值 97,128,865（累计收益 -2.871135%，最大回撤
-7.224141%）。曲线时间从 2025-02-05 延伸至 2026-05-27。

为复核查询结果，对按时间戳、净值、回撤和历史最大回撤紧凑 JSON 编码的拼接投影计算摘要：
T 为 `ce541cd8d94398e14f4056e3926499010bce64964369654a13f45d5f33cce089`，TL 为
`8322622b280b7c9cb9fe3977bea1b0744d65a1224a29673cddbde88a6f5d0129`。原 artifact 清单中的
内容摘要仍分别为 `757be9c504a093cd878216096b24b48c2c0de34b7aaac9bf2f97f2e25b365c04` 和
`8dd1cbd4793d330030c851ca91d6a7187882282fd2eb781eea163bc560a9b8ce`；投影摘要不是原始文件摘要。

这补齐了两份单品种 Job 的完整净值曲线基线，但不构成 T/TL 联合回放，也没有逐笔因子、目标、
订单或成交。详情中的两个因子源码附件仍只有元数据与 SHA-256；有界查询只接受 JSON，未读回
源码正文。策略分析 JSON 的有界表查询分别只暴露 66/62 行 `timestamp` 与 `turnover`，没有
订单/成交明细。因此旧 Job 的完整账本对照和可重现因子输入仍未验收，不能据净值曲线移除历史
读取路径或宣称与 Nautilus 回放等价。

### 2026-11-15：真实 T/TL 分位阈值策略双模式验收

复用 `tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py` 的第 61 个案例，只运行
`cross_section_quantile` 阈值策略，时间范围限制为 2025-05-19 至 2025-05-23 UTC。输入来自
LocalCNFutures 的 T、TL 因果后复权连续 MIN1 序列，各 1,020 根；来源路由到四个实际上市合约
`T2506`、`T2509`、`TL2506`、`TL2509`。没有创建 Manager Job 或访问生产服务。

incremental 与 precomputed 两种模式都产生 1,020 次策略发布、1,028 笔订单和 1,028 笔成交；
两个因子轨迹 SHA-256 均为
`d9ee7abe809c5bc9d690e15c56493e935d8480ef20cdae6d29545b9ed0d69d1d`。独立线性 quantile oracle
逐时间核对 long/short 目标及物理合约订单，两种模式均通过；规范化订单与成交语义也一致，
没有 risk-denied 订单。所有成交都落在四个冻结物理合约之一。precomputed 恰好执行一次
Alpha Rust 预计算，输出 1,020 行、71,400 字节；incremental 没有预计算 pass。

本机 macOS arm64、GTHT Python 3.14.0、NautilusTrader 2.0.0rc8、py-alpha-lib 0.3.1：目录
暂存 138,520 字节，临时产物峰值 779,445 字节，脚本报告进程峰值 RSS 1,012,301,824 字节；
暂存约 2.067 秒，两个模式各自的策略回放约 0.091 秒和 0.076 秒。OS page cache 未控制，单窗口
耗时不构成 p95 或普遍性能结论；临时目录在退出时清理。此用例证明真实来源输入上的阈值策略、
目标 oracle、物理合约路由与双模式一致性，不替代原历史 Job 的冻结因子、手续费、账户或完整
收益/账本重放。

### 2026-11-15：两策略共享因子的真实 T/TL 回放

新增独立基准 `tests/benchmarks/bench_nautilus_real_t_tl_shared_factors.py`，在 2025-01-01 至
2025-04-01 UTC 的 LocalCNFutures 因果复权 MIN1 数据上，把两个分组策略放进同一个 Nautilus
Engine Run，共享同一 `CLOSE_RAW.rolling(2)` Alpha DAG。输入为 T、TL 各 14,535 根连续信号 Bar、
4 个真实上市合约，物理合约回放为每种模式 81,600 个 Bar 事件。两策略分别完成 14,535 次
发布；两种模式都通过因子轨迹 SHA-256、订单和成交规范语义摘要对照，各有 6 笔订单/成交，
没有拒单，成交只落在四个冻结的上市合约。

`incremental` 与 `precomputed` 各执行一次：分别耗时 0.203 秒和 0.254 秒。预计算只执行
一次 Alpha Rust pass、一个共享因子 Actor，计划 3 个节点，输出 14,535 行、494,190 字节；
增量模式没有预计算 pass。这个双策略实测没有显示预计算更快，单次差值约 50 ms；样本数为
每种模式 1、OS 页缓存未控制，不能据此作统计性能结论。它证明多策略共享路径语义一致，不能
把同一因子复制计算 2 次；若后续要声称预计算提速，仍须做有重复样本与多策略规模的基准。

脚本把 catalog 查询内存限制为 256 MiB、临时产物限制为 128 MiB。实际暂存 996,579 字节，
临时产物峰值 2,657,809 字节，进程峰值 RSS 1,115,602,944 字节；stage 耗时 3.609 秒。
退出后临时目录已删除。此项是本机真实 Bundle 回放，不创建 Manager Job，也不访问生产服务。

### 2026-11-15：移除 Alpha 中未使用的 FactorTester 执行算子

Alpha 仍公开导出 `FT_AVERAGE_COST_CHAIN`、`FT_BAR_VISIBILITY`、`FT_EVENT_ORDER`、
`FT_EXEC_POSITIONS`、`FT_EXEC_SCHEDULE_TS` 和 `FT_TARGET_QUANTITIES`。仓库内没有这些
`FT_*` 执行算子的调用方；它们实现的撮合事件可见性、仓位成本核算及目标数量计算分别属于
Nautilus BacktestEngine/Portfolio 与 Alpha Nautilus 策略适配器。现已从 Alpha Rust 扩展、
PyO3/Lua 注册和生成的 Python API 中移除这些入口，其他仍使用的 Alpha 因子扩展保留。

替代语义的验收继续走实际 Nautilus 路径：`test_nautilus_bridge_bar_timing.py` 检查事件与
Bar 时序，`test_real_t_group_target_weight_uses_instrument_lot_rounding` 检查目标数量、合约
手数和真实订单回放，Nautilus `test_position.py` 覆盖多笔成交、部分平仓与 Position 成本状态。
退役合同额外确认 Alpha 不再公开这六个旧算子，Nautilus Backtest 模块仍可用；本次未改动
Nautilus 撮合器、Portfolio 或账本标准。

### 2026-11-15：执行报告流式导出与全窗口 T/TL 阈值复验

执行报告导出不再调用 `cache.orders()` 同时复制完整订单对象列表。它先保留紧凑的
`(ts_init, ClientOrderId)` 索引，再逐笔读取订单并同时写入订单与成交 CSV；同时间戳按
ClientOrderId 排序，保持 Nautilus `Cache.orders()` 的确定顺序。报告合同测试 6 项通过，包含
同时间戳次序、字段和有界原子发布；提交前 hook 另跑报告与 catalog 回放合同，共 12 项通过。

全窗口真实 LocalCNFutures T/TL 阈值案例（2024-01-01 至 2026-05-28 UTC）使用 1,154,130 根
合约 Bar、T/TL 各 147,390 根因果连续信号 Bar，以及 22 个真实上市合约。incremental 和
precomputed 的因子轨迹、规范化订单/成交语义及阈值目标 oracle 均一致；每种模式发布 147,390
次策略信号，产生 148,278 笔订单和 148,170 笔成交。增量和预计算分别耗时 73.197 秒、74.048
秒，预计算生成 147,390 行、10,317,300 字节。临时产物峰值 105,315,561 字节，低于脚本的
512 MiB 上限，退出时已删除。运行环境为 macOS 26.5 arm64、Python 3.14.0、NautilusTrader
2.0.0rc8、py-alpha-lib 0.3.1，OS 页缓存未控制，每种模式一个样本。

该次进程峰值 RSS 为 3,838,509,056 字节。报告流式写入避免报告阶段再持有整份订单对象副本，
但本次没有同一缓存状态下的前后 RSS 对照，不能宣称峰值已下降，也不能将其视为高换手内存问题的
完整修复。采样只记录整个进程高水位；订单/持仓历史是待验证的内存所有者假设，后续需分阶段采样
确认。前一轮首跑曾因相同时间戳订单的非稳定枚举顺序产生语义摘要误报；按
`(ts_init, ClientOrderId)` 排序后复验通过。

通过隔离公网 Manager CLI 复核原 T 与 TL Job 的附件清单：两者各有活动的
`strategy_analysis_source` 元数据，文件大小分别为 107,977 和 105,831 字节；通过 7997 下载
内容时仍收到 TLS EOF。未更改远端 Job/附件，也没有复制或恢复附件内容。Job 的历史逐因子、订单、
成交和账本差分仍未验收，保持不可读状态。

### 2026-11-15：Celery RSS 回收阈值接线

公网部署已有 `GTHT_JOB_WORKER_RECYCLE_PEAK_RSS_BYTES` 配置，但 Celery 只读取
`FACTORTESTER_WORKER_MAX_MEMORY_KB`，因此部署值此前没有进入 Nautilus worker 配置。
现在 Celery 在未显式配置 KiB 值时会把部署的字节值向上换算为 KiB；显式 Celery
配置仍优先。提交钩子映射到 Celery 配置、部署合同和选择器测试，聚焦运行 122 项通过。

该值仅是 Celery 子进程完成任务后的回收阈值，不能限制正在运行的回测峰值。
独立的容器/cgroup 内存上限仍决定 OOM 边界；若低于单个真实 Job 的工作集，任务可能在
完成前被系统终止。已测完整 T/TL 窗口曾达到 3,838,509,056 字节 RSS，因此本次接线只修正
worker 生命周期配置，不宣称修复了回测内存峰值，也没有更改或部署服务器资源上限。

### 2026-11-16：execution-node worker 生命周期

独立 execution-node Compose 原先显式使用 Celery `solo` 池，因此每子进程任务数和 RSS
回收设置不会生效。它现在使用单并发 prefork，并显式传递默认 1 GiB 的每子进程 RSS
回收阈值；目标心跳线程改为在 Celery `worker_ready`
信号后启动，确保父进程池已经建立，不会在 fork 后继承一个已失效的后台线程状态。此处
回收只能在任务完成后替换子进程，不能降低单个任务的峰值或绕过 cgroup 限制。

execution-node 默认 worker 硬限制仍为 2 GiB，而真实完整 T/TL 回放已测峰值约 3.84 GB；
这类任务在默认限制下仍不能通过。没有在未核实宿主机余量时上调默认值，也没有部署变更。
真实回放的 RSS 降低与符合部署容量的端到端验收仍未完成。

### 2026-11-16：T/TL 换月窗口完整策略矩阵

`tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py --start-utc 2025-05-19T00:00:00Z --end-utc 2025-05-23T00:00:00Z`
运行全部 61 个案例。T、TL 各使用 1,020 根连续分钟 Bar，订单路由覆盖 T2506、
T2509、TL2506 和 TL2509。增量与预计算逐案例对照因子轨迹、规范化订单与成交；
两种模式各产生 1,181 笔订单、1,157 笔成交。九组仓位策略与筛选规则组合均产生成交；
阈值案例额外通过独立的分位目标与订单方向对照。

首次运行中，`between` 用两品种首根分钟 Bar 中较高的收盘价作上限，实际日频信号形成时价格
已超出范围，未产生覆盖筛选的交易。验收区间改为以较高参考价为中心的有界区间，
半宽取两品种参考价差的一半。正式策略的筛选口径及 Nautilus 撮合逻辑沿用原实现。

macOS arm64、GTHT Python 3.14.0、Nautilus 2.0.0rc8，OS 页缓存未控制。
进程峰值 RSS 1,028,276,224 字节，暂存行情 138,519 字节，临时产物峰值
779,444 字节，退出后清理。该窗口使用真实行情与实体合约，原公网历史 Job 的
冻结因子和账本差分仍需独立验收。

### 2026-11-16：完整窗口阈值回放的内存分阶段测量

同一脚本用 `--case-offset 60 --limit-cases 1 --factor-mode incremental`
在单进程重放 2024-01-01 至 2026-05-28 UTC 的完整阈值案例。共读取
1,154,130 根回放 Bar，产生 148,278 笔订单、148,170 笔成交，独立阈值对照通过。
行情暂存后进程高水位为 1,101,201,408 字节，Nautilus 交易回放结束时为
3,653,009,408 字节，执行报告导出后为 3,696,214,016 字节，账本核对后高水位相同。
临时产物峰值 105,315,563 字节，退出后清理。查询内存预算为 256 MiB。

这些数字是同一进程单调递增的 RSS 高水位。主峰在报告导出前已经形成，且超过
执行节点 2 GiB 硬限制。后续需量化原生回放期间的订单、持仓、账户事件及查询内存，
再决定压缩或安全回收的位置。本次单独运行增量模式，完整窗口双模式结果以先前
成对运行记录为准。轮次间 OS 页缓存未控制。

### 2026-11-16：同一 T/TL 行情下的交易量与内存对照

同一基准、完整窗口、增量模式、256 MiB 查询预算，从独立进程运行各一个案例。
两个进程均读取 1,154,130 根回放 Bar、22 个上市合约，并接收 147,390 次策略发布。
macOS arm64、GTHT Python 3.14.0、Nautilus 2.0.0rc8，OS 页缓存未控制。

| 案例 | 订单 / 成交 | 订单事件 | 缓存持仓 | 暂存后 RSS 高水位 | 回放结束 RSS 高水位 | 临时产物峰值 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 等名义分组 | 20 / 19 | 79 | 10 | 1,102,331,904 B | 1,631,567,872 B | 28,020,489 B |
| 分位阈值 | 148,278 / 148,170 | 595,545 | 80,580 | 1,099,612,160 B | 3,662,053,376 B | 105,315,590 B |

复现参数为 `--limit-cases 1 --factor-mode incremental --case-offset 0`
和 `--limit-cases 1 --factor-mode incremental --case-offset 60`。阈值案例再次通过独立订单对照，
因子轨迹摘要与先前完整窗口增量回放一致。两个案例的临时文件均在退出时清理。

相同行情下的差值将下一阶段的调查重点缩到高换手策略及其执行状态。两套因子计划
也有差异，计数不能换算成各类对象的内存占用。订单事件计数随现有逐笔导出取得，
持仓用缓存计数接口；Python 账户读取会复制账户历史，本轮未用它测量账户事件。
另一个需独立量化的开销是 Nautilus 回放结束日志会复制缓存持仓并展开持仓快照来
取得数量。优先在 Rust 中就地计数并分开测量回放结束阶段，再评估可安全转存和回收的历史。

Nautilus fork 已将回放结束日志及 `get_result()` 的计数改为直接读取订单和持仓索引长度、
累加持仓快照桶长度。需要完整状态的报告及回放投影仍按原路径读取。附加 Rust 测试
比较多个持仓的快照计数和完整快照列表长度。3 GiB 构建预算预检拦截了原生重编，
本次尚无新二进制的等价测试或峰值实测。

后续已在同一主机完成 Nautilus `5bd2da18b4` 原生扩展增量构建。先移走中断留下的
编译临时对象，再复用已编译依赖进行单作业链接。成功轮次的 Cargo target 高水位为
2,840 MiB，构建进程树 RSS 之和高水位为 1,266 MiB。

使用确定由该扩展执行的单进程增量模式重新跑完整 T/TL 阈值案例，查询预算仍为
256 MiB。订单对照通过，148,278 笔订单、148,170 笔成交、595,545 个保留订单事件，
因子轨迹摘要 `05726ec0…5a123a5d21f4cb3ba9` 与此前相同。回放结束 RSS 高水位为
3,396,501,504 字节，报告完成后为 3,439,050,752 字节，比上一轮峰值低约 253 MiB。
临时产物峰值 105,315,592 字节，退出后清理。每个版本各一个样本，OS 页缓存未控制。
本次结果仍高于执行节点默认 2 GiB，不能据此宣称完成该容量验收。

### 回测、模拟盘与实盘的状态保留

此处回测在结束后从 Nautilus 缓存生成完整账本。Nautilus 的运行缓存也用于模拟和实盘，
其中活跃订单、持仓、账户及对账所需状态留在内存。配置 Redis 或 PostgreSQL backing
后，受支持的状态可随更新持久化，用于重启恢复。需要逐事件审计时，单独使用有序事件归档。
只有归档确认持久化且运行态无需再访问的历史，才能进入内存回收策略。

TradeResearch 当前的交易能力接口仍将模拟盘与实盘执行标为不可用，分别缺少实时数据
适配器与场所执行适配器。本节描述接入后的状态和存储边界，交易台的连接设置不能证明
模拟或实盘账本已经落盘。

### 完整 T/TL 阈值回放的批次对照

使用 Nautilus `5bd2da18b4`，在同一台 macOS arm64 主机上分别启动独立进程，
回放 2024-01-01 至 2026-05-28 UTC 的完整 T/TL 阈值案例。运行
`tests/benchmarks/bench_nautilus_real_t_tl_policy_matrix.py`，两轮均使用
`--case-offset 60 --limit-cases 1 --factor-mode incremental --query-memory-mib 256`，
分别传入 `--batch-minutes 2048` 和 `--batch-minutes 128`。

| 批次分钟数 | 实际批次 | 单批最多 Bar | 暂存后 RSS 高水位 | 交易结束 RSS 高水位 | 最终峰值 RSS | 回放及导出 | 临时产物峰值 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2048 | 24 | 49,152 | 1,091,682,304 B | 3,379,888,128 B | 3,421,978,624 B | 73.394 s | 105,315,592 B |
| 128 | 376 | 3,072 | 1,098,956,800 B | 3,487,154,176 B | 3,530,457,088 B | 74.137 s | 105,315,590 B |

两轮均处理 1,154,130 根 Bar 和 22 个上市合约，产生 148,278 笔订单、
148,170 笔成交、595,545 个订单事件和 80,580 个缓存持仓。独立阈值订单对照通过，
因子、规范化订单和规范化成交的 SHA-256 摘要逐项一致，退出后清理临时产物。

每种设置仅取一个样本，未控制 OS 页缓存。批次缩小后本轮峰值仍超过 2 GiB，
因此继续调查回放期间保留的执行历史。任何历史回收都需要先验证持久化记录能够
重建完整账本，并复核持仓、账户和订单的运行时引用。

使用相同原生版本和 2048 批次设置，在第三个进程切换为
`--factor-mode precomputed`。Rust bridge 预先计算 147,390 行因子，占 10,317,300 字节。
预计算后 RSS 高水位 1,188,724,736 字节，交易结束 3,403,481,088 字节，最终峰值
3,446,833,152 字节（3.21 GiB）。包含预计算、回放和导出耗时 73.411 秒。
订单对照通过，因子、订单和成交摘要与两个增量样本逐项一致。临时产物峰值
105,315,590 字节，退出后清理。内存高水位依然主要出现在交易阶段。

固定版本的 Nautilus Feather writer 可订阅订单、持仓及账户事件。它只处理已识别的
消息类型。执行引擎归档同 ID 持仓的已平仓周期时使用缓存快照，配置了事件存储
anchorer 才会登记对应帧。事件流中有 `PositionClosed` 不能证明这些快照可恢复，
而原生 `purge_closed_positions` 会同时移除关联快照。启用回收前应对照验证
历史快照、累计盈亏、订单事件和账户历史，并确保归档写入失败能阻止回收。

### T/TL 阈值回放的分配器与输入传输对照

以 2048 批次、增量因子、同一 22 个合约和完整窗口为基准，独立运行各配置。
256 MiB 查询预算下，`vmmap -summary` 在原生交易回放前后的物理占用分别是
849.0 MiB 和 2.4 GiB，进程最终 RSS 高水位为 3,417,751,552 字节。
系统 `heap` 统计活动分配数分别为 43,015 和 42,966；该工具无法覆盖进程中
所有 mimalloc 实例的分配，物理占用与 RSS 也是不同指标。

同一预算下设置 `MIMALLOC_PURGE_DELAY=0`，因子、订单、成交摘要与默认运行一致，
峰值 RSS 为 3,441,541,120 字节。每种设置一次，OS 页缓存未控制，当前证据
不支持在生产环境修改分配器参数。将原生 Catalog 查询总预算改为 64 MiB 后，
单流约 2.7 MiB，DataFusion 的 `SortPreservingMergeExec` 内存池耗尽并中断回放。

改用共享 Arrow 句柄输入的首次完整回放触发 `CacheBusy`。原缓存读取器在交出句柄时
仍持有行组生产锁，合并器交错读取时可能等待同一把锁。改为只在单批写入和打开文件
期间持锁，新增同一行组两路交错读取回归测试。不同读者争到同一行组的后续批次时，
可能重新扫描前序行；单个共享块仍通过发布锁和原子替换同步。

沿用相同参数，在临时目录启用共享句柄输入，缓存上限 96 MiB，条目上限 2 MiB。
完整回放通过独立阈值订单对照，与原生 Catalog 路径的因子、订单、成交摘要逐项一致。
峰值 RSS 3,183,689,728 字节（2.97 GiB），交易结束 RSS 高水位 3,143,614,464 字节，
回放和导出 73.763 秒。回放临时产物峰值 105,315,593 字节，另有退出前的隔离缓存
97,401,432 字节，两处均随进程退出清理。本次仅一个共享冷缓存样本，仍超过 2 GiB。

### 将行情准备与交易回放分到独立进程

同一完整增量案例加 `--isolate-staging`。准备子进程只传回冻结的 Catalog 引用和
测量值，在启动交易前退出。父进程重建索引，沿用正常的冻结输入校验。各配置分别
运行一次，未控制 OS 页缓存。

| 回放输入 | 准备进程峰值 RSS | 交易进程结束回放时 RSS 高水位 | 交易进程最终峰值 RSS | 回放及导出 |
| --- | ---: | ---: | ---: | ---: |
| 原生 Catalog | 1,084,964,864 B | 2,601,091,072 B | 2,651,619,328 B | 72.849 s |
| 共享 Arrow，96 MiB 隔离缓存 | 1,087,209,472 B | 2,365,046,784 B | 2,415,329,280 B | 73.849 s |

两轮的独立阈值订单对照通过，因子、订单和成交摘要与同进程基准一致。
共享 Arrow 由临时验收入口显式选中，退出前缓存 97,401,432 字节。两轮其余临时产物
峰值均约 100 MiB，全部在退出时清理。共享输入的交易峰值约 2.25 GiB，仍超出
2 GiB 约 256 MiB。以上是 macOS 分进程测量，不能替代 Linux 执行节点的进程树
或容器硬限制验收。

同一基准以 `--isolate-staging --input-transport shared --factor-mode precomputed`
运行完整阈值案例，Rust 预计算与交易两段都由共享输入供给。预计算 147,390 行，
占 10,317,300 字节。交易进程预计算后的 RSS 高水位为 277,643,264 字节，
交易结束 2,374,713,344 字节，最终 2,425,995,264 字节（2.26 GiB）。
回放与导出耗时 74.429 秒，含缓存的临时产物峰值 202,717,025 字节，退出后清理。
独立阈值订单对照通过，因子、订单、成交摘要与前轮增量样本逐项相同。

共享基准在本机使用 96 MiB 私有缓存。执行节点经 Data I/O 服务共享时另有准入约束。
用两个查询槽（其中一个留给交互）和同一缓存根的 Unix socket 测试，批处理进程
持有唯一批处理槽时，Data I/O 生产者再次申请该槽会得到
`shared data query concurrency budget exhausted`。释放槽后同一请求准确返回
三行测试数据。缩短测试等待时间只用于重现。共享传输仍需在节点上解决这一冲突，
并测量 Linux 容器内的完整业务路径。

正式 RunSpec 的行情暂存与报告发布使用同一 Job 下的独立目录。暂存目录在成功或
异常退出时清理，报告由现有的原子发布流程完成。

### 通过独立 Data I/O 进程的完整 T/TL 回放

Data I/O 改为每流按需请求批次，生产者限制同时解码的批次数，worker 保持
整次回放的准入。24 条流在同一缓存根、单批处理槽条件下交错推进的回归测试通过。
同一主机以下列参数运行完整真实 T/TL 阈值案例：

```bash
python -m tests.benchmarks.bench_nautilus_real_t_tl_policy_matrix \
  --case-offset 60 --limit-cases 1 --factor-mode incremental \
  --isolate-staging --input-transport data-io --query-memory-mib 256
```

独立进程通过同主机 Unix socket 提供 24 路冻结输入。22 个上市合约、1,154,130 根 Bar，
148,278 笔订单及 148,170 笔成交通过独立阈值对照。因子、订单、成交摘要与原生
Catalog 基准逐项一致。交易进程结束回放时 RSS 高水位 2,323,808,256 字节，最终
峰值 2,374,942,720 字节（2.21 GiB），回放和导出用时 74.169 秒。
该 RSS 只覆盖交易进程。临时产物含 96 MiB 上限的缓存，合计峰值 202,717,022 字节，
退出后清理。该轮为一个 macOS 样本，OS 页缓存未控制。Linux 容器的 2 GiB
限制与完整正式 Job 报告仍需独立验收。

同一命令改用 `--factor-mode precomputed` 后，Rust 预计算与交易均经 Data I/O
输送。阈值订单对照通过，因子、规范化订单与成交摘要和增量模式逐项一致。
预计算后交易进程 RSS 高水位为 255,410,176 字节，交易结束 2,333,425,664 字节，
最终 2,382,954,496 字节（2.22 GiB）。回放和导出用时 74.691 秒。
另以 1 秒间隔对部分交易阶段采样 45 次，独立 Data I/O 进程 RSS 最高
119,456 KiB，采样值不代表该进程全程高水位。暂存、报告及隔离缓存的合计临时文件
峰值为 202,717,024 字节，退出后清理。

### 真实 T/TL 的完整报告导出

用同一增量阈值案例、独立行情准备和 Data I/O，调用正式 Job 的完整报告导出器。
原路径在 `orders.csv` 达到 32 MiB 时停止，运行峰值 RSS 3,349,643,264 字节，
没有发布部分目录。

完整 CSV 超过单件上限时，导出器把已写入的前缀压缩并继续写入同一个 gzip 流。
限额按磁盘文件字节计，生效于压缩后的文件。普通大小的报告仍使用 CSV。CouchDB
发布对每个已完成文件做内容寻址并逐文件流式上传。

修复后用相同真实输入重跑，在本机成功原子发布并完整读回以下文件：

| 产物 | 字节数 | 解压后数据行 |
| --- | ---: | ---: |
| tearsheet.html | 4,826,495 | — |
| orders.csv.gz | 11,082,171 | 148,278 |
| fills.csv.gz | 10,371,045 | 148,170 |
| positions.csv.gz | 20,091,858 | 80,580 |
| account.csv.gz | 4,112,698 | 313,531 |

该次总进程峰值 RSS 为 4,280,942,592 字节（3.99 GiB）。与先前的执行账本复测
使用相同诊断策略、禁用正式预热的窗口，完整报告读取验证覆盖账本和文件发布。
未在本轮连接部署 CouchDB，附件上传由本机 HTTP 集成测试核对协议、字节数和 SHA-256。
接下来仍需降低整表生成的内存，验收正式 Job 全链路的 2 GiB Linux 硬限制，
并核对原公网 Job。

订单、成交及账户报告改为分批构造表格后，以同一诊断 RunSpec 重跑完整 T/TL，
继续使用独立行情准备和 Data I/O。小窗口中，订单和成交 CSV 与 Nautilus
整表输出逐字节一致，账户报告列名和数据行逐项一致。

| 阶段结束 | 进程 RSS 高水位（字节） |
| --- | ---: |
| 原生交易回放 | 2,323,300,352 |
| Tearsheet | 2,410,119,168 |
| 分批订单和成交导出 | 2,443,231,232 |
| 持仓报告导出，账户导出尚未开始 | 4,205,871,104 |
| 分批账户导出与最终发布 | 4,205,871,104 |

完整导出再读回 148,278 笔订单、148,170 笔成交、80,580 条持仓和 313,531 条账户数据。
账户压缩文件的字节数和 SHA-256 与原整表样本一致。单轮各阶段 RSS 高水位显示，
当前的报告内存峰值出现在持仓报表整表构造期间，后续改造需保留同 ID 历史持仓快照。

### 持仓快照和账户状态的原生分批导出

Nautilus cache 提供借用式归档读取。报告从当前持仓和全部归档帧建立紧凑的
排序索引，每批传出 512 条持仓。排序使用归档帧自身的报告 ID，读取帧时另用
归档桶的原始持仓 ID 和序号。账户按事件时间及原始序号读取，每次最多复制
2,048 条事件。两类数据继续使用 Nautilus 的报告投影，保留快照标记及纳秒时间戳。
小窗口原生对照覆盖了 520 条跨批次快照、无对应当前持仓的归档及纳秒时间戳。

同一完整真实 T/TL 阈值案例和 Data I/O 配置，在最终原生构建上重新导出。
原生交易结束 RSS 高水位为 2,322,759,680 字节，最终为 2,440,953,856 字节
（2.27 GiB，前一组完整报告为 3.92 GiB）。逐件核对了回执的大小和 SHA-256，
并解压读回 148,278 笔订单、148,170 笔成交、80,580 条持仓和 313,531 条账户记录。
完整目录含回执，共 50,488,185 字节，临时产物已清理。交易阶段已超过 2 GiB，
Linux 硬限制验收仍待完成。以上均为单轮本机 macOS 样本，OS 页缓存未控制。

Nautilus Cache 变更触发了受限增量编译，构建进程树 RSS 高水位为 1,902 MiB，
Cargo target 采样高水位为 2,841 MiB。后续重编只覆盖组合扩展。验证后回收
两份内容与已安装扩展一致的链接产物，保留约 2,671 MiB 的可复用 Cargo 依赖。

### 组合统计借用原生账本

Nautilus 的组合分析通过借用读取账户、当前持仓和对应的持仓快照，分析器按原顺序
保存一份持仓，供内置和自定义统计使用。测试核对自定义统计读取跨边界的
520 条快照和当前持仓的完整成交事件。持仓历史首笔成交按开仓和平仓两笔预分配，
更多成交按需扩容。

在 macOS 26.5 arm64、Python 3.14、Nautilus 2.0.0rc8 上，用同一真实阈值案例、
独立行情准备、Data I/O 和 256 MiB 查询预算各测一次。OS 页缓存未控制。

| 完整报表测试 | 交易结束 RSS 高水位（字节） | 报表结束 RSS 高水位（字节） | 回放与导出（秒） |
| --- | ---: | ---: | ---: |
| 持仓预分配 | 2,324,905,984 | 2,441,756,672 | 83.889 |
| 持仓预分配与借用式分析 | 1,865,678,848 | 1,988,837,376 | 84.476 |
| 借用式分析，事先计算因子 | 1,876,377,600 | 1,995,784,192 | 84.130 |

三次回放均处理 22 个物理合约和 1,154,130 根 Bar，因子轨迹、完整报表中的订单和成交
语义摘要逐项一致。完整报表回执的每个文件通过大小和 SHA-256 校验。读回 148,278 笔订单、
148,170 笔成交、80,580 条持仓和 313,531 条账户记录。借用式分析样本的报告目录约
48.2 MiB，全部临时产物峰值约 179.3 MiB，退出时清理。
事先计算模式独立运行，在 Rust 中生成 147,390 行因子结果，占 10,317,300 字节。

```bash
POLARS_MAX_THREADS=2 RAYON_NUM_THREADS=2 \
  python -m tests.benchmarks.bench_nautilus_real_t_tl_policy_matrix \
  --case-offset 60 --limit-cases 1 --factor-mode incremental \
  --isolate-staging --input-transport data-io --query-memory-mib 256 --full-report
```

去掉 `--full-report` 可用按时间排序的精简账本核对阈值策略的独立订单预期。完整报表
可以用 `--factor-mode precomputed` 单独测量事先计算模式。两种模式导出完整报表的
macOS 进程峰值分别为 1.85 和 1.86 GiB。Linux 容器验收仍需核对真实 Job、worker cgroup
的 `memory.peak` 和 `memory.events`，以及独立 Data I/O 服务的资源占用。

本次使用单作业增量构建。两次编译的进程树 RSS 峰值分别为 2,386 MiB 和 1,899 MiB，
Cargo target 采样峰值分别为 2,991 MiB 和 2,841 MiB。完成后校验并回收安装扩展的
重复链接产物，保留约 2,671 MiB 可复用 Cargo 缓存。

诊断报表在关闭预热时不再生成会被丢弃的正式组合绩效统计。相同的实时增量 T/TL
样本重跑后，交易结束 RSS 高水位为 1,865,121,792 字节，报表结束为
1,981,480,960 字节，回放和导出用时 86.042 秒。报表共 50,486,152 字节，
临时产物峰值 187,994,790 字节，退出时清理。因子轨迹和订单、成交语义摘要与
前一组一致，完整报表逐件通过回执校验，四份账本的读回记录数一致。测试另行验证
正式报表继续使用冻结窗口内的 Nautilus 夏普和最大回撤指标。以上是本机单样本结果。

远程执行计划从 Manager 冻结的 Bundle 安装及 RunSpec 产品范围准备行情。
节点登记描述不再注入预制 Catalog 路径。对于已有完整来源绑定的旧计划，执行时按
冻结产品范围重新准备信号和实物执行目录，已保存的 Job 及报告仍可读。
远程 T/TL 验收使用真实 Local 数据源的产品引用和安装绑定。

本机正式 Job 同样依据冻结产品组及来源复建 Catalog 请求。本机和便携计划均冻结
`TR_MAX_INPUT_BARS`，默认 1,000,000 根。早期正式计划缺少该字段时使用执行节点
配置值。以 2024-02-19 06:30 至 2024-02-21 02:30 UTC 的 T/TL 真实窗口在本机
隔离 SQLite 中执行带安装绑定及本机来源两类 Job。两者均重新准备了四条上市合约
路由，各生成 6 笔订单。旧的预制目录及错误频率投影未参与执行。

RunSpec 和 Catalog 窗口在 UTC 纳秒精度下解析。连续信号回执记录换月观察的
`availability_basis`，回放时和冻结的实物路由核对。较早的首根 Bar 观察回执
按同一含义解读，行情摘要在路由部分记录该字段一次。


CLI 内置阈值和分组策略通过 `requirements.factor_bindings.signal` 指定已冻结的
`factor:v2` 引用，Web 策略绑定通过 `factor_bindings.signal` 指定同一身份。
因子别名只用于显示。规划器只读取 RunSpec 内冻结的策略声明和因子角色。
新 Job 不再保存重复的策略计划字段。重试根据冻结计划留存策略输入，旧 Job 的
策略输入归档仍按原有身份读取。
策略的产品来自冻结的 Venue 策略绑定与 RunSpec 产品组。新计划省略策略块的
`products` 投影。已有完整产品组的计划在重放时按该组解析信号目录。


`traderesearch strategy intent describe` 读取 Web 共用的策略模板目录。
`strategy intent configure` 通过 `--template`、`--product-group` 和
`--role signal=FACTOR_REF` 创建绑定，也可按策略 ID 编辑现有绑定。
策略参数可用 `--parameter KEY=VALUE` 配置。更新沿用工作区修订控制，
保留所选 Manager、数据源丛及生成物，并让修改后的配置重新解析执行绑定。

### 复权输入规划变更后的 T/TL 全窗口复测

在 `bd3d41614` 的复权输入规划上，沿用以上隔离行情准备和 Data I/O 命令，
分别运行 `incremental` 与 `precomputed`，每种模式一个独立样本。使用 macOS
26.5 arm64、Python 3.14、Nautilus 2.0.0rc8，Polars 与 Rayon 各限制两个线程，
未控制 OS 页缓存。两次均使用 LocalCNFutures 的 T/TL 1 分钟行情，UTC
窗口为 2024-01-01 至 2026-05-28，共 22 个上市合约及 1,154,130 根 Bar。

| 模式 | 回放进程峰值 RSS（字节） | 独立 Data I/O 峰值 RSS（字节） | 回放与完整报表（秒） | 临时产物峰值（字节） |
| --- | ---: | ---: | ---: | ---: |
| 事件增量 | 1,983,741,952 | 117,538,816 | 163.798 | 188,051,483 |
| Rust 预计算 | 2,000,175,104 | 123,043,840 | 87.354 | 188,056,349 |

两种模式的因子轨迹、订单语义和成交语义 SHA-256 逐项相等。两次分别读回
148,278 笔订单、148,170 笔成交、80,580 条持仓和 313,531 条账户记录。
成交与路由均使用上市合约。预计算执行一次，写出 147,390 行因子值，计
10,317,300 字节。完整报表校验通过，临时产物均在退出时清理。两次耗时为
单样本观测。公网原研报 Job 对照及 Linux worker cgroup 的硬限制与 OOM
计数仍须独立验收。 Linux 验收入口启用 cgroup 校验时使用并发为 1 的 Celery prefork，
从 Job 记录取得执行 PID，在子进程存活时检查它的父进程和 cgroup，再核对
终态 PID、内存峰值、swap 和 OOM 计数。

使用已安装 Local 数据源丛并配置隔离的 RabbitMQ、CouchDB 与 Data I/O 后，
`python -m tests.benchmarks.verify_native_celery_job` 可用 `--t-tl-window START END`
提交真实 T/TL 连续序列回放。输入边界使用带时区的 ISO 时间，正式绩效起点可用
`--trading-start` 指定。完整窗口可通过环境变量 `TR_MAX_INPUT_BARS=2000000`
覆盖默认 Bar 数预算，使用 `--cgroup-memory-mib 2048` 核对硬限制，并用
`--data-io-socket` 指定独立进程的 socket。若准备用于验收的空 cgroup v2
允许写入 `cgroup.procs`，加 `--worker-cgroup /sys/fs/cgroup/<group>`，让验收控制器
和 RabbitMQ、CouchDB、Data I/O 留在 Worker 组外。启动器在导入 Celery 前加入该组，
其 prefork 子进程和行情暂存子程序继承同一资源限制。完整阈值诊断可设置
`--family-mode threshold-quantile --diagnostic-only --minimum-bars 1151700
--minimum-orders 148278`，并分别使用 `--factor-mode incremental` 和
`--factor-mode precomputed`。回执记录实际规模和预设下限。该入口从 RunSpec
规划并由 Worker 准备行情。此窗口的 1,151,700 根 Bar 不含 18 个到期合约各
135 根最后交易时段结束后的源数据，订单门槛仍为 148,278。验收会检查
成交时间不超过该合约冻结的最后交易时段。
验证完成或运行失败后，验收入口删除本次创建的独立 CouchDB 数据库。
本机验收目录保留 Job 记录、所读报表清单和验证回执。
先完成一种因子模式，再给另一种模式传入
`--compare-receipt <第一轮目录>/receipt.json`。比较同一冻结配置、行情
来源指纹、Bar 数、订单与成交语义摘要及净值报表摘要。订单忽略引擎生成
的 ID，成交保留策略、账户、挂牌合约、方向、数量、价格、费用和事件时间。

验收回执核对每条信号路由的 Bundle 安装身份，并流式核对成交账本的合约和文件
哈希。以 2024-02-19 06:30 至 2024-02-21 02:30 UTC 的真实本机窗口直接运行该
规划及回放入口。两种模式均经过独立 Data I/O 进程，使用四条上市合约路由，各产生
6 笔订单和 5 笔成交，行情输入摘要和成交语义一致。该轮是 macOS 直接回放，
独立 Data I/O 峰值 RSS 为 73,236,480 字节。Linux 容器、Celery 与 CouchDB 的组合
容量验收仍需在隔离环境完成。


### 样本切分报表

回测在“生成物”中独立登记报告、订单、成交、订单事件、回放行情、持仓、账户、换手率和因子序列。
默认空选。配置页面根据测试类型的登记表展示可选生成物，RunSpec 的
`output_requests` 冻结所选项目，执行节点只调用对应写入器。新 RunSpec 丢弃旧版
`generate_backtest_report` 设置。回测因子序列来自原生执行轨迹，IC 因子序列复用
已计算的结果。任务结果留存与生成物选项分别管理。回执记录实际写出的文件及其摘要。
订单事件生成物读取 Nautilus 缓存中各订单的原生事件；记录订单内序号、原生事件类型和
事件时刻，成交价格、数量、拒绝原因等字段按事件实际提供的值写出。文件沿用生成物的
独立选择、大小上限和回执校验。订单内序号用于区分同时间戳的多个事件。
本机可用 `python -m tests.server.bench_nautilus_real_roll_route` 重跑 T、TL 换月窗口。
2026-11-17 的增量模式各读 42 根真实 Bar。T 导出 12 条事件和 3 笔成交，TL 导出 26 条事件和
5 笔成交。按订单、实物合约、成交编号、数量、价格与事件纳秒时间核对两份账本。
两个窗口同一进程的 RSS 高水位约 944 MiB，回放含报表分别为 0.037 秒和 0.008 秒。
这两组是本机短窗口单样本，系统页缓存未控制。
回放行情是额外选择的生成物。它从本次运行已核验的物理 Catalog 读取 Nautilus 的
原生 Arrow 显示投影，每次查询只覆盖一段时间，全部压缩文件及清单合用 32 MiB 输出预算。
清单随回执保存市场输入摘要、合约与来源身份。图表按可用时钟（`ts_init`）绘制，
仅把同一物理合约、同一可用时刻的保留成交标在 K 线上。
T 与 TL 短窗口各导出 28 根物理 Bar，分别对齐了全部 3 和 5 笔成交。
因子清单记录同一市场输入摘要与执行路由的可用纳秒。独立因子图按已冻结的策略、角色
及产品索引读取原生序列，保留空值，只展示本次更新的单元格。叠加时以原生
`available_at_ns` 判定生效合约，图表秒级横轴向后取整至信号已可用的首秒。
缺少可验证路由的历史清单仍可独立查看。真实 T、TL 短窗口各核对 14 次新发布，
换月前后分别 6 和 8 次，归属与 Catalog 中的时点路由一致。


因子评估和 IC 分别登记因子序列数据、概览图和统计摘要，可独立选择。
表单、JSON 编辑器和新任务提交都按当前测试类型的登记项校验。概览图按可用窗口写入 PNG，
统计摘要包含 CSV 和 JSON 两种格式。正式因子评估只在选择某个序列生成物时整理序列。
因子评估和 IC 的原始因子序列只由序列数据生成物写出，完整结果留存也不重复序列化这些值。
重新打开早期配置时，已选择的因子序列组合展开成这三项；历史 Job 仍按冻结配置读取和重试。因子序列由 Alpha Rust 以 gzip JSONL 流式写入，
单文件上限 32 MiB。其清单记录产品顺序、输出槽位、策略和因子引用。
“样本切分”默认留空。生成报告且选择日期时，RunSpec 在
`nautilus_contract.report_analysis.evaluation_split_date` 冻结 UTC 报表日期。
报表将切分日计入样本内，随后日期计入样本外。三组统计都从正式窗口内的
Nautilus 组合日收益计算，写入回执的 `return_segments`。同一 Venue 账户下的策略
共享账户，因此切分统计的作用域是该 Run 的组合。各账本仍完整导出，诊断回放只
记录切分日期。已有报表按原产物读取。

本地验收使用 T2403 的 720 根真实分钟 Bar，覆盖切分日两侧。报表回执的样本数量
和最大回撤分别与 Nautilus 日收益和原生指标核对。该用例采用独立目录与合成下单规则。

### Catalog 回放前核验

类型化引用与运行时回执校验数据源丛成员、Bar 类型、内容版本，以及已声明的信号来源节点和安装身份。Worker 在 Nautilus 扫描目录前核对 Parquet 清单和每个文件的大小及 SHA-256。新增、缺失、重复的清单文件会阻止回放。

本机 arm64、Python 3.14.0，使用 T2403 的 240 根真实分钟 Bar 暂存 81 个 Parquet 文件（237,723 字节）。同一目录交替比较旧校验和完整清单校验，各预热 4 次后取 10 个热样本，中位数分别为 3.21 ms 和 2.49 ms，范围为 3.07–3.52 ms 和 2.36–3.09 ms。此样本只测目录和摘要校验，不测行情准备或交易回放。

物理合约与信号 Catalog 都要向绑定路径证明数据源丛版本、清单指纹、Manager、节点和安装引用。选定安装的加载器只可返回自身成员的 Catalog，并写入该安装的暂存目录。真实 T/TL 短窗验收通过正式暂存入口绑定本机诊断安装。两种因子模式各处理 32 根 Bar，各发出两笔订单，成交与因子轨迹一致，成交合约为 T2403 和 TL2403。诊断账户显式使用 1,000 万元起始资金，峰值 RSS 约 0.91 GiB，退出时清理暂存。

期限结构的快照目录采用相同的 Parquet 清单与文件校验。Nautilus Worker 在执行因子与撮合前，按已验证的行情、结算和期限结构回执，以及传给原生订阅的实际换月参数，计算稳定的输入摘要。已记录摘要的 Job 再次执行时要求摘要一致。目录位置与暂存耗时不影响比较。早期 Job 或首次执行在保存摘要前中断的 Job，从下一次成功执行开始记录摘要。

### 成交日换手率

原生报表按账户与 UTC 日期输出 `turnover.csv`。Rust 读取 Nautilus 成交事件，
按品种的原生名义金额计算规则汇总当日绝对成交金额，再除以该账户的 UTC 日初
盯市权益。回放首日允许使用首次成交前的初始权益快照。均值以有成交且可估值的
账户日为样本，回执同时给出全部成交日和有效观测数。缺日初权益、成交无法估值、
币种不同或存在撤销成交修正时保留对应原因。存在成交撤销修正的账户暂不计算均值。

账户包含该 Venue 上使用它的全部策略。此日度口径使用开盘权益，旧报表的逐事件
权益口径和价格漂移代理值随旧写入路径退役。历史生成物依照原口径读取。

同一完整 T/TL 阈值回放覆盖 22 个物理合约和 1,154,130 根 Bar。换手率报表包含
578 个有成交的 CFFEX 账户日，全部可估值。各日成交数相加与原生账本的
148,170 笔成交一致，因子轨迹及订单和成交摘要与先前样本相同。报表结束 RSS
高水位为 1,982,480,384 字节，交易与导出用时 86.245 秒，临时产物峰值
188,044,198 字节。以上为本机 macOS 单样本，查询预算为 256 MiB，启用独立
行情准备及 Data I/O。单作业增量构建峰值为 1,254 MiB RSS。校验并回收两份
重复链接产物后，保留约 2,671 MiB 可复用 Cargo 缓存。

同一真实阈值窗口的本机复测中，实时增量和预计算分别处理 1,154,130 根 Bar，
产生 148,278 笔订单和 148,170 笔成交。两轮的因子轨迹、订单语义和成交语义摘要
逐项相同，持仓、账户和换手率报表的读回记录数一致。每种模式各运行一次，交易和
导出分别耗时 86.321 秒和 105.942 秒。交易进程峰值分别为 1,984,004,096 字节和
1,993,621,504 字节，行情准备进程分别为 1,100,808,192 字节和 1,112,883,200 字节。
使用已有本机扩展、独立行情准备和 Data I/O，查询预算为 256 MiB，临时产物峰值约
179.3 MiB，退出时清理。进程峰值口径不包含 Data I/O 服务，Linux cgroup 验收待完成。

本机再次用相同 T/TL 窗口和 256 MiB 查询预算运行完整阈值诊断。增量、预计算两种模式
在同一进程依次执行，各处理 1,154,130 根 Bar、148,278 笔订单及 148,170 笔成交，
因子轨迹、订单和成交摘要全部一致，分别耗时 85.476 和 84.872 秒。独立行情准备峰值
为 1,101,365,248 字节，独立 Data I/O 服务峰值为 135,757,824 字节。连续运行的回放进程
峰值为 2,110,373,888 字节，包含前一轮进程的内存高水位。采样记录的临时产物峰值
188,053,381 字节，退出时清理。macOS arm64、Python 3.14，OS 页缓存未控制，每种模式
一个样本。Linux 仍需在禁用 swap 的独立 cgroup 中复测，并采集内存峰值和 OOM 事件。


### Venue 设置的旧草稿转换

保存过的全局 OHLC 分配和手续费可在草稿冻结时转换为各 Venue 的原生参数。
每个 Venue 已指定的 FeeModel 优先。新 RunSpec 不再保存全局 OHLC 分配及旧费用模式、
金额、币种和规则集设置。原生回放从 `venues[].native_config` 读取撮合与费用参数，
历史 Job 的冻结输入与报表仍可读取。

### 换月比例输入的交易日与读取窗口

新信号 Catalog 在换月路由回执中保留第一根 Bar 的交易日标签。夜盘开盘属于下一交易日时，
可以读取自然日当天已经结束的日线；节假日后的交易日标签也不能让读取日期越过事件当日。
已暂存的早期回执继续按原时钟推导。比例输入按每个产品的实际换月截止日和 Alpha 预热
需求批量读取，每份复合比例计划只推导一次历史需求，同一合约与截止日的 Rust 求值复用。

本机用 LocalCNFutures 的真实 T2403→T2406 和 TL2403→TL2406 短窗各验证默认前复权
与复合结算价算子。每案各运行三次增量及预计算回放，两模式的因子轨迹、订单及成交一致。
每次回放 42 根 Bar，T 与 TL 分别产生 3 笔与 5 笔成交。默认比例每案一次读取 52 行，
复合比例每案两次读取 104 行、一次 Rust 求值；读取和汇聚约 42–96 ms。回放中位数约
9–13 ms，进程峰值 RSS 1,004,191,744 字节，暂存目录退出时清理。该验收使用本机真实
行情与诊断策略；跨节点的绑定和夜盘日期边界由 Broker 合同测试覆盖。

比例的两侧按同一交易日求值。信号 Catalog 提供上一可见交易日时，每一侧都要覆盖该日，
实际算子仍可在自己的 Alpha 计划内使用滞后值。早期或窗口较短的 Catalog 没有上一交易日
摘要时，两侧历史面板的最近可用日期必须相同。显式数据源丛引用按该成员声明的物理栏位
读取，缺列会报错。分节点合同测试覆盖分子、分母缺少目标日期和早期回执两侧日期不一致。
真实 T/TL 的四组短窗复验中，增量和预计算各跑三次，因子轨迹及成交摘要与上次一致。

### 逐 Venue 资金字段迁移后的回放验收

2026-11-17 在本机 macOS arm64、Python 3.14，以现有 Nautilus 与 Alpha 原生扩充复测。
取 LocalCNFutures 2024-01-01 至 2026-05-28 UTC 的 T/TL 分钟数据，执行完整分位阈值
策略诊断。行情准备独立进程，回放通过独立 Data I/O 读取，查询预算 256 MiB。
预计算与增量在同一回放进程依次各运行一次，未控制 OS 页缓存。

| 运行模式 | 回放与完整报表（秒） | 交易阶段进程 RSS 高水位（字节） | 完整报表 RSS 高水位（字节） |
|---|---:|---:|---:|
| 实时增量 | 87.31 | 1,868,611,584 | 1,988,231,168 |
| 预计算 | 88.78 | 2,069,069,824 | 2,085,879,808 |

各模式处理 1,154,130 根 Bar、22 个实物合约、148,278 笔订单及 148,170 笔成交，
因子轨迹、订单及成交的语义摘要一致。完整生成物回执、字节与内容哈希校验通过，
持仓、账户及换手率分别读回 80,580、313,531、578 行。独立行情准备和 Data I/O 的
进程峰值分别为 1,102,020,608、136,577,024 字节。临时产物采样峰值为 188,054,456 字节，
退出时清理。回放进程高水位会保留上一模式的记录。Linux 2 GiB 无 swap 的 cgroup、
原公网 Job 冻结配置仍需单独复验。

等价测试另外从正常的配置保存及提交入口使用逐 Venue 的余额、策略路由和每口费用。
RunSpec 从这些余额推导统一币种与总资金，并将原生 FeeModel 参数传给执行契约。
旧草稿仍可读取；提供的显式全局资金若与 Venue 余额冲突，冻结时报错。

### 回放掛單價格

「回放行情」和「掛單價格」由回測類型分別註冊，使用者可逐項選取。
若同時保留兩種生成物，React 會按實物合約及可見行情時間窗疊加掛單區間。
「掛單價格」也可單獨下載。Worker 在撮合完成後於 Rust 以 Nautilus 原生
訂單狀態重放事件，輸出接受、改價、剩餘量變更和終止所劃分的半開區間。
回測結束時仍開放的區間以引擎時鐘為上界。生成物受壓縮位元組預算限制，
前端按訂單或策略篩選，可繪製上限為 4,096 段。

本機使用 T2403 的 12 根真實分鐘行情與診斷策略，驗證同一筆買單獲接受、
改價、撤單所形成的兩段區間，並在桌面和 390 像素寬的 React 預覽核對了
合約、價格與圖層。整合測試逐一比較掛單輸出的起迄時間與 Nautilus 原生事件，
並確認壓縮預算超出時不發布不完整的生成物。

### 移出診斷回放後的等價驗收

測試專用的小窗回放及合成下單保存在 `tests/nautilus_catalog_probe.py`，
正式 bridge 保留行情清單核對及有界批次讀取。原有 T/TL 下一根 Bar 開盤撮合、
逐日結算、樣本內外統計、凍結來源身份與檔案清單測試持續由 Nautilus 執行。
測試和基準共用依 LocalCNFutures 配置讀取的真實資料夾具。

在 macOS 26.5 arm64、Python 3.14，沿用本章的完整報表命令並省略
`--factor-mode`，在同一進程依次執行增量及事先計算。Polars 與 Rayon
各限兩執行緒，獨立行情準備和 Data I/O，查詢預算 256 MiB，OS 頁快取未控制。
每個模式取一個樣本，涵蓋 2024-01-01 至 2026-05-28 UTC。

| 模式 | 回放與報表（秒） | 交易階段進程 RSS 高水位（位元組） | 報表完成時 RSS 高水位（位元組） |
| --- | ---: | ---: | ---: |
| 增量 | 85.111 | 1,867,137,024 | 1,979,252,736 |
| 事先計算 | 86.294 | 2,059,255,808 | 2,071,363,584 |

兩模式各處理 22 個上市合約、1,154,130 根 Bar、148,278 筆訂單及
148,170 筆成交。因子、訂單語義和成交語義摘要一致。報表通過回執校驗，
兩輪各讀回 80,580 條持倉、313,531 條帳戶與 578 條換手率記錄。
行情準備及 Data I/O 的獨立進程 RSS 高水位為 1,099,350,016 和
135,430,144 位元組。臨時產物峰值 188,057,143 位元組，退出時清理。
這次涵蓋一個完整窗口的分位閾值診斷及報表校驗。公網歷史 Job 的原始逐筆
差分、Linux 2 GiB 且禁用 swap 的 worker cgroup 仍須個別驗收。

### 完整 T/TL Worker 路徑

2026-11-17 在本機 macOS arm64、Python 3.14，以兩個獨立程序分別透過
`DispatchOutbox`、`DispatchWorker` 與 `NautilusJobExecutor` 執行同一全窗的
分鐘級分位閾值診斷。各程序從空的暫存目錄開始，Data I/O 以 Unix socket
提供共享讀取，查詢快取限 96 MiB，Polars 與 Rayon 各限兩執行緒。每種模式
一個樣本，OS 頁快取未控制。工作程序同時負責暫存行情、回放與發布生成物，
使用隔離的 SQLite Job 及合約規格，未經 Celery、RabbitMQ 或 CouchDB。

策略訊號的日頻排程只綁定安排過的輸出。進場與出場即使引用同一個因子，
仍讀取原始輸出欄位。驗收 Job 額外顯式凍結兩個分位因子的分鐘頻率，
避免以低換手負載通過驗收。

| 模式 | Worker 總耗時（秒） | Worker RSS 高水位（位元組） | INFO stdout（位元組） |
| --- | ---: | ---: | ---: |
| 事先計算 | 117.88 | 2,774,876,160 | 697,794,501 |
| 實時增量 | 118.13 | 2,783,395,840 | 688,354,348 |

兩輪各處理 1,154,130 根 Bar、22 個上市合約，產生 148,278 筆訂單、
148,170 筆成交及 147,390 次策略訊號發布。以 Job 儲存記錄讀回每個生成物，
校驗大小和 SHA-256。訂單及成交的語義 SHA-256 一致。兩輪的診斷部署
使用不同的 Manager 與節點標識，因此包含安裝來源身份的市場輸入摘要不同。
Data I/O 峰值各約 125 MB。這次仍超過單程序 2 GiB，Linux 無 swap 的
cgroup 驗收及公網原始 Job 的逐筆對照有待完成。

回放引擎的 stdout 調為 WARNING，保留警告、錯誤與原生帳本生成物。
再以相同的 Manager、節點與資料安裝身份逐模式執行完整 Worker 路徑。
兩輪的市場輸入、訂單與成交語義摘要相同，且每份生成物大小與 SHA-256
校驗通過。兩輪的策略輸出欄位和發布次數與原試驗相同。

| 模式 | Worker 總耗時（秒） | Worker RSS 高水位（位元組） | INFO stdout（位元組） |
| --- | ---: | ---: | ---: |
| 事先計算 | 114.20 | 2,776,055,808 | 0 |
| 實時增量 | 116.41 | 2,763,653,120 | 0 |

此變更去除了大量逐事件日誌。後續的 2 GiB 驗收仍須覆蓋行情暫存、
回放與生成物發布，並量測 Linux cgroup 的整個程序樹。

### Worker 行情暫存的程序邊界

同全窗的階段量測顯示，原本在 Worker 準備完行情後 RSS 高水位
約 1.10 GB，撮合完成已達 2,689,466,368 位元組。完整報表和發布
只將高水位提高到 2,761,359,360 位元組，因此先隔離行情暫存階段。

正式 Worker 以目前的 Python runtime 啟動一個短命暫存子程序。子程序
沿用執行節點的資料源丛與原來的行情預算，寫入同一組工作目錄，回傳
有型別的清單及路由索引。Worker 在子程序退出後核對清單和路徑，
再開始預計算或撮合。收到取消時終止並回收子程序；若 Worker 非正常
退出，子程序的標準輸入管線關閉，租約隨即終止。暫存控制資料留在 Job
自己的工作目錄，沒有新增服務、同步協議或跨節點責任。

macOS arm64 上用完整正式 Worker 路徑重跑。隔離驗收只覆蓋來源規格
的 SQLite 路徑，並用實際本機行情、同一凍結 Manager 和節點身份、
同一 96 MiB Data I/O 快取上限。每種模式各一個樣本，OS 頁快取未控制。

| 模式 | Worker 總耗時（秒） | Worker RSS 高水位（位元組） | 暫存子程序 RSS 高水位（位元組） |
| --- | ---: | ---: | ---: |
| 事先計算 | 115.18 | 1,984,102,400 | 1,087,307,776 |
| 實時增量 | 115.07 | 1,974,157,312 | 1,091,289,088 |

兩輪各處理 1,154,130 根 Bar、22 個上市合約、148,278 筆訂單、
148,170 筆成交。逐件讀回生成物並核對長度與 SHA-256，市場輸入、
訂單及成交摘要一致。上述為各程序的 macOS 高水位，Linux 的
2 GiB 無 swap cgroup 還須涵蓋程序樹及頁快取計量。

回放核心與測試統一使用凍結執行契約。跨節點因子測試使用兩個來源
的同名連續序列，成交只落在選定的實物合約。期限結構只接受有回執的
來源目錄。兩種 T/TL 策略基準也直接選用正式註冊的訂單及成交生成物，
共用正式寫出、壓縮及回執格式。

### 公網歷史淨值的完整性與差分檢查

`traderesearch job query-artifact JOB equity_curve_data --file QUERY.json`
沿用 React 的 Manager 投影端點。以 `mode=series`、`max_points=2000`
和不重疊的毫秒時間窗查詢，保留每窗的 Job、生成物、儲存節點及抽樣回執。
兩份歷史 Job 應各自和依自身凍結配置重放的 Job 比對。

```bash
python -m tests.benchmarks.verify_historical_equity \
  --reference original-window-1.json original-window-2.json \
  --replay replay-window-1.json replay-window-2.json
```

比對要求每窗無抽樣、時間戳不重疊、合計點數等於源點數。比較時將帶時區的日期與整數時間戳轉為 UTC 奈秒，整數預設為毫秒，可分別用
`--reference-integer-unit` 或 `--replay-integer-unit` 指定來源單位。差異依缺少或
多出的時間戳、淨值、回撤及歷史最大回撤分別計數。
目前測試用 Manager 的實際投影程式處理 2,702 筆合成資料。這項比對只驗證
淨值曲線，原始 Job 未保留的逐筆資料仍無法由此驗證，正式凍結配置重放
也仍需產生同頻率的可比較輸出。

新回測可個別選取「帳戶淨值」。報表以 Nautilus Portfolio 的原生
快照為來源，按帳戶和快照時間發布淨值、回撤與歷史最大回撤。
預熱窗之前的快照不納入正式曲線，無法可靠估值的快照保留空值。
輸出共用原生報表的位元組預算和雜湊回執。引擎的既有取樣頻率維持不變，
因此能讀回新回測的淨值，不代表已取得與歷史 T/TL 相同的時間網格。

### 全窗真實 T/TL 淨值複驗

2026-11-17 在 macOS arm64 用既有完整報表命令省略 `--factor-mode`，以
LocalCNFutures 的 T/TL 分鐘資料跑 2024-01-01 至 2026-05-28 UTC 的分位閾值策略。
Polars 與 Rayon 各限兩執行緒，行情暫存、Data I/O 各有獨立程序，查詢預算
256 MiB。增量及事先計算在同一回放程序內各執行一次，OS 頁快取未控制。

兩輪各處理 22 個上市合約、1,154,130 根 Bar、148,278 筆訂單及 148,170 筆成交。
因子軌跡、訂單與成交語義摘要一致。兩輪均讀回 CFFEX 帳戶的 878 筆 CNY
原生淨值快照，878 筆都有估值。淨值、回撤與歷史最大回撤共用的報表位元組
SHA-256 為 `549e97e8a11f7faf954e80e77ee30520e9fc9ea6551545b0e4aef440ce5b9769`。

增量及事先計算的回放與報表分別為 85.033、84.579 秒。回放程序累積 RSS
高水位分別為 1,981,382,656 與 2,105,081,856 位元組。獨立行情暫存和 Data I/O
的峰值分別為 1,095,925,760 與 135,364,608 位元組。臨時產物峰值 188,122,241
位元組，退出後已清理。這次沒有經過 Linux cgroup、Celery 或 CouchDB。公網
歷史 T/TL 各有 2,702 筆觀測，原始凍結配置和取樣網格仍需分別復現。

### 歷史 Job 因子來源與目前的 Rust 計畫

2026-11-17 從公網 Manager 讀回 T/TL 兩筆已完成 Job 的凍結配置和附件
清單，仍各有七件保留附件。用本機檔案核對 `TsHistCmp` 與
`TsDurDevDayScope` 的原始 SHA-256 與長度。後者的一份本機副本末尾多
一行結尾 LF，僅在隔離診斷目錄去掉這個位元組後才與凍結摘要相符。
公網 7997 在 TCP 建立後仍未完成 TLS，這輪沒有下載或恢復附件。

兩份完全相符的外層源碼由目前 Alpha 計算出的公式指紋與歷史指紋不同。
`freeze_paper_duration` 可用歷史 Job 和這兩份已驗證的位元組重凍結，
以保留相同參數別名作為診斷。原 Job 只記錄內層 `SgChgDurDay` 與
`SgChgPct` 的參數別名。本次採用本機 SQLite 的版本，回執會單獨記錄
其 SHA-256 及未由 Job 固定的狀態。新引用不覆寫歷史 Job 的引用。

實測重凍結發現，Alpha 搜尋謂詞內隱式包裝的 `FactorParam` 會將凍結
記錄當成數值。修正後使用與顯式參數引用相同的宿主解析，四層因子均可
建立 Rust 計畫。舊的獨立面板診斷未提供新復權算子所需的換月輸入，仍無法
執行這個計畫。正式回放須經 Nautilus 的換月輸入路徑，也須核對原有策略的
目標和上限保證金比例，才能比較歷史淨值。這次查詢未改動任何遠端 Job。

### 歷史因子鏈的原生換月診斷

本機以 `tests.benchmarks.bench_historical_duration_native` 執行上節
重凍結的四層因子。信號使用 T、TL 各自的原始主力序列，交易使用原生
上市合約 Bar。原生復權讀取兩邊合約上一交易日收盤價，各品種綁定十次
換月。一次診斷共讀 3,341 條日資料、264,944 位元組，兩次批次讀取耗時
0.132 秒。行情自 2024-01-01 UTC 載入，因子比較從歷史 Job 的
2025-02-03 09:00 至 2026-05-27 15:00（Asia/Shanghai）。

兩種模式各回放 1,154,040 根 Bar。在比較範圍中，共 81,075 列
軌跡，各品種有 318 個有限的日頻策略信號。因子軌跡逐位元組一致，
47 筆訂單和 46 筆成交的語義摘要也一致。本機 macOS 回放分別耗時
4.551 秒（實時增量）和 8.778 秒（事先計算），同一進程的 RSS
高水位 366,936,064 位元組。暫存和 Data I/O 子進程峰值分別為
1,101,365,248 和 137,248,768 位元組。暫存磁碟峰值 125,370,323
位元組，退出後已清理。每種模式執行一次，OS 快取未控制。

兩份內層來源仍未獲歷史 Job 固定摘要的證明。這次執行共用診斷帳戶和
零費用，仍須分別復現原 Job 的策略、保證金及費用規則和原始淨值時間
網格。Linux 2 GiB 無 swap 的完整 Worker 驗收須在隔離 Linux 執行。

### 公告手续费和原生交易日库存结转

用 `bench_historical_duration_native --historical-fee-db` 重跑上节行情区间。
启动前只读 T/TL FieldHistory，行情收据提供 22 个上市合约的交易日时钟。
冻结得到 22 条费率，耗时 48.390 秒。每种模式回放 1,154,040 根 Bar，另外
通过 Nautilus 的 `EndOfSession` 事件结转 3,348 次平今库存。单独测试用
T2403 的两日分钟行情验证基础回测不开日结时仍按平昨费率收费，覆盖原生
Catalog 和共享 Data I/O 两种输入。日结提供同一交易日库存结转时仅使用日结。

两种模式的因子轨迹、47 笔订单及 46 笔成交摘要一致，总手续费均为 564.00 CNY。
增量回放 4.636 秒，预计算回放 8.943 秒。回放进程 RSS 高水位 400,080,896
位元组，暂存和 Data I/O 子进程分别为 1,116,012,544、171,212,800 位元组，
临时磁盘峰值 125,793,479 位元组。Apple arm64，Polars 和 Rayon 各限两线程，
各模式运行一次，OS 页缓存未控制。使用哈希相符的两份外层源代码及本机内层
依赖的重冻结诊断。原 Job 资金、保证金、内层源代码和净值网格仍待对帐。

固定合约费率准备改为查询候选生效点。数据源枚举同一合约的精确生效时间及
只有交易日的规则，回放读取初始快照、发生候选变动的时间和末尾快照。可换月的
产品仍逐日解析。相同的 22 个合约、相同窗口与公告条件重测，费率冻结从
48.390 秒降至 0.936 秒，各跑一次。前后的费率表、因子轨迹、订单和成交
摘要全部相符，两种模式仍各收取 564.00 CNY。增量和预计算分别为 4.601 秒
及 8.872 秒。回放进程 RSS 峰值 398,802,944 位元组，
临时磁盘峰值 125,793,478 位元组。

### 保证金变更的原生回放事件

Nautilus 的 `BacktestEngine.enable_instrument_data_updates` 对已注册合约启用
流式定义更新。原生 Catalog 按有效时刻合并定义事件和 Bar，同一时刻将定义流
置于行情流之前。更新沿现有 matching engine、账户和 Portfolio 路径重估，
重置引擎时恢复原始合约。回放测试在六根合成 Bar 中间将保证金从 2% 改为 4%，
验证同一时刻的行情回调看到新值、持仓仍只有一笔、锁定金额从 2,059.00 CNY
重估为 4,118.00 CNY。事件由稀疏的逐合约名义比率表生成。

正式 Job 可在配置冻结时写入 `nautilus_contract.historical_margin_schedules`。
表按实际合约 ID 索引，每条记录包含纳秒时间、初始保证金比率和维持保证金比率，
两个比率使用 Nautilus 能精确表示的十进制字符串。两项分別供開倉與持倉風控使用；
按多空区分的交易所保证金规则需要另行映射。回放用窗口起点前最后一条记录设置原生比率，只为窗口内
的变化生成定义事件。Catalog 和共享 Data I/O 都在同一时刻先处理定义、再处理行情。
Worker 验证用真实 T/TL 行情和显式配置的比率变更，检查账户账本的锁定保证金。

多 Venue 回放由同一 Nautilus 引擎发布一份可选的 `account.csv`。导出遍历引擎
的所有 Venue，每次读取一个账户的原生事件批次。账本按 Venue 排列，各账户内部按
事件时间排列，以原生 `account_id` 和 `currency` 保留账户边界。双 Venue 引擎测试
将每个账户的导出行与 Nautilus 自身报告逐行比对，包括无成交 Venue 的初始余额。

2026-11-17 使用 LocalCNFutures 的 2025-05-19 至 2025-05-23 UTC 分钟数据，
以 `bench_nautilus_real_t_tl_policy_matrix --case-offset 60 --limit-cases 1 --full-report
--isolate-staging --input-transport data-io --query-memory-mib 256` 复测完整生成物。
每种模式各运行一次，分别处理 6,120 根 Bar、1,028 笔订单和 1,028 笔成交，
两轮各读回 2,173 条账户记录，因子、订单、成交与净值摘要相符。macOS arm64
的回放、独立暂存及 Data I/O 进程 RSS 高水位分别为 336,887,808、979,484,672
及 73,056,256 位元组。Polars 和 Rayon 各限两线程，OS 页缓存未控制，
临时产物峰值 24,230,496 位元组并在运行结束时清理。

本机 FieldHistory 的 T/TL 各只有一条以 2023-12-18 为基准的多头名义保证金记录。
空头、逐手规则以及历史 Job 的账户加成尚无完整证据，原始保证金对账仍待补齐。

### 策略规则的 Python 副本退役

排序、筛选、分配和再平衡使用 Alpha 的 Nautilus Rust adapter。测试以 T/TL
真实 Bar 构造同分因子信号，反转来源输入次序，验证同分依产品标识分桶，
各组只成交对应的上市合约。现有原生测试仍覆盖缺失值、空组、权重分配及
买入持有。旧资金池预算语义保存在 ADR-042。

退役后在 macOS arm64 以共享 Data I/O、96 MiB 查询缓存及独立行情暂存，
各运行一次 2025-05-19 至 2025-05-23 UTC 的 T/TL 策略矩阵。Polars 与
Rayon 各限两线程，OS 页缓存未控制。每种模式运行 61 个配置，覆盖 4 个
实际合约，均处理 373,320 根 Bar、1,181 笔订单、1,157 笔成交。每个配置的
因子轨迹、订单和成交摘要均相符。增量及预计算的回放累计 1.687 和 1.986 秒。
回放、行情暂存及 Data I/O 的 RSS 高水位分别为 244,137,984、976,322,560、
75,268,096 位元组。临时文件峰值 17,794,568 位元组，结束后清理。
这些策略使用诊断账户和因子，正式历史任务仍待逐笔对账。

### 历史回放的正式交易边界

持续期诊断原本用行情回溯起点作为交易起点。现在仍从 2024-01-01 UTC
读入预热数据，策略只在冻结的 2025-02-03 09:00 至 2026-05-27 15:00
（Asia/Shanghai）内产生订单。连续行情的发布时钟可晚于同一时间的实际
合约 Bar，Rust 策略消费者按可用时间检查上界。订单初始化时刻和真实成交
时刻由诊断分别从原生账本核对。

本机采用 SQLite 中的 20 日持续期因子链，重新冻结用于诊断，沿用真实 T/TL
分钟行情及 22 个实物合约的交易所费用。每种模式各回放一次，输入各有
1,154,040 根 Bar。窗口内的 81,075 行因子轨迹逐字节一致，两种模式均有
32 笔订单及成交，手续费 381 CNY。增量及预计算分别耗时 4.659 及 8.913 秒，
同一回放进程 RSS 高水位 399,425,536 字节。独立行情暂存和 Data I/O 分别
达到 1,114,587,136 和 171,655,168 字节。临时文件峰值 125,775,313 字节，
已清理。Polars 和 Rayon 各限两线程，OS 页缓存未控制。此轮使用本机源代码和
诊断账户，尚未对账历史资金池预算及原始公网任务。

### 独立 macOS wheel 验收

使用锁定的组合源码在 macOS arm64 上构建 CPython 3.14 wheel。Maturin 原始
产物缺少 Python 包文件，沿用发布的纯 Python 打包步骤补齐，逐字节核对包内
原生扩展哈希。补包时复用 Cargo 缓存，Cargo 阶段耗时 0.32 秒且未重新编译。
完成的 wheel 为 38,152,177 字节，安装到隔离目录后再次核对实际加载的扩展。

从隔离安装运行 2025-05-19 至 2025-05-23 UTC 的真實 T/TL 策略矩陣，
每种模式各执行 61 组。两种模式各产生 1,181 笔订单及 1,157 笔成交，因子、
订单与成交摘要均相符。回放峰值 RSS 为 245,022,720 字节，临时行情和结果
峰值 17,794,568 字节，结束后清理。此验收覆盖 macOS 开发 profile 的实际
可安装包，Linux 发布包及公网历史任务逐笔对账仍待验证。

### 有符号的阈值退出规则

历史 T/TL 冻结配置的固定阈值为入场 `+0.5`、退出 `-0.5`。
阈值策略模板第 4 版接受有限的负退出值，沿用多头阈值及空头的镜像阈值。
两侧独立保留成员资格，重叠时用原有半边名义权重相减。在单产品回放，
信号恰好达到相反方向入场线时两个权重抵消。Nautilus 继续负责订单、
撮合和账本。冻结的第 3 版仍按其原有参数范围解析。

以 `bench_historical_duration_native --entry-threshold 0.5 --exit-threshold=-0.5
--side-mode long_short`，配合同一正式交易窗口和公告费率，复测本机重冻结的
`TsDurDev` 20 日持续期因子链。每种模式各读 1,154,040 根真实 Bar，
81,075 行比较窗口内的因子轨迹相同，33 笔订单和 33 笔成交的语义摘要
一致，手续费均为 249 CNY。本机 macOS arm64 的增量、预计算分别耗时
4.627、9.022 秒。回放、独立暂存及 Data I/O 的峰值 RSS 分别为
384,352,256、1,086,439,424、171,999,232 字节。临时文件峰值
125,776,488 字节，运行结束已清理。OS 页缓存未控制，每种模式运行一次。
另外两种 Rust 模式均通过 64 根真实 T/TL Bar 的独立阈值与订单方向对照。

这次全窗复验使用诊断账户，原始 Job 的共享资金池预算、原始因子依赖
及逐笔账本仍须对账。

### 等保证金分配使用原生账户要求

Rust 策略在信号可用时读取当前物理合约的已知收盘价，以一手计算初始
保证金和名义本金，再用其比值分配相对目标。Nautilus 账户负责应用
标准或杠杆保证金模型及逐合约杠杆。无保证金融资的账户按完整名义本金
计量。按历史时钟更新的合约保证金率从生效时刻开始影响分配。
这是策略侧目标的估算，成交与账本仍由 Nautilus 管理。

用 T、TF、TL、TS 的实际分钟 Bar 核对两种模型下的首批委托手数。
标准模型忽略杠杆，杠杆模型下将其中一个合约的杠杆从 1 调为 2，
其目标名义预算相对另一个合约为 2 比 1。另一组测试保持真实产品分组，
将 T 的初始保证金率从 2% 提至 8%，两种因子模式都在规则生效时
减持 T 并加持 TF。

使用 LocalCNFutures 2025-05-19 至 2025-05-23 UTC 分钟行情重跑
61 组策略，独立暂存和 Data I/O，查询预算 96 MiB。每种因子模式各读
373,320 根 Bar，产生 1,181 笔订单及 1,157 笔成交，因子、订单和成交摘要一致。
Apple arm64 的回放 RSS 峰值为 240,582,656 字节，独立暂存及 Data I/O
分别为 988,086,272、74,629,120 字节。临时文件峰值 17,794,566 字节，
退出后清理。Polars 与 Rayon 各限两线程，OS 页缓存未控制。

### 同一信号批次先准备全部策略目标

共享 Rust 因子 Actor 先同步发布因子更新。每个策略只更新目标与策略状态，
准备成功后记录该批次的可用时间。发布结束且准备阶段没有错误时，Actor
才通知策略对账和提交订单。没有新目标的行情切片只执行一次发布。两个阶段
共用现有策略状态，不复制因子帧或保存行情历史。

用真实 T/TL Bar 模拟同一资金账户中一个策略已有可交易信号、另一个策略
在目标准备时缺少所需的波动率历史。Rust 增量和预计算都在 Nautilus 接收
任何订单前报告该错误。准备阶段完成后，订单仍走原有 Nautilus 生命周期。
资金池的联合目标缩放在准备和提交之间执行。执行阶段硬性购买力上限仍待接入。

使用上一节相同的四日输入和预算重跑 61 组策略。逐项与两阶段改动前的
122 组因子、订单、成交摘要比对，全部一致。增量及预计算的累计回放
用时分别为 1.558、1.843 秒，回放进程的 RSS 峰值为 238,698,496 字节。
独立暂存和 Data I/O 峰值为 984,219,648 和 74,645,504 字节。
临时文件峰值 17,794,568 字节，退出后清理。每组各执行一次，
Apple arm64，Polars 与 Rayon 各限两线程，OS 页缓存未控制。

### 共享账户的目标保证金配置

策略模板第 5 版登记 `margin_target_ratio`，值为 `0` 时停用，正值必须小于
`1`。配置随策略参数冻结，每个交易场所和结算币种独立汇总，参与同一资金池的
策略须使用同一目标。第 4 版保留原有配置范围。

Alpha Rust 在因子可用时，将全部参与策略的绝对名义权重乘以 Nautilus 估出的
初始保证金比率。用目标占比除以合计比率，再把同一倍数应用于池内各策略，
保留原有相对权重和多空方向。任一参与策略提交新目标时，其他策略最近的目标
也参与汇总。共享倍数不变时，持有策略保留已建立的目标。订单数量继续使用
既有取整策略，后续费用、成交和保证金记账由 Nautilus 处理。

真实 T 与 TL 分属两个策略、共用一个 CFFEX 帐户的测试，使用标准保证金模型，
合约初始保证金率均为 2%。共享目标为 2% 时，首批订单按各自占用一半名义
预算计算，合计受同一池约束。增量和事先计算均核对实际委托手数，持有策略
不重复下单，两条策略配置不同目标时原生运行时拒绝启动。

带 `--margin-target-ratio 0.02` 重跑上一节 20 日持续期诊断使用的正式窗口。
两个因子模式各消费 1,154,040 根真实 Bar、产生 96 笔订单及成交，
因子、订单及成交摘要相符，手续费均为 2,841 CNY。分别耗时 4.663 和
8.920 秒。回放、独立暂存及 Data I/O 的峰值 RSS 分别为 400,834,560、
1,100,464,128 和 171,212,800 字节，临时文件峰值 125,856,012 字节，
结束后清理。每种模式运行一次，Apple arm64，两个 Rust 线程池各限两线程，
OS 页缓存未控制。该诊断仍使用本机重冻结的因子和诊断账户。

### 2026-11-17：公开策略绑定直接规划行情 Catalog

策略范围投影同时供产品选择冻结、场所路由、Job 规划和 Catalog 请求使用。由 React
添加的公开策略直接使用 `factor_strategy_bindings`；同一绑定会产生连续信号与物理合约两类
请求，无需额外的旧 `groups` 行。若已有 group 行且两者的产品范围不一致，规划会在
读取行情前报错。

本机真实 T/TL Worker fixture 使用当前公开模板的修订引用和冻结因子。2024-02-19 至
2024-02-21 的隔离验收覆盖固定阈值和截面分位、预计算和增量、来源绑定和挂牌合约成交。
另有以冻结结算价和时钟校验结算独立分支的用例。此次未用原公网 Job 的冻结配置。

正式 Job 规划合并配置内的公开模板与 RunSpec 中额外冻结的原生策略。公开模板若也在
RunSpec 的策略计划中出现，两处必须是同一修订、同一范围和同一组因子参数。额外策略按自身
ID 绑定场所和产品，不再因存在公开模板而被丢弃。以两个公开分组策略加一个显式阈值策略
完成相同 T/TL 窗口的两种因子模式回放。

原生回测重试直接复制上一 Attempt 的冻结计划和行情暂存清单，较早缺少清单的快照仍可从
冻结 RunSpec 生成清单。新原生 Attempt 在输入留存时处于 planning，异步 planner 无法
领取并重算。计划写入失败时 Attempt 进入失败终态，不会发出回放任务。

新原生回测 Job 直接从 RunSpec 读取与回测有关的显式生成物，外层 JobSpec 不再重复保存。
多分析 Run 的整个选择经过注册表验证，每个 Worker 只生成对应分析的选择。历史回测 Job
仍可读取已保存的旧清单和生成物。

因子历史批计算接受 Alpha 原生的 `ColumnRef`，与既有 TradeResearch DSL 共用数据源丛解析。
批入口按结构去重输出根，只提交一次 Alpha Rust 计划。无法编译时直接报告阻塞节点，
移除逐因子重试。常数面板输出使用 Alpha 的产品网格广播，保留 NaN 与有符号零。

Alpha 原生 `ColumnRef` 引用原生复权 OHLC 时，Catalog 预检与执行编译共用同一默认算子
展开。模拟和实盘只绑定活动的原始输入。因子定义里用于回测的已复权候选列不会进入实时计划，
而直接依赖已复权列或通过别名在换月比例里嵌套复权仍会被拒绝。

Manager 由冻结的原生策略计划解析换月比例输入，覆盖公开模板与显式提交的 CLI 策略。
主行情的 Bundle 选择只限制行情候选。跨 Bundle 和跨节点的比例列按各自的完整安装身份
匹配当前已授权节点，授权撤销时该列不可绑定。

### 到期日收市与结算的 Worker 验收

以真实 Local T/TL 分钟行情和结算价，运行 2024-02-19 至 2024-03-08
的隔离 Job。预计算与实时增量各执行一次，均验证 T2403、TL2403 在
到期日 11:30（Asia/Shanghai）关闭，四个挂牌合约共处理 60 条结算，
三月合约均有成交且全部发生在收市时刻或之前。Job 摘要记录每个已验证的
到期收市事件所属合约和时间。独立行情暂存测试确认六月合约仍保留下午 Bar。

测试冻结了合约级收市和结算发布时钟，到期合约使用 15:20 发布这一
测试值。真实结算价来自源文件，历史实际发布时间与公网原 Job 逐笔
对账仍需独立证据。本机 Apple arm64 两次 Worker 测试合计 5.53 秒，
`time -l` 记录最大 RSS 为 998,408,192 字节。Polars、Rayon 各限两线程，
OS 缓存未控制。

### Local 合约文件归属与规格读取

Local 连续序列的执行合约、预热和期限曲线从 Local 已绑定成员解析，
不经行情页面的跨来源查找。测试登记同合约的另一个数据源，确认其分钟
文件不会进入 Local Catalog。

同一次合约暂存共用首次读取的当前 OpenCTP 规格快照。显式历史日期仍
独立执行 as-of 查询。用磁盘上的 865 行最新规格制作约 188 KiB 的隔离
SQLite，读取 8 个 T/TL 合约，两个缺失。Apple arm64 三轮逐合约读取
为 47–52 ms，复用快照为 6–10 ms，命中记录相同。该样本未控制 OS
页缓存，也未计入行情读取或撮合。
