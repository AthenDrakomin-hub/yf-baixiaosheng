{#
  模板：A股 · 晚间复盘（zone=a_share, report_type=close_review）｜栏目位 位16 ZA-CR
  发布时刻：18:00 首版（SLA 18:30）｜公众号主号群发主文
  渲染上下文：
    envelope / report
    limit_up_pool = limit_up_pool.records[]（全天池）
    lhb           = lhb.records[]（T+0 龙虎榜，17:00—17:40 可用）
    fund_flow     = fund_flow.records[]（主力/两融/北向/南向/ETF）
    event         = event.records[]（当日事件，用于复盘引用）
  排序口径（渲染层实现）：
    封单榜 = is_broken=false 按 seal_amount 降序前 10
    龙虎榜净买榜 = lhb.records 按 net_buy 降序前 10
    龙虎榜背离 = institution_net > 0 且 broker_seat_net < 0
    席位抱团 = seats 中同 seat_type 出现次数 ≥ 3 的标的
  硬约束：lhb 未就绪时本模板「龙虎榜」段整体替换为留位说明，不猜数（PRD §5.2.4 步2）。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.key_points %}
## 今天的三条结论

{% for kp in report.key_points %}
{{ loop.index }}. {{ kp }}
{% endfor %}
{% endif %}

{% if limit_up_pool %}
{% set pool = limit_up_pool[0].summary %}
## 涨停结构：情绪处在哪一段

- 涨停 {{ pool.limit_up_count }} 家｜炸板 {{ pool.broken_count }} 家｜炸板率 {{ pool.broken_rate }}%
- 连板高度 {{ pool.max_consecutive }} 板｜封单合计 {{ (pool.total_seal_amount / 100000000) | round(2) }} 亿
- 连板分布：首板 {{ pool.distribution.first_board }} 家｜二板 {{ pool.distribution.second_board }} 家｜三板 {{ pool.distribution.third_board }} 家｜四板以上 {{ pool.distribution.fourth_plus }} 家
{% if pool.top_industries %}
- 行业聚类（按涨停家数）：{% for ind in pool.top_industries %}{{ ind.industry }} {{ ind.count }} 家、最高 {{ ind.max_consecutive }} 板{% if not loop.last %}；{% endif %}{% endfor %}
{% endif %}

### 封单额 Top 10（谁在锁仓）

{% for r in limit_up_pool | rejectattr('is_broken') | sort(attribute='seal_amount', reverse=true) %}
{% if loop.index <= 10 %}
- {{ r.name }}（{{ r.code }}）｜{{ r.consecutive_days }} 板｜封单 {{ (r.seal_amount / 100000000) | round(2) }} 亿｜封单比 {{ r.seal_ratio }}%｜首封 {{ r.first_seal_time }}｜换手 {{ r.turnover_rate }}%
{% endif %}
{% endfor %}

### 炸板清单（接力失败的那批）

{% for r in limit_up_pool | selectattr('is_broken') %}
{% if loop.index <= 8 %}
- {{ r.name }}（{{ r.code }}）｜炸板 {{ r.broken_count }} 次｜首次封板 {{ r.first_seal_time }}｜收涨 {{ r.change_pct }}%｜行业 {{ r.industry if r.industry else '-' }}
{% endif %}
{% endfor %}
{% endif %}

{% if lhb %}
## 龙虎榜：谁在买，谁在卖

{% for r in lhb | sort(attribute='net_buy', reverse=true) %}
{% if loop.index <= 10 %}
- **{{ r.name }}（{{ r.code }}）**｜收 {{ r.close_price }} 元（{{ r.change_pct }}%）｜上榜原因：{{ r.reason }}
  - 净买 {{ (r.net_buy / 100000000) | round(2) }} 亿（占成交 {{ r.net_ratio }}%）｜机构 {{ (r.institution_net / 100000000) | round(2) }} 亿｜北向 {{ (r.northbound_net / 100000000) | round(2) }} 亿｜游资席位 {{ (r.broker_seat_net / 100000000) | round(2) }} 亿
  {% if r.seat_agreement %}  - 买方前五同类型席位 {{ r.seat_agreement }} 个（抱团度）{% endif %}

  {% for s in r.seats %}
  {% if loop.index <= 4 %}
  - {{ s.side }}｜{{ s.rank }}｜{{ s.seat_name }}（{% if s.seat_type == 'institution' %}机构{% elif s.seat_type == 'northbound' %}北向{% else %}营业部{% endif %}）｜买 {{ (s.buy / 100000000) | round(2) }} 亿｜卖 {{ (s.sell / 100000000) | round(2) }} 亿｜净 {{ (s.net / 100000000) | round(2) }} 亿
  {% endif %}
  {% endfor %}
{% endif %}
{% endfor %}

### 机构与游资背离

{% for r in lhb if r.institution_net > 0 and r.broker_seat_net < 0 %}
- {{ r.name }}（{{ r.code }}）：机构净买 {{ (r.institution_net / 100000000) | round(2) }} 亿，营业部净卖 {{ (r.broker_seat_net / 100000000) | round(2) }} 亿，明日看谁赢
{% endfor %}
{% else %}
## 龙虎榜：留位待补

龙虎榜 T+0 数据在 17:00—17:40 之间浮动，本版发布时尚未就绪，本节留位；就绪后在同一篇内补发（不覆盖版本号，`version` 递增）。
{% endif %}

{% if report.sectors %}
## 板块主线（明日延续还是切换）

{% for s in report.sectors %}
- **{{ s.name }}**（{{ s.code }}）· 打分 {{ s.score }}
  - 驱动：{{ s.drivers | join('；') }}
  - 证据：{{ s.evidence | join('；') }}
{% endfor %}
{% endif %}

{% if report.picks %}
## 个股观察（不是推荐，是带失效条件的跟踪项）

{% for p in report.picks %}
**{{ p.name }}（{{ p.code }}）**｜{{ p.horizon }}｜置信度 {{ (p.confidence * 100) | round(0) }}%

- 入选理由：{{ p.reason }}
- 参照区间：{{ p.entry_zone.low }} — {{ p.entry_zone.high }} 元
- 失效条件：{{ p.invalid_conditions | join('；') }}
- 风险标签：{{ p.risk_tags | join('、') }}
{% endfor %}
{% elif report.picks is not none %}
## 个股观察

- 今日无观察标的：入选条件全部未满足，本段不提供标的。
{% endif %}

{% if report.money_signal %}
## 情绪温度与仓位

- 今日温度 {{ report.money_signal.temperature }}／100，状态：{% if report.money_signal.state == 'attack' %}进攻{% elif report.money_signal.state == 'defense' %}防守{% else %}均衡{% endif %}
- 分量：主力 5 日 {{ report.money_signal.components.main_net_5d }}、两融 {{ report.money_signal.components.margin_ratio }}、南向 {{ report.money_signal.components.southbound }}、涨停结构 {{ report.money_signal.components.limit_up_structure }}
- 读法：温度只调仓位档位，不决定买哪只；温度与主线方向冲突时，以主线的失效条件为准。
{% endif %}

## 明日三个风险

{% for r in report.risks %}
- 【{% if r.level == 'high' %}高{% elif r.level == 'medium' %}中{% else %}低{% endif %}｜{{ r.type }}】{{ risk_text(r.text) }}
{% endfor %}

{% if report.watchlist %}
## 明日观察清单

{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
{% endfor %}
{% endif %}

{% if report.data_gaps %}
## 数据缺口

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
  - G3 行业聚类无 sector_code：top_industries[] 只有 industry 文本，模板不写
    「板块资金与涨停家数对得上」这类需要 sector_code 关联的结论。
  - G2 市场级汇总（两市成交额、涨跌家数）：无实体，本模板不展示成交额绝对值，
    如需展示须在 report.key_points 用文字承载。
  - G8 事件历史类比样本：无 event_analog 实体，模板不做历史回放段落。
  - G11 分发回执：无 distribution 实体，模板不渲染平台链接。
  - G12 长图封面文案：取 report.title，不新增字段。
#}
