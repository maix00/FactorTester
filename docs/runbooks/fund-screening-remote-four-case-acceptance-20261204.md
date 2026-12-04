# #454 元数据读取修复后的真实远程四例验收

2026-12-04，Asia/Taipei。执行代码91cbf7f7228a5a63958694ade88726fe53829be7，独立454工作树；未合并、推送、部署或修改#443。先完成进程级剖析与72项聚焦回归，再启动本轮**唯一一次**完整远程复验。原fe2eaede2的失败回执保持不可变。

## 结论与边界

正常浏览器PKCE/组织准入、节点use授权、Run、正式队列、远程规划/Worker、标准输入分块与结果附件、合法owner读回的四例连续通过。同一Manager/Worker生命周期，无用例间重启、手动GC或冷恢复。D先前可复现的OOM在本固定四例中未发生；不能由单次通过证明长期泄漏或全部容量问题消失。

本次是工程配置、重试和状态传递验收，**不是未来研究的四臂效果比较**。A/B改变容量以检查参数生效，不能作为同K策略优劣实证。冻结十规则、12/31首信号计划、数据/历史结果及原可插拔策略均不改。固定3897条来源产品/份额成员不是3897个已证独立经济实体，不代表全部公募历史可投母体；本次未新增金融数据或预测证据。

## 真实用例及不变性

| 用例 | Job ID | 结果 |
|---|---|---|
| A默认 | 95979767b0cb4459a0b7cb0424d49e80 | 149精选 / 141基础 / 3607观察 |
| B仅容量fraction .5→.25 | a64b5bc434ed4e168928be8be47f96c3 | 79 / 211 / 3607 |
| C配置修改后重试A | 985c4270842e41e7a420ca185bff9cef | 冻结RunSpec hash与A相同，结果字节相同 |
| D带A上期状态 | 943498bfae2542ea8992a7be6b01518a | 149 / 141 / 3607，3897条previous_pool逐条与A对应 |

四例均succeeded、零订单，qualification_certified/predictive_acceptance仍false。A/C附件SHA256为333d4399ef21200a8ea652eec2414cb27622275f7593d155061d8ac8f6b49439，B为a1c4cbddd02bdf9475536954dc09ce3c18d9b554b341e72e4cdc73c0315c708d，与旧固定结果相同。D与旧D的成员、参数和目标相同，新prior Job来源使source_input_sha256/decision_sha256及完整附件hash自然不同，不伪装字节一致。

真实owner通过标准capability下载四份结果并核hash；沿提交返回的RunSpec引用读回3897行完整输入，重新登录后读回结果成功。另一真实普通owner的Job详情、结果访问、retry及完整RunSpec均404。foreign node/stale attempt/缺少服务token均403，终态input_manifest为409。没有身份桩、eager任务、直接造Job或跳过正常权限。

冷状态恢复独立验证：四条Job原始JobSpec字节hash、原RunSpec hash、owner subject/issuer、冻结远程路由、四份retained input hash及四个结果原字节全部匹配；权威表仍有完整screening_input，没有把metadata投影存回权威。outbox四条sent，原生队列ready/unacked均0。

## 分阶段实测

本轮探针位于测试导出目录，未进入生产模块：只记录数值和Job ID，不替换认证/执行器。以下为正常响应写入器实际发出的**Content-Length**（本通道identity编码），区别于上轮“解析后重新编码”的估算。

| 阶段 | 最大实际响应B |
|---|---:|
| load | 253582 |
| plan | 253582 |
| claim | 253594 |
| terminal | 254927 |
| input_manifest | 569 |
| input_block | 349557 |
| result-file | 36 |

四次plan/claim/terminal均成功；部分阶段计数还包含明确的拒绝访问测试。320次input_block是两种attempt作用域取数，不是重复金融抓取。16MiB控制上限、256KiB分块、128MiB保留输入及现有队列/附件接口未改，未使用20MiB文本依赖通道承载基金原始行。

进程级分配剖析见[读取剖析](fund-screening-manager-read-profile-20261204.md)：单块路径228.68→1.78MiB，四Job列表279.71→4.67MiB；plan/claim完整权威读取约252.6MiB不改。本次Manager数值探针另记录每阶段结束时RSS、进程和cgroup累计高水位，不能把累计值称为某一操作的独立分配峰值。

## 资源、剩余风险与清理

| 容器 | 硬上限MiB | 实测cgroup峰值MiB | CPU上限 |
|---|---:|---:|---:|
| Manager（三个服务进程及tmpfs） | 1536 | 1536.00 | .7 |
| 远程node | 512 | 372.12 | .5 |
| Keycloak | 768 | 700.31 | .5 |
| RabbitMQ | 256 | 152.32 | .3 |

合计硬上限3072MiB/2CPU，镜像无下载/重建，额外磁盘保持1GiB以内。各容器分别峰值之和上界约2760.75MiB，**不是同时刻总峰值**。四个容器oom/oom_kill均0；Manager memory.events.max为47，发生在包含完整owner读回的本轮期间，已经碰到1536MiB上限。此单用户/固定规模通过不能承诺并发、更大样本或生产容量；没有通过提高预算掩盖压力。未使用CouchDB发布，不能给其内存结论。

封存冷状态143.03MiB原始流、6.68MiB gzip，保留原字节及hash。停止所有自有写入进程后再归档，临时恢复目录验证后删除。随后删除本轮四容器、专用网络、秘密文件和可重建源码/deps；回收137.04MiB，保留24.88MiB证据。此前进程剖析副本另回收118.87MiB。原六容器、活跃工作树、固定依赖和用户数据保留，原基金工作台HTTP200；22:30刷新未改。

## 复核入口及移植范围

私有本轮证据：
`/Users/maxdeux/.hermes/workspace/fund_scraper/out/research/traderesearch_acceptance/issue454/20261204_check_168f4625a3`

关键文件：continuous_acceptance.json、cold_authority_verification.json、manager_phase_metrics.jsonl、manager_stage_summary.json、各容器cgroup/inspect、实际HTTP/身份/拒绝回执、源码hash及cleanup.json。剖析包位于同父目录20261204_profile_2c3ccc618e；原冷输入引用与修复前/后独立进程样本可重建。初始manifest里spec_bytes实为SQLite字符数，authority_and_files.json给出真实UTF8字节数，已明确纠正。

72项聚焦回归及新/旧真实packet离线校验通过。离线校验器原先硬编码“D冷恢复”的旧限制文字，本轮改为提示读取各packet自身的连续性/cgroup证据；其功能检查不降低，也不凭此校验器执行或认证Job。正常全量hook仍因缺少vendored NautilusTrader在测试前停止，未下载重型依赖；本地代码提交明确用命令级hook覆盖，不称完整CI通过。

#443只读检查最新d85f0bf33a254ddc54bcad2948627a22f76782c1。可移植切片是queries.py的SQL读取边界和node_service.py的元数据挂钩；保留其新的报告/附件及额外权限检查，不整文件覆盖。当前结果是隔离环境下真实标准Job通过，尚未协同合并或部署。研究路线图对应记录见[路线图与当前实现](fund-screening-roadmap-correspondence-20261204.md)：精选池已有，未来顶部优选、时点资格、实际退出现金及费率版本证据仍需独立推进，不新增评分或实验计划门禁。
