# Screening-only 策略家族：独立本地集成验收（Issue #454）

基线：fetch 后的 `origin/feat` / `68a9b142085ac96c65203084b1dcd5583fc27c62`，第二次 fetch 未变化。独立分支 `fix/issue-454-fund-screening`，独立 worktree `.workspace/issues/454-fund-screening`。不在 Issue443 或共享 feat 写入、不合并、不推送、不部署、不交易、不采集金融来源。原来源 v16、冻结十规则及真实原始文件均未修改。

## 已实际接通的路径

现有策略目录 `/api/strategy-library/factor-strategies`（兼容名称）同时投影新的 `research-screening:source-pools` 家族。它的 `execution=screening_only`，没有假因子、假产品组或假 Bar。前端复用现有 `useStrategyEditor`、`strategySchema`、RJSF 表单和配置保存方式；新的 binding_path 指向 `analyses.screening.strategy_bindings`，不创建空 backtest。分类、入池、出池、观察、恢复、排名、容量各组使用后端生成的字段 schema。

普通已保存 ResearchConfiguration → `/api/runs` (`analyses=["screening"]`) → canonical frozen `strategy_plan` 与 RunSpec v4 → 现有默认 planner → 默认 JobExecutorRouter/ProcessRunnerExecutor 适配 → JobRepository → 标准名 `result` 的 JSON 核心附件 → 现有 ResultView/TRDataTable。完整成员不塞入列表摘要；摘要小于 4KB，完整结果约 3.7MB，附件有内容哈希、所属 Job 和现有所有者读取边界。未另建计划、调度、配置或池引擎。

来源端既有 `src/core/selection/{pools,contracts}.py` 和 `screening/pool_runtime.py` 由明确白名单哈希绑定，连同原有 checksum adapter 最小源码封入 RunSpec；隔离子进程只运行这些已安装版本，禁网络连接，30秒超时，无交易接口。旧 Run 重试不读取 provider 的 latest、当前配置或目录默认版本。新组件或实现须注册新 revision，不能更改旧版本含义。

## 真实来源与决定

- 来源产品快照 `fund-product:48bcd86f688871c3e742`，候选 `fafaf34773596139`，Bundle `975d596e0736b14d3aba`；manifest、字段语义、源码和源文件校验信息进入冻结输入。
- 3897 条份额记录，当前同类可比 290；默认相对表现排名、事件观察、`ceil_fraction=0.5` 与来源独立工作台逐份额池状态及 target_products 完全一致：基础141、精选149、观察3607、剔除0。
- 真实 React 表单改 `capacity__fraction` 为0.25，导出的配置经普通配置保存/准备与默认 Job 执行后，基础211、精选79、观察3607、剔除0。此为接线验收，不是调参选择或有效性改善证据。
- 另一技术替换：排名 `relative.v1→drawdown.v1`、观察 `operational-events.v1→data-only.v1`，状态数量不变、精选成员改变；原冻结输入重放仍完全一致。不把这一替换解释成新预测研究。
- 原十规则及本源的四臂研究不改。当前负筛仍为“不经验剔除”对照，资格/公开钟/实际费用未证；所有结果 `predictive_acceptance=false`、`qualification_certified=false`、`orders=[]`，无实际持仓输入。

源码与策略参数分离；上期池状态可通过同所有者成功 screening Job 的 `previous_job_id` 引用，从已校验 result 附件冻结，不作为业务参数或真实持仓。旧成员在新快照缺席另列 unknown，不自动认定失格。观察/恢复回调及真实事件时钟仍由来源已有协议决定；目前完整事件覆盖未知。

## 已测与未测边界

已运行：8项真实来源/策略测试，包括普通保存配置、正常 `/api/runs` HTTP入口（202）、默认 planner/executor 持久读回、附件哈希、非法跨组件参数拒绝、旧 revision 与源目录变动后的冻结重试、来源所有者/捕获时钟拒绝、组件替换及前态独立。HTTP与Job身份使用明确隔离测试主体；不是实际 Keycloak 登录、AMQP、跨机器/中央附件授权或生产部署验收。

浏览器实际加载现有编辑器组件与真实持久 Job 结果，桌面1440×1000/移动390×844，8个参数分组、修改参数、无虚构依赖、ResultView 成员分页、零 page error。Browser plugin not available，使用既有 Playwright 和已安装 Chrome。此为隔离真实组件验收，不是运行中的生产 JobDetail 全页验收。初测发现并修复了无因子表单的额外产品组字段和 `Object.values(undefined)`；未对原基金数据做转换。

扩展回归139项通过（含 `npm run check` 对实际前端全量类型/单测检查）。原基线三个旧 Job 测试及一个既有路由夹具缺主体/资源授权上下文，直接运行会按现有 Keycloak 规则失败；本轮没有放松生产身份代码，也未修改 Issue443 正在大幅改动的原测试文件。使用显式 opt-in 插件 `tests.server.screening_identity_fixture`，仅对三个合成 Job 填充测试 issuer/subject，并对该路由夹具提供明确的测试身份/资源授权响应；正式授权测试和其他测试不变。这是测试夹具兼容，不是登录证据。平台整合已修复的上游夹具后可移除该插件。

## 复现与输入安装

本机最小来源绑定由运行者显式提供：

```sh
export TR_SCREENING_PROVIDER_ROOT=/Users/maxdeux/.hermes/workspace/fund_scraper
export TR_SCREENING_PROVIDER_OWNER=local-research
```

配置只能传 `fund-product:<不可变版本>`，不能指定任意文件路径；不匹配来源所有者或来源捕获时点不早于决策时点会拒绝。真实公开/可得钟未知仍未知，不借观察捕获时钟回填历史资格。当前适配仅支持本机显式来源安装、份额研究和一个实例/Job；远程 execution_selection 明确拒绝，不冒称 ADR188 跨设备安装已经完成。

测试使用仓库指定 GTHT。该环境的 editable Alpha 指向另一个工作树且与当前基线不符；本轮从本 worktree 固定 submodule `78008d830a1e54aef4cdee06507fa3b3a0101586` 构建 wheel，解包至 `.artifacts/screening-deps`，通过 PYTHONPATH 使用，未改共享 GTHT 的安装或另一工作树。若本机 GTHT 已匹配则无需该隔离依赖覆盖。

```sh
export PYTHONPATH="$PWD/.artifacts/screening-deps:$PWD"
export PYTEST_ADDOPTS='-p tests.server.screening_identity_fixture'
./scripts/test.sh tests/server/test_screening_strategy.py tests/server/test_job_dispatch_executors.py tests/server/test_strategy_plans.py tests/server/test_strategy_family_catalog.py tests/server/test_strategy_library.py tests/server/test_research_job_lifecycle.py tests/server/test_research_run_sample_use.py tests/server/test_research_configuration_factor_identity.py tests/server/test_job_dispatch_planning.py tests/scripts/test_select_affected_tests.py tests/release/test_configuration_editor_frontend.py
```

前端依赖复用本机已有 `Codes/web/app/node_modules` 的只读目标（任务目录临时 symlink），没有重新安装。浏览器脚本使用既有包含 Playwright 的解释器：

```sh
python -m tests.benchmarks.verify_screening_editor \
  --result .artifacts/screening-acceptance-final/test_real_default_worker_job_a0/readable-result.json \
  --output .artifacts/screening-browser-final
```

实际回执/数据仅放 `.artifacts/`：`screening-acceptance-final.log`、`screening-regression-final.log`、`screening-browser-final/{qa.json,desktop.png,mobile.png,job-members.png,edited_configuration.json}`；原始财务数据、SQLite、结果 JSON、构建包不入 Git。test fixture 私有原件不在其他设备时明确 skip，纯 schema 测试仍可运行；不能把 skip 算作真实数据验收。

## 后续协同合并

优先合入新 `screening_strategy_*` 模块与匹配测试；共同编辑点是默认 executor/router/planner、research_jobs、research_configurations、策略目录路由、strategies.ts/strategy-editor.tsx 和测试选择器。Issue443 仍在活动修改，不自动吸收其未发布改动，也不覆盖其工作区；整合者按最新基线逐个审查这些小型挂接。

后续仍需授权集成、正式节点来源/所有者安装配置、实际身份/队列/中央附件与 JobDetail 全页验收，才能发布。分类/筛选机制可插拔不等于任意用户代码可执行；目前只安装已列版本。经理/风格事件、历史身份/费用完整性及真正前瞻标签仍是数据/研究限制，不能用这次软件接入证明预测有效。无需为普通本地策略创建 TrialPlan。

后续：见[通用附件链最小移植](fund-screening-generic-artifact-port.md)。旧版本验收证据保留；本分支已移除筛选专用二次writer，真实队列仍暂停。
