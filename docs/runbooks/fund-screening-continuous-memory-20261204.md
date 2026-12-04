# #454 提交摘要与连续运行内存验收

2026-12-04，Asia/Taipei。基线0bd10d849，独立工作树fix/issue-454-fund-screening；#443只读检查点12ec78c5ba6fccab6d2461898522c0f73df43388。本轮没有合并、推送、生产发布、付费调用或金融GET，也没有提高3GiB/2CPU/1GiB预算。

## 基线与口径纠正

上轮106,858,035字节是**保存后的缩进JSON回执文件**，不能称为HTTP线上传输字节。对其body按Manager相同的json.dumps(ensure_ascii=False)重放，未压缩正文83,518,541字节。旧回执未保留Content-Encoding/Content-Length，旧真实压缩传输大小未知。

冻结RunSpec本体约13.6MB，在run.run_spec、两份presentation.complete_parameters和两份complete_parameters_json重复出现。后者还是字符串转义后的副本。另一个独立红测确认record_from_row同一JobSpec解码两次。

scripts/test/benchmark_screening_submission.py复用真实D回执，每模式3次，排除输入文件解析，测量投影与序列化的Python分配：

| 指标 | 原表示 | 引用表示 |
|---|---:|---:|
| 重放未压缩正文 | 83,518,541 B | 5,257 B |
| 第一次Python分配峰值 | 387,060,462 B | 29,472 B |

原始3次样本与耗时保留在projection_baseline.json；这是序列化微测量，不是服务RSS、浏览器p95或网络吞吐。

## 最小实现及兼容边界

- screening提交只保留Run元数据、Job摘要、可读标签、hash和既有/api/run-specs/<hash>所有者引用。不会生成伪完整RunSpec。数据库中的完整输入、hash、配置及历史重试不改。
- run_spec_presentation新增内部include_parameters选项，默认仍为完整表示。非screening提交、显式Run/RunSpec详情和原预览保持原合同；没有新增策略参数、审批或配置权威。
- 仓库每个JSON列只解码一次；list_with_metadata的screening临时记录释放screening_input，明确标记input_projection=reference。普通列表的Job.summary字典不变，require/load_detail/执行/重试仍读取完整权威对象。

未修改旧JS客户端。其真实run-batch/model.js成功处理本轮保存的实际提交响应并绑定run_id/job_id/hash；IC/backtest批次fixture也通过。真实owner沿提交href读回3897行完整冻结输入；重新登录读回成功，另一个账户的详情、附件资格和retry仍为404。旧客户端模型检查不冒充全浏览器渲染或旧factor端到端。

## 两次真实连续运行

两遍各自均为**同一runtime生命周期内**的A默认、B只改容量、C重试A、D带A前态；没有在四例之间重启、手动GC或换输入。相同真实源、正常新建Keycloak身份/PKCE、正式RabbitMQ/Worker、完整附件下载及所有者校验。第二遍是最终实现。

| 指标 | 第一遍（提交引用+单次解码） | 第二遍（再释放列表大对象） |
|---|---:|---:|
| 四例连续通过 | 是 | 是 |
| runtime cgroup峰值 | 1664MiB，触及上限 | 1634.36MiB |
| memory.events max | 134 | 0 |
| oom / oom_kill | 0 / 0 | 0 / 0 |

第二遍三个容器的**分别峰值之和上界**2521.66MiB，小于3072MiB；不是同时刻总峰值。CPU限制之和2核。runtime1664MiB/0.9CPU、Keycloak1024MiB/0.8CPU、Rabbit384MiB/0.3CPU。仍只余约29.6MiB runtime峰值余量，不能外推并发或扩大母体容量。

真实A/B/D POST正文分别5257/5260/5259字节，gzip Content-Length分别1622/1622/1623字节。普通列表正文小于64KiB。完整owner按需读取仍可能较大，未截断原始输入。

A/B/C附件与上一轮原字节完全一致（A/C 333d4399…，B a1c4cbdd…）。D的成员、状态、目标和参数不变，仅新previous_job_ref导致的来源/决策hash变化，不伪装跨不同输入的字节相等。另对原A/B/D的**完全相同冻结输入**独立重放，当前执行器与JSON附件写入器产出均与原附件SHA256完全一致。此重放不冒充认证或样本外检验。所有例仍为149/141/3607或79/211/3607，零订单，资格及预测通过标记false；原十规则和12/31首信号不改。

最终主回归79项、相邻模块41项通过，原JS批次fixture及实际新响应客户端模型检查通过。两个额外旧field_contract HTTP夹具仍在创建workspace时401：它们以session['username']='alice'替代Keycloak；失败发生在本轮投影函数之前，原始失败日志保留，没有扩大身份旁路。全量Nautilus依赖仍未就绪，不宣称完整CI通过。

## 远程控制面：只测量，不冒充可用

检查当前remote.py的ServiceHTTPClient response_limit=16MiB、node_service.record_to_wire=asdict及plan再次插入run_spec的分支。以真实已保存Job调用实际serializer，**非真实远程RPC**：

| 保存例 | load/claim/terminal共用serializer在保存终态的正文 | plan增加run_spec后的下界 |
|---|---:|---:|
| A | 10,134,426 B | 20,018,654 B |
| D | 14,487,651 B | 28,725,049 B |

plan两例都超过16,777,216字节；下界尚未增加真实execution_binding等内容。common投影+序列化单次Python分配峰值分别57,475,481/81,662,160字节，不是远程Worker RSS。当前本地筛选Job没有远程execution_binding，也没有retained input artifacts，不能执行/宣称真实load、claim、plan、terminal远程验收。

已有source_context的input_manifest/input_block每块256KiB、总128MiB及hash校验应复用。下一片应通过标准授权数据面保留类型化基金快照/输入manifest（身份、schema/版本、覆盖、时钟、hash），控制面只带引用，在既有source_context中解析；旧RunSpec和重试继续原样。不要把大宗基金行塞进20MiB run_input_dependencies文本，不提高16MiB上限，不创建新队列或假Bar/factor。

本轮没有CouchDB发布阶段，只有标准本地SQLite/文件附件；没有该阶段峰值数据，也未触碰共享report-store。

## 可合并切片与证据

1. presentation/submission边界：移植submission_run_projection与include_parameters选项；提交挂点移到#443的server/modules/research/research_jobs.py，保留其新源/Job规则，不能覆盖整文件。
2. 查询内存：单次解码和list_with_metadata临时引用投影可独立移植；明确不改变权威load、report_binding、owner及列表summary内容。
3. 另行协调远程typed input manifest/source_context接线和正常授权远程客户端；复用#443统一附件，不把本地通过误报成远程或中央发布通过。

原始证据单独保存于source repo out/research/traderesearch_acceptance/issue454/20261204_memory_5f7845bff1，含phase1/phase2、HTTP大小/编码、cgroup事件、源文件hash、冷状态、红/绿测试、相同输入重放、serializer测量及安全清理回执。不回写上轮493MiB证据或原基金数据。
