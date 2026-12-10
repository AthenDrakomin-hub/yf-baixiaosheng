{#
  模板：特朗普专区（zone=trump）｜栏目位 位03 / 位08 / 位18
  三种形态由 report.report_type 决定：
    event_flash   09:40 起事件驱动  快讯体（P0/P1，≤600 字）
    pre_market    07:45           夜盘事件簿（时间线 + 映射表 + 观察窗口）
    close_review  18:05           映射复盘 + 72 小时观察清单
  渲染上下文：
    envelope / report
    event     = event.records[]（按 intensity 降序，按 cluster_id 去重）
    quote     = quote.records[]（close_review 验证板块表现时可选）
  硬规则：
    1. intensity 由 intensity_factors 四项求和得出，正文必须能解释，不得写「专家判断」。
    2. 映射不到任何板块的事件只进时间线，不进映射表（PRD §4.3）。
    3. 同一 cluster_id 只发一次 P0，后续增量并入原帖（PRD §5.3）。
#}
{% macro risk_text(t) %}{% if ("偏高" in t or "偏低" in t) and not ("均值" in t or "前值" in t or "分位" in t or "排名" in t) %}{{ t | replace("偏高", "") | replace("偏低", "") }}{% else %}{{ t }}{% endif %}{% endmacro %}
# {{ report.title }}

{% if report.subtitle %}> {{ report.subtitle }}{% endif %}

**一句话结论**：{{ report.conclusion }}

{% if report.report_type == 'event_flash' %}
{% if not event %}
## 今日无重要消息

- 今日无重要消息：事件流正常返回为空，本时段无达标事件。

{% endif %}
{% for e in event %}
{% if loop.index <= 3 %}
## {{ e.event_time }}｜{{ e.title }}

- 事实：{{ e.summary }}
- 强度 {{ e.intensity }}／100（范围 {{ e.intensity_factors.scope_score }} + 力度 {{ e.intensity_factors.magnitude_score }} + 可信 {{ e.intensity_factors.credibility_score }} + 新颖 {{ e.intensity_factors.novelty_score }}）
- 来源：{{ e.source_name }}（{{ e.source_type }}）｜原文：{{ e.source_url }}
- 映射：{% for m in e.mapped_sectors %}{{ m.sector_name }}（{{ m.relation }}，{{ m.direction }}，强度 {{ m.strength }}：{{ m.rationale }}）{% if not loop.last %}；{% endif %}{% endfor %}
- 观察窗口：{{ e.observation_window.start }} → {{ e.observation_window.end }}（{{ e.observation_window.horizon }}）
- 怎么算验证：{{ e.verification_metrics | join('、') }}
{% if e.needs_review %}
> 本条置信度 {{ e.confidence }}，已进人工复核队列，映射结果可能调整。
{% endif %}
{% endif %}
{% endfor %}

{% elif report.report_type == 'pre_market' %}
## 一、夜盘事件时间线（强度降序，不按时效）

{% if not event %}
- 今日无重要消息：夜盘事件流正常返回为空。
{% endif %}
{% for e in event %}
{% if loop.index <= 5 %}
{{ loop.index }}. **{{ e.event_time }}**｜{{ e.title }}｜强度 {{ e.intensity }}｜{{ e.source_name }}
   - {{ e.summary }}
{% endif %}
{% endfor %}

{% if event %}
{% set top = event | sort(attribute='intensity', reverse=true) | first %}
## 二、主事件卡

- 事件：{{ top.title }}（{{ top.event_type }} / {{ top.direction }}）
- 强度分解：范围 {{ top.intensity_factors.scope_score }}（0—40）＋力度 {{ top.intensity_factors.magnitude_score }}（0—30）＋可信 {{ top.intensity_factors.credibility_score }}（0—20）＋新颖 {{ top.intensity_factors.novelty_score }}（0—10）＝ {{ top.intensity_factors.raw_total }}，截断后 {{ top.intensity }}
- 观察窗口：{{ top.observation_window.start }} → {{ top.observation_window.end }}（{{ top.observation_window.horizon }}）
- 验证指标：{{ top.verification_metrics | join('、') }}
{% endif %}

## 三、映射到哪几个板块

{% if not event %}
- 今日无重要消息：无可映射事件，本段不提供板块映射。
{% endif %}
{% for e in event %}
{% if e.mapped_sectors %}
### {{ e.title }}

{% for m in e.mapped_sectors %}
- **{{ m.sector_name }}**（{{ m.sector_code }}）｜关系 {{ m.relation }}｜方向 {{ m.direction }}｜强度 {{ m.strength }}
  - 理由：{{ m.rationale }}
{% endfor %}
{% endif %}
{% endfor %}

## 四、对今天的两句落地判断

{% for kp in report.key_points %}
- {{ kp }}
{% endfor %}

{% else %}
## 一、今日事件复盘

{% if not event %}
- 今日无重要消息：事件流正常返回为空，今日无达标事件。
{% endif %}
{% for e in event %}
{% if loop.index <= 6 %}
### {{ e.event_time }}｜{{ e.title }}（强度 {{ e.intensity }}，{{ e.flash_level }}）

- 映射：{% for m in e.mapped_sectors %}{{ m.sector_name }}（{{ m.direction }}，{{ m.strength }}）{% if not loop.last %}／{% endif %}{% endfor %}
- 观察窗口：{{ e.observation_window.start }} → {{ e.observation_window.end }}（{{ e.observation_window.horizon }}）
- 验证指标：{{ e.verification_metrics | join('、') }}
- 复核状态：{{ e.review_status }}{% if e.needs_review %}（待人工复核）{% endif %}
{% endif %}
{% endfor %}

## 二、未成立的映射

{% for kp in report.key_points %}
- {{ kp }}
{% endfor %}

## 三、未来 72 小时节点

{% if not report.watchlist %}
- 今日无新增观察节点：日历未返回 72 小时内节点。
{% endif %}
{% for w in report.watchlist %}
- {{ w.time }}｜{{ w.item }}｜{{ w.why }}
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
- `{{ g.field }}`：{{ g.reason }}{% if g.since %}（自 {{ g.since }} 起）{% endif %}
{% endfor %}
{% endif %}

---
（口径见文末·口径说明）

> {{ report.disclaimer }}

{#
  ── TODO(契约缺口) ─────────────────────────────────────────────
  - G8 事件历史类比：PRD §4.3 要求「同类型事件后 1/3/5 日板块表现回放」，
    契约无 event_analog 实体，模板不做历史样本表格，只保留 verification_metrics 口径。
  - G2 板块当日实际涨跌：复盘需要「映射板块当日涨跌幅」，quote 只覆盖个股、
    fund_flow 只有净额没有涨跌幅，故复盘表不写「板块实际涨跌幅」数字。
  - G9 AI 产业数字：本模板不涉及。
  - G11 分发回执：无 distribution 实体，快讯不记录 msgid / tweet_id。
#}
