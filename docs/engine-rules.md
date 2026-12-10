# 投研引擎规则手册（t5 交付）

| 项 | 值 |
|---|---|
| 代码 | `yf\engine\`（loader / context / temperature / scanner / premarket / midday / evening / linkage / narrative / report） |
| CLI | `scripts\run_engine.py` |
| 规则来源 | `config\rules\{scoring,playbook}.yaml` + `config\legal\disclaimer.yaml` |
| 上位文档 | `docs\data-contract.md`（输出契约）、`docs\cross-market-playbook.md`（21 条联动规则） |
| 一条铁律 | **Python 里不写死任何阈值**：本文所有数字都在 YAML 里，改本文不改代码 |

---

## 0. 流水线与复现

```
yf.engine.build_context(date, offline)          # 13 类采集信封 → 派生指标 + data_gaps
   ├─ temperature.compute_temperature()         # FLOW-01，被 premarket/midday/evening 共用
   ├─ scanner.scan_records()                    # 60 量比打分（scoring.yaml）
   ├─ premarket.build_premarket()   → report(premarket)
   ├─ midday.build_midday()         → report(midday)
   ├─ evening.build_evening()       → report(close_review)
   └─ linkage.build_linkage()       → linkage（扩展实体，21 条规则命中情况）
```

复现：同一份 fixture 两次运行的**内容完全一致**（排序键全部收敛到
`score desc → vol_ratio desc → code asc`、`strength desc → rule_id → sector_name`）。
时间戳（`produced_at`/`published_at`/`batch_id`）与 `x_trace` 必然不同，比较内容时要忽略它们
（`--out-dir` 跑两遍后剔除这四类字段逐字节对比即可，实测 6/6 文件一致）。

上下文用 `yf.collect` 装载，所以 `--offline` 时自动走 `data\fixtures\`，
联网时走主备降级链——引擎本身**不直连任何接口**。

---

## 1. 派生指标（context.py）

| 指标 | 公式 | 缺失处理 |
|---|---|---|
| `up_count` / `down_count` | `change_pct > 0` / `< 0` 的行情记录数 | 行情空 → `null` |
| `adv_decl_ratio` | `up_count ÷ down_count` | 分母 0 → `null` |
| `limit_up_count` | 涨停池 `summary.limit_up_count` | 涨停池降级 → `null` |
| `broken_rate` | `broken_count ÷ (limit_up_count + broken_count) × 100` | 炸板池不可得 → `broken_count=null`，率不计算（**不填 0**） |
| `max_consecutive` | `max(records[].consecutive_days)` | 同上 |
| `amount_total` | `Σ quote.amount`（全市场） | 全空 → `null` |
| `breadth_score` | `0.6 × f(adv_decl_ratio) + 0.4 × f(涨停占比)`，f 见 `playbook.breadth.*_points` | 任一分量缺 → `null` + gap |
| `lhb_institution_net_sum` | `Σ lhb[].institution_net` | 无龙虎榜 → `null` |
| `south_net_hkd_bn` | `Σ southbound(flow_type=southbound, channel=total).net_amount ÷ 1e8` | 缺失 → `null` |
| `us10y` | `index_global[code=US10Y].price_index` | 源不可得 → `null` + gap（禁止近似值） |
| `ah_premium` | `hk_quote[].ah_premium_pct`（非空者） | 三源未对齐 → 空列表 + gap |

---

## 2. 60 量比涨停选股打分（scanner.py + scoring.yaml）

### 2.1 综合分

```
score = Σ_k  w_k × s_k(x_k) / Σ_k w_k          （缺失分量的 w_k 从分母剔除）
```

* `x_k`：原始指标；`s_k(·)`：`points` 折线插值到 0—100（超两端取端点，**不外推**）；
* `w_k`：`scoring.yaml → weights`，当前 量比22 / 封单18 / 连板14 / 板块14 / 换手12 / 席位10 / 封板时间6 / 涨幅4。

### 2.2 八个分量

| 分量 | 指标 | 分段（折线点） | 设计意图 |
|---|---|---|---|
| 量比 | `vol_ratio` | 1.0→0，2.0→35，3.0→60，5.0→85，≥8→100 | 60 量比策略的核心；低于 1 直接排除 |
| 封单强度 | `seal_ratio` = `seal_amount ÷ float_mv × 100` | 0→0，0.3→30，0.8→60，2.0→85，≥4→100 | 封板资金厚度，次日溢价的首要解释变量 |
| 连板高度 | `consecutive_days` | 1→60，2→80，3→95，4→70，5→45，6→25 | **不是越高越好**：3 板是主升，4 板起进入高位博弈 |
| 板块热度 | `sector_score`（下方 2.3） | 0→0，30→30，55→60，75→85，≥90→100 | 是否在主线 |
| 换手率 | `turnover_rate` | 0→40，5→75，12→90，20→70，30→30，≥40→10 | 5—15% 健康；>20% 警惕出货 |
| 席位质量 | `lhb_seat_score`（下方 2.4） | −100→0，0→50，100→85，≥200→100 | 昨日资金性质 |
| 封板时间 | `seal_minutes` = 首封距 09:30 分钟数（≤0 记 0） | 0→100，15→92，60→80，120→60，240→35，≥330→15 | 越早越坚决，一字板满分 |
| 涨幅 | `change_pct` | 0→0，5→40，9.5→90，≥10.1→100 | 池内差异极小，权重压低 |

### 2.3 板块热度（`derived.sector_score`）

```
sector_score = (0.45·f_rank(rank) + 0.35·f_count(涨停家数) + 0.20·f_cons(最高连板)) / 权重和
```

* `rank` = 该板块在 `sector_flow` 的主力净额排名（1 最好）；`涨停家数` / `最高连板` 来自涨停池按 `industry` 聚合；
* **边界情况**：板块名在 `sector_flow` 里找不到（东财行业名与新浪板块名不一致时常见）→ `f_rank=null`，
  该子项从加权里剔除；三项全缺 → 分量 `null` + 记 `missing_components`。

### 2.4 席位质量（`derived.lhb_seat_score`）

```
lhb_seat_score = (0.5·f(机构净额) + 0.25·f(游资抱团度) + 0.25·f(龙虎榜净买额)) / 权重和
```

* `机构净额` 为负时分数 <50（机构在卖），为正时 >50；
* 不在龙虎榜 → 分量 `null`（不按 0 处理，避免「没上榜」被当成「席位质量极差」）。

### 2.5 硬性排除（`scoring.exclude`）

`vol_ratio < 1.0`、`broken_count ≥ 3`、`turnover_rate > 30`、`consecutive_days ≥ 6`、
`seal_ratio < 0.05`、`price < 1.5`。命中直接 `excluded=true` 并写 `exclude_reason`，**仍保留在 scan 输出里**
（可审计），但不进 top N、不进 picks。

当前档位禁用标签（如 `defense` 档禁用「高位连板」）也走同一条排除逻辑，原因写
`当前 defense 档禁用标签：高位连板`。

### 2.6 一句话理由（`reason`）

由**实际分项**拼：取分值最高的两个分量 + 若存在低于 45 分的短板就点名 + 风险标签。
不做「主力资金流入、后市可期」这类套话；每句都能在 `components` 里找到对应数字。

例：`量比 6.77、封单占流通市值 1.2%；风险：一字板难接力`。

### 2.7 进 `report.picks`

`picks[].confidence = 0.35 + (score/100)×0.5 + 档位修正(attack +0.05 / defense −0.05)`，夹到 0.2—0.9；
`entry_zone` = 当日收盘价 ×[1−3.0%, 1+2.5%]（`scoring.output.entry_zone`）；
`invalid_conditions` 固定三条（板块涨停 <2 家、次日高开 >7%、跌破下沿），其中第一条带当日真实家数。

### 2.8 调参指南

| 想达成的效果 | 改哪里 | 注意 |
|---|---|---|
| 更看重「封板资金厚度」 | 提 `weights.seal_ratio` | 与 `vol_ratio` 抢权重，改完必须跑回测（`backtest-spec.md` 过拟合防线：参数 ≤3 个同时调） |
| 放宽/收紧候选数量 | `output.min_score`、`output.top_n` | `min_score` 只影响 `picks`，不影响 scan 的 top10 展示 |
| 改变「几板最优」的判断 | `components.consecutive.points` | 这是策略观点，不是调参，改前要有回测结论 |
| 调整排除口径 | `exclude.*` | 每新增一条排除都要在 `docs/backtest-spec.md` 的剔除规则表里登记 |

---

## 3. 情绪温度（temperature.py + playbook.FLOW-01）

```
temperature = Σ_k w_k · S_k / Σ_k w_k      （w 来自 FLOW-01.formula.weights）
w_default: main 0.35, margin 0.25, south 0.20, limit 0.20
```

| 分量 | 定义 | 当前实现口径 |
|---|---|---|
| `S_main` | 全市场主力净额 5 日累计的 250 日分位 | **默认 null**：`allow_sector_proxy=false`。板块 Top-N 合计是正偏的（只含净流入榜），冒充全市场会让温度虚高 → 只留在 `x_detail` 参考 |
| `S_margin` | `margin_buy_ratio` 的 250 日分位 | 两融未接入 → null + gap（**不用 50 填充**） |
| `S_south` | 南向 5 日累计净买入分位 | 源字段 `dayNetAmtIn` 语义存疑（收盘后等于额度阈值）→ 打 `quota_usage_suspected` 时**不进温度** |
| `S_limit` | `mean(连板高度分位, 炸板率分位, 涨停家数分位)` | 分位不足时用 `temperature_points` 的分段映射做横截面代理 |

**状态判定**：`≥70 attack`、`40—70 balanced`、`<40 defense`（`FLOW-01.formula.states`）。
**分位来源必须标明**：`x_percentile_source = history | cross_section_proxy`；
有 `data\bt\*.csv` 且 ≥20 个交易日才用真分位（目标 250 日，见 `backtest-spec.md`）。

**边界情况**
* 4 个分量全 null → `temperature=null`，状态按 `balanced` 出稿，`x_detail` 说明原因（**不猜一个数字出来**）；
* 只剩 1 个分量（当前 fixture 常态：只有 `S_limit`）→ 温度 = 该分量，`weights_effective={limit:1.0}`；
* 两融/南向恢复后无需改代码，填上数据即自动回到 4 分量。

---

## 4. 主线板块与持续性（FLOW-02）

```
主线评分 = f_rank(主力净额排名) + (FLOW-02 三条件全满足 ? +15 : 0)
三条件：① 排名 ≤10  ② 板块内涨停 ≥3 且最高连板 ≥2  ③ 板块成交额占全市场比 5 日上升
```

* ① 满足、②③ 不满足 → `x_flow_label = 资金关注但缺接力`，不进前二；
* ③ 需要 5 日序列，当前未落盘 → `criteria.turnover_share_5d_rising = null`，
  持续性分按两条件 ×0.86 折算并记 gap（`fund_flow.sector.turnover_share_5d`）。

**持续性评分**（evening）：`40×① + 40×② + 20×③` → 0—100，缺失③时 ×0.86。

---

## 5. 跨市场联动（linkage.py + playbook.yaml 21 条）

### 5.1 命中判定（顺序短路）

1. `rule.event_type` 必须等于事件 `event_type`；
2. `trigger.intensity_gte`：事件强度 ≥ 阈值；
3. `trigger.text_any`：标题+摘要命中任一关键词（**至少 1 个**）；
4. `trigger.text_none`：命中任一排除词 → 立即不成立（如「推迟/豁免」会让 TARIFF-01 失效）；
5. `trigger.require_entities`：事件 `entities[].canonical_id` 必须含指定实体（如 `CN`）。

### 5.2 强度

```
strength = min(100, round(event_intensity × relation_weight × exposure))
relation_weight: direct 1.0 | indirect 0.7 | inverse 0.8
exposure: 取 sectors.yaml 的板块暴露度（0.6—1.0）
```
无事件的规则（A-H / 南向 / 三市 / 两融）用规则自带 `strength_base` 做锚，按偏离度缩放。

### 5.3 冲突消解（必须遵守）

同一 `event_id` + 同一 `event_type` 只取**关键词命中最多**的那条规则（平手取规则表顺序在前者）。
否则 `TRUMP-FED-01`（鸽派）与 `TRUMP-FED-02`（鹰派）会被同一段文本同时命中，报告自相矛盾。
不同事件可以各自命中相反方向的规则——那是真实的信号分歧，照实呈现。

### 5.4 失效与降级

* `invalid` 条件命中 → 该信号 `invalidated` 非空，仍输出但标「失效中」（如 10Y 缺失时 FED 规则）；
* `grade3`（主题映射）**不得进 picks**（`transmission_grade.grade3.picks_allowed=false`）；
* `HK-NORTH-01` 有 `forbid_standalone_picks`：只能调 `confidence ±0.1`。

---

## 6. 报告装配与 C1—C7 自愈（report.py）

| 校验 | 规则 | 自动修复动作 |
|---|---|---|
| C1 | `picks[].code` 必须在当日行情或涨停池里 | 剔除该 pick |
| C2 | `sectors[].code` 必须在 `fund_flow(scope=sector)` 字典里 | 剔除该 sector |
| C3 | `conclusion` 必须提到至少一个 `sectors[].name` | 不自动改文案（改文案会失真）→ 报 error，由生成侧保证（midday 已按此写） |
| C4 | `defense` 档 `picks ≤2` 且无「高位连板」 | 裁剪 + 剔除 |
| C5 | `source_refs[].data_as_of ≤ published_at` | 不改（数据穿越是事故，必须暴露） |
| C6 | `risks` ≥2 条且至少 1 条 `high` | 补默认风险 |
| C7 | `disclaimer` 与 `config\legal\disclaimer.yaml` 逐字符一致 | 恢复固定文本 |

`x_validation` 落在报告记录里，`ok=false` 时 CLI 退出码 1——t7 的发布闸门据此拦截。

---

## 7. 已知缺口（引擎侧如实标注，不编数）

| 缺口 | 影响 | 标注位置 |
|---|---|---|
| 全市场主力净额 5 日累计 | 温度缺 `main` 分量 | `data_gaps` + `x_detail.main` |
| 两融（东财报表名不存在） | 温度缺 `margin`；FLOW-04 只出提示 | `data_gaps` + `FLOW-04.rationale` |
| 南向语义（疑额度使用量） | 不进温度 | `x_semantics` + gap |
| 板块成交额占比 5 日序列 | FLOW-02 第三条无法判定 | `criteria.turnover_share_5d_rising=null` |
| A-H 250 日分位（push2his 不可达） | AH 规则只按溢价绝对值提示 | `HK-AH-01.rationale` |
| 美债 10Y | FED 规则降级「利率方向不明」 | `data_gaps` + `invalidated` |
| 日内量能对比 / 昨日涨停池 | midday 只给绝对值与当日分布 | `data_gaps` |

补齐方式：t7 的 `data\bt\{date}.csv` 宽表按日落盘 → `HistoryStore` 自动切到真分位（无需改代码）。

---

## 9. 派生指标的口径字典（t22 起为唯一事实来源）

`config\rules\metrics.yaml` 定义全部派生指标；**代码里不再有任何就地 round 或口径解释**。

| 项 | 规则 |
|---|---|
| 每个指标必填 | `name` / `definition` / `formula`（可计算表达式）/ `unit` / `sample_scope` / `window` / `degrade_when` / `display_precision` / `source_kind` |
| 精度 | 只认 `display_precision`：炸板率 1 位、赚钱效应/情绪温度/量比/封单占比 2 位、连板高度/涨停家数 0 位；`run_day` 落盘前用 `Metrics.normalize_precision()` 全文统一，`28.38%` 与 `28.4%` 并存不会再出现 |
| 定义块 | 每份 report 文末（免责之前）输出 `## 口径说明`，逐条 `指标名 = 公式（样本：…；窗口：…；单位：…，保留 N 位）`；**只列该份报告实际用到的指标**；提到炸板率时自动带上封板率（同分母的一对数） |
| 与合规闸门的关系 | ops 的 `compliance_lint` 用 `collect_definitions()` 抓 `= …（%｜× 100）` 形式的定义；`formula` 在 `=` 与 `× 100`（或「不折算为 %」）之间必须 ≤40 字，否则定义抓不到、N02 也不会豁免 |
| 一致性自检 | `report.x_metrics_used` / `x_undefined_metrics`；`run_day` 在 md 级再查一遍，正文出现但定义块缺失的指标写进 `run-log.metrics_warnings`（warn 级，不阻断） |
| 自检开关 | `YF_METRICS_DROP=炸板率`（逗号分隔）故意漏掉定义，用于验证自检确实会报警；生产不设 |

判定顺序的坑（踩过一次，记下来）：`N02` 的豁免顺序是「判断词 → 序号结论 → 数据行 → 判断小节 → 脚注」，
**脚注排在最后**，所以结论段里带百分比的句子即使同文件已有定义，仍会判 warn。
t2 模板的既定写法是在正文里写「（口径见文末·口径说明）」；`run_day` 对模板产出做同一件事
（`_add_metric_pointers()`，判定正则与 lint 保持一致），不修改 t2 的模板文件。

### 指标清单（15 条）

炸板率 / 封板率 / 涨停家数 / 连板高度 / 封单占比 / 赚钱效应 / 赚钱效应分段阈值 /
情绪温度（含四分量与权重 0.35·0.25·0.20·0.20）/ 量比 / 主力净额 / 龙虎榜机构净额 /
北向活跃度 / A-H 溢价 / 南向净买入 / 置信度。

### 工具纪律（t24）

* 读 `template_check` / `compliance_lint` / `distribution_log` / `weekly_review` 的 `--json`：
  `subprocess` 抓 **bytes** 后 `json.loads(bytes)`；**不要** PowerShell 重定向（PS 5.1 的 `>` 写 UTF-16/BOM），
  **不要** `utf-8-sig` 兜底（兜底会把 BOM 这类真问题盖住）。
  实测证据：`python ... --json | python -c ...` 管道读到的首字节是 `0xef`（BOM），
  而 `json_contract_check.py` 直连子进程读到的是 `0x7b` —— BOM 是 PowerShell 管道加的，不是脚本输出。
* `--json` 默认紧凑单行，`--json-pretty` 才缩进，两者不混用（体积差约 10 倍）。
* `run_day.py` 在发布前先跑 `scripts\json_contract_check.py`（约 5 秒），非 0 直接中止发布会话并写 run-log。
