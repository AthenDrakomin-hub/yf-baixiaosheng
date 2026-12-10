# YF 智能财经百晓生 · 数据契约（Data Contract v1.0）

> v1.1 增补草案见 data-contract-v1.1-draft.md（未生效）

| 项 | 值 |
|---|---|
| 契约版本 | `1.0.0`（破坏性变更升主版本，新增可选字段升次版本） |
| 状态 | 冻结。dev 与 design 的唯一对接口径，任何字段争议以本文为准 |
| 读者 | 后端（采集/引擎）、前端（控制台）、设计（渲染模板）、数据（源对接） |
| 配套 | 源与字段的原始映射见 `D:\自动化任务\yf-finance-hub\docs\data-sources.md`；业务语义见 `D:\自动化任务\yf-finance-hub\docs\PRD.md` |
| 命名 | 全部 `snake_case`；金额统一「元」，港股金额统一「港元」并在字段注释标注；比率统一百分数（`12.34` 表示 12.34%），**不用小数**；时间统一 ISO 8601 带时区 |

---

## 0. 通用约定

### 0.1 命名与类型

| 约定 | 规则 |
|---|---|
| 类型 | `string` / `number` / `integer` / `boolean` / `array<T>` / `object` / `enum` / `null` |
| 可空 | 类型写 `T\|null`；**可空字段必须显式传 `null`，不得省略键**（前端按 key 存在性渲染，省略会导致列错位） |
| 精度 | 价格、比率保留 2 位小数；金额保留 2 位小数但允许科学计数法以外的整数；成交额建议整数（元） |
| 代码格式 | A 股 6 位数字字符串（`"600036"`），港股 5 位（`"00700"`），指数 `"000001.SH"` |
| 市场枚举 | A 股 `SH` / `SZ` / `BJ`；港股 `HK`；美股 `US` |
| 时间 | `2026-12-10T10:03:12+08:00`；纯日期 `2026-12-10`；时分秒 `09:31:05` |
| 空值语义 | `null` = 该字段本次不可得；`0` = 确实为 0；两者不可混用 |
| 币种 | 金额字段若为港元，字段名后缀 `_hkd`；人民币不加后缀（默认 CNY） |

### 0.2 统一信封（envelope）

所有实体输出都包在同一个信封里，落盘格式为 JSON Lines（一行一个信封）。

```json
{
  "schema_version": "1.0.0",
  "entity": "quote",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-100312-a_share-quote-01",
  "data_as_of": "2026-12-10T10:03:12+08:00",
  "produced_at": "2026-12-10T10:03:14+08:00",
  "stale": false,
  "source": {
    "name": "eastmoney_push2_clist",
    "endpoint": "https://push2.eastmoney.com/api/qt/clist/get",
    "fallback_used": false,
    "http_status": 200,
    "latency_ms": 214
  },
  "count": 2,
  "records": []
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `schema_version` | string | 契约版本，消费方据此兼容 | `"1.0.0"` |
| `entity` | enum | 实体名，7 选 1：`quote`/`limit_up_pool`/`lhb`/`fund_flow`/`hk_quote`/`event`/`report` | `"quote"` |
| `zone` | enum | 专区：`a_share`/`hk_stock`/`trump`/`ai`/`money_flow` | `"a_share"` |
| `trade_date` | string(date) | 该批数据归属交易日（非自然日） | `"2026-12-10"` |
| `batch_id` | string | 批次唯一号，格式 `{YYYYMMDD}-{HHMMSS}-{zone}-{entity}-{seq}`，用于幂等与回溯 | `"20261210-100312-a_share-quote-01"` |
| `data_as_of` | string(datetime) | **数据本身的时间**（行情时间戳 / 源返回时间），不是抓取时间 | `"2026-12-10T10:03:12+08:00"` |
| `produced_at` | string(datetime) | 本地生成时间 | `"2026-12-10T10:03:14+08:00"` |
| `stale` | boolean | 是否超过时效阈值。`true` 时数据可展示、**不可进入 `report.conclusion`** | `false` |
| `source` | object | 来源与链路信息，见下 | — |
| `count` | integer | `records` 长度，用于对账 | `2` |
| `records` | array<object> | 实体记录，结构由 `entity` 决定 | — |

`source` 子对象：

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `name` | string | 数据源标识（与 `data-sources.md` 的 `source_id` 一致） | `"eastmoney_push2_clist"` |
| `endpoint` | string | 实际请求 URL（已脱敏 token） | `"https://push2.eastmoney.com/api/qt/clist/get"` |
| `fallback_used` | boolean | 是否使用了备用源 | `false` |
| `http_status` | integer\|null | HTTP 状态码 | `200` |
| `latency_ms` | integer\|null | 端到端耗时 | `214` |

### 0.3 时效阈值（决定 `stale`）

| 实体 | 时段 | 阈值 |
|---|---|---|
| `quote` | 盘中 09:30—15:00 | 5s |
| `quote` | 盘前/盘后 | 30min |
| `limit_up_pool` | 盘中 | 90s |
| `hk_quote` | 港股盘中 09:30—16:00 | 10s |
| `fund_flow`（南向） | 盘中 | 5min |
| `lhb` | 每日 | 24h（T+1 数据，只要日期对即可） |
| `event` | 全时段 | 10min（`ingest_time` 与 `data_as_of` 差） |
| `report` | 全时段 | 按 SLA 判定（见 PRD §5.1） |

### 0.4 关联键

| 关联 | 键 |
|---|---|
| 跨实体关联同一只股票 | `code` + `market` + `trade_date` |
| 报告引用输入 | `report.report_id` ← `report.source_refs[].batch_id` |
| 事件关联到板块 | `event.mapped_sectors[].sector_code` ← `fund_flow.scope_id`（scope=sector 时） |
| 渲染产物关联报告 | `report.rendered.*` 中记录 `report_id` + `version` |

---

## 1. `quote`（A 股行情快照）

**用途**：所有 A 股判断的原子数据。一次批量接口返回多只，`records` 为数组。

```json
{
  "schema_version": "1.0.0",
  "entity": "quote",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-100312-a_share-quote-01",
  "data_as_of": "2026-12-10T10:03:12+08:00",
  "produced_at": "2026-12-10T10:03:14+08:00",
  "stale": false,
  "source": {"name": "eastmoney_push2_clist", "endpoint": "https://push2.eastmoney.com/api/qt/clist/get", "fallback_used": false, "http_status": 200, "latency_ms": 214},
  "count": 1,
  "records": [{
    "ts": "2026-12-10T10:03:12+08:00",
    "code": "600036",
    "market": "SH",
    "secid": "1.600036",
    "name": "招商银行",
    "price": 38.62,
    "prev_close": 38.10,
    "open": 38.25,
    "high": 38.80,
    "low": 38.11,
    "change_pct": 1.36,
    "change_amt": 0.52,
    "volume": 412345,
    "amount": 1587230000.00,
    "amplitude_pct": 1.81,
    "turnover_rate": 0.42,
    "vol_ratio": 1.08,
    "speed_pct": 0.05,
    "limit_up_price": 41.91,
    "limit_down_price": 34.29,
    "is_limit_up": false,
    "is_limit_down": false,
    "pe_ttm": 6.12,
    "pb": 0.92,
    "total_mv": 974300000000.00,
    "float_mv": 512100000000.00,
    "board": "main",
    "industry": "银行",
    "industry_std": "SW",
    "suspended": false
  }]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `ts` | string(datetime) | 行情时间戳（源端） | `"2026-12-10T10:03:12+08:00"` |
| `code` | string | 证券代码，6 位 | `"600036"` |
| `market` | enum | `SH`/`SZ`/`BJ` | `"SH"` |
| `secid` | string | 东财统一标识 `{1沪|0深|0北?}.{code}`，港股为 `116.{code}` | `"1.600036"` |
| `name` | string | 证券简称 | `"招商银行"` |
| `price` | number | 最新价（元） | `38.62` |
| `prev_close` | number | 昨收 | `38.10` |
| `open` | number\|null | 今开（集合竞价前为 `null`） | `38.25` |
| `high` | number\|null | 最高 | `38.80` |
| `low` | number\|null | 最低 | `38.11` |
| `change_pct` | number | 涨跌幅（%） | `1.36` |
| `change_amt` | number | 涨跌额（元） | `0.52` |
| `volume` | integer | 成交量（**手**，1 手 = 100 股） | `412345` |
| `amount` | number | 成交额（元） | `1587230000.00` |
| `amplitude_pct` | number | 振幅（%） | `1.81` |
| `turnover_rate` | number | 换手率（%） | `0.42` |
| `vol_ratio` | number | **量比**＝当日累计成交量 ÷ 过去 5 日同时段平均成交量 | `1.08` |
| `speed_pct` | number\|null | 涨速（近 5 分钟涨幅，%） | `0.05` |
| `limit_up_price` | number | 涨停价，`round(prev_close × (1 + 限制比例), 2)` | `41.91` |
| `limit_down_price` | number | 跌停价 | `34.29` |
| `is_limit_up` | boolean | `price ≥ limit_up_price`（浮点容差 0.005） | `false` |
| `is_limit_down` | boolean | `price ≤ limit_down_price` | `false` |
| `pe_ttm` | number\|null | 市盈率 TTM，亏损为 `null` | `6.12` |
| `pb` | number\|null | 市净率 | `0.92` |
| `total_mv` | number\|null | 总市值（元） | `974300000000.00` |
| `float_mv` | number\|null | 流通市值（元） | `512100000000.00` |
| `board` | enum | `main`主板 / `gem`创业板 / `star`科创板 / `bse`北交所 / `st`风险警示 | `"main"` |
| `industry` | string\|null | 所属行业名 | `"银行"` |
| `industry_std` | enum | 行业分类口径：`SW`申万 / `EM`东财 / `CSRC`证监会 | `"SW"` |
| `suspended` | boolean | 是否停牌 | `false` |

**派生规则（引擎层计算，不由源直接给）**

- `limit_up_price`：主板 10%、创业板/科创板 20%、ST 5%、北交所 30%；四舍五入到分。**ST 判定以 `name` 含 `ST` 为准，且需与交易所口径复核。**
- `is_limit_up`：东财源直接给 `f2 == 涨停价` 时也可能因价格精度出现 ±0.01 误差，故用 `limit_up_price - price <= 0.005` 判定。
- `vol_ratio`：优先取源 `f10`；源缺失时用本地 5 日分时成交量自算，自算版本必须在 `source.name` 中标注 `derived`。

---

## 2. `limit_up_pool`（涨停池）

**用途**：市场情绪与接力结构的唯一刻度。**每条记录代表「当日进入过涨停池」的一只股票**，`is_broken` 区分最终封板与炸板。

```json
{
  "schema_version": "1.0.0",
  "entity": "limit_up_pool",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-150512-a_share-limit_up_pool-01",
  "data_as_of": "2026-12-10T15:05:00+08:00",
  "produced_at": "2026-12-10T15:05:03+08:00",
  "stale": false,
  "source": {"name": "eastmoney_ztpool", "endpoint": "https://push2ex.eastmoney.com/getTopicZTPool", "fallback_used": false, "http_status": 200, "latency_ms": 186},
  "count": 1,
  "records": [{
    "pool_date": "2026-12-10",
    "summary": {
      "limit_up_count": 62,
      "broken_count": 14,
      "broken_rate": 18.42,
      "max_consecutive": 6,
      "distribution": {"first_board": 41, "second_board": 12, "third_board": 5, "fourth_plus": 4},
      "total_seal_amount": 48320000000.00,
      "top_industries": [
        {"industry": "半导体", "count": 9, "max_consecutive": 3},
        {"industry": "机器人", "count": 7, "max_consecutive": 4}
      ]
    },
    "code": "002123",
    "market": "SZ",
    "name": "示例智能",
    "price": 26.35,
    "change_pct": 10.02,
    "first_seal_time": "09:41:12",
    "last_seal_time": "13:02:45",
    "seal_amount": 812000000.00,
    "seal_ratio": 3.71,
    "broken_count": 0,
    "is_broken": false,
    "consecutive_days": 3,
    "stat_days": 5,
    "stat_boards": 4,
    "turnover_rate": 12.40,
    "vol_ratio": 2.86,
    "amount": 2187000000.00,
    "float_mv": 21880000000.00,
    "industry": "机器人",
    "reason_tags": ["人形机器人", "特斯拉产业链"]
  }]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `pool_date` | string(date) | 涨停池归属交易日 | `"2026-12-10"` |
| `summary.limit_up_count` | integer | 最终涨停家数（收盘价≥涨停价） | `62` |
| `summary.broken_count` | integer | 当日炸板家数（触板后打开且收盘未涨停） | `14` |
| `summary.broken_rate` | number | **炸板率**＝`broken_count ÷ (limit_up_count + broken_count) × 100` | `18.42` |
| `summary.max_consecutive` | integer | **连板高度**＝池内最大 `consecutive_days` | `6` |
| `summary.distribution` | object | 连板分布：首板/二板/三板/四板以上家数 | 见示例 |
| `summary.total_seal_amount` | number | 全池封单额合计（元） | `48320000000.00` |
| `summary.top_industries` | array<object> | 按涨停家数排序的行业 Top5，含该行业最大连板 | 见示例 |
| `code` | string | 证券代码 | `"002123"` |
| `market` | enum | `SH`/`SZ`/`BJ` | `"SZ"` |
| `name` | string | 简称 | `"示例智能"` |
| `price` | number | 最新价（元，已从源的整数放大值还原） | `26.35` |
| `change_pct` | number | 涨跌幅（%） | `10.02` |
| `first_seal_time` | string(time) | **首次封板时间** `HH:MM:SS` | `"09:41:12"` |
| `last_seal_time` | string(time)\|null | 最后一次封板时间；炸板后未回封为首次封板时间 | `"13:02:45"` |
| `seal_amount` | number | **封单额**（元）＝涨停价买一挂单金额。**盘中为瞬时值，收盘为收盘时点值** | `812000000.00` |
| `seal_ratio` | number | 封单额 ÷ 流通市值 × 100（%），衡量封板强度 | `3.71` |
| `broken_count` | integer | 当日炸板次数（0 = 未炸板） | `0` |
| `is_broken` | boolean | 是否最终未以涨停价收盘 | `false` |
| `consecutive_days` | integer | **连板高度**，1 = 首板 | `3` |
| `stat_days` | integer\|null | 涨停统计窗口天数（N 天 M 板中的 N） | `5` |
| `stat_boards` | integer\|null | 涨停统计窗口内涨停次数（N 天 M 板中的 M） | `4` |
| `turnover_rate` | number | **换手率**（%） | `12.40` |
| `vol_ratio` | number | **量比**；源缺失时用 `amount ÷ 5日均额` 近似并标 `derived` | `2.86` |
| `amount` | number | 当日成交额（元） | `2187000000.00` |
| `float_mv` | number\|null | 流通市值（元） | `21880000000.00` |
| `industry` | string\|null | 所属行业（用于板块聚类） | `"机器人"` |
| `reason_tags` | array<string> | 涨停原因标签，来源为源端题材字段 + 本地关键词库；无则空数组 | `["人形机器人"]` |

**必须实现的校验**

1. `summary.limit_up_count` 必须等于 `records` 中 `is_broken == false` 的条数（源口径不一致时以本地重算为准，并在 `source.name` 后加 `_recount`）。
2. `consecutive_days ≥ 2` 的记录，其 `code` 必须出现在前一交易日的池中；否则置 `needs_check = true` 并进人工队列（该字段为可选扩展，见 §8）。
3. **价格还原**：源 `p` 字段为放大整数（东财涨停池 `p` 常见为 ×1000），**首次接入必须逐条与 `quote.price` 对账**，误差 > 0.02 时整批标记 `stale=true` 并告警。该放大倍率标为「待验证」，见 `data-sources.md` §3。

---

## 3. `lhb`（龙虎榜）

**用途**：拆解「谁在买」。一条记录 = 一只上榜股票 + 其席位明细。

```json
{
  "schema_version": "1.0.0",
  "entity": "lhb",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-173012-a_share-lhb-01",
  "data_as_of": "2026-12-10T17:30:00+08:00",
  "produced_at": "2026-12-10T17:30:05+08:00",
  "stale": false,
  "source": {"name": "eastmoney_datacenter_lhb", "endpoint": "https://datacenter-web.eastmoney.com/api/data/v1/get", "fallback_used": false, "http_status": 200, "latency_ms": 412},
  "count": 1,
  "records": [{
    "trade_date": "2026-12-10",
    "code": "002123",
    "market": "SZ",
    "name": "示例智能",
    "close_price": 26.35,
    "change_pct": 10.02,
    "reason": "日涨幅偏离值达7%",
    "market_amount": 2187000000.00,
    "buy_amount": 386000000.00,
    "sell_amount": 214000000.00,
    "net_buy": 172000000.00,
    "net_ratio": 7.86,
    "turnover_rate": 12.40,
    "institution_net": 92000000.00,
    "northbound_net": -18000000.00,
    "broker_seat_net": 98000000.00,
    "seat_agreement": 4,
    "seats": [
      {"rank": 1, "side": "buy", "seat_name": "机构专用", "seat_type": "institution", "buy": 68000000.00, "sell": 0.00, "net": 68000000.00},
      {"rank": 1, "side": "sell", "seat_name": "华鑫证券上海分公司", "seat_type": "broker_seat", "buy": 0.00, "sell": 52000000.00, "net": -52000000.00},
      {"rank": 2, "side": "buy", "seat_name": "深股通专用", "seat_type": "northbound", "buy": 24000000.00, "sell": 12000000.00, "net": 12000000.00}
    ]
  }]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `trade_date` | string(date) | 榜单交易日（T+1 数据，通常 T+0 17:00 后可得） | `"2026-12-10"` |
| `code` / `market` / `name` | string / enum / string | 证券标识 | `"002123"` / `"SZ"` / `"示例智能"` |
| `close_price` | number | 收盘价 | `26.35` |
| `change_pct` | number | 涨跌幅（%） | `10.02` |
| `reason` | string | 上榜原因原文 | `"日涨幅偏离值达7%"` |
| `market_amount` | number | 当日市场总成交额（元） | `2187000000.00` |
| `buy_amount` | number | 龙虎榜买入合计（元） | `386000000.00` |
| `sell_amount` | number | 卖出合计（元） | `214000000.00` |
| `net_buy` | number | **买卖净额**＝`buy_amount − sell_amount` | `172000000.00` |
| `net_ratio` | number | 净买额占市场总成交比（%） | `7.86` |
| `turnover_rate` | number | 换手率（%） | `12.40` |
| `institution_net` | number | 机构席位净额合计（元） | `92000000.00` |
| `northbound_net` | number | 沪/深股通席位净额合计（元） | `-18000000.00` |
| `broker_seat_net` | number | 普通营业部（游资）净额合计（元） | `98000000.00` |
| `seat_agreement` | integer\|null | 买方前 5 席位中同类型席位数量（游资抱团度），无则 `null` | `4` |
| `seats` | array<object> | **席位明细**，见下 | — |

`seats[]` 子字段：

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `rank` | integer | 该侧排名（1—5） | `1` |
| `side` | enum | `buy` / `sell` | `"buy"` |
| `seat_name` | string | **营业部名称原文**（不翻译、不缩写） | `"华鑫证券上海分公司"` |
| `seat_type` | enum | **席位类型**：`institution` / `northbound` / `broker_seat` | `"institution"` |
| `buy` | number | 买入额（元） | `68000000.00` |
| `sell` | number | 卖出额（元） | `0.00` |
| `net` | number | 净额＝`buy − sell` | `68000000.00` |

**席位类型判定规则（必须按顺序命中，先命中先定）**

1. `seat_name` 含「机构专用」→ `institution`
2. `seat_name` 含「沪股通」或「深股通」或「港股通」→ `northbound`
3. 其余 → `broker_seat`

判定结果由引擎统一计算，**不允许各路适配器自行判断**（否则同一营业部在不同源里类型不一致）。规则表落 `rules/seat_type.yaml`，运营可在 Web 控制台追加关键词，追加需留痕。

---

## 4. `fund_flow`（资金流：主力 / 北向 / 南向 / 两融 / ETF）

**用途**：金流专区的原子数据，也是其他专区 `picks` 的可信度权重来源。用 `flow_type` 区分口径，字段按类型生效（见 4.1 矩阵）。

```json
{
  "schema_version": "1.0.0",
  "entity": "fund_flow",
  "zone": "money_flow",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-100512-money_flow-fund_flow-01",
  "data_as_of": "2026-12-10T10:05:00+08:00",
  "produced_at": "2026-12-10T10:05:02+08:00",
  "stale": false,
  "source": {"name": "eastmoney_push2_clist", "endpoint": "https://push2.eastmoney.com/api/qt/clist/get", "fallback_used": false, "http_status": 200, "latency_ms": 233},
  "count": 2,
  "records": [
    {
      "flow_type": "main",
      "scope": "sector",
      "scope_id": "BK1036",
      "scope_name": "半导体",
      "period": "intraday",
      "net_amount": 3860000000.00,
      "buy_amount": 21800000000.00,
      "sell_amount": 17940000000.00,
      "net_ratio": 8.42,
      "cumulative_net_5d": 12760000000.00,
      "rank": 2,
      "constituent_count": 128,
      "limit_up_count": 9
    },
    {
      "flow_type": "northbound",
      "scope": "market",
      "scope_id": "northbound_total",
      "scope_name": "北向合计",
      "period": "daily",
      "channel": "total",
      "net_amount": null,
      "turnover_amount": 182300000000.00,
      "net_buy_available": false,
      "data_granularity": "daily",
      "top_active": [
        {"code": "600036", "name": "招商银行", "net_buy": null, "turnover_amount": 2100000000.00}
      ],
      "note": "北向实时净买入自 2024-08-19 起停止披露，本字段仅给成交额与十大活跃股"
    }
  ]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `flow_type` | enum | `main`主力 / `northbound`北向 / `southbound`南向 / `margin`两融 / `etf` | `"main"` |
| `scope` | enum | `market`全市场 / `sector`板块 / `stock`个股 | `"sector"` |
| `scope_id` | string | 板块代码（如 `BK1036`）、证券代码、或 `northbound_total` 这类聚合键 | `"BK1036"` |
| `scope_name` | string | 展示名 | `"半导体"` |
| `period` | enum | `intraday`盘中累计 / `daily`单日 / `5d` / `20d` | `"intraday"` |
| `net_amount` | number\|null | **净额**（元）。主力＝大单+超大单净额；南向＝净买入；北向见 4.2 | `3860000000.00` |
| `buy_amount` | number\|null | 买入额（元） | `21800000000.00` |
| `sell_amount` | number\|null | 卖出额（元） | `17940000000.00` |
| `net_ratio` | number\|null | 净额占该 scope 成交额比（%） | `8.42` |
| `cumulative_net_5d` | number\|null | 近 5 日累计净额（元），用于趋势判断 | `12760000000.00` |
| `rank` | integer\|null | 同 `flow_type` + `scope` + `period` 下的排名（1 为净流入最大） | `2` |
| `constituent_count` | integer\|null | 板块成分股数量（`scope=sector`） | `128` |
| `limit_up_count` | integer\|null | 板块内涨停家数（`scope=sector`） | `9` |
| `channel` | enum\|null | `sh_connect`沪股通 / `sz_connect`深股通 / `hk_sh`港股通沪 / `hk_sz`港股通深 / `total` | `"total"` |
| `turnover_amount` | number\|null | 通道成交额（元/港元），北向/南向特有 | `182300000000.00` |
| `net_buy_available` | boolean\|null | 该通道当日净买入是否可获取；北向恒为 `false` | `false` |
| `data_granularity` | enum\|null | `realtime` / `intraday` / `daily`。**北向固定 `daily`** | `"daily"` |
| `top_active` | array<object>\|null | 十大成交活跃股：`code`/`name`/`net_buy`/`turnover_amount` | 见示例 |
| `margin_balance` | number\|null | 融资余额（元），`flow_type=margin` 必填 | `1682000000000.00` |
| `margin_buy_amount` | number\|null | 融资买入额（元） | `98200000000.00` |
| `margin_buy_ratio` | number\|null | 融资买入额 ÷ A 股成交额（%），情绪温度核心指标 | `9.14` |
| `short_balance` | number\|null | 融券余额（元） | `4120000000.00` |
| `share_total` | number\|null | ETF 总份额（份），`flow_type=etf` | `18200000000` |
| `share_change` | number\|null | ETF 份额变化（份/日） | `320000000` |
| `note` | string\|null | 口径说明（必须写清降级原因） | 见示例 |

### 4.1 字段适用矩阵

| 字段 | main | northbound | southbound | margin | etf |
|---|---|---|---|---|---|
| `net_amount` | 必填 | `null` | 必填 | `null` | `null` |
| `buy_amount`/`sell_amount` | 必填 | `null` | 必填 | `null` | `null` |
| `net_ratio` | 必填 | `null` | 必填 | `null` | `null` |
| `cumulative_net_5d` | 必填 | `null` | 必填 | `null` | 可选 |
| `channel` | `null` | 必填 | 必填 | `null` | `null` |
| `turnover_amount` | `null` | 必填 | 必填 | `null` | 必填 |
| `net_buy_available` | `null` | 必填(`false`) | 必填(`true`) | `null` | `null` |
| `margin_*` | `null` | `null` | `null` | 必填 | `null` |
| `share_*` | `null` | `null` | `null` | `null` | 必填 |
| `top_active` | `null` | 必填 | 必填 | `null` | `null` |

### 4.2 北向口径硬约束（必须遵守，否则全系统结论失真）

北向资金「实时净买入额」自 **2024-08-19** 起停止盘中披露，交易所改为按日披露成交额与十大成交活跃股。因此：

1. `flow_type=northbound` 的 `net_amount` **恒为 `null`**，`net_buy_available` **恒为 `false`**，`data_granularity` **恒为 `daily`**。
2. 任何用到北向的择时信号，必须改用代理指标：`turnover_amount` 趋势、`top_active[].turnover_amount` 集中度、或（若可得）外资持股比例变化。
3. 若未来接口恢复实时净买入，升 `schema_version` 次版本并同步修改 `cross-market-playbook.md` 的金流信号权重。

### 4.3 南向口径

`flow_type=southbound` 的 `scope=market` 记录为港股通合计（`channel=total`），`scope=stock` 为个股净买入（港元，字段名仍用 `net_amount`，单位在 `note` 中标注 `HKD`）。**港股金额字段统一在 `note` 写明币种，金额不做汇率折算**（折算只在 `hk_quote.ah_premium_pct` 中使用）。

---

## 5. `hk_quote`（港股行情 + A-H 关系）

```json
{
  "schema_version": "1.0.0",
  "entity": "hk_quote",
  "zone": "hk_stock",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-101012-hk_stock-hk_quote-01",
  "data_as_of": "2026-12-10T10:10:00+08:00",
  "produced_at": "2026-12-10T10:10:02+08:00",
  "stale": false,
  "source": {"name": "eastmoney_push2_hk", "endpoint": "https://push2.eastmoney.com/api/qt/stock/get", "fallback_used": false, "http_status": 200, "latency_ms": 268},
  "count": 1,
  "records": [{
    "ts": "2026-12-10T10:10:00+08:00",
    "code": "03968",
    "market": "HK",
    "secid": "116.03968",
    "name": "招商银行",
    "price_hkd": 42.15,
    "prev_close_hkd": 41.60,
    "open_hkd": 41.80,
    "high_hkd": 42.40,
    "low_hkd": 41.55,
    "change_pct": 1.32,
    "volume": 8420000,
    "amount_hkd": 354200000.00,
    "turnover_rate": 0.18,
    "pe_ttm": 5.86,
    "pb": 0.88,
    "total_mv_hkd": 1066000000000.00,
    "hk_board": "main",
    "is_hk_connect": true,
    "a_share_code": "600036",
    "a_share_price": 38.62,
    "fx_hkd_cny": 0.9124,
    "ah_premium_pct": 0.42,
    "adr_symbol": "CIHKY",
    "adr_implied_open_hkd": 42.30,
    "suspended": false
  }]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `ts` | string(datetime) | 行情时间戳 | `"2026-12-10T10:10:00+08:00"` |
| `code` | string | 港股代码，5 位补零 | `"03968"` |
| `market` | enum | 恒 `HK` | `"HK"` |
| `secid` | string | 东财标识 `116.{code}` | `"116.03968"` |
| `name` | string | 简称 | `"招商银行"` |
| `price_hkd` | number | 最新价（港元） | `42.15` |
| `prev_close_hkd` | number | 昨收（港元） | `41.60` |
| `open_hkd` / `high_hkd` / `low_hkd` | number\|null | 今开/最高/最低（港元） | `41.80` |
| `change_pct` | number | 涨跌幅（%） | `1.32` |
| `volume` | integer | 成交量（**股**，港股不按手） | `8420000` |
| `amount_hkd` | number | 成交额（港元） | `354200000.00` |
| `turnover_rate` | number\|null | 换手率（%） | `0.18` |
| `pe_ttm` / `pb` | number\|null | 估值 | `5.86` / `0.88` |
| `total_mv_hkd` | number\|null | 总市值（港元） | `1066000000000.00` |
| `hk_board` | enum | `main`主板 / `gem`GEM | `"main"` |
| `is_hk_connect` | boolean | 是否港股通标的（决定能否真实买入） | `true` |
| `a_share_code` | string\|null | 对应的 A 股代码（同一公司两地上市） | `"600036"` |
| `a_share_price` | number\|null | 对应 A 股最新价（元），用于溢价计算 | `38.62` |
| `fx_hkd_cny` | number\|null | 港元兑人民币汇率（1 HKD = ? CNY） | `0.9124` |
| `ah_premium_pct` | number\|null | **A-H 溢价率（%）**＝`a_share_price ÷ (price_hkd × fx_hkd_cny) − 1`，乘 100 | `0.42` |
| `adr_symbol` | string\|null | 美股 ADR 代码 | `"CIHKY"` |
| `adr_implied_open_hkd` | number\|null | ADR 折算的隐含开盘价（港元），盘前使用 | `42.30` |
| `suspended` | boolean | 是否停牌 | `false` |

**计算口径**：`ah_premium_pct` 必须用**同一时刻**的 A 股价格、H 股价格与汇率；三者时间差 > 5 分钟时置 `null` 并在 `note` 说明，禁止用错时点价格算出「假溢价」。汇率来源见 `data-sources.md` §5。

---

## 6. `event`（特朗普 / 政策 / AI 事件）

**用途**：把非结构化新闻变成可执行的板块映射。**每条事件必须能被 `intensity` 与 `mapped_sectors` 完整解释，不可解释的事件只进流、不进表。**

```json
{
  "schema_version": "1.0.0",
  "entity": "event",
  "zone": "trump",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-073012-trump-event-01",
  "data_as_of": "2026-12-10T07:28:40+08:00",
  "produced_at": "2026-12-10T07:30:12+08:00",
  "stale": false,
  "source": {"name": "gdelt_doc_api", "endpoint": "https://api.gdeltproject.org/api/v2/doc/doc", "fallback_used": false, "http_status": 200, "latency_ms": 880},
  "count": 1,
  "records": [{
    "event_id": "evt-20261210-0007",
    "cluster_id": "clu-20261210-tariff-cn",
    "event_time": "2026-12-10T06:12:00+08:00",
    "ingest_time": "2026-12-10T07:28:40+08:00",
    "source_type": "official",
    "source_name": "White House Briefing Room",
    "source_url": "https://www.whitehouse.gov/briefing-room/statements-releases/",
    "title": "美方宣布对部分中国商品加征关税",
    "summary": "USTR 公告称对约 180 亿美元中国输美商品加征 10% 关税，30 天后生效，涉及电动汽车零部件与光伏组件。",
    "raw_text_ref": "data/raw/2026-12-10/event/evt-20261210-0007.json",
    "language": "en",
    "entities": [
      {"entity_type": "country", "name": "United States", "canonical_id": "US"},
      {"entity_type": "country", "name": "China", "canonical_id": "CN"},
      {"entity_type": "policy", "name": "Section 301 tariff", "canonical_id": "POL-TARIFF-301"}
    ],
    "event_type": "tariff",
    "direction": "negative",
    "intensity": 78,
    "intensity_factors": {
      "scope_score": 32,
      "magnitude_score": 26,
      "credibility_score": 20,
      "novelty_score": 0,
      "raw_total": 78
    },
    "mapped_sectors": [
      {"sector_code": "BK1036", "sector_name": "半导体", "relation": "inverse", "direction": "positive", "strength": 62, "rationale": "出口管制升级预期推动国产替代交易"},
      {"sector_code": "BK0459", "sector_name": "光伏设备", "relation": "direct", "direction": "negative", "strength": 74, "rationale": "组件直接加征 10% 关税，出口毛利承压"},
      {"sector_code": "BK0473", "sector_name": "汽车零部件", "relation": "direct", "direction": "negative", "strength": 58, "rationale": "电动汽车零部件在加征清单内"}
    ],
    "mapped_stocks": null,
    "observation_window": {"start": "2026-12-10T09:30:00+08:00", "end": "2026-12-17T15:00:00+08:00", "horizon": "T+5"},
    "verification_metrics": ["sector_excess_return_1d", "sector_excess_return_5d", "usdcny_change_pct", "export_chain_turnover_ratio"],
    "confidence": 0.86,
    "needs_review": false,
    "review_status": "auto",
    "flash_level": "P0"
  }]
}
```

| 字段 | 类型 | 含义 | 示例 |
|---|---|---|---|
| `event_id` | string | 事件唯一号 `evt-{YYYYMMDD}-{4位序号}` | `"evt-20261210-0007"` |
| `cluster_id` | string | 同主题事件聚类号，用于 P0 去重与增量合并 | `"clu-20261210-tariff-cn"` |
| `event_time` | string(datetime) | **事件发生时间**（源发布时间，非抓取时间） | `"2026-12-10T06:12:00+08:00"` |
| `ingest_time` | string(datetime) | 入库时间，用于算响应时延 | `"2026-12-10T07:28:40+08:00"` |
| `source_type` | enum | `official`官方 / `media`媒体 / `social`社交 / `research`研报 / `data`数据发布 | `"official"` |
| `source_name` | string | 源名称（与 `data-sources.md` 对齐） | `"White House Briefing Room"` |
| `source_url` | string | 原文链接（必须可点开复核） | 见示例 |
| `title` | string | 标题（≤60 字，中文；英文原文需译并保留 `language=en`） | 见示例 |
| `summary` | string | 摘要（≤200 字，只说事实，不加判断） | 见示例 |
| `raw_text_ref` | string | 原文快照路径（相对仓库根），用于回溯 | 见示例 |
| `language` | enum | `zh` / `en` | `"en"` |
| `entities` | array<object> | 实体列表：`entity_type` ∈ `person`/`org`/`country`/`policy`/`instrument`；含 `name`、`canonical_id` | 见示例 |
| `event_type` | enum | `tariff`/`fed_rate`/`energy`/`chip_export`/`defense`/`biotech`/`sanction`/`election`/`regulation`/`product`/`earnings`/`capex`/`geopolitics`/`other` | `"tariff"` |
| `direction` | enum | 对**主映射板块**的方向：`positive`/`negative`/`mixed`/`neutral` | `"negative"` |
| `intensity` | number(0—100) | **强度**，由 `intensity_factors` 四项加权求和，禁止人工直填 | `78` |
| `intensity_factors.scope_score` | integer(0—40) | 影响范围（涉及板块数、贸易额量级） | `32` |
| `intensity_factors.magnitude_score` | integer(0—30) | 力度（税率/金额/政策等级） | `26` |
| `intensity_factors.credibility_score` | integer(0—20) | 可信度（官方 20 / 主流媒体 14 / 社交 6） | `20` |
| `intensity_factors.novelty_score` | integer(0—10) | 新颖度（首报 10 / 跟进 4 / 复述 0） | `0` |
| `intensity_factors.raw_total` | integer | 四项之和（可能 >100，最终 `intensity` 截断到 100） | `78` |
| `mapped_sectors[]` | array<object> | 映射板块：`sector_code`、`sector_name`、`relation`∈`direct`/`indirect`/`inverse`、`direction`、`strength`(0—100)、`rationale` | 见示例 |
| `mapped_stocks` | array<string>\|null | 直接关联个股（如被点名公司），多数为 `null` | `null` |
| `observation_window` | object | 观察窗口：`start`/`end`/`horizon`∈`T+1`/`T+3`/`T+5` | 见示例 |
| `verification_metrics` | array<string> | 用于事后验证的指标 key（须存在于指标字典） | 见示例 |
| `confidence` | number(0—1) | 抽取置信度（实体识别与分类的模型分） | `0.86` |
| `needs_review` | boolean | 是否需人工复核（`confidence<0.7` 或 `mapped_sectors` 为空 → `true`） | `false` |
| `review_status` | enum | `auto` / `approved` / `rejected` / `overridden` | `"auto"` |
| `flash_level` | enum | 触发的快讯级别：`P0`/`P1`/`P2`/`none` | `"P0"` |

### 6.1 `intensity` 计算契约（必须可实现）

```
scope_score      = min(40, 8 × 受影响板块数 + 贸易/金额量级分档 0/8/16)
magnitude_score  = 按规则表查表（tariff: 10%=12, 25%=20, ≥50%=30；fed: 25bp=15, 50bp=25；…）
credibility      = official 20 | media 14 | research 12 | social 6 | data 18
novelty          = 首报 10 | 跟进 4 | 复述 0（同 cluster_id 内按 ingest_time 排序）
intensity        = min(100, scope + magnitude + credibility + novelty)
```

`strength`（板块级）独立计算：

```
strength = round( intensity × relation_weight × 板块暴露度系数 )
relation_weight: direct 1.0 | indirect 0.7 | inverse 0.8
板块暴露度系数: 该板块海外收入占比分位（0.6—1.0），由规则表给默认值，运营可覆盖
```

规则表落 `rules/event_mapping.yaml`，**每次修改都要带版本号并留旧版**，因为历史事件的 `intensity` 需要可复算。

---

## 7. `report`（四时段报告）

**用途**：分发层唯一消费对象。一份 `report` = 一个 `zone` × 一个 `report_type` × 一个 `trade_date` × 一个 `version`。

```json
{
  "schema_version": "1.0.0",
  "entity": "report",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-081512-a_share-report-01",
  "data_as_of": "2026-12-10T08:15:00+08:00",
  "produced_at": "2026-12-10T08:15:12+08:00",
  "stale": false,
  "source": {"name": "composer", "endpoint": "", "fallback_used": false, "http_status": null, "latency_ms": 1800},
  "count": 1,
  "records": [{
    "report_id": "a_share-pre_market-20261210",
    "report_type": "pre_market",
    "version": 2,
    "title": "盘前｜关税落地不改主线，半导体设备接棒",
    "subtitle": "隔夜纳指跌 0.8%，A50 夜盘跌 0.3%，今日看内需与国产替代的跷跷板",
    "conclusion": "外盘偏弱但跌幅可控，今日主线仍看半导体设备与机器人，出口链需减配。",
    "key_points": [
      "隔夜费半 -1.2%，对 A 股半导体开盘形成压制，但国产替代逻辑反而强化",
      "昨日涨停 62 家、炸板率 18.4%、连板高度 6，情绪处于修复中段",
      "龙虎榜机构净买 4.2 亿，集中在半导体设备与电力设备"
    ],
    "headline": [
      {"rank": 1, "text": "美方对 180 亿美元中国商品加征 10% 关税，30 天后生效", "impact": "negative", "sectors": ["光伏设备", "汽车零部件"]},
      {"rank": 2, "text": "国常会部署新一轮设备更新，中央资金规模超预期", "impact": "positive", "sectors": ["通用设备", "电力设备"]}
    ],
    "sectors": [
      {"rank": 1, "name": "半导体设备", "code": "BK1036", "score": 86, "drivers": ["国产替代加速", "大基金三期落地预期"], "evidence": ["近5日主力净流入 127.6 亿", "昨日板块涨停 9 家"]},
      {"rank": 2, "name": "机器人", "code": "BK0815", "score": 78, "drivers": ["人形机器人量产节点临近"], "evidence": ["连板高度 4", "量比 2.86"]}
    ],
    "picks": [
      {
        "code": "002123",
        "name": "示例智能",
        "reason": "机器人减速器核心供应商，昨日三板且封单 8.1 亿，量比 2.86 显示资金加速",
        "entry_zone": {"low": 25.20, "high": 26.80},
        "invalid_conditions": ["开盘竞价高开超过 7% 则放弃", "跌破 24.50 或板块涨停家数少于 2 家则失效"],
        "risk_tags": ["高位连板", "流通盘偏小"],
        "horizon": "T+3",
        "confidence": 0.62
      }
    ],
    "risks": [
      {"level": "high", "type": "event", "text": "关税清单若扩大至消费电子，出口链将二次杀估值"},
      {"level": "medium", "type": "liquidity", "text": "两市成交额连续 3 日低于 1.2 万亿，主线持续性存疑"}
    ],
    "money_signal": {
      "temperature": 58,
      "state": "balanced",
      "components": {"main_net_5d": 62, "margin_ratio": 54, "southbound": 61, "limit_up_structure": 55}
    },
    "watchlist": [
      {"time": "2026-12-10T09:25:00+08:00", "item": "半导体设备集合竞价量能", "why": "验证国产替代交易是否接力"},
      {"time": "2026-12-11T21:30:00+08:00", "item": "美国 11 月 CPI", "why": "影响美联储路径与港股科技估值"}
    ],
    "data_gaps": [
      {"field": "fund_flow.northbound.net_amount", "reason": "北向实时净买入已停止披露", "since": "2024-08-19"}
    ],
    "source_refs": [
      {"entity": "limit_up_pool", "batch_id": "20261210-080012-a_share-limit_up_pool-01", "data_as_of": "2026-12-09T15:05:00+08:00"},
      {"entity": "event", "batch_id": "20261210-073012-trump-event-01", "data_as_of": "2026-12-10T07:28:40+08:00"}
    ],
    "published_at": "2026-12-10T08:20:00+08:00",
    "disclaimer": "本内容由 YF 智能财经百晓生自动生成，仅供研究参考，不构成投资建议。",
    "rendered": {
      "long_image": "output/2026-12-10/a_share-pre_market-v2.png",
      "html": "output/2026-12-10/a_share-pre_market-v2.html",
      "wechat": "output/2026-12-10/a_share-pre_market-v2.wechat.html",
      "video_script": "output/2026-12-10/a_share-pre_market-v2.script.md"
    }
  }]
}
```

| 字段 | 类型 | 含义 | 约束 |
|---|---|---|---|
| `report_id` | string | `{zone}-{report_type}-{YYYYMMDD}` | 同一 `trade_date` 内唯一 |
| `report_type` | enum | `pre_market`/`open_bell`/`midday`/`close_review`/`event_flash` | 与时段一致 |
| `version` | integer | 版本号，首版为 1，定版递增 | 重发必增版本，不覆盖 |
| `title` | string | 主标题，≤24 字，须含「判断」不含「必涨」类词 | 禁词表校验 |
| `subtitle` | string\|null | 副标题，≤40 字，给关键数据 | — |
| `conclusion` | string | **结论**，≤120 字，一句话说清「今天做什么」 | 必含方向词（做多/减配/观望/回避） |
| `key_points` | array<string> | 要点 3—5 条，每条 ≤50 字 | 少于 3 条不发布 |
| `headline[]` | array<object> | 要闻：`rank`/`text`/`impact`∈`positive`/`negative`/`neutral`/`sectors[]` | ≤6 条 |
| `sectors[]` | array<object> | **板块主线**：`rank`/`name`/`code`/`score`(0—100)/`drivers[]`/`evidence[]` | 1—3 条；`evidence` 每条必须带数字 |
| `picks[]` | array<object> | **个股精选**：`code`/`name`/`reason`/`entry_zone{low,high}`/`invalid_conditions[]`/`risk_tags[]`/`horizon`/`confidence` | ≤5 只；`invalid_conditions` ≥1 条，否则该 pick 不输出 |
| `risks[]` | array<object> | **风险**：`level`∈`high`/`medium`/`low`/`type`∈`event`/`liquidity`/`policy`/`valuation`/`structure`/`text` | ≥2 条，`high` ≥1 条 |
| `money_signal` | object | 情绪温度：`temperature`(0—100)/`state`∈`attack`/`balanced`/`defense`/`components{}` | 金流断言必须可复算 |
| `watchlist[]` | array<object> | 观察清单：`time`/`item`/`why` | ≤8 条 |
| `data_gaps[]` | array<object> | 数据缺口：`field`/`reason`/`since` | 有任何 `stale` 输入必填 |
| `source_refs[]` | array<object> | 输入快照引用：`entity`/`batch_id`/`data_as_of` | 必须覆盖所有被引用的结论 |
| `published_at` | string(datetime)\|null | 实际发布时间，`null` 表示草稿 | 定版必填 |
| `disclaimer` | string | 固定免责声明，由模板注入 | 不可为空、不可编辑 |
| `rendered` | object | 四种渲染产物路径：`long_image`/`html`/`wechat`/`video_script` | 发布前至少 2 种就绪 |

### 7.1 跨字段一致性校验（发布前强制）

| 校验 | 规则 | 失败处理 |
|---|---|---|
| C1 | `picks[].code` 必须存在于当日 `quote` 或上一交易日 `quote` 快照 | 剔除该 pick 并记 `data_gaps` |
| C2 | `sectors[].code` 必须存在于 `fund_flow`（`scope=sector`）的板块字典 | 剔除该 sector |
| C3 | `conclusion` 中出现的板块名必须与 `sectors[].name` 有交集 | 拦截发布，回退人工修订 |
| C4 | `money_signal.state == "defense"` 时，`picks` 数量 ≤2 且不得含 `risk_tags` 含「高位连板」的标的 | 自动裁剪 |
| C5 | 任何 `source_refs[].data_as_of` 晚于 `published_at` 视为数据穿越 | 拦截发布 |
| C6 | `risks` 中至少 1 条 `level=high` | 补默认风险（「市场系统性风险」）并标记 `needs_review` |
| C7 | `disclaimer` 必须与模板文本**逐字符一致** | 拦截发布 |

---

## 8. 扩展字段与演进

| 场景 | 处理 |
|---|---|
| 新增可选字段 | 升 `schema_version` 次版本（如 `1.0.0 → 1.1.0`），消费方必须忽略未知字段 |
| 修改字段含义/类型/删除 | 升主版本，双写一个交易日后切换 |
| 仅供内部调试的字段 | 以 `x_` 前缀（如 `x_debug_raw_price`），生产报告不输出 |
| 规则表版本 | 单独版本号 `rules_version`，写入 `event.intensity_factors.rules_version` 与 `report.source_refs`，保证历史可复算 |

---

## 9. 契约自洽性检查（交付前必过）

| # | 检查项 | 结论 |
|---|---|---|
| 1 | 7 个实体全部有 JSON 示例 + 逐字段表 | 通过 |
| 2 | `limit_up_pool` 覆盖量比、封单、连板高度、换手 | 通过（`vol_ratio` / `seal_amount`+`seal_ratio` / `consecutive_days` / `turnover_rate`） |
| 3 | `lhb` 覆盖营业部、买卖净额、席位类型 | 通过（`seats[].seat_name` / `net_buy`+`seats[].net` / `seat_type`） |
| 4 | `fund_flow` 覆盖主力/北向/南向 | 通过（`flow_type` 枚举 + 4.1 适用矩阵） |
| 5 | `report` 覆盖标题/结论/板块主线/个股精选/风险 | 通过（`title`/`conclusion`/`sectors`/`picks`/`risks`） |
| 6 | 每个字段可追溯到源或标注 derived | 通过（映射见 `data-sources.md` §2—§6） |
| 7 | 所有比率字段为百分数而非小数 | 通过（§0.1 约定） |
| 8 | 北向不可得的字段显式 `null` 且有 `note` | 通过（§4.2） |
| 9 | 所有时间为 ISO 8601 带时区 | 通过（§0.1） |
| 10 | 破坏性变更路径明确 | 通过（§8） |

**已知的实现风险（提前告知 dev）**

1. 东财涨停池价格放大倍率（`p` 字段）未做全量抽样验证，接入首日必须对账，否则价格错 3 个数量级。
2. 龙虎榜 T+0 数据的可用时间在 17:00—17:40 之间浮动，`close_review` 必须有「留位 + 补发」机制，不能硬等。
3. 港股 `turnover_rate` 在部分标的上源端不返回，需用 `volume ÷ 流通股本` 自算并标 `derived`。
4. `ah_premium_pct` 依赖三源同时点对齐，任一源 `stale` 即置 `null`，宁可缺数据也不给错数据。
