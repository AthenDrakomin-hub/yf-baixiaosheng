{#
  模板：A股 · 早盘量比涨停播报（zone=a_share, report_type=open_bell）｜栏目位 位06 ZA-OB
  发布时刻：09:45 首版 / 10:00 定版（SLA 09:45 首版）
  渲染上下文：
    envelope / report
    quote         = quote.records[]（盘中快照，必须带秒级 data_as_of）
    limit_up_pool = limit_up_pool.records[]（盘中增量刷新）
    fund_flow     = fund_flow.records[]（盘中主力净额，可空）
  排序口径（渲染层实现，不改字段）：
    量比榜  = quote.records 按 vol_ratio 降序，取 vol_ratio ≥ 2 的前 10 条
    封单榜  = limit_up_pool.records 中 is_broken=false 的记录，按 seal_amount 降序取前 10
    连板榜  = limit_up_pool.records 按 consecutive_days 降序取前 10
  硬约束：picks 必须写「盘中价」，禁止用昨收价冒充（PRD §5.2.2）。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}（盘中数据截至 {{ envelope.data_as_of }}）{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if limit_up_pool is not none and (limit_up_pool | length) == 0 %}
## 09:45 涨停结构

- **涨停 0 家，炸板 0 家，连板高度 0：当日情绪冰点，接力资金缺席**
- 口径：数据源正常返回空池（非数据缺失），0 家本身是结论，不做缺口处理
- 量比榜、封单额榜：无标的可排序，本期不提供

{% elif limit_up_pool %}
{% set pool = limit_up_pool[0].summary %}
## 09:45 涨停结构

- 涨停 {{ pool.limit_up_count }} 家｜炸板 {{ pool.broken_count }} 家｜炸板率 {{ pool.broken_rate }}%
- 连板高度 {{ pool.max_consecutive }} 板｜封单合计 {{ (pool.total_seal_amount / 100000000) | round(2) }} 亿
- 分布：首板 {{ pool.distribution.first_board }}｜二板 {{ pool.distribution.second_board }}｜三板 {{ pool.distribution.third_board }}｜四板以上 {{ pool.distribution.fourth_plus }}
{% if pool.top_industries %}
- 行业聚类：{% for ind in pool.top_industries %}{{ ind.industry }} {{ ind.count }} 家（最高 {{ ind.max_consecutive }} 板）{% if not loop.last %}；{% endif %}{% endfor %}
{% endif %}
{% endif %}

{% if quote %}
## 量比榜（量比 ≥ 2，前 10）

{% for q in quote | sort(attribute='vol_ratio', reverse=true) %}
{% if loop.index <= 10 and q.vol_ratio >= 2 %}
- **{{ q.name }}（{{ q.code }}）**｜量比 {{ q.vol_ratio }}｜涨 {{ q.change_pct }}%｜现价 {{ q.price }} 元｜换手 {{ q.turnover_rate }}%｜涨速 {{ q.speed_pct if q.speed_pct is not none else '-' }}%
{% endif %}
{% endfor %}
{% endif %}

{% if limit_up_pool %}
## 封单额榜（未炸板，前 10）

{% for r in limit_up_pool | rejectattr('is_broken') | sort(attribute='seal_amount', reverse=true) %}
{% if loop.index <= 10 %}
- **{{ r.name }}（{{ r.code }}）**｜封单 {{ (r.seal_amount / 100000000) | round(2) }} 亿｜封单比 {{ r.seal_ratio }}%｜首封 {{ r.first_seal_time }}｜{{ r.consecutive_days }} 板{% if r.stat_days %}（{{ r.stat_days }} 天 {{ r.stat_boards }} 板）{% endif %}{% if r.reason_tags %}｜{{ r.reason_tags | join('、') }}{% endif %}
{% endif %}
{% endfor %}
{% endif %}

{% if report.sectors %}
## 主线确认（盘前假设 vs 09:45 实际）

{% for s in report.sectors %}
- **{{ s.name }}**｜打分 {{ s.score }}｜{{ s.drivers | join('；') }}｜证据：{{ s.evidence | join('；') }}
{% endfor %}
{% endif %}

{% if report.picks %}
## 盘中观察（价格均为盘中价）

{% for p in report.picks %}
- **{{ p.name }}（{{ p.code }}）**｜盘中参照 {{ p.entry_zone.low }} — {{ p.entry_zone.high }} 元｜{{ p.reason }}
  - 失效条件：{{ p.invalid_conditions | join('；') }}
{% endfor %}
{% endif %}

{% if fund_flow %}
## 钱的方向（盘中主力净额）

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if loop.index <= 5 %}
- {{ f.scope_name }}｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%｜板块涨停 {{ f.limit_up_count }} 家
{% endif %}
{% endfor %}
{% endif %}

## 风险

{% for r in report.risks %}
- 【{% if r.level == 'high' %}高{% elif r.level == 'medium' %}中{% else %}低{% endif %}】{{ risk_text(r.text) }}
{% endfor %}

{% if report.watchlist %}
## 盘中观察点

{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
{% endfor %}
{% endif %}

{% if report.data_gaps %}
## 数据缺口

{% for g in report.data_gaps %}
- `{{ g.field }}`：{{ g.reason }}
{% endfor %}
{% endif %}

---
（口径见文末·口径说明）

> {{ report.disclaimer }}

{#
  ── TODO(契约缺口) ─────────────────────────────────────────────
  - G3 涨停池行业聚类无 sector_code：top_industries[] 只有 industry 名，
    与 fund_flow.scope_id 对不上，本模板只并列展示，不写联动结论。
  - G10 早盘增量轮次的 gap：quote / limit_up_pool 无 gap 列表字段，
    PRD §5.2.2 要求的「轮次缺失记 gap」只能写进 report.data_gaps[].field 的文字描述。
  - G2 市场级汇总（两市成交额、涨跌家数）：无 market_overview 实体，本模板不展示。
  - G12 长图封面文案：无独立字段，取 report.title，不加自造字段。
#}
