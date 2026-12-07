# ADR 049: 设备本地行情源与服务器目录隔离

## 状态

已接受

## 背景

行情源可能属于服务器部署，也可能只存在于某台用户设备。Tiger SDK、账户授权、
实时 L2 连接和本机插件文件属于后一类。如果把本机来源注册到 Manager 或测试服务，
服务器会错误声称自己拥有该来源，普通 Web 客户端也会看到无法访问的产品与能力。
反过来，让浏览器直接读取本机目录既不可行，也破坏了客户端安全边界。

## 决策

1. 服务端 `DataSourceDeclaration` 只表示当前服务器进程实际注册的来源，不接受
   `local/server` origin 选择，也不能投影客户端来源。
2. FTClient 管理的本机来源安装在
   `~/Documents/FactorTester/sources/<source-id>`。每个来源提供严格校验的
   `source.json`；静态目录读取不导入 connector，也不执行网络探测。
3. 普通 Web 页面只请求 `/api/product-library/*`，因此只能看到服务器目录。Swift 内嵌
   页面可以额外请求 `/api/client/product*`；这些请求由 `WKWebView` 消息处理器
   截获，并交给打包的本地 CLI。Manager 不实现这些路由。
4. 本地桥只允许固定的只读目录路径和受限请求体。来源凭证保存在设备 Keychain，
   不进入 manifest、HTTP 请求、服务器数据库或研究报告。
5. Tiger 的目录声明是实时 OSE L2 order-book stream，时间频率为空；不得把市场
   深度写成 `MIN1`、`DAY1` 或其他 K 线频率。可用性与延迟必须由显式本机探测证明。
6. 客户端发布包包含受版本管理的本机来源模板；激活发布包时校验 receipt 与文件
   hash，再原子更新由 FTClient 管理的来源目录。用户自有的其他来源目录不被覆盖。
7. 本机来源模板、发布包和安装目录都不得包含 `__pycache__`、`.pyc`、Finder
   元数据等生成物。构建时过滤，激活时再次拒绝；测试不得通过动态 import 污染发布
   输入目录。

## 后果

- Web 与 Swift 看到不同来源是明确的权限与部署语义，而不是服务器返回后由 UI
  隐藏。
- 服务器无法列举 Tiger，也不知道用户是否安装、授权或正在连接 Tiger。
- 同一套 Web 产品目录仍可复用；只有 Swift 外壳增加本地 CLI transport。
- 本机来源损坏会产生明确错误，不会被静默忽略或回落为服务器来源。

## 客户端连接器接口 v1

数据源丛及其账户由用户在本机的 Web 页面配置。页面使用设备提供的
`window.tradeResearchClient.dataSources.request(message)` 接口；macOS 的
`tradeResearchDataSources` 消息处理器也是这一合同的 transport。其他客户端可实现同一
接口，直接复用设置页和交易台。Manager 不接收这些账户凭据，也不代理设备连接器。

| 操作 | 输入与返回 |
| --- | --- |
| `capabilities` | 返回 `schema_version: 1`。成功握手后才能调用其他操作。 |
| `list` | 返回当前设备的连接、账户、丛安装身份。可提供 `presets`，每项含 `id`、`name`、可选 `account_modes` 和 `credential_fields`。字段描述含 `id`、`label`、可选 `secret`，默认按秘密输入。 |
| `save` | 接收 `provider`、`name`、`modes`，编辑时带连接 `id`。通用凭据形状为 `credentials[mode][field_id]`。设备适配器验证字段、保存凭据并返回最新列表。 |
| `probe` | 接收设备内的 `account_id`，只读检查券商连接并返回最新列表。 |
| `attach`、`detach` | 接收 `account_ids` 并返回最新列表，管理本机交易台的选用关系。 |
| `remove` | 接收连接 `id`，清除当前设备的连接和凭据，返回最新列表。 |

设备负责将请求绑定到受信页面、当前身份和当前设备，并对参数、凭据、网络目标与
运行权限作最终校验。`list`、探测结果和错误不得返回凭据。设备丛安装身份必须保留
设备、来源、账户模式和丛版本。已挂接或可读的账户与可执行交易是不同状态，交易执行
能力由相应账户的实际适配器独立提供。

### 安装与示例

设备握手通过 `install_connector: true` 声明文件选择能力。Web 发送
`install_connector` 时不传路径，macOS 从原生文件选择器读取 JSON。设备验证
清单版本、丛身份、成员、账户模式和凭据字段，再复制到本机连接器登记目录。
安装同一份文件幂等，同 ID 的不同内容会被拒绝。更新合同使用不同的连接器 ID。
本机登记和账户配置按已验证的签发者与用户隔离，同一用户的多个 Web 窗口共享设备存储。

用户自行启动连接器。客户端只调用 `http://127.0.0.1:<port>/traderesearch/v1`，
禁用代理、Cookie 与重定向，按账户模式发送请求。连接器应独占端口并要求本机令牌，
由它自行保管券商凭据和选择券商网络目标。清单无可执行代码、路径和券商凭据。
可选操作通过清单 `operations` 声明。目前支持 `quote`（指定 `instrument`，
返回 `received`）和 `account_snapshot`（返回最多 50 笔近期订单的样本计数
`orders_sample` 及持仓计数 `positions`）。客户端仍可读取已注册连接器的旧计数字段。`account_reconcile` 可返回列表与详情抽样对照计数。

`paper_submit` 接收 UUID 请求编号、连接器认定的合约标识、方向、正整数数量及十进制限价。
设备检查通用字段，币种、数量及名义金额等业务约束由连接器校验。`paper_order` 与
`paper_cancel` 只需要请求编号。设备在确认提交时核对用户和绑定，所有纸面操作仅
对已挂接的纸面账户开放。连接器把提交结果、读回或撤单状态和累计成交量返回给设备。
提交超时以 `uncertain` 表示，用同一编号查询。实盘账户不暴露订单修改入口。
Tiger 示例的 SQLite 保存订单状态变更，完整账本及对账另有验收。

[Tiger 参考连接器](../../connectors/tiger/README.md) 独立运行，与用户提供的其他连接器
使用同一注册和请求协议。旧客户端专属 Tiger 记录需重新注册并挂接账户。
