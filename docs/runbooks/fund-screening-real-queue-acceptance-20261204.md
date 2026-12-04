# #454 真实身份、队列与筛选结果验收

2026-12-04，Asia/Taipei。**四个功能用例及反向权限检查已在隔离本机环境实际执行；未合并、未推送、未部署。** 原先139/135项夹具测试没有被重新标为真实认证证据。本次没有金融GET、MCP调用、镜像下载、生产身份复用或订单。

## 实际结果

固定来源 `fund-product:48bcd86f688871c3e742`，候选版本 `fafaf34773596139`，Bundle `975d596e0736b14d3aba`。这是3897份额的已观察快照，290份额进入源快照的条件比较；不是3897个独立基金组合，不证明历史资格、当前数据新鲜度或预测有效。源捕获时点为2026-12-04 08:10:04.620013 +08；各基金真实净值日期仍取原记录，未补取新净值。

| 用例 | 真实Job | 精选 / 基础 / 观察 / 剔除 | 核查 |
|---|---|---|---|
| A 默认参数 | `d5c0fc126f8443098835c550c41553c9` | 149 / 141 / 3607 / 0 | 正常策略目录schema、工作空间配置、Run提交、真实planner和Worker；成员集合与源独立结果逐份额一致 |
| B 单参数修改 | `bee25d2c79904e0cbfb3b984f754f824` | 79 / 211 / 3607 / 0 | 同一决策时点、同一输入hash，仅capacity__fraction从0.5改0.25 |
| C 历史重试 | `76adbd9cb88e4e8f84573c704289cb73` | 149 / 141 / 3607 / 0 | B及D配置保存后，正常retry A；RunSpec hash和完整结果字节仍与A一致 |
| D 上期池状态 | `210ea5bc53e54a7ba44bca16fc0ff240` | 149 / 141 / 3607 / 0 | 更晚实际决策时点、previous_job_id=A；3897条previous_pool逐条一致；不解释为持仓 |

A/C附件SHA256均为 `333d4399ef21200a8ea652eec2414cb27622275f7593d155061d8ac8f6b49439`；B为 `a1c4cbddd02bdf9475536954dc09ce3c18d9b554b341e72e4cdc73c0315c708d`；D为 `ad3fe68fa479fb363957509338a161bd25e9c3a2e3b27ffaa65957444c478546`。每份附件均经正常短期capability和18597数据通道下载，比对长度与hash。所有结果 orders=[]、orders_emitted=false、execution_status=not_executed、qualification_certified=false、predictive_acceptance=false。

使用新建隔离Keycloak域的普通账户，经浏览器Authorization Code + S256 PKCE、真实introspection及组织/Manager绑定登录；未启用password grant。专用管理service account只用于配置该测试域。第二个独立浏览器上下文重新登录同一合法owner后读回A/D。另一个普通账户读取筛选详情、获取result下载资格、重试均为404。原始token、密码和capability不属于交付合同。

## 真实测试发现并修复的接线问题

1. **空节点启动失败。** 没有期货产品时，日夜盘Category空值空间抛错，连基金节点都无法启动。复用现有“未知”类别语义，实际产品集合保持空；未填造期货或假factor。
2. **Job错误指向80端口。** Manager内Flask控制上下文缺少真实执行端口。screening仅从Manager已发布且在运行的本地服务解析端口，缺服务返回503，不接受客户端任意端口。
3. **排队但不投递。** 基线outbox仅接纳backtest。将screening接入同一事务outbox和普通Celery执行器，没有另建队列体系。
4. **retry失去真实身份。** 旧服务写代理只传principal，兄弟服务无法为新Job核验owner。仅向本机已批准服务转发实际用户bearer，由服务独立验证；不向联邦Manager转发。对照测试覆盖local/remote。
5. **详情暴露冻结输入。** 原require_job_detail允许普通gateway宽范围读取，另一个真实账户曾读到screening的job_spec。screening详情现要求被授权委托的owner一致，匿名公共详情也不能读取该私有输入；保留其他Job类型原行为。修复前后回执均保存，真实三个反向端点现均404。

此外修正了本次隔离环境的两个配置错误：给Celery复用本机已有纯Python依赖，和将API/Worker结果根与Manager原有data_root/job-results对齐。两者均不添加生产配置系统。wcwidth仅使用其原生支持的Python fallback，未把Mac扩展复制进Linux。

## 资源与失败不能省略

复用本机既有三个镜像，根文件系统只读，运行数据放有上限的tmpfs，日志有上限，端口只发布127.0.0.1。最终限制合计3GiB/2逻辑CPU：runtime1664MiB/0.9CPU、Keycloak1024MiB/0.8CPU、RabbitMQ384MiB/0.3CPU。新增磁盘始终在1GiB预算内，详见资源与清理回执。

**连续运行至D曾使1536MiB runtime OOM，Manager被终止。** 未把这个失败隐藏为通过，也未提高总量上限。D随后使用干净进程和冷恢复A/B状态单独执行；最终进程无OOM。D和最终retry C的结果持久到同一个新数据库，最终盘点4个succeeded Job、4条sent outbox，broker无ready/unacknowledged消息。A/B跨容器冷恢复后的附件hash不变，最终四例冷状态另行封存。该验证不等于长期服务、生产磁盘持久性或3GiB容量认证。

普通POST /api/runs响应会重复包含大段冻结输入：D本轮响应约106.9MB。这是持续运行前应优先处理的容量问题，不能因分段验收成功就忽略。没有擅自改变正常Run响应合同。

## 复核与产物

机器/原始回执在本机私有目录：

`/Users/maxdeux/.hermes/workspace/fund_scraper/out/research/traderesearch_acceptance/issue454/20261204_9dcc08ac73/`

其中acceptance_receipt.json、job_A/B/C/D.json、full_result_A/B/C/D.json、artifacts_A/B/C/D.json、negative_policy_receipt.json、executed_source_files.json、resource_limits.json、final_resource_metrics.json、final_persistence_inventory.json、final_broker_queue.json和冷备份回执可相互核对。保留失败与早期retry，和最终用例区分；原始基金数据和旧冻结产物没有回写。临时身份secret、realm导入文件和broker密码配置不进入交付包。

```sh
python3 scripts/test/verify_screening_real_receipts.py \
  /Users/maxdeux/.hermes/workspace/fund_scraper/out/research/traderesearch_acceptance/issue454/20261204_9dcc08ac73
```

运行来源为0f2577652源码导出，加本次六个生产文件修复；实际执行文件hash逐一与最终工作树比对一致。没有伪造Git HEAD：实际Job的backend_revision_unattested状态仍保留。

最终主回归71项、相邻模块41项通过，共112项；命令及原始日志在本工作树.artifacts/screening-real-*.log。主回归含Manager transport；空产品冷导入、真实端口选择、outbox幂等、只向本机传bearer、owner/public详情隔离均有回归。源码已提交为3063b77d6，六个实际执行生产文件与该提交逐字节一致。

完整提交钩子选择了全量测试，但在“缺少vendored NautilusTrader子模块”处失败，尚未运行全量套件。遵守本轮不下载/不重建重型依赖预算，仅以已实际完成的聚焦测试和真实队列证据创建本地提交，未声称完整钩子通过。合并验收仍需完整依赖环境。

安全检查点清理了本轮三个容器、专用网络、临时身份/secret和源码/纯依赖导出；六个原有容器未变。冷备份做无损gzip并校验解压后的原SHA，重复结果按相同hash共享字节，保留逻辑证据路径。文件占用实测减少408.11MiB，证据包约493.12MiB；Docker空间不估算。活动#454工作树、固定依赖缓存、原始基金数据、其他会话文件均保留。本机原基金工作台仍为HTTP200。

## 和#443的合并边界及停止点

只读核对#443，不修改、不合并其工作树。将require_job_detail修复移植到新版server/modules/research/job_api/support.py；outbox需保留新版已有Job kinds；沿用新版通用附件sink；Manager端口绑定与本机bearer委托是小范围挂接，不能覆盖整文件。基金源代码、分类/策略插件revision和原冻结10规则不变。

仍未验收：通用Bundle安装/use-grant链（本轮是明确operator-bound本地来源）、规范发布的backend attestation、publisher-confirm配置、完整依赖全量测试、生产资源和持久存储。实际broker投递与消费不冒充publisher-confirm认证。本轮工作树和测试身份不注册生产；原前瞻首信号仍为2026-12-31，未来标签未成熟，不以此次回放替代。
