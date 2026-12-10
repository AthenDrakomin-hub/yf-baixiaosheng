# 分时序列数据源与字段契约（t19）

| 项 | 值 |
|---|---|
| 用到的接口 | 新浪 `CN_MarketDataService.getKLineData`（5min / 日 K）、腾讯 `appstock/app/minute/query`（1min） |
| 代码 | `yf\collectors\series.py`（适配器）、`scripts\alpha_decay.py`（衰减曲线）、`scripts\archive.py`（序列归档 + backfill） |
| 契约 | `docs\data-contract.md` §8 扩展字段 `x_series`（本文件 §3 给完整结构） |
| 上位需求 | `docs\backtest-spec.md`（30min / 2h 衰减）+ `docs\prd.md` §3 走势条 |
| 选型方法 | `github-tech-optimizer` 流程（只用于选型，未据此重构既有模块） |

---

## 1. 三源实测（2026-12-10 04:5x，全部无 key）

| 维度 | 新浪 5min（**主源**） | 腾讯分时 1min（**备源/港股**） | 东财 push2 分时（**弃用**） |
|---|---|---|---|
| 端点 | `/api/json_v2.php/CN_MarketDataService.getKLineData?symbol=sh600255&scale=5&datalen=48` | `/appstock/app/minute/query?code=sh600255` | `push2/api/qt/stock/trends2`、`fflow/kline` |
| 实测 HTTP | **200** | **200** | **502**（clist 系自 t3 起持续被本机 IP 限流） |
| 返回结构 | `list[{day,open,high,low,close,volume,amount,ma_price5,ma_volume5,ma_price10,ma_volume10,ma_price30,ma_volume30}]` | `min_data={...}`（**非标准 JSON**，需从第一个 `{` 解析）；`data.<code>.data.data` 为文本行 `"0930 3.00 301605 90481500.00"`（HHMM 价 量 额） | — |
| 点数 | **48 点/日**（正好一个交易日 5min） | **240 点/日**（1min 全量） | — |
| 延迟（实测） | 首根 09:35，末根 15:00（收盘后即齐） | 首根 09:30（沪深）/09:34（港股），港股延到 18:31（含收市竞价） | — |
| 港股 | **✗** `symbol=00700` 返回 `{"__ERROR":...,"__ERRORMSG":...}` | **✓** `hkHSI` / `hkHSTECH` / `hk00700` 均可用 | ✗ |
| A 股指数 | **✓** `sh000001` / `sz399001` / `sz399006` | ✓ `sh000001` | ✗ |
| 日 K | **✓** `scale=240&ma=no&datalen=250` → 实测 250 根（2025-11-28 → 2026-12-09） | 需 `kline/mkline`：**实测连接被重置**（`web.ifzq` → `web3.ifzq` 解析后 RemoteDisconnected） | ✗ |
| 复权 | `none`（不复权）；48 根窗口内不含除权影响 | `none` | — |
| 限频（经验） | ≤3 req/s（本适配器走 host 令牌桶 4/s + 抖动 200—500ms） | ≤5 req/s | — |

**选型结论**：A 股与 A 股指数走新浪 5min（一次拿满 48 点，字段最全）；
港股指数的走势条只有腾讯能做（新浪港股接口直接报错），用 1min 聚合到 5min；
日 K 基准列（`--backfill`）也只能走新浪（腾讯 mkline 不可达）。
**东财分时彻底放弃**——它与 clist 同源，限流未恢复前不可依赖。

---

## 2. 1min → 5min 聚合规则（不是插值）

`series.resample_points(points, 5)`：

```
按时间排序 → 每 5 根取「第 5 根的真实成交价」→ 成交量累加
尾部不足 5 根 → 保留最后一个真实点（不丢、不补）
每个输出点的 x_aggregated_from 记录它由几根真实 K 线合并而来
```

- **不生成任何不存在的点**：没有「9:33 没数据就取 9:32 前值」这种逻辑；
- 港股 240 点 → 48+ 点（收市竞价时段会多出几根，实测 hkHSI 67 点，属真实点位，予以保留）。

---

## 3. `x_series` 字段契约

```json
{
  "sh000001": {
    "points": [{"ts": "2026-12-09T09:35:00+08:00", "price": 3630.072, "volume": 132793}, ...],
    "scale": "5min",
    "source": "sina_kline_5min",
    "data_as_of": "2026-12-09T15:00:00+08:00",
    "is_proxy": false
  },
  "hkHSI": {
    "points": [{"ts": "2026-12-09T09:34:00+08:00", "price": 22408.6, "volume": 349799}, ...],
    "scale": "5min",
    "source": "tencent_minute",
    "data_as_of": "2026-12-09T18:31:00+08:00",
    "is_proxy": false
  }
}
```

采集器信封（`entity="series"`，§8 扩展实体）额外带：

| 字段 | 含义 |
|---|---|
| `records[].code` | 规范化 symbol（`sh600255` / `hkHSI`），**不是裸 6 位代码** |
| `records[].scale` | `5min`（当前唯一输出；适配器支持 `1min` 但不落盘） |
| `records[].source` | `sina_kline_5min` / `tencent_minute` |
| `x_universe` | 本次请求的标的清单（≤40） |
| `x_sources` | `{code: source}`，一眼看出哪条来自备源 |
| `x_data_gaps` | 逐标的失败原因（两源都失败才记，不静默） |

**硬约束**：点数 < 2 的序列直接丢弃并记 gap；`None` 表示不可得，**永不填 0**。

---

## 4. 覆盖策略（≤40 条，dashboard ≤3MB 实测 2.2MB）

优先级（`series.build_universe`，顺序即优先级，去重截断）：

1. 指数 5 条：`sh000001`、`sz399001`、`sz399006`、`hkHSI`、`hkHSTECH`
2. 当日 `picks`（premarket + evening）
3. 涨停池按封单强度（`seal_ratio`）前 15
4. 主力净额榜前 8（`stock_flow`）
5. 板块领涨股前 10（`sector_flow.x_leader_code`）

实测抓取结果：**37 条序列 / 1766 点 / fixture 120KB**（34 条新浪 48 点 + 3 条腾讯聚合）。

---

## 5. 备份与降级链

```
新浪 5min（A股/指数） → 腾讯 1min 聚合（A股备源 & 港股唯一源） → data\series\{date}\{code}.jsonl 归档 → series fixture/last_good → null + data_gaps
```

- `data\series\{date}\{code}.jsonl`：一行一点（`ts/price/volume/scale/source/is_proxy`），供 `alpha_decay.py` 复算；
- `data\fixtures\series.json`：真实抓取一次的快照（`--capture` 生成），离线全链路靠它；
- `scripts\archive.py --backfill`：用新浪日 K 给 `data\bt\{date}.csv` 补 9 个基准列（`hist_close/hist_ma5/hist_ma20/hist_ret_20d_pct/hist_ret_60d_pct/hist_vol_ma5/hist_bars/hist_as_of/hist_adjust`），补不到写 `null`，复权口径 `none` 明写在列里。

---

## 6. 衰减曲线口径（`scripts\alpha_decay.py`）

| 项 | 定义 |
|---|---|
| 入场 | 当日第一根 5min K 的**真实收盘价**（09:35），不假设开盘价 |
| 30min / 2h / 收盘 | 第 6 根（10:05）/ 第 24 根（11:35）/ 当日最后一根 |
| 超额 | 标的区间收益 − 基准同期收益；基准默认创业板指 `sz399006`，可选 `sh000001` / `sh000852`（中证1000） |
| 对齐 | 时间戳对齐优先；首根错开时退「按根号对齐」并在行内标 `x_align=index`，**不插入基准不存在的时点** |
| 样本不足 | `N < 30` 时只出逐笔明细并打印「样本 N<30，不做统计判断」，**不输出胜率/均值/分位** |
| 输出 | `output\{date}\alpha-decay.md`（含 `## 口径说明` + long 版免责 + 版权行 + 批次号，合规闸门 R-D01/R-D02 通过） |

---

## 7. 已知缺口

| 缺口 | 影响 | 处理 |
|---|---|---|
| 港股 5min 需自行聚合 | 港股走势条分辨率为 5min（由 1min 聚合），与 A 股的新浪原生 5min 不完全同源 | 已在记录里保留 `x_native_scale=1min` |
| 腾讯 mkline 不可达 | 腾讯侧无 5min 原生、日 K 不可用 | 不配为源；日 K 走新浪 |
| 新浪港股接口报错 | 港股只能靠腾讯单一源（无第二备源） | 缺口写明；腾讯失败即该序列 null |
| 复权 | 分时与日 K 均不复权 | `adjust=none` 写进配置与 bt 表 `hist_adjust` 列 |
| 分钟级限频 | 40 条序列需 40 次请求（≈15—25s） | host 令牌桶 + 抖动；run_day 复用同一次抓取结果给归档，不重复请求 |

---

## 11. t29 补源结论（2026-12-10 实测）

| 缺口 | 爬虫路径 | 结果 | 字段 / 备注 |
|---|---|---|---|
| G-03 美债 10Y | CNBC `quotes/US10Y`（playwright，`.QuoteStrip-lastPrice`） | **可用** 5.0s → 1 条 | `price_index=4.927`、`code=US10Y`、`instrument_type=rate`、`value_unit=pct`；页面 `<time>` 是相对时间，**不当 data_as_of**，用抓取时刻 + `x_time_source` |
| G-01 日内分时 | 腾讯 `appstock/app/minute/query`（http，`mode_parse: json`） | **可用** 222ms → 11 只 / 220 点 | 行是空格分隔字符串 `"0930 价 量 额"`；**盘中点数=已交易分钟数**（09:50 时 20 点/只），收盘后 240；`scale=1min` |
| G-02 港股备源 | 新浪 `hq.sinajs.cn/list=rt_hk*` | **robots 禁止 /list 路径**，依纪律不取 | 港股快照实际由腾讯 `minute/query` 覆盖（含 hkHSI/hkHSTECH/hk00700/hk09988/hk03690/hk01810） |
| G-02 港股备源（第 2 路） | aastocks 报价页（playwright） | 页面 200、仅取到 11 条指数条 | 个股主报价由 JS 组件注入，未攻克；`table.tp-index` 只覆盖 HSI/SZSE/HKD |
| G-04 A-H 历史 | H 侧腾讯 `hkfqkline/get?param=hk00700,day,,,250,qfq`；A 侧新浪 `scale=240&datalen=250` | **两侧各 250 根**（HK 5 只 750 行、A 5 只 1250 行） | 实测 2025-12-05 → 2026-12-10；HK 为前复权 qfq，A 侧不复权（明写） |
| G-06 两融 | 东财 datacenter 三个报表名 | **均返回「报表配置不存在 9501」** | 与 t1/t3 结论一致，该路彻底关闭 |
| G-06 两融（替代） | 新浪两融明细页（http + `#dataTable`） | **可用** 2.8s → 480 行 | 表头「序号/股票代码/股票名称/融资/融券」；金额单位页面未明写 → `x_semantics=pending_header_confirmation`，不冒充余额 |
| §11 #3 龙虎榜席位 | 东财 `RPT_BILLBOARD_DAILYDETAILSBUY/SELL`（http json） | **可用** → buy 100 / sell 100 行 | `OPERATEDEPT_NAME/BUY/SELL/CHANGE_RATE` 齐全；**T-1 数据**，查询用 `date_offset_days: -1` |

### 落在 dashboard 的字段位置（`web\data\dashboard.json`）

| 数据 | 位置 |
|---|---|
| 美债 10Y | `quote.records[]` 中 `code=US10Y`（`instrument_type=rate`、`value_unit=pct`、`price_index`） |
| 两融 | `fund_flow.records[]` 中 `flow_type=margin`（`scope_id/scope_name/margin_finance/margin_short`） |
| 1min 分时 | `x_series[code].scale=1min`（腾讯原生 1min，`source=tencent_minute_1min`） |
| A-H 历史 | 归档在 `data\cache\crawl`（供回测），dashboard 暂不铺 250 根 |

### 仍然拿不到的

* **港股第二条独立快照源**：新浪 hq 被 robots 禁止、aastocks 个股表未攻克 → 港股仍实质单源（腾讯）。
* **美债 10Y 的精确时间戳**：CNBC 只给相对时间，`data_as_of` 用抓取时刻并记 gap。
* **两融金额单位**：页面未明写，字段名保持中性（`margin_finance`/`margin_short`），待与交易所报表对账后再改名。
