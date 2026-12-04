# #454 → #443 最小整合交接

2026-12-04，Asia/Taipei。源功能截止325ab3f6c，执行与内存修复为91cbf7f72；源基线68a9b142。目标只读快照7a1e9f58aa48b988ef425825a7eac500588653f5。#443正在正常推送门禁，本交接不修改其工作树、不重复完整容器链，不意味着合并/发布已完成。

## 补丁和应用顺序

机器清单[handoff.json](handoff.json)记录base/head、路径、sha256、应用检查和状态。生成补丁位于源端私有out目录，不把补丁、基金原始数据或运行产物混入代码。

1. `01-additive-provider-family.patch`：四个screening_strategy服务和snapshot_inputs.py，共五个新增文件。已对上述#443快照执行**只读git apply --check成功**。单独添加尚不注册策略、不会启动任务；它是干净的业务层增量，不是完整整合。
2. `02-shared-hooks-reference.patch`：共享挂钩的原始差异，仅供逐函数移植，**禁止直接apply或整文件覆盖**。#443已经发现14个整分支冲突，现行模块迁移与通用runner必须优先保留。
3. `03-tests-reference.patch`：保持原有效断言，迁移import及新协议。不要把旧HTTP/身份夹具的失败改成放宽授权或删除正向测试。编辑器fixture、正常Run/Job及负向权限测试都要保留。
4. 正常合并两条历史并解决冲突，完成协调后的正常CI；采用平台已有合法发布流程并真实读回后，才能把release/cleanup标为通过。未经这些证据，不以补丁check或旧隔离E2E代替已发布验证。

## 共享接口逐项处理

| 源功能 | 当前目标位置/语义 | 必须保留与实际最小动作 |
|---|---|---|
| 普通配置准备与提交 | `server/modules/research/research_jobs.py` | 移入screening-only规范化/prepare和摘要引用挂钩，不恢复single_factor_test旧包，不增加Trial Plan门槛 |
| runner登记及outbox | `server/jobs/dispatch/contract.py`的`RESEARCH_PROCESS_RUNNER_PATHS` | 登记`screening: server.services.screening_strategy_runner:run_screening`；**不要**移入旧sqlite.py的backtest/screening白名单，目标已有source_task及supplemental的精确runner校验 |
| executor/planner | `executor_app.py`、`planning/research_execution.py`及当前runners | 保留source_task、supplemental、dispatch身份和现有artifact sink；只接screening runner/plan，并按Job kind延迟导入，避免基金Worker依赖期货目录 |
| 标准附件 | 目标已有`DispatchEventSink`、`_WorkerSink`和统一报告链 | 不复制源分支回移的artifact_events/executors实现，不重复写result，不恢复已退役发布模块；runner只发一次core artifact加摘要 |
| typed输入与节点 | `snapshot_inputs.py`、node_service/remote现行source_context | 合入snapshot模式和保留输入引用，复用256KiB/hash/128MiB/owner配额；保留目标所有SourceTask、安装、时钟和权限校验，不伪装Bar、不新增队列 |
| 读取内存 | repository/queries.py及node_service._record | 单次解码；列表SQL边界裁剪；块/上传用权威绑定元数据；partial不能执行。load/plan/claim/terminal/retry仍取完整权威，不改变hash |
| retry | `server/modules/research/job_api/write_routes.py` | 使用原冻结远程route/port，保留普通合法身份及权限；不得重读最新配置替代历史revision |
| screening完整明细隐私 | `server/modules/research/job_api/support.py` | Owner/detail范围保持，不让旧宽gateway lookup泄漏冻结基金行；保留目标当前更多授权/报告检查 |
| 本机代理身份 | job_proxy_routes.py | 目标已有delegated_user_token但条件为run_request；检查正常本机retry的真实用户委托是否被涵盖。不得把用户Bearer转发到联邦Manager |
| 正常控制端口 | test_authoring.py、runtime现行服务发现 | screening默认本地入口不能取Flask合成80端口；从operator公布服务解析。远程使用冻结binding，不接受用户任意端口，不假装执行节点 |
| 策略库/配置/前端 | strategy_library_routes、research_configurations、strategies.ts/strategy-editor.tsx | 只加独立screening family和组件参数分组/绑定路径，复用后端schema；保留factor:v2历史读取与严格真实factor需求，不造dummy factor，不丢当前Tag/历史版本能力 |
| 受影响测试/空期货源 | select_affected_tests、CNFutures | 适配现行选择器；仅在原空源回归仍存在时保留源分支小修复，不能用旧文件覆盖新版产品目录 |

源码四个新服务只依赖已有jobs/artifact API及它们相互调用；冻结业务回调来自源安装的四个精确hash模块，不从请求接受任意脚本或路径。

## 来源安装与合法范围

真实来源为`fund-product:48bcd86f688871c3e742`，Bundle `975d596e0736b14d3aba`，来源data/implementation仍在fund_scraper源端。当前实现显式operator绑定`TR_SCREENING_PROVIDER_ROOT`与实际合法`TR_SCREENING_PROVIDER_OWNER`，不能把测试用户tr454-owner安装到真实环境，也不能声称已完成通用Bundle跨用户使用授权。

Worker只走授权HTTP/标准分块，无来源目录或Manager DB挂载。部署环境若无法访问合法安装，应显示明确source unavailable，不复制私有原始数据进Git、伪造source/ref或绕过权限以跑通。代码发布与数据安装/授权分别核验；先复用平台现有安装/Job能力，不再造基金调度器。

## 已有证据和本轮后续验收

原72项聚焦回归、真实同进程A/B/C/D、owner/foreign node/其他owner负向、冷状态4 Job/hash/输入/结果/outbox验证见[真实远程验收](../../runbooks/fund-screening-remote-four-case-acceptance-20261204.md)。每个原packet不改；数据是固定回顾性来源，真实精选池已有，预测未证明。

移植后的正常CI须使用目标现有固定依赖和门禁。源分支旧环境缺vendored Nautilus而未跑完整CI的事实不能被这72项覆盖。#443已从固定fork SHA核验依赖可重取性；不要求Mac再跑整套基金容器链或大规模研究。正常CI、正常发布及合法owner实际读回的证据须指向**最终合并revision**，而非源91cbf7。

最小发布读回：策略库精确family/revision、后端生成schema、正常修改一组件参数、同冻结输入合法Job/完整结果及历史retry、前态/理由/零订单；源码来源可用性/观测时钟和失败态准确，不假称未见标签。复用已有生产保护，普通策略不新增实验计划审批。

## 清理条件

当前#454干净但未合并，仍不能删除。合并验收后依次核对：源head已祖先合入或有经审计的完整移植映射、未丢有效断言、最终CI及发布读回、worktree无未提交/未跟踪用户内容、无活跃会话/进程引用。必要证据、原始数据和固定依赖必须留存。未满足者保留并列明原因，不使用global prune、强制删除分支或伪造合并祖先。当前source worktree链接仍被审计引用，迁移到最终规范文档地址后再清理。
