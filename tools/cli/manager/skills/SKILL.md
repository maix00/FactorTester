---
name: cli-anything-traderesearch-manager
description: 使用 TradeResearch Manager CLI 检查和操作已授权的应用、Job、生成物、存储、研究工作区与服务实例。
---

# TradeResearch Manager CLI

使用已安装的 `traderesearch-manager` 执行 Click 单次命令。它通过认证后的 Manager API 操作应用，不是主机管理终端。

## 登录与任务边界

先检查 App 当前激活的 `traderesearch-manager` 路径和 `login --help`，不能把
源码能力假定为已安装 App 的能力。CLI 未必实现 `--version`；从 App 的活动版本指针
和安装回执读取客户端版本，从 health/server inspection 读取 Manager 版本，不能用
源码 checkout 或可执行文件名推断。
每个登录严格绑定一个完整 Manager URL；研究 CLI、Manager CLI、浏览器会话和
主机凭据各自独立。

```bash
traderesearch-manager status --json
```

会话绑定完整 Manager URL，存储在系统凭据库中，不能跨服务器复用。
账户身份发生迁移后，由用户使用当前完整用户名重新登录对应 URL，不复制旧 token。
Manager 会话、研究 CLI 会话、浏览器会话和主机凭据不能互相替代。

## 命令导航

首次组合流程前读取对应命令组的 `--help`。需要结构化结果时使用 `--json`。

| 命令 | 用途 |
|---|---|
| `jobs list\|ports\|show` | 查看本机或跨服务器 Job |
| `jobs cancel\|retry\|continue\|approve` | 在明确授权下改变指定 Job |
| `artifacts list <job-id>` | 查看保留的生成物元数据 |
| `artifacts download <job-id> <name> --output <path>` | 使用服务器签发的数据能力下载生成物 |
| `artifacts delete <job-id> --yes` | 在明确授权下删除 Job 生成物 |
| `storage usage` | 查看 Job 与生成物占用 |
| `transfers metrics` | 查看有界传输指标 |
| `devices list\|summary\|revoke` | 查看设备，或在明确授权下撤销公网访问设备 |
| `services list\|start\|stop\|restart-api\|restart-bundle\|force-stop <port>` | 管理 Manager 所有的服务实例 |
| `server inspect\|access` | 查看身份和非敏感连接声明 |
| `server access check` | 检查声明的凭据是否存在，不读取其值 |
| `server access script download` | 校验 SHA-256 后保存声明脚本，不执行 |
| `server health\|network\|federation\|database` | 查看运行状态及脱敏的网络、联合与数据库状态 |
| `client release` | 构建并发布已授权的客户端版本 |
| `client release-upload` | 向明确指定的 Manager 发布已构建签名包 |

当前 App 的 `login` 使用 Keycloak OAuth 设备授权：显示设备页和验证码，完成批准后
通过 `/api/session` 核验 Manager 主体，再保存 URL 范围内的凭据。用户已提供凭据并
明确要求自行登录时，只在本次 CLI 输出且已核验的 Keycloak 交互页面中输入凭据，并
完成匹配的设备批准，不要再要求用户重复批准。不得将凭据放入 CLI 参数、shell、
环境变量、日志或 password grant。没有凭据和自行登录指示时，才请用户在该页完成
登录。不得复制浏览器 cookie 或跨 URL 复用凭据。每次先检查已安装 App 的实际 CLI
路径、活动版本回执和 `login --help`；只有可执行代码落后于源代码时才重建或更新
App-managed CLI，文档或技能变化不要求重打大型运行时。登录能力、服务器路由、
Keycloak scope、TLS 信任和 Manager 身份校验失败时，按代码与 runbook 诊断，不绕过
校验。CLI 不创建用户、机构、Realm Group 或权限。

`client release --channel beta` 省略 `--version`、`--build`（或使用 `auto`）时，根据可达服务器 Beta 清单分配下一版本。
不可达服务器会跳过；可达但清单无效则报错。
`release-upload` 使用目标签发的数据能力传输包，目标通过签名、摘要、归档路径及 appcast 校验后才激活。
每个 URL 使用各自会话，离线目标明确报告，留待之后发布。

## 部署与管理入口

已授权的部署有现成脚本就使用脚本，先核对目标、作用范围、备份和回退方式。
本技能不规定具体部署脚本名、主机、端口或 SSH 别名。
用户指定的现有入口优先；`management_access` 为空或过时不能阻塞已确定的脚本入口。
只有声明与现有脚本都无法确定目标或传输方式时才请求补充信息。

CLI 不提供主机重启、容器生命周期、SSH、隧道变更或源码传输命令；这些是另外授权的主机操作。
`kind=wireguard` 只声明服务器间传输能力，不授权管理节点、密钥、路由或隧道生命周期。

## 自动化约定

解析 JSON，不解析供人阅读的说明。非零退出码表示失败，保留结构化错误。
连接声明仅存元数据，不得传入密码、token、私钥或可执行命令。
凭据检查只确认命名环境变量或 Keychain 项是否存在，不输出秘密。
下载的连接脚本应校验后以仅所有者可读写的权限保存。
仅在用户明确允许、且外部凭据工具无法被检查时使用 `--skip-credential-check`。

单次命令之间不依赖 REPL 或项目会话文件。Job、生成物、服务状态由后端持有；凭据由系统凭据库存储。
合并、推送、删除、重启和部署遵循当前用户授权及仓库工作流，命令可用不意味着自动获得权限。

## 常用检查

```bash
traderesearch-manager server inspect --json
traderesearch-manager server access --json
traderesearch-manager jobs list --scope server --limit 20 --json
traderesearch-manager storage usage --json
traderesearch-manager server health --json
traderesearch-manager transfers metrics --json
```
