{#
  模板：人工智能专区（zone=ai）｜栏目位 位04 / 位09 / 位19
  三种形态由 report.report_type 决定：
    pre_market   07:58  AI 催化日历（条件出）
    open_bell    09:48  AI 链开盘异动（条件出）
    close_review 18:15  AI 雷达：算力—模型—应用
  渲染上下文：
    envelope / report
    event     = event.records[]（event_type ∈ capex/earnings/product/regulation/chip_export）
    fund_flow = fund_flow.records[]（按 scope_name 区分算力/模型/应用细分板块）
    quote     = quote.records[]（异动个股）
  分层口径：三层归属由 report.sectors[].drivers / name 文案承载，契约无 layer 字段（见文末 G9）。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}（数据截至 {{ envelope.data_as_of }}）{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.report_type == 'pre_market' %}
## 一、未来 14 天催化日历

{% if not report.watchlist %}
- 今日无新增观察节点：日历未返回 14 天内节点。
{% endif %}
{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜为什么看：{{ w.why }}
{% endfor %}

{% for e in event %}
{% if loop.index <= 5 %}
## {{ e.event_time }}｜{{ e.title }}（{{ e.event_type }}）

- {{ e.summary }}
- 强度 {{ e.intensity }}｜映射：{% for m in e.mapped_sectors %}{{ m.sector_name }}（{{ m.strength }}）{% if not loop.last %}／{% endif %}{% endfor %}
{% endif %}
{% endfor %}

{% elif report.report_type == 'open_bell' %}
## 一、开盘 15 分钟异动

{% for q in quote | sort(attribute='change_pct', reverse=true) %}
{% if loop.index <= 8 %}
- {{ q.name }}（{{ q.code }}）｜涨 {{ q.change_pct }}%｜量比 {{ q.vol_ratio }}｜成交 {{ (q.amount / 100000000) | round(2) }} 亿｜行业 {{ q.industry if q.industry else '-' }}
{% endif %}
{% endfor %}

## 二、钱进了哪一层

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if loop.index <= 5 %}
- {{ f.scope_name }}｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%｜涨停 {{ f.limit_up_count }} 家｜5 日 {{ (f.cumulative_net_5d / 100000000) | round(2) }} 亿
{% endif %}
{% endfor %}

{% else %}
## 一、算力层（capex → 供给 → 五条细分）

{% for s in report.sectors %}
{% if loop.index <= 3 %}
- **{{ s.name }}**（{{ s.code }}）· 打分 {{ s.score }}：{{ s.drivers | join('；') }}｜证据：{{ s.evidence | join('；') }}
{% endif %}
{% endfor %}
{% if not report.sectors %}
- 今日无主线：算力层各细分未出现领先者，本段不提供主线结论。
{% endif %}

## 二、模型层（发布与榜单）

{% if not event or not (event | selectattr('event_type', 'equalto', 'product') | list) %}
- 今日无重要消息：模型层无达标发布。
{% endif %}
{% for e in event if e.event_type == 'product' %}
{% if loop.index <= 4 %}
- {{ e.event_time }}｜{{ e.title }}｜{{ e.summary }}
{% endif %}
{% endfor %}

## 三、应用层（订单、渗透率、监管）

{% if not event or not (event | selectattr('event_type', 'equalto', 'regulation') | list) %}
- 今日无重要消息：应用层无达标监管或订单事件。
{% endif %}
{% for e in event if e.event_type == 'regulation' %}
{% if loop.index <= 3 %}
- {{ e.event_time }}｜{{ e.title }}｜映射：{% for m in e.mapped_sectors %}{{ m.sector_name }}（{{ m.direction }}）{% if not loop.last %}／{% endif %}{% endfor %}
{% endif %}
{% endfor %}

## 四、产业链传导（海外节点 → A 股环节）

{% if not report.sectors %}
- 今日无主线：传导链未出现领先环节，本段不提供传导判断。
{% endif %}
{% for s in report.sectors %}
- {{ s.name }}：{{ s.evidence | join('；') }}
{% endfor %}

## 五、催化日历（未来 14 天）

{% if not report.watchlist %}
- 今日无新增观察节点：日历未返回 14 天内节点。
{% endif %}
{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
{% endfor %}
{% endif %}

{% if report.picks %}
## 观察标的（带失效条件）

{% for p in report.picks %}
- **{{ p.name }}（{{ p.code }}）**｜{{ p.horizon }}｜参照 {{ p.entry_zone.low }} — {{ p.entry_zone.high }} 元
  - 理由：{{ p.reason }}
  - 失效条件：{{ p.invalid_conditions | join('；') }}
  - 风险标签：{{ p.risk_tags | join('、') }}
{% endfor %}
{% endif %}

{% if report.risks %}
## 风险

{% for r in report.risks %}
- 【{% if r.level == 'high' %}高{% elif r.level == 'medium' %}中{% else %}低{% endif %}】{{ risk_text(r.text) }}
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
  - G9 产业数字与分层标识：契约没有 industry_metric 实体，也没有 layer 字段，
    算力 capex、GPU 供给、渗透率等数字只能由 event.summary、report.key_points、
    sectors[].drivers/evidence 的文字承载；三层归属靠 sectors 排序与文案表达。
  - G2 板块涨跌幅：AI 三层强弱只能用 fund_flow 净额与 sectors[].score 表达，
    契约无板块涨跌幅字段。
  - G1 隔夜海外 AI 标的：无外部市场实体，隔夜异动只走 report.subtitle / headline。
  - G11 分发回执：无 distribution 实体，模板不渲染平台链接。
#}
