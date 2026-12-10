# YF 智能财经百晓生 · 数据契约 v1.1 增补草案（Data Contract v1.1-draft）

| 项 | 值 |
|---|---|
| 目标版本 | `1.1.0`（相对 `1.0.0` **纯增量**） |
| 状态 | **草案，未生效**。v1.0.0 仍是唯一生效口径；本文通过评审后才改 `data-contract.md` 正文 |
| 触发原因 | T2 内容矩阵交回 12 条契约缺口 `G1—G12`（登记见 `D:\自动化任务\yf-finance-hub\docs\content-matrix.md` §5） |
| 上游 | `data-contract.md` v1.0.0（字段命名与实体语义）、`content-matrix.md` §5（缺口登记）、`data-sources.md`（源的可得性） |
| 下游 | `templates\*.md`（8 个 Jinja2 模板）、`yf\`（采集与引擎）、`web\app.js` + `web\data\_gen.mjs`（控制台）、`distribution-plan.md` |
| 读者 | dev（实现）、design（渲染）、ops（采集与对账）、投研（口径） |
| 纪律 | 本文**不写实现**、不改 v1 正文、不声称任何接口已验证；需实测处标「待 dev 实测」 |

---

## 0. 总则：为什么必须 additive only

### 0.1 六条不可破的规则

| # | 规则 | 说明 |
|---|---|---|
| R1 | **只加不改** | 不删除字段、不改字段类型、不改字段含义、不改必填性 |
| R2 | **不新增必填字段** | 新字段一律可选，缺失时按 §0.4 的默认值语义处理 |
| R3 | **枚举只增不减，且消费方必须容忍未知值** | 这是 v1.1 唯一的**行为性**兼容要求，见 §0.5 |
| R4 | **派生数据不进契约** | 能在读取时由其他字段算出来的，不新增字段（例外：历史分位/streak 需要历史窗口，见 §5/§6 的落盘论证） |
| R5 | **同一事实只有一个真值位置** | 新增实体不得复制已有实体的字段（见 §2.3 与 `limit_up_pool.summary` 的分工） |
| R6 | **内部字段用 `x_` 前缀** | 只进采集/引擎信封，不进 `report`，渲染层不得读（契约 v1 §8 已允许） |

### 0.2 版本号与兼容断言

- `1.0.0 → 1.1.0`：次版本升级，符合 v1 契约 §8「新增可选字段升次版本，消费方必须忽略未知字段」。
- 兼容断言（评审时必须逐条打勾）：
  1. v1.0.0 消费方（模板、web、分发）在**不修改任何代码**的情况下读取 v1.1 数据，不报错、不崩、不产生错误结论；
  2. 唯一例外是「严格枚举校验器」需按 R3 放宽（当前代码里未发现此类校验器，**待 dev 确认**）；
  3. v1.1 数据回退到 v1.0.0 消费方时，新增字段被静默忽略，页面呈现与现在完全一致。

### 0.3 变更总表（G1—G12 裁决速查）

| 缺口 | 裁决 | v1.1 动作 | 载体 | 工作量 |
|---|---|---|---|---|
| G1 隔夜外盘 | **进契约（方案 a）** | 扩 `quote.market` 枚举 + 新增 `instrument_type` / `value_unit` | `quote` | M |
| G2 市场级汇总 | **进契约（新实体）** | 新增实体 `market_overview`；指数点位仍走 `quote` | 新实体 | M |
| G3 板块关联键 | **进契约** | `limit_up_pool` 增加 `sector_code`（个股级 + 聚类级） | `limit_up_pool` | S |
| G4 A-H 分位 | **进契约** | `hk_quote` 增加 3 个分位字段 + 落盘 300 交易日 | `hk_quote` | S |
| G5 南向连买天数 | **进契约** | `fund_flow` 增加 `consecutive_days` / `consecutive_direction` | `fund_flow` | S |
| G6 港股指数/期货/额度 | **进契约** | `quote` 承载指数与期货；`fund_flow` 增加 `quota_*` | `quote` + `fund_flow` | M |
| G7 公告/晨会 | **不进契约** | v1 文字承载即可（`report.headline[]` 已够） | — | — |
| G8 历史类比 | **不进契约** | 派生数据，用离线复算 + 输出层 CSV | — | S |
| G9 产业数字 | **进契约（轻量）** | `event` 增加 `metrics[]`；季度序列留 v2 实体 | `event` | M |
| G10 轮次 gap | **进契约（内部字段）** | `quote` / `limit_up_pool` 信封增加 `x_gap_rounds[]` | envelope | S |
| G11 分发回执 | **v1 走 CSV，v2 进契约** | 输出层 `dispatch.csv`；实体草案见 §11 但不生效 | 非契约 | M |
| G12 封面文案 | **进契约（可选）** | `report.title_short` | `report` | S |

### 0.4 默认值语义（所有新字段共用）

| 缺失原因 | 落库值 | 消费方行为 |
|---|---|---|
| 源不提供 / 未采集 | `null` | 该段降级为文字或不渲染，**不得填 0** |
| 有值但为 0 | `0` | 正常渲染 |
| 字段尚未上线（v1.1 未落地） | 键不存在 | 与 `null` 同等对待（模板用 `{% if %}` / JS 用 `!= null`） |

### 0.5 R3 的唯一行为性要求

`quote.market` 从 `{SH, SZ, BJ}` 扩到 `{SH, SZ, BJ, HK, US, INDEX_CN}` 后：

- **消费方必须**把未知 `market` 值当作「非 A 股标的」处理：模板中跳过该记录，`web` 中渲染为灰色不可点条目并计数。
- **禁止**抛异常、禁止整段不渲染（那会让一处枚举扩展打掉整个板块）。
- 建议在 `yf\config.py` 的参数表里加一个 `KNOWN_MARKETS` 白名单，未知值写日志计数——**待 dev 决定**，不属于契约内容。

### 0.6 新增挂载点（差异图）

```mermaid
flowchart LR
  subgraph V1["v1.0.0 生效中"]
    Q["quote<br/>SH SZ BJ"]
    L["limit_up_pool"]
    F["fund_flow"]
    H["hk_quote"]
    E["event"]
    R["report"]
  end

  subgraph ADD["v1.1.0 纯增量挂载"]
    Q2["+ market US HK INDEX_CN<br/>+ instrument_type + value_unit<br/>+ 期货三字段"]
    M["新实体 market_overview"]
    L2["+ sector_code 个股与聚类"]
    F2["+ consecutive_days + quota_*"]
    H2["+ ah_premium_pctile_1y 等三字段"]
    E2["+ metrics 数组"]
    R2["+ title_short"]
    X["envelope + x_gap_rounds 内部字段"]
  end

  Q --- Q2
  L --- L2
  F --- F2
  H --- H2
  E --- E2
  R --- R2
  X -.-> Q
  X -.-> L
  M -.-> Q2
```

读法：实线是「同实体加字段」，虚线是「挂在信封上」。没有任何一条线指向「删除」或「改类型」。

---

## 1. G1 隔夜外盘：方案 (a) 扩 quote，还是方案 (b) 新实体

### 1.1 两个方案对撞

| 维度 | (a) 扩 `quote.market` + `instrument_type` | (b) 新增 `market_snapshot` 实体 |
|---|---|---|
| 新增实体数 | 0 | 1 |
| 新增字段数 | 4（`instrument_type`/`value_unit`/期货 3 个中的 2 个可选） | 约 12（与 quote 重复 9 个） |
| dev 工作量 | 改 `config/sources.yaml` 的 `field_map.enum` + 采集加 2 个 `fs` 串 | 新写一个适配器 + 新归一化器 + 新契约章节 |
| 模板改动 | 读 `quote.records` 并过滤 `instrument_type` | 读新对象 `market_snapshot.records` |
| 控制台改动 | `#indices` 从 `d.x_index` 改读 `d.quote` 过滤（字段名已几乎一致） | 同上，另加一个数据源键 |
| 语义风险 | `quote` 从「股票报价」变成「可报价标的」，需在文档里立规矩 | 语义干净，但两套 90% 相似的字段长期漂移 |
| 与现有代码的贴合度 | **高**：`web\data\day-*.json` 的 `x_index[]` 已经是 `{code,name,market,price,prev_close,change_pct,amount}` —— 就是 quote 的形状；`yf\mapping.py` 支持 `enum` 映射，扩枚举只改 YAML | 低：需要新造一套与 quote 平行的字段名，且 `x_index` 的既有形状会被迫改名 |

### 1.2 推荐：方案 (a)，并立三条约束

**推荐 (a) 的三条理由**：

1. **数据结构同构**。隔夜外盘需要的只有「名称、最新值、昨收、涨跌幅、时间、单位」，`quote` 一个不少；缺的只是「这是什么类型的标的」这一个判别位。
2. **下游改造是可预测的改名，而不是重写**。控制台 `#indices` 面板现在读 `d.x_index`，其字段名与 `quote` 完全对得上；模板里「隔夜三个数」目前是 `report.subtitle` 的文字，改成循环渲染是**加法**，不是替换。
3. **字段漂移风险最低**。(b) 会让「涨跌幅字段叫什么」出现两套答案（`change_pct` vs 新的 `pct_change` 之类），半年后必然有人写错。

**三条约束（写进 v1.1 正文，评审必须保留）**：

| # | 约束 | 理由 |
|---|---|---|
| C-A1 | `quote.market = HK` **只允许** `instrument_type ∈ {index, futures}`，**禁止** `equity` | 港股个股必须走 `hk_quote`（它有 `ah_premium_pct`、`is_hk_connect` 等个股专属字段），否则同一只腾讯会有两个真值位置 |
| C-A2 | `instrument_type = index/fx/rate` 时，以下字段**必须为 `null`**：`float_mv`、`total_mv`、`turnover_rate`、`vol_ratio`、`pe_ttm`、`pb`、`board`、`industry`、`limit_up_price`、`limit_down_price`、`is_limit_up`、`is_limit_down`、`suspended` | 指数没有流通市值与换手率；用 `null` 而不是 `0`，否则渲染层会显示「换手率 0.00%」这种假数据 |
| C-A3 | 指数/外汇/利率记录**不参与** `ENG-05 sector_ranker` 与 `ENG-06 picker` 的打分与选股 | 它们只用于「隔夜环境」叙述与 `market_overview` 的指数点位，不参与选股 |

### 1.3 新增字段（`quote.records[]`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `instrument_type` | enum | 否 | 缺省视为 `equity` | 标的类型：`equity` 股票 / `index` 指数 / `futures` 期货 / `fx` 外汇 / `rate` 利率 | `"index"` |
| `value_unit` | enum | 否 | 按 `market` 推断 | 数值单位：`cny` / `hkd` / `usd` / `point`（点）/ `pct`（百分数，用于收益率） | `"point"` |
| `contract_code` | string | 否 | `null` | 期货合约代码（仅 `futures`） | `"HSIN6"` |
| `expiry_date` | string(date) | 否 | `null` | 合约到期日（仅 `futures`） | `"2026-12-30"` |
| `open_interest` | number | 否 | `null` | 持仓量（仅 `futures`） | `482310` |

`market` 枚举扩展：`{SH, SZ, BJ}` → `{SH, SZ, BJ, HK, US, INDEX_CN}`。

- `INDEX_CN`：A 股指数（上证指数、深证成指、创业板指、科创 50、沪深 300）。
- `US`：美股指数/个股/美元指数/美债收益率（用 `instrument_type` 细分）。
- `HK`：**仅**港股指数与恒指期货（受 C-A1 约束）。

### 1.4 JSON 片段（隔夜外盘一组）

```json
{
  "schema_version": "1.1.0",
  "entity": "quote",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-073512-a_share-quote-02",
  "data_as_of": "2026-12-10T07:35:00+08:00",
  "stale": false,
  "source": {"name": "eastmoney_push2_clist", "endpoint": "https://push2.eastmoney.com/api/qt/clist/get", "fallback_used": false, "http_status": 200, "latency_ms": 233},
  "count": 4,
  "records": [
    {
      "ts": "2026-12-10T05:00:00+08:00", "code": "IXIC", "market": "US", "secid": "105.IXIC",
      "name": "纳斯达克综合", "instrument_type": "index", "value_unit": "point",
      "price": 21432.18, "prev_close": 21605.44, "open": 21580.02, "high": 21610.30, "low": 21390.55,
      "change_pct": -0.80, "change_amt": -173.26, "volume": 0, "amount": null,
      "amplitude_pct": 1.02, "turnover_rate": null, "vol_ratio": null, "speed_pct": null,
      "limit_up_price": null, "limit_down_price": null, "is_limit_up": false, "is_limit_down": false,
      "pe_ttm": null, "pb": null, "total_mv": null, "float_mv": null,
      "board": null, "industry": null, "industry_std": null, "suspended": false
    },
    {
      "ts": "2026-12-10T05:00:00+08:00", "code": "SOX", "market": "US", "secid": "105.SOX",
      "name": "费城半导体", "instrument_type": "index", "value_unit": "point",
      "price": 5182.40, "prev_close": 5245.10, "change_pct": -1.20
    },
    {
      "ts": "2026-12-10T05:00:00+08:00", "code": "CNH", "market": "US", "secid": "133.USDCNH",
      "name": "离岸人民币", "instrument_type": "fx", "value_unit": "cny",
      "price": 7.1842, "prev_close": 7.1705, "change_pct": 0.19
    },
    {
      "ts": "2026-12-10T05:00:00+08:00", "code": "US10Y", "market": "US", "secid": "100.US10Y",
      "name": "美国 10 年期国债收益率", "instrument_type": "rate", "value_unit": "pct",
      "price": 4.182, "prev_close": 4.145, "change_pct": 0.89
    }
  ]
}
```

> `secid` 一栏的 `105.*` / `133.*` / `100.*` 是**占位写法**，东财对不同品种的前缀规则**待 dev 实测**；实测前不要写死到 `config/sources.yaml`。

### 1.5 向下兼容论证

- `instrument_type` 与 `value_unit` 都是**可选**，缺失 = `equity`，v1 的 5567 条 A 股记录一条都不用改，渲染结果与现在逐字段一致。
- `market` 新增值只影响「出现了新的 market 值」这一种情况；v1 代码里对 `market` 的用法是 **展示**（`market` → 沪/深/北标签）与 **secid 拼装**，没有分支依赖枚举全集（**待 dev 复核 `yf\` 内是否有 `market` 的严格校验**）。
- `float_mv` 等字段置 `null` 不违反 v1 的类型声明（v1 本来就允许 `T|null`）。

### 1.6 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\premarket.md` | 「## 隔夜与今晨」段的 `{% for h in report.headline %}` 循环 | 追加一组「隔夜三个数」结构化循环（读 `quote.records` 过滤 `instrument_type != 'equity'`），保留 headline 作为叙事 |
| `templates\hk_brief.md` | 正文②「隔夜外盘四行」 | 同上，替换文字为结构化四行 |
| `templates\ai_radar.md` | 正文③「隔夜海外 AI 标的异动三行」 | 读 `quote` 中 `market=US` 且 `instrument_type=index` 的半导体相关指数 |
| `yf\collectors\base.py` / `config\sources.yaml` | 新增 2 个 `fs` 串（美股指数、外汇/利率）与 `field_map` 的 `enum` 扩展 | 配置为主，代码不动（`yf\mapping.py` 已支持 `enum`） |
| `yf\engine`（未落盘） | `ENG-01 normalizer`：指数/外汇记录的白名单字段置 `null`；`ENG-05/ENG-06`：按 C-A3 过滤 | 实现时按此约束 |
| `web\app.js` | `#indices` 面板（`panelIndices`，现读 `d.x_index`） | 改读 `d.quote` 过滤 `instrument_type=index`；`renderHead()` 里那句硬编码「成交额合计 …；情绪温度 …」改为读记录 |
| `web\data\_gen.mjs` | 造数脚本当前发射 `x_index[]` | 改名发射 `quote.records`（`instrument_type=index`），保留 `x_series` 不动 |

---

## 2. G2 市场级汇总：新实体 `market_overview`

### 2.1 归入判断：指数走 `quote`，聚合走新实体

| 内容 | 归属 | 理由 |
|---|---|---|
| 指数点位（上证/深成/创业板指/科创 50/沪深 300） | `quote`（`market=INDEX_CN`, `instrument_type=index`） | 它是「一个有价格、有昨收、有涨跌幅的标的」，与个股同构 |
| 两市成交额、涨跌家数、平盘家数、跌停家数 | **新实体 `market_overview`** | 它是「一天的横截面聚合」，没有价格、没有涨跌幅，塞进 `quote` 会造成一张表里两种语义 |
| 涨停家数、炸板家数、炸板率、连板高度 | **不复制**，引用 `limit_up_pool.summary` | 见 §2.3 |

### 2.2 新实体字段（`entity = "market_overview"`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `trade_date` | string(date) | 是 | — | 归属交易日 | `"2026-12-10"` |
| `market_scope` | enum | 是 | — | 口径范围：`a_share` / `hk` | `"a_share"` |
| `amount_total` | number | 是 | `null` | 成交额合计（元）。A 股 = 沪 + 深（不含北交所，北交所另给 `amount_bj`） | `1680000000000` |
| `amount_sh` | number | 否 | `null` | 沪市成交额（元） | `712000000000` |
| `amount_sz` | number | 否 | `null` | 深市成交额（元） | `968000000000` |
| `amount_bj` | number | 否 | `null` | 北交所成交额（元） | `18000000000` |
| `up_count` | integer | 是 | `null` | 上涨家数 | `3120` |
| `down_count` | integer | 是 | `null` | 下跌家数 | `1874` |
| `flat_count` | integer | 否 | `null` | 平盘家数 | `112` |
| `limit_down_count` | integer | 否 | `null` | 跌停家数 | `8` |
| `median_change_pct` | number | 否 | `null` | 全市场涨跌幅中位数（%），比指数更能反映赚钱效应 | `0.42` |
| `limit_up_pool_ref` | string | 否 | `null` | 当日 `limit_up_pool` 的 `batch_id`，用于取涨停/炸板/连板高度，**避免复制** | `"20261210-150512-a_share-limit_up_pool-01"` |
| `stat_scope_note` | string | 否 | `null` | 口径说明（是否含 ST、是否含北交所、是否停牌剔除） | `"含ST，不含北交所，剔除停牌"` |

`market_scope = "hk"` 时：`amount_total` 为港股成交额（港元），`up_count`/`down_count` 为港股涨跌家数，`limit_down_count` 与 `limit_up_pool_ref` 置 `null`（港股无涨跌停制度）。

### 2.3 与 `limit_up_pool.summary` 的不重复原则（R5）

| 数据 | 唯一真值位置 | 消费方式 |
|---|---|---|
| `limit_up_count` / `broken_count` / `broken_rate` / `max_consecutive` / `distribution` | `limit_up_pool.summary` | 直接读；`market_overview` 不重复 |
| `amount_total` / `up_count` / `down_count` / `limit_down_count` | `market_overview` | 直接读；`limit_up_pool.summary` 不新增 |
| 指数点位 | `quote`（`instrument_type=index`） | 按 `code` 取 |

这样「一次涨跌家数统计」只有一处来源，日报与看板不会因为两次统计的口径差而互相打脸。

### 2.4 JSON 片段

```json
{
  "schema_version": "1.1.0",
  "entity": "market_overview",
  "zone": "a_share",
  "trade_date": "2026-12-10",
  "batch_id": "20261210-150512-a_share-market_overview-01",
  "data_as_of": "2026-12-10T15:05:00+08:00",
  "stale": false,
  "source": {"name": "derived_from_quote", "endpoint": "", "fallback_used": false, "http_status": null, "latency_ms": 0},
  "count": 1,
  "records": [{
    "trade_date": "2026-12-10",
    "market_scope": "a_share",
    "amount_total": 1680000000000,
    "amount_sh": 712000000000,
    "amount_sz": 968000000000,
    "amount_bj": 18000000000,
    "up_count": 3120,
    "down_count": 1874,
    "flat_count": 112,
    "limit_down_count": 8,
    "median_change_pct": 0.42,
    "limit_up_pool_ref": "20261210-150512-a_share-limit_up_pool-01",
    "stat_scope_note": "含ST，不含北交所，剔除停牌"
  }]
}
```

> `market_overview` 由本地全量 `quote` 聚合而成（`source.name = derived_from_quote`），不依赖新接口。**聚合口径（是否剔除停牌、是否含 ST）必须写进 `stat_scope_note`**，否则两个交易日之间的家数不可比。

### 2.5 向下兼容论证

- 新实体：v1 消费方只遍历已知 `entity`，未知实体整体跳过 → 零影响。
- `report.source_refs[].entity` 是字符串枚举，新增 `market_overview` 值属于 R3 的枚举扩展。
- v1 报告的「两市成交额」文字（`report.key_points`）继续存在，不删。

### 2.6 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\limitup_scan.md` | 早盘「两市成交额/涨跌家数」文字段 | 改为读 `market_overview.records[0].amount_total / up_count / down_count` |
| `templates\midday.md` | 半日成交额与涨跌家数 | 同上（半日口径需 `market_scope` + `data_as_of` 标注「半日」） |
| `templates\evening_review.md` | 收盘复盘「量能」段 | 同上 |
| `templates\moneyflow.md` | 「量能」与「赚钱效应」段 | 读 `median_change_pct` 替代「指数涨但个股跌」的定性描述 |
| `yf\engine` | `ENG-01 normalizer` 增加 `market_overview` 聚合步骤；`ENG-07 composer` 写入 `source_refs` | 新增一个聚合函数，不影响其他实体 |
| `web\app.js` | `#indices` 面板脚注（现读 `d.meta.amount_total`）与 `#ladder` 面板的涨停/炸板计数 | 改读 `market_overview`；`meta.amount_total` 标为 deprecated 保留一个版本 |
| `web\data\_gen.mjs` | `meta.amount_total` 的发射 | 同步发射 `market_overview` |

---

## 3. G6 港股指数 / 期货 / 港股通额度

### 3.1 三段拆解

| 内容 | 载体 | 字段 |
|---|---|---|
| 恒生指数、恒生科技指数（快照） | `quote`（`market=HK`, `instrument_type=index`） | 复用 v1 `quote` 全部字段 + §1.3 新字段 |
| 恒指期货、恒生科技期货 | `quote`（`market=HK`, `instrument_type=futures`） | + `contract_code` / `expiry_date` / `open_interest` |
| 当日港股通额度 | `fund_flow`（`flow_type=southbound`） | 新增 `quota_total` / `quota_used` / `quota_remain` / `quota_used_pct` / `quota_currency` |

**分时序列不进契约**。控制台 `#hkidx` 现在画的是 `d.x_series.HSI.points[48]`（48 点分时），这是**图表用**数据，不是决策口径；v1 契约本来就是「快照」模型（唯一的序列是 `fund_flow.cumulative_net_5d` 这种标量）。裁决：`x_series` 保持 `x_` 前缀留在 web 层，不进契约；若要进，另立 v2 的 `*_series` 实体，不在本次范围。

### 3.2 新增字段（`fund_flow.records[]`，仅 `flow_type=southbound`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `quota_total` | number | 否 | `null` | 当日额度总额（万元，与已有 `dayAmtThreshold` 口径一致） | `5200000` |
| `quota_used` | number | 否 | `null` | 已用额度（万元） | `1420000` |
| `quota_remain` | number | 否 | `null` | 剩余额度（万元） | `3780000` |
| `quota_used_pct` | number | 否 | `null` | 额度使用率（%），= `quota_used ÷ quota_total × 100` | `27.31` |
| `quota_currency` | enum | 否 | `"cny"` | 额度计价币种：`cny` / `hkd` | `"cny"` |

> 单位沿用 `data-sources.md` §5.3 观察到的「万元」口径（`dayAmtThreshold=5200000` 对应 520 亿额度）。**该口径需 dev 在接入时复核**，不要把万元当元写死。

### 3.3 向下兼容论证

- `quote` 部分同 §1.5。
- `quota_*` 全为可选字段，v1 的 `fund_flow` 记录一个键都不缺；消费方读不到就不显示额度条。
- 不修改 `channel` / `turnover_amount` / `net_buy_available` 的既有含义。

### 3.4 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\hk_brief.md` | 正文②「隔夜外盘四行」与⑥「港股三条主线」中点位表述 | 指数点位改读 `quote`（`market=HK`, `instrument_type=index`） |
| `templates\midday.md` | 港股半日段（G6 已在 TODO 清单） | 同上 |
| `yf\engine` | `ENG-01`：港股指数/期货归一化（受 C-A1 约束）；`ENG-04 flow_scorer`：额度百分比 | 新增归一化分支 |
| `web\app.js` | `#hkidx` 面板（现读 `d.x_series`） | 指数快照改读 `quote`；`points[]` 分时仍读 `x_series`；南向额度加进 `#south` 面板 |

---

## 4. G3 板块关联键：`sector_code`

### 4.1 补法（两处）

| 位置 | 新字段 | 类型 | 必填 | 默认 | 示例 |
|---|---|---|---|---|---|
| `limit_up_pool.summary.top_industries[]` | `sector_code` | string | 否 | `null` | `"BK1036"` |
| `limit_up_pool.records[]` | `sector_code` | string | 否 | `null` | `"BK1036"` |

**关联键定义**：`limit_up_pool.*.sector_code` ↔ `fund_flow(flow_type="main", scope="sector").scope_id`。二者取值域相同（东财板块代码 `BK****`）。

### 4.2 三级匹配规则（引擎侧，必须写死顺序）

1. **精确匹配**：`industry` 名 == `fund_flow.scope_name` → 取该记录的 `scope_id`。
2. **字典匹配**：查本地板块字典（`industry` 名 → `BK` 代码，随 `limit_up_pool` 同批落盘）；命中即用。
3. **失败**：`sector_code = null`，并在 `report.data_gaps` 记一条 `{"field": "limit_up_pool.summary.top_industries[].sector_code", "reason": "板块字典未命中：{industry}", "since": "{trade_date}"}`。

**禁止**用模糊包含匹配（「半导体设备」包含「半导体」）自动兜底——那会把两个不同板块的钱混在一起，比没有更糟。

### 4.3 向下兼容论证

纯可选字段；v1 消费方读 `industry` 名照旧工作。模板侧的 `{% if s.sector_code %}` 判断在字段缺失时走原分支。

### 4.4 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\limitup_scan.md` | 「涨停梯队」按行业聚类的行 | 有 `sector_code` 时追加「主力净额」列，实现「钱和板对不对得上」 |
| `templates\moneyflow.md` | 板块净额与涨停家数对照段 | 同上，改 join 键 |
| `templates\evening_review.md` | 行业维度复盘段 | 同上 |
| `yf\engine` | `ENG-01` 写 `sector_code`（三级匹配）；`ENG-05 sector_ranker` 用 `sector_code` join `fund_flow` | 一处 join 键替换 |
| `web\app.js` | `#ladder`（涨停梯队按行业聚合）与 `#heatmap`（板块资金热图） | 用 `sector_code` 对齐两张表 |

---

## 5. G4 A-H 溢价分位数

### 5.1 新增字段（`hk_quote.records[]`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `ah_premium_pctile_1y` | number | 否 | `null` | 当前溢价率在近 1 年（250 交易日）样本中的百分位（0—100） | `92.4` |
| `ah_premium_mean_1y` | number | 否 | `null` | 近 1 年溢价率均值（%） | `18.62` |
| `ah_premium_sample_size_1y` | integer | 否 | `null` | 实际参与计算的样本数（透明度用，<250 说明历史不全） | `250` |

### 5.2 计算口径（可直接实现）

```
pctile = (count(v < cur) + 0.5 × count(v == cur)) / n × 100      # 百分位秩，与 Excel PERCENTRANK.INC 同口径
```

- 样本：**同一标的**（按 `code`，即 H 股代码）过去 250 个交易日的**日终** `ah_premium_pct`，含当日。
- 去重：同一 `trade_date` 多条只取最后一条（`published_at` 最新）。
- 脏数据处理：`ah_premium_pct = null` 的日子（三源不同时点）不计入样本，但要在 `sample_size` 里体现差额。
- **冷启动阈值**：样本 < 60 时 `ah_premium_pctile_1y = null`，模板不得出现「分位」表述（用 60 日冒充 1 年分位是本条最容易犯的错）。

### 5.3 本地要落多少天（这是本条的关键）

| 问题 | 答案 | 推导 |
|---|---|---|
| 算 250 日分位需要多少历史 | **250 个交易日** | 分位定义就是 250 点 |
| 落盘预留多少 | **300 个交易日** | 250 + 20% 冗余（节假日映射错、单日缺失、口径修正后重算都要回溯） |
| 存储量 | 约 5—8 MB | AH 标的约 150 只 × 300 日 = 4.5 万条，每条约 120 B |
| 落盘位置 | `data\std\{trade_date}\hk_quote.jsonl`（已有层，无需新目录） | 与 `hk_quote` 同批写 |
| 落盘时点 | 每交易日 18:10 收盘后 | 与 `close_review` 的港股批次同步 |
| 首次上线的等待期 | **约 5 个月**才能凑满 250 个交易日 | 期间分位字段为 `null`，用 `ah_premium_mean_1y`（60 日滚动窗口可先上线）做过渡，`sample_size` 如实披露 |

**过渡方案**：上线首日即可给 `ah_premium_mean_1y`（用可得样本算均值，`sample_size` 写真实值），分位则等样本够。这样 5 个月内模板有东西可写，且不会撒谎。

### 5.4 向下兼容论证

三个字段全可选；缺失时 `hk_quote` 与现在逐字段一致。

### 5.5 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\hk_brief.md` | 正文④「A-H 溢价 Top5/Bottom5（含分位说明）」 | 有分位时写「处于近一年 92 分位」，无分位时按既有「分位不可得」分支 |
| `templates\`（位17 晚间港股） | 溢价收敛判断 | 同上 |
| `yf\engine` | `ENG-04 flow_scorer` 增加「历史分位」计算（与情绪温度同为分位逻辑，不新增模块 ID） | 复用一个分位工具函数 |
| `web\app.js` | `#ah` 面板（`panelAh`） | 增加分位徽标；无值时显示「—」 |

---

## 6. G5 南向连续净买入天数

### 6.1 新增字段（`fund_flow.records[]`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `consecutive_days` | integer | 否 | `null` | 同向连续天数（≥1） | `4` |
| `consecutive_direction` | enum | 否 | `null` | `inflow` 连续净买入 / `outflow` 连续净卖出 | `"inflow"` |

### 6.2 计算口径

- 以**同一 `scope` + `scope_id` + `channel`** 的日终 `net_amount` 符号为准（港股通合计用 `scope=market, channel=total`）。
- `net_amount > 0` 记 `inflow`，`< 0` 记 `outflow`，`== 0` 或 `null` **打断计数**并置 `null`。
- 计数从最近一个反向日之后开始；当日计入。
- 上限：连续天数触达本地保留窗口时输出窗口值并在 `note` 写 `"streak>=N，按窗口截断"`——**不允许**悄悄封顶。

### 6.3 本地要落多少天

| 问题 | 答案 | 理由 |
|---|---|---|
| 算 streak 需要多少历史 | 只要「上次反向日」 | 理论上是变长窗口 |
| 落盘预留 | **120 个交易日** | 连续净买入超过 120 天的概率极低；120 天足以让 streak 与实际一致，也够做「近 5 日/20 日累计」复核 |
| 存储量 | < 1 MB | 每日 1—2 条聚合记录 |
| 冷启动 | 上线首日从可得历史起算，`consecutive_days` 可能小于真实值 | 用 `note = "自 {date} 起计"` 标注，避免把「我们只有 3 天数据」说成「只连买 3 天」 |

### 6.4 为什么不用「引擎在 note 里塞结构化串」的旧建议

旧建议（`content-matrix.md` §5）写的是「由引擎在 `note` 内输出结构化串」。**不采纳**：`note` 是人读的自由文本，塞 JSON 串等于造了一个没有类型的隐藏字段，半年后没人敢解析。要么进契约（本条），要么不进（则不写这句）。这是 R4「派生数据不进契约」的例外——streak 需要历史窗口，读取时算不出来，所以必须落字段。

### 6.5 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\hk_brief.md` | 「南向昨天净买 …，连买 〔N〕 天的是这 3 只」 | 读 `consecutive_days`；无值时删该分句（现已有 `{% if %}`） |
| `templates\moneyflow.md` | 南向段 | 同上 |
| `yf\engine` | `ENG-04 flow_scorer` | 增加 streak 计算 |
| `web\app.js` | `#south` 面板（`panelSouth`） | 增加「连买 N 天」徽标 |

---

## 7. G9 产业数字：`event.metrics[]`

### 7.1 裁决：进契约，但用轻量形态

| 方案 | 评价 |
|---|---|
| 新增 `industry_metric` 实体（`content-matrix.md` 原建议） | 需要新采集链路（财报日历、产业链调研）、新的时序归属逻辑；MVP 阶段成本过高 |
| **`event.metrics[]`（推荐）** | 产业数字几乎总是附着在某条事件上（财报、发布会、指引上修），挂在事件上零额外关联成本 |

**边界**：`metrics[]` 只承载**单点事实**（「本季 capex 指引 800 亿美元」）。**季度序列**（连续 8 个季度 capex）留给 v2 的 `industry_metric` 实体，不在本次范围。

### 7.2 新增字段（`event.records[]`）

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `metrics` | array\<object\> | 否 | `null`（或空数组） | 该事件携带的量化事实，≤5 条 | 见下 |

`metrics[]` 子字段：

| 字段 | 类型 | 必填 | 含义 | 示例 |
|---|---|---|---|---|
| `metric_key` | enum | 是 | 指标键：`capex` / `gpu_supply` / `server_shipment` / `wafer_capacity` / `order_backlog` / `price_change` / `other` | `"capex"` |
| `metric_label` | string | 是 | 人读标签（≤20 字） | `"2027 财年资本开支指引"` |
| `value` | number | 是 | 数值（单位由 `unit` 决定） | `800` |
| `unit` | string | 是 | 单位（`usd_bn` / `pcs_10k` / `pct` / `cny_bn` / `usd` 等，自由字符串但须在字典内） | `"usd_bn"` |
| `period` | string | 是 | 口径期间（`FY2027` / `2026Q4` / `2026-12` / `T+0`） | `"FY2027"` |
| `direction` | enum | 否 | 相对上一期：`up` / `down` / `flat` / `null` | `"down"` |
| `source_name` | string | 是 | 来源名 | `"财报电话会"` |
| `source_url` | string | 否 | 来源链接 | `"https://..."` |
| `as_of` | string(datetime) | 是 | 该数字的披露时间 | `"2026-12-10T04:30:00+08:00"` |

### 7.3 JSON 片段

```json
{
  "event_id": "evt-20261210-0011",
  "event_type": "capex",
  "intensity": 71,
  "metrics": [
    {"metric_key": "capex", "metric_label": "2027 财年资本开支指引", "value": 800, "unit": "usd_bn",
     "period": "FY2027", "direction": "up", "source_name": "财报电话会",
     "source_url": "https://example.invalid/earnings-call", "as_of": "2026-12-10T04:30:00+08:00"}
  ]
}
```

### 7.4 向下兼容论证

`metrics` 可选且不改变 `event` 任何既有字段。`event.summary`（≤200 字事实）继续保留——它是叙事，`metrics` 是数字，二者并存不重复（数字进 metrics 后，summary 里可以不再重复写具体数值）。

### 7.5 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\ai_radar.md` | 正文④「算力层：capex、GPU 供给」 | 改为循环渲染 `event.metrics[]` + 板块强弱两张表 |
| `templates\midday.md` | AI 链小节（G9 在其 TODO 清单） | 同上 |
| `templates\moneyflow.md` / `trumplive.md` | 涉及产业数字的段落 | 同上，有 metrics 时优先结构化 |
| `yf\engine` | `ENG-02 extractor` 抽取 `metrics[]`；`ENG-08 validator` 校验 `unit` 在字典内 | 抽取器加一个可选输出 |
| `web\app.js` | `#catalyst`（现读 `d.x_ai_theme.catalysts`）、`#layer`、`#chain` | 改读 `event.metrics[]` 与 `report.watchlist[]` |

---

## 8. G10 轮次 gap：`x_gap_rounds[]`（内部字段）

### 8.1 裁决：进契约，但只挂信封、不进 report

`report.data_gaps[].field` 现在被用来写「0900–0945 轮次缺口」这种**伪路径**，违反契约 §0.1 的字段名规范（字段名必须是可追溯的 `a.b.c`）。改成信封内部字段：

| 位置 | 新字段 | 类型 | 必填 | 默认 |
|---|---|---|---|---|
| `quote` / `limit_up_pool` 信封 | `x_gap_rounds` | array\<object\> | 否 | `null` |

`x_gap_rounds[]` 子字段：

| 字段 | 类型 | 必填 | 含义 | 示例 |
|---|---|---|---|---|
| `round_at` | string(datetime) | 是 | 缺失轮次的计划时点 | `"2026-12-10T09:31:00+08:00"` |
| `source_id` | string | 是 | 缺失的源（与 `data-sources.md` 一致） | `"eastmoney_ztpool"` |
| `expected_at` | string(datetime) | 否 | 下一次补偿时点 | `"2026-12-10T09:32:00+08:00"` |
| `http_status` | integer\|null | 否 | 该轮 HTTP 状态（若已发出请求） | `null` |
| `reason` | string | 是 | 失败原因（枚举以外的自由文本，≤60 字） | `"timeout 20s"` |

### 8.2 流向

```
采集层写 x_gap_rounds（信封内，随批次落盘）
      ↓  ENG-07 composer 读取，聚合成一句话
report.data_gaps[] ← {"field": "quote.x_gap_rounds", "reason": "早盘 09:31—09:45 缺失 3 个轮次", "since": "2026-12-10"}
```

**约束**：渲染层只能读 `report.data_gaps`，**不得**直接读 `x_gap_rounds`（R6）。`x_` 字段的读者是引擎与运维，不是内容。

### 8.3 向下兼容论证

`x_` 前缀是 v1 §8 已允许的内部扩展位；v1 消费方不读它以求得任何结论。

### 8.4 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\limitup_scan.md` | 「数据缺口」段（已有 `{{ report.data_gaps }}` 循环） | 零改动：缺口改为结构化来源后，文字反而更准 |
| `yf\engine` | `COL-01` / `COL-02` 写 `x_gap_rounds`；`ENG-07` 聚合为 `data_gaps` | 采集层加字段，合成器加一段 |
| `web\app.js` | `#health` 面板 | 增加「今日轮次缺口 N 个」行（读 `x_gap_rounds` 是**运维视图**，允许） |

---

## 9. G12 封面文案：`report.title_short`

### 9.1 裁决：进契约，命名为 `title_short` 而不是 `rendered.cover_text`

`report.rendered` 的语义是「产物文件路径字典」（`long_image`/`html`/`wechat`/`video_script`）。往里塞一个文案字段会让「rendered = 文件路径」这条语义破掉，后续没人知道哪些键是路径、哪些是文本。所以另立平级字段：

| 字段 | 类型 | 必填 | 默认 | 含义 | 示例 |
|---|---|---|---|---|---|
| `title_short` | string | 否 | `null` | 封面/九宫格用短标题，**≤12 个汉字**，由模板或运营给；`null` 时渲染层回退为 `title` 截断 | `"关税落地，设备接棒"` |

### 9.2 约束

- 长度 ≤12 个汉字（超长由 `ENG-08 validator` 截断并记一条日志，不阻断发布）。
- 不得包含契约禁词表内容（`config\rules\banned_words.yaml`，C7 之外的独立检查）。
- 渲染层回退规则写死：`title_short or title[:12]`。

### 9.3 向下兼容论证

纯可选；v1 渲染器的截断逻辑不变。

### 9.4 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\evening_review.md` / `limitup_scan.md` | 长图/九宫格封面文案（G12 在其 TODO 清单） | 读 `title_short`，缺失时回退 |
| `yf\engine` | `ENG-08 validator` 加长度检查 | 一行校验 |
| `RND-01 long_image` | 封面渲染 | 回退逻辑 |

---

## 10. G11 分发回执：v1 用 CSV，v2 再进契约

### 10.1 为什么 v1 不能进契约（时序论证）

`report` 是**不可变快照**：18:00 生成、18:30 定版，落盘后不再改（C5 还禁止 `published_at` 早于输入的 `data_as_of`）。而分发回执是**事后追加**的事实：18:00:12 发公众号、18:00:40 收到 `msgid`。把回执写进 `report` 会破坏「快照不可变」，并让「补发一次」变成「生成一个新版本」，把版本号浪费在回执上。

**所以回执必须是独立表**，只是 v1 阶段用 CSV（零开发成本）而不占用契约。

### 10.2 v1 边界（写死）

| 边界 | 规则 |
|---|---|
| 载体 | `output\{trade_date}\dispatch.csv`（UTF-8，带 BOM，Excel 可直接打开） |
| 写入方 | 分发层（`DSP-01..05`）追加写，一行一次分发尝试 |
| 读取方 | 运营（SLA 对账）、`distribution-plan.md` 的效果归因、Web 控制台（可选面板） |
| **不进** | `report.rendered`、`report` 任何字段、任何 v1 实体 |
| 幂等 | 同一 `report_id + version + platform` 只允许一条 `status=success`；重发另起一行并写 `attempt` |
| 保留 | 与报告同寿命（永久），按 `trade_date` 分文件 |
| v2 迁移 | 若进契约，新增实体 `distribution`（append-only），CSV 全量导入，字段名不改（见 §10.3） |

### 10.3 CSV 字段表（19 列，按此顺序）

| # | 列名 | 类型 | 必填 | 含义 | 示例 |
|---|---|---|---|---|---|
| 1 | `report_id` | string | 是 | 报告 ID（v1 §7） | `a_share-pre_market-20261210` |
| 2 | `version` | integer | 是 | 报告版本号 | `2` |
| 3 | `zone` | enum | 是 | 专区 | `a_share` |
| 4 | `report_type` | enum | 是 | 时段 | `pre_market` |
| 5 | `slot_code` | string | 是 | 栏目位编号（`Z{专区}-S{时段}`） | `ZA-PM` |
| 6 | `column_index` | string | 是 | 位号（与 `content-matrix.md` 对齐） | `位01` |
| 7 | `platform` | enum | 是 | 渠道：`wechat` / `xhs` / `x` / `video` / `web_push` / `community` | `wechat` |
| 8 | `channel_account` | string | 否 | 具体账号/副号 | `YF港股通` |
| 9 | `scheduled_at` | string(datetime) | 是 | 计划发布时刻 | `2026-12-10T08:18:00+08:00` |
| 10 | `published_at` | string(datetime) | 否 | 实际发布时刻（`status=success` 时必填） | `2026-12-10T08:18:42+08:00` |
| 11 | `status` | enum | 是 | `success` / `failed` / `pending` / `retry` / `dead` | `success` |
| 12 | `post_id` | string | 否 | 平台侧消息 ID（`msgid`/`note_id`/`tweet_id`） | `1000000001` |
| 13 | `url` | string | 否 | 发布后的链接 | `https://mp.weixin.qq.com/s/xxxx` |
| 14 | `error_code` | string | 否 | 失败时的平台/网络错误码 | `45009` |
| 15 | `error_msg` | string | 否 | 失败原因（≤200 字，脱敏） | `API 调用超过日限额` |
| 16 | `attempt` | integer | 是 | 第几次尝试（从 1 起） | `1` |
| 17 | `latency_ms` | integer | 否 | 从调用到返回的耗时 | `1420` |
| 18 | `operator` | string | 是 | `auto` 或人工账号 | `auto` |
| 19 | `note` | string | 否 | 备注（如「补发」「改标题后重发」） | 补发 |

**SLA 对账口径**：`published_at - scheduled_at` ≤ 0 才算按时；`status=failed` 的行不计入到达率，但要在日报里单列，避免「失败被分母吃掉」。

### 10.4 v2 的实体草案（本次不生效，仅登记）

```json
{
  "schema_version": "2.0.0",
  "entity": "distribution",
  "records": [{
    "report_id": "a_share-pre_market-20261210", "version": 2, "zone": "a_share",
    "report_type": "pre_market", "slot_code": "ZA-PM", "column_index": "位01",
    "platform": "wechat", "channel_account": "YF百晓生", "status": "success",
    "scheduled_at": "2026-12-10T08:18:00+08:00", "published_at": "2026-12-10T08:18:42+08:00",
    "post_id": "1000000001", "url": "https://mp.weixin.qq.com/s/xxxx",
    "error_code": null, "error_msg": null, "attempt": 1, "latency_ms": 1420,
    "operator": "auto", "note": null
  }]
}
```

**为什么标 `2.0.0` 而不是 `1.1.0`**：实体一旦进契约，`report` 的不可变性与「回执必须在报告之后产生」就形成时序依赖，v1 的 C5 校验（`data_as_of` 不得晚于 `published_at`）需要针对该实体单独写例外条款——那是一次**语义变更**，属于主版本。

### 10.5 受影响下游

| 下游 | 具体位置 | 改动性质 |
|---|---|---|
| `templates\*.md`（8 个） | 无 | 不渲染回执，零改动 |
| `yf\engine` | 无（回执由分发层写） | 零改动 |
| `web\app.js` | 新增可选面板「分发回执」（读 CSV 转换后的 JSON） | 新增，不影响现有面板 |
| `distribution-plan.md` | 效果归因章节 | 引用 CSV 列名作为口径 |

---

## 11. G7 / G8 的裁决（不进契约）

| 缺口 | 裁决 | 一句话理由 |
|---|---|---|
| **G7 公告与券商晨会摘要** | **v1 维持文字承载，不进契约**（也非「永不需要」，属于 v2 待评估） | `report.headline[]` 已有 `rank`/`text`/`impact`/`sectors[]` 四件套，足以表达「公告按可交易性排序」；单独立 `announcement` 实体需要新的采集链路与去重逻辑，收益只覆盖位01 一个栏目位。**触发再评估的条件**：出现「公告检索/公告日历」类需求，或报价单里客户明确要「公告维度筛选」。 |
| **G8 事件历史类比** | **不进契约（派生数据）** | 类比样本 = 历史 `event` + 历史 `quote` 的**复算结果**，属于查询视图而非事实。契约存派生值会导致「样本口径一改，历史全错」。落地方式：离线复算脚本 → `output\{trade_date}\analogs.csv`（建议列：`cluster_type, analog_event_id, analog_date, sector_code, excess_t1, excess_t3, excess_t5`），模板读 CSV 或读报告里的文字结论。 |

**G8 复算口径（写清，避免各人算出各数）**：

```
样本域：event_type 相同 且 direction 相同 的历史事件，取最近 5 年
板块：该事件 mapped_sectors 中 relation=direct 的板块
收益：板块指数在事件后 T+1 / T+3 / T+5 相对沪深 300 的超额收益（%）
展示：样本 ≥3 才展示中位数；<3 显示「样本不足，不做类比」
```

---

## 12. 受影响下游总表（跨缺口汇总，按文件）

### 12.1 模板（`templates\*.md`）

| 模板 | 受影响缺口 | 需要改的段落/占位符 |
|---|---|---|
| `premarket.md` | G1、G2、G7、G11 | 「## 隔夜与今晨」（`report.headline` 循环）、`report.key_points` 的量能表述 |
| `hk_brief.md` | G1、G4、G5、G6、G11 | ②「隔夜外盘四行」、④「A-H 溢价 Top5/Bottom5」、⑤「南向资金」、⑥「港股三条主线」 |
| `trumplive.md` | G2、G8、G9、G11 | ③「主事件卡」、⑤「历史类比」、事件 `metrics` 渲染 |
| `ai_radar.md` | G1、G2、G9、G11 | ③「隔夜海外 AI 标的异动」、④「算力层 capex/GPU 供给」 |
| `moneyflow.md` | G2、G3、G5、G9、G11 | ①「结论」中的量能句、③「板块净额 Top5」、⑤「南向」、⑦「主线权重」 |
| `limitup_scan.md` | G2、G3、G10、G12 | 「涨停梯队」行业聚类、封面文案、`data_gaps` 段 |
| `midday.md` | G2、G6、G9 | 半日成交额/涨跌家数、港股半日段、AI 链小节 |
| `evening_review.md` | G2、G3、G8、G11、G12 | 收盘量能段、行业复盘、历史类比、封面文案 |

> **口径冲突已记录**：`content-matrix.md` §5 的「影响的栏目位」列与各模板文末 TODO 清单**不完全一致**（例：§5 说 G1 影响位01/02/04，`premarket.md` 的 TODO 还列了 G2/G7/G11）。本草案以**模板文末 TODO 清单**作为下游副作用清单的唯一依据，`§5` 用于栏目位视角；两者差异建议在 T2 文档下次修订时对齐（不属于本任务范围）。

### 12.2 引擎（`yf\engine\`，**尚未落盘**）

当前仓库只有 `yf\mapping.py`、`yf\cache.py`、`yf\config.py`、`yf\http.py`、`yf\util.py`、`yf\collectors\base.py`，**没有 `yf\engine\` 目录**。因此按 `architecture.md` §3.2 的模块 ID 归口，dev 落盘时按下表实现：

| 模块 ID | 模块 | 受影响的 v1.1 工作 |
|---|---|---|
| `COL-01` / `COL-02` | 行情 / 涨停池采集 | 新增 `fs` 串（美股、外汇、利率、港股指数/期货）；写 `x_gap_rounds` |
| `COL-04` | 资金流采集 | `consecutive_days`、`quota_*` 的原始值落盘 |
| `COL-05` | 港股采集 | A-H 溢价历史日终值落盘（300 交易日） |
| `ENG-01` | normalizer | `instrument_type`/`value_unit` 白名单置 null；`market_overview` 聚合；`sector_code` 三级匹配 |
| `ENG-02` | extractor | 抽取 `event.metrics[]` |
| `ENG-04` | flow_scorer | 分位工具（A-H 分位 + 情绪温度）、`consecutive_days` streak |
| `ENG-05` | sector_ranker | 用 `sector_code` join；按 C-A3 过滤指数记录 |
| `ENG-06` | picker | 按 C-A3 过滤；`title_short` 不参与 |
| `ENG-07` | composer | 把 `x_gap_rounds` 聚合成 `data_gaps`；写 `source_refs`（含 `market_overview`） |
| `ENG-08` | validator | `title_short` 长度、`event.metrics[].unit` 字典校验、C1 对 `market_overview` 的排除 |

**`yf\mapping.py` 与 `yf\config.py` 不需要改代码**：新增枚举值靠 `config\sources.yaml` 的 `field_map.enum` 表达（`mapping.py` 已支持 `enum` 映射，未命中走 `default`）。

### 12.3 控制台（`web\app.js` + `web\data\_gen.mjs`）

| 面板 id | 现读数据 | v1.1 改读 | 涉及缺口 |
|---|---|---|---|
| `#indices` | `d.x_index[]`、`d.meta.amount_total` | `d.quote`（`instrument_type=index`）、`d.market_overview.records[0]` | G1、G2 |
| `#hkidx` | `d.x_series.HSI/HSTECH` | 快照改读 `d.quote`（`market=HK`）；`points[]` 仍读 `x_series` | G6 |
| `#south` | `d.fund_flow.records[flow_type=southbound]` | 同左 + `consecutive_days`、`quota_*` | G5、G6 |
| `#ah` | `d.hk_quote.records[]` | 同左 + `ah_premium_pctile_1y` | G4 |
| `#ladder` | `limit_up_pool.summary` + `records[].consecutive_days` | 同左 + `sector_code` join | G3 |
| `#heatmap` / `#mainflow` | `d.fund_flow`（`scope=sector`） | 用 `sector_code` 对齐涨停聚类 | G3 |
| `#catalyst` / `#layer` / `#chain` | `d.x_ai_theme` | `d.event` 的 `metrics[]` + `report.watchlist[]` | G9 |
| `#health` | `d.meta.sources[]` | 同左 + `x_gap_rounds` 汇总 | G10 |
| `renderHead()` | 硬编码文案（成交额、情绪温度句子） | 读 `market_overview` 与 `report.money_signal` | G1、G2 |
| 新增「分发回执」 | — | `dispatch.csv` 转换出的 JSON | G11 |

`web\data\_gen.mjs` 是造数脚本，需要同步：发射 `market_overview` 实体、给 `quote` 打 `instrument_type`、把 `x_index` 并回 `quote`、保留 `x_series` 与 `x_ai_theme`（后者在 G9 落地前仍是唯一来源）。

---

## 13. 兼容性与迁移步骤（给 dev 的落地顺序）

| 步 | 动作 | 前置 | 回滚 |
|---|---|---|---|
| 1 | `data-contract.md` 正文升 1.1.0（按本草案逐节合入） | 本草案评审通过 | git revert |
| 2 | `config\sources.yaml` 加新 `fs` 串与 `enum` 值；跑一次采集 | 步 1 | 删配置项 |
| 3 | `ENG-01` 写新字段（全部允许 `null`），**先只写不读** | 步 2 | 关开关 |
| 4 | 历史回填：`hk_quote` 溢价日终值回填到 300 交易日（能拿到多少填多少） | 步 3 | 不回滚（纯历史） |
| 5 | 模板逐个切换（每切一个栏目位观察一天） | 步 3 | 模板回退 |
| 6 | `web` 面板切换；`meta.amount_total` 标 deprecated 保留 2 周 | 步 3 | 面板回退 |
| 7 | 移除 `x_index`（G1/G2 稳定后），保留 `x_series`、`x_ai_theme` | 步 6 上线 2 周无异常 | 恢复旧键 |

**双写期**：步 3—6 之间，同一事实会有「新字段 + 旧的 `x_` 字段」两份，这是**允许的**，但必须在 2 周内收敛，否则又会长出第三份真值。

---

## 14. 自洽性检查（提交评审前逐条打勾）

| # | 检查 | 结论 |
|---|---|---|
| 1 | 12 条缺口全部有裁决：进契约 9（G1—G6、G9、G10、G12）/ 不进契约 2（G7、G8）/ CSV 过渡 1（G11） | 通过 |
| 2 | 没有新增必填字段 | 通过 |
| 3 | 没有删除/改类型/改含义 | 通过 |
| 4 | 新字段全部 snake_case，无驼峰、无中文键 | 通过 |
| 5 | 金额单位元（港元加 `_hkd`）、比率单位 % | 通过（`quota_*` 为万元，已显式标注，与源口径一致） |
| 6 | 每条都给 JSON 片段与默认值 | 通过 |
| 7 | 每条都给向下兼容论证 | 通过 |
| 8 | 每条都列下游文件（模板/引擎/控制台） | 通过（§12 汇总 + 各节分列） |
| 9 | 不复制既有真值（R5） | 通过（§2.3 明确分工） |
| 10 | 派生数据不进契约（R4）或给出例外理由 | 通过（G8 不进；G4/G5 因需历史窗口例外，理由已给） |
| 11 | 未声称任何接口已验证 | 通过（`secid` 前缀、万元口径、`x_` 历史回填均标「待 dev 实测/复核」） |
| 12 | 与 v1 §8 的版本策略一致 | 通过（1.1.0 次版本；G11 的实体化标 2.0.0 并说明理由） |

---

## 15. 未决项（评审要回答的问题）

| # | 问题 | 需要谁定 | 影响 |
|---|---|---|---|
| 1 | `quote.market` 扩枚举后，`yf\` 内是否存在对 `market` 的严格白名单校验（会在遇到 `US/HK/INDEX_CN` 时报错） | dev 复核 | 决定是否需要在 `yf\config.py` 加 `KNOWN_MARKETS` |
| 2 | 东财美股/外汇/利率/港股指数的 `secid` 前缀规则 | **待 dev 实测** | 决定 `config\sources.yaml` 能否落地 |
| 3 | `quota_*` 的万元口径与 `dayAmtThreshold` 是否同一单位 | **待 dev 实测** | 差 1 万倍会影响额度展示 |
| 4 | A-H 溢价历史能否回填（数据源是否提供历史 `ah_premium_pct`） | ops 确认 | 决定分位是「等 5 个月」还是「回填后立即可用」 |
| 5 | `market_overview` 的涨跌家数是否需要按「剔除 ST / 剔除新股」细分 | 投研 | 决定是否再加 `up_count_ex_st` 类字段（本轮不加） |
| 6 | `event.metrics[].unit` 的单位字典由谁维护 | 投研 + dev | 决定校验是硬失败还是告警 |
| 7 | G7 的再评估触发条件是否成立（是否有客户要「公告口径」） | 商务 | 决定 v2 是否立 `announcement` 实体 |
