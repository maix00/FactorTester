---
name: cli-anything-traderesearch-manager
description: Use the TradeResearch App-managed Manager CLI for authorized Manager, Job, artifact, and service operations.
---

# TradeResearch Manager CLI

使用 TradeResearch App 内的 traderesearch-manager 操作 Manager API。它不同于研究 CLI traderesearch，也不是主机管理终端。遵循当前仓库 AGENTS.md、网络拓扑和对具体操作的授权。

## 入口与版本

macOS App 内的入口是 /Applications/TradeResearch.app/Contents/Resources/TradeResearch/bin/traderesearch-manager；先用实际入口读取 --help 和 login --help。CLI 冷启动可能需要数秒，诊断时用有界超时并串行运行，避免把慢启动误报为缺失命令。

版本以活动 App 的 Info.plist、活动版本指针和 bundle receipt 为准；校验 receipt 中相关可执行文件哈希。不要假设存在 --version，也不要用 checkout SHA 代替安装版本。

## 登录与身份

完整 Manager URL 各自绑定独立身份会话。先读取 `configure --help`，当前 App CLI 使用 `traderesearch-manager configure --url <完整 URL>`。`login --no-browser --json` 发起 Keycloak OAuth device authorization，并显示本次请求的设备页和验证码；登录后用 `status --json` 核对主体。不要假设存在用户名/密码 CLI 参数，也不要把密码改成 password grant。

用户已在本会话提供密码并授权代登录时，直接用 CUA 打开本次 CLI 输出的准确设备页；核对设备码、Manager 主机和 Realm 后，在该可信页面输入密码并批准匹配请求。CUA 可用时不要再次要求用户登录或批准。只有设备页无法访问、身份不符或所需权限超出授权时才交还用户。

先验证该完整 URL 的 TLS 信任。若实时证书指纹与已知记录不一致，应先经可信部署或云控制台渠道确认轮换；不要信任从同一未验证连接刚取到的证书，不要关闭 TLS 校验或使用 curl -k。

用户已提供密码并明确授权登录时，不要再让用户重复操作：使用 CUA 打开本次 CLI 输出的准确 Keycloak 设备页，核对设备码、目标主机和 Realm，只在已验证的页面输入凭据并批准匹配请求。密码不得放进 CLI 参数、shell、环境变量、日志或 password grant。不要复制浏览器 cookie，也不要跨 Manager URL 复用会话。

Manager 或设备页不可达时，核对目标 URL 和网络可达性并报告结果；不得静默切换内网/公网目标、借用其他会话或重启服务器。

## 更新本机客户端

TradeResearch App 和随包 CLI 由同一 Sparkle App 更新器发布。运行 `traderesearch client app-update check --wait 30 --json` 后再读 `client app-update status --json`。只有新鲜状态为 `current` 才能记录为已是最新；若 `latest_version` 为空，要明确报告该值为空。返回 `available` 后才下载，准备完成后再重启安装。若超时或状态没有更新，结果是未确认；不要绕过签名手工替换 App。

独立运行时 bundle 另有更新机制。只有活动 receipt 或可执行代码确实落后于所需源码，且存在可信签名 profile 时，才用 traderesearch client update --profile <profile> --dry-run 审查计划，再按授权执行。Skill/文档变更不要求重建大型运行时。

## 网络拓扑与命令

桌面端、Web、移动端、研究 CLI 和 Manager CLI 都是客户端。个人桌面运行时不是 Manager 托管执行节点或派发 Job 的 worker。同机 Docker Manager 是独立部署，按已确认拓扑访问。

组合流程前读取对应命令的 --help；自动化使用 --json 并检查退出码。

- jobs list|ports|show|cancel|retry|continue|approve：查看或按授权改变 Job。
- artifacts list|download|delete：查看、传输或按授权删除 Job 生成物。
- storage usage、transfers metrics：查看存储和有界传输指标。
- devices list|summary|revoke：查看或按授权撤销设备。
- services list|start|stop|restart-api|restart-bundle|force-stop：管理 Manager 所有的服务实例。
- server inspect|access|health|network|federation|database：查看脱敏状态和连接声明。
- client release|release-upload：仅在明确授权下发布客户端。

CLI 不提供 SSH、主机重启、容器生命周期、隧道修改或源码传输。命令存在不代表已获得发布、迁移、部署或清理授权。
