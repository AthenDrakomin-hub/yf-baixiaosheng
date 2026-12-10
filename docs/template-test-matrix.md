# 模板回归测试矩阵（20 栏目位 × 8 模板）

| 项 | 值 |
|---|---|
| 版本 | v1.0.0 |
| 被测对象 | `D:\自动化任务\yf-finance-hub\templates\` 下 8 个 Jinja2 模板（t2 交付） |
| 测试脚本 | `D:\自动化任务\yf-finance-hub\scripts\template_check.py`（Python 3.13 + jinja2 3.1.6，无第三方测试框架） |
| 上下文来源 | `D:\自动化任务\yf-finance-hub\docs\data-contract.md` 的 7 个 JSON 样例 + 按契约字段补的骨架值（补的部分带 `_fixture` 标记） |
| 覆盖口径 | 20 个栏目位（`content-matrix.md`）× 8 模板 × 5 种 `report_type` 分支，共渲染 20 次 |
| 当前结果 | **覆盖 20/20，error 0，warn 0，info 0，退出码 0（PASS，--strict 亦 PASS）**；四状态：rendered 20 / degraded_draft 0 / folded 0 / failed 0，valid 14/14 |
| 断言条数 | 6 类（S01—S06），见 §2 |

---

## 1. 怎么跑

```bat
cd D:\自动化任务\yf-finance-hub
python scripts\template_check.py            :: 人读
python scripts\template_check.py --json     :: 机器读（矩阵 + findings）
python scripts\template_check.py --strict   :: warn 也失败（CI/发布前用）
```

退出码：`0` 无 error 且（非 strict 时）忽略 warn；`1` 有 error，或 `--strict` 下有 warn。**info 级不计入失败**，只用于记录「预期行为」（如全 null 时章节整体折叠），免得闸门天天红。

与 t10 的合规闸门分工：`compliance_lint.py` **扫最终成品文本**（禁语/免责/空栏），`template_check.py` **扫渲染能力**（字段、空段、null、篇幅）。两者都要在发布前跑，缺一不可。

---

## 2. 六类断言（编号与实现）

| 编号 | 断言 | 判据 | 级别 |
|---|---|---|---|
| **S01** | Undefined / 未渲染 | `StrictUndefined` 渲染抛 `UndefinedError`（含字段名）；或输出残留 `{{`、`{%`、`Undefined` | error |
| **S02** | 栏目位覆盖 | 每个栏目位对应的**标记串**必须出现在渲染结果里，并记录行号；20 位必须全中 | error |
| **S03** | 空段 | 标题下直接是「同级或更浅」的标题、或文件结束；整段只有标点 | error |
| | | 普通段落（非表格/列表/引用/分隔线）去标点后 < 8 字 | warn |
| **S04** | null 容错 | 全部值置 null（数组置 `[]`）后重渲染：不得出现 `None`/`nan`/`null` 字样，不得抛异常 | error |
| | | null 下整份产物 < 40 字（章节整体折叠，属预期降级） | info |
| **S05** | 免责 | 渲染结果必须含 `compliance-copy.md` §1 的某一版固定免责（逐字符）；HTML 另需版权行 | error |
| **S06** | 篇幅 | 单栏目位去空白 < 40 字 | error |
| | | 单份产物去空白 < 400 字 | warn |

**为什么分三级**：`error` 拦发布（真缺陷）、`warn` 提示待确认（可能缺陷）、`info` 记录预期行为（不改也会一直存在，若按 warn 计数会让 `--strict` 永远失败，闸门形同虚设）。当前 3 条 info 全部属于第三类。

**标记串的作用**：一个模板承载 2—4 个栏目位（`hk_brief` 4 个、`moneyflow` 4 个、`trumplive` 3 个、`ai_radar` 3 个），同一模板在不同 `report_type` 下走不同分支。标记串取该分支独有的标题（如 `A-H 溢价：换仓窗口在哪` 只在 `hk_brief` 的 `pre_market` 分支出现），确保「渲染成功但走了错误分支」也能被抓到。

---

## 3. 覆盖矩阵（20 行，行号来自 2026-12-10 的实测渲染结果）

| 位号 | 编号 | 模板 | report_type | 标记行 | 字数 | S01 | S02 | S03 | S04 | S05 | S06 | 结果 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 位01 | ZA-PM | premarket.md | pre_market | 31 | 1323 | ok | ok | ok | ok | ok | ok | pass |
| 位02 | ZH-PM | hk_brief.md | pre_market | 40 | 1312 | ok | ok | ok | ok | ok | ok | pass |
| 位03 | ZT-PM | trumplive.md | pre_market | 9 | 2054 | ok | ok | ok | ok | ok | ok | pass |
| 位04 | ZI-PM | ai_radar.md | pre_market | 9 | 1201 | ok | ok | ok | ok | ok | ok | pass |
| 位05 | ZM-PM | moneyflow.md | pre_market | 17 | 907 | ok | ok | ok | ok | ok | ok | pass |
| 位06 | ZA-OB | limitup_scan.md | open_bell | 10 | 1326 | ok | ok | ok | **info** | ok | ok | pass |
| 位07 | ZH-OB | hk_brief.md | open_bell | 9 | 1075 | ok | ok | ok | ok | ok | ok | pass |
| 位08 | ZT-OB | trumplive.md | event_flash | 14 | 1936 | ok | ok | ok | ok | ok | ok | pass |
| 位09 | ZI-OB | ai_radar.md | open_bell | 9 | 830 | ok | ok | ok | ok | ok | ok | pass |
| 位10 | ZM-OB | moneyflow.md | open_bell | 17 | 686 | ok | ok | ok | ok | ok | ok | pass |
| 位11 | ZA-MD | midday.md | midday | 10 | 1163 | ok | ok | ok | **info** | ok | ok | pass |
| 位12 | ZH-MD | hk_brief.md | midday | 9 | 914 | ok | ok | ok | ok | ok | ok | pass |
| 位13 | ZT-MD | midday.md | midday | 49 | 1163 | ok | ok | ok | **info** | ok | ok | pass |
| 位14 | ZI-MD | moneyflow.md | midday | 77 | 968 | ok | ok | ok | ok | ok | ok | pass |
| 位15 | ZM-MD | moneyflow.md | midday | 45 | 968 | ok | ok | ok | ok | ok | ok | pass |
| 位16 | ZA-CR | evening_review.md | close_review | 57 | 1773 | ok | ok | ok | ok | ok | ok | pass |
| 位17 | ZH-CR | hk_brief.md | close_review | 9 | 1221 | ok | ok | ok | ok | ok | ok | pass |
| 位18 | ZT-CR | trumplive.md | close_review | 9 | 1683 | ok | ok | ok | ok | ok | ok | pass |
| 位19 | ZI-CR | ai_radar.md | close_review | 9 | 1059 | ok | ok | ok | ok | ok | ok | pass |
| 位20 | ZM-CR | moneyflow.md | close_review | 9 | 1139 | ok | ok | ok | ok | ok | ok | pass |

**读法**

- `标记行` = 该栏目位标记串在渲染结果里的行号。行号不为 0 即证明「这一位真的被渲染出来了」，而不是同模板的其他分支顺带产出。
- 位13（特朗普午间静默位）标记行 49、位14（AI 午间静默位）标记行 77：这两位不产出独立 `report`，内容作为宿主栏目的小节存在，符合 `content-matrix.md` §0 的静默承接设计。
- 同一模板多次上榜但行号不同（`hk_brief` 9/40/9/9），说明四个 `report_type` 分支各自走到了自己的段落，没有互相串台。

---

## 3.5 四状态口径（t14 定稿，captain 裁决）

| 状态 | 定义 | 是否计入「必出 14 位」valid | 是否算已发布 |
|---|---|---|---|
| `rendered` | 有内容，数据正常 | 计入 | 是 |
| `degraded_draft` | 有内容，但数据有缺口；封面与首行必须标注「本期数据不完整」 | **不计入** | 是 |
| `folded` | 无内容折叠，**仅限数据缺失** | 不计入 | 否 |
| `failed` | 渲染失败 | 不计入 | 否 |

硬约束：`degraded_draft` 与 `folded` 都不进 valid 计数；`degraded_draft` 算已发布，`folded` 不算。`--json` 的 `summary` 已输出 `states / valid_required / required_total / published / degraded_positions / zero_folded`。

**判据修正（t14 最重要的一条）**：以前「空数组」被一律当成「数据缺失」。现在分开：

| 输入形态 | 含义 | 处理 |
|---|---|---|
| 实体为 `null` 且 `report.data_gaps` 有对应记录 | 数据缺失 | 走降级底稿 → `degraded_draft`；没有降级模板的位才允许 `folded` |
| 实体为 `[]` 且 `data_gaps` 无相关记录 | 数据源正常但当日为 0 | **必须渲染**，0 本身是结论（如「涨停 0 家，情绪冰点」）→ `rendered`；若折叠则 S07 报 error |

**新增断言**

| 编号 | 断言 | 级别 |
|---|---|---|
| **S07** | 「真实为 0」fixture（`limit_up_pool=[]`、`data_gaps=[]`）下仍折叠，或缺「涨停 0 家」结论句 | error |
| **S08** | 降级底稿：首行必须含「本期数据不完整」、正文 ≥80 字、不含评分/排序/个股/方向/单点价格类表述、必须含免责 | error |

---

## 3.6 位06 / 位11 的降级路径（行号证据）

| 位 | 正常模板 | 降级模板 | 触发条件 | 实测（2026-12-10） |
|---|---|---|---|---|
| 位06 ZA-OB | `limitup_scan.md` | `degraded_limitup.md` | `limit_up_pool` 为 null 且 `data_gaps` 含涨停池记录 | 零值：`state=rendered`，第 12 行「涨停 0 家…」；缺失：`state=degraded_draft`，首行 L1「本期数据不完整…」，正文 430 字 |
| 位11 ZA-MD | `midday.md` | `degraded_midday.md` | 半日快照缺失且 `data_gaps` 有记录 | 零值：`state=rendered`，第 12 行「涨停 0 家…」；缺失：`state=degraded_draft`，首行 L1 同左，正文 423 字 |

零值分支在模板里的位置：`limitup_scan.md` L21 起 `{% if limit_up_pool is not none and (limit_up_pool | length) == 0 %}`；`midday.md` L17 起同构判断。

---
## 3.7 空列表陈述句矩阵（S09）

**判据**：关键列表为 `[]` 且 `data_gaps` 无相关记录（数据源正常但当日为空）时，必须出现「今日无 X」陈述；若整段静默消失，S09 报 error 并指出位号与字段名。若为 `null` + `data_gaps` 有记录，走降级底稿，S09 不判。

| 位 | 空列表字段 | 必须出现的句式 | 实测行号 |
|---|---|---|---|
| 位01 | `report.sectors` | 今日无主线 | L29 |
| 位01 | `report.headline` | 今日无重要消息 | L23 |
| 位02 | `report.sectors` | 今日无主线 | L79 |
| 位05 | `report.watchlist` | 今日无观察节点 | L93 |
| 位05 | `fund_flow.top_active` | 今日无活跃股 | L57 |
| 位08 | `event` | 今日无重要消息 | L10 |
| 位10 | `report.watchlist` | 今日无观察节点 | L73 |
| 位15 | `report.watchlist` | 今日无观察节点 | L107 |
| 位15 | `fund_flow.top_active` | 今日无活跃股 | L57 |
| 位16 | `report.picks` | 今日无观察标的 | L93 |
| 位18 | `event` | 今日无重要消息 | L12 |
| 位19 | `report.sectors` | 今日无主线 | L13 |
| 位20 | `report.watchlist` | 今日无观察节点 | L96 |
| 位20 | `fund_flow.top_active` | 今日无活跃股 | L60 |

覆盖 **10 个位 / 14 条映射**，`s09_ok=10/10`。措辞边界（copywriting 口径）：只陈述事实，不带方向判断——「今日无主线：板块打分未出现领先者，本段不提供主线结论」可以；「无主线，注意风险」不行（含方向暗示）。

**正例 / 反例**

| 场景 | 结果 |
|---|---|
| 正常 fixture（列表非空） | S09 不触发，零误报 |
| 空列表 fixture，模板有零值分支 | 14 条陈述全部命中，`s09_ok=10/10` |
| 反例：删掉位01 `sectors` 的零值分支 | `S09 位01 空列表未陈述：sectors=[] 但未见「今日无主线」`，exit 1；还原后 PASS |

**尚未覆盖（下一轮候选）**：空列表下另有 9 处「标题下无正文」，不在 S09 的四类映射内——位01 竞价预案（`picks` 空但标题无条件渲染）、位03 时间线/映射（`event` 空）、位04 催化日历、位18 72 小时节点、位19 模型层/应用层/传导/日历（`event`/`sectors` 空）。建议 S10 断言「标题下必须至少有一行正文，无论数据是否为空」。

---
## 3.8 空标题覆盖（S10）

**判据**：任何 `##/###/####` 标题下，在遇到同级或更浅标题之前必须出现至少一行正文（段落/表格/列表/引用均算）。父子结构允许——`## 大节` 下先出现 `### 小节` 不算空，但子标题自己会被单独检查。报错信息含「位号 + 模板 + 标题文本 + 行号 + fixture 标签（base/zero/degraded）」。

**白名单**：`HEADING_WHITELIST`（脚本内，三元组：模板 / 标题正则 / 理由），命中降级为 info 且照常打印。当前 **0 条**——本轮 9 处都能用「今日无 X」陈述修掉，不需要豁免；机制保留，上限 6 条，新增必须写理由，不接受「用白名单绕开真问题」。

**9 处空壳小节与修法**

| # | 位 | 标题 | 触发场景 | 修法 | 修后行号 |
|---|---|---|---|---|---|
| 1 | 位01 | 竞价预案（09:15—09:25 三问） | `picks=[]` | ① 陈述「今日无观察标的：没有竞价参考位」 | 模板 premarket.md L34 区 |
| 2 | 位03 | 一、夜盘事件时间线 | `event=[]` | ① 陈述「今日无重要消息：夜盘事件流正常返回为空」 | trumplive.md L48 区 |
| 3 | 位03 | 三、映射到哪几个板块 | `event=[]` | ① 陈述「今日无重要消息：无可映射事件」 | trumplive.md L67 区 |
| 4 | 位04 | 一、未来 14 天催化日历 | `watchlist=[]` | ① 陈述「今日无新增观察节点」 | ai_radar.md L23 区 |
| 5 | 位18 | 三、未来 72 小时节点 | `watchlist=[]` | ① 陈述「今日无新增观察节点」 | trumplive.md L109 区 |
| 6 | 位19 | 二、模型层（发布与榜单） | 无 `product` 事件 | ① 陈述「今日无重要消息：模型层无达标发布」 | ai_radar.md L67 区 |
| 7 | 位19 | 三、应用层（订单、渗透率、监管） | 无 `regulation` 事件 | ① 陈述「今日无重要消息：应用层无达标监管或订单事件」 | ai_radar.md L75 区 |
| 8 | 位19 | 四、产业链传导（海外节点 → A 股环节） | `sectors=[]` | ① 陈述「今日无主线：传导链未出现领先环节」 | ai_radar.md L83 区 |
| 9 | 位19 | 五、催化日历（未来 14 天） | `watchlist=[]` | ① 陈述「今日无新增观察节点」 | ai_radar.md L89 区 |

修法分布：**9 处全部用 ①「空列表时输出今日无 X 陈述」**；没有用到 ② 折叠标题或 ③ 合并上一节——因为 9 处都能给出有信息量的陈述（比「把标题藏起来」更好读）。没有使用「暂无数据」四个字凑行。

**覆盖与反向验证**

| 项 | 结果 |
|---|---|
| S10 检查标题数 | 334（20 位 × base / zero / degraded 三套渲染） |
| 当前失败 | `s10_failed=[]`，`--strict` PASS |
| 反例（删 `evening_review.md` 风险段正文行） | `S10 位16 L123 [base] 标题下无正文：「明日三个风险」` + `L89 [zero]`，exit 1；还原后 PASS |

---
## 4. 当前 info 与处置判断（t14 后为 0 条）

t12 曾有 3 条 info（位06/位11/位13 在全 null 下折叠成 22 字「空壳」）。t14 修正判据后，**info 归零**：

- 全 null 标量场景下，模板按「—」渲染而不是整段消失，输出有内容，不再触发折叠提示；
- 「空数组」不再等同于「数据缺失」，而是「真实为 0」，必须渲染结论（S07 把关）；
- 真正的折叠只发生在「实体为 null 且 data_gaps 有记录、又没有配降级模板」的位——本轮 20 位里没有这种位，所以 `folded=0`。

原 W1—W3 的处置结论仍然有效：**位06/位11 不再靠「不发」兜底，改为走降级底稿**（`degraded_draft`），既不洗掉「0 家涨停」这种有效信号，也不把空数据发成正常稿。

---

## 5. 本轮发现与修复

### 5.1 模板改动：t12 轮 0 个；t14 轮改 2 个、新增 2 个

- t12 轮：20 次渲染 + 1 次全 null 渲染全部通过，未发现字段缺失、空段或 null 泄漏，`templates/` 一个字节没动。
- t14 轮（captain 裁决后）：`limitup_scan.md` 增「真实为 0」分支（L21 起）、`midday.md` 同构分支（L17 起）；新增 `degraded_limitup.md`（位06）、`degraded_midday.md`（位11）两份降级底稿。

### 5.2 测试规则自身的 2 处修正（规则过严，已改测试、未改模板）

| # | 首轮误报 | 根因 | 修正 |
|---|---|---|---|
| 1 | S03 把 `## 今日主线（2 条）` 判成「空标题」 | 判据写成了「标题下一行是标题即空」，但 `## 大节` 下面紧跟 `### 子节` 是正常结构 | 改为**只比较标题层级**：只有「同级或更浅」的标题紧跟其后才算空段 |
| 2 | S03 把正常渲染判成「标题下连续 2 个空行」 | Jinja 的 `{% if %}`/`{% for %}` 会输出额外空行，Markdown 允许多空行 | 删除「连续空行」判据，只保留「标题下无内容」这一条硬判据 |
| 3 | S04 全 null 渲染崩溃（`NoneType / int`） | 首版把数组也置成「一列 null」，导致 `{% for %}` 体内做除法时 `None/1e8` 抛异常 | 数组按 data-contract 的 `T\|null` 语义置 `[]`（整体缺失＝空集，不是元素为 null），崩溃消失 |

这三处都是**测试实现问题**，不是模板问题；改完后 error 从 154 → 0。

### 5.3 待修列（他人文件）

无。模板与脚本都在 ops 自己名下，未触碰他人交付物。

---

## 6. 验收 B：故意改坏字段名（可复现的失败路径）

把 `templates/premarket.md` 里的 `{{ report.conclusion }}` 改成 `{{ report.conclusionX }}` 后：

```bat
python scripts\template_check.py --json
```

```json
{"tool":"template_check","strict":false,"passed":false,
 "summary":{"positions":20,"covered":19,"templates":8,"errors":2,"warnings":0,"infos":3},
 "matrix":[{"position":"位01","findings":[
   {"code":"S01","level":"error","position":"位01","template":"premarket.md","line":0,
    "message":"Undefined：'dict object' has no attribute 'conclusionX'"}]}],
 "findings":[{"code":"S02","level":"error","position":"-","message":"覆盖 19/20 位，未全覆"}]}
```

- **退出码 1**；
- S01 直接指出字段名 `conclusionX`，不用人去翻模板；
- 覆盖数从 20 掉到 19，说明该位整个渲染失败；
- 改回后重跑：`覆盖 20/20｜error 0｜warn 0｜info 3｜PASS｜exit 0`。

---

## 7. 新增模板时必须同步改哪几处（检查清单）

新增一个模板（例如 `templates/event_pulse.md`）或给现有模板加分支时，按顺序改 5 处，漏一处就会出现「模板写了但没人测」：

| # | 位置 | 改什么 | 漏改的后果 |
|---|---|---|---|
| 1 | `templates/xxx.md` | 模板本体，必须注入 `{{ report.disclaimer }}` | S05 免责缺失 |
| 2 | `scripts/template_check.py` 的 `POSITIONS` | 加一行 `Position(位号, 编号, "xxx.md", "report_type", "分支独有标记串", zone)` | 该位不进矩阵，坏了也不知道 |
| 3 | `docs/content-matrix.md` | 栏目位表与逐位详表同步（编号、模板、时刻） | 测试与内容矩阵对不上 |
| 4 | 标记串自检 | 标记串必须是该分支**独有**的标题，不能选跨分支通用词 | 走错分支也能通过（假绿） |
| 5 | 跑三条命令 | `template_check.py`、`--strict`、`compliance_lint.py --path content` | 只跑一条会漏掉另一半闸门 |

**判断标记串是否独有**：在模板里搜这个字符串，若它出现在两个 `{% if report.report_type %}` 分支里，就换一个。

**新增 `report_type` 枚举值**（例如 `event_flash` 之外再加 `midday_flash`）时，除了上面 5 处，还要改 `data-contract.md` §7 的枚举 + `compliance_lint.py` 不涉及（它不校验枚举），并在 `POSITIONS` 里补至少一个新位。

---

## 8. 盲区（明确写出来）

| # | 盲区 | 影响 | 缓解 |
|---|---|---|---|
| 1 | 数组元素为 null（`[null, null]`）不测 | `join` 会把 null 元素渲染成 `None` 字样 | data-contract 规定数组元素类型为 `string`/`object`，元素级 null 不在契约内；若上游出现，属数据层违约 |
| 2 | 只测 `.md` 模板 | `wechat-sample.html` 是渲染产物不是模板，不进本测试 | 该文件由 t10 的 `compliance_lint.py` 静态检查（已 0 error） |
| 3 | 不校验文案质量（禁语/口径） | 模板可能渲染出合规上不成立的句子 | 由 `compliance_lint.py` 在成品上扫 |
| 4 | 不测性能 | 20 位渲染耗时未设阈值 | 实测 20 次渲染 < 0.2s，暂不需要 |
| 5 | fixture 是「理想数据」 | 真实数据里 `variance` 更大（如 `seats` 为空、`picks` 为 0 条） | fixture 已覆盖 `is_broken` 真/假、`net_amount=null`（北向）、`observation_window` 等边界；新增边界时补 fixture |
| 6 | 标记串是硬编码 | 模板改标题文案会让测试误报 | 误报会立刻暴露（S02 未命中），按 §7 第 4 条同步更新即可 |

---

## 9. 与 t7 流水线的接入（含 captain 2026-12-10 裁决：三状态记账）

### 9.1 串联顺序（固定，不得调换）

```
template_check（渲染能力） → 渲染成稿 → compliance_lint --strict（文案合规） → 发布
```

任一步失败：该 stage 标 `failed`，run-log 记 `stage + 失败步骤 + rule_id / 断言号`。

### 9.2 三种状态必须分开记账

**20/20 渲染通过 ≠ 20/20 有内容。** `template_check` 只回答「模板能不能渲染」，发布层要回答「发出去的东西是不是空的」，两件事分开记：

| 状态 | 判定 | run-log 字段 |
|---|---|---|
| `rendered` | 该位渲染成功且正文非空（≥40 字） | `state=rendered` |
| `folded` | 渲染成功，但数据缺失导致章节整体折叠（null 渲染 <40 字） | `state=folded`，进 `folded_slots[]` |
| `skipped` | 未触发（条件位无事件、非交易日不发该位） | `state=skipped`，进 `skipped_slots[]` |

**硬约束**：被折叠的位**不得计入「必出 14 位」的达成数**。若折叠的是必出位（位01/02/03/05/06/07/10/11/15/16/17/18/19/20 之一），该阶段标 **`degraded`** 而不是 `ok`，并在 run-log 写 `folded_slots` 列表。

`template_check --json` 已按位输出 `required` 与 `render_state`，并给出 `summary.folded_required`（当前 `位06,位11`：这两个必出位在空数据下会整体折叠）。run_day 用实际数据重渲染后，再用同一套判定覆盖测试期的结论。

### 9.3 接入代码

```python
# run_day.py：三段串联，任一步失败即中止发布
import json, subprocess, sys

def run_gate(cmd: list[str]) -> dict:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    payload = json.loads(p.stdout or "{}")
    return {"ok": p.returncode == 0, "payload": payload}

def publish_gate(out_dir: str) -> dict:
    # 1) 渲染能力
    tpl = run_gate([sys.executable, "scripts/template_check.py", "--json", "--strict"])
    if not tpl["ok"]:
        return {"stage": "template", "status": "failed",
                "codes": sorted({f["code"] for f in tpl["payload"].get("findings", [])})}

    # 2) 渲染成稿（由 t7 的渲染器完成，此处略）

    # 3) 文案合规
    lint = run_gate([sys.executable, "scripts/compliance_lint.py",
                     "--path", out_dir, "--json", "--strict"])
    if not lint["ok"]:
        failed = [f for r in lint["payload"].get("files", []) for f in r.get("findings", [])
                  if f["level"] == "error"]
        return {"stage": "compliance", "status": "failed",
                "rule_ids": sorted({f["rule_id"] for f in failed})}

    # 4) 三状态记账
    matrix = tpl["payload"].get("matrix", [])
    folded = [m["position"] for m in matrix if m["render_state"] == "folded"]
    folded_required = [m["position"] for m in matrix
                       if m["render_state"] == "folded" and m["required"]]
    status = "degraded" if folded_required else "ok"
    return {"stage": "publish", "status": status,
            "folded_slots": folded, "folded_required": folded_required,
            "rendered_slots": [m["position"] for m in matrix if m["render_state"] == "rendered"]}
```

### 9.4 run-log 记录格式

```json
{"stage": "publish", "status": "degraded",
 "rendered_slots": ["位01", "位02"],
 "folded_slots": ["位06", "位11"],
 "folded_required": ["位06", "位11"],
 "template_check": {"errors": 0, "warnings": 0, "infos": 3},
 "compliance": {"errors": 0},
 "ts": "2026-12-10T18:03:22+08:00"}
```

- `status` 只有三档：`ok` / `degraded` / `failed`；
- `folded_required` 非空时 `status` 必须是 `degraded`，且该期不得计入「必出位达成率」分子；
- 模板或 data-contract 变更后必须重跑本测试；契约升版本时同步更新 `load_contract_samples()` 的样例。

---

## 10. 基线输出（2026-12-10 实测，t16 后版本）

```
位号  编号   模板                report_type    标记行  字数   结果  状态路径
位01  ZA-PM  premarket.md        pre_market     是( 31)   1323  ok   零→rendered
位02  ZH-PM  hk_brief.md         pre_market     是( 40)   1312  ok   零→rendered
位03  ZT-PM  trumplive.md        pre_market     是(  9)   2054  ok   零→rendered
位04  ZI-PM  ai_radar.md         pre_market     是(  9)   1201  ok   零→rendered
位05  ZM-PM  moneyflow.md        pre_market     是( 17)   1014  ok   零→rendered
位06  ZA-OB  limitup_scan.md     open_bell      是( 10)   1326  ok   零→rendered 缺→degraded_draft
位07  ZH-OB  hk_brief.md         open_bell      是(  9)   1075  ok   零→rendered
位08  ZT-OB  trumplive.md        event_flash    是( 15)   1936  ok   零→rendered
位09  ZI-OB  ai_radar.md         open_bell      是(  9)    830  ok   零→rendered
位10  ZM-OB  moneyflow.md        open_bell      是( 17)    793  ok   零→rendered
位11  ZA-MD  midday.md           midday         是( 10)   1163  ok   零→rendered 缺→degraded_draft
位12  ZH-MD  hk_brief.md         midday         是(  9)    914  ok   零→rendered
位13  ZT-MD  midday.md           midday         是( 49)   1163  ok   零→rendered
位14  ZI-MD  moneyflow.md        midday         是( 77)   1075  ok   零→rendered
位15  ZM-MD  moneyflow.md        midday         是( 45)   1075  ok   零→rendered
位16  ZA-CR  evening_review.md   close_review   是( 57)   1773  ok   零→rendered
位17  ZH-CR  hk_brief.md         close_review   是(  9)   1221  ok   零→rendered
位18  ZT-CR  trumplive.md        close_review   是(  9)   1683  ok   零→rendered
位19  ZI-CR  ai_radar.md         close_review   是(  9)   1059  ok   零→rendered
位20  ZM-CR  moneyflow.md        close_review   是(  9)   1246  ok   零→rendered

覆盖 20/20 位｜模板 10 个｜error 0｜warn 0｜info 0｜折叠必出位 0 个｜S10 标题 334 个
结论：PASS

```

末行含 S10 检查的标题数（334）；--strict PASS 表示 S01—S10 十条断言全过。

## 3.9 指标口径指向（S11，t23）

**跨模块字符串契约**（不许改）：口径块标题 `## 口径说明`，位置在免责之前；模板引用写法固定 `（口径见文末·口径说明）`。

| 项 | 内容 |
|---|---|
| 断言 | 含「炸板率/赚钱效应/封板率/连板高度」的句子，必须带「口径见文末」或出现参照物（均值/前值/分位/排名）；同一位内只需一处指向，后文句子由文末口径块兜底 |
| 实测 | `s11_lines=49`、`s11_failed=[]`、`--strict` PASS、valid 14/14 |
| 模板改动 | 10 个模板各加一行「（口径见文末·口径说明）」；风险句新增 `risk_text()` 宏：无参照时剥掉「偏高/偏低」改成陈述句，有参照（均值/前值/分位/排名）则保留判断 |
| 前后对照 | 旧：`风险｜structure】炸板率 28.4% 偏高，接力资金不稳`（无指向无参照）→ 新：`风险｜structure】炸板率 28.4%，接力资金不稳` + 文末「（口径见文末·口径说明）」；有参照时：`炸板率 28.4%，高于近 20 日均值 24.1%，接力资金不稳` 保留判断 |
| 反向验证 | 删掉 evening_review 的指向行 → `S11 位16 L13/L25/L26` 报「指标句缺口径指向/参照物」，exit 1；还原后 PASS |
