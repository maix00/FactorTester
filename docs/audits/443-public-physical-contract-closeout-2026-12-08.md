# #443 — 公网物理合约 Job 与中央读回验收（2026-12-08）

## 已完成的阶段

公网实际运行 `6eb489272d1d986f5f9b0e6d188574d1d5e278a6`，镜像
`sha256:96e7e25041533cae760c08ccedccf6be01ed04b5dee91df180d42cc163c4feea`。
正常 Keycloak 用户经 Manager 提交 Run `957aacc802544a9893c455afd86ae1a7`；
Job `6a3bd8a36f954a2ebbb3b9b494f75531` 在台北时间 12:19:09–12:19:14 成功。
同一冻结 RunSpec `a3b172f4a34bf739163841edaf8ec070d88c7b4e59fe5058f1954a8a3d97f128`
经专用 AMQP 队列、现有 worker 与 Data I/O 完成 **562 Bar、2 订单/2 成交、270 因子行**。
计算为 Alpha/Nautilus Rust 预计算路径，逐 Bar Python 因子回调为 0，输入传输为 shared。
没有实盘订单或新节点注册。

6 个 Job 附件通过正常所有者 API 与 7997 能力下载，字节数及 SHA-256 全部匹配。
随后独立调用 `/api/job-test-reports/report:<job>:1` 及其四个 attachment GET：
正常转发用户身份、Keycloak resource read 授权、CouchDB 文档/实际附件读取均通过。
Couch transport revision 为 `5-3ca67c82b725c12d47dd80099ec2e156`；正文 metadata 哈希、
不可变逻辑名→内容名映射及四个实际附件哈希一致。没有借用数据库或 worker 文件读取权限。
因子值、订单/成交语义及净值同时与本机两 Rust 模式、同镜像 Linux 隔离回放相等。
完整[机器回执](443-public-physical-contract-closeout-2026-12-08.json)保留各阶段边界。

## 第三轮失败与配置修复

部署前的本机完整回放通过，但并未证明公网多进程共享缓存配置正确。
第三轮 Job `f73a50ec949d4ed791835b56cb7f37eb` 被既有一致性检查正确拒绝：
Manager 与节点都挂载 `/data/state/shared-columnar`，Manager 的政策为 512MiB/64MiB/4 slots，
worker、Data I/O 及其子进程的配置却为 128MiB/32MiB/**2 slots**。
这不是因子数学、未来信息或撮合算法修正；也没有通过关闭检查解决。
失败 Job 保留，确认无活跃 Job、队列为空后停止中央投递器。

先用**同一个已发布镜像**、真实价格与同一冻结配置做 Linux 隔离验收：正常 catalog
subprocess、独立 Data I/O 服务及 shared FD 输入，1GiB hard memory/无 swap、1 CPU、只读根、
无网络、无凭据、无注册。首次夹具缺少 source_data_dirs，第二次夹具把 socket 文件存在误当作
握手就绪，原失败回执保留；纠正的是隔离夹具，未反复变更生产镜像。
4-slot 验证单列保留，最终还按实际节点 **2 slots** 完整验证：3.117 秒、cgroup 峰值
938,065,920B（894.61MiB）、无 OOM，输出与 Mac catalog 路径的因子/订单/成交/净值及
market-input digest 全部一致。OS 页缓存未清空；单样本不代表冷启动或 p95。

据此仅将既有节点的缓存 bind 改为
`/data/traderesearch-node-cache/remote-main-compute-128m32m-c2-v1`。
worker、Data I/O、目录子进程共享该独立池，原 128/32MiB、2-slot、256-entry 政策完全保留。
Manager 的原缓存与政策哈希不变，没有删除其在用缓存、增加配额或改变身份/ACL/网络。
渲染配置除这一个 bind 外相等；实际 HostConfig 同样语义相等（Docker Binds 列表顺序不作为
策略变化，成员/唯一目标及其余字段严格相等）。预检与正常回退记录保留。
节点重建后工厂检查、worker ready、持续就绪均通过，再恢复现有中央投递器并新建成功 Run；
没有把失败 Job 静默改成成功。

## 发布、资源与历史

- `860735e3d` 修复物理合约信号身份；`4597b762a` 保留由 receipt 证明的最后 1ns 发布微步
  中的原生期末净值快照；本机原始审计见[前一阶段](443-physical-contract-replay-2026-12-08.md)。
- 正常任务分支 push：1183 passed / 8 既有 skipped；feat/main 集成 push 各 906 passed / 8 skipped。
  无 hooks 绕过。共享 checkout 缺少 Alpha 扩展的首次收集失败，复用相同固定源码、同哈希原生文件
  后正常重跑；没有重新构建 wheel。
- 本次增量镜像：4.507 秒、29,970,432B 组装峰值、218,726B patch/222,327B 新增层；39 层复用，
  wheel/dependency/native build 都为 0。普通全量构建仍坚持 15GiB 门槛，本次只走已验证的有界增量路径。
- 标准发布健康及 PostgreSQL 备份恢复校验通过（11 tables），没有数据迁移/删除；CouchDB/身份服务未重启。
- 实际 worker 峰值 **1,039,278,080B（约 991MiB）/1GiB**，Data I/O 峰值 65,626,112B/512MiB，
  投递器 33,468,416B/256MiB；无 OOM、无 restart，队列空且专用 consumer=1。
  worker/Data I/O 原有可写根配置保持原状；隔离候选使用只读根，未将两者混称。
- 原 449 个历史 Job ref 集合 SHA-256 仍为
  `72222d91af624600e0810d377b711a2546b3c345c2319c3432227e22a8c906f0`。
  Manager 当前共 454 个，额外 5 个为本轮已识别的 4 失败/1 成功验收 Job；5 页完整读取。
  旧 Job `b9f55303ad454ccc85df3de83cb114ef` 的 246B 附件仍为
  `26c499846e9e7389937bdaa48a8cff0f3e77141d4fc5ed402c296eebd73ee213`。
  常规列表可能触发懒投影，未称为纯数据库只读。

## 清理与剩余边界

#455 图表候选已同时在 origin/feat 和 origin/main，Claim 已 Released、没有活动文件句柄。
先封存 12 份日志，清理其 ignored Python/pytest/依赖缓存，再 deinit 子模块并移除 checkout 与
本地分支；Git 对含子模块 worktree 要求结构性 force，当时已无未提交或 ignored 内容。
root/main 的独立子模块对象保留，恢复共享 submodule init 登记；未动 #454 或其他工作区。
已删除无容器引用的本轮两个 Linux fixture 派生缓存内容（1,957,888B allocated），
保留输入、脚本、成功/失败回执和可复现空目录。数据库、真实行情、必要镜像/回滚、
Manager 在用缓存与 #443 有用的 2.54GiB 编译缓存保留。

私有输入/输出、脚本与原始回执封存于 `.artifacts/acceptance/443-public-physical-replay-pass-20261208/`；
本机与 Linux 先前成功/失败原件各自保留，未用分立测试冒充正式队列链。
本轮隔离 CLI 刷新凭据已正常向 Keycloak 撤销，凭据文件和私有临时目录删除；浏览器会话/共享 Keychain 未变。
本轮仅证明 2024-01-03 09:35–09:45 的功能链：使用当前 20261013 规格与明确 3.5 CNY/手假设，
**不证明 2024 PIT 费率/保证金、完整 T/TL 换月、长窗口内存或实盘交易**。
净值只有真实期末一点，不补造期初点或宣称充分收益/回撤统计；worker 接近上限，不能将此结果
外推至长窗口。#443 原迁移/长窗口与后续界面、基金及客户端目标仍继续。
