{#
  降级底稿：A 股 · 早盘量播（zone=a_share, report_type=open_bell）｜位06 ZA-OB
  触发条件：limit_up_pool 为 null（数据缺失），且 report.data_gaps 含涨停池相关记录
  禁止：评分、排序、个股类表述、方向性表述、单点价格（template_check 的 S08 会扫）
  渲染上下文：envelope / report / fund_flow（可空）
#}
> 本期数据不完整，以下内容不含选股结论

## 数据缺口

{% for g in report.data_gaps %}
- {{ g.field }}：{{ g.reason }}{% if g.since %}（自 {{ g.since }} 起）{% endif %}
{% endfor %}

## 已确认可用的替代信号（只陈述，不推断）

{% for f in fund_flow | default([], true) if f.flow_type == 'main' and f.scope == 'market' %}
{% if f.net_amount is not none %}
- 全市场主力净额 {{ (f.net_amount / 100000000) | round(2) }} 亿元，取数正常
{% endif %}
{% endfor %}
{% for f in fund_flow | default([], true) if f.flow_type == 'northbound' %}
{% if f.turnover_amount is not none %}
- 北向成交额 {{ (f.turnover_amount / 100000000) | round(2) }} 亿元，净额不可得，原因见上方缺口
{% endif %}
{% endfor %}

## 对你今天的影响

- 涨停结构、量比榜、封单额榜本期无法计算，10:00 前不提供新的早盘结构数据。
- 缺口修复后在同一篇内补发，版本号递增；下一期正常播报为 11:35 午盘。

---
（口径见文末·口径说明）

> {{ report.disclaimer }}
