# #454：通用附件链最小移植与安全清理

2026-12-04，Asia/Taipei。真实认证/正式队列验收继续暂停；不启动Docker，不处理socket权限，不借用身份，不向#443写入，也没有git merge/cherry-pick、生产部署或金融请求。

## 代码变更

在独立#454分支上移植#443新版附件协议所需的最小部分：

- `DispatchEventSink` / `CancellationFlag` 来自只读#443检查点 `f1a9f44bf4372873dc788d7c61395372248038c5`。新增 `artifact_events.py` 与读取原件逐字节相同，SHA256 `d40c7579b1e99825650dc0447007929811f04fd93953ab666055fb6b0d4990d3`。
- 普通 `ProcessRunnerExecutor` 使用既有 `_WorkerSink` 与该事件接收器，由统一writer注册附件。移植dispatch匹配检查，执行前逐一核对Job、Attempt、deployment、port、RunSpec及JobSpec hash；不放松身份与权限边界。
- 已有sink补齐新版 `emit_result_summary` 接口。筛选runner只调用 `emit_core_artifact("result", full)` 一次，再发送小摘要与100%完成进度；不再让返回摘要经过第二个writer。
- 删除筛选专用 `ScreeningJobExecutor` 和为它添加的router分支扩展；`screening`现与IC等普通runner同表登记。摘要通过标准附件记录定位完整结果，不重复保存另一份权威hash。

这只移植当前基线缺少的附件协议，不恢复/复制#443完整业务改造。将来整合时，保留#443已有的source_task、supplemental路由、scope、历史模板与新research模块；不要以#454较旧文件覆盖它们。schema/Run/编辑器小挂接的位置仍按[合并顺序](fund-screening-authenticated-queue-readiness.md)处理；其中“重复附件包装器”已在本分支消除。

## 本地验证（不是正式队列验收）

56项聚焦协议/策略/选择器测试通过，覆盖：

- summary/full两种retention各自只写一个result文件、只注册一次，摘要不会覆盖明细；正常Job读回与上期池状态恢复不变，完成进度100%。
- 真实已冻结3897份额的默认池状态/target/evidence仍与独立结果一致；零订单、未通过资格/预测的标记不变。
- 任一dispatch身份字段不同先拒绝；错误Job事件、越界附件路径不能注册。
- 普通process runner、取消与未知kind、消息schema及digest保持对应单元契约。

运行命令：

```sh
PYTHONPATH="$PWD/.artifacts/screening-deps:$PWD" \
PYTEST_ADDOPTS='-p tests.server.screening_identity_fixture' \
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -m pytest -q \
 tests/server/test_screening_strategy.py tests/server/test_job_dispatch_executors.py \
 tests/server/test_dispatch_artifact_bridge.py \
 tests/server/test_job_dispatch_outbox.py::test_dispatch_message_rejects_unsafe_or_unversioned_payload \
 tests/server/test_job_dispatch_outbox.py::test_dispatch_message_roundtrip_is_stable \
 tests/scripts/test_select_affected_tests.py
```

回执 `.artifacts/screening-generic-sink-final.log`。原139/135/8项证据原样保留，未改名为E2E证据。一次额外运行整份旧outbox测试时，6个已有合成Job夹具因未提供Keycloak主体字段而失败；相关生产身份代码未改，也未扩大身份夹具绕过范围。原失败输出保留于 `screening-generic-sink-tests.log`；最终仅选择本次消息匹配变化对应的schema/digest测试，以及已有源测试中明确的隔离身份夹具。没有以这些单元结果证明真正的认证、broker或受权读回。

## 只清理本轮可重建缓存

确认无cargo/rustc/maturin活跃进程，确认运行时从固定 `.artifacts/screening-deps/alpha/algo/_algo.abi3.so` 加载且动态依赖不指向构建target，保留固定wheel后，删除本轮自行生成的 `.artifacts/screening-alpha-build`。清理前du分配量773964KiB，约755.8MiB；逻辑文件量1067230097字节，不把整机空闲量波动当作本任务节省量。

保留固定wheel约6.2MiB、运行依赖约52MiB、必要Cargo锁文件/全局缓存、全部成功/失败日志、Job DB/附件、截图和审计回执、来源数据及未提交内容。#454仍活跃且待隔离环境验收，保留worktree/分支；其他会话工作树没有动。不曾启动测试容器，因此没有容器需要清理，没有global prune。清理后上述56项测试通过，证明当前运行不依赖已删target。

机器清理账本 `.artifacts/cleanup_20261204_454.json`。后续安全检查点延续同样原则：先确认所有权、引用与活跃状态，再清理确定无用且可重建的本轮临时物；证据与固定依赖不按“大文件”简单删除。
