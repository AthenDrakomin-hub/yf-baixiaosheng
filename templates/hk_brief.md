{#
  模板：港股专区（zone=hk_stock）｜栏目位 位02 / 位07 / 位12 / 位17
  用一个模板覆盖四种 report_type，渲染层按 report.report_type 走分支：
    pre_market   07:55  港股早班车（位02）
    open_bell    09:50  开盘 30 分钟联动（位07）
    midday       11:35  南向半日流向（位12，条件出）
    close_review 18:10  收盘与 A-H 溢价（位17）
  渲染上下文：
    envelope / report
    hk_quote  = hk_quote.records[]（个股 + A-H 关系）
    fund_flow = fund_flow.records[]（flow_type=southbound）
    quote     = quote.records[]（A 股对照，可空）
  排序口径：溢价榜按 ah_premium_pct 降序；南向个股榜按 net_amount 降序。
  币种：港股金额字段单位港元，正文统一写「港元」，不折算（契约 §4.3）。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}（数据截至 {{ envelope.data_as_of }}）{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.report_type == 'pre_market' %}
## 一、隔夜与隐含开盘

{% for h in report.headline %}
{% if loop.index <= 4 %}
- {{ h.text }}{% if h.sectors %}｜影响：{{ h.sectors | join('、') }}{% endif %}
{% endif %}
{% endfor %}

{% set adr = hk_quote | selectattr('adr_implied_open_hkd') | list %}
{% if adr %}
### ADR 折算隐含开盘（港股通活跃标的）

{% for q in adr %}
{% if loop.index <= 10 %}
- {{ q.name }}（{{ q.code }}）｜昨收 {{ q.prev_close_hkd }} 港元｜ADR 隐含 {{ q.adr_implied_open_hkd }} 港元｜{{ q.adr_symbol if q.adr_symbol else '-' }}
{% endif %}
{% endfor %}
{% endif %}

## 二、A-H 溢价：换仓窗口在哪

{% for q in hk_quote | selectattr('ah_premium_pct') | sort(attribute='ah_premium_pct', reverse=true) %}
{% if loop.index <= 5 %}
- **溢价 {{ q.ah_premium_pct }}%**｜{{ q.name }}（{{ q.code }}）H 股 {{ q.price_hkd }} 港元 vs A 股 {{ q.a_share_price }} 元（{{ q.a_share_code }}）｜汇率 {{ q.fx_hkd_cny }}
{% endif %}
{% endfor %}

{% for q in hk_quote | selectattr('ah_premium_pct') | sort(attribute='ah_premium_pct') %}
{% if loop.index <= 3 %}
- 低溢价 {{ q.ah_premium_pct }}%｜{{ q.name }}（{{ q.code }}）｜港股通标的：{% if q.is_hk_connect %}是{% else %}否（不可直接买入）{% endif %}
{% endif %}
{% endfor %}

## 三、南向资金（T-1）

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜通道 {{ f.channel }}｜成交 {{ (f.turnover_amount / 100000000) | round(2) }} 亿港元{% if f.note %}｜口径：{{ f.note }}{% endif %}
{% endfor %}

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'stock' %}
{% if loop.index <= 5 %}
- {{ f.scope_name }}（{{ f.scope_id }}）｜净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜排名 {{ f.rank }}
{% endif %}
{% endfor %}

{% elif report.report_type == 'open_bell' %}
## 一、开盘 30 分钟

{% for q in hk_quote | sort(attribute='amount_hkd', reverse=true) %}
{% if loop.index <= 10 %}
- {{ q.name }}（{{ q.code }}）｜{{ q.price_hkd }} 港元（{{ q.change_pct }}%）｜成交 {{ (q.amount_hkd / 100000000) | round(2) }} 亿港元｜换手 {{ q.turnover_rate if q.turnover_rate is not none else '-' }}%
{% endif %}
{% endfor %}

## 二、两地同标的对照

{% for q in hk_quote | selectattr('a_share_code') %}
{% if loop.index <= 8 %}
- {{ q.name }}：H {{ q.price_hkd }} 港元（{{ q.change_pct }}%）／A {{ q.a_share_price }} 元｜A-H 溢价 {{ q.ah_premium_pct if q.ah_premium_pct is not none else '同时点数据不足' }}%
{% endif %}
{% endfor %}

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 开盘 30 分钟南向净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元
{% endfor %}

{% elif report.report_type == 'midday' %}
## 一、南向半日

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 半日净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜通道 {{ f.channel }}｜成交 {{ (f.turnover_amount / 100000000) | round(2) }} 亿港元
{% endfor %}

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'stock' %}
{% if loop.index <= 10 %}
- {{ f.scope_name }}（{{ f.scope_id }}）｜净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元
{% endif %}
{% endfor %}

## 二、与 A 股的资金方向对照

{% for q in hk_quote | selectattr('a_share_code') %}
{% if loop.index <= 5 %}
- {{ q.name }}：H {{ q.change_pct }}%｜A {{ q.a_share_price }} 元｜溢价 {{ q.ah_premium_pct if q.ah_premium_pct is not none else '—' }}%
{% endif %}
{% endfor %}

{% else %}
## 一、收市与溢价

{% for q in hk_quote | sort(attribute='amount_hkd', reverse=true) %}
{% if loop.index <= 8 %}
- {{ q.name }}（{{ q.code }}）｜{{ q.price_hkd }} 港元（{{ q.change_pct }}%）｜成交 {{ (q.amount_hkd / 100000000) | round(2) }} 亿港元｜PE {{ q.pe_ttm if q.pe_ttm is not none else '-' }}｜PB {{ q.pb if q.pb is not none else '-' }}
{% endif %}
{% endfor %}

### A-H 溢价 Top 5 / Bottom 3

{% for q in hk_quote | selectattr('ah_premium_pct') | sort(attribute='ah_premium_pct', reverse=true) %}
{% if loop.index <= 5 %}
- 高溢价 {{ q.ah_premium_pct }}%｜{{ q.name }}（{{ q.code }}）：H {{ q.price_hkd }} 港元 vs A {{ q.a_share_price }} 元｜汇率 {{ q.fx_hkd_cny }}
{% endif %}
{% endfor %}

{% for q in hk_quote | selectattr('ah_premium_pct') | sort(attribute='ah_premium_pct') %}
{% if loop.index <= 3 %}
- 低溢价 {{ q.ah_premium_pct }}%｜{{ q.name }}（{{ q.code }}）｜港股通：{% if q.is_hk_connect %}是{% else %}否{% endif %}
{% endif %}
{% endfor %}

## 二、南向全日

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜通道 {{ f.channel }}｜成交 {{ (f.turnover_amount / 100000000) | round(2) }} 亿港元
{% endfor %}

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'stock' %}
{% if loop.index <= 10 %}
- {{ f.scope_name }}（{{ f.scope_id }}）｜净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜排名 {{ f.rank }}
{% endif %}
{% endfor %}
{% endif %}

{% if report.sectors %}
## 港股主线强弱

{% for s in report.sectors %}
- **{{ s.name }}**（打分 {{ s.score }}）：{{ s.evidence | join('；') }}
{% endfor %}
{% elif report.sectors is not none %}
## 港股主线强弱

- 今日无主线：三个方向未出现相对强势者，本段不提供主线结论。
{% endif %}

{% if report.picks %}
## 港股观察标的（与 A 股精选去重，同公司只留一条）

{% for p in report.picks %}
- **{{ p.name }}（{{ p.code }}）**｜参照 {{ p.entry_zone.low }} — {{ p.entry_zone.high }} 港元｜{{ p.reason }}
  - 失效条件：{{ p.invalid_conditions | join('；') }}
  - 风险标签：{{ p.risk_tags | join('、') }}
{% endfor %}
{% endif %}

{% if report.watchlist %}
## 观察窗口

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
  - G4 A-H 溢价分位数：只有 ah_premium_pct 当前值，没有分位/历史带宽，
    模板只讲「当前溢价 X%」，不写「近一年低位/高位」。
  - G5 南向连续净买入天数：fund_flow 无 consecutive_days，模板不写「连买 N 天」，
    需要时由 report.key_points 文字承载。
  - G6 港股指数与期货、港股通额度：hk_quote 只有个股，模板不展示恒指点位、
    恒生科技指数、期货与当日额度。
  - G1 隔夜外盘：无外部市场实体，隔夜数字只走 report.headline[].text。
  - G11 分发回执：无 distribution 实体，模板不渲染平台链接。
#}
