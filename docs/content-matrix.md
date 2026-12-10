# YF 智能财经百晓生 · 内容矩阵（五专区 × 四时段 = 20 栏目位）

| 项 | 值 |
|---|---|
| 文档版本 | v1.0（T2 交付物） |
| 状态 | 定稿，作为模板层（`templates/*.md`）与分发层（`distribution-plan.md`）的写作基线 |
| 上游口径 | `D:\自动化任务\yf-finance-hub\docs\PRD.md` §3/§4/§5（栏目、时段、SLA）、`D:\自动化任务\yf-finance-hub\docs\data-contract.md`（字段名）、`D:\自动化任务\yf-finance-hub\docs\cross-market-playbook.md`（联动规则） |
| 下游消费者 | 渲染层（Jinja2）、分发层（公众号/小红书/视频号/X）、审核（`compliance-copy.md`） |
| 硬约束 | 本文件中出现的字段名一律为 `data-contract.md` v1.0.0 的原始字段名；契约没有的字段不在模板里发明，统一进 §5「TODO(契约缺口)」 |

---

## 0. 三个阅读约定

1. **编号**：`位01`—`位20`。编号即「栏目位 ID」，格式 `Z{专区}-S{时段}`，用于分发层回填与效果归因（例：`ZA-PM` = A 股 × 盘前）。
2. **〔〕是口径占位**，不是字段名。写成「昨涨停 〔limit_up_count〕 家」时，`〔〕` 内为中文口径说明，实际取值字段在「必填数据字段」一栏给全路径（`limit_up_pool.summary.limit_up_count`）。模板文件里才出现 `{{ }}`。
3. **一份 report = 一个专区 × 一个时段**（PRD §3）。本矩阵的 20 位里，14 位必出、4 位条件出、2 位为「静默承接位」——静默位不产出独立 `report`，只作为宿主栏目的一个小节存在，因为 PRD §3 已明确「特朗普 × 午盘」「人工智能 × 午盘」不出报告（华盛顿深夜、A 股 AI 反应集中在开盘后）。20 位全部给出完整的钩子与骨架，静默位的钩子用于宿主栏目内的小节标题。

> 状态与必出规则的对账：必出 14（01/02/03/05/06/07/10/11/15/16/17/18/19/20）+ 条件出 4（04/08/09/12）+ 静默 2（13/14）= 20，与 PRD §3「14 个必出 + 6 个非固定」一致。

---

## 1. 20 栏目位总览

| 编号 | 专区 | 时段 | 栏目名 | 发布时刻（Asia/Shanghai） | 状态 | 渲染模板 | 主渠道（第一优先） |
|---|---|---|---|---|---|---|---|
| ZA-PM 位01 | A 股 | 盘前 | 盘前策略 · 主线与竞价预案 | 07:50 首版 / 08:18 公众号定版（SLA 08:20） | 必出 | `templates/premarket.md` | 公众号主号（群发） |
| ZH-PM 位02 | 港股 | 盘前 | 港股早班车：ADR 隐含开盘与溢价 | 07:55（SLA 08:20） | 必出 | `templates/hk_brief.md` | 公众号副号「YF港股通」 |
| ZT-PM 位03 | 特朗普 | 盘前 | 特朗普夜盘事件簿 | 07:45（SLA 08:20） | 必出 | `templates/trumplive.md` | 社群 + 公众号（并入 01 头条） |
| ZI-PM 位04 | 人工智能 | 盘前 | AI 催化日历 | 07:58（有催化才发） | 条件出 | `templates/ai_radar.md` | 社群卡片 + 小红书 |
| ZM-PM 位05 | 金流 | 盘前 | 资金先手：昨天的钱去哪了 | 07:52（SLA 08:20） | 必出 | `templates/moneyflow.md` | 公众号（并入 01 次条） |
| ZA-OB 位06 | A 股 | 早盘 | 9:45 主线确认 · 量比涨停播报 | 09:45 首版 / 10:00 定版 | 必出 | `templates/limitup_scan.md` | 社群 + X + 公众号（快讯推送） |
| ZH-OB 位07 | 港股 | 早盘 | 港股开盘 30 分钟联动 | 09:50（SLA 10:00） | 必出 | `templates/hk_brief.md` | 社群 + 公众号副号 |
| ZT-OB 位08 | 特朗普 | 早盘 | 事件快讯位（P0/P1 才发） | 09:40 起事件驱动 | 条件出 | `templates/trumplive.md` | 社群 + 公众号模板消息 |
| ZI-OB 位09 | 人工智能 | 早盘 | AI 链开盘异动 | 09:48（有异动才发） | 条件出 | `templates/ai_radar.md` | 小红书 + X |
| ZM-OB 位10 | 金流 | 早盘 | 主力 30 分钟净额榜 | 09:50（SLA 10:00） | 必出 | `templates/moneyflow.md` | 社群 + 公众号（并入 06） |
| ZA-MD 位11 | A 股 | 午盘 | 半日复盘 · 午后观察点 | 11:35（SLA 11:45） | 必出 | `templates/midday.md` | 小红书 + 公众号（午评） |
| ZH-MD 位12 | 港股 | 午盘 | 南向半日流向（半日版） | 11:35 | 条件出 | `templates/hk_brief.md` | 社群一句话 + 公众号副号 |
| ZT-MD 位13 | 特朗普 | 午盘 | 特朗普午间静默位（承接至 11 的「海外变量」小节） | 不单独发布 | 静默 | `templates/midday.md`（小节） | 公众号主文小节 |
| ZI-MD 位14 | 人工智能 | 午盘 | AI 午间静默位（承接至 15 的「AI 链资金」小节） | 不单独发布 | 静默 | `templates/moneyflow.md`（小节） | 公众号主文小节 |
| ZM-MD 位15 | 金流 | 午盘 | 半日资金结构 | 11:38 | 必出 | `templates/moneyflow.md` | 小红书 + 社群 |
| ZA-CR 位16 | A 股 | 晚间 | 收盘复盘 · 龙虎榜 · 次日策略 | 18:00（SLA 18:30） | 必出 | `templates/evening_review.md` | 公众号主号（群发）+ 视频号 |
| ZH-CR 位17 | 港股 | 晚间 | 港股收盘与 A-H 溢价 | 18:10 | 必出 | `templates/hk_brief.md` | 公众号副号 + 社群 |
| ZT-CR 位18 | 特朗普 | 晚间 | 事件映射复盘 + 72 小时观察清单 | 18:05 | 必出 | `templates/trumplive.md` | 公众号（并入 16 次条）+ X |
| ZI-CR 位19 | 人工智能 | 晚间 | AI 雷达：算力—模型—应用 | 18:15 | 必出 | `templates/ai_radar.md` | 公众号（并入 16）+ 小红书 |
| ZM-CR 位20 | 金流 | 晚间 | 情绪温度与择时状态 | 18:20 | 必出 | `templates/moneyflow.md` | 公众号（并入 16 末条）+ 社群 |

**错峰发布说明**：PRD §5.1 的 SLA 只约束「首版/定版不得晚于某时刻」。5 份 `close_review` 同时推送会互相稀释打开率，且公众号订阅号一次群发只能带 1 篇主文，故矩阵采用「18:00 主文群发 + 18:05—18:20 依次分发次条与社群卡片」的错峰策略，全部落在 18:30 前。

---

## 2. 逐位详表

### 位01 ｜ ZA-PM ｜ A 股 × 盘前：盘前策略 · 主线与竞价预案

| 项 | 内容 |
|---|---|
| 发布时刻 | 07:50 首版（Web/社群/小红书图文）；08:18 公众号群发定版；SLA 08:20 首版、08:30 定版 |
| 状态 | 必出 |
| 目标读者痛点 | 07:40 通勤时手里有 5 个 App、20 条互相矛盾的早报，仍不知道今天做哪条线；竞价 9:25 一到就来不及想，只能追涨 |
| 钩子句式 ×3 | ① 昨涨停 〔涨停家数〕 家、炸板率 〔炸板率〕、连板高度 〔连板高度〕，今天只跟 〔1—3〕 条线<br>② 隔夜费半 〔费半涨跌幅〕，半导体开盘承压，低开里才有位置<br>③ 9:25 只盯一件事：〔主线板块〕的量比是否过 3 |
| 正文结构（段落骨架） | ① 一句话结论（做多/减配/观望 + 板块名，≤120 字）→ ② 隔夜三个数（外盘、A50 夜盘、人民币）→ ③ 昨日盘面三行（涨停家数、炸板率、连板高度）+ 龙虎榜机构净买方向 → ④ 今日 1—3 条主线卡（打分、驱动、证据各一条带数字）→ ⑤ 每条线 1—2 只观察标的（入选理由 + 参照区间 + 失效条件，失效条件必须写）→ ⑥ 竞价预案三问（高开怎么办、平开怎么办、低开怎么办）→ ⑦ 风险两条（至少一条 high）→ ⑧ 观察清单（今日 09:25/10:00/14:30 三个节点）→ ⑨ 数据缺口与免责声明 |
| 必填数据字段 | `report.title`、`report.subtitle`、`report.conclusion`、`report.key_points[]`、`report.headline[].text/impact/sectors[]`、`report.sectors[].name/score/drivers[]/evidence[]`、`report.picks[].code/name/reason/entry_zone.low/entry_zone.high/invalid_conditions[]/risk_tags[]/horizon/confidence`、`report.risks[].level/type/text`、`report.money_signal.temperature/state`、`report.watchlist[].time/item/why`、`report.data_gaps[].field/reason/since`、`report.source_refs[].entity/batch_id/data_as_of`、`report.published_at`、`report.disclaimer`、`limit_up_pool.summary.limit_up_count/broken_rate/max_consecutive/distribution`、`lhb.records[].institution_net/northbound_net/broker_seat_net`、`event.records[].title/intensity/mapped_sectors[].sector_name/direction` |
| CTA | 「回复〔盘前〕领今日三条主线的失效条件清单」+「明早 07:50 同一时间，看竞价预案是否成立」；文末固定订阅入口，不放开户、不放群二维码以外的任何跳转 |
| 分发平台优先级 | 公众号主号群发 P0 ＞ 社群（企业微信/知识星球）P0 ＞ 小红书图文 P1 ＞ 视频号 P2 ＞ X P2 |

**空列表时的写法（t15 补）**：`report.sectors` 为 `[]`（数据源正常、当日无领先板块）时，本段固定写「今日无主线：板块打分未出现领先者，本段不提供主线结论」，不许整段删除；若为 `null` 且 `data_gaps` 有记录，走降级底稿。`report.headline` 为空时写「今日无重要消息：隔夜至发稿未出现达标事件」。
**空列表时的写法（t15 补）**：`report.sectors` 为 `[]` 时固定写「今日无主线：板块打分未出现领先者，本段不提供主线结论」；`report.headline` 为 `[]` 时写「今日无重要消息：隔夜至发稿未出现达标事件」；`report.picks` 为 `[]` 时写「今日无观察标的：入选条件全部未满足，本段不提供标的」。三处都不许整段删除。

### 位02 ｜ ZH-PM ｜ 港股 × 盘前：港股早班车

| 项 | 内容 |
|---|---|
| 发布时刻 | 07:55（SLA 08:20） |
| 状态 | 必出 |
| 目标读者痛点 | 手里有港股通仓位，早上要看隔夜美股、ADR 折算、汇率三件事，算一遍要 15 分钟，还算不准隐含开盘 |
| 钩子句式 ×3 | ① ADR 折算隐含开盘 〔隐含涨跌幅〕，恒生科技的高开有没有量能接<br>② A-H 溢价 〔溢价率〕，同一家公司两地差 〔价差〕 元，换仓窗口在收窄<br>③ 南向昨天净买 〔净买额〕，连买 〔连续天数〕 天的是这 〔3〕 只 |
| 正文结构（段落骨架） | ① 结论（今天港股偏多/偏空/等开盘验证）→ ② 隔夜外盘四行（纳指、费半、中概 ADR、A50 夜盘）→ ③ ADR 隐含开盘表（前 10 只港股通活跃标的）→ ④ A-H 溢价 Top5/Bottom5（含分位说明，分位不可得时用「近 20 日均值 ±」表述并标缺口）→ ⑤ 南向资金昨日净买 + 个股 Top5 → ⑥ 港股三条主线相对强弱 → ⑦ 观察标的（与 A 股精选去重，同公司只留一条并注明）→ ⑧ 风险与观察窗口 → ⑨ 数据缺口 + 免责 |
| 必填数据字段 | `report.title/subtitle/conclusion/key_points[]`、`hk_quote.records[].code/name/price_hkd/change_pct/amount_hkd/ah_premium_pct/a_share_code/a_share_price/fx_hkd_cny/adr_symbol/adr_implied_open_hkd/is_hk_connect`、`fund_flow.records[].flow_type(southbound)/scope/scope_id/scope_name/net_amount/rank/top_active[]/turnover_amount/channel`、`report.picks[].code/name/reason/invalid_conditions[]/risk_tags[]`、`report.risks[]`、`report.watchlist[]`、`report.data_gaps[]`、`report.disclaimer` |
| CTA | 「回复〔港股〕领 A-H 溢价 Top20 表（每日 07:55 更新）」+「今晚 18:10 看溢价是否收敛」 |
| 分发平台优先级 | 公众号副号「YF港股通」P0 ＞ 社群 P1 ＞ 小红书 P2 ＞ X P1（英文摘要版） |

### 位03 ｜ ZT-PM ｜ 特朗普 × 盘前：特朗普夜盘事件簿

| 项 | 内容 |
|---|---|
| 发布时刻 | 07:45（SLA 08:20） |
| 状态 | 必出 |
| 目标读者痛点 | 半夜的事件早上才知道，看到标题很吓人，但不知道对应 A 股/港股哪个板块、影响几天、什么时候验证 |
| 钩子句式 ×3 | ① 〔06:12〕 一条关税公告，〔板块 A〕 与 〔板块 B〕 同时进清单<br>② 强度 〔强度分〕 分，映射 〔板块数〕 个板块，观察窗口 〔T+5〕<br>③ 同类事件上一轮落地后 5 日：〔板块 A〕 〔涨跌幅〕、〔板块 B〕 〔涨跌幅〕 |
| 正文结构（段落骨架） | ① 一句话结论（哪条事件最重要、对应哪边减配/加配）→ ② 事件时间线（时间、来源、原文摘要 ≤80 字，最多 5 条，按强度降序不按时效）→ ③ 主事件卡（类型、方向、强度分与四项分解、观察窗口）→ ④ 映射表（板块、直接/间接/反向、方向、强度、一句 rationale）→ ⑤ 历史类比（同类型事件后 1/3/5 日表现；样本不可得时明写「样本不足，不做类比」）→ ⑥ 对 A 股/港股的两句落地判断 → ⑦ 未来 72 小时节点（听证/数据/投票/生效日）→ ⑧ 风险（至少一条 high）→ ⑨ 数据缺口 + 免责 |
| 必填数据字段 | `event.records[].event_id/cluster_id/event_time/source_type/source_name/source_url/title/summary/language/entities[]/event_type/direction/intensity/intensity_factors.scope_score/magnitude_score/credibility_score/novelty_score/raw_total/mapped_sectors[].sector_code/sector_name/relation/direction/strength/rationale/observation_window.start/end/horizon/verification_metrics[]/confidence/flash_level`、`report.conclusion/key_points[]/risks[]/watchlist[]/data_gaps[]/disclaimer` |
| CTA | 「回复〔映射〕领事件—板块映射表全量版（含 21 条联动规则编号）」+「今晚 18:05 复核今天每条映射是否成立」 |
| 分发平台优先级 | 社群 P0（07:45 抢时效）＞ 公众号（并入位01 头条，不单独群发）P0 ＞ X P1（英文 thread）＞ 小红书 P2 |

### 位04 ｜ ZI-PM ｜ 人工智能 × 盘前：AI 催化日历（条件出）

| 项 | 内容 |
|---|---|
| 发布时刻 | 07:58；触发条件：未来 14 天内有 AI 相关财报/发布会/监管节点，或隔夜美股 AI 硬件股单日振幅 ≥3% |
| 状态 | 条件出 |
| 目标读者痛点 | AI 消息一天几十条，分不清哪条是「已兑现的股价」哪条是「还没被交易的催化」，日历永远对不上持仓 |
| 钩子句式 ×3 | ① 未来 14 天 〔7〕 个 AI 节点，能交易的是第 〔3〕 个<br>② 隔夜 〔GPU 厂商〕 振幅 〔5.2%〕，A 股算力今天跟不跟<br>③ 〔发布会/财报〕 落在 〔日期〕，留给板块的时间只有 〔2〕 个交易日 |
| 正文结构（段落骨架） | ① 结论（今天 AI 做算力还是做应用，或「无催化，不参与」）→ ② 催化日历表（日期、事件、涉及层：算力/模型/应用、可交易性打分）→ ③ 隔夜海外 AI 标的异动三行 → ④ 算力层：capex、GPU 供给、光模块/CPO/PCB/液冷/IDC 板块强弱 → ⑤ 模型层：发布/榜单变化 → ⑥ 应用层：订单、渗透率、监管 → ⑦ 观察标的（最多 2 只，需带失效条件）→ ⑧ 风险与数据缺口 → ⑨ 免责 |
| 必填数据字段 | `report.title/conclusion/key_points[]/sectors[].name/code/score/drivers[]/evidence[]/picks[]/risks[]/watchlist[].time/item/why/data_gaps[]/disclaimer`、`event.records[].event_id/event_type(earnings|capex|product|regulation)/title/event_time/intensity/mapped_sectors[].sector_name/strength`、`quote.records[].code/name/change_pct/vol_ratio/amount`、`fund_flow.records[].scope_name/net_amount/cumulative_net_5d/rank` |
| CTA | 「回复〔日历〕领未来 14 天 AI 节点表（含每条的可交易性打分）」+「今晚 18:15 看哪些节点已被资金提前交易」 |
| 分发平台优先级 | 社群 P0 ＞ 小红书 P1 ＞ 公众号（并入位01/位16）P1 ＞ X P1 |

**空列表时的写法（t15 补）**：`report.watchlist` 为 `[]` 时固定写「今日无观察节点：日历未返回 72 小时内节点」；北向 `top_active` 为 `[]` 时写「今日无活跃股：接口正常返回空列表」。位10/位15/位20 同一套句式（模板共用 `moneyflow.md`），不得因为列表为空就删段。
### 位05 ｜ ZM-PM ｜ 金流 × 盘前：资金先手

| 项 | 内容 |
|---|---|
| 发布时刻 | 07:52（SLA 08:20） |
| 状态 | 必出 |
| 目标读者痛点 | 每天看「主力净流入」榜单，但不知道昨天的钱是不是今天还会继续，两张榜单对不上就来回打脸 |
| 钩子句式 ×3 | ① 昨天主力净流入前三是 〔板块 A/B/C〕，5 日累计 〔净额〕，趋势还没走完<br>② 两融买入占比 〔占比〕，处在 〔近 1 年分位〕，杠杆资金在回场<br>③ 北向实时净买入已停披露 〔N〕 个月，今天改用成交额和活跃股集中度看 \\
| 正文结构（段落骨架） | ① 结论（资金在进攻/均衡/防守三档中的哪档，对应仓位区间）→ ② 昨日主力三级净额（全市场/板块 Top5/个股 Top10，含 5 日累计）→ ③ 两融温度（融资余额、买入占比、分位）→ ④ 北向口径说明 + 成交额趋势 + 十大活跃股集中度（替代指标）→ ⑤ 南向昨日净买 → ⑥ ETF 份额变化（宽基/行业）→ ⑦ 对今日主线的权重结论（哪条主线被钱确认、哪条只有故事）→ ⑧ 数据缺口（北向 `net_amount=null` 必列）→ ⑨ 免责 |
| 必填数据字段 | `fund_flow.records[].flow_type/scope/scope_id/scope_name/period/net_amount/buy_amount/sell_amount/net_ratio/cumulative_net_5d/rank/constituent_count/limit_up_count/channel/turnover_amount/net_buy_available/data_granularity/top_active[].code/name/turnover_amount/margin_balance/margin_buy_amount/margin_buy_ratio/short_balance/share_total/share_change/note`、`report.money_signal.temperature/state/components.main_net_5d/margin_ratio/southbound/limit_up_structure`、`report.conclusion/key_points[]/data_gaps[]/source_refs[]/disclaimer` |
| CTA | 「回复〔温度〕领今日情绪温度与三档仓位对照表」+「18:20 看温度是否升级」 |
| 分发平台优先级 | 公众号（并入位01 次条）P0 ＞ 社群 P0 ＞ 小红书 P2 |

### 位06 ｜ ZA-OB ｜ A 股 × 早盘：9:45 主线确认 · 量比涨停播报

| 项 | 内容 |
|---|---|
| 发布时刻 | 09:45 首版、10:00 定版（SLA 09:45 首版） |
| 状态 | 必出 |
| 目标读者痛点 | 开盘 20 分钟信息最乱：涨停的、炸板的、量比飙升的混在一起，判断不了谁是真接力、谁是诱多 |
| 钩子句式 ×3 | ① 开盘 15 分钟，量比 〔量比〕 以上且封单过 〔封单额〕 的只有 〔N〕 只<br>② 9:45 主线确认：〔板块〕 封板 〔N〕 家，盘前假设成立还是推翻<br>③ 首板 〔N〕 家、二板 〔N〕 家、三板以上 〔N〕 家，接力链断在第 〔N〕 板 |
| 正文结构（段落骨架） | ① 一句话结论（盘前主线成立/推翻/换线）→ ② 指数与量能三行（涨跌、成交额同比、涨跌家数）→ ③ 涨停池结构（涨停家数、炸板数、炸板率、连板高度、分布）→ ④ 量比榜 + 封单额榜（各 Top10，标首次封板时间）→ ⑤ 主线确认卡（板块打分、封板家数、量比、与盘前假设的差异）→ ⑥ 盘中观察标的（必须写盘中价用法与失效条件，禁止用昨收价冒充）→ ⑦ 风险两条 → ⑧ 观察清单（10:00/10:30/11:00/14:30）→ ⑨ 数据缺口（轮次 gap）+ 免责 |
| 必填数据字段 | `limit_up_pool.summary.limit_up_count/broken_count/broken_rate/max_consecutive/distribution.first_board/second_board/third_board/fourth_plus/total_seal_amount/top_industries[].industry/count/max_consecutive`、`limit_up_pool.records[].code/market/name/price/change_pct/first_seal_time/last_seal_time/seal_amount/seal_ratio/broken_count/is_broken/consecutive_days/turnover_rate/vol_ratio/amount/reason_tags[]`、`quote.records[].code/name/price/change_pct/vol_ratio/speed_pct/amount/turnover_rate/is_limit_up`、`report.conclusion/sectors[]/picks[]/risks[]/watchlist[]/data_gaps[]/source_refs[].data_as_of/disclaimer` |
| CTA | 「回复〔播报〕领 09:45 量比涨停全表（含封单/首封时间/连板数）」+「10:30 前再发一版增量」 |
| 分发平台优先级 | 社群 P0 ＞ X（单帖 + 图）P0 ＞ 公众号模板消息/快讯 P1 ＞ 小红书 P2 ＞ 视频号 P3 |

**数据缺失时的降级发法（t14 补）**：当 `limit_up_pool` 为 `null` 且 `report.data_gaps` 含涨停池相关记录时，本栏目位改渲染 `templates/degraded_limitup.md`，状态记 `degraded_draft`（算已发布、不计入必出 14 位的 valid）。降级稿只写四件事：缺口清单（`report.data_gaps[].field/reason/since`）、已确认可用的替代信号（全市场主力净额、北向成交额，只陈述不推断）、对读者的影响、免责；首行固定「本期数据不完整，以下内容不含选股结论」，且不得出现评分/排序/个股/方向/单点价格。若 `limit_up_pool` 为空数组且 `data_gaps` 无相关记录，属「真实为 0」，必须照常发并把「涨停 0 家，情绪冰点」写成核心结论（`template_check` 的 S07 会把折叠判为 error）。

### 位07 ｜ ZH-OB ｜ 港股 × 早盘：港股开盘 30 分钟联动

| 项 | 内容 |
|---|---|
| 发布时刻 | 09:50（SLA 10:00） |
| 状态 | 必出 |
| 目标读者痛点 | 港股 09:30 开盘，A 股 09:30 也开盘，两边同时动，看不出是港股带 A 股还是 A 股带港股 |
| 钩子句式 ×3 | ① 港股开盘 30 分钟，恒生科技 〔涨跌幅〕、成交额 〔金额〕，比昨日同期 〔倍数〕<br>② A 股 〔板块〕 涨 〔幅度〕、港股同链 〔标的〕 涨 〔幅度〕，这次是港股先动<br>③ 南向开盘 30 分钟净买 〔金额〕，钱先进了这 〔N〕 个方向 |
| 正文结构（段落骨架） | ① 结论（联动方向：港股领先 / A 股领先 / 各自走）→ ② 港股三大指数与成交额 → ③ 港股通标的异动 Top10 → ④ A-H 两地同标的涨跌对照（溢价变动方向）→ ⑤ 跨市场联动判断（引用 playbook 规则编号）→ ⑥ 观察窗口（10:30、14:00、16:00 收盘）→ ⑦ 风险与数据缺口 → ⑧ 免责 |
| 必填数据字段 | `hk_quote.records[].code/name/price_hkd/change_pct/amount_hkd/ah_premium_pct/a_share_code/a_share_price/turnover_rate`、`fund_flow.records[].flow_type(southbound)/scope/net_amount/turnover_amount/top_active[]`、`report.conclusion/key_points[]/sectors[]/watchlist[]/data_gaps[]/disclaimer` |
| CTA | 「回复〔联动〕领 A-H 同标的对照表」+「16:00 收盘后再看谁补涨」 |
| 分发平台优先级 | 社群 P0 ＞ 公众号副号 P1 ＞ X P2 |

**空列表时的写法（t15 补）**：`event` 为 `[]`（事件流正常但无达标事件）时固定写「今日无重要消息：事件流正常返回为空」，位18 同句式；不许把整段事件段删掉。
### 位08 ｜ ZT-OB ｜ 特朗普 × 早盘：事件快讯位（条件出）

| 项 | 内容 |
|---|---|
| 发布时刻 | 09:40 起事件驱动；触发条件：盘中新事件 `flash_level ∈ {P0, P1}`（P0 = 映射 ≥2 个申万一级板块；P1 = 单板块强度 ≥70） |
| 状态 | 条件出 |
| 目标读者痛点 | 盘中突发消息，等你从新闻跑到板块已经涨停了，需要 90 秒内知道打哪个方向、看哪几只 |
| 钩子句式 ×3 | ① 〔09:36〕 突发：〔事件标题〕，强度 〔强度分〕，直接映射 〔板块〕<br>② 板块强度 〔strength〕 分，观察窗口 〔T+1〕，今天收盘就能验证<br>③ 同 cluster 的第 〔N〕 条跟进，增量只有一句：〔增量事实〕 |
| 正文结构（段落骨架） | ① 事件一行（时间 + 来源 + 一句话事实）→ ② 映射（板块、方向、强度、rationale 一句）→ ③ 盘中反应现状（板块涨幅、封板家数、量比）→ ④ 验证指标（收盘/次日怎么看对不对）→ ⑤ 风险一句（可能是假消息/已被定价）→ ⑥ 免责短版 |
| 必填数据字段 | `event.records[].event_id/cluster_id/event_time/ingest_time/source_name/source_url/title/summary/event_type/direction/intensity/mapped_sectors[].sector_name/relation/direction/strength/rationale/observation_window.horizon/verification_metrics[]/flash_level/needs_review`、`report.report_type(event_flash)/conclusion/risks[]/source_refs[]/published_at/disclaimer` |
| CTA | 「回复〔快讯〕订阅同主题事件（同一 cluster 只推一次，不刷屏）」 |
| 分发平台优先级 | 社群 P0 ＞ 公众号模板消息 P1 ＞ X P1 ＞ 小红书 P3 |

### 位09 ｜ ZI-OB ｜ 人工智能 × 早盘：AI 链开盘异动（条件出）

| 项 | 内容 |
|---|---|
| 发布时刻 | 09:48；触发条件：算力/模型/应用任一细分板块开盘 15 分钟涨幅 ≥3% 或主力净流入进当日板块前 5 |
| 状态 | 条件出 |
| 目标读者痛点 | AI 板块天天有异动，分不清是消息驱动的一日游还是资金开始建仓 |
| 钩子句式 ×3 | ① 开盘 15 分钟，〔光模块/CPO/PCB〕 板块涨 〔幅度〕，主力净流入 〔金额〕 排第 〔名次〕<br>② 昨夜 〔海外标的〕 涨 〔幅度〕，A 股同链今天跟了 〔幅度〕，传导只用了 〔N〕 小时<br>③ 应用端成交额占 AI 全链 〔比例〕，钱还在上游 |
| 正文结构（段落骨架） | ① 结论（这条异动值不值得跟，一句话）→ ② 三层拆解（算力/模型/应用各一行，带涨幅与净额）→ ③ 异动个股 Top5（量比、封单或涨速）→ ④ 与昨夜海外节点的对应关系 → ⑤ 观察窗口（10:30、14:00、次日开盘）→ ⑥ 风险一句 + 数据缺口 → ⑦ 免责短版 |
| 必填数据字段 | `quote.records[].code/name/change_pct/vol_ratio/speed_pct/amount/turnover_rate/industry`、`fund_flow.records[].scope/scope_name/net_amount/net_ratio/rank/limit_up_count/cumulative_net_5d`、`event.records[].event_type/title/mapped_sectors[].sector_name/strength`、`report.conclusion/key_points[]/risks[]/watchlist[]/data_gaps[]/disclaimer` |
| CTA | 「回复〔AI〕领算力—模型—应用三层资金对照表」 |
| 分发平台优先级 | 小红书 P0（图卡）＞ 社群 P1 ＞ X P1 ＞ 公众号 P2 |

### 位10 ｜ ZM-OB ｜ 金流 × 早盘：主力 30 分钟净额榜

| 项 | 内容 |
|---|---|
| 发布时刻 | 09:50（SLA 10:00） |
| 状态 | 必出 |
| 目标读者痛点 | 开盘半小时的资金榜更新极快，等你看完已经滞后；而且「净流入」不等于「会继续涨」 |
| 钩子句式 ×3 | ① 开盘 30 分钟主力净流入 Top5：〔板块 A〕 〔净额〕、〔板块 B〕 〔净额〕<br>② 净流入板块里，涨停家数 ≥2 的只有 〔N〕 个，钱和板对得上的是这些<br>③ 净流出最多的是 〔板块〕，〔净额〕，昨天的强势今天在出货 |
| 正文结构（段落骨架） | ① 结论（钱和主线是否一致，一致就跟、背离就减）→ ② 板块净额 Top5 / Bottom5（含涨停家数与成分股数）→ ③ 个股净额 Top10 → ④ 净额与涨幅背离清单（涨但净流出、跌但净流入）→ ⑤ 南向开盘 30 分钟 → ⑥ 对情绪温度的四项分量初判 → ⑦ 数据缺口 → ⑧ 免责 |
| 必填数据字段 | `fund_flow.records[].flow_type(main)/scope/scope_id/scope_name/period(intraday)/net_amount/buy_amount/sell_amount/net_ratio/cumulative_net_5d/rank/constituent_count/limit_up_count`、`fund_flow.records[].flow_type(southbound)/net_amount/channel/turnover_amount/net_buy_available`、`report.money_signal.components.main_net_5d/limit_up_structure`、`report.conclusion/key_points[]/data_gaps[]/disclaimer` |
| CTA | 「回复〔净额〕领 30 分钟主力净额全表」+「11:38 看半日资金结构」 |
| 分发平台优先级 | 社群 P0 ＞ 公众号（并入位06）P1 ＞ X P2 |

### 位11 ｜ ZA-MD ｜ A 股 × 午盘：半日复盘 · 午后观察点

| 项 | 内容 |
|---|---|
| 发布时刻 | 11:35（SLA 11:45） |
| 状态 | 必出 |
| 目标读者痛点 | 午休只有 60 分钟，要看上午发生了什么、下午还有没有机会，还得决定要不要在 13:00 前调整 |
| 钩子句式 ×3 | ① 上午成交 〔金额〕，比昨日同期 〔增减幅〕，量能决定午后的高度<br>② 半日主力净流入前三 〔板块 A/B/C〕，合计 〔金额〕，钱只在这三条线里<br>③ 上午炸板 〔N〕 家，13:30 是这批票的第二次机会还是最后一棒 |
| 正文结构（段落骨架） | ① 结论（午后做什么/不做什么）→ ② 上午三个数（成交额、涨跌家数、涨停/炸板）→ ③ 主线半日成绩单（盘前假设 vs 实际，成立/推翻/待定）→ ④ 半日资金结构（板块净额 Top5、个股 Top5）→ ⑤「海外变量」小节（静默位13 承接：隔夜/盘中海外事件一句 + 影响板块一句）→ ⑥ 午后三个观察点（13:30 开盘半小时、14:00 资金拐点、14:30 尾盘方向）→ ⑦ 风险两条 → ⑧ 数据缺口 + 免责 |
| 必填数据字段 | `report.conclusion/key_points[]/sectors[].name/score/evidence[]/risks[]/watchlist[].time/item/why/data_gaps[]/source_refs[]/disclaimer`、`limit_up_pool.summary.limit_up_count/broken_count/broken_rate/max_consecutive`、`fund_flow.records[].scope_name/net_amount/rank/limit_up_count`、`quote.records[].change_pct/amount/vol_ratio`、`event.records[].title/summary/mapped_sectors[].sector_name/direction/strength` |
| CTA | 「回复〔午评〕领午后三个观察点的触发价与量能条件」+「13:30 社群内发一次盘中提醒」 |
| 分发平台优先级 | 小红书 P0（图文九宫格）＞ 公众号午评 P0 ＞ 社群 P1 ＞ 视频号 P2 ＞ X P3 |

**数据缺失时的降级发法（t14 补）**：半日快照缺失（`limit_up_pool` 为 `null` 且 `data_gaps` 有记录）时改渲染 `templates/degraded_midday.md`，状态记 `degraded_draft`（算已发布、不计入 valid）。内容边界同位06：缺口清单、替代信号（全市场主力净额、南向半日净额）、影响说明、免责；首行固定「本期数据不完整，以下内容不含选股结论」。若为「空池但数据源正常」，按真实 0 处理，照常发「涨停 0 家，上午无接力标的」，不许折叠。

### 位12 ｜ ZH-MD ｜ 港股 × 午盘：南向半日流向（半日版，条件出）

| 项 | 内容 |
|---|---|
| 发布时刻 | 11:35；触发条件：南向半日净买入绝对值 ≥30 亿港元，或有单只标的半日净买 ≥5 亿港元 |
| 状态 | 条件出 |
| 目标读者痛点 | 南向数据分散，看不到半日谁在被买、买了多少、是不是连续买 |
| 钩子句式 ×3 | ① 南向半日净买 〔金额〕 亿港元，前三是 〔标的 A/B/C〕<br>② 〔标的〕 半日净买 〔金额〕 亿，连续 〔N〕 天，股价还没动<br>③ 恒生科技半日 〔涨跌幅〕，南向在买 〔板块〕，两地资金方向相反 |
| 正文结构（段落骨架） | ① 结论（南向是加速还是撤退）→ ② 半日净买总额与通道拆分（沪/深）→ ③ 个股净买 Top10 → ④ 与 A 股同标的的资金方向对照 → ⑤ 下午关注（15:00、16:00）→ ⑥ 数据缺口 + 免责短版 |
| 必填数据字段 | `fund_flow.records[].flow_type(southbound)/scope/scope_id/scope_name/channel/net_amount/turnover_amount/net_buy_available/data_granularity/top_active[].code/name/turnover_amount/rank/note`、`hk_quote.records[].code/name/change_pct/ah_premium_pct`、`report.conclusion/data_gaps[]/disclaimer` |
| CTA | 「回复〔南向〕领南向个股净买 Top20（全日版 18:10 更新）」 |
| 分发平台优先级 | 社群一句话 P0 ＞ 公众号副号 P1 ＞ 小红书 P3 |

### 位13 ｜ ZT-MD ｜ 特朗普 × 午盘：静默承接位

| 项 | 内容 |
|---|---|
| 发布时刻 | 不单独发布。北京时间 11:35 = 华盛顿 23:35，事件密度最低（PRD §3 设计取舍） |
| 状态 | 静默位（承接至位11「海外变量」小节） |
| 目标读者痛点 | 午休只看 A 股会漏掉夜盘刚发生、A 股还没交易的事件 |
| 钩子句式 ×3（用于位11 小节标题） | ① 海外变量：〔事件类型〕 强度 〔强度分〕，明日映射 〔板块〕<br>② 昨夜一条 〔政策/关税〕，把 〔板块〕 的明日剧本改了一半<br>③ 华盛顿刚过午夜，值得记一笔的只有这 〔1—2〕 条 |
| 正文结构（段落骨架） | 位11 第 ⑤ 段内 2—3 行：事件时间 + 一句事实 + 映射板块与方向 + 「待 18:05 复核」 |
| 必填数据字段（透传） | `event.records[].event_time/source_name/title/summary/event_type/direction/intensity/mapped_sectors[].sector_name/direction/strength/observation_window.horizon` |
| CTA | 无独立 CTA，导流至位11 正文与位18 晚间复核 |
| 分发平台优先级 | 仅公众号主文小节 + 社群一句话；不占独立推文位 |

### 位14 ｜ ZI-MD ｜ 人工智能 × 午盘：静默承接位

| 项 | 内容 |
|---|---|
| 发布时刻 | 不单独发布。A 股 AI 板块的完整判断放在开盘后（PRD §3），午盘只做资金承接 |
| 状态 | 静默位（承接至位15「AI 链资金」小节） |
| 目标读者痛点 | 上午 AI 异动后，午休想知道资金是加还是撤，而不是再看一遍新闻 |
| 钩子句式 ×3（用于位15 小节标题） | ① AI 链资金：算力 〔净额〕、应用 〔净额〕，钱只在上游<br>② 上午 AI 板块涨停 〔N〕 家，净流入 〔金额〕，情绪没跟上资金<br>③ 模型层今天有 〔N〕 条更新，A 股只有 〔N〕 只反应 |
| 正文结构（段落骨架） | 位15 小节内 2—3 行：三层净额 + 涨停家数 + 一句结论 |
| 必填数据字段（透传） | `fund_flow.records[].scope_name/net_amount/net_ratio/rank/limit_up_count`、`quote.records[].code/name/change_pct/vol_ratio`、`event.records[].event_type/title` |
| CTA | 无独立 CTA，导流至位19 晚间 AI 雷达 |
| 分发平台优先级 | 仅公众号主文小节 + 社群一句话；不占独立推文位 |

### 位15 ｜ ZM-MD ｜ 金流 × 午盘：半日资金结构

| 项 | 内容 |
|---|---|
| 发布时刻 | 11:38 |
| 状态 | 必出 |
| 目标读者痛点 | 只知道「上午资金流入」，不知道流入是集中还是分散、是接力还是抬轿 |
| 钩子句式 ×3 | ① 半日主力净额 〔金额〕，集中在 〔N〕 个板块，前 3 占 〔比例〕<br>② 两融半日买入 〔金额〕，占成交 〔比例〕，杠杆没退<br>③ AI 链资金：算力 〔净额〕、应用 〔净额〕，钱只在上游 |
| 正文结构（段落骨架） | ① 结论（半日资金状态 + 午后仓位建议区间）→ ② 全市场净额与集中度 → ③ 板块净额 Top5/Bottom5 → ④ 个股净额 Top10 → ⑤「AI 链资金」小节（静默位14 承接）→ ⑥ 南向半日 → ⑦ 情绪温度半日读数（四项分量）→ ⑧ 数据缺口 → ⑨ 免责 |
| 必填数据字段 | `fund_flow.records[].flow_type(main)/scope/scope_id/scope_name/net_amount/net_ratio/cumulative_net_5d/rank/constituent_count/limit_up_count`、`fund_flow.records[].flow_type(margin)/margin_balance/margin_buy_amount/margin_buy_ratio`、`fund_flow.records[].flow_type(southbound)/net_amount/channel/turnover_amount`、`report.money_signal.temperature/state/components.main_net_5d/margin_ratio/southbound/limit_up_structure`、`report.conclusion/data_gaps[]/disclaimer` |
| CTA | 「回复〔半日〕领半日资金结构表」+「18:20 看情绪温度是否升档」 |
| 分发平台优先级 | 小红书 P0 ＞ 社群 P0 ＞ 公众号（并入位11 次条）P1 |

**空列表时的写法（t15 补）**：`report.picks` 为 `[]`（入选条件全未满足）时固定写「今日无观察标的：入选条件全部未满足，本段不提供标的」；带方向判断的写法（如「无标的，注意风险」）不许用。
### 位16 ｜ ZA-CR ｜ A 股 × 晚间：收盘复盘 · 龙虎榜 · 次日策略

| 项 | 内容 |
|---|---|
| 发布时刻 | 18:00 首版（SLA 18:30） |
| 状态 | 必出 |
| 目标读者痛点 | 收盘后要看涨停结构、龙虎榜、板块资金、次日计划四件事，四份数据四个界面，拼完已经 21 点 |
| 钩子句式 ×3 | ① 今天 〔涨停家数〕 家涨停、〔炸板家数〕 家炸板，龙虎榜机构净买 〔金额〕，钱在换方向<br>② 情绪温度 〔温度〕，〔进攻/均衡/防守〕 档，明天只做一件事：等 〔板块〕 的回踩<br>③ 〔N〕 家机构席位同买 〔标的〕，游资却在卖，明天开盘见分晓 |
| 正文结构（段落骨架） | ① 一句话结论（明日做多/减配/观望 + 板块名）→ ② 今日三个数（指数、成交额、涨跌家数）→ ③ 涨停池结构（家数、炸板率、连板高度、分布、行业聚类、封单 Top10）→ ④ 龙虎榜拆解（机构/北向/游资三类净额、净买 Top10、机构与游资背离清单、同席位抱团）→ ⑤ 板块主线（1—3 条，打分 + 驱动 + 证据）→ ⑥ 个股观察（每条含入选理由、参照区间、失效条件、风险标签）→ ⑦ 情绪温度与三档仓位 → ⑧ 风险两条（至少一条 high）→ ⑨ 次日观察清单 → ⑩ 数据缺口 + 数据来源 + 免责 |
| 必填数据字段 | `report.title/subtitle/conclusion/key_points[]/headline[]/sectors[]/picks[]/risks[]/money_signal/watchlist[]/data_gaps[]/source_refs[]/published_at/disclaimer/rendered.long_image/rendered.wechat/rendered.video_script`、`limit_up_pool.summary.*`、`limit_up_pool.records[].*`、`lhb.records[].code/name/close_price/change_pct/reason/net_buy/net_ratio/institution_net/northbound_net/broker_seat_net/seat_agreement/seats[].seat_name/seat_type/buy/sell/net`、`fund_flow.records[].scope_name/net_amount/cumulative_net_5d/rank`、`quote.records[].code/name/price/change_pct/amount/turnover_rate/vol_ratio` |
| CTA | 「回复〔复盘〕领今日涨停结构表 + 龙虎榜席位明细」+「明早 07:50 看这些观察标的的竞价是否满足条件」+ 视频号同名口播 |
| 分发平台优先级 | 公众号主号群发 P0 ＞ 视频号 P0（同日 18:30 口播）＞ 社群 P0 ＞ 小红书 P1 ＞ X P2 |

### 位17 ｜ ZH-CR ｜ 港股 × 晚间：港股收盘与 A-H 溢价

| 项 | 内容 |
|---|---|
| 发布时刻 | 18:10 |
| 状态 | 必出 |
| 目标读者痛点 | 收盘后不知道今天该换仓 A 还是 H，溢价率是扩大了还是收敛了，没有一条基准线 |
| 钩子句式 ×3 | ① 今天 A-H 溢价 〔溢价率〕，比昨日 〔变化〕，〔N〕 只标的进了历史低位区<br>② 南向全日净买 〔金额〕 亿港元，连买 〔N〕 天的有 〔N〕 只<br>③ 恒生科技 〔涨跌幅〕，A 股同链 〔涨跌幅〕，两地价差在 〔扩大/收敛〕 |
| 正文结构（段落骨架） | ① 结论（A/H 哪边更有性价比，用溢价方向表述）→ ② 港股三大指数收盘 → ③ A-H 溢价 Top10/Bottom10（含换算口径：价、汇率、同时点）→ ④ 南向全日净买 + 个股 Top10 → ⑤ 港股三条主线强弱 → ⑥ 观察标的（与 A 股去重）→ ⑦ 风险（汇率、流动性、政策）→ ⑧ 数据缺口 + 免责 |
| 必填数据字段 | `hk_quote.records[].code/name/price_hkd/change_pct/amount_hkd/turnover_rate/pe_ttm/pb/total_mv_hkd/is_hk_connect/a_share_code/a_share_price/fx_hkd_cny/ah_premium_pct/adr_symbol`、`fund_flow.records[].flow_type(southbound)/scope/net_amount/rank/top_active[]/channel/turnover_amount/note`、`report.conclusion/key_points[]/sectors[]/picks[]/risks[]/data_gaps[]/disclaimer` |
| CTA | 「回复〔溢价〕领 A-H 溢价全量表（含汇率与同时点口径说明）」 |
| 分发平台优先级 | 公众号副号 P0 ＞ 社群 P1 ＞ X P1 ＞ 小红书 P3 |

### 位18 ｜ ZT-CR ｜ 特朗普 × 晚间：事件映射复盘 + 72 小时观察清单

| 项 | 内容 |
|---|---|
| 发布时刻 | 18:05 |
| 状态 | 必出 |
| 目标读者痛点 | 早上看的事件判断，晚上没人告诉你对没对；明天还有什么节点要防，永远靠刷新闻 |
| 钩子句式 ×3 | ① 今天 〔N〕 条事件，映射 〔N〕 条，收盘验证：对 〔N〕 条、错 〔N〕 条<br>② 强度最高的 〔事件类型〕 只走完了观察窗口的 〔1/5〕，别急着下结论<br>③ 未来 72 小时 〔N〕 个节点，第 〔N〕 个最可能改剧本 |
| 正文结构（段落骨架） | ① 结论（哪条事件还在生效、哪条已失效）→ ② 今日事件复盘表（事件、映射板块、方向、强度、当日板块实际涨跌、判定：成立/未成立/待观察）→ ③ 未成立的原因（一句话，指向数据或规则）→ ④ 历史类比（同类型事件 1/3/5 日表现，样本不足则明写）→ ⑤ 未来 72 小时节点清单（时间、事件、影响板块、验证指标）→ ⑥ 风险 → ⑦ 数据缺口 + 免责 |
| 必填数据字段 | `event.records[].event_id/cluster_id/event_time/title/summary/event_type/direction/intensity/intensity_factors.*/mapped_sectors[].sector_code/sector_name/relation/direction/strength/rationale/observation_window.start/end/horizon/verification_metrics[]/review_status/flash_level`、`report.conclusion/key_points[]/headline[]/risks[]/watchlist[]/data_gaps[]/source_refs[]/disclaimer`、`quote.records[].code/name/change_pct`（用于验证板块表现） |
| CTA | 「回复〔复盘表〕领事件映射复核表（含 21 条规则编号与历史胜率）」+「明早 07:45 看夜盘事件簿」 |
| 分发平台优先级 | 公众号（并入位16 次条）P0 ＞ X（英文 thread）P0 ＞ 社群 P1 ＞ 小红书 P3 |

**空列表时的写法（t15 补）**：`report.sectors` 为 `[]` 时，算力层固定写「今日无主线：算力层各细分未出现领先者，本段不提供主线结论」；模型层/应用层/日历为空时同理，不许只剩标题。
### 位19 ｜ ZI-CR ｜ 人工智能 × 晚间：AI 雷达：算力—模型—应用

| 项 | 内容 |
|---|---|
| 发布时刻 | 18:15 |
| 状态 | 必出 |
| 目标读者痛点 | AI 产业链跨海外与 A 股，传导有时滞，看完新闻不知道 A 股哪一环明天会被交易 |
| 钩子句式 ×3 | ① 北美云厂 capex 指引合计 〔金额/增幅〕，光模块的订单在 〔季度〕 兑现<br>② 算力板块 5 日主力净流入 〔金额〕，应用端只有 〔金额〕，钱还在上游<br>③ 未来 14 天 〔N〕 个 AI 节点，〔N〕 个落在交易时段内 |
| 正文结构（段落骨架） | ① 结论（明天 AI 做哪一层，或「不参与」）→ ② 算力层：capex/GPU 供给/五个细分板块强弱（打分）→ ③ 模型层：发布与榜单变化 → ④ 应用层：订单、渗透率、监管 → ⑤ 产业链传导矩阵（海外节点 → A 股环节，时滞与强度）→ ⑥ 观察标的（≤3 只，带失效条件）→ ⑦ 催化日历（未来 14 天）→ ⑧ 风险与数据缺口 → ⑨ 免责 |
| 必填数据字段 | `report.conclusion/key_points[]/sectors[].name/code/score/drivers[]/evidence[]/picks[]/risks[]/watchlist[].time/item/why/data_gaps[]/disclaimer`、`event.records[].event_type(capex/earnings/product/regulation)/title/event_time/intensity/mapped_sectors[].sector_name/strength/observation_window.horizon`、`fund_flow.records[].scope_name/net_amount/cumulative_net_5d/rank/limit_up_count`、`quote.records[].code/name/change_pct/vol_ratio/turnover_rate` |
| CTA | 「回复〔雷达〕领算力—模型—应用三层打分表 + 14 天催化日历」 |
| 分发平台优先级 | 公众号（并入位16）P1 ＞ 小红书 P0 ＞ 社群 P1 ＞ X P1 |

### 位20 ｜ ZM-CR ｜ 金流 × 晚间：情绪温度与择时状态

| 项 | 内容 |
|---|---|
| 发布时刻 | 18:20 |
| 状态 | 必出 |
| 目标读者痛点 | 十几个资金指标互相打架，看完还是不知道明天该重仓还是轻仓 |
| 钩子句式 ×3 | ① 今日情绪温度 〔温度〕，〔进攻/均衡/防守〕 档，四个分量：〔四项分数〕<br>② 主力全天净流出 〔金额〕，指数却涨 〔幅度〕，接盘的是 〔类型〕<br>③ 两融买入占比 〔比例〕，回到 〔某月〕 以来高位，杠杆在回来 |
| 正文结构（段落骨架） | ① 结论（温度 + 三档状态 + 仓位区间）→ ② 温度构成（四项分量与权重，逐项可复算）→ ③ 主力三级净额（市场/板块/个股）→ ④ 两融温度 → ⑤ 北向口径（成交额趋势 + 活跃股集中度，明确净买入不可得）→ ⑥ 南向全日 → ⑦ ETF 份额 → ⑧ 与昨日/上周对比的拐点判断 → ⑨ 数据缺口 + 免责 |
| 必填数据字段 | `report.money_signal.temperature/state/components.main_net_5d/margin_ratio/southbound/limit_up_structure`、`fund_flow.records[].flow_type/scope/scope_id/scope_name/net_amount/net_ratio/cumulative_net_5d/rank/margin_balance/margin_buy_amount/margin_buy_ratio/short_balance/channel/turnover_amount/net_buy_available/data_granularity/top_active[]/share_total/share_change/note`、`report.conclusion/key_points[]/data_gaps[].field/reason/since/source_refs[]/disclaimer`、`limit_up_pool.summary.limit_up_count/broken_rate/max_consecutive` |
| CTA | 「回复〔温度〕领 30 日情绪温度曲线 + 三档对应仓位对照表」+「明早 07:52 看资金是否延续」 |
| 分发平台优先级 | 公众号（并入位16 末条）P0 ＞ 社群 P0 ＞ 小红书 P2 ＞ X P3 |

---

## 3. 栏目位 × 数据实体 依赖矩阵

● 主依赖（缺则该栏目位不可发） / ○ 辅助（缺则降级或写 `data_gaps`） / — 不用

| 栏目位 | `quote` | `limit_up_pool` | `lhb` | `fund_flow` | `hk_quote` | `event` | `report` |
|---|---|---|---|---|---|---|---|
| 位01 ZA-PM | ● | ○（昨收池） | ○（T-1） | ○ | — | ● | ● |
| 位02 ZH-PM | ○ | — | — | ●（南向） | ● | ○ | ● |
| 位03 ZT-PM | — | — | — | — | — | ● | ● |
| 位04 ZI-PM | ○ | — | — | ○ | — | ● | ● |
| 位05 ZM-PM | — | ○ | — | ● | — | ○ | ● |
| 位06 ZA-OB | ● | ● | — | ○ | — | ○ | ● |
| 位07 ZH-OB | ○ | — | — | ●（南向） | ● | — | ● |
| 位08 ZT-OB | — | — | — | — | — | ● | ● |
| 位09 ZI-OB | ● | ○ | — | ● | — | ○ | ● |
| 位10 ZM-OB | — | ○ | — | ● | — | — | ● |
| 位11 ZA-MD | ● | ● | — | ● | — | ○ | ● |
| 位12 ZH-MD | — | — | — | ●（南向） | ○ | — | ● |
| 位13 ZT-MD（承接） | — | — | — | — | — | ● | ●（宿主） |
| 位14 ZI-MD（承接） | ○ | — | — | ● | — | ○ | ●（宿主） |
| 位15 ZM-MD | — | ○ | — | ● | — | — | ● |
| 位16 ZA-CR | ● | ● | ● | ● | — | ○ | ● |
| 位17 ZH-CR | ○ | — | — | ●（南向） | ● | ○ | ● |
| 位18 ZT-CR | ○ | — | — | — | — | ● | ● |
| 位19 ZI-CR | ● | — | — | ● | — | ● | ● |
| 位20 ZM-CR | — | ● | — | ● | — | — | ● |

**读法**：位16 是全系统唯一同时强依赖 5 类实体的栏目位，任何一类 `stale=true` 都会打到主号群发主文，因此 `close_review` 的 `data_gaps` 必须最完整（PRD §5.2.4 的「留位 + 补发」机制即为此设计）。

---

## 4. 每位的通用写作红线（模板层已内置，此处供审核对照）

1. `report.conclusion` 必含方向词（做多/减配/观望/回避），不得只写「关注」。
2. 每个 `report.picks[]` 必须带 ≥1 条 `invalid_conditions`，没有失效条件的标的不进正文（契约 §7 `picks` 约束）。
3. `report.risks[]` 至少 2 条，其中 `level=high` ≥1 条（C6）。
4. 任何 `stale=true` 的输入只出现在 `data_gaps`，不进 `conclusion`（契约 §0.2）。
5. 板块名以 `sectors[].name` 为准，`conclusion` 里出现的板块名必须与 `sectors[].name` 有交集（C3）。
6. 涉及个股只说「观察/入选理由/失效条件」，不写目标价、不写买入指令（PRD §9.3）。
7. 数据来源必须能落回 `source_refs[].batch_id`，读者可要求复核（PRD §7.2 注）。
8. 免责声明由模板注入，运营不得删改（C7，见 `compliance-copy.md` §1）。

---

## 5. TODO(契约缺口)

以下字段/实体是 20 个栏目位在写作过程中真实需要、但 `data-contract.md` v1.0.0 里**不存在**的口径。模板文件里**没有**使用任何自造字段（见各模板文末同名清单），一律改为「用现有字段承载」或「正文留文字说明」，并在此登记，等 dev/ops 决定是否升 `schema_version`。

| # | 缺口 | 影响的栏目位 | 现状如何承载 | 建议（待确认，不承诺排期） |
|---|---|---|---|---|
| G1 | 隔夜外盘实体（美股三大指数、费半、中概 ADR、A50 夜盘、美元指数、10Y 美债）：`quote` 只覆盖 A 股、`hk_quote` 只覆盖港股，没有外部市场行情实体 | 位01、位02、位04 | 由 `report.subtitle`/`report.headline[].text` 以文字承载数字 | 新增 `external_quote` 实体或扩展 `quote.market` 枚举到 `US`（需同步 `secid` 规则） |
| G2 | 市场级汇总：两市成交额、涨跌家数、指数点位 | 位06、位11、位16、位20 | `report.key_points[].text` 文字承载；指数可用 `quote` 的指数代码（`000001.SH`）但 `board`/`industry`/`limit_up_price` 语义不适用，渲染层需忽略 | 新增 `market_overview` 实体，或明确「指数走 `quote` + 渲染层白名单字段」 |
| G3 | 涨停池行业聚类无板块代码：`limit_up_pool.summary.top_industries[]` 只有 `industry` 名，无 `sector_code`，与 `fund_flow.scope_id` 对不上做「钱和板对不对得上」 | 位06、位10、位16 | 用 `industry` 名做文本匹配，匹配失败则该行不展示联动结论 | `top_industries[]` 增加 `sector_code`（升次版本，可选字段） |
| G4 | A-H 溢价分位数/历史区间：只有 `ah_premium_pct` 当前值，没有分位或均值带宽 | 位02、位17 | 只表述「当前溢价 X%」，分位相关话术整段删除并写「分位不可得」 | 增 `ah_premium_pctile_1y` 或独立的溢价历史序列实体 |
| G5 | 南向「连续净买入天数」：`fund_flow` 无 `consecutive_days` 类字段 | 位02、位12、位17 | 由渲染层按多日批次自算，算不出则删该句（模板用 `{% if %}` 占位不写死数字） | 增 `consecutive_days`（可选）或由引擎在 `note` 内输出结构化串 |
| G6 | 港股指数与期货、当日港股通额度：`hk_quote` 只有个股，无恒指/恒生科技指数、无期货、无额度 | 位02、位07、位17 | 指数用 `hk_quote` 中权重股合成表述，或直接不写指数点位，只写板块涨跌 | 新增 `hk_index` 或复用 `quote` 扩展 `market=HK`；额度另立字段 |
| G7 | 公告与券商晨会摘要：7 实体无 `announcement`，PRD §4.1「盘前要闻」要求按可交易性排序 | 位01 | 并入 `report.headline[]`（`text` + `impact` + `sectors[]`） | 新增 `announcement` 实体（含 `title`/`code`/`type`/`publish_time`/`impact`） |
| G8 | 事件历史类比样本：PRD §4.3「同类型历史事件后 1/3/5 日板块表现」无实体承载 | 位03、位18 | 用 `event.records[].verification_metrics[]` 做验证口径说明，样本数字不写死 | 新增 `event_analog` 视图（引用历史 `event` + `quote` 复算） |
| G9 | AI 算力层 capex 指引、GPU 供给等产业数字 | 位04、位19 | 由 `event.summary`（≤200 字事实）与 `report.key_points[]` 文字承载 | 新增 `industry_metric` 实体（`metric_key`/`value`/`unit`/`period`/`source`） |
| G10 | 早盘增量轮次的 gap 记录：PRD §5.2.2 要求「轮次缺失记 gap」，`quote`/`limit_up_pool` 只有 `source.http_status` 与 `count`，无 gap 列表 | 位06、位09 | 用 `report.data_gaps[].field` 写「轮次缺失」文字，字段名用伪路径描述（如「0900–0945 轮次缺口」） | 增 `x_gap_rounds[]`（`x_` 前缀内部字段，契约 §8 已允许） |
| G11 | 分发回执：公众号 `msgid`、小红书 `note_id`、X `tweet_id`、发布时间 | 全部 20 位（`distribution-plan.md` 依赖） | 目前只能由分发层外部日志记录，`report.rendered` 只有本地文件路径 | 新增 `distribution` 实体（`report_id`/`platform`/`post_id`/`published_at`/`url`），用于效果归因与 SLA 对账 |
| G12 | 长图/九宫格封面文案 | 位01、位11、位16 等长图位 | 从 `report.title`（≤24 字）截取，不另设字段 | 若封面需要独立文案，增 `report.rendered.cover_text`（可选） |

**处理原则**：上表 G1—G12 未闭环前，模板只用现有字段 + 文字兜底；任何「看起来像字段但契约里没有」的占位符都视为缺陷，由模板静态检查（见 §6）拦截。

---

## 6. 模板静态检查口径（交付前必跑）

1. 模板里每个 `{{ }}` 的根对象必须 ∈ `{envelope, report, quote, limit_up_pool, lhb, fund_flow, hk_quote, event}`。
2. `report.` 下的字段必须在 `data-contract.md` §7 逐字段表内；`limit_up_pool.`/`lhb.`/`fund_flow.`/`hk_quote.`/`event.`/`quote.` 同理。
3. 出现 `{{ report.xxx }}` 而 §7 无 `xxx` 即视为契约缺口，必须改写为现有字段 + 文末 TODO。
4. HTML 产物必须通过微信粘贴检查：无 `<style>`、无 `class=`、无 `id=`、无 `:before`/`:after`、无 `<script>`、无外链 URL、无 `@import`，且每个可见元素带独立 `style`。

---

## 7. 与 T1 的衔接与偏差登记

| # | 项 | 处理 |
|---|---|---|
| 1 | PRD §3 明确「特朗普 × 午盘」「人工智能 × 午盘」不出报告 | 本矩阵仍保留 20 位编号，把这两位定义为「静默承接位」，内容降级为宿主栏目的一个小节，不产出独立 `report`；20 位口径不破，发布行为与 PRD 一致 |
| 2 | PRD §5.1 的 SLA 是「首版/定版时刻」，未约束 5 份 `close_review` 的先后 | 采用 18:00（A 股主文）→ 18:05（特朗普）→ 18:10（港股）→ 18:15（AI）→ 18:20（金流）错峰，全部早于 18:30 |
| 3 | 公众号订阅号一天只能群发 1 次 | 主号只群发位16（A 股晚间）与位01（A 股盘前，按单双日与位16 交替），其余专区走「次条并入 / 副号群发 / 社群卡片」，详见 `distribution-plan.md` §2 |
| 4 | commercialization §5 已有 6 版免责文本 | `compliance-copy.md` 的短/中/长三版**逐字符引用** T1 原文，不自创法律措辞 |
| 5 | 北向 `net_amount` 恒为 `null`（契约 §4.2） | 所有涉及北向的栏目位只讲成交额与活跃股集中度，正文不得出现「北向净买入 X 亿」句式；模板内已用 `{% if %}` 规避 |
