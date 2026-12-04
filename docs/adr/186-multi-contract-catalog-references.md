# ADR-186: 显式多合约 catalog 引用

状态：核心实现已接入；typed `CatalogSet`、native route consumer、冻结 RunSpec 的因子预计算、复合比例输入的 Alpha Rust 换月求值，以及跨 Bundle/节点来源聚合均有实现和合成等价测试。真实本地 T/TL 换月回放与两种因子模式的长窗口矩阵另见 ADR-162。未完成的是远端多节点真实数据读回、原历史 Job 的逐单差分、代表性多节点换月性能和纸面/实盘执行验收；这些是仍待完成的真实环境验收，不表示桥接能力缺失。旧 Python 回测框架与旧因子数学路径已按 ADR-162 选择性退役；无当前消费者的旧实验功能不要求重建。关联 #443、#447、ADR-184。

## 问题

`LocalCNFutures` 会为请求中的每个合约单独 stage catalog，但当前返回契约是：

```text
dict[product_key] -> {catalog_dir, contract_uid}
```

`stage_catalogs` 使用 `setdefault` 时同一品种只保留第一个合约。即使将来改为
`list`，下游 `strategy_backtest` 仍把输入压成：

```text
inputs: product -> ReplayInput(catalog_dir, contract_uid)
```

因此现在既不能声称完整换月回放，也不能只改源侧返回类型来“修复”。

## 决策（建议）

把 catalog 引用提升为独立、不可变的身份，而不是继续把 catalog 路径塞进
`product -> dict`：

```text
CatalogMemberRef
  authority
  bundle_id
  member_id
  product_ref
  source_product_ref
  contract_uid
  catalog_dir
  bar_type
  source_revision / content identity (可为空，但必须显式)
```

一次 staging 返回：

```text
CatalogSet
  product_ref -> tuple[CatalogMemberRef, ...]
```

约束：

- 每个合约有独立 `contract_uid`、catalog、`bar_type` 和来源 revision；不得按
  `product_key` 静默覆盖。
- 同一品种多合约必须显式保留，调用方决定使用哪一个/哪些；源侧不替执行侧做
  主力切换。
- `product_ref` 仍是平台中立产品身份；contract 是来源成员身份，不能把合约名
  当品种名。
- 允许不同合约的重叠区间和同时交易；拒绝的是同一输入身份的冲突、重复事件或
  缺失生命周期。
- 不新增连续的“伪合约”或按同名合并的 fallback；连续主力是另一个由来源声明的
  产品/成员语义。

## 消费者迁移条件

跨多合约消费必须明确以下契约；旧 `product -> ReplayInput` 路径继续 fail-closed：

1. Nautilus 回放能否接受同一 product 的多个 `bar_type`；
2. FactorActor 的 `products` 维度如何与多合约行情对应；是否要求连续产品信号或
   独立按合约回放；
3. 换月/重叠区间由谁选择，是否需要在 RunSpec 固定主力规则；
4. report 的 product/instrument 维度如何保留合约 provenance。

typed 路径会显式保留多个 contract，由 RunSpec 固定路由与作用域；旧字典路径遇到
同一 product 的第二个 contract 仍直接失败，不返回只含第一个合约的结果。

## 验收草案

- 同品种两个真实合约、允许的重叠区间和一次换月；
- 两个 catalog 的 `contract_uid`、`bar_type`、事件时间、session summary 均保留；
- 消费者能明确选择合约，report 能列出每个合约；
- 缺失/重复/越界请求失败且不写部分 catalog；
- 不读取未请求合约的行情。

## 当前进展

`traderesearch_data.nautilus` 已加入不可变 `CatalogMemberRef` 与 `CatalogSet`：
保留 authority、bundle/member、product/source_product、contract_uid、catalog_dir、
bar_type、可选 source_revision；同 `(source_product_ref, contract_uid, bar_type)`
重复引用会失败。当前 staging 返回含信号、物理合约和执行路由的 `CatalogSet`；策略
准备层按连续系列构建因子轴、按目录去重物理 Bars，并验证路由引用与策略产品范围。
这项 Python 接线不代表 native route consumer 或正式回测已验收。

本 ADR 不改变当前 `product -> ReplayInput` 兼容路径；该路径在多合约能力落地前
继续 fail-closed。

## 信号与执行分离（2026-11-04）

连续信号不是一个可交易的伪合约。Catalog 计划分成三种独立引用：

- `SignalCatalogRef`：源成员、产品、连续序列 `series_ref`、signal-only instrument、bar 类型、价格基准和 catalog 路径。类型中没有 `contract_uid`；同一产品的主连/次主连、原始/复权序列分别冻结为不同 series ref。
- `CatalogMemberRef`：真实上市合约及其物理交易规格、bar 类型和来源成员。
- `ExecutionRouteRef`：直接引用一条 `SignalCatalogRef` 和一条 `CatalogMemberRef`，并记录映射有效时刻、实际可知时刻和来源证明；允许信号与执行来自不同 Bundle/node，不能只凭相同产品名或 `contract_uid` 绑定来源。

一次 Run 可从不同 Bundle、节点和成员装配这些引用；同名产品保留各自来源和序列身份，信号轴的 `product_ref` 必须区分来源及 series ref，不能被集合构造静默折叠。物理合同即使共享同一 `contract_uid`，路由仍绑定到指定 Bundle/member 的目录。不同信号序列可以引用同一条已暂存物理目录，不要求重复复制合约 Bar。
执行回放使用信号 catalog 更新因子，只在物理合约 instrument 上持仓和下单。
路由候选同时满足 `effective_at_ns <= signal.available_at_ns` 和
`observed_at_ns <= signal.available_at_ns` 才可使用。提前公告的新映射要等到有效时刻才生效；迟到的映射要等到实际可知后才能影响决策。切换可用后，旧合约目标归零，新合约
目标在下一个可执行的物理合约 open 生效。缺少路由、物理合约 catalog 或已知时刻
时失败关闭，不推断为连续 instrument 可交易。

CatalogSet 构造时按 `max(effective_at_ns, observed_at_ns)` 为每条序列建立前缀最优路由表；热路径使用二分查找，单次查询 O(log R)，索引内存 O(R)，其中 R 是该序列的换月映射数，不扫描行情 Bars 或全量产品集。
构造校验逐项填充去重集合，避免先生成完整身份列表再复制成 set；路由同刻歧义也逐项校验。索引建好后释放临时的 catalog membership sets 与分组列表，峰值内存主要来自输入身份和最终 O(R) 路由表。

### 路由索引微基准（2026-11-04）

可复现入口：[`tests/server/bench_nautilus_catalog_index.py`](../../tests/server/bench_nautilus_catalog_index.py)。环境：本机 macOS 26.5 arm64，GTHT Python 3.14.0；默认合成 500 个信号序列、10,000 条物理 catalog ref 和 10,000 条 route，21 个热样本，分别执行 500,000 次 `route_at` 查询。CatalogSet（含合成引用对象）构造中位数 243.01 ms、样本 p95 250.75 ms；构造期间 `tracemalloc` 中位当前/最大峰值 12.62/14.26 MiB，重复构造期间进程高水位 RSS 增加 64.47 MiB；500,000 次查询中位数 86.21 ms、样本 p95 87.30 ms，约 580 万次查询/秒，样本最大值 87.42 ms。该基准不读盘、Parquet、Nautilus 或浏览器，也不包含 Bar 批次、因子计算和撮合，不能代表真实回放或端到端延迟；多产品因子回放仍需真实输入单独验收。

### 策略产品范围索引微基准（2026-11-04）

策略计划准备阶段按冻结产品 tuple 查每个策略的范围索引。`tuple.index()` 对每个选中产品重扫产品 tuple，成本为 `O(sum(M_s * P))`；全产品策略时退化为 `O(S * P²)`。当前全产品范围直接生成顺序索引，只有出现显式子集时才按需建一次 `product -> index` 哈希表，整体成本为 `O(P + sum(M_s))`；保留给 Rust 因子计划的索引数组仍占 `O(sum(M_s))` 空间。

合成微基准在本机 macOS 26.5 arm64、GTHT Python 3.14.0、热内存状态下运行 9 次；产品 key 为整数，比较 `tuple.index()` 与一次建表后全量范围 `list(range(P))` / 子集字典查询，不含因子编译、Catalog I/O 或 Nautilus 回放：

| 产品 P | 策略 S | 每策略范围 M | tuple.index 中位数 / 最大值 | 修正后中位数 / 最大值 |
|---:|---:|---:|---:|---:|
| 500 | 4 | 500 | 2.153 / 2.181 ms | 0.011 / 0.013 ms |
| 1,000 | 8 | 1,000 | 16.992 / 17.048 ms | 0.055 / 0.056 ms |
| 2,000 | 8 | 2,000 | 67.272 / 67.525 ms | 0.132 / 0.177 ms |
| 2,000 | 8 | 100 | 0.184 / 0.185 ms | 0.054 / 0.082 ms |

这只是范围索引构造的合成测量；真实信号 Bar 读取、表达式计算、Rust Strategy、撮合和报告导出仍需用有界真实数据分别计时与测峰值 RSS。

### Bundle 产品路径查找微基准（2026-11-04）

本地源加载器先解析 `/_products/<name>`，再按一次已缓存的父产品窗口展开物理合同；多个 `/_series/<variant>` 仍保留各自信号身份，但共用同一父路径的物理合同展开结果。路径解析改为每次请求建立一次 `name/alias -> products` 索引，复杂度从 `O(U * P)` 降为 `O(U + P)`；存在多个同名/别名候选时仍报歧义错误。`U` 是 Bundle 产品目录大小，`P` 是选中产品路径数。

合成查找微基准在同一台 macOS 26.5 arm64 / GTHT Python 3.14.0 热内存环境运行 7 次，使用 `SimpleNamespace(name, alias)`，`U=P` 且选择全部产品；只计名称匹配，不调用 `get_contract_list`、读取 Parquet 或装载 Nautilus：

| 目录 U | 选中 P | 逐路径扫描中位数 / 最大值 | 一次建索引中位数 / 最大值 |
|---:|---:|---:|---:|
| 500 | 500 | 16.59 / 16.76 ms | 0.09 / 0.10 ms |
| 1,000 | 1,000 | 63.74 / 64.90 ms | 0.17 / 0.18 ms |
| 2,000 | 2,000 | 253.41 / 256.75 ms | 0.35 / 0.37 ms |

该微基准只覆盖内存名称解析；真实数据窗口下的合同元数据查找、Bar 扫描、写盘和回放成本仍单独验收。

信号价格基准由来源声明。需要连续价格的来源使用追加稳定的因果递推：换月比率
为旧合约前一已完成收盘价除以新合约前一已完成收盘价；新合约及其后续价格
乘以截至当前的累计比率，已完成历史价格不因未来换月重写。前复权端点会随未来
数据改变，只作展示/事后分析，不进入因果 FactorExpr。

### LocalCNFutures MIN1 信号扫描实现与基线（2026-11-04）

`LocalCNFutures` 暴露主连/次主连的原始、前复权和因果后复权序列为独立系列。
MIN1 loader 按 `trade_timestamp` 毫秒值做 Arrow 谓词过滤，只投影回测需要的列，
每批 2,048 行；不建立全量 DataFrame 或 Bar 列表。因果因子只读被选产品的
`PRODUCT, CONTRACT_UID, STARTDATE, ENDDATE, BACKWARD_FACTOR` 五列，并用产品、
合约 UID 和日期区间定位因子。不能只按 UID 查表：本机 `T_S.CFE` 的 `T2006`
在 roller_info 中存在两个不同的有效区间和因子。输出价格固定为 9 位小数、使用
`ROUND_HALF_EVEN`，与 signal instrument 的精度一致，并在 Parquet 写后逐 Bar 校验
读回值。映射有效/首次观测时间分开保留；LocalCNFutures 没有历史公告时刻，首次
Bar 观测不代表公告时间。

可复现扫描入口：[`tests/server/bench_nautilus_signal_scan.py`](../../tests/server/bench_nautilus_signal_scan.py)。本机 macOS 26.5 arm64、GTHT Python 3.14.0、热文件缓存、每系列 3 次；每个文件 147,390 行，按生产扫描器完整解析并丢弃每个 Bar，不开 `tracemalloc`。本轮中位数/样本最大值：T 主连 2,067.65/2,087.20 ms，T 次主连 2,063.61/2,087.26 ms，TL 主连 2,066.03/2,069.70 ms，TL 次主连 2,060.15/2,079.30 ms。进程峰值 RSS 为 177,094,656 bytes，含 Python、Arrow、源模块导入；不是纯批次增量，也不是 Nautilus engine 的 RSS。真实 T/TL 信号目录逐 Bar 读回测试通过；四种系列各写入 3 Bar 的临时目录，产物随测试清理。该扫描不含物理合约全窗 staging、策略路由、撮合或报告回测。

额外的真实双目录验收在热缓存下 staging 2024 全年 T/TL 主连与次主连四个因果系列：4 个独立 signal product、每系列 61,710 Bars，共 246,840；去重后 12 个物理目录共 364,140 Bars、28 条路由。总计 610,980 Bars，低于 1,000,000 的单次总预算；staging、逐批写入及读回耗时 14.524 秒，进程峰值 RSS 1,023,442,944 bytes，临时写入 6,004,134 bytes，TemporaryDirectory 退出后删除。四个信号序列只共享物理目录，不共享因子产品身份。该单次测量不含 Nautilus engine、策略计算、撮合和报告；不是回测 p95。

四系列 staging 首次发现，产品目录的日期查询漏掉 `CFFEX|F|T|2506` 与 `CFFEX|F|TL|2506`，而信号文件在 2024-12-02 已使用这两个合约；生命周期源 `futures_contract_info_cffex` 显示上市日为 2024-09-18。现在显式选择产品路径时，候选集会加入该信号实际使用的合约，再由 physical product 查找、生命周期与 Bar 覆盖检查确认；显式执行合约路径仍只允许该确切 UID。没有产品/合约范围授权的缺失 UID 继续 fail-closed。

当前 `LocalCNFutures` 的 `wind_mapping`/`roller_info` 只有有效区间，没有独立的
发布时刻；现有 Job 也记录过缺少权威生命周期字段后使用 coverage inference 的
警告。因此新类型本身不把 `first_bar_observation` 升格为“历史公告已验证”。只有
保留来源与时间依据的路由才可用于正式收益验收；来源时间未验证时，限制在有界
诊断回放并明确标注，不能称为真实点时换月复现。

## 复权是因子算子（2026-11-05）

复权算子的语义参数不属于 RunSpec 的全局运行选项。方向、价格口径、比例分子和分母是复权因子算子的参数，并随所选因子定义/冻结引用保存。RunSpec 冻结回测的因子计算时机（预计算或事件增量），并提供默认关闭的 `allow_bundle_adjusted_data` 选项：只有显式开启且精确匹配时，预计算因子才允许复用 Bundle 复权列；否则由因子算子自行计算。该选项只选择输入复用路径，不定义复权语义。

原生 `DataColumn.OPEN_ADJUSTED`、`HIGH_ADJUSTED`、`LOW_ADJUSTED` 和 `CLOSE_ADJUSTED`（`OA/HA/LA/CA`）仍是合法的数据列身份与兼容写法；解析后分别展开为对应原始价格列上的默认复权算子，不要求数据源必须提供同名物理列。四种价格共享复权方向、比例分子和分母参数，避免同一根 OHLC bar 使用不一致的换月规则。方向默认前复权；比例分子和分母是两个独立的 `FactorParam` 输入，可引用原生或 Bundle 声明的 `DataColumnRef`，也可引用受支持的复合表达式。默认比例口径沿用 `GenerateMain`：换月旧合约前一交易日收盘价除以新合约前一交易日收盘价；其他口径（例如 VWAP）必须由因子参数明确选择，并与来源列的声明语义精确匹配。

回测的因子计算时机与预计算列复用权限必须有明确语义：

| 运行场景 | 因子计算 | Bundle 复权列 |
|---|---|---|
| 回测 | 选择事先计算因子，或随回测事件增量计算 | 仅预计算模式可通过 `allow_bundle_adjusted_data` 显式开启；默认关闭并由 Rust 算子计算 |
| 模拟交易、实盘交易 | 固定事件增量计算 | 不复用 Bundle 历史复权列，固定由 Nautilus Rust 路径实时复权 |

Bundle member 按列声明其是否为复权数据，以及 method、direction、price basis、anchor、比例分子/分母和 provenance。解析时必须绑定准确的 authority、Bundle 版本/指纹、installation、node、member、product/series 和 column key；同名 `CA` 不能替代另一来源的列。只有选项显式开启且以上语义与因子算子完全匹配才可直接导入，缺失或不匹配就报错。关闭该选项时忽略 Bundle 的预计算复权值，改用 Rust 因子算子和原始列/换月输入。预计算因子与事件增量因子的计算都由 Rust 因子运行时执行；事先计算指在回测撮合前批量计算并缓存本次冻结运行的因子值，不代表可以转到 Python，也不代表可以跳过 Bundle/因子参数的来源与时点校验。

模拟/实盘的固定组合为事件增量因子 + Rust 实时复权。缺原始字段、换月映射或当时可知的比例输入时必须失败关闭。因子算术和复权不得在 Python 中逐 Bar 计算或在 Python/Rust 之间来回搬运中间时序；可用 Nautilus Rust DataEngine 连续期货调整的模式复用上游能力，但 FactorParam 选择的额外数据列/价格口径必须在 Rust 侧解析并供给 transition prices。

当前状态：`factor_mode` 与默认关闭的 `allow_bundle_adjusted_data` 已进入回测表单和冻结合同。正式 RunSpec 的 `precomputed` 模式现在在交易回放前用 Nautilus Rust Actor 运行因子专用阶段，并在 Rust 中按事件/可用时钟保存结果；随后交易回放通过同一 Actor 按精确时钟读取这些值。`incremental` 模式仍由交易回放中的 Rust Actor 逐事件计算。Alpha vendor 持有 `alpha.factor.ContinuousAdjustmentExpr`、复权算子语义和 Rust 计划；TradeResearch 的 `DataColumnParam` 只解析并保存参数引用及 Bundle 列身份，不定义复权算子或数值计算。bridge 按完整来源身份路由输入，Manager 会把每个精确的 Bundle 列引用交给其绑定节点，bridge 再聚合不同 Bundle/节点的比例输入，并在换月事件调用 Alpha Rust 计划。合成覆盖已通过：`tests/server/test_nautilus_bridge_adjustment_inputs.py::test_roll_ratio_aggregates_two_bundle_nodes_and_evaluates_composite_in_alpha_rust` 与 `tests/server/test_execution_adjustment_inputs.py::test_manager_forwards_each_exact_ratio_ref_to_its_bound_node`；复权表达式与列绑定覆盖也已通过（38 项聚焦测试）。仍缺真实网络中的多节点 T/TL 来源读回、代表性完整换月窗口性能，以及纸面/实盘执行验收。该缺口是生产验收，不表示 `ColumnAdjustmentExpr` 仍在 TradeResearch 或复权算子仍由宿主实现。旧因子路径及其等价迁移完成前继续保留。

### Bridge 预计算阶段接线与等价验收（2026-11-05）

`run_strategy_family_run_spec` 从冻结 `nautilus_contract.settings.factor_mode` 选择执行方式；不再由调用方在正式 Job 路径另行选择。预计算 pass 复用 Alpha Rust FactorPlanKernel/Nautilus Actor，不调用 Python 逐 Bar 因子回调；交易 pass 对同一冻结 catalog 集重放，并校验每个因子帧的事件时钟与可用时钟，必须恰好消费全部预计算行。结果回执记录两个 pass 的次数、预计算行数和实际缓冲字节数。数据源读取和 Nautilus 输入因此会经过两遍，不能把该模式描述成单遍或 `BatchPlan.execute_panel` 矩阵执行。

合成本地 catalog 验收覆盖：因子 JSONL 轨迹逐字节一致；订单数及归一化成交字段一致；双产品因子组和连续合约换月路由分别覆盖 `incremental`/`precomputed`。另运行 `tests/server/bench_nautilus_routed_real_series.py` 做单次真实行情小窗诊断：本机 macOS 26.5、M4 10 核、GTHT Python 3.14，热页缓存未控制；LocalCNFutures T/TL MIN1 各选取 8 根因果复权信号 Bar，共 16 根信号输入、2 个物理合约和 2 条路由，撮合回放共消费 32 根 Bars。两种模式的因子轨迹、成交合约/方向/数量/价格/事件时刻一致，各生成 2 个订单。incremental 单次回放 0.194 秒，precomputed 两阶段单次回放 0.054 秒，保存 8 行、256 bytes；staging 0.531 秒，进程峰值 RSS 1,033,404,416 bytes，临时 catalog 和报告已清理。

该窗口仅说明真实本地源上的接线和结果一致，不是性能基准：每种模式只有一个样本、OS 页缓存未控制、窗口很小且用诊断策略/账户；进程开始时 Nautilus 记录可用内存约 4.46 GiB、swap 已用 6.85/8 GiB。完整 T/TL 年度数据的吞吐、峰值内存、双遍 Parquet I/O 成本，以及 Bundle 列导入和复权算子的数值一致性仍待验收。

当前 Python staging 和策略准备层已经接通双目录 `CatalogSet`；此前 118 项聚焦验收
通过，包含真实 T/TL 信号目录写入与逐 Bar 读回。native `FamilyStrategy` 使用单调路由
游标和物理合约持仓。2026-11-05 在收窄 FactorTester 组合的 Cargo 依赖后，扩展首次
在本机 3 GiB Cargo target / 3 GiB 进程树 RSS 限额内构建并安装：1 个 Cargo job，构建
耗时 2 分 15 秒，target 高水位 2,968 MiB，进程树 RSS 高水位 1,280 MiB。扩展表面与
构建器聚焦验收 10 项通过；桥接、报告、共享输入、规则转换与历史费用/保证金测试
28 项通过。Cargo `#[cfg(test)]` route 状态单测仍未执行。

route-enabled 实数据诊断入口：
[`tests/server/bench_nautilus_routed_real_series.py`](../../tests/server/bench_nautilus_routed_real_series.py)。
本机 macOS 26.5 arm64、GTHT Python 3.14.0，读取 2024-01-02 01:31–01:38 UTC 的 T/TL
分钟行情。4 个独立产品路径（T/TL 主连 raw 与因果后复权）各暂存 8 根 Bar；每个
产品源 Parquet 分别为 8,136,604 / 8,194,120 bytes。每个源文件一次 Arrow 扫描同时
投影 2 个序列；只有 2 个因果后复权产品进入策略回放，raw 序列被正式入口按因果性
拒绝作为信号。2 个物理合约目录和 2 条路由、共 32 根输入 Bar，1 个共享 FactorActor，
2 个订单。最新成功运行暂存 0.614 秒、回放 0.183 秒；进程峰值 RSS 1,026,244,608 bytes，包含
Python、Arrow、Nautilus 导入与报告导出。临时目录在退出时删除，OS 页缓存未控制。
路由可用时间为 `first_bar_observation`，短窗口内每条序列只有一条映射；这个结果
只证明真实输入可经过 route-enabled native 执行，不覆盖换月转换或正式收益。

路由 cursor 在因子发布时只向前推进，跨完整回放每条路由最多访问一次，复杂度
`O(R + F*P)`，其中 R 是总路由数、F 是因子发布数、P 是信号产品数；每次发布按产品
检查一次当前路由，不再每 Bar 对全部历史映射二分或扫描。portable staging 从冻结
execution binding 校验每个产品路径选中的 `source_ref`、Manager、node、Bundle installation、
member 与 adapter；同一产品有多个 Bundle offer 时只按冻结的一个 source ref 加载。同一 Run
的来源必须属于同一用户和执行节点。来源按 installation/member 分组，逐组顺序暂存并分摊
同一个 Bar 预算，CatalogSet 保留各自 installation authority。多来源合并需要 typed CatalogSet；
legacy physical-only 结果没有足够的来源身份，不能合并进多来源 Run。
不同来源若暂存同一物理合约会在进入 Nautilus 前失败，避免同一个 instrument 注入多份行情；
跨节点输入仍 fail-closed。合成测试覆盖多 Bundle、多 adapter、顺序预算分摊、来源身份与
重复合约拒绝。当前本机 T/TL 实数据路由验收仍只有一个 Local Bundle，且没有经过远端
Manager/node Data I/O，不能视为真实多节点端到端验收。其 `first_bar_observation` 也不是
历史公告时刻。真实远端来源读取、真实换月路由、官方点时规则与原 Job 收益对照仍待补齐，
当前不能替代原 Job 做正式真实交易结果验收。

## 连续序列的独立产品身份（2026-11-05）

每种连续序列使用独立、可持久化的产品路径：

```text
Product/Futures/ContinuousSeries/_products/<父产品名>::<variant>
```

主连/次主连、原始/前复权/因果后复权由 `variant` 区分；选择器标签明确写出
“主连/次主连 · 原始/前复权/因果后复权”，不再把前复权称作“平滑复权”。父产品路径仍是独立身份；
选择父产品不会隐式选择其任一序列。旧的 `.../_products/<父产品>/_series/<variant>`
仅作为读取兼容格式，新选择和新回测引用写入规范序列路径。信号引用同时保存父
`source_product_ref`，用于展开物理合约；策略因子轴仍按完整序列路径区分。

来源成员不是产品身份的一部分。同一逻辑序列可由多个 Bundle/member 提供，目录投影
按规范产品路径合并序列行并并集保留来源成员 ID；执行引用仍须保留各自 authority、
Bundle、member 和节点/安装绑定，不能把跨节点的同名成员压成一个来源。当前
LocalCNFutures 仅登记本机 `LocalCNFuturesMIN1`。成员目录声明
`Product/Futures/ContinuousSeries`，产品树过滤按缓存的 member→Bundle 索引判断，
不对每个序列调用 provider。真实多节点绑定验收仍未完成。

选择器的序列叶子附带每个已登记来源的 Bundle ID、版本、内容指纹、member ID 和父产品
引用；当前 Manager ID 保持在该页的目录上下文中。相同产品路径的来源合并按完整 Bundle
版本/member 身份去重，勾选仍只持久化产品路径，执行绑定在 RunSpec 单独冻结。

产品树只投影有 MIN1 文件名登记的本地序列。目录名用按目录 `mtime/size` 版本缓存的
单次扫描建立索引，不逐序列调用 provider，也不读 Parquet metadata 或 Bars；文件名
只证明来源候选存在，实际列、行和路由仍由 staging 校验。目录页返回完整 variant、
父产品路径和 member ID，React 详情请求携带精确 variant。图表端点拒绝因果后复权序列，
直到实现对应因果调整公式；不会把它静默显示成前复权。

### 连续序列目录枚举微基准（2026-11-05）

本机 macOS 26.5 arm64、GTHT Python 3.14.0，真实 LocalCNFutures 产品目录 98 个产品、
每轮生成 588 个序列引用。首次目录索引扫描 1 次；冷枚举 1.271 ms，随后 21 次热样本
中位数 0.540 ms、样本 p95 0.550 ms、最大值 0.681 ms。单轮跟踪内存 current/peak
为 140,833/278,102 bytes，588 个引用的浅对象总量 28,224 bytes（每个 48 bytes）。
扫描不读 Parquet metadata 或 Bars，不包括 HTTP、SQLite 分页、浏览器渲染和回测执行；
不能据此声称产品页或回测端到端延迟达标。

### 同文件多序列扫描微基准（2026-11-05）

可复现入口：[`tests/server/bench_product_series_reuse.py`](../../tests/server/bench_product_series_reuse.py)。
本机 macOS 26.5 arm64、GTHT Python 3.14.0；读取真实
`main_mink/T.CFE.parquet`（8,136,604 bytes、147,390 行、最大 row group 50,000 行），
选择 2025-05-19 至 2025-05-22 的主连原始与因果后复权两个系列。每系列输出 1,020
Bars；扫描器不保留完整 Bars。先分开扫描与同一扫描扇出都逐 Bar 计算摘要，输出计数和
摘要一致。

2026-11-05 用 `--samples 3` 重跑，3 个测量样本（每模式先丢弃 1 次预热）中，分别扫描
的中位数/p95/最大值为 32.29/32.50/32.50 ms，共享扫描为 21.49/21.96/21.96 ms；每轮
Parquet 打开次数从 2 降为 1。含预热和单独内存样本，总打开次数分别为 10 与 5。单独
测得的 `tracemalloc` 峰值分别为 1,168,799 与 1,158,895 bytes；进程最高 RSS 为
158,564,352 bytes，包含 Python、Arrow 和导入模块，不是该扫描的增量 RSS。两个模式的
Bar 数和逐 Bar 摘要一致。OS 页缓存未控制。扫描计时不含信号目录写入、Manager、浏览器或
Nautilus 回放。

共享实现按一个源文件分组，一次读取 Arrow row group，同时把每行投影到最多六个变体，
每个目录独立分批写入、读回；源摘要也只计算一次。输出临时目录全部读回通过后才发布，
失败会移除本组临时/已发布目录。每组最多六个序列、每批最多 4,096 行，因此 Python
Bar 暂存上界是变体数乘批次大小，而不是完整时间序列。当前实测最慢的 Python Decimal
投影仍有 CPU 成本；性能数据只覆盖四天源窗口，完整回测和原始 Job 对照仍未验收。

### 产品树真实目录页微基准（2026-11-05）

基准入口：[`tests/server/bench_product_series_tree.py`](../../tests/server/bench_product_series_tree.py)。
真实目录仍为 98 个父产品与 588 个可选序列；在 source descriptors 已初始化后，冷 SQLite
页索引的无跟踪耗时 1.562 ms，分页 50 行，包含来源 Bundle/member 元数据的单独跟踪
Python current/peak 为 560,608/577,995 bytes。21 次热页样本中位数/p95 为
0.271/0.283 ms；搜索 `secondary` 返回 294 行，冷搜索 9.953 ms，热搜索中位数/p95
为 0.974/1.004 ms。描述符首次构建本身耗时 292.845 ms，应与页索引和热分页分开看。
全程读取 0 Bars。
这是进程内目录投影和临时 SQLite 索引，不含 HTTP、远端节点、浏览器或回测。

### 产品树 5 万叶子合成规模基准（2026-11-05）

可复现入口：[`tests/server/bench_product_tree_scale.py`](../../tests/server/bench_product_tree_scale.py)。
本机 macOS 26.5 arm64、GTHT Python 3.14.0，输入 50,000 个合成产品引用，50 行分页；
SQLite 临时索引上限 64 MiB，实际索引 18,636,800 bytes，页缓存 2 MiB，调用结束后关闭
并删除。冷分页 12.66 ms；第一次搜索完整物化索引并返回单个精确目标耗时 227.58 ms；
随后 5 次热搜索中位数/p95/最大值为 14.32/14.51/14.51 ms。进程峰值 RSS 为
45,400,064 bytes，包含 Python、50,000 个合成对象与索引模块；不是额外增量 RSS。
这项基准不含真实产品构造、来源合并、HTTP、React 树渲染或回测，不应据此推断端到端
延迟。当前目录实现对产品数有 200,000 对象和 128 MiB 派生索引上限；超限时返回错误，
不会静默截断。

### Nautilus 上游更新

本 ADR 的 CatalogSet、连续信号与物理合约路由契约不绑定某一个永久 Nautilus
发行版。每次上游同步后，都要按 [ADR-162](162-nautilus-execution-and-results.md)
重新核对 native replay、连续期货调整、来源/节点边界、路由时序与精度；上游新
API 只有通过相同的真实输入语义和性能验收后，才可替换 FactorTester 适配。

### LocalCNFutures T2403 → T2406 native route transition（2026-11-05）

可复现入口：
[`tests/server/bench_nautilus_real_roll_route.py`](../../tests/server/bench_nautilus_real_roll_route.py)。
本机 macOS 26.5 arm64、GTHT Python 3.14.0，真实 T 主连因果后复权价格，窗口
2024-02-20 07:10 至 2024-02-21 01:38 UTC。14 根 signal Bar 对应 2 个物理合约目录、
42 根总输入 Bar；本机 native route-enabled replay 生成 3 个订单和 3 笔成交：
T2403 于 07:11 UTC 买入，换月映射首根新合约 Bar 于 01:31:00.000000001 UTC
被观察到，T2403 于 01:32 UTC 平仓，T2406 于 01:33 UTC 买入。报告中的成交 ID 只含
T2403/T2406 物理合约，没有连续信号 instrument。最新成功复跑暂存 0.715 秒、含报告导出的回放
0.178 秒；进程峰值 RSS 1,037,303,808 bytes（含 Python、Arrow、Nautilus 和报告导出）。
该进程启动时 Nautilus 报告主机可用内存约 4.24 GiB、swap 已用 8.18/9 GiB；OS 页缓存未控制，
因此本次耗时只作诊断记录，不代表低压力基准。临时目录已删除。

这个小窗验证了本机真实换月数据能驱动旧合约平仓和后续新合约开仓；`observed_at`
仍来自 `first_bar_observation`，而不是权威发布公告。账户与费用为诊断值，结果不与
原 Job 收益比较，也不验证多节点来源权威、全样本资金曲线或正式点时无前视。

## 回测与流式交易的计算边界（2026-11-05）

复权因子的默认参数遵循 `GenerateMain`：前复权、最新合约锚定、上一交易日收盘价，
与 Bundle 声明的预计算列一致；需要因果后复权时，在因子定义中选择对应算子参数。
历史回测可按冻结的 RunSpec 因子引用使用预计算因子值，也可直接导入 Bundle 已存储的复权列。
`DataColumnRef` 必须保留 Bundle/member、安装、节点、产品/序列和复权语义。嵌套复权表达式
只有在来源列标记为已复权、且方法、方向、价格口径、锚点及适用的比例分子/分母与请求
完全相同时，回测才可将它消除为直接列输入；因子 DAG 仍由 Rust 执行。语义不同或缺失时，
必须进入 Rust 调整算子；若该算子或原始来源输入尚未接通，就失败关闭，不能调用 Python
来源适配器计算，也不能把另一种预计算列当作匹配。前复权具有未来依赖性，只能用于历史
回测，纸面模拟和实盘不能复用。

纸面模拟与实盘必须从原始来源数据开始，在事件流中由 Rust 实时计算复权和因子；不得读取
预计算因子值或预先复权列。批量 `FactorExpr.evaluate` 仅用于历史回测。实时来源列若不能
证明是原始数据，必须拒绝；不允许静默回退到预计算结果。

截至 2026-11-10，回测精确匹配的 Bundle 预计算列复用、Alpha-owned 复权算子、直接 typed `DataColumnRef` 的来源身份与换月 selector，以及因子双模式 bridge 回放均已接入；Nautilus Engine 等价测试覆盖参数化方向、分子/分母、不同 Bundle 列 key、因子轨迹和订单/成交一致性。LocalCNFutures 的复合 FactorExpr 比例输入已由 Alpha Rust 计划在换月事件上求值，合成目录测试确认 3 根信号 Bar 中只有 1 次换月，且只触发 1 次计划求值；另有真实 Nautilus 回放验证 Alpha 图/兼容图及预计算/增量模式结果一致。新增的本地真实 MIN1 换月基准在 T（2024-02-20 至 2024-02-21）与 TL（2024-02-19 至 2024-02-20）各回放 14 根连续信号 Bar 和 42 根交易 Bar，分别生成 3/6 个订单、3/5 笔成交，并验证先平旧合约再开新合约；最近单次运行分阶段耗时为 T 1.047s/0.198s、TL 0.345s/0.034s，整个进程峰值 RSS 为 1,033,076,736 bytes，临时目录均已清理。此为单次观测，OS 页缓存未控制，不代表 p95。该基准使用诊断策略与账户规则，且本机 Bundle 不提供历史映射发布时间，不能替代原研报 Job 的逐单等价验收。远端多节点真实读回、原 T/TL Job 全量行为对照，以及纸面/实盘执行仍未验收。旧 Python 回测框架及旧因子数学路径已选择性退役；未验收的远端环境和原 Job 差分不能据此宣称已完成生产验收，也不构成恢复已退役执行器/算子代码的理由。不得把因子中间时序在 Python/Rust 间往返；来源输入按有界批次送入 Rust，计划计算和事件流执行留在 Rust。

### 2026-11-14：来源绑定与合约区间的失败关闭校验

bridge 在开始跨 Bundle/节点输入读取前拒绝同一精确 `DataColumnRef` 的重复冻结绑定，避免把有歧义的来源记录压入字典后静默取最后一项。历史面板还要求每个请求合约恰好有一条 contract interval；重复区间与缺失/多余合约同样失败关闭。聚焦测试覆盖两种无效输入；它们不替代远端多节点数据和原 Job 差分验收。
