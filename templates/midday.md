{#
  模板：A股 · 午盘综述（zone=a_share, report_type=midday）｜栏目位 位11 ZA-MD
  并承接 位13（特朗普午间静默位）的「海外变量」小节
  发布时刻：11:35（SLA 11:45）
  渲染上下文：
    envelope / report
    limit_up_pool = limit_up_pool.records[]（11:30 快照，可空）
    fund_flow     = fund_flow.records[]（半日主力 + 南向，可空）
    event         = event.records[]（夜盘至 11:30 的事件，用于「海外变量」小节，可空）
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}（半日数据截至 {{ envelope.data_as_of }}）{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if limit_up_pool is not none and (limit_up_pool | length) == 0 %}
## 上午盘面

- **涨停 0 家，炸板 0 家，连板高度 0：上午无接力标的，情绪处于冰点**
- 口径：数据源正常返回空池（非数据缺失），0 家本身是结论，不做缺口处理

{% elif limit_up_pool %}
{% set pool = limit_up_pool[0].summary %}
## 上午盘面

- 涨停 {{ pool.limit_up_count }} 家｜炸板 {{ pool.broken_count }} 家｜炸板率 {{ pool.broken_rate }}%｜连板高度 {{ pool.max_consecutive }} 板
- 封单合计 {{ (pool.total_seal_amount / 100000000) | round(2) }} 亿｜首板 {{ pool.distribution.first_board }} 家、二板 {{ pool.distribution.second_board }} 家、三板 {{ pool.distribution.third_board }} 家、四板以上 {{ pool.distribution.fourth_plus }} 家
{% endif %}

{% if report.sectors %}
## 主线半日成绩单

{% for s in report.sectors %}
- **{{ s.name }}**（打分 {{ s.score }}）：{{ s.evidence | join('；') }}
{% endfor %}
{% endif %}

{% if fund_flow %}
## 半日资金结构

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if loop.index <= 5 %}
- {{ f.scope_name }}｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%｜5 日累计 {{ (f.cumulative_net_5d / 100000000) | round(2) }} 亿｜板块涨停 {{ f.limit_up_count }} 家
{% endif %}
{% endfor %}

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 南向半日净买 {{ (f.net_amount / 100000000) | round(2) }} 亿（{{ f.channel }}，币种见口径说明）
{% endfor %}
{% endif %}

{% if event %}
## 海外变量（午间只看增量）

{% for e in event %}
{% if loop.index <= 2 %}
- {{ e.event_time }}｜{{ e.title }}｜强度 {{ e.intensity }}｜映射：{% for m in e.mapped_sectors %}{{ m.sector_name }}（{{ m.direction }}，{{ m.strength }}）{% if not loop.last %} / {% endif %}{% endfor %}
  - 事实：{{ e.summary }}
{% endif %}
{% endfor %}

> 本节的映射待 18:05 晚间复盘逐条验证，午盘不下最终判断。
{% endif %}

{% if report.watchlist %}
## 午后三个观察点

{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
{% endfor %}
{% endif %}

## 风险

{% for r in report.risks %}
- 【{% if r.level == 'high' %}高{% elif r.level == 'medium' %}中{% else %}低{% endif %}】{{ risk_text(r.text) }}
{% endfor %}

{% if report.data_gaps %}
## 数据缺口

{% for g in report.data_gaps %}
- `{{ g.field }}`：{{ g.reason }}{% if g.since %}（自 {{ g.since }} 起）{% endif %}
{% endfor %}
{% endif %}

---
（口径见文末·口径说明）

> {{ report.disclaimer }}

{#
  ── TODO(契约缺口) ─────────────────────────────────────────────
  - G2 市场级汇总：上午成交额、涨跌家数无实体承载，本模板的「上午盘面」只写
    涨停池口径（limit_up_pool.summary）与资金口径（fund_flow），不写成交额绝对值。
  - G6 港股指数/期货：午盘联动只在位12 处理，本模板不引用港股指数点位。
  - G9 AI 产业数字：午盘 AI 资金承接放在位15，本模板不重复。
#}
