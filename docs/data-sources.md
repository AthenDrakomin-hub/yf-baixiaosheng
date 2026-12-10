# YF 智能财经百晓生 · 数据源清单与实测结论

| 项 | 值 |
|---|---|
| 文档版本 | v1.0 |
| 实测时间 | 2026-12-10 03:08—03:20（Asia/Shanghai，**非交易时段**，故行情类返回的是 2026-12-09 收盘快照） |
| 实测环境 | Windows / PowerShell `Invoke-WebRequest`，UA 伪装 Chrome 124，Referer 按源设置，未使用任何 key |
| 读者 | ops（对接与运维）、dev（适配器实现）、投研（口径确认） |
| 配套 | 字段契约见 `data-contract.md`；业务用途见 `PRD.md` §4 |

---

## 0. 结论摘要（先看这张表）

| # | 用途 | 主源 | 实测结果 | 结论 |
|---|---|---|---|---|
| 1 | A 股行情快照 | 东财 `push2 /api/qt/clist/get` | **HTTP 200，JSON，`data.total=5567`** | 可用，主源 |
| 2 | A 股行情（备） | 新浪 `hq.sinajs.cn/list=` | **HTTP 200，GBK 文本** | 可用，备源 |
| 3 | 涨停池 | 东财 `push2ex /getTopicZTPool` | **HTTP 200，`tc=53`，`pool[]` 53 条** | 可用，主源；**必须带 `ut` + `date` 两个参数** |
| 4 | 龙虎榜 | 东财 `datacenter-web RPT_DAILYBILLBOARD_DETAILSNEW` | **HTTP 200，`pages=69`，含 `BILLBOARD_NET_AMT` 等 40 个字段** | 可用，主源；**必须带 `filter=(TRADE_DATE='YYYY-MM-DD')`** |
| 5 | 板块主力净额 | 东财 `push2 clist fs=m:90+t:2` | **HTTP 200，`total=496` 个板块** | 可用，主源 |
| 6 | 北向资金 | 东财 `datacenter RPT_MUTUAL_TOP10DEAL` | **HTTP 200，但 `NET_BUY_AMT`/`BUY_AMT`/`SELL_AMT` 全部为 `null`** | **净买入已不可得**，只能用成交额与排名，见 §5.2 |
| 7 | 南向资金 | 东财 `push2 /api/qt/kamt/get` | **HTTP 200，`sh2hk.dayNetAmtIn=4200000`（万元）** | 可用，主源 |
| 8 | 港股行情 | 东财 `push2 /api/qt/stock/get?secid=116.xxxxx` | **HTTP 200，`f43=347600` → 347.60** | 可用，主源 |
| 9 | 港股行情（备） | 腾讯 `qt.gtimg.cn/q=hk00700` | **HTTP 200，`~` 分隔文本** | 可用，备源 |
| 10 | 快讯 | 新浪 `zhibo.sina.com.cn/api/zhibo/feed` | **HTTP 200，`feed.list[]` 有数据** | 可用，主源 |
| 11 | 事件（特朗普） | GDELT `api.gdeltproject.org/api/v2/doc/doc` | **HTTP 429 限频** | 需退避与配额管理；配白宫 RSS 为常备源 |
| 12 | 两融 | 沪深交易所 / 东财 datacenter | **东财 `RPT_MARGIN_MARKETSUM`、`RPT_MARGIN_DAILYSUM` 均返回「报表配置不存在」** | 报表明待查，降级为交易所官网，见 §9 |

**一句话总结**：行情、涨停池、龙虎榜、板块资金、南向、港股、快讯七类都有实测可用的主源；北向净买入在数据供给侧已经不存在（不是抓不到，是官方不披露了）；两融需要换源；GDELT 有严格限频，必须做配额与退避。

---

## 1. 实测方法（可复现）

```powershell
$ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 15 -Headers @{'User-Agent'=$ua;'Referer'=$referer}
```

判定标准：
- **可用**：HTTP 200 且业务体 `rc == 0`（东财）或 `result.data` 非空（datacenter），且关键字段有值。
- **部分可用**：HTTP 200 但关键字段为 `null` 或为 0——这类必须写进 `data_gaps`，不能当作 0 使用。
- **不可用**：非 200、`rc != 0`、`success: false`。

---

## 2. A 股行情快照

### 2.1 主源：东方财富 push2 clist

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_push2_clist` |
| 接口地址 | `https://push2.eastmoney.com/api/qt/clist/get` |
| 完整示例 | `https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=f2,f3,f4,f5,f6,f7,f8,f9,f10,f12,f13,f14,f15,f16,f17,f18,f20,f21,f22,f23,f62,f115` |
| 实测 | HTTP 200，`{"rc":0,...,"data":{"total":5567,"diff":[...]}}` |
| 是否需要 key | **否** |
| 延迟 | 非交易时段返回上一交易日收盘快照；盘中预期 1—3s（**盘中延迟待验证**） |
| 限频 | 无官方文档。经验值：单 IP 并发 ≤4、≤5 req/s，请求间加 200—500ms 抖动（**经验值，非官方**） |
| 分页 | `pn` 页码、`pz` 每页条数（实测 100 稳定，建议 ≤200） |
| 排序 | `fid` 排序字段、`po=1` 降序 |

**字段映射（实测确认）**

| 源字段 | 契约字段 | 说明 | 实测样例 |
|---|---|---|---|
| `f2` | `price` | 最新价。`fltt=2` 时直接为小数 | `43.92` |
| `f3` | `change_pct` | 涨跌幅（%） | `20.0` |
| `f4` | `change_amt` | 涨跌额 | — |
| `f5` | `volume` | 成交量（手） | — |
| `f6` | `amount` | 成交额（元） | — |
| `f7` | `amplitude_pct` | 振幅（%） | — |
| `f8` | `turnover_rate` | **换手率（%）** | `11.74` |
| `f9` | `pe_ttm` | 市盈率（动）；`fltt=2` 下为小数 | — |
| `f10` | `vol_ratio` | **量比** | `3.42` |
| `f12` | `code` | 代码 | `"688698"` |
| `f13` | `market` | `1`=沪，`0`=深/北 | `1` |
| `f14` | `name` | 名称 | `"伟创电气"` |
| `f15/f16/f17/f18` | `high`/`low`/`open`/`prev_close` | 高/低/开/昨收 | — |
| `f20/f21` | `total_mv`/`float_mv` | 总市值/流通市值（元） | — |
| `f22` | `speed_pct` | 涨速（5 分钟，%） | — |
| `f23` | `pb` | 市净率 | — |
| `f62` | （主力净额，转 `fund_flow`） | 主力净流入（元） | `107290556.0` |
| `f115` | `pe_ttm` 备选 | 市盈率 TTM | — |
| `f104/f105` | （板块用） | 上涨/下跌家数 | 见 §5.1 |
| `f128/f140/f136` | （板块用） | 领涨股名称/代码/涨幅 | 见 §5.1 |

**市场筛选串（`fs`）**

| 用途 | `fs` |
|---|---|
| 沪深 A 股全量 | `m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23` |
| 仅沪市主板 | `m:1+t:2,m:1+t:23` |
| 仅创业板 | `m:0+t:80` |
| 北交所 | `m:0+t:81+s:2048`（**待验证**） |
| 行业板块 | `m:90+t:2` |
| 概念板块 | `m:90+t:3`（**待验证**） |

### 2.2 备源：新浪行情

| 项 | 内容 |
|---|---|
| `source_id` | `sina_hq` |
| 接口地址 | `https://hq.sinajs.cn/list=sh600036,sz000001` |
| 实测 | HTTP 200，返回 GBK 编码文本（**必须用 GB18030 解码，否则中文乱码**） |
| 需 key | 否 |
| 请求头 | **必须带 `Referer: https://finance.sina.com.cn/`**，否则常见 403 |
| 限频 | 经验：单次 ≤100 个代码，≤2 req/s |
| 延迟 | 与主源接近（2—5s，**待盘中验证**） |

实测返回（原文）：
```
var hq_str_sh600036="招商银行,42.480,42.270,42.560,42.860,41.860,42.550,42.560,103828550,4411907115.000,...,2026-12-09,15:34:58,00,...";
```
字段顺序：`名称,今开,昨收,现价,最高,最低,竞买价,竞卖价,成交量(股),成交额(元),买一量,买一价,...,日期,时间`。
注意：**新浪的成交量单位是「股」，东财是「手」**，适配器必须统一换算到契约的「手」。

### 2.3 降级链

`eastmoney_push2_clist` → `sina_hq` → **本地 last-good 缓存**（TTL 60s，标记 `stale=true`）→ 报告中该节留空并写 `data_gaps`。

---

## 3. 涨停池

### 3.1 主源：东方财富 push2ex

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_ztpool` |
| 接口地址 | `https://push2ex.eastmoney.com/getTopicZTPool` |
| **必须参数** | `ut=7eea3edcaed734bea9cbfc24409ed989`、`dpt=wz.ztzt`、`date=YYYYMMDD`、`Pageindex`、`pagesize`、`sort` |
| 完整示例 | `https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=170&sort=fbt%3Aasc&date=20261209` |
| 实测 | HTTP 200，`{"rc":0,..."data":{"tc":53,"qdate":20261209,"pool":[...53 条...]}}` |
| **缺参后果** | 不带 `ut` 或 `date` → `{"rc":102,"data":null}`（**静默失败，不报错**，必须校验 `rc==0` 且 `data.pool` 非空） |
| 需 key | 否（`ut` 为公开常量，非账号 key） |
| 延迟 | 盘中实时更新；收盘后为当日最终值 |
| 限频 | 经验：≤2 req/s，盘中轮询建议 60s 一次 |
| 分页 | `pagesize` 实测 170 可用；`tc` 为总条数，据此判断是否翻页 |

**字段映射（实测确认，样例来自 000521 长虹美菱）**

| 源字段 | 契约字段 | 换算 | 实测样例 |
|---|---|---|---|
| `c` | `code` | 直接 | `"000521"` |
| `m` | `market` | `0`=深/北，`1`=沪 | `0` |
| `n` | `name` | 直接 | `"长虹美菱"` |
| `p` | `price` | **÷1000**（实测 6680 → 6.68 元；另一条 6000 → 6.00 元，两条一致） | `6680` |
| `zdp` | `change_pct` | 直接用（已是百分数） | `10.049423` |
| `amount` | `amount` | 直接，单位元 | `2030921152` |
| `ltsz` | `float_mv` | 直接，单位元 | `5846929611.52` |
| `tshare` | （总市值，可选） | 直接，单位元 | `6879890396.16` |
| `hs` | `turnover_rate` | 直接用（%） | `35.14912` |
| `lbc` | `consecutive_days` | 直接（连板高度） | `4` |
| `fbt` | `first_seal_time` | **`HHMMSS` 整数 → `HH:MM:SS`** | `92500` → `09:25:00` |
| `lbt` | `last_seal_time` | 同上 | `142906` → `14:29:06` |
| `fund` | `seal_amount` | 直接，单位元（封单额） | `41359453` |
| `zbc` | `broken_count` | 直接（炸板次数） | `5` |
| `hybk` | `industry` | 直接（行业板块名） | `"白色家电"` |
| `zttj.days` | `stat_days` | 直接 | `4` |
| `zttj.ct` | `stat_boards` | 直接 | `4` |
| `tc` | `summary.limit_up_count` | 直接用总数（实测 53） | `53` |

**`time` 字段陷阱**：`fbt=92500` 若直接当整数转字符串会变成 `"92500"`，必须补零到 6 位再切片，否则 `09:25` 会显示成 `9:25` 或 `925:00`。

**炸板数据来源**：涨停池接口只给「最终涨停」的标的，`broken_count>0` 表示盘中炸过又回封。**当日炸板后未回封的股票不在本接口内**，需用 `fs` 全市场扫 `is_limit_up=false` 且 `high>=limit_up_price` 的标的补算，或使用东财「炸板池」接口 `getTopicZBPool`（**待验证，路径猜测为 `https://push2ex.eastmoney.com/getTopicZBPool`，未实测**）。

### 3.2 备用方案

涨停池无同等级备用源。备选：
1. 自算：用 `push2 clist` 全量（≈5567 条，2 页）+ 本地涨跌停规则计算 —— **可行但成本高**，只在主源连续 3 次失败时启用。
2. 同花顺涨停板块页（HTML 解析，结构易变，**不作主备，仅应急**）。

---

## 4. 龙虎榜

### 4.1 主源：东方财富 datacenter

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_datacenter_lhb` |
| 接口地址 | `https://datacenter-web.eastmoney.com/api/data/v1/get` |
| 关键参数 | `reportName=RPT_DAILYBILLBOARD_DETAILSNEW`、`columns=ALL`、**`filter=(TRADE_DATE='2026-12-09')`**、`pageNumber`、`pageSize`、`source=WEB`、`client=WEB` |
| 实测 | HTTP 200，`pages=69`（2026-12-09 当日 69 页，按 pageSize 折算记录数） |
| 需 key | 否 |
| 延迟 | T+0 约 17:00—17:40 起可用（**具体时刻待盘中实测**）；T+1 全量稳定 |
| 限频 | 经验：≤2 req/s，翻页间隔 ≥300ms |

**实测返回的全部字段（40 个，可直接用于契约映射）**

```
TRADE_DATE, DEAL_AMOUNT_RATIO, BILLBOARD_DEAL_AMT, FREE_MARKET_CAP, EXPLAIN,
SECUCODE, SECURITY_CODE, CLOSE_PRICE, CHANGE_RATE, TURNOVERRATE,
D1_CLOSE_ADJCHRATE, D2_CLOSE_ADJCHRATE, D5_CLOSE_ADJCHRATE, D10_CLOSE_ADJCHRATE, D20_CLOSE_ADJCHRATE, D30_CLOSE_ADJCHRATE,
SECURITY_NAME_ABBR, EXPLANATION, BILLBOARD_SELL_AMT, BILLBOARD_BUY_AMT,
SECURITY_INNER_CODE, BILLBOARD_NET_AMT, DEAL_NET_RATIO, ACCUM_AMOUNT,
MARKET, CHANGE_TYPE, TRADE_ID, BUY_SEAT, SELL_SEAT, BUY_RATIO, SELL_RATIO,
TRADE_MARKET, TRADE_MARKET_CODE, BUY_SEAT_NEW, SELL_SEAT_NEW,
SECURITY_TYPE_CODE, SUM_BUY_AMT, SUM_SELL_AMT, NET_BS_AMT
```

**字段映射（实测确认）**

| 源字段 | 契约字段 | 说明 | 实测样例 |
|---|---|---|---|
| `SECURITY_CODE` | `code` | 代码 | `"000721"` |
| `SECURITY_NAME_ABBR` | `name` | 名称 | `"西安饮食"` |
| `TRADE_DATE` | `trade_date` | 带 `00:00:00`，需截前 10 位 | `"2026-12-09 00:00:00"` |
| `CLOSE_PRICE` | `close_price` | 收盘价 | `7.55` |
| `CHANGE_RATE` | `change_pct` | 涨跌幅（%） | `10.0583` |
| `EXPLAIN` | — | 席位画像摘要（如「普通席位买入，成功率44.03%」），可作为 `seat_agreement` 的辅助 | `"普通席位买入，成功率44.03%"` |
| `EXPLANATION` | `reason` | **上榜原因**（长文本） | `"连续三个交易日内，涨幅偏离值累计达到20%的..."` |
| `BILLBOARD_NET_AMT` | `net_buy` | **龙虎榜净买额（元）** | `41118316.4` |
| `BILLBOARD_BUY_AMT` | `buy_amount` | 买入额（元） | `62298806.4` |
| `BILLBOARD_SELL_AMT` | `sell_amount` | 卖出额（元） | `21180490` |
| `BILLBOARD_DEAL_AMT` | — | 龙虎榜成交额 | `83479296.4` |
| `DEAL_NET_RATIO` | `net_ratio` | 净买额占比（%） | — |
| `ACCUM_AMOUNT` | `market_amount` | 当日市场总成交额（元） | — |
| `TURNOVERRATE` | `turnover_rate` | 换手率（%） | `2.4014` |
| `FREE_MARKET_CAP` | — | 流通市值（元） | `3868320325.4` |
| `BUY_SEAT` / `SELL_SEAT` | `seats[]`（粗粒度） | **营业部名称的文本汇总**（分号分隔），可解析出名称，但不含单席位金额 | — |
| `BUY_SEAT_NEW` / `SELL_SEAT_NEW` | `seats[]`（粗粒度） | 同上，格式略有差异 | — |
| `SUM_BUY_AMT` / `SUM_SELL_AMT` | — | 买入/卖出合计 | — |
| `NET_BS_AMT` | `net_buy`（校验用） | 应与 `BILLBOARD_NET_AMT` 一致，不一致说明口径差异 | — |
| `D1/D2/D5/D10_CLOSE_ADJCHRATE` | **验证指标** | **上榜后 1/2/5/10 日涨跌幅（%）**，可直接用于「龙虎榜信号有效性」回测 | `null`（当日数据尚未回填） |

**重要限制**：主表**只给席位名称字符串，不给每个席位的买卖金额**。要做契约里 `seats[].buy/sell/net` 的完整明细，需要席位明细接口：

- 候选：`reportName=RPT_BILLBOARD_DAILYDETAILSBUY` / `RPT_BILLBOARD_DAILYDETAILSSELL`（**待验证**，本次未实测）。
- 备选：同花顺龙虎榜 `https://data.10jqka.com.cn/market/longhu/`（HTML，需解析，**待验证**）。
- 过渡方案：先用 `BUY_SEAT`/`SELL_SEAT` 解析出席位名称，金额置 `null`，`seats[].buy/sell/net` 允许 `null`，`institution_net` 等汇总字段置 `null` 并在 `data_gaps` 标注——**宁可缺，不可错**。

### 4.2 备用：同花顺龙虎榜

| 项 | 内容 |
|---|---|
| `source_id` | `ths_longhu` |
| 地址 | `https://data.10jqka.com.cn/market/longhu/`（HTML） |
| 状态 | **待验证**（反爬较强，需要 cookie/hexin-v 参数） |
| 降级 | 若不可用，改用「主源 + 席位名称粗粒度」方案 |

---

## 5. 资金流

### 5.1 主力净额（板块 / 个股）

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_push2_clist` |
| 板块接口 | `https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2&invt=2&fid=f62&fs=m:90+t:2&fields=f12,f14,f3,f62,f104,f105,f128,f140,f136` |
| 实测 | HTTP 200，`data.total=496`（行业板块数） |
| 个股接口 | 同域，`fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23`，字段加 `f62` |

**字段映射（实测）**

| 源字段 | 契约字段 | 实测样例 |
|---|---|---|
| `f12` | `scope_id` | `"BK1446"` |
| `f14` | `scope_name` | `"其他计算机设备"` |
| `f62` | `net_amount` | `1908013632.0`（元） |
| `f3` | （板块涨跌幅，用于 `sectors.score`） | `0.82` |
| `f104` | （上涨家数） | `23` |
| `f105` | （下跌家数） | `38` |
| `f128` | （领涨股名称） | `"中国长城"` |
| `f140` | （领涨股代码） | `"000066"` |
| `f136` | （领涨股涨幅 %） | `10.02` |

**注意**：`f62` 是**主力净流入**（大单+超大单），不等于「所有资金净流入」；`buy_amount`/`sell_amount` 需另用资金流专用接口（`push2 /api/qt/stock/fflow/kline/get`，**待验证**）或置 `null`。

### 5.2 北向资金（关键：口径已变）

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_datacenter_mutual` |
| 接口地址 | `https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_MUTUAL_TOP10DEAL&columns=ALL&filter=(TRADE_DATE='2026-12-09')&pageNumber=1&pageSize=50&source=WEB&client=WEB` |
| 实测 | HTTP 200，`pages=20`，返回 20 页十大活跃股 |
| **实测关键发现** | 每条的 `NET_BUY_AMT`、`BUY_AMT`、`SELL_AMT` **均为 `null`**；仅 `DEAL_AMT`（成交额）、`MUTUAL_RATIO`（占成交比）、`RANK`、`CLOSE_PRICE`、`CHANGE_RATE` 有值 |
| 结论 | **北向资金「净买入」在数据源层面已不可得**（交易所自 2024-08-19 起停止盘中实时披露，日频也只披露成交额与十大活跃股）。这不是权限问题，是供给消失 |

实测样例：
```json
{"MUTUAL_TYPE":"001","SECURITY_CODE":"688825","SECURITY_NAME":"长鑫科技",
 "TRADE_DATE":"2026-12-09 00:00:00","CLOSE_PRICE":40.9,"CHANGE_RATE":2.506,
 "NET_BUY_AMT":null,"BUY_AMT":null,"SELL_AMT":null,
 "DEAL_AMT":2108965188,"DEAL_AMOUNT":12269088123.64,"MUTUAL_RATIO":17.19,"RANK":2}
```

**降级方案（必须按此实现）**

1. `fund_flow(northbound).net_amount` 恒为 `null`，`net_buy_available=false`，`data_granularity="daily"`。
2. 代理指标（按可靠性排序）：
   - **十大活跃股成交额集中度**：`DEAL_AMT` 占该股当日成交额比（`MUTUAL_RATIO`），比例骤升说明外资活跃度提高；
   - **十大活跃股净买入的替代**：用 `RANK` 变化 + `MUTUAL_RATIO` 变化做方向推断（弱信号，权重必须压低）；
   - 外资持股比例（季度披露，滞后，只作长期参考）。
3. QFII/陆股通持股明细：`reportName=RPT_MUTUAL_STOCK_NORTHSTASTA`（**待验证**）。
4. 报告中所有北向结论必须带「数据为日频成交额口径」的注脚。

### 5.3 南向资金

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_push2_kamt` |
| 接口地址 | `https://push2.eastmoney.com/api/qt/kamt/get?fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54,f55,f56` |
| 实测 | HTTP 200，`{"rc":0,"data":{"hk2sh":{...},"sh2hk":{"dayNetAmtIn":4200000.0,...},"date2":"2026-12-09"}}` |
| 分时接口 | `https://push2.eastmoney.com/api/qt/kamt.rtmin/get?fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54,f55,f56`（实测 HTTP 200，返回 `s2n` 分钟序列，格式 `"9:30,值,额度,值,额度,值"`） |
| 单位 | **万元**（`dayAmtThreshold=5200000` 对应 520 亿额度） |
| 需 key | 否 |

**通道字段语义（按东财命名，实测自洽）**

| 字段 | 含义 | 构成 |
|---|---|---|
| `hk2sh` | 北向-沪（香港买上海） | 沪股通净买入 |
| `hk2sz` | 北向-深 | 深股通净买入 |
| `sh2hk` | 南向-沪（上海买香港） | 港股通（沪）净买入 |
| `sz2hk` | 南向-深 | 港股通（深）净买入 |
| `status` | 交易状态，`3` = 非交易/已收盘 | — |

**实测佐证**：`hk2sh.dayNetAmtIn = 0.0`（北向不可得，恒为 0），而 `sh2hk.dayNetAmtIn = 4200000.0`（南向 420 亿港元）——**与 §5.2 的结论完全吻合**，可作为双源交叉验证。

**降级**：南向主源失败 → 用 `kamt.rtmin` 分时序列最后一点还原当日值（精度略降）→ 再失败则置 `null` 并写 `data_gaps`。

---

## 6. 港股行情

### 6.0 权威性分级（先明确，再选源）

港股行情的「权威」分三档，**免费源都到不了第一档**：

| 档 | 来源 | 权威性 | 成本 | 本项目定位 |
|---|---|---|---|---|
| 一档 | 港交所（HKEX）授权行情商 / 券商柜台行情（含延迟 15 分钟的官方实时） | 高：可直接用于对外披露 | 付费（按席位/按流量） | **升级路径**，月费询价后评估；`待验证` |
| 二档 | 东方财富 push2 港股（免费代理，数据源自上游授权商） | 中：字段完整、可交叉校验，适合内部研究 | 免费 | **主源** |
| 三档 | 腾讯 `qt.gtimg.cn`、新浪 `hq.sinajs.cn` | 中低：延迟与字段口径不透明，但可用作对账 | 免费 | **备源** |

**结论**：本项目以「二档为主、三档为备、一档预留」，并在产品页标注「港股行情为延迟数据」。若未来要做对外披露级内容（如白标给持牌机构），必须切换到一档源——这一点已写进 `PRD.md` §10 待补清单。

### 6.1 主源：东财 push2 单只行情

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_push2_hk` |
| 接口地址 | `https://push2.eastmoney.com/api/qt/stock/get?secid=116.00700&fields=f43,f57,f58,f60,f168,f169,f170,f171` |
| 实测 | HTTP 200，`{"rc":0,"data":{"f43":347600,"f57":"00700","f58":"腾讯控股","f60":349400,"f168":20,"f169":-1800,"f170":-52,"f171":166}}` |
| `secid` 规则 | 港股 `116.{5位代码}`；A 股沪 `1.{code}`、深 `0.{code}` |
| 需 key | 否 |
| 延迟 | 港股盘中 15 分钟延迟（免费源的普遍情况，**待盘中确认**） |

**字段映射与换算（实测反推，必须牢记放大倍率）**

| 源字段 | 含义 | 换算 | 实测 |
|---|---|---|---|
| `f43` | 最新价 | **÷1000** | `347600` → `347.600` |
| `f60` | 昨收 | ÷1000 | `349400` → `349.400` |
| `f168` | 换手率 | ÷100 | `20` → `0.20%` |
| `f169` | 涨跌额 | ÷1000 | `-1800` → `-1.800` |
| `f170` | 涨跌幅 | ÷100 | `-52` → `-0.52%` |
| `f171` | 振幅 | ÷100 | `166` → `1.66%` |
| `f57` / `f58` | 代码 / 名称 | 直接 | `"00700"` / `"腾讯控股"` |
| `f44/f45/f46/f47` | 最高/最低/今开/成交量 | ÷1000（价格）/ 直接（量） | — |
| `f48` | 成交额 | 直接 | — |
| `f116/f117` | 总市值/流通市值 | 直接 | — |
| `f162/f167` | 市盈率/市净率 | ÷100（**待验证**） | — |

**与 A 股接口的差异**：`stock/get` 默认 `fltt` 不生效时价格是放大整数；`clist` 带 `fltt=2` 时是小数。**两套接口的换算规则不同**，适配器必须按接口区分，不能共用一套 scale 表。

**批量拉港股**：`clist` 的 `fs` 用 `m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2`（港股主板/创业板/ETF，**待验证**），字段带 `fltt=2` 即得小数。

### 6.2 备源：腾讯行情

| 项 | 内容 |
|---|---|
| `source_id` | `tencent_qt` |
| 接口地址 | `https://qt.gtimg.cn/q=hk00700` |
| 实测 | HTTP 200，`v_hk00700="100~腾讯控股~00700~347.600~349.400~346.600~18319543.0~...~2026/12/09 16:08:43~-1.800~-0.52~350.400~344.600~..."` |
| 格式 | `~` 分隔纯文本，**已经是小数，无需换算**（与东财互补，可做交叉校验） |
| 编码 | GBK（需 GB18030 解码） |
| 需 key | 否 |
| 关键位序（0 起） | `1`=名称 `2`=代码 `3`=现价 `4`=昨收 `5`=今开 `6`=成交量(股) `30`=时间 `31`=涨跌额 `32`=涨跌幅% `33`=最高 `34`=最低 `36`=成交量 `37`=成交额 |
| 降级用途 | 主源失败时切此源；两源同时可用时用它做**价格对账**（差异 >0.5% 告警） |

### 6.3 A-H 溢价所需汇率

| 项 | 主源 | 备源 | 说明 |
|---|---|---|---|
| 端点 | 东财 `push2 /api/qt/stock/get?secid=133.HKDCNY`（**待验证**） | 中国外汇交易中心 / 新浪 `hq.sinajs.cn/list=fx_shkdcny`（**待验证**） | 需要 1 个可靠汇率源即可 |
| 降级 | 用上一交易日收盘中间价并标注 `stale` | — | 溢价率宁可不给，也不用错汇率 |

---

## 7. 快讯 / 新闻

### 7.1 主源：新浪财经 7×24

| 项 | 内容 |
|---|---|
| `source_id` | `sina_zhibo724` |
| 接口地址 | `https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=20&zhibo_id=152&tag_id=0` |
| 实测 | HTTP 200，`{"result":{"status":{"code":0},"data":{"feed":{"list":[{"id":5268652,"rich_text":"现货黄..."}]}}}}` |
| 需 key | 否 |
| 延迟 | 分钟级（快讯类普遍 10s—2min，**待实测**） |
| 限频 | 经验：≤1 req/10s，轮询 30—60s |
| 关键字段 | `id`、`rich_text`（正文，含 HTML 片段）、`create_time`、`tag`（分类） |

### 7.2 备源：东方财富快讯

| 项 | 内容 |
|---|---|
| `source_id` | `eastmoney_news` |
| 候选地址 A | `https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_50_1_.html`（**待验证**） |
| 候选地址 B | `https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_news_col&column=344&order=1&pageindex=0&pagesize=50`（**待验证**） |
| 说明 | 东财快讯接口路径随前端改版变动，**上线前必须现场抓包确认**，不要照抄本文档 |

### 7.3 财联社电报（候选三源）

| 项 | 内容 |
|---|---|
| `source_id` | `cls_telegraph` |
| 地址 | `https://www.cls.cn/nodeapi/telegraphList`（需 `sign` 参数，公开算法） |
| 状态 | **待验证**（签名算法可能变动） |
| 价值 | 速度最快、A 股相关度最高，值得投入一次适配 |

---

## 8. 事件源：特朗普 / 政策 / AI

### 8.1 GDELT（全球事件库）

| 项 | 内容 |
|---|---|
| `source_id` | `gdelt_doc_api` |
| 接口地址 | `https://api.gdeltproject.org/api/v2/doc/doc?query=trump%20tariff&mode=ArtList&format=json&maxrecords=50&timespan=1d` |
| 实测 | **HTTP 429 Too Many Requests** |
| 需 key | 否（免费） |
| 限频 | **严格**。实测立即触发 429，说明有 IP 级配额。必须：单次 `timespan≥15min`、轮询 ≥10min、429 后指数退避（60s→300s→900s） |
| 延迟 | 官方称 15 分钟级更新 |
| 价值 | 免费、多语种、带实体与主题标签，是特朗普事件最经济的广谱源 |

**适配要点**：把 429 视为**正常限流而非故障**，走退避队列，不计入熔断计数。

### 8.2 白宫官方（主源，权威度最高）

| 项 | 内容 |
|---|---|
| `source_id` | `whitehouse_rss` |
| 地址 | `https://www.whitehouse.gov/briefing-room/feed/`（RSS，**待验证**）；备用 `https://www.whitehouse.gov/presidential-actions/` |
| 状态 | **待验证**（政府站点改版频繁，RSS 可能被移除） |
| 价值 | 关税、行政令、制裁的一手原文，`source_type=official`，`credibility_score=20` |
| 降级 | 用 `https://www.federalregister.gov/api/v1/documents.json`（联邦公报，**待验证**）覆盖行政令与规则类 |

### 8.3 社交源（Truth Social）

| 项 | 内容 |
|---|---|
| `source_id` | `truthsocial` |
| 状态 | **待验证**。非官方 API `https://truthsocial.com/api/v1/accounts/{id}/statuses`，需先解析账号 id，且有 Cloudflare 挑战 |
| 风险 | 反爬强、稳定性差、内容噪声高 |
| 决策 | **不作为主源**。作为 P0 事件的辅助确认；主链路用 GDELT + 白宫 + 快讯三源交叉 |

### 8.4 路透 / AP（媒体主力）

| 项 | 内容 |
|---|---|
| `source_id` | `reuters_ap` |
| 地址 | 官方 RSS（`https://feeds.reuters.com/reuters/businessNews` 等），**待验证**（Reuters 近年关闭公开 RSS） |
| 降级 | 用 Google News RSS 按关键词聚合：`https://news.google.com/rss/search?q=trump+tariff&hl=en-US&gl=US&ceid=US:en`（**待验证，但通常可用**） |

### 8.5 AI 主题源

| 用途 | 主源 | 备源 | 状态 |
|---|---|---|---|
| 论文/技术节点 | arXiv API `http://export.arxiv.org/api/query?search_query=cat:cs.AI&sortBy=submittedDate&max_results=50` | HuggingFace trending API | **待验证** |
| 产品发布 | 厂商官方博客 RSS（OpenAI / Anthropic / Google DeepMind） | 机器之心、量子位 RSS | **待验证** |
| 上市公司 AI 相关公告 | 东财公告 `https://np-anotice-stock.eastmoney.com/api/security/ann?sr=-1&page_size=50&page_index=1&ann_type=A&client_source=web` | 交易所公告页 | **待验证** |
| 资本开支 | 财报日历 + 电话会纪要（人工录入） | — | 需人工 |

---

## 9. 两融

| 项 | 内容 |
|---|---|
| 主源 | 上交所 / 深交所官网融资融券交易汇总（T+1 披露） |
| 上交所地址 | `http://www.sse.com.cn/market/othersdata/margin/sum/`（**需 cookie，待验证**） |
| 深交所地址 | `http://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1837_xxpl`（**待验证**） |
| 东财备选 | `reportName=RPT_MARGIN_MARKETSUM` / `RPT_MARGIN_DAILYSUM` → **实测均返回 `{"success":false,"message":"报表配置不存在"}`**，需另找报表名（**待验证**） |
| 需 key | 否 |
| 延迟 | T+1（每交易日盘后约 18:00—20:00 更新前一日数据） |
| 降级 | 两融缺失时，`report.money_signal.components.margin_ratio` 置 `null`，权重按剩余三项归一化，并在 `data_gaps` 标注 |

**替代方案**：若交易所接口都不通，用「券商板块融资余额代理」——不可行（无公开聚合）。最终兜底是**人工录入**：每日 18:30 由运营从交易所页面抄录 3 个数字（融资余额、融资买入额、融券余额），落一个 CSV，系统读取。这是低技术但最可靠的方案，应在 MVP 就实现。

---

## 10. 通用工程规则（所有适配器共用）

### 10.1 限频与并发

| 规则 | 值 | 理由 |
|---|---|---|
| 单域名并发 | ≤4 | 东财系列域名共用配额 |
| 单域名 QPS | ≤5 | 经验值，超限表现为返回空 `diff` 或 403 |
| 请求间隔抖动 | 200—500ms 随机 | 固定间隔易被识别 |
| 429/403 退避 | 60s → 300s → 900s，三次后熔断 30min | 尤其 GDELT |
| 超时 | 连接 5s / 读取 15s | 慢源不拖垮整批 |

### 10.2 请求头

```
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36
Referer:    https://quote.eastmoney.com/   （东财） / https://finance.sina.com.cn/ （新浪）
Accept:     application/json, text/plain, */*
```

缺 `Referer` 对部分源直接 403（新浪必现）。

### 10.3 编码

| 源 | 编码 | 处理 |
|---|---|---|
| 东财全部 | UTF-8 | 直接解码 |
| 新浪 `hq.sinajs.cn` | GBK/GB18030 | 必须显式按 GB18030 解码 |
| 腾讯 `qt.gtimg.cn` | GBK | 同上 |

### 10.4 对账与降级（必做）

1. **价格对账**：每日收盘后，用 `quote`（clist，小数）与 `limit_up_pool`（`p`÷1000）逐条比对同一代码，误差 >0.02 元即告警整批。
2. **双源交叉**：港股用东财 vs 腾讯；A 股用东财 vs 新浪；差异 >0.5% 记 `source_conflict` 并标记 `stale`。
3. **last-good 缓存**：每个源保留最近一次成功响应，TTL 内可直接用，标记 `stale`。
4. **熔断**：连续 3 次失败 → 熔断 30min → 期间全部走备源或缓存，Web 控制台红灯。
5. **幂等**：以 `batch_id` 去重，重跑不产生重复记录。

### 10.5 存储分层

```
data/raw/{trade_date}/{source_id}/{HHMMSS}.json    原始响应（原样，不加工，压缩存）
data/std/{trade_date}/{entity}.jsonl               归一化后（契约格式）
data/report/{trade_date}/{report_id}.json          报告
output/{trade_date}/                              渲染产物
```

原始响应必须留档：报告出错时唯一能复算的就是它。

---

## 11. 待验证清单（上线前必须逐条关闭）

| # | 项 | 验证方法 | 责任方 | 优先级 |
|---|---|---|---|---|
| 1 | 盘中行情延迟（各源） | 交易时段打点采样 5 次/源 | ops | 高 |
| 2 | 龙虎榜 T+0 可用时刻分布 | 17:00—18:00 每 5 分钟探测 | ops | 高 |
| 3 | 席位明细接口 `RPT_BILLBOARD_DAILYDETAILSBUY/SELL` | 直接请求并核对字段 | ops | 高 |
| 4 | 东财快讯最新路径 | 浏览器抓包 | ops | 高 |
| 5 | 两融报表名 / 交易所接口可用性 | 逐尝试 + 人工录入兜底 | ops + 运营 | 高 |
| 6 | 港股批量 `clist` 的 `fs` 串 | 直接请求核对 total | ops | 中 |
| 7 | 汇率源（HKD/CNY） | 请求并核对与中间价差异 | ops | 中 |
| 8 | 白宫 RSS / 联邦公报 API | 每日请求，404 则改页面解析 | ops | 中 |
| 9 | GDELT 配额边界 | 连续请求测 429 阈值 | ops | 中 |
| 10 | 财联社签名算法 | 抓包复现 | ops | 低 |
| 11 | 北向代理指标的有效性 | 用历史数据回测 `MUTUAL_RATIO` 变化与后续板块收益相关性 | 投研 | 中 |
| 12 | 炸板池接口 `getTopicZBPool` | 直接请求 | ops | 中 |

---

## t29 爬虫补源（2026-12-10）

§11 的 6 个缺口已用 `yf\crawl\`（Playwright + 三级取数）补掉 4 个，2 个标注为「爬虫也拿不到」：

| 缺口 | 结论 | 证据位置 |
|---|---|---|
| G-03 美债 10Y | **已补**（CNBC 页面，playwright 5.0s） | `docs\series-source.md` §11 |
| G-01 日内 1min | **已补**（腾讯 minute/query，http 222ms，11 只 220 点） | 同上；`x_series.*.scale=1min` |
| G-04 A-H 历史 | **已补**（H 腾讯 hkfqkline 250 根 / A 新浪 250 根） | 同上 |
| §11 #3 龙虎榜席位 | **已验证**（BUY/SELL 各 100 行，字段齐全） | 同上 |
| G-06 两融 | 东财报表名不存在（9501）→ 改用新浪两融明细页 **480 行**，但金额单位未明写 | 同上；`x_semantics=pending_header_confirmation` |
| G-02 港股备源 | **爬虫也拿不到第二条独立源**：新浪 `hq.sinajs.cn` robots 禁止 /list；aastocks 个股报价表由 JS 组件注入未攻克 | 同上「仍然拿不到的」 |

### 8.1b 事件主备顺序（t30 更新）

爬虫底座（`yf.crawl.events_crawl`）接入后，事件链路的主备顺序改为：

| 序 | 源 | 类型 | 状态 | 说明 |
|---|---|---|---|---|
| 1 | 白宫简报室 `whitehouse.gov/briefing-room/` | official | **可用**（实测 200，每次 3 条） | 15 分钟刷新，`time` 带完整时区 |
| 2 | USTR 新闻稿 `ustr.gov/.../press-releases` | official | **可用**（200，列表 30 条） | 15 分钟刷新 |
| 3 | 联邦公报总统文件 `federalregister.gov/documents/search?…PRESDOCU` | official | **可用**（200，列表 40 条） | 15 分钟刷新 |
| 4 | 财联社电报 `cls.cn/telegraph` | media | 0 条（JS 渲染未命中） | 5 分钟刷新，记 gap，不做对抗 |
| 5 | 东财快讯 / 新浪直播（t3 既有） | media | 可用 | 沿用 |
| 6 | **GDELT** `api.gdeltproject.org` | media | **末位备源** | 连续 2 次 429 → 冷却 30 分钟（`events.py::_gdelt_note_429`）；不再作主源 |

变更理由：GDELT 实测 429/超时频繁，且不可控；官方源可控、可解析、有时区。`sources.yaml` 里 `events.event_trump.web_sources` 顺序保持 `[whitehouse_pres_rss, google_news_rss, gdelt_doc_api]`（GDELT 已在末位），运行时另有 429 冷却兜底。

路透政策页因 robots 限制 + 403/JS 挑战**不抓**，配置层关闭并写明原因（`config\events_sources.yaml`）。

---

## 12. 全量源表（按取数方式标 kind）

**这是唯一的「一眼看出走哪条通道」的表。** 从三份配置现场转录（2026-12-10，`config\sources.yaml` / `config\crawl.yaml` / `config\events_sources.yaml`），**不是手写记忆**。

**kind 三值定义**：

| kind | 含义 | 代码路径 |
|---|---|---|
| `http` | `requests` 直采，无浏览器 | `yf\http.py` + `yf\collectors\*`（t3） |
| `playwright` | 需要浏览器渲染（`render=true`） | `yf\crawl\fetch.py` → `session.py` |
| `crawl` | 走 `yf\crawl` 框架但**不渲染**（http 通道 + 清洗 + 信封桥接） | `yf\crawl\fetch.py`（http 分支）→ `clean.py` → `bridge.py` |

### 12.1 HTTP 直采源（35 条）

| 源 ID | kind | 采集组 | 域名 | 状态 | 备注 |
|---|---|---|---|---|---|
| `eastmoney_push2_clist` | http | quote | push2.eastmoney.com | 启用 | fltt=2 时价格已是小数，禁止再除 1000；f124 是行情时间戳（epoch 秒），用于延迟度量与 ts |
| `sina_hq` | http | quote_backup | hq.sinajs.cn | 启用 | 成交量单位是「股」，契约要求「手」，解析时 ÷100；必须 GB18030 解码 + Referer |
| `sina_market_center` | http | quote_backup | vip.stock.finance.sina.com.cn | 启用 | push2 clist 被限流（实测 502/超时）时的全市场兜底：56 页 × 100 条。 缺 vol_ratio  |
| `sina_sector_flow` | http | sector_flow_backup | vip.stock.finance.sina.com.cn | 启用 | ⚠ ratioamount / avg_changeratio / ts_changeratio 都是**小数**（0. |
| `sina_stock_moneyflow` | http | stock_flow_backup | vip.stock.finance.sina.com.cn | 启用 | 主力净额 = (r0_in + r1_in) - (r0_out + r1_out)（超大单+大单）。 **只支持逐只查 |
| `eastmoney_push2_ulist` | http | quote_batch | push2.eastmoney.com | 启用 | 必须用 ulist.np/get（ulist/get 返回 rc=102）；实测单次 4 个 secid 正常，按 60 |
| `eastmoney_ztpool` | http | limit_up_pool | push2ex.eastmoney.com | 启用 | data.total.tc = 全池家数；data.qdate 是**归属交易日**（请求 20261210 也返回 2 |
| `eastmoney_zbpool` | http | broken_pool | push2ex.eastmoney.com | 启用 | data-sources.md §3.1 标为待验证，t3 实测 rc=0 且 tc=21，可用；提供 summary. |
| `eastmoney_datacenter_lhb` | http | lhb_main | datacenter-web.eastmoney.com | 启用 | 实测 BUY_SEAT/SELL_SEAT 是数字编码不是营业部名，席位明细必须走 *_DAILYDETAILSBUY/ |
| `eastmoney_datacenter_lhb_buy` | http | lhb_seats_buy | datacenter-web.eastmoney.com | 启用 | 实测可用：单日 345 条 / pageSize=500 一页取完；BUY 报表 = 买入前五席位（side=buy） |
| `eastmoney_datacenter_lhb_sell` | http | lhb_seats_sell | datacenter-web.eastmoney.com | 启用 | 同上，side=sell |
| `eastmoney_push2_sector` | http | sector_flow | push2.eastmoney.com | 启用 | 全部行业板块 496 个；f62 是主力净流入（大单+超大单），不是全部资金净流入 |
| `eastmoney_push2_stockflow` | http | stock_flow | push2.eastmoney.com | 启用 |  |
| `eastmoney_push2_kamt` | http | southbound | push2.eastmoney.com | 启用 | hk2sh/hk2sz.dayNetAmtIn 实测恒为 0（北向净买入自 2024-08-19 停止披露）， 南向 s |
| `eastmoney_push2_hk` | http | hk_quote | push2.eastmoney.com | 启用 | f86 是行情侧时间戳（epoch 秒），比 f124 更准；价格用 f59 动态还原。 恒生科技只认 124.HSTE |
| `eastmoney_push2_quote_index` | http | quote_index | push2.eastmoney.com | 启用 | 国内指数用 INDEX_CN（config.markets.known 里已登记），instrument_type=in |
| `eastmoney_push2_hk_clist` | http | hk_quote_batch | push2.eastmoney.com | 启用 | 实测 total=4755，与返回条数一致；fs 串可用（data-sources.md §6.1 待验证项已关闭） |
| `tencent_hk` | http | hk_quote_backup | qt.gtimg.cn | 启用 | 已是小数，无需换算；实测时间串在 index 31（与文档记的 30 有偏移），故用正则定位 |
| `tencent_a_share` | http | quote_batch | qt.gtimg.cn | 启用 | push2 的 ulist 挂了时的备源。实测 000521 量比 4.35 / 换手 35.15 / 涨停价 6.68 |
| `sina_fx_hkdcny` | http | fx | hq.sinajs.cn | 启用 | hq_str_fx_shkdcny 实测可用；东财 secid=133.HKDCNY 返回 rc=100（已 disab |
| `sina_kline_5min` | http | series | quotes.sina.cn | 启用 | 返回 list[{day,open,high,low,close,volume,amount,ma_*}]；港股 sym |
| `sina_kline_daily` | http | series_daily | quotes.sina.cn | 启用 | scale=240 即日线，datalen=250 实测返回 250 根（2025-11-28 → 2026-12-09 |
| `tencent_minute` | http | series | web.ifzq.gtimg.cn | 启用 | 返回 `min_data={...}`（非标准 JSON，需从第一个 { 解析）； data.<code>.data.d |
| `cls_roll` | http | news | www.cls.cn | 启用 | data-sources.md 里的 /nodeapi/telegraphList 实测 404，t3 改用 /v1/r |
| `eastmoney_news` | http | news | newsapi.eastmoney.com | 启用 | 返回体是 `var ajaxResult={...}`，必须先剥外壳再 json.loads；getlist_102/1 |
| `sina_zhibo724` | http | news | zhibo.sina.com.cn | 启用 | rich_text 含 HTML 片段需清洗；tag[].name 是分类，ext 里 stocks 是关联个股 |
| `whitehouse_pres_rss` | http | event_web | www.whitehouse.gov | 启用 | 实测 200（491KB）；/briefing-room/feed/ 返回 404，已改用 presidential-a |
| `google_news_rss` | http | event_web | news.google.com | 启用 | 路透/AP 公开 RSS 多已关闭，用 Google News 按关键词聚合兜底 |
| `gdelt_doc_api` | http | event_web | api.gdeltproject.org | **停用** | t3 实测：单次请求 10/10 次 ReadTimeout（5s/8s/40s 三档超时都失败）， 且有严格 IP 配 |
| `cls_nodeapi_telegraph` | http | news | www.cls.cn | **停用** | t3 实测 404（返回 Next.js 页面）；改用 cls_roll /v1/roll/get_roll_list |
| `eastmoney_news_nplistapi` | http | news | np-listapi.eastmoney.com | **停用** | t3 实测需 fastColumn/req_trace 等未文档化参数，返回 code=0 但 data=null；改用 |
| `push2_fx_hkdcny` | http | fx | push2.eastmoney.com | **停用** | t3 实测 rc=100 data=null；改用 sina_fx_hkdcny |
| `whitehouse_briefing_rss` | http | event_web | www.whitehouse.gov | **停用** | t3 实测 404；改用 whitehouse_pres_rss |
| `eastmoney_datacenter_northbound` | http | northbound | datacenter-web.eastmoney.com | **停用** | NET_BUY_AMT/BUY_AMT/SELL_AMT 全为 null（交易所 2024-08-19 起停止披露），  |
| `eastmoney_datacenter_margin` | http | margin | datacenter-web.eastmoney.com | **停用** | RPT_MARGIN_MARKETSUM / RPT_MARGIN_DAILYSUM 实测均返回「报表配置不存在」。 按 |

### 12.2 爬虫源（14 条，来自 `config\crawl.yaml`）

| 源 ID | kind | target | 域名 | 状态 | 备注 |
|---|---|---|---|---|---|
| `ths_quote_center` | playwright | quote | q.10jqka.com.cn | 启用 | render · 实测列序：序号/代码/名称/现价/涨跌幅/涨跌额/…（后 9 列带「亿/万」单位，含义需逐列对表头确认， 未确 |
| `em_quote_center_a` | playwright | quote | quote.eastmoney.com | 启用 | render · 渲染 25s 后 DOM 仍无 #table_wrapper-table（数据走 push2），实测 0 行； |
| `em_quote_center_hk` | playwright | hk_quote | quote.eastmoney.com | 启用 | render · 与 A 股同一个渲染壳，实测同样没有表格；港股快照仍以 t3 的腾讯 HTTP 源为主 |
| `sina_roll_finance` | crawl | news | finance.sina.com.cn | 启用 | http 通道 · 服务端渲染，HTTP 直取；实测 191 条 |
| `ths_news_render` | playwright | news | news.10jqka.com.cn | 启用 | render · 第二路 Playwright 源，用于验证渲染路径与 robots |
| `cnbc_us10y` | playwright | us10y | www.cnbc.com | 启用 | render · .QuoteStrip-lastPrice → "4.949%"，去 % 取 float；<time> 只作  |
| `tencent_minute_1min` | crawl | intraday | web.ifzq.gtimg.cn | 启用 | http 通道 · 行格式 "HHMM 价格 成交量(手) 成交额(元)"；日期在同级 data.date（YYYYMMDD）， |
| `sina_hk_rt_snapshot` | crawl | hk | hq.sinajs.cn | 启用 | http 通道 · robots.txt 禁止 /list 路径 → 依纪律不取；港股快照实际由腾讯 minute/query  |
| `aastocks_quote_page` | playwright | hk | www.aastocks.com | 启用 | render · 实测：8 个 tp-index 小表，行为「HSI 22,353 ▼ 89 0.40% 23B」这种指数条；  |
| `tencent_hk_daily` | crawl | ah_history | web.ifzq.gtimg.cn | 启用 | http 通道 · H 侧实测 250 根（2025-12-05 → 2026-12-10），前复权 qfq |
| `sina_a_daily` | crawl | ah_history | quotes.sina.cn | 启用 | http 通道 · A 侧实测 250 根；不复权（scale=240） |
| `sina_margin_detail` | crawl | margin | vip.stock.finance.sina.com.cn | 启用 | http 通道 · 表头为「序号/股票代码/股票名称/融资/融券」，融资融券两列的金额单位未在页面明写， 故只映射到 margi |
| `em_lhb_seat_buy` | crawl | lhb_detail | datacenter-web.eastmoney.com | 启用 | http 通道 · 字段 OPERATEDEPT_NAME/BUY/SELL 实测齐全；按 TRADE_DATE 过滤，page |
| `em_lhb_seat_sell` | crawl | lhb_detail | datacenter-web.eastmoney.com | 启用 | http 通道 ·  |

### 12.3 事件流源（5 条，来自 `config\events_sources.yaml`）

| 源 ID | kind | 类型 | 域名 | 状态 | 备注 |
|---|---|---|---|---|---|
| `whitehouse_briefing` | http | event/official | www.whitehouse.gov | 启用 | 15 分钟刷新 |
| `ustr_press` | http | event/official | ustr.gov | 启用 | 15 分钟刷新 |
| `federal_register` | http | event/official | www.federalregister.gov | 启用 | 15 分钟刷新 |
| `cls_telegraph` | playwright | event/media | www.cls.cn | 启用 | 5 分钟刷新 |
| `reuters_policy` | http | event/media | www.reuters.com | **停用** | robots 限制 + 反爬（403/JS 挑战）；按纪律不抓，改用官方源与财联社 |

### 12.4 六个缺口源的降级顺序

| 缺口 | 第 1 顺位 | 第 2 顺位 | 第 3 顺位 | 拿不到时 |
|---|---|---|---|---|
| 日内 1min（G-01） | 腾讯 `minute/query`（crawl） | t3 `tencent_minute`（5min，http） | 新浪 `scale=60`（未验证） | 用 5min 聚合并标 `x_series.scale=5min`，**不插值** |
| 港股第二源（G-02） | 腾讯 `minute`（http） | aastocks 指数条（**只到指数，不能当个股**） | — | 标「港股单源」，`data_gaps` 记一条 |
| 美债 10Y（G-03） | CNBC（playwright） | — | — | `null` + `data_gaps`（另 5 接口全 rc=100） |
| A-H 历史（G-04） | H 腾讯 `hkfqkline` + A 新浪 `scale=240`（crawl） | t3 `sina_kline_daily`（A 侧日线） | — | 只给当日溢价（`hk_quote.ah_premium_pct`），不给分位 |
| 两融 | 新浪 `vInvestConsult/rzrq`（crawl） | `data\manual\margin_daily.csv`（人工） | 东财 datacenter（**已确认 9501，关闭**） | 标 `x_semantics=pending_header_confirmation`，不进结论 |
| 龙虎榜席位明细 | 东财 `DAILYDETAILSBUY/SELL`（http） | — | — | 只用主表 `BUY_SEAT` 名称（无金额），`seats[].buy=null` |

### 12.5 与 t3 时代的差异（留痕）

t3 交付时是 **29 个物理源 / 12 个 fixture**；现在是 **35 个 HTTP 源 + 14 个爬虫源 + 5 个事件源 = 54 条**、13 个 fixture。差额来自：t3 之后补的备源（新浪行情中心 / 板块 / 个股资金流 / 腾讯 A 股）、`series` 类、以及 t28—t30 的爬虫源。**以本表为准。**

## 12.1 快讯备源：华尔街见闻 7×24（captain 2026-12-10 追加）

| 项 | 值 |
|---|---|
| source id | wscn_lives |
| 接口 | https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=global-channel&client=pc&limit=30 |
| 取数方式 | HTTP + JSON（无需渲染、无需签名） |
| 实测 | 200，29 条/次，display_time 为 epoch 秒，content_text 已去标签 |
| 在链路中的位置 | yf/collectors/news.py::_fetch_wscn，与 cls_roll / eastmoney_news / sina_zhibo724 同层，产出 
ews_stream |
| 加入原因 | 财联社**抓取侧**（cls.cn/telegraph 页面、
odeapi/telegraphList）已 404 / 需签名，但**新闻侧 cls_roll（/v1/roll/get_roll_list + sign）仍可用**；本轮仍补一个独立备源，避免单点 |

同时确认两条事实，避免后续误判：
1. cls_telegraph 并未消失 —— 2026-12-10 采集实测 30 条，走的是新闻侧带签名的 cls_roll；
2. events_sources.yaml 里被 enabled: false 的是**爬虫副本**（页面渲染路径），不是新闻源本身。
