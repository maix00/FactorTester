---
name: cli-anything-traderesearch-manager
description: 使用 TradeResearch App 管理 CLI 执行已授权的 Manager、Job、生成物与服务操作。
---

# TradeResearch Manager CLI

使用 App 管理的 `traderesearch-manager` 操作 Manager API；它不同于研究 CLI `traderesearch`，也不是主机管理终端。遵循仓库 `AGENTS.md`、网络拓扑和用户对具体操作的授权。

## 入口与版本

先检查当前 App 的活动入口、`traderesearch-manager --help` 与 `login --help`。macOS 可执行 App 中的 `Contents/Resources/TradeResearch/bin/traderesearch-manager`，或 `~/Library/Application Support/TradeResearch/bin/traderesearch-manager`；确认其 wrapper 指向当前活动版本。用活动版本指针和 receipt 读取安装版本，不假设 `--version` 存在，也不以 checkout SHA 代替已安装版本。

## 登录

每个完整 Manager URL 使用独立身份会话。必要时显式配置目标 URL，再运行 `traderesearch-manager login`；登录使用 Keycloak OAuth device authorization，并在保存会话前核验 Manager 主体。

TLS 信任必须先于设备登录验证。复用与该完整 URL 绑定、已由可信安装或原生会话核验的 CA/证书；若当前服务指纹与本机信任记录不同，先停止并通过可信部署或云控制台渠道核实轮换后的指纹。不能把刚从同一未验证连接取得的证书当作信任依据，也不能关闭 TLS 校验或使用 `curl -k`。

若用户已提供密码且明确授权自行登录，使用 CUA 在本次 CLI 输出的准确 Keycloak 设备页完成登录和批准：核对设备码与目标 Manager，再仅在该页面输入凭据并批准匹配请求；不要让用户重复操作。密码不得进入 CLI 参数、shell、环境变量、日志或 password grant。不要复制浏览器 cookie 或跨 Manager URL 复用会话。成功后运行 `traderesearch-manager status --json` 核验主体。

若 Manager 或设备页不可达，先核对已配置 URL 与网络可达性，报告具体失败；不得静默切换到公网/内网另一端、复用其他会话或重启服务器。

## 客户端更新

TradeResearch App 由唯一的 Sparkle 更新器管理：先用 App 内的 `traderesearch client app-update check --wait 30 --json` 检查；显示有可用版本后再执行 `download`，准备完成后执行 `restart`。状态为 current 时无需重装。

独立 CLI bundle 更新与 App 更新是两条路径。只在活动 receipt/可执行代码确实落后于所需源码且有受信任签名 profile 时，使用 `traderesearch client update --profile <profile> --dry-run` 审查后再安装；技能或文档修改不要求重建大型运行时。

## 网络拓扑与命令

桌面端、Web、移动端、研究 CLI 和 Manager CLI 都是客户端。个人桌面运行时不是 Manager 托管执行节点，也不是自动派发的 Job worker；同机 Docker Manager 是独立部署，应按已确认的拓扑访问。

组合流程前读取对应命令的 `--help`；自动化用 `--json` 并检查退出码。

- `jobs list|ports|show|cancel|retry|continue|approve`：查看或按授权改变 Job。
- `artifacts list|download|delete`：查看、传输或按授权删除 Job 生成物。
- `storage usage`、`transfers metrics`：查看存储和有界传输指标。
- `devices list|summary|revoke`：查看或按授权撤销访问设备。
- `services list|start|stop|restart-api|restart-bundle|force-stop`：管理 Manager 所有的服务实例。
- `server inspect|access|health|network|federation|database`：读取脱敏的 Manager 状态与连接声明。
- `client release|release-upload`：仅在明确授权下发布客户端。

该 CLI 不提供 SSH、主机重启、容器生命周期、隧道修改或源码传输。CLI 命令存在不代表已获发布、迁移、部署或清理授权。
