# #454 远程冻结快照执行：局部通过、连续四例阻塞

2026-12-04，Asia/Taipei。从31d02434e继续，在独立工作树fix/issue-454-fund-screening实现2391caf35、89b0d6cec。没有合并、推送、生产部署、金融GET/MCP、交易或改变冻结十规则。#443只读检查点025c73240ee59509e8ca7a378ea2fb98c739a242，未写其工作树。

## 已实现的可移植切片

沿用现有Job/RunSpec权威、节点use授权、RabbitMQ/Celery按目标路由、retained input manifest/input_block、256KiB分块和SHA256校验。没有把基金当Bar、生成假factor、提高16MiB控制响应上限或另建调度器。

新增snapshot_inputs.py将实际screening-source-input.v1冻结输入编码为现有owner配额下的input附件；控制投影保留身份、大小、hash和引用。原始数据库JobSpec/RunSpec不改，节点下载后还原并检查原JobSpec hash，离开attempt作用域后清理副本。128MiB累计输入和256文件限制保持。错误owner、改动的冻结JobSpec、篡改字节均拒绝；删除过的输入不自动重建。

正常Run入口接受真实授权的screening节点。claim重新核对在线部署和冻结快照身份；plan不再再次附带整份RunSpec。历史retry保持原远程路由。默认执行器按实际Job类型延迟导入，修复基金Worker意外依赖期货目录表的问题；期货仍调用原NautilusJobExecutor。上传函数与#443当前实现逐字相同，继续使用统一result-file接口，不增加附件存储。

来源授权仍是明确operator绑定的真实本地provider加已验证owner；此次不宣称已实现通用Bundle跨所有者使用授权。节点本身有独立Keycloak客户端凭证和owner的execution_node/use授权。Worker没有来源目录、Manager数据库或owner/admin秘密的挂载。

## 真实认证、传输与执行

使用新建隔离realm、标准浏览器code+S256 PKCE、实际introspection、组织准入、正常workspace/configuration/Run入口、正式RabbitMQ与远程Worker。没有身份桩、eager任务或直接写入测试Job代替正常提交。测试realm自定义scope导入抑制默认profile/email/basic，按标准OIDC配置补齐后正常登录；没有修改应用鉴权。

最终一遍同一生命周期运行，无四例之间重启或手动GC：

| 用例 | 实际Job | 结果 |
|---|---|---|
| A默认 | 09d507850cd042edad5502804b824de3 | 成功，149 selected / 141 base / 3607 watch |
| B只改容量fraction | 1b6d90c9ca2f401298c4735e7c49b428 | 成功，79 / 211 / 3607 |
| C修改配置后重试A | fd76842184b54e258f371f7d99c86b7a | 成功，冻结RunSpec hash和A一致，结果字节相同 |
| D带A上期池状态 | 963ad1b7adc946789c3d06a20c5713a0 | 规划/claim通过，执行与部分上传发生；Manager OOM，未完成验收 |

A/B/C由合法owner通过正常附件capability读回并校验大小/hash。A/C结果SHA256为333d4399ef21200a8ea652eec2414cb27622275f7593d155061d8ac8f6b49439，B为a1c4cbddd02bdf9475536954dc09ce3c18d9b554b341e72e4cdc73c0315c708d，与此前冻结结果完全相同，3897行、零订单、资格/预测通过标记仍为false。D节点输出归档明确标为uncommitted，不能代替Manager持久化或成功Job。

前一遍真实测试还验证：foreign node及stale attempt均403，无服务token为403，终态input_manifest为409。回执保留在detail_poll_failure/node_negative_receipt.json；不是最终成功四例声明。最终D之后的重新登录owner完整输入读回及other-owner复验未执行到，不能拿上轮本地验收冒充本轮远程通过。

## 控制面容量证据

以下来自最终真实RPC返回值重新编码的紧凑UTF8字节，**不是抓包Content-Length**。实际标准客户端仍按原16MiB读取上限执行。request_bytes按标准客户端相同序列化计算。原对大记录的plan重放下界20–28MB仅是旧基线，不是本轮线上响应。

| 阶段 | 次数 | 最大请求B | 最大响应重编码B |
|---|---:|---:|---:|
| load | 8 | 83 | 245212 |
| plan | 4 | 118704 | 245212 |
| claim | 4 | 98 | 245224 |
| terminal | 3 | 911 | 246419 |
| input_manifest | 8 | 93 | 539 |
| input_block | 320 | 142 | 349554 |
| result-file | 72 | 349719 | 33 |

四次plan/claim与三次terminal有真实回执；没有第四次成功terminal。320次input_block是标准规划/执行作用域各自取数，不是金融数据再次抓取。没有使用run_input_dependencies的20MiB文本通道。

## 资源失败与停止边界

总上限始终3GiB、2逻辑CPU、额外磁盘1GiB，只用已有镜像；容器只读根、有限tmpfs、loopback发布端口。最终分配Manager1536MiB/0.7CPU、node512MiB/0.5CPU、Keycloak768MiB/0.5CPU、Rabbit256MiB/0.3CPU。启动前原六容器约1.6GiB使用，Docker总内存约7.75GiB，主机可用约49GiB；未触碰其生命周期。

先前Manager1152MiB的预演OOM；后续1536MiB完整详情每秒轮询在D再次OOM。最后改用现有轻量列表轮询，A/B/C重现成功，但D仍OOM，故**详情轮询不是充分根因，普通轻量路径也未完成连续四例**。不继续启动新环境或增加预算。Rabbit过低100MiB内部水位曾触发流控，改为160MiB，256MiB容器硬上限未改。

最终node cgroup峰值389615616B（371.6MiB），max/oom/oom_kill均0；Keycloak峰值772796416B，Rabbit210935808B，均未OOM。Manager退出后的cgroup计数/完整峰值不可取，docker inspect明确OOMKilled=true，不能伪造精确峰值。阶段日志记录的是节点在RPC结束时的累计cgroup峰值，不是每个操作单独的分配峰值；未测CouchDB发布，不能给其容量结论。

下一步最小调查应在相同预算内单独剖析Manager普通列表、权威JobSpec反序列化、retained分块读取与JSON编码的生命周期，尤其每块都加载完整JobSpec的路径。只改变列表轮询已反证不足；当前证据尚不能认定某一处为唯一根因，也不能断言任何3GiB分配均不可行。不要通过增加响应上限、复制数据库到Worker或省略鉴权绕开。

## 验证、交接与清理

最终68项聚焦回归通过，包括真实HTTP但身份桩明确标记的transport测试、快照篡改/owner/hash反例、策略/schema/提交及路由测试。另跑的旧worker/planning扩展组合存在缺少verified owner的旧fixture失败，保留原失败和显式兼容fixture结果；未放宽生产授权。正常pre-commit选择全量后因vendor/nautilus_trader缺失在测试前停止；未下载重建，以命令级hooksPath覆盖提交代码，不能称全量CI通过。

移植只包含snapshot_inputs新模块和上述小挂钩。#443已经迁移研究模块及报告协作，research_jobs挂钩应落到server/modules/research/research_jobs.py，保留它较新的统一附件/权限实现，不整文件覆盖、不携带独立配置或队列。接口可移植不代表已合并或部署。

私有证据目录（不进Git）：
`/Users/maxdeux/.hermes/workspace/fund_scraper/out/research/traderesearch_acceptance/issue454/20261204_remote_f948c0ed08`

包括两次失败预演、真实A/B/C/D阶段日志、结果原字节、源文件hash、节点拒绝回执、资源限制、OOM inspect、不可当成功结果的节点归档及清理回执。已删除本轮4个容器、专用网络、临时源码/deps和测试秘密，回收约138.98MiB文件分配；保留27.78MiB审计材料。原六容器、所有活跃工作树/固定依赖、用户数据保留；原基金工作台HTTP200。本轮以明确的Manager内存阻塞结束，未完成远程连续四例，等待后续聚焦优化与独立集成。
