# YF 智能财经百晓生 · 交付验收清单

| 项 | 值 |
|---|---|
| 文档版本 | v1.0（T8 交付物） |
| 验收日期 | **2026-12-10**（所有「今日实跑」的命令与输出均在这一天产生） |
| 验收范围 | 团队任务 t1—t11（11 个任务）+ t12—t17（后加 6 个任务，见 §3） |
| 自查框架 | `skill: site-launch-checklist`（按其「上线闸门 + 逐项验证 + 阻断项/建议项/可选」的结构改造；本项目为**本地私有工具**，不适用的 phase 一律标注跳过理由，见 §0） |
| 证据口径 | 文件路径为绝对路径；行号为文档内实际行号；命令输出为当日实跑摘录，**未实跑过的命令不写入** |

---

## 0. 上线清单的适用性对照（先说我跳过了什么，以及为什么）

`site-launch-checklist` 面向公网站点。本项目是**本地运行的私有工具**：无域名、无托管、无外部用户、无分析埋点需求。它的**方法**（闸门 → 逐项验证 → 分档结论）可用，**内容**大部分不适用。逐 phase 交代：

| Phase | 内容 | 本项目 | 理由 |
|---|---|---|---|
| **0** Launch Readiness Gate（SLC 三问） | 采用 | 见 §0.1 |
| 1 Domain & Infrastructure（Cloudflare/DNS/TLS/备份） | **跳过** | 本地工具无域名与托管；备份等价物是 `data\` + `output\` 的 git 跟踪与人工拷贝策略（当前未做自动备份，见 §4 D11） |
| 2 Analytics & Observability（GA4/PostHog/GSC/Ahrefs） | **跳过** | 无外部用户、无网络暴露。等价物是 `output\{date}\run-log.json` 与 `collect_check` 的源健康表 |
| 3 Legal & Compliance（FR/GDPR/CNIL） | **部分采用** | 不涉外，但**境内金融内容合规必须做**：免责声明唯一事实来源、禁语、`compliance_lint` 闸门（t10） |
| 4 Security（CSP/HSTS/headers/泄漏扫描） | **部分采用** | 无公网 Web，HTTP 头无意义。等价项：仅绑 `127.0.0.1`、凭证不落盘、源域名白名单、`config\legal` 与 `config\rules` 只读 |
| 5 SEO & GEO | **跳过** | 无站点 |
| 6 Open Graph & Social Preview | **跳过** | 无公开分享页 |
| 7 Favicons & Web Manifest | **跳过** | 同上 |
| 8 Quality Gates（Lighthouse/CWV/a11y） | **部分采用** | 用 t4 的 15 张三档全页截图 + 横向溢出 15/15 为 0 + lint/inspect 替代 Lighthouse；无 CWV 概念 |
| 9 Ecosystem cross-linking | **跳过** | 无生态站 |
| 10 Weekly SEO agent | **跳过** | 无 SEO；等价物是 `scripts\weekly_review.py` |
| 11—13 Directories / Product Hunt / Reviews | **跳过** | 未商业化（阶段三才需要） |
| 14 Post-launch momentum | **跳过** | 未发布；路线见 `docs\roadmap.md` |
| Copywriting voice + humanizer | **采用** | 等价物：`docs\compliance-copy.md` 的措辞纪律 + t6 的 8 类 AI 腔扫描 |

### 0.1 Phase 0 的 SLC 三问（本项目版）

| 问 | 答 | 依据 |
|---|---|---|
| **Simple**：只做一件清晰的事？ | 是——「按交易日节拍自动产出四份可发布报告」 | 四时段 × 五专区矩阵，`docs\PRD.md:114` |
| **Lovable**：目标用户会主动选它，而不只是忍受？ | 有条件成立——盘前 3 分钟拿到主线与失效条件；但**离线产物不可对外**，离线状态下不成立 | `README.md` §9、`output\2026-12-09\*.md` 的 subtitle 已前置「离线自检数据，不可对外」 |
| **Complete**：作为一个整体体验没有明显窟窿？ | 基本成立——20/20 栏目位齐全、双闸门放行、Web 五专区全落位；但契约 v1.1 未合并、回测样本为 0 天（见 §4） | `output\2026-12-10\run-log.json`：valid_required 14/14、rendered 18 / folded 2 / failed 0 |

**结论**：SLC 门槛在「联网模式」下通过；「离线模式」刻意不通过（这是设计，不是缺陷）。

---

## 1. 今日实跑证据（2026-12-10）

| # | 命令 | 退出码 | 关键输出（摘录） |
|---|---|---|---|
| 1 | `python scripts\collect_check.py` | **0** | 首行 `YF 数据采集层健康检查  v1.0.0   2026-12-10T04:50:42+08:00`；`quote ok 61823ms 5582 备源`；末行 `汇总：ok=12 degraded=0 failed=0 disabled=1` |
| 2 | `python scripts\collect_check.py --offline` | **0** | `offline=True trade_date=2026-12-09`；`汇总：ok=0 degraded=13 failed=0 disabled=1`；验收专项三行全 `[PASS]`（涨停池 vol_ratio 53/53、龙虎榜 59/59 含营业部+席位净额、fixture 降级 13/14） |
| 3 | `python scripts\run_day.py --date 2026-12-09 --offline` | **0** | 首行 `run_day  date=2026-12-09  offline=True  stages=['premarket','scan','midday','evening','linkage']  用时 9749ms`；`栏目位：共 20｜必出 14｜有效必出 14｜rendered 18｜folded 2｜failed 0`；`闸门 template_check: exit=0`、`compliance_lint: exit=0` |
| 4 | `python -m http.server 8788 --bind 127.0.0.1 -d web` | — | `GET /index.html -> HTTP 200 bytes=5016`；`GET /data/dashboard.json -> HTTP 200 bytes=2227520`；`GET /app.js -> HTTP 200 bytes=84741` |
| 5 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -NoServer` | **0** | 96 行输出；四份产物齐全（38 / 36.4 / 20.6 / 47.8 KB） |
| 6 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1` | **0** | `✓ Web 已启动（PID 16404），首页 200`（验证后已 Stop-Process） |

> 说明：`pwsh`（PowerShell 7）在本机**未安装**，实际壳是 `Windows PowerShell 5.1`。`scripts\demo.ps1` 已按 5.1 写成 **UTF-8 with BOM**（5.1 读无 BOM 的 UTF-8 会按 ANSI 解析导致中文乱码与语法错误——本次实测踩到并已修正）。

---

## 2. 11 个任务逐条验收

### t1 产品与投研规格

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| PRD：画像/五专区/四时段 DAG/指标 | `docs\PRD.md` 27 KB | `PRD.md:114`「## 3. 核心产品承诺：四时段 × 五专区矩阵」；五专区各 6 栏目表 | ✅ |
| 数据契约 7 实体逐字段 | `docs\data-contract.md` 43 KB | `data-contract.md:3` 已加 v1.1 指针；§0—§9 含 C1—C7 校验 | ✅ |
| 数据源清单与实测结论 | `docs\data-sources.md` 31 KB | 12 源实测表 + §11 待验证清单 | ✅ |
| 跨市场联动矩阵 | `docs\cross-market-playbook.md` 26 KB | `cross-market-playbook.md:65`（`TRUMP-FED-02` 行）；22 个唯一 rule_id | ✅ |
| 架构 + 图（.mmd + 可渲染产物） | `docs\architecture.md` + `docs\diagrams\` 7 个文件 | `architecture.md:12`；`architecture-mermaid.svg` 48 KB、`architecture.html` 12.7 KB | ✅ |
| 商业化方案 | `docs\commercialization.md` 17.7 KB | `commercialization.md:178`「## 5. 合规免责模板」（六版） | ✅ |

### t2 内容矩阵（20 栏目位）

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 20 栏目位（14 必出 + 4 条件 + 2 静默） | `docs\content-matrix.md` 49.8 KB | `content-matrix.md:371`「## 5. TODO(契约缺口)」；§1 总览表 20 行 | ✅ |
| 8 个 Jinja2 模板 | `templates\` 8 个 + 3 个 `degraded_*` | `premarket/limitup_scan/midday/hk_brief/trumplive/ai_radar/moneyflow/evening_review` | ✅ |
| 公众号排版样例 | `templates\wechat-sample.html` 15.5 KB | 内联样式、无 class/style 标签 | ✅ |
| 分发与合规话术 | `docs\distribution-plan.md`、`docs\compliance-copy.md` | `distribution-plan.md:12`、`compliance-copy.md:12`（免责三版） | ✅ |

### t3 数据采集层

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 四类适配器 + 主备降级链 | `yf\collectors\{base,a_share,hk,news,events}.py` | 今日 `collect_check` 单源行含 `备源` 列（`quote … 备源`） | ✅ |
| 缓存三层 + 限频 | `yf\cache.py`、`yf\http.py`、`config\sources.yaml` | `data\cache\` 30 文件含 `last_good`；`data\fixtures\` 13 个基线 | ✅ |
| 配置 35 源 / 14 kind | `config\sources.yaml` | 解析实测：`sources` 35 条、`collectors` 6 组 14 kind、`margin` 带 `disabled_reason` | ✅ |
| 健康检查 CLI | `scripts\collect_check.py` | 今日两次实跑退出码 0（联网 ok=12 / 离线 degraded=13） | ✅ |
| 四条验收（联网 12/0/0/1、离线全降级、vol_ratio 53/53、龙虎榜 59/59） | — | 今日 `collect_check` 的「验收专项」三行全 `[PASS]` | ✅ |

### t4 Web 控制台

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 五专区组件全落位 | `web\index.html` + `app.js` 84.7 KB + `app.css` | 面板 id 实测：`#indices #thermo #ladder #picks #lhb #reports #health #hkidx #south #ah #ahsig #events #evmx #heat #chain #catalyst #layer #mainflow #north #margin #heatmap #signal` | ✅ |
| 三档实测无横向溢出 | `shots\` 16 张 PNG | 768/1024/1440 × 5 专区 + `file-protocol.png` | ✅ |
| 可实际打开 | — | 今日 `GET /index.html -> HTTP 200 bytes=5016` | ✅ |

### t5 投研引擎

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 60 量比打分 + 阈值外置 | `config\rules\scoring.yaml`、`yf\engine\scanner.py` | `yf\engine\` 22 个文件 | ✅ |
| 三时段 + 联动 | `premarket.py / midday.py / evening.py / linkage.py / temperature.py` | 今日 `run_day` 四段全 rendered、`linkage ok` | ✅ |
| 契约对齐 + 闸门 | `yf\engine\report.py`（C1—C7）、`scripts\run_engine.py` | `run_day` 输出 `闸门 template_check: exit=0` | ✅ |
| 规则文档 | `docs\engine-rules.md` | `engine-rules.md:13`「## 0. 流水线与复现」 | ✅ |

### t6 冷启动内容资产

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 5 篇长文（1200—2200 字） | `content\cold-start\01—05*.md` | 7.1—8.8 KB/篇；t6 自报 1657—1830 字 | ✅ |
| 包装件 | `content\packaging.md` 19.6 KB | 3 标题 + 小红书 + X thread + 9 屏轮播 + 封面 | ✅ |
| 禁语与免责 | — | t6 自报禁语 0 命中、免责逐字符一致；本清单未复跑（见 §4 D9） | ✅（采信 t6 自检） |

### t7 端到端流水线

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| run_day 主控 + 双闸门 | `scripts\run_day.py` 45.6 KB | 今日实跑退出码 0；`闸门 template_check: exit=0` + `compliance_lint: exit=0`；`strict_advisory: exit=1`（advisory 不阻断） | ✅ |
| 四时段产物（20 位） | `output\2026-12-10\` 13 个文件 | `premarket/scan/midday/evening` 各 md/json/html + `run-log.json` | ✅ |
| Web 数据导出 | `web\data\dashboard.json` 2,227,520 B + `day-2026-12-09/10` | 今日 http 实测 200 | ✅ |
| 归档 std/bt/快照 | `data\std\` 24、`data\bt\` 2、`data\snapshots\` 8 | 今日 run_day 输出：`std 6068 行｜bt 5582 行｜快照 3 只` | ✅ |
| 计划任务 | `scripts\schedule.ps1` 6.6 KB | 参数 `-Unregister/-Offline/-DryRun`，`$tasks` 数组 | ✅（未实际注册，见 §4 D10） |

### t8 交付说明与验收清单（本任务）

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 一页上手 README | `README.md` | 三条命令均当日实跑（§1） | ✅ |
| 验收清单 | `docs\acceptance.md` | 本文档 | ✅ |
| 一键演示脚本 | `scripts\demo.ps1` | 今日两次实跑退出码 0（`-NoServer` 96 行 / 带服务 PID 200） | ✅ |
| 3 阶段路线图 | `docs\roadmap.md` | 阶段一二三 + 验收指标 + 风险 | ✅ |

### t9 契约 v1.1 增补草案

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| additive 增补草案 | `docs\data-contract-v1.1-draft.md` 49.8 KB | 9 条进契约 / 2 条不进 / 1 条 CSV 过渡；4 个 JSON 块解析通过 | ✅ |
| 缺口关闭计划 | `docs\gap-closure-plan.md` 20.4 KB | `gap-closure-plan.md:165`「## 8. 验证依赖」新增节 | ✅ |
| 顶部指针一行 | `docs\data-contract.md:3` | `> v1.1 增补草案见 data-contract-v1.1-draft.md（未生效）` | ✅ |

### t10 合规 lint

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 合规检查脚本（标准库） | `scripts\compliance_lint.py` 27.3 KB | `run_day` 闸门 `compliance_lint: exit=0 1021ms` | ✅ |
| 文档 | `docs\compliance-lint.md` | 规则与判据说明 | ✅ |

### t11 回测与验证规范

| 要求 | 交付 | 证据 | 判定 |
|---|---|---|---|
| 回测规范（落盘/指标/切分/过拟合/门槛） | `docs\backtest-spec.md` 32 KB | `backtest-spec.md:426`「## 6. 上线门槛表（5 类结论 × 3 档）」= 15 格 + 6 条一票否决 | ✅ |
| 22 条规则验证映射 | `docs\rules-validation-map.md` 15.7 KB | `rules-validation-map.md:87`「## 4. 暂不验证（5 条）」；可验证 12 / 条件 5 / 暂不验证 5 | ✅ |
| 验证依赖回填 | `gap-closure-plan.md:165` 起 | §8.1 硬阻塞（G4→HK-AH-01、G5→HK-SOUTH-01）、§8.2 软阻塞、§8.3 G8 反向依赖 | ✅ |
| 5 项未复核进入缺口清单 | 本文 §4 D1—D5 | 已逐条登记，未写成已完成 | ✅ |

---

## 3. t12—t17（后加任务，简表）

| 任务 | 内容 | 主要产物 | 判定 |
|---|---|---|---|
| t12 | 模板渲染测试脚本 | `scripts\template_check.py` 38.3 KB | ✅（`run_day` 闸门 exit=0） |
| t13 | 分发执行件 | `docs\distribution-plan.md`、`scripts\distribution_log.py` | ✅ |
| t14 | 位06/11 空数据折叠修复 + 降级模板 | `templates\degraded_limitup.md`、`degraded_midday.md` | ✅ |
| t15 | 「今日无 X」陈述句边界 | 模板断言修补 | ✅ |
| t16 | 标题下无正文的空壳修复 | 模板断言修补 | ✅ |
| t17 | 回收指标口径 CLI | `scripts\weekly_review.py` | ✅ |

> 6 个任务的详细验收记录在各自 `output` 中（见 `.agent-teams` 任务记录），本节只做交付物存在性核验。

---

## 4. 缺口与后续（不模糊化）

> **快照口径**：本清单的缺口表为 **2026-12-10 05:05** 快照（本文档成稿时刻）。此后 t18—t24 已产生若干变化（闸门判据校准、模板断言上线、新产物出现），**不覆盖本节，统一登记在文末「§5 附录」**；两处冲突时以附录为准。

### 4.0 已结项（原缺口，已关闭）

| # | 原缺口 | 处置 | 证据 |
|---|---|---|---|
| **D12** | t1 的 `cross-market-playbook.md` §8 清单漏列 `TRUMP-GEO-01`（21 条实为 22 个唯一 id） | **已结项**（captain 于 2026-12-10 亲手修复） | `docs\cross-market-playbook.md:389` 已补该行，状态「暂不验证（样本稀，只监控不统计）」；`:404` 新增「**清单口径**」段，写明共 22 个唯一 `rule_id`、改表须同步 `rules-validation-map.md`；后者本已按 22 条覆盖 |
| **D9** | N02 模板措辞 warn 未清零（成稿时 96，A2 校准后 16） | **已结项**（t22 指标口径字典落地后清零） | `compliance_lint --path output\2026-12-10 --json` → `{files:9, errors:0, **warnings:0**, infos:16, by_rule:{N02:16}}`，exit 0；15 条指标定义进 `config\rules\metrics.yaml`，四份 md 文末均有「## 口径说明」 |

> 计数影响：缺口总数 **12 → 10**（D12 结项于 2026-12-10；D9 于 t22 落地后结项，T31 校准）。两者都不再出现在 §4.2 缺口表。

### 4.1 T11 转来的 5 项未复核（**不得写成已完成**）

| # | 缺口 | 当前状态 | 影响 | 修复建议 | 责任 |
|---|---|---|---|---|---|
| **D1** | **港股六项费率**（佣金/印花税/交易征费/联交所费/结算费/暗盘）为经验/政策估计 | `backtest-spec.md` §3.6 已按**往返 0.88%** 校正，但**未经实盘验证** | 港股类结论（`HK-*` 三条）的成本后超额可能系统性偏差；0.88% 若低估，规则会被高估 | 取真实账户近 3 个月对账单，逐项反推实际费率，回填 `backtest-spec.md` §3.6 的「默认值」列 | ops + 财务 |
| **D2** | 印花税若未来调整，**历史成本是否重算未定** | 当前口径：**不重算历史**，按当期费率记入版本字段 | 跨税率调整期的历史回测不可直接比较 | 在 `metrics.json` 增 `cost_version` 字段（印花税版本号），跨版本比较时显式标注「成本口径不同」 | 投研 + dev |
| **D3** | **小盘基准已定为中证 1000（主）+ 中证 2000（稳健性对照），但尚未落盘基准日线** | 基准数据缺 → 打板/小盘类结论的超额暂用沪深 300，**会系统性高估 alpha** | `FLOW-03`、60 量比 top10 的门槛判定暂不可信 | 采集层加 `index_cn` 的中证 1000 / 2000 日线并落 `data\bt\`；回填历史后重跑 | dev + ops |
| **D4** | **A-H 分位、事件类规则样本从 0 天开始攒**（A-H 需 250 日、事件类 500—750 日） | 当前**任何分位/胜率结论均不可对外** | 对外内容不得出现「历史胜率/分位」表述 | ① 今日起每日落盘（`bt` 宽表层已接进 `run_day`）；② 报告层禁止分位话术，直到样本达标 | 投研 + ops |
| **D5** | **留出集「每季只看一次」的审批人为 captain（代表项目所有者），尚无第二位守门人** | 单人守门 = 留出集容易被自己提前看掉 | 回测的样本外结论可信度下降 | 指定第二守门人（或把「看留出集」变成需两人签字的流程），写进 `backtest-spec.md` §4.2 | 队长 |

### 4.2 其他已知缺口

| # | 缺口 | 现状 | 影响 | 建议 | 责任 |
|---|---|---|---|---|---|
| D6 | 契约 v1.1 **未合并**（G1—G12 仍开） | `data-contract.md:3` 只有指针 | 模板仍在用文字兜底；`market_overview`、`sector_code` 等字段不可用 | 按 `gap-closure-plan.md` §5 的 W1—W5 推进；G4/G5 优先（它们是两条规则从 0 样本变成可验证的唯一开关） | dev + ops |
| D7 | **ADR（中概 ADR）无外部源** | 按空列表 + `data_gaps` 处理 | 港股盘前的「ADR 隐含开盘」段缺数据 | 接 stooq / 新浪美股任一源；或明确由人工录入 | ops |
| D8 | **`x_series` 仅 5 分钟快照可拼**（3 只 × 5 点） | 分时源仍被本机 IP 限流 | 衰减曲线（30min/2h）暂不可算 | 换 IP / 用备源 / 或把快照频率降到 15 分钟扩大覆盖 | ops |
| D10 | **计划任务未实际注册** | `schedule.ps1` 只验了参数与 `$tasks` 结构 | 无人值守跑批尚未生效 | 先 `-DryRun` 看时刻，再注册；注册后观察一个交易日 | ops |
| D11 | **无自动备份**（`data\` / `output\` 靠人工） | 未配置 | 磁盘损坏即丢历史样本（会直接影响 D4 的样本积累） | 每日把 `data\bt`、`data\std`、`output` 同步到第二块盘或网盘 | ops |

### 4.3 结论计数

| 项 | 数量 |
|---|---|
| 验收通过（✅）的验收点 | **43** 个（按 §2 表格判定列实计：t1:6 / t2:4 / t3:5 / t4:3 / t5:4 / t6:3 / t7:5 / t8:4 / t9:3 / t10:2 / t11:4） |
| 缺口 / 后续项 | **10** 项（D1—D8、D10、D11），其中 **5 项**为 T11 转来的未复核项 |
| 已结项（原缺口） | **2** 项（D12 captain 修复 · D9 由 t22 口径字典清零，证据见 §4.0） |
| 阻断项（blocker） | **0** 个 —— 联网模式全链路可跑，双闸门放行 |
| 保留项（reservation） | **3** 类：离线产物不可对外（D4/D8）、费率与基准未校准（D1/D3）、无人值守未开（D10） |

---

## 5. 附录：后续任务对验收基线的影响（t18—t30）

**为什么单列**：§2/§3 的判定列与 §4 的缺口表是 2026-12-10 05:05 的快照；t18—t24 在此之后继续改动，其中多项直接改变了本清单里的数字（尤其是 D9 的 96 warn）。本节登记**已发生但不在原清单里**的变化，**不改写 §2/§3 的历史判定**。

**口径**：本附录 **7 行 = t18—t24 共 7 个任务**。A1 与 A2 属同一条 N02 校准主线的两轮（判据相反），分列是因为「过宽」与「判定正确」是两个不同结论，合并会丢掉第一轮为什么会返工。

| # | 任务 | 变化 | 状态 | 对本清单的影响 | 证据 |
|---|---|---|---|---|---|
| **A1** | t18 | 合规闸门 N02 判据**第一轮校准** | **已完成**（已被 A2 取代） | `output\2026-12-10` 基线 **96 warn → 0 warn**；判据放宽过度，把「有口径/有参照物」的句子也放过，等于没有闸门 | 现行闸门行为以 A2 为准；本轮仅作历史记录，**不得据「0 warn」认为合规问题已消失** |
| **A2** | t21 | N02 判据**第二轮校准** + `--json` 补 findings 明细 | **已完成** | 基线回到 **16 warn / 40 info**；D9 的「96」据此更新为「16」；warn 仍未清零，D9 仍为开项 | `python scripts\compliance_lint.py --path output\2026-12-10 --json` → `summary={'files':9,'errors':0,'warnings':16,'infos':40,'by_rule':{'N02':56}}`，退出码 0；`output\2026-12-10\run-log.json` 的 `compliance_lint` 闸门 tail：`扫描 9 个文件：error 0，warn 16`，`结论：PASS` |
| **A3** | t23 | **S11 断言上线**：含指标名的句子必须带「口径见文末」或参照物（均值/前值/分位/排名），base / zero / degraded 三套渲染都查；10 个模板加「（口径见文末·口径说明）」 | **已完成** | 本清单未列此项（原 §2 无 S11 相关判定），属**新增能力**，不影响既有 ✅ 计数 | `scripts\template_check.py:369` 规则定义、`:673-676` 三套渲染调用；`Select-String templates\*.md -Pattern 口径见文末` 命中 **10** 个模板（ai_radar / degraded_limitup / degraded_midday / evening_review / hk_brief / limitup_scan / midday / moneyflow / premarket / trumplive） |
| **A4** | t22 | 指标口径字典 + 文末「口径说明」块 | **已完成**（T31 校准据交付记录改判） | 15 条指标进 `config\rules\metrics.yaml`；四份 md 文末「## 口径说明」；N02 **16 warn → 0**；D9 据此结项 | `compliance_lint --path output\2026-12-10 --json` → `{files:9, errors:0, warnings:0, infos:16, by_rule:{N02:16}}` exit 0；t22 汇报「前 error0/warn16/96 findings → 后 warn0/info16」 |
| **A5** | t19 | 分时序列双源 + `alpha-decay` 产物 | **进行中** | 新增 `output\2026-12-10\alpha-decay.md`（2.7 KB）；该产物**曾缺免责声明**（触发器 R-D01），说明「新产物必须带免责」这条还要盯 | `Get-ChildItem output -Recurse -Filter *alpha*` → `output\2026-12-10\alpha-decay.md` 2.7 KB；`scripts\compliance_lint.py:291` 存在 `R-D01` 规则；双源尚未完成 |
| **A6** | t24 | JSON 输出 BOM 修复 | **进行中** | 当前磁盘状态已符合「无 BOM」：`output\2026-12-10\*.json` 与 `web\data\*.json` 共 **10** 个文件、**0** 个带 BOM；但该任务未结项，本清单不据此改判 | 逐文件读前 3 字节检查：`no-BOM: 10 | with-BOM: []` |
| **A7** | t20 | 控制台接真实 `dashboard.json` | **已完成**（由 captain 接手结项） | app.js 88230 字符、`loadDay` 分支 + dashboard.json 引用 6 处、NaN 0 处；三档 horizontalOverflow=0 | captain 验收记录：HTTP 200×4、.perfection\round-3 存 7 张极端值截图、离线徽标在 a_share/trump 顶栏均现 |
| **A8** | t28 | 爬虫底座：Playwright 会话池 + 三级取数 + HTML→Markdown + 限速熔断 + 信封桥接 | **已完成** | 新增 `yf\crawl\` 6 模块（59KB）+ `config\crawl.yaml` + `scripts\crawl_check.py` + `docs\crawl-layer.md`；**t3/t5 零修改** | 实测：`ths_quote_center` 8722ms/20 条、`ths_news_render` 4991ms/51 条、`sina_roll` 236ms/191 条、`em_quote_center_a` 23878ms/**0 条**（如实记 gap）；僵尸 chrome=**0** |
| **A9** | t29 | 缺口补源：10Y / 1min / 港股备源 / A-H 历史 / 两融 / 龙虎榜席位明细 | **已完成**（含 1 项未攻克，按实计） | 6 target / 7 source 出数：4 项已关闭、1 项部分关闭（两融单位未确认）、1 项爬虫也拿不到（G-02 港股第二源） | 逐条证据见 `docs\gap-closure-plan.md` §9：10Y 5.0s→4.927%；1min 222ms / 11 只 × 220 点；A-H H 750 行 + A 1250 行；席位 buy100/sell100 |
| **A10** | t30 | 事件流爬虫：白宫 / USTR / 联邦公报 / 财联社，GDELT 降末位备源 | **已完成** | `config\events_sources.yaml`（5 源，路透 `enabled=false`）+ `yf\crawl\events_crawl.py` + `events.py` extra_streams 接入 + GDELT 429 冷却 30 分钟 | 白宫 3 / USTR 3 / 联邦公报 3 = **9 条**；离线 0 条 + 4 gap；联合跑 **40 条**（official 7）；去重 **9/9** |

### 5.1 附录对 §4 计数的影响

| 项 | 变化 |
|---|---|
| 缺口总数 | **12 → 10**（D12 captain 结项；D9 由 t22 口径字典清零） |
| 开项中因后续任务而改变描述的 | **D9：96 → 16 → 0 warn，已结项**（链条 A1 → A2 → A4）；两融在 `gap-closure-plan.md` §9 改为「部分关闭」并标单位待确认 |
| 新增「原清单没有但已发生」的事项 | **8** 项已完成（A1/A2/A3/A4/A7/A8/A9/A10）+ **2** 项进行中（A5 t19、A6 t24）+ **5** 项新增开项（N-01—N-05） |
| 验收通过与阻断项 | **不变**（43 ✅ / 0 阻断）——附录记录的是基线漂移，不是新的验收点 |

### 5.2 一条纪律

**「进行中」不得写成「已完成」。** 本附录里 A4—A7 四项，磁盘上都能看到「看起来已经好了」的迹象（A6 的 10 个 JSON 确实无 BOM、A7 的 dashboard 确实是新文件），但**任务没有结项就是没有结项**——把它们写成已完成，等于用文件时间戳替代验收。

### 5.3 两个数字的复核来源（t8 报的 fixtures 13 / sources 35·14 kind）

t8 曾在 README 与验收里纠正过两个旧数字。本轮（2026-12-10 05:00）按磁盘重查，**结论与 t8 一致**，来源如下：

| 数字 | 复核命令 | 实测输出 | 与 t8 报告 |
|---|---|---|---|
| `data\fixtures` **13** 个基线文件 | `(Get-ChildItem 'data\fixtures' -File).Count` | `13` | 一致 |
| `config\sources.yaml` **35** 个物理源 | `python -c "import yaml;d=yaml.safe_load(open('config/sources.yaml',encoding='utf-8'));print(len(d['sources']))"` | `sources= 35` | 一致 |
| **6** 个采集组 / **14** 个 kind | `python -c "…print(len(d['collectors']), sum(len(v) for v in d['collectors'].values()))"` | `groups= 6 kinds= 14` | 一致（13 启用 + `margin` 因 `disabled_reason` 关闭） |

> 与 t3 交付说明的 12 个 fixture / 29 个物理源不同，是因为此后 t7 增加了 `series.json`，并为四个被限流 kind 补了备源。**以磁盘为准**，README §3 目录表与 §7 数据源一节已按 35/14 表述。

### 5.4 新增缺口（t28—t30 带来的，按开项登记）

| # | 缺口 | 状态 | 说明 | 建议 |
|---|---|---|---|---|
| **N-01** | 港股第二源仍缺（G-02 未攻克） | **开** | aastocks 个股报价由 JS 组件注入（只出 11 条指数条）；新浪 `hq.sinajs.cn` robots 禁止 `/list` | 只能等授权源或付费源；期间港股标「单源」，`data_gaps` 记一条 |
| **N-02** | 两融金额单位未确认 | **开** | 新浪明细页 480 行可出，但页面未写单位 → `x_semantics=pending_header_confirmation` | 人工对账一次（取一天与交易所口径比对），确认后再进结论 |
| **N-03** | 财联社电报 JS 渲染 0 条 | **开** | `cls_telegraph` 渲染后仍 0 条，已记 gap、不做对抗 | 若连续 5 个交易日为 0，考虑把东财快讯提为媒体主源 |
| **N-04** | 爬虫分页只取第一页 | **开** | 同花顺 20 行/页，当前只取首页 | 需要更长榜单时再改；不影响日报 |
| **N-05** | 限速与熔断是单机内存态 | **开** | 多进程各自计数，等于放大限速 | 上多进程前必须换 Redis 共享；与 Scrapy 迁移触发条件 2 同源 |
