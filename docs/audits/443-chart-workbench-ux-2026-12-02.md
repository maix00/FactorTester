# TradeResearch 图表工作台：交互与视觉审计

审计日期：2026-12-02。代码基线 `64cf7379e466b592d1c478970b01eea1214a40da`，开始时工作区干净。
使用 Product Design audit 技能；公开参考站只读查看，不登录、不上传数据、不触发交易。
本轮只提交证据和方案，未改前端实现、生产配置或图表数据合同。

**结论：优先整合已有组件、补齐导航联动和主题，不重写前端或另换绘图库。**
现有价格图已能显示成交箭头、因子窗格、成交量/持仓量，结果页也有账本与权益图。
主要缺口是交易台尚无集成行情工作区，回测图的分页与事件定位割裂，跨图缺乏公共视窗/时间策略。
价格画布的硬编码白底在隔离暗色组件实验中已经复现。

## 证据范围与限制

- [参考站](https://tradevant.tech/chart)在本轮公开访问成功。实际操作：搜索 ETH、看到交易所区分、选择 Binance ETHUSDT、切换 5m、添加 MA、拖动图表。
  指标面板声称有 42 项，本轮只验证了 MA 添加；未验证其他指标计算、Replay、警报、交易、收益回测或多图联动。
- 本地使用当前实际 React 源组件 `MarketChart`、`TimeSeriesPlot`、`TradingPage`，没有复刻组件。
  隔离临时服务器仅绑定 loopback；capabilities 使用明确标注的 fixture，其余 API 拒绝访问，所有 POST 拒绝。
  行情为确定性合成 180 根、两个标记时点、一个因子序列；不是实际 Job、Tiger 或正式账户。
- 1280×720 桌面截图；“390px”只是同一桌面中的窄 CSS 容器，不是移动设备、触控或真实响应式 viewport 验收。
- 所有截图先保存并按原字节打开检查，再复制入证据目录；[SHA-256 清单与代码指纹](443-chart-ux-evidence-2026-12-02.json)。截图共 635701 字节。
- 运行了市场、冻结来源、账本、挂单价格、因子发布时钟及权益投影相关 Node 测试，13 项通过。
  没有测浏览器 p95、实际 Job 首屏性能或真实账户交互；不把单元测试或开发 fixture 的 3.6 MB 未压缩 bundle 当作生产指标。
- 临时浏览器组件页已关闭，临时 HTTP 进程已停止。没有新常驻服务。

## 操作与截图

1. **公开参考站初始图表**：紧凑顶部工具栏，价格图为主体，右侧观察列表，底部连接状态；图内有 OHLC/量与当前价格标签。
   这证明界面结构，不证明它的任何金融计算正确。

   ![参考站初始图表](assets/443-chart-ux-2026-12-02/01-reference-chart.png)

2. **搜索并区分来源**：输入 ETH，同一名称有不同交易所/市场类型，列表有明确来源列。选择 Binance ETHUSDT 后标题和价格图切换。
   TradeResearch 需要同样清楚地区分数据源丛、member、节点及安装身份，不能按产品名称去重隐藏来源。

   ![参考站标的搜索](assets/443-chart-ux-2026-12-02/02-reference-symbol-search.png)

3. **指标选择**：分类、搜索、已激活数量集中于一个面板。MA 添加后出现 Active 状态及设置/移除入口。
   不能据此宣称其所有 42 项可用；也不应把浏览器插件指标作为 TradeResearch 权威因子计算。

   ![参考站指标面板](assets/443-chart-ux-2026-12-02/03-reference-indicators.png)

4. **5m 与 MA 叠加**：周期选中状态、图内系列名/参数和价格保持同一工作区。

   ![参考站 MA 叠加](assets/443-chart-ux-2026-12-02/04-reference-ma-chart.png)

5. **拖动**：可见时间轴从先前约 09:15 向历史移动到约 08:05，截图出现带时间/价格标签的十字线。
   本轮没有验证滚轮缩放速度、多图联动或历史下载完整性。

   ![参考站拖动](assets/443-chart-ux-2026-12-02/05-reference-panned.png)

6. **现有价格组件，浅色 fixture**：四个窗格确实存在，成交箭头和因子曲线可见。
   上方按钮是审计 harness，不是 TradeResearch 的产品工具栏，不能拿它的样式评价正式导航。

   ![现有价格组件浅色](assets/443-chart-ux-2026-12-02/06-own-price-fixture-light.png)

7. **同一组件暗色**：页面与 Ant Design 主题已暗色，价格画布仍白色；`price-chart.tsx` 的背景/文字/网格颜色是常量。
   这是已复现的组件主题问题，不是对线上截图的猜测。

   ![现有价格组件暗色](assets/443-chart-ux-2026-12-02/07-own-price-fixture-dark.png)

8. **390px 容器**：图表能缩到容器内，多个窗格仍共用固定 460px 高度；坐标、末值标签和曲线层级较拥挤。
   应提供窗格开关/伸缩与清楚标题，不靠增大所有设置行高解决；真正手机触控还未测试。

   ![现有价格组件窄容器](assets/443-chart-ux-2026-12-02/08-own-price-390-container.png)

9. **现有时间序列组件暗色**：背景能读取主题，但默认网格较醒目；同一批合成时点与价格组件显式 Asia/Shanghai 标签不同。
   这说明组件没有共同的显示时区合同。当前回测价格调用明确传 UTC，不能据此断言实际回测时间戳已错。

   ![现有时间序列组件暗色](assets/443-chart-ux-2026-12-02/09-own-series-dark.png)

10. **现有 TradingPage 的无客户端桥 Web 状态**：纸面/实盘标签和 Manager 能力说明可见，没有行情工作区。
    “Unavailable”来自明确的隔离 capabilities fixture，不是生产状态或 Tiger 连接失败证据。
    结合调用代码，能确认当前页面没有图表接线；有账户时的功能仍须真实设备验收。

    ![交易页隔离 Web 状态](assets/443-chart-ux-2026-12-02/10-own-trading-web-fixture.png)

## 当前能力与具体差距

| 主题 | 已有代码/证据 | 距离目标的缺口 |
| --- | --- | --- |
| 基础架构 | ADR-161/#440 已选 Lightweight Charts；ADR-175 接入统一 React/Dockview 外壳。#441 的历史修复提交 `f630350e8` 强调全范围和成交现金说明。 | 复用现有图表库、React、Ant Design 和 Dockview；不把历史提交或 ADR 的目标当成当前页面已完成。 |
| 交易台 | `pages/trading.tsx` → `ClientBrokerAccounts`、Manager capabilities；账户列表有 quote/reconcile 等接口。 | 账户、执行目标、标的/来源、行情、订单/成交/持仓没有组合成一屏工作区。不能为了视觉连接真实 broker。 |
| 回测价格图 | `replay-market-view.tsx:15` 每页 640 根；`LedgerPager` 有缓存/取消；读取 retained bars 和 expectedHash。 | 不能自然拖动跨整个 Run；无直接按历史事件时间 seek 的接线。需要有界范围/索引，不是一次拉全量。 |
| 标的与来源 | 回测 selector 有 instrument，旁边显示 Bundle/member/Manager/node。 | 缺统一可搜索来源选择及紧凑来源摘要；长 ID 不应挤满主工具栏，但完整身份必须可核对。 |
| 图形操作 | `chart-interaction.ts` 已统一价格/因子/交易图的拖动、缩放、触控意图；价格图已有 hover/click 和范围定位 handle。 | TimeSeriesPlot 未复用该配置，也未暴露同等视窗/时区控制。实际移动触控/键盘还未验证。 |
| 因子/指标 | 原生结果 overlay 按 frozen slot、publication clock 和合约匹配；当前回测 overlay 用一个 signalChoice。 | 缺统一的指标/因子选择器、活动层列表、参数与量纲提示和多窗格管理。不能在浏览器另算 Alpha 指标。 |
| 成交/挂单/订单 | PriceMarker 是 timestamp/buy/sell 聚合；挂单价格原语已有区间筛选；账本可按 order 切换事件/成交。 | 聚合 marker 没有完整事件身份供交互选择；账本选择未双向控制图表时点。点蜡烛详情不等于逐笔成交详情。 |
| 收益/回撤/基准 | `EquityCurveView` 使用 `TimeSeriesPlot`；values/drawdown/max_drawdown 可切换，范围与抽样信息已有。 | 单序列/单指标显示；未见基准叠加、价格/权益/回撤共同视窗与共同选中事件。不能虚构缺失生成物。 |
| 跨图联动 | 同一价格图内多个 pane 已共享库的时间轴。源码仅看到本图 subscribeCrosshairMove。 | 没有跨独立价格/权益/回撤图的 setCrosshairPosition/共享选择合同。不要把“单图多 pane 已有”错报成全无联动。 |
| 主题/密度 | app 已有主题 tokens；TimeSeriesPlot 部分使用，price-chart 硬编码白色；截图 07/09 可复现。 | 统一 canvas 与控件主题、网格、文本层级和窗格密度，保留正常字号/按钮高度；不直接照搬参考站的细小字体。 |
| 旧模块 | `asset-chart.tsx` 仍含事件详情、range loader，但 runtime.ts 不导出/挂接它；ADR 也说明无页面调用。 | 不复活旧 Asset Plot/Highcharts 路径。只在语义核对后迁移有用原语；其 nearest-bar 逻辑不能替代当前严格事件时钟。 |

相关实际文件：`web/app/src/charts/{runtime.ts,workbench/*}`、`components/{market-chart,nautilus-job-results,client-broker-accounts}.tsx`、
`job-results/{replay-market-view,execution-ledger-view,equity-curve-view,replay-signal-view}.tsx`。
当前 13 项纯数据测试通过，包括纳秒事件不吸附、来源 hash、挂单显示上限与新鲜 null；不是完整浏览器回测验收。

## 增量实施顺序

| 次序 | 范围 | 可验收结果 |
| --- | --- | --- |
| P0：外观与公共控件 | 给价格、权益、因子共用主题/字体/网格配置和工具栏组合；主题变化用 applyOptions 保留视窗。复用现有组件，不增加新框架。 | 浅/暗色和窄容器截图一致；字号正常，桌面按钮约 28–32px，触控另提供足够命中区域；主题切换不跳回全范围。 |
| P1：共享视窗与事件选择 | 页面内控制器保存 UTC/ns 原始时点、显示时区、范围、series/source rev、selectedEventRef。桥接价格/权益/回撤以及账本。 | 账本点事件定位合约/图上时点；图上选择打开同一原始记录；跨图十字线可联动，切 Job/节点不串选；无反馈循环。 |
| P1：全 Run 范围读取 | RetainedReplay 数据适配器提供明确全范围、有限窗口/seek、总数/缺口/hash；连接已有 range handle。原始频率和用户选择不随缩放偷偷变化。 | 从首尾/任意成交进入，不靠翻几百页；取消、乱序和部分缺失正确；源 revision 变更显式失败，不借当前行情补 frozen Bars。 |
| P2：交易台接线 | 用现有节点/来源/账户接口把标的、周期、图、活动层、订单成交持仓区组合进 Dockview 页面。 | 确认授权能力与实际可用性；行情查看不触发订单；先只读/paper fixture，再按既有授权单独真实验收，不在此次审计执行。 |
| P2：回测分析工作区 | 净值/收益/基准多线、回撤独立 pane，账本分页和事件定位常驻可达；缺生成物时解释缺失而不补算。 | 同一冻结 Job 的曲线/事件/明细时间与金额一致；回退仅恢复渲染，不改结果。 |
| P3：基金/因子复用 | NAV/total-return 等使用通用 line/pane/controller，列身份、单位、公布/可得时间由 Bundle 提供。 | 基金不伪装 OHLC/期货合约，不套 Nautilus 交易模型；排名/IC 仍复用 Alpha/通用研究基础设施。 |

共享状态仅属于当前 workbench 实例，不能做跨页面全局事件广播；上下文至少包含 Job/Run、执行节点、instrument、来源 revision。
路由仍保持 `/app`；页面内部选择不强迫生成复杂 URL。视窗是展示状态，原始纳秒事件 ID/价格/权限/冻结引用不得被图表改写。

视觉以“图为主、工具紧凑、诊断可折叠”为目标。来源与账户摘要可见，完整技术 ref 放可访问详情；不要在产品主流程铺开实现术语。
保留既有公共组件、正常行高和适当按钮高度；避免为了统一而撑高所有行、放大所有留白，或一次引入庞大的绘图工具集合。

## 性能与可访问性验收边界

本轮没有浏览器性能基线。实施前先记录运行机器/浏览器、冷热缓存、样本次数、字节量与数据规模；建议分别用
2k/20k/100k Bars、稠密同刻事件以及实际长 T/TL retained Job 测量首屏、缩放、seek 和内存。
现有 Node 单测耗时不代表浏览器 p95。数据流仍需分页/有界缓存、取消和 revision 校验；密集标记可以聚合呈现，但不能丢失底层事件身份或改变值。

截图能看到 grid/曲线层级及小字风险，不能确认 WCAG 对比度、键盘完整性、屏幕阅读器或触控符合性。
后续至少检查：可聚焦工具/指标开关、Esc 关闭、非颜色单一编码的买卖/状态、图表等价表格/摘要、减少动画及纵向页面滚动。
本次未登录参考站、未测试其 Replay 或交易结果；未连接真实 TradeResearch 页面/账户，因此实际产品端到端验收仍需独立记录。
