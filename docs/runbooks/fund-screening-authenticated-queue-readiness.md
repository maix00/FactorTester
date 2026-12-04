# #454 正常身份与正式队列：真实本地验收准备

更新：本机隔离的真实身份、队列和四个筛选用例已执行，见[2026-12-04实际验收](fund-screening-real-queue-acceptance-20261204.md)。下文保留执行前的调查和当时阻塞，不代表当前Docker或验收状态；完整依赖、通用来源授权及生产接入限制以新报告为准。

2026-12-04，Asia/Taipei。当前结论：**真实端到端未执行，缺外部隔离环境配置；原139项回归、135项提交检查及8项补验保持原等级，不能替代它。** 本轮仅检查本机非秘密配置、CLI帮助、监听与代码合并边界，没有登录或调用公网 Manager、没有启动服务/容器、没有发送 broker 消息或金融查询。

工作树仍为独立 `.workspace/issues/454-fund-screening`，代码基线 `68a9b1420`，已完成实现 `4203d91b2` / `d0a3a45af`。#443只读检查点 `828d8454a357cd72517c0dd9f3f917a677be7467`，未复制其未合并代码、未改共享工作树。后续检查点可能推进，不将这个 SHA 当锁。

## 已查事实与精确阻塞

| 检查 | 实际观察 | 不能推导的结论 |
|---|---|---|
| App Manager配置 | 现有配置指向公网 Manager，未使用其凭据或请求其API | 不能作为独立隔离环境，不切换/借用共享会话 |
| 已安装客户端 | App 0.1.3-dev/build52，客户端包 revision `e13558166e3ba279de3f244faa5eb11f4aedc844`；Manager二进制 SHA256 `7cd463ff4c345bd23acabb5ded46613b1ab75137cc43cbb023413fac10e5107a` | 客户端版本不证明服务端版本或是否已安装#454 |
| 本机监听 | 未发现专用Keycloak/RabbitMQ/附件服务常用端口；8766基金工作台存在 | 不代表其他机器或不暴露host端口的服务不存在 |
| Docker | context=desktop-linux，`~/.docker/run/docker.sock`不存在，`docker ps`连接失败 | 未启动Docker、切换context、拉镜像或创建realm |
| 当前进程 | 没有提供broker、真实验收owner绑定 | 不遍历秘密文件或借用#443的LeoMax身份；不把测试用户名local-research当真实用户 |
| 来源 | 已授权冻结产品快照与Bundle仍在本机 | 文件存在不等于平台Bundle use-grant已通过；现有env owner匹配也不等于完整IAM授权验收 |

必须由操作者提供或确认：独立Manager/研究服务地址、受支持issuer/realm/client、可正常登录的合法验收账户、独立broker/queue目标，以及来源安装/用权和持久化附件API。只要这些未提供，就停止真实提交，不能用fixture、伪造issuer/subject、SQLite直写、eager Celery或直接DispatchWorker替代。

**不强制新增CouchDB。** screening-only使用标准Job与result附件；若隔离环境采用现有SQLite/文件持久化并通过正常授权API跨进程读回即可按该范围验收。只有环境原本选择中央CouchDB/附件服务，才验收其真实路径；不为这个测试增加购买、下载或全局角色要求。所需是本人来源使用、普通Run提交、本人Job读取/重试与附件读取权限，不预先要求测试账号全局管理员。基础设施启动/授权配置由有相应权限的操作者负责。

已在会话中请求非敏感隔离入口/合法验收账号或管理员准备环境；不索取密码/token。不复刻生产realm、用户、客户端secret、身份库、cookie或Keychain会话。

## 可审查的实际执行顺序（环境到位后）

1. **先核验边界。** 确认只指向隔离环境，冻结服务/worker代码版本、环境限制、来源安装与允许主体；保留原数据只读，使用新的Job DB/附件根和唯一deployment/port/queue。无生产注册。使用已有正常身份/源授权机制，不另建授权库。
2. **正常登录。** 为该完整URL使用独立客户端配置和独立会话目录，正常OAuth/device登录，核对真实issuer/audience/subject与合法owner。不得复制公网会话或借#443主体；不启用 `screening_identity_fixture` 或其他mock。普通研究身份使用研究客户端入口，Manager运维CLI角色不能替代它。登录前还须确认所用版本真正隔离credential读取/写入/清除；设置HOME/config变量本身不证明没有共享Keychain回退。旧版若仍回退共享凭据则停止，不借用已有会话或通过logout误清共享凭据，使用已验明隔离的正常客户端实现。
3. **实际来源授权。** 验证当前主体可读取精确的安装/快照 `fund-product:48bcd86f688871c3e742` / Bundle `975d596e0736b14d3aba`，冻结manifest/hash、组件版本与数据钟。真实源owner映射是该合法主体，不是仅把账号改名local-research。未提供use-grant时不绕过。
4. **正式planner/worker。** 按现有dispatch模式启动隔离Manager/dispatcher与真实Celery worker；明确设置 `FACTORTESTER_NAUTILUS_EXECUTOR=server.jobs.dispatch.executor_app:executor`（仅导入该对象的旧单测不能证明运行中的worker选择了它）。broker URL通过受保护正常配置传入；使用已有唯一目标队列及publisher confirms/ack机制，不接入生产队列。
5. **正常配置和提交。** 经现有工作空间/ResearchConfiguration/策略编辑器保存binding，经 `POST /api/runs` 的 `analyses=["screening"]` 创建Run和Job。不给客户端提交任意源码/path，不直接调用Repository.create。由正式outbox/planner/worker执行；记录真实broker确认、worker标识、JobAttempt和结果附件hash。
6. **独立合法读回。** 关闭提交客户端后，以第二个独立进程/会话正常登录同一合法owner，通过现有Job与附件授权接口（包括正常capability下载）读回，核对原件hash、成员/原因和零订单。不得用磁盘JSON或直接SQL读回冒充授权API。若另一个owner参与，必须事先存在真实授权，不自行授予。
7. **持久性。** 仅在隔离范围内按已允许的进程生命周期重新打开worker/状态服务，再从正常客户端读同一Job与附件；Job、输入和附件字节不变。保留回执，停止自己启动的验收进程，不清理他人的服务或队列。

这不是新增普通研究门禁；只是本次“真实认证＋正式队列”验收要求。环境/角色/配额未准备好前不启动这些动作。

## 四个真实用例与验收字段

| 用例 | 正常动作 | 固定比较与必备证据 |
|---|---|---|
| A默认 | 正常保存默认组件与容量0.5并提交 | 精确原快照回放：149精选/141基础/3607观察/0剔除；3897成员、290原快照可比。逐份额pool/target/evidence与独立结果一致 |
| B单参数 | 同一来源、组件版本、决策cutoff，仅通过配置将capacity__fraction改0.25，再提交 | 79精选/211基础/3607观察；其他参数不变，input hash一致；不把数量变化解释成收益改善 |
| C历史重试 | B保存后，正常 `POST /api/jobs/<A>/retry` | 沿用A的RunSpec hash、版本、原0.5参数和decision hash；不得重读“最新”配置或来源。记录真实新Attempt、broker和worker执行 |
| D上期池 | 新正常配置引用成功A的 `previous_job_id`，决策钟严格晚于A | 通过所属owner的已校验result冻结前态；逐份额previous_pool匹配A，无虚构持仓；缺失旧成员为unknown而非失格 |

每次保留：真实身份验证结果（不保留token/secret）、源授权引用、RunSpec/plan/input/component/hash、broker确认/队列目标/worker/attempt、状态数量与附件hash、普通授权读回的hash/计数。所有用例orders=[]、orders_emitted=false、execution_status=not_executed，实际持仓未提供，资格/预测未通过。

选择一个实际已发生且晚于来源捕获的共同cutoff供A/B使用；D使用更晚真实cutoff。不用任意未来日期伪造实跑。若此快照延期回放，current_comparable仍是**原快照**口径，保留原as_of/window/stale及未知标签，不能叫作当天名单或前瞻新证据。原冻结十规则、12/31首信号及历史数据不动。

## 与#443正常集成：不能机械cherry-pick

本轮发现一个实质语义冲突：#443 的 `ProcessRunnerExecutor` 已使用 `DispatchEventSink + _WorkerSink` 写标准core result并返回摘要；#454基线上的旧版本只返回完整dict，故添加了薄 `ScreeningJobExecutor`。直接叠加会重复写 `result`，且wrapper从摘要取members会失败。应在协调者确定的新集成基线上复用#443已有sink，去掉#454重复附件适配，仅登记run_screening并让正常结果包含必要member_count等摘要字段；不能覆盖新版executor恢复旧实现。

| #454挂接 | #443当前实际位置/变化 | 整合动作 |
|---|---|---|
| single_factor_test/research_jobs.py | `server/modules/research/research_jobs.py`，blueprint为research_bp | 移植SUPPORTED_ANALYSES、普通保存配置准备与submit映射；不恢复已删除旧模块。测试同步迁移import |
| jobs/planning/runners.py | 现调用 `server.jobs.planning.research_execution`，有source_task与factor scope处理 | 接入screening plan，保留现有source_task、scope与IC冻结逻辑 |
| dispatch executor/router | 新artifact sink、dispatch身份检查、supplemental路由 | 采用上述普通runner接法，保留身份校验及supplemental语义；不另建队列/附件系统 |
| 来源安装 | 已有 `server/jobs/source_tasks/{registry,runner}.py` 和 `sources.research.installations(owner)` | 优先复用已存在的owner/device安装及opaque refs；不能将env用户名匹配声称为完整Bundle授权 |
| 策略目录路由 | factor模板支持revision_ref的精确历史读取 | screening family也接精确revision lookup，不破坏factor:v2约束，不使用dummy factor |
| strategies.ts / strategy-editor.tsx | 已有历史模板加载、Tag及新字段可见性 | 保留新能力，移植screening binding_path、无因子表单与组件分组，不覆盖整个前端文件 |
| research_configurations.py | validate_payload还在，其他配置存储已拆分 | 只移植screening规范化校验，不恢复旧CRUD大文件 |
| retry | 新位置 `server/modules/research/job_api/write_routes.py` | 在正常真实身份与队列用例C验证；不要把本地直接execute重放当HTTP retry已通过 |

推荐顺序：协调者固定集成基线 → 源安装/策略schema与精确版本 → Run/plan普通入口 → 复用新版runner/artifact链 → 编辑器小挂接和相应测试迁移 → 保留旧结果并重跑受影响测试 → 本文真实四用例。在专属集成分支操作，未经授权不向feat/main合入或部署。#443工作树继续只读，本轮未尝试合并。

## WorkBuddy：仅一项待补原件请求，不发送

如后续确有必要，只请求**导出现有回执包，不新增MCP查询**：

> 请在既有授权允许导出的范围内，导出 ans-20261204-02 所引用000198.OF两次既有查询（2026-11-27至12-03，及11-01至12-03）的原始工具名、原始参数和未经改写的原始响应，保留全部dates/value/null及已有字段元数据、callId和捕获时间，并给原字节SHA256；认证信息请剔除。若返回中没有日期角色、收入单位或聚合起止定义，标注unknown，不补写。用于核对“24条均工作日”与11-29周日值0.4312的矛盾；不要新查、拆分、填零或推定两日聚合。

这是一项已有原件导出请求，当前没有自动发送；即便数字相容仍不修复冻结标签。

## 本轮证据

`.artifacts/screening-real-e2e-readiness/preflight.json` 保存非秘密检查事实与原测试/浏览器证据哈希；不含凭据或私有基金明细。此次未重跑旧历史或以mock补齐端到端，未进行生产变更。下一触发是合法隔离入口与角色/来源/queue/附件配置到位；没有这些输入就停止，不反复探测公网或消耗数据额度。

后续：见[通用附件链最小移植](fund-screening-generic-artifact-port.md)。旧版本验收证据保留；本分支已移除筛选专用二次writer，真实队列仍暂停。
