# #443 — 物理合约完整链路与真实隔离回放（2026-12-08）

## 结论与范围

在 #443 上先完成本机实际 Nautilus 回放，再准备第三轮发布。原公网 Job
`24a60ef704a3442180791bad093dcb71` 保持 failed；没有修改它的冻结配置、伪造成功、重试下单或
改动撮合规则。原新增中央投递器在核对 0 活跃任务、所有队列无待发/未确认消息后停止；
020f0f209 应用、既有节点、数据库、ACL 与回滚资源保留。

原冻结 RunSpec SHA-256 为 `a3b172f4a34bf739163841edaf8ec070d88c7b4e59fe5058f1954a8a3d97f128`。
原模式是预计算；另以明确的本地 incremental 模式变体对照，未回写历史 Run。
本地 T/TL2403 文件与公网字节完全一致：T `02d74fe55e817027c7a3bdb7e2fa49a934a2b40b5e6a42aa726e18af4e36e0d4`，
TL `7a828929569a866720df05672afa7ae60f8a513ae24dc6f99be881b2c6588ad8`。
元数据是 2,101,248 字节的 source-only 快照（SHA-256
`2836a318a0a3ae9efd221d99bf3c91a7a32cd5d07daa1a0a0542cbb449ef2ca8`），只含产品、历史字段、
生命周期与 OpenCTP 来源表，不含账户、Job 或凭据。进程配置指向此快照，不改用户 .settings；
禁止网络访问。源文件和元数据哈希前后不变。

## 逐层核对与修复

| 层 | 实际契约与结果 |
|---|---|
| 源解析/冻结身份 | 精确 classifier leaf → 单一 UID；执行范围仍拒绝其他合约，不展开成父品种通配。 |
| 信号/执行目录 | 原缺口是信号选择仅接受连续序列。新增 source-owned 原始合约读取器；信号保留 ContractMIN1、原物理 product/series ref、安装/版本/hash。 |
| 原生隔离 | 先实测共用 Instrument 被 Rust 拒绝，保留此限制。最终信号使用独立 SIG Instrument，role=raw_contract_signal、execution_allowed=false；执行仍为 T2403/TL2403.CFFEX。没有注册虚构连续产品。 |
| 日期与时钟 | 读取源 trading_day、trade_time、trade_timestamp；有界 Arrow/既有共享缓存；逐行核对 UID、严格单调。信号仅在源收盘可得后 +1ns 发布。 |
| 生命周期/规格 | 沿用 source-owned 生命周期与 OpenCTP tick、multiplier、margin 构建真实 FuturesContract，未放松缺失或过期校验。 |
| 费率/初始化 | 原冻结配置的显式假设不变；没有以当前规格冒充 2024 PIT 规则。 |
| FactorExpr/预热 | 相同保留源码 273B/hash，Alpha Rust rolling(2).mean；自动历史需求与 source ordinal 保留，预热期间无订单。 |
| Nautilus | 两模式真实引擎回放各 562 Bar、270 因子行、2 订单/2 成交；因子逐 Bar Python 回调 0。成交晚于信号，只有物理合约执行。 |
| 输出 | 因子值、订单/成交语义和净值字节分别一致，详见 JSON 哈希。订单/成交原始 UUID 不作为跨运行相等条件，原始文件哈希同时保留。 |

## 输出边界的实际缺陷

首次成功执行却产生空净值文件，不能视为完整验收。直接观察同一引擎的原生快照证明：
短窗口内只有最终快照，时间为 `2024-01-03T01:45:00.000000001Z`，旧导出以源结束时间
`01:45:00Z` 过滤掉它；另外两份快照在预热期。修复只记录由已验证信号 receipt 证明的
`performance_publication_end_ns`，最多容纳最后发布的 1ns 微步；订单窗口、源行情窗口与
Nautilus 撮合不变。报告边界拒绝更大的扩展。最终净值包含一个真实期末标记，预热快照不混入。
**单个期末点不证明区间收益/最大回撤等财务统计充分，也不补造期初点。**

## 验证与预算

- 物理信号/连续序列兼容焦点：51 passed。
- 首个正常 commit 门禁：706 passed / 8 既有 skipped；未跳过 hooks。
- 净值边界/现行实际 RunSpec/原生报告焦点：21 passed；第二个正常 commit 门禁 237 passed。
- 两个实际本机回放均使用已安装固定原生扩展，没有 wheel/Rust 重建；单进程 RSS 峰值约 0.9GiB。
- [语义与文件哈希回执](443-physical-contract-replay-2026-12-08.json)；私有输入、源码、脚本、输出和原始日志封存于
  `.artifacts/acceptance/443-physical-contract-replay-20261208/manifest.json`。
  脚本中的 `/tmp` 输入可从同名封存文件恢复；正常入口是
  `PYTHONPATH="$PWD/vendor/nautilus_trader/python" conda run -n GTHT python <sealed-script>`，输出必须使用新目录。

这证明本地真实物理合约功能链与双 Rust 模式一致性；不等于第三轮公网 Job、中央附件读回、
完整 T/TL 换月或历史 PIT 交易规则验收通过。正式集成/发布后仍需正常授权 Job 与附件读回，
并复核原 449 历史 ref 集合。原两次线上失败证据、旧镜像与必要回滚保留。
