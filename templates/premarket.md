{#
  模板：A股 · 盘前策略（zone=a_share, report_type=pre_market）｜栏目位 位01 ZA-PM
  发布时刻：07:50 首版 / 08:18 公众号定版（SLA 08:20 首版、08:30 定版）
  渲染上下文（render context）：
    envelope        = 统一信封（data-contract §0.2 全部字段）
    report          = report.records[0]（data-contract §7）
    quote           = quote.records[]（上一交易日收盘快照，可空）
    limit_up_pool   = limit_up_pool.records[]（池记录，可空）
    lhb             = lhb.records[]（T-1 龙虎榜，可空）
    event           = event.records[]（夜盘事件，可空）
  约定：
    1. 比率字段契约内已是百分数（18.42 = 18.42%），渲染时直接加 %，不再乘 100。
    2. 金额字段单位为元，展示用「亿」：算术表达式 (v / 100000000) 后接 | round(2)，v 为具体字段路径。
    3. confidence 为 0—1，展示乘 100。
    4. 任何 stale=true 的输入不得写入结论段，只能出现在「数据缺口」。
    5. 免责声明由模板注入，逐字符固定（C7），不得删改。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.key_points %}
## 今天先看这三条

{% for kp in report.key_points %}
{{ loop.index }}. {{ kp }}
{% endfor %}
{% endif %}

{% if report.headline %}
## 隔夜与今晨

{% for h in report.headline %}
- **{{ h.text }}**{% if h.impact == 'positive' %}（利好 {{ h.sectors | join('、') }}）{% elif h.impact == 'negative' %}（利空 {{ h.sectors | join('、') }}）{% elif h.sectors %}（影响 {{ h.sectors | join('、') }}）{% endif %}
{% endfor %}
{% elif report.headline is not none %}
## 隔夜与今晨

- 今日无重要消息：隔夜至发稿未出现达标事件，本段不提供消息面结论。
{% endif %}

{% if report.sectors %}
## 今日主线（{{ report.sectors | length }} 条）

{% for s in report.sectors %}
### 主线 {{ s.rank }}｜{{ s.name }}（{{ s.code }}）· 打分 {{ s.score }}

- 驱动：{{ s.drivers | join('；') }}
- 证据：{{ s.evidence | join('；') }}
{% endfor %}
{% elif report.sectors is not none %}
## 今日主线

- 今日无主线：板块打分未出现领先者，本段不提供主线结论。
{% endif %}

{% if report.picks %}
## 观察标的（{{ report.picks | length }} 只）

{% for p in report.picks %}
**{{ p.name }}（{{ p.code }}）**｜观察窗口 {{ p.horizon }}｜置信度 {{ (p.confidence * 100) | round(0) }}%

- 入选理由：{{ p.reason }}
- 参照区间：{{ p.entry_zone.low }} — {{ p.entry_zone.high }} 元
- 失效条件：{{ p.invalid_conditions | join('；') }}
- 风险标签：{{ p.risk_tags | join('、') }}
{% endfor %}
{% endif %}

{% if report.picks %}
## 竞价预案（09:15—09:25 三问）

{% for p in report.picks %}
- **{{ p.name }}**：高开越过 {{ p.entry_zone.high }} 元按失效条件处理，不追；平开落在 {{ p.entry_zone.low }}—{{ p.entry_zone.high }} 元区间，看 {{ report.sectors[0].name if report.sectors else '主线板块' }} 的量比能否过 3；低开跌破 {{ p.entry_zone.low }} 元，先看是否触发「{{ p.invalid_conditions[0] }}」。
{% endfor %}
{% elif report.picks is not none %}
## 竞价预案（09:15—09:25 三问）

- 今日无观察标的：没有竞价参考位，本段不提供竞价预案。
{% endif %}

{% if report.money_signal %}
## 资金底色

- 情绪温度 {{ report.money_signal.temperature }}／100，状态：{% if report.money_signal.state == 'attack' %}进攻{% elif report.money_signal.state == 'defense' %}防守{% else %}均衡{% endif %}
- 四项分量：主力 5 日 {{ report.money_signal.components.main_net_5d }}、两融 {{ report.money_signal.components.margin_ratio }}、南向 {{ report.money_signal.components.southbound }}、涨停结构 {{ report.money_signal.components.limit_up_structure }}
{% endif %}

## 今日必须知道的风险

{% for r in report.risks %}
- 【{% if r.level == 'high' %}高{% elif r.level == 'medium' %}中{% else %}低{% endif %}】{{ risk_text(r.text) }}（类型：{{ r.type }}）
{% endfor %}

{% if report.watchlist %}
## 今日观察清单

{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜为什么看：{{ w.why }}
{% endfor %}
{% endif %}

{% if report.data_gaps %}
## 数据缺口（已标出，不影响已发布结论）

{% for g in report.data_gaps %}
- `{{ g.field }}`：{{ g.reason }}{% if g.since %}（自 {{ g.since }} 起）{% endif %}
{% endfor %}
{% endif %}

{% if report.source_refs %}
## 数据来源

{% for s in report.source_refs %}
- {{ s.entity }}｜批次 {{ s.batch_id }}｜数据时间 {{ s.data_as_of }}
{% endfor %}
{% endif %}

---
（口径见文末·口径说明）

> {{ report.disclaimer }}

{#
  ── TODO(契约缺口) ─────────────────────────────────────────────
  本模板只使用 data-contract v1.0.0 中存在的字段，以下需求在契约中无对应字段，
  已用现有字段兜底并登记在 content-matrix.md §5：
  - G1 隔夜外盘（美股三大指数/费半/中概 ADR/A50 夜盘/美元/10Y）：无外部市场实体，
    数字只能由 report.subtitle、report.headline[].text 承载，不做结构化表格。
  - G2 市场级汇总（两市成交额、涨跌家数、指数点位）：无 market_overview 实体，
    本模板不展示成交额绝对值，只保留 report.key_points 的文字表述。
  - G7 公告与券商晨会摘要：无 announcement 实体，只能并入 report.headline[]。
  - G11 分发回执（msgid / note_id / tweet_id）：无 distribution 实体，模板不渲染。
  契约补充后，把上面对应段落替换为结构化渲染，并在 §5 标记闭环。
#}
