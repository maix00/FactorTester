# #454 Manager大输入读取的有界进程剖析

2026-12-04，Asia/Taipei；接续fe2eaede2。先重放既有真实回执，不先启动容器链。诊断范围为普通Job权威进程的读取/解码阶段，不能当作完整Manager多进程RSS或OOM根因的完全复现。

## 可重现输入与方法

复制已验收本地四例的phase2/cold-state.tar.gz（SHA256 908dedc73d3c882186446b231d815bad235da0723f270ec169348f53061b69aa），原件不改。四个真实JobSpec UTF8字节数为9,559,517 / 9,559,521 / 9,559,517 / 13,717,013B（早期prepare里的spec_bytes其实为SQLite字符数，见authority_and_files.json的字节核对）。只在临时数据库副本中将D状态切换为planning/queued以测量原plan/claim方法；四条原始JobSpec字节hash、JobSpec hash及RunSpec hash均不改。没有新建金融样本或通过合成身份声称鉴权已验收。

`scripts/test/profile_screening_job_reads.py`使用GTHT Python3.14、原固定alpha覆盖依赖；每阶段独立子进程，3次tracemalloc分配样本。输入/模块预热和文件准备在计时外；块体为真实序列化输入的256KiB前缀。另各12次关闭tracemalloc测RSS，避免把追踪器自身的内存保留误当作应用缓存。

三个预先列出的假设：重复JobSpec解码、列表先读取全部大字段后裁剪、WAL/附件/响应对象生命周期。原完整详情轮询和轻量轮询都已失败；不再把轮询频率当充分根因。

## 分阶段结果

| 阶段 | 修复前Python分配峰值MiB | 修复后MiB | 原始大输入进入Python解码次数/次 |
|---|---:|---:|---:|
| D读取及单块编码 | 228.68 | 1.78 | 1 → 0 |
| 四Job普通列表 | 279.71 | 4.67 | 4 → 0 |
| plan返回完整权威记录 | 252.76 | 252.76 | 1，不改 |
| claim返回完整权威记录 | 252.64 | 252.63 | 1，不改 |

这里的峰值是被测调用的Python分配，不是RSS增量。绑定字段SQL原型0.18MiB只是原型；实际metadata路径仍重建其他Job元数据，因此采用1.78MiB实测值。

关闭追踪器后12次单块读取，旧路径返回时RSS223.56→248.89MiB，新路径207.78→213.73MiB；列表旧路径346.28→371.53MiB，新路径246.86→260.39MiB。弱引用检查确认单条返回JobRecord释放，不能因此断言所有Manager缓存都没有泄漏，也不能把RSS保留全归因于强引用。

副本文件总计约85.99MiB；读取阶段未新增附件，plan/claim只写此副本。旧真实远程A/B/C各有9,436,397B冻结输入附件，说明文件页/tmpfs亦占cgroup预算；该开销不因减少Python解码而消失。退出后丢失的旧Manager cgroup不能从本次Mac RSS反推。

## 最小修复与不变项

- 新增require_node_metadata：从同一SQLite权威行读取节点/Manager绑定、owner/subject/issuer、attempt、状态、路由等。元数据记录显式标记为partial，禁止投影为可执行完整Job。没有新增数据权威或缓存。
- input_manifest/input_block、cancel/heartbeat/progress、result-file仍执行同一认证节点、Manager、attempt、路由和活跃状态检查，只是不再为每块解码完整screening_input。
- list_with_metadata在SQL读取边界移除screening大输入并返回原引用标记，之后才进入Python。列表owner筛选、顺序、分页、summary及其他类别inline合同不变；旧损坏JSON保持可查看并拒绝授权节点。
- load、plan、claim、terminal、owner完整读取及历史retry仍从原权威输入读取。没有改变冻结hash、数据结果、16MiB控制上限、128MiB输入预算、256KiB分块或权限规则。

先以新的红测确认“列表仍把bulk送进Python”和“缺少metadata查询”；修复后验证owner/attempt、partial不能执行、损坏旧记录和非screening兼容，以及实际HTTP传输fixture。正常pre-commit的完整依赖边界仍需如实报告，不能把聚焦回归冒充全量CI。

## 下一步与移植

上述分配差异和回归通过支持**一次**完整远程复验；仍保持3GiB/2CPU/1GiB总预算、已有镜像、原真实来源/策略，增加仅记录数值的Manager阶段RSS/cgroup探针，不改鉴权或结果。若D仍失败，保留准确阻塞，不以本地分配改善宣称连续运行通过。

#443只需移植queries读取边界和ExecutionNodeService元数据挂钩；不覆盖其新版报告/附件链。路线图差异另存fund-screening-roadmap-correspondence-20261204.md：已有真实精选池，未证的是未来顶部优选及费后增量，不照搬0–100权重或静默改250/252协议口径。

后续一次真实远程复验已完成：四例连续通过、无OOM，Manager仍有47次memory.events.max，详见[完整远程验收](fund-screening-remote-four-case-acceptance-20261204.md)。这是固定规模的局部修复验证，不是全局容量或预测证据。
