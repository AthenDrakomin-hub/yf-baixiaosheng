{#
  模板：金流专区（zone=money_flow）｜栏目位 位05 / 位10 / 位15 / 位20
  并承接 位14（AI 午间静默位）的「AI 链资金」小节
  四种形态由 report.report_type 决定：
    pre_market   07:52  资金先手（昨日全量）
    open_bell    09:50  主力 30 分钟净额榜
    midday       11:38  半日资金结构
    close_review 18:20  情绪温度与择时状态
  渲染上下文：
    envelope / report
    fund_flow = fund_flow.records[]（main / northbound / southbound / margin / etf）
    quote     = quote.records[]（个股净额配套行情，可空）
  硬约束（契约 §4.2）：
    北向 net_amount 恒为 null、net_buy_available 恒为 false、data_granularity 恒为 daily。
    正文不得出现「北向净买入 X 亿」；只能讲 turnover_amount 趋势与 top_active 集中度。
#}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}（数据截至 {{ envelope.data_as_of }}）{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.money_signal %}
## 一、情绪温度

- 今日 {{ report.money_signal.temperature }}／100｜状态：{% if report.money_signal.state == 'attack' %}进攻{% elif report.money_signal.state == 'defense' %}防守{% else %}均衡{% endif %}

{% if report.report_type == 'close_review' %}
- 四个分量（逐项可复算）：主力 5 日 {{ report.money_signal.components.main_net_5d }}｜两融 {{ report.money_signal.components.margin_ratio }}｜南向 {{ report.money_signal.components.southbound }}｜涨停结构 {{ report.money_signal.components.limit_up_structure }}
- 温度只回答仓位档位，不回答买哪只；与主线冲突时以主线失效条件为准。
{% endif %}
{% endif %}

{% if report.report_type != 'open_bell' %}
## 二、主力净额（三级）

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'market' %}
- 全市场：净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%{% if f.cumulative_net_5d %}｜5 日累计 {{ (f.cumulative_net_5d / 100000000) | round(2) }} 亿{% endif %}
{% endfor %}

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if loop.index <= 5 %}
- 板块 {{ f.rank if f.rank else loop.index }}｜{{ f.scope_name }}（{{ f.scope_id }}）｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%｜成分 {{ f.constituent_count if f.constituent_count else '-' }} 家、涨停 {{ f.limit_up_count if f.limit_up_count is not none else '-' }} 家
{% endif %}
{% endfor %}

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'stock' %}
{% if loop.index <= 10 %}
- 个股 {{ f.scope_name }}（{{ f.scope_id }}）｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%
{% endif %}
{% endfor %}
{% else %}
## 二、开盘 30 分钟板块净额 Top 5

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if loop.index <= 5 %}
- {{ f.scope_name }}｜净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜净占比 {{ f.net_ratio }}%｜涨停 {{ f.limit_up_count }} 家
{% endif %}
{% endfor %}

## 三、净额与涨幅背离

{% for q in quote | sort(attribute='change_pct', reverse=true) %}
{% if loop.index <= 5 %}
- {{ q.name }}（{{ q.code }}）｜涨 {{ q.change_pct }}%｜量比 {{ q.vol_ratio }}｜换手 {{ q.turnover_rate }}%
{% endif %}
{% endfor %}
{% endif %}

{% if report.report_type != 'open_bell' %}
## 三、两融温度（T-1 披露）

{% for f in fund_flow if f.flow_type == 'margin' %}
- 融资余额 {{ (f.margin_balance / 100000000) | round(2) }} 亿｜融资买入 {{ (f.margin_buy_amount / 100000000) | round(2) }} 亿｜买入占成交 {{ f.margin_buy_ratio }}%｜融券余额 {{ (f.short_balance / 100000000) | round(2) }} 亿
{% endfor %}

## 四、北向：口径先说清

{% for f in fund_flow if f.flow_type == 'northbound' %}
- 口径：{{ f.note if f.note else '北向实时净买入自 2024-08-19 起停止披露，仅有日频成交额与十大活跃股' }}
- 成交额 {{ (f.turnover_amount / 100000000) | round(2) }} 亿｜粒度 {{ f.data_granularity }}｜净买入可得：{% if f.net_buy_available %}是{% else %}否{% endif %}
{% if f.top_active %}
- 十大活跃股（按成交额）：{% for t in f.top_active %}{{ t.name }}（{{ (t.turnover_amount / 100000000) | round(2) }} 亿）{% if not loop.last %}、{% endif %}{% endfor %}
{% elif f.top_active is not none %}
- 今日无活跃股：接口正常返回空列表。
{% endif %}
{% endfor %}

## 五、南向

{% for f in fund_flow if f.flow_type == 'southbound' and f.scope == 'market' %}
- 净买 {{ (f.net_amount / 100000000) | round(2) }} 亿港元｜通道 {{ f.channel }}｜成交 {{ (f.turnover_amount / 100000000) | round(2) }} 亿港元
{% endfor %}

## 六、ETF 份额

{% for f in fund_flow if f.flow_type == 'etf' %}
{% if loop.index <= 6 %}
- {{ f.scope_name }}（{{ f.scope_id }}）｜总份额 {{ f.share_total }}｜日变化 {{ f.share_change }}｜成交 {{ (f.turnover_amount / 100000000) | round(2) }} 亿
{% endif %}
{% endfor %}
{% endif %}

{% if report.report_type == 'midday' %}
## AI 链资金（午间承接，晚间在位19 展开）

{% for f in fund_flow if f.flow_type == 'main' and f.scope == 'sector' %}
{% if f.scope_name in ['光模块', 'CPO', 'PCB', '液冷', 'IDC', '算力', 'AI应用', '半导体设备'] %}
- {{ f.scope_name }}｜半日净额 {{ (f.net_amount / 100000000) | round(2) }} 亿｜涨停 {{ f.limit_up_count }} 家
{% endif %}
{% endfor %}
{% endif %}

{% if report.key_points %}
## 判断依据

{% for kp in report.key_points %}
- {{ kp }}
{% endfor %}
{% endif %}

## 观察清单

{% if report.watchlist %}
{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
{% endfor %}
{% elif report.watchlist is not none %}
- 今日无观察节点：日历未返回 72 小时内节点。
{% endif %}

{% if report.data_gaps %}
## 数据缺口

{% for g in report.data_gaps %}
- `{{ g.field }}`：{{ g.reason }}{% if g.since %}（自 {{ g.since }} 起）{% endif %}
{% endfor %}
{% endif %}

{% if report.source_refs and report.report_type == 'close_review' %}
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
  - G2 市场级汇总：全市场成交额、涨跌家数无实体；「全市场净额」用
    fund_flow(flow_type=main, scope=market) 承载，成交额绝对值不展示。
  - G3 板块涨停家数与本模板的板块净额可并列，但 top_industries 无 sector_code，
    与 scope_id 对不上，故只并列展示不做联动结论。
  - G5 南向连续净买入天数：无 consecutive_days 字段，模板不写「连买 N 天」。
  - G9 AI 链分层：无 layer 字段，模板用 scope_name 白名单匹配（写死在上面的
    「AI 链资金」小节），这是文案口径而非新字段；契约补 layer 后改为按字段筛选。
  - G11 分发回执：无 distribution 实体，模板不渲染平台链接。
#}
