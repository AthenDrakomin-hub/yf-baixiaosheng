# YF 智能财经百晓生

**一个按交易日节拍自动运行的财经情报与决策中枢。** 每个交易日四个时刻自动完成「采集 → 判断 → 成稿 → 分发」，把五个信息域（A 股 / 港股 / 特朗普 / 人工智能 / 金流）压成同一套结构化数据与四份可发布的报告。

| 专区 | 时段 | 产物 |
|---|---|---|
| A 股 · 港股 · 特朗普 · 人工智能 · 金流 | 盘前 07:30—08:30 / 早盘 09:25—10:00 / 午盘 11:35 / 晚间 18:00 | 20 个栏目位（14 必出 + 4 条件出 + 2 静默承接）→ `output\{date}\` 下的 4 份 md/json/html |

> **当前状态**：本地可用，**离线自检数据不得对外**。所有对外内容必须走联网采集，并在内容里保留数据缺口披露。

---

## 1. 30 秒上手（三条命令）

前置：Windows + PowerShell + Python 3.11+（本机实测 **Python 3.13.11**），装 3 个依赖：`requests`、`pyyaml`（6.0.3）、`jinja2`（3.1.6）。**本项目不使用 pandas**（见 §8 第 6 条）。

```powershell
cd D:\自动化任务\yf-finance-hub
```

### ① 采集自检（联网，约 1—2 分钟）

```powershell
python scripts\collect_check.py
```

**实际输出首行**（2026-12-10 04:50 实跑）：

```
======================================================================================================================
YF 数据采集层健康检查  v1.0.0   2026-12-10T04:50:42+08:00
```

末行汇总：`汇总：ok=12 degraded=0 failed=0 disabled=1`，退出码 **0**。`margin`（两融）按裁决关闭，走 `data\manual\margin_daily.csv` 人工兜底。

> 想不联网先跑通：`python scripts\collect_check.py --offline` → `汇总：ok=0 degraded=13 failed=0 disabled=1`，退出码 0（全部降级到 `data\fixtures\`）。

### ② 跑一天（生成四份报告 + Web 数据 + 归档）

```powershell
python scripts\run_day.py --date 2026-12-09 --offline
```

**实际输出首行**（2026-12-10 04:50 实跑）：

```
run_day  date=2026-12-09  offline=True  stages=['premarket', 'scan', 'midday', 'evening', 'linkage']  用时 9749ms
```

分时段行（同日实跑）：

```
  premarket  degraded     297ms  位 5 rendered=5 folded=0 degraded=0 failed=0 skipped=0
  scan       degraded     171ms  位 5 rendered=5 folded=0 degraded=0 failed=0 skipped=0
  midday     degraded     148ms  位 5 rendered=3 folded=2 degraded=0 failed=0 skipped=0
  evening    degraded     179ms  位 5 rendered=5 folded=0 degraded=0 failed=0 skipped=0
  linkage    ok             2ms
```

闸门 `compliance_lint: exit=0`，退出码 **0**。产物写在 `output\2026-12-09\`（13 个文件）。

- 去掉 `--offline` 即联网跑；`--date` 省略则取当天。
- `--no-gates` 跳过闸门、`--no-archive` 跳过归档、`--stage premarket` 只跑单段。
- **重要**：联网跑真实日期会覆盖该日目录，重跑前先备份或换 `--date`。

### ③ 起 Web 控制台

```powershell
python -m http.server 8765 --bind 127.0.0.1 -d web
```

**实际验证**（2026-12-10 04:52 实跑）：

```
GET /index.html          -> HTTP 200  bytes=5016
GET /data/dashboard.json  -> HTTP 200  bytes=2227520
```

浏览器打开 <http://127.0.0.1:8765/>。**必须带 `--bind 127.0.0.1`**，否则同网段任何人都能读到你的看板数据。

- `web\index.html` 也可直接双击（`file://` 直开已实测通过），但 `data\*.js` 正常、`fetch` 类加载会被浏览器策略拦，建议用上面的 http 服务。
- 停止：`Ctrl+C`。

---

## 2. 改脚本前必读：`.ps1` 必须 UTF-8 with BOM

**任何要改 `scripts\*.ps1` 的人，先看这一节。**

本机只有 **Windows PowerShell 5.1**（`pwsh` / PowerShell 7 **未安装**，实测 `Get-Command pwsh` 为空）。5.1 读取**无 BOM 的 UTF-8 `.ps1`** 时会按系统 ANSI（简体中文机器即 GBK）解析：中文注释与中文字符串直接变乱码，并常连带报出 `Unexpected token` 这类**看着像语法错、实际是编码错**的失败。

| 项 | 规则 |
|---|---|
| 保存格式 | **UTF-8 with BOM**（VS Code：右下角编码 → Save with Encoding → UTF-8 with BOM；PS 5.1 下 `Set-Content -Encoding UTF8` 默认就带 BOM） |
| 自查 BOM | `(Get-Content .\scripts\demo.ps1 -Encoding Byte -TotalCount 3) -join ','` → 含 `239,187,191` 即带 BOM |
| 调用方式 | 统一 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\xxx.ps1`，**不要写 `pwsh`** |
| 实测案例 | `scripts\demo.ps1` 首版为 UTF-8 无 BOM，运行即报 `Unexpected token '鑱旂綉妯″紡…'`；改 BOM 后一次通过 |
| 反向规则 | `.py` / `.md` / `.json` 一律 **UTF-8 无 BOM**（JSON 带 BOM 会让部分工具链解析失败，t24 正在修这一类） |

> 这条比它的篇幅重要：它是唯一一条「不知道就会浪费半小时、且每次都踩」的环境约束。

## 3. 目录表

| 目录/文件 | 一句话 |
|---|---|
| `yf\` | 数据层核心：`config`（读 YAML + 环境变量覆盖）、`http`（会话复用/令牌桶/退避/熔断）、`cache`（当日缓存 + last_good + fixture 三层）、`mapping`（YAML 驱动的字段映射）、`rules`（板块词表/席位类型/事件强度） |
| `yf\collectors\` | 13 个采集 kind 的适配器（A 股/港股/新闻/事件），主备降级链在 `base.py` |
| `yf\engine\` | 投研引擎：`loader` 取数 → `context` 上下文 → `temperature` 情绪温度 → `scanner` 60 量比打分 → `premarket`/`midday`/`evening` 三时段 → `linkage` 联动 → `report` 合成（含 C1—C7 校验） |
| `config\` | `sources.yaml` 29 个物理源（地址/字段映射/超时/限频/启停/主备顺序）；`rules\` 打分与联动规则；`legal\` 免责声明唯一事实来源 |
| `templates\` | 8 个 Jinja2 栏目位模板 + 3 个降级模板（`degraded_*`）+ 微信内联 HTML 样例 |
| `content\` | 冷启动成品内容：5 篇长文 + `packaging.md`（标题/小红书/X/轮播/封面） |
| `data\` | `fixtures\` 13 个离线基线、`cache\` 当日缓存与 last_good、`std\` 归一化 JSONL、`bt\` 回测宽表、`series\` 分时序列、`snapshots\` 5 分钟快照、`manual\` 人工兜底 CSV |
| `output\` | 按交易日分目录：4 份 `md/json/html` + `run-log.json` + `distribution-log.csv` |
| `web\` | 零构建静态控制台：`index.html` + `app.css` + `app.js` + `data\`（`dashboard.json` 与 `day-{date}` 两套口径） |
| `scripts\` | `collect_check`（采集自检）、`run_day`（主控）、`run_engine`（单跑引擎）、`template_check` / `compliance_lint`（双闸门）、`archive`（std/bt/快照）、`schedule.ps1`（计划任务）、`demo.ps1`（一键演示） |
| `docs\` | 23 份规格与验收文档，入口见 §9 |
| `shots\` | Web 控制台三档截图（768/1024/1440 × 5 专区 + file:// 直开） |

---

## 4. 架构

五层单向流动：**采集层 → 引擎层 → 渲染层 → 分发层**，Web 控制台为横切面（挂掉不影响出报告）。

- 文字版：`D:\自动化任务\yf-finance-hub\docs\architecture.md`
- 一眼看懂（单文件、无外部请求）：`D:\自动化任务\yf-finance-hub\docs\diagrams\architecture.html`
- 模块级真值（Mermaid）：`docs\diagrams\architecture.mmd` → 渲染产物 `architecture-mermaid.svg`
- 四时段时间轴：`docs\diagrams\timeline.mmd` / `timeline.svg`

数据流一句话：`push2/新浪/腾讯/东财 datacenter` → 信封归一化 → 事件映射与打分 → `report.json`（C1—C7 校验）→ Jinja2 渲染 → 四平台分发。

---

## 5. Windows 计划任务

```powershell
# 先看会注册什么（不落盘、不联网）
pwsh -File scripts\schedule.ps1 -DryRun

# 注册 13 个任务（只注册，不触发联网）
pwsh -File scripts\schedule.ps1

# 注册但全部走离线模式（自检用）
pwsh -File scripts\schedule.ps1 -Offline

# 卸载
pwsh -File scripts\schedule.ps1 -Unregister
```

任务覆盖四时段主链、盘中增量、源健康巡检、归档与分发；具体时刻见 `scripts\schedule.ps1` 的 `$tasks` 数组。**先 `-DryRun` 确认时刻，再真注册**——注册后到点会自动联网打源。

---

## 6. 环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `YF_ROOT` | 仓库根（一般不用改） | 脚本自动推断 |
| `YF_DATA_DIR` | 数据根 | `<root>\data` |
| `YF_CACHE_DIR` | 当日缓存与 last_good | `<root>\data\cache` |
| `YF_RAW_DIR` | 原始响应落盘 | `<root>\data\raw` |
| `YF_FIXTURES_DIR` | 离线基线 | `<root>\data\fixtures` |
| `YF_OFFLINE` | `1/true` 全局强制离线（等价于各处 `--offline`） | 未设置 |
| `YF_CFG__<a>__<b>` | 覆盖 `sources.yaml` 任意配置项，`__` 表示层级。例：`YF_CFG__collectors__lhb__enabled=false` | 未设置 |

限频相关参数在 `config\sources.yaml` 每个源下：`timeout`、`min_interval`（令牌桶间隔）、`max_pages`、`retries`。**调大 `min_interval` 是最有效的反限频手段**，比换源更稳。

---

## 7. 数据源主备与降级行为

- **35 个物理源 → 14 个采集 kind（13 启用 + margin 关闭）**，每个 kind 有主备顺序（`sources.yaml` 的 `chain`），失败自动切下一个。
- 三层缓存：当日缓存 → `last_good`（上次成功响应）→ `fixtures`（打包基线）。所以**断网也能跑出完整报告**，只是标 `degraded`。
- 单源失败不会阻断：`collect_check` 里体现为 `degraded`，`run_day` 里体现为 `data_gaps` 与 `stale` 标记。
- **实测要点**（详见 `docs\probe-results.md`）：
  - 本机 IP 对 `push2 clist/ulist/push2his` 有限流（502/连接重置），已配新浪行情中心、新浪板块/个股资金流、腾讯 A 股四个备源；今日实跑 `quote` 走备源耗时 **61.8s**。
  - 涨停池必带 `ut` + `date`，价格字段 `p ÷ 1000`，`fbt/lbt` 为 `HHMMSS` 整数需补零。
  - 龙虎榜必带 `filter=(TRADE_DATE='YYYY-MM-DD')`；主表 `BUY_SEAT` 是数字编码，席位明细走 `DAILYDETAILSBUY/SELL`。
  - 港股/指数价格按 `f59` 动态还原小数位；恒指 `100.HSI`、恒科 `124.HSTECH`；费半 `100.SOX` 失败时用 `105.SOXX` 代理并打 `is_proxy`。
  - 南向 `kamt` 单位是**万元**；收盘后 `dayNetAmtIn == 额度阈值` 时标 `x_semantics=quota_usage_suspected`。
  - **北向净买入恒为 `null`**（2024-08-19 起停止披露），不填 0。

---

## 8. 常见故障排查

| # | 症状 | 诊断 | 处理 |
|---|---|---|---|
| 1 | **接口改了字段，某源全是空** | `python scripts\collect_check.py --only <kind>` 单源复现；对比 `data\raw` 里的原始响应 | 改 `config\sources.yaml` 的 `field_map`（YAML 驱动，不动 Python）；确属新结构时用 `--capture` 把本次成功响应存成新 fixture |
| 2 | **限频 403 / 502 / 连接重置** | 看 `collect_check` 的 `备源` 列与耗时（今日 `quote` 61.8s 即限流征兆） | ① `--quick` 只取 2 页；② 调大该源 `min_interval`；③ 等 10—30 分钟；④ 确认备源可用（`degraded` 可接受，`failed` 不行） |
| 3 | **港股相关字段大面积空** | 港股标的是否港股通标的看 `is_hk_connect`；非港股通标的取不到额度与南向数据属正常 | 港股规则只对 `is_hk_connect=true` 出结论；其余标 `data_gaps`，不要手填 |
| 4 | **时区/交易日判断错，跑出非交易日报告** | `run_day` 输出首行的 `date=` 是否为目标交易日；系统时区是否为 `Asia/Shanghai` | 显式传 `--date YYYY-MM-DD`；交易日历由 `yf\util.py` 统一处理，非交易日不产报告 |
| 5 | **控制台中文乱码 / 输出乱码** | 当前终端代码页 | `chcp 65001`；或 `$env:PYTHONIOENCODING='utf-8'`；PowerShell 里再设 `[Console]::OutputEncoding=[Text.Encoding]::UTF8`。**别用 GBK 管道重定向**（会把 UTF-8 写成乱码） |
| 6 | **报 pandas / numpy 版本错误** | **本项目不依赖 pandas**（只用 `requests` / `pyyaml` / `jinja2`） | 报错说明是环境里别的包或旧脚本在打架；`pip list` 查来源，不要为本项目装/降级 pandas（本机存在 pandas 3.0.1 与本项目无关） |
| 7 | **端口被占用，http.server 起不来** | `netstat -ano \| findstr :8765` 找到 PID | 换端口 `python -m http.server 8766 --bind 127.0.0.1 -d web`；或 `taskkill /PID <pid> /F` |
| 8 | **离线模式跑出来全是 degraded** | `collect_check --offline` 的汇总行 `ok=0 degraded=12` | **这是正常的**：离线只用 `fixtures`。但离线产物的报告 subtitle 会前置「离线自检数据，不可对外」，`dashboard.offline=true` |
| 9 | **报告底部免责声明为空（C7 失败）** | 渲染色 `config\legal\disclaimer.yaml` 是否存在、键是否为 `long` | 该文件是 C7 唯一事实来源；缺失时 `template_check` 会报 C7，`run_day` 闸门直接失败 |
| 10 | **`web\data\dashboard.json` 过大 / 页面卡** | 文件约 2.1—2.3 MB 属正常（当前 2,227,520 bytes）（`quote` 已截断到前 1500 条并标 `truncated`） | 不要手动删 `quote` 键（会破坏前端读口径）；需要更小就调 `scripts\archive.py` / `run_day` 的导出上限 |

---

## 9. 文档地图

| 想知道什么 | 看哪 |
|---|---|
| 产品定义 / 用户画像 / 五专区栏目 / 四时段 DAG | `docs\PRD.md` |
| 字段口径（7 实体逐字段） | `docs\data-contract.md`（v1.1 草案见 `docs\data-contract-v1.1-draft.md`） |
| 数据源实测结论与待验证清单 | `docs\data-sources.md`、`docs\probe-results.md` |
| 采集层怎么用（给引擎/前端） | `docs\data-layer-usage.md` |
| 跨市场联动 22 条规则 | `docs\cross-market-playbook.md` |
| 引擎打分与三时段逻辑 | `docs\engine-rules.md` |
| 20 栏目位写作骨架 | `docs\content-matrix.md` |
| 分发排期与平台硬限制 | `docs\distribution-plan.md` |
| 合规话术与免责三版 | `docs\compliance-copy.md` |
| 回测与验证规范 | `docs\backtest-spec.md`、`docs\rules-validation-map.md` |
| 契约缺口与关闭计划 | `docs\gap-closure-plan.md` |
| 商业化 / 路线图 | `docs\commercialization.md`、`docs\roadmap.md` |
| 交付验收清单 | `docs\acceptance.md` |

---

## 10. 免责与使用边界

- 本项目产出的一切内容**仅供研究参考，不构成投资建议**；免责声明由 `config\legal\disclaimer.yaml` 统一注入，运营不得删改。
- **离线自检数据不得对外发布**（报告 subtitle 会明确标注）。
- 回测结论目前**全部不可对外**：A-H 分位与事件类规则的样本从 0 天开始积累（分别需 250 / 500—750 个交易日），任何「胜率/分位」表述现在都不成立。
- 数据仅用于本产品内部展示与二次加工，不转售原始行情。
