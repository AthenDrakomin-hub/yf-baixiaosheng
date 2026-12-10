# 数据采集层使用说明（t3 交付 · 给 t5 引擎 / t7 集成）

| 项 | 值 |
|---|---|
| 代码位置 | `D:\自动化任务\yf-finance-hub\yf\` |
| 入口 | `from yf import collect` / `get_config` |
| 契约 | `docs/data-contract.md` v1.0（本层严格对齐；1 处扩展见 §5） |
| 选型 | `docs/tech-selection-collectors.md`（自研 requests 直连） |
| 源实测 | `docs/probe-results.md`（`scripts/probe_sources.py` 生成） |
| 健康检查 | `scripts/collect_check.py` |

---

## 1. 30 秒上手

```python
import sys; sys.path.insert(0, r"D:\自动化任务\yf-finance-hub")
from yf import collect

env = collect("limit_up_pool")          # → 契约信封 dict
print(env["count"], env["records"][0]["summary"]["limit_up_rate"] if False else env["records"][0]["summary"])
```

命令行：

```powershell
cd D:\自动化任务\yf-finance-hub
# 联网全量检查（每源 状态/耗时/条数/字段缺失，退出码 0/1）
python scripts\collect_check.py
# 快速冒烟（行情只翻 2 页）
python scripts\collect_check.py --quick
# 离线（只读 data/fixtures，不发任何请求）
python scripts\collect_check.py --offline
# 抓一次当离线基线（t5/t7 靠它离线跑通）
python scripts\collect_check.py --capture
# 只跑某几类 + 存 JSON
python scripts\collect_check.py --only quote,lhb --json data\cache\check.json
# 数据源实测（可重复执行，产出 docs/probe-results.md）
python scripts\probe_sources.py
```

---

## 2. 数据种类清单（`yf.collectors.REGISTRY`）

| kind | entity | zone | 主源 → 备源 | 契约必填字段（缺失即 FAIL） |
|---|---|---|---|---|
| `quote` | quote | a_share | 东财 clist → 新浪行情中心 → 新浪按代码 | code/market/price/prev_close |
| `limit_up_pool` | limit_up_pool | a_share | 东财 ztpool（+zbpool 炸板 +ulist/腾讯补量比） | code/name/price/first_seal_time/seal_amount/consecutive_days/vol_ratio |
| `sector_flow` | fund_flow | money_flow | 东财 clist(fs=m:90+t:2) → 新浪板块资金流 | flow_type/scope/scope_id/scope_name/net_amount |
| `stock_flow` | fund_flow | money_flow | 东财 clist 按 f62 排序（**无备源**） | flow_type/scope/scope_id/net_amount |
| `lhb` | lhb | a_share | 东财 datacenter 榜单 + DETAILSBUY/SELL 席位明细 | code/name/net_buy/seats |
| `margin` | fund_flow | money_flow | 人工 CSV（默认关闭） | flow_type/margin_balance |
| `hk_quote` | hk_quote | hk_stock | 东财 stock/get（f59 还原）→ 腾讯 | code/name/price_hkd/prev_close_hkd/change_pct |
| `southbound` | fund_flow | money_flow | 东财 kamt（南向有值，北向恒 null） | flow_type/scope/scope_id |
| `index_global` | quote | trump | 东财 stock/get（DJIA/NDX/SPX/UDI/SOXX） | code/market/name |
| `index_cn` | quote | a_share | 东财 stock/get（000001.SH 等） | code/market/name |
| `news` | news_stream（扩展） | mixed | 财联社 → 东财快讯 → 新浪 7×24 | news_id/title/publish_time/source |
| `event_trump` | event | trump | news 关键词 + 白宫 RSS + Google News | event_id/event_type/intensity/mapped_sectors |
| `event_ai` | event | ai | 同上（AI 词表） | 同上 |

---

## 3. 信封与降级

每个 `collect()` 返回**契约信封**（`schema_version/entity/zone/trade_date/batch_id/data_as_of/produced_at/stale/source/count/records`），
无论成功与否都不抛异常（除 `kind` 拼错）。

### 3.1 降级顺序

```
主源 → 备源 → 当日缓存(过期也用) → last-good → data/fixtures → 空结果 + x_degraded=true
```

`x_trace` 里能看到每一跳的结果：

```json
"x_trace": {
  "kind": "quote", "origin": "fallback",
  "errors": ["primary: CollectorError: eastmoney_push2_clist: http 502 (http=502)"],
  "steps": [{"step": "primary", "ok": false, "ms": 1400}, {"step": "sina_market_center", "ok": true, "ms": 9200, "count": 5582}],
  "elapsed_ms": 10800
}
```

### 3.2 `stale` 的语义（重要，t5 必须按这个用）

按 `data-contract.md §0.3`，但**区分时段**：

| 场景 | 判定 |
|---|---|
| 交易时段内（09:30-11:30 / 13:00-15:00） | `age > 阈值`（quote 5s / 涨停池 90s / 港股 10s / 资金流 300s） |
| 非交易时段 | **数据归属日 == 最近交易日 → 不算 stale**（盘前拿上一交易日收盘快照是唯一正确答案） |
| `lhb` | T+1 数据，比日期 |
| `event` | 恒 10 分钟阈值 |
| 来自 cache/last_good/fixture | **恒 `stale=true`** |

`stale=true` 的记录**可展示、不可进入 report.conclusion**（契约要求）。

### 3.3 `x_` 字段（契约 §8 允许，生产报告不输出）

| 字段 | 含义 |
|---|---|
| `x_trace` | 降级链路、每跳耗时、错误、`required_missing` |
| `x_degraded` | 全部源失败（records 为空） |
| `x_data_gaps` | 数据缺口列表（如恒科缺失、美债缺失），格式与 `report.data_gaps[]` 同构，可直接搬进报告 |
| `x_broken_pool` | 炸板池原始记录（limit_up_pool） |
| `x_semantics` | 字段语义存疑标记（南向 `quota_usage_suspected`） |
| `x_scoreable` | **v1.1 前向兼容**：非股票（指数/外汇/利率）为 false，t5 选股打分必须跳过 |
| `instrument_type` / `value_unit` / `is_proxy` / `proxy_of` | v1.1 前向兼容字段（见 §5） |

---

## 4. 缓存与 fixture

```
data/cache/{trade_date}/{kind}.json        当日缓存（ttl 按 kind 配在 config.cache.ttl_sec）
data/cache/last_good/{kind}.json           最近一次成功（降级用）
data/fixtures/{kind}.json                  离线基线（--capture 生成，含 fixture_meta.captured_at）
data/manual/margin_daily.csv               两融人工录入兜底（表头已建，默认关闭）
data/raw/{trade_date}/{source_id}/         原始响应（config.http.save_raw=true 时落盘）
```

`kind` 里的 `.` 会转成 `__` 做文件名（如 `event_trump` 保持原样，`a_share.quote` → `a_share__quote`）。

---

## 5. 与契约的两处差异（必须知道）

### 5.1 `news` 用扩展 entity `news_stream`

契约冻结的 7 个实体里没有「新闻」。新闻是**事件的原料**，events 适配器负责
`news_stream → event`（分类/强度/板块映射）。这样契约 §6「不可解释的事件只进流、不进表」
才能落地。字段结构见 `yf/collectors/news.py` 的 `NEWS_FIELDS`。
若 t5/t7 需要持久化，请落 `data/std/{trade_date}/news_stream.jsonl`，不要塞进 `event`。

### 5.2 v1.1 前向兼容字段（R1 裁决）

| 约定 | 落地 |
|---|---|
| `market` 枚举不写死 | 白名单在 `config/sources.yaml → markets.known`（`[SH,SZ,BJ,HK,US,INDEX_CN]`），代码只读配置 |
| `market=HK` 只允许指数/非个股 | `a_share._quote_record` 里断言：market==HK 直接丢弃该条（港股个股只能出现在 `hk_quote`），避免同一标的两个真值 |
| 指数/外汇/利率字段必须 null | `yf.util.apply_instrument_type()` 把 `total_mv/float_mv/turnover_rate/vol_ratio/pe_ttm/pb/board/industry/limit_up_price/...` 全部置 `null`（**不是 0**），并打 `x_scoreable=false` |
| 不参与选股打分 | t5 选股/打分只吃 `x_scoreable == true` 的记录 |

### 5.3 给 t5 的提醒：`event.metrics[].unit` 枚举

R4 裁决的 unit 枚举是 **`pct / bp / usd_bn / cny_bn / count / index_pt`**，owner 是**引擎层（t5）**。
采集层不做该字段，但已把可用单位写进 `sources.yaml → markets.instrument_types` 与
各记录的 `value_unit`（`cny_share/hkd_share/usd_share/index_pt/cny_per_unit/pct`）。
两套枚举**不要混用**：`value_unit` 描述采集记录，`unit` 描述 report.metrics。
缺失或不在枚举内 → 记 `warn` 进 `data_gaps`，不硬失败。

---

## 6. 已知缺口（t5/t7 必须当输入条件处理）

| 缺口 | 描述 | 采集层行为 |
|---|---|---|
| 北向净买入 | 2024-08-19 起停止披露 | `flow_type=northbound` 的 `net_amount` 恒 `null` + `net_buy_available=false` + `note` |
| 南向语义 | `dayNetAmtIn` 收盘后恰等于额度阈值，疑为「额度使用量」 | `net_amount` 照填 + `x_semantics=quota_usage_suspected` + `x_quota_threshold` |
| 恒生科技 | `124.HSTECH` 可得；若失败 | 写 `x_data_gaps`，界面显示「恒科：数据缺失」，**不许恒指冒充** |
| 美债 10Y | 无免费源（新浪空串、东财 rc=100） | `price_index=null` + `x_unavailable` + `x_data_gap`，TRUMP-FED 规则降级为「利率方向不明」 |
| 两融 | 东财报表名不存在 | 人工 CSV（默认关闭），缺失时 `margin_*` 全 `null` |
| A-H 历史分位 | `push2his` 本轮不可达 | 只能当日积累；接口参数已记录在 `probe-results.md` |
| 个股主力净额备源 | 新浪只支持单只查询 | `stock_flow` 无备源，东财不可用时走 last-good/fixture |
| 港股通十大活跃股 | kamt 不提供 | `top_active=null` + note |
