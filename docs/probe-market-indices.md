# 源实测：美股/港股指数、美元与美债、港股通额度单位、A-H 溢价历史

| 项 | 值 |
|---|---|
| 实测时间 | 2026-12-10 03:50—04:00（Asia/Shanghai），共 33 次请求 |
| 环境 | Windows / Python 3.13 / requests 2.32.5；无代理（`env proxy = {}`） |
| 复现脚本 | `D:\自动化任务\yf-finance-hub\scripts\probe_market_indices.py`（`python scripts\probe_market_indices.py --out probe-result.jsonl`） |
| 原始证据 | 每条的 http 码 / rc / 耗时 / 字段 / 样本值 / 时间戳见同目录 `probe-result.jsonl`（本轮落在 `%TEMP%`，复跑即生成） |
| 网络基线 | `push2`、`push2ex`、`datacenter-web`、`quote.eastmoney.com` 可达（200）；`push2his` 连接被重置；`www.baidu.com` DNS 解析失败 |
| 判定用语 | **可用**＝本轮拿到有效数据且口径可解释；**不可用**＝本轮明确取不到（附替代源）；**需多轮实测**＝单次结果不足以定论（如盘中/收盘语义、限流抖动） |

---

## 0. 结论速览

| # | 问题 | 判定 | 一句话结论 |
|---|---|---|---|
| 1 | 美股指数 secid 前缀 | **3/4 可用，费半不可用** | `100.DJIA`（道琼斯）、`100.NDX`（纳斯达克）、`100.SPX`（标普500）全部命中；**费半 `100.SOX` 不存在**，`100.PHLX`/`100.IXIC`/`100.INX` 也不存在；替代为 `105.SOXX`（半导体 ETF，非指数） |
| 2 | 美元指数 / 美债 10Y | 美元指数**可用**；10Y **不可用** | `100.UDI` 返回美元指数 **报价** 104.73；10Y 收益率在 push2 五个候选 secid 上全部 `rc=100`，需换源 |
| 3 | 港股指数 / 额度单位 | 恒指、国企指数**可用**；恒科**不可用**；额度单位**已定：万元** | `100.HSI`=22443.29、`100.HSCEI`=7518.95；恒生科技四个候选全 `rc=100`；`kamt` 的 520 亿＝`5,200,000`、420 亿＝`4,200,000`，**单位是万元，与 `dayAmtThreshold` 同单位，不存在 1 万倍错位** |
| 4 | A-H 溢价历史回填 | **不可用（本轮网络），需多轮实测** | `push2his` 三个 host 全部连接被重置，未拿到任何 K 线；**不能据此断定接口没有历史**。若确无历史，250 交易日≈12 个月，只能逐日积累 |

---

## 1. 美股指数：`100.` 前缀对，但费半不在里面

### 1.1 实测表

| secid | HTTP | rc | `f58` 名称 | `f43` 原始值 | `f59` 小数位 | 换算价 | `f170` | 判定 |
|---|---|---|---|---|---|---|---|---|
| `100.DJIA` | 200 | 0 | 道琼斯 | 5040762 | 2 | **50407.62** | -65（-0.65%） | 可用 |
| `100.NDX` | 200 | 0 | 纳斯达克 | 2386571 | 2 | **23865.71** | -67（-0.67%） | 可用 |
| `100.SPX` | 200 | 0 | 标普500 | 720443 | 2 | **7204.43** | -73（-0.73%） | 可用 |
| `100.SOX` | 200 | **100** | — | `data: null` | — | — | — | 不可用 |
| `100.PHLX` | 200 | **100** | — | `data: null` | — | — | — | 不可用 |
| `100.IXIC` | 200 | **100** | — | `data: null` | — | — | — | 不可用 |
| `100.INX` | 200 | **100** | — | `data: null` | — | — | — | 不可用 |
| `105.SOXX` | 200 | 0 | 半导体ETF-iShares | 133640 | **3** | 133.640 | +205（+2.05%） | 可用（是 ETF，不是费半指数） |

### 1.2 原始响应片段

```json
// 100.DJIA
{"rc":0,"rt":4,"svr":177542535,"lt":2,"full":1,
 "data":{"f43":5040762,"f44":5097972,"f45":5020653,"f46":5063443,
         "f57":"DJIA","f58":"道琼斯","f59":2,"f60":5073880,
         "f86":1796845848,"f169":-33118,"f170":-65,"f171":152}}

// 100.SOX —— 不存在的 secid，http 仍是 200，靠 rc=100 + data:null 判负
{"rc":100,"rt":1,"svr":177622400,"lt":2,"full":1,
 "dlmkts":"8,10,128","dsc":"0","data":null}
```

### 1.3 结论与落地

- **前缀 `100.` 是对的**，道指/纳指/标普三个都能取，且 `f86` 换算为 **2026-12-10 03:50 CST**（美股盘中），说明是实时数据不是缓存。
- **费半（PHLX Semiconductor, SOX）在 push2 里没有可用 secid**。本轮试了 `100.SOX`、`100.PHLX`、`100.INX`、`100.IXIC`、`100.SOXX` 五个，全部 `rc=100`。
- 替代方案（按优先级）：
  1. `105.SOXX`（iShares 半导体 ETF）：可用，但它是 **ETF 价格**，不是 SOX 指数点位，报告里必须标「SOXX 代理」；
  2. 换源取 SOX 指数（腾讯 `qt.gtimg.cn` 本轮可达、新浪 `hq.sinajs.cn` 返回 403 需补 Referer）；
  3. 若 v1.1 需要 SOX 原值，建议在 `data-sources.md` 里把它标为「代理口径」，并在 `data_gaps` 里写明。
- **关键坑（会直接算错 100 倍）**：`f43` 是**放大整数**，`f59` 是**小数位**。DJIA 除以 `10^2`，SOXX 要除以 `10^3`。把 `f59` 当固定 2 位，SOXX 就会算成 1336.40。

### 1.4 curl 等价命令

```bash
curl -s -H "User-Agent: Mozilla/5.0" -H "Referer: https://quote.eastmoney.com/" \
  "https://push2.eastmoney.com/api/qt/stock/get?secid=100.DJIA&fields=f43,f57,f58,f59,f60,f86,f169,f170"
```

---

## 2. 美元指数与美债 10Y

| 目标 | secid / 来源 | HTTP | rc | 结果 | 判定 |
|---|---|---|---|---|---|
| 美元指数 | `100.UDI` | 200 | 0 | `f58`=美元指数，`f43`=10473，`f59`=2 → **104.73**（`f60`=104.73 昨收，`f170`=0） | 可用（报价） |
| 美债 10Y | `100.US10Y` | 200 | **100** | `data: null` | 不可用 |
| 美债 10Y | `100.UST10Y` | 200 | **100** | `data: null` | 不可用 |
| 美债 10Y | `100.US10YR` | 200 | **100** | `data: null` | 不可用 |
| 美债 10Y | `100.TNX` | 200 | **100** | `data: null` | 不可用 |
| 美债 10Y | `100.UST10` | — | — | ReadTimeout（25s） | 需多轮实测 |

**结论**

1. 美元指数**能取到，返回的是报价（104.73），不是涨跌幅**；`f59=2` 说明两位小数，`f170=0` 说明本轮采样时价格与昨收持平（不是「无数据」）。
2. **10Y 收益率在 push2 取不到**。这个接口的全球指数集合里没有美债收益率标的。
3. 替代源（按可行性排序）：
   - `datacenter-web.eastmoney.com` 的债券报表（本轮该 host 实测 200 可达，见 §4 的 LHB 对照组）；
   - 腾讯 `qt.gtimg.cn`（本轮 200 可达）的 `usTNX` 类代码，需实测确认；
   - FRED / 美国财政部官网（权威但需处理跨域与频率）。
4. **口径提醒**：如果你拿到的是 CBOE 10Y 收益率指数（TNX），它报的是「收益率×10」的指数点位；如果是债券价格，报的是面值百分比（如 101-12）。**接进 `data-contract` 前必须写清是收益率还是价格**，否则「10Y 上行 X bp」会整体错位。本轮没有拿到数据，因此不下结论。

---

## 3. 港股指数与港股通额度：单位已确定为「万元」

### 3.1 港股指数

| secid | HTTP | rc | 名称 | 原始值 | 换算 | 判定 |
|---|---|---|---|---|---|---|
| `100.HSI` | 200 | 0 | 恒生指数 | 2244329（`f59`=2） | **22443.29** | 可用 |
| `100.HSCEI` | 200 | 0 | 国企指数 | 751895（`f59`=2） | **7518.95** | 可用 |
| `100.HSTECH` | 200 | **100** | — | `data: null` | — | 不可用 |
| `100.HSTI` | 200 | **100** | — | `data: null` | — | 不可用 |
| `100.HSTECHI` | 200 | **100** | — | `data: null` | — | 不可用 |
| `124.HSI` | 200 | **100** | — | `data: null` | — | 不可用（`124.` 是港股个股前缀，不是指数） |

`100.HSI` 的 `f86`=1796803740，换算 **2026-12-09 16:09 CST**，与港股收盘时间吻合，说明是当日收盘价。

**恒生科技指数本轮取不到**（四个候选全负）。替代：`100.HSCEI` 只能代表国企指数，不能代替恒科；建议换源（腾讯/新浪）或在 v1.1 用「恒生科技成分股等权合成」并在 `data_gaps` 标注。

### 3.2 港股通额度（`kamt/get`）——单位实证

原始响应（`fields2=f51,f52,f53,f54,f55,f56`，`ut=b2884a393a59ad64002292a3e90d46a5`）：

```json
{"rc":0,"data":{
  "hk2sh":{"status":3,"dayNetAmtIn":0.0,"dayAmtRemain":0.0,"dayAmtThreshold":5200000.0,"date":"12-09","date2":"2026-12-09"},
  "hk2sz":{"status":3,"dayNetAmtIn":0.0,"dayAmtRemain":0.0,"dayAmtThreshold":5200000.0,"date":"12-09","date2":"2026-12-09"},
  "sh2hk":{"status":3,"dayNetAmtIn":4200000.0,"dayAmtRemain":0.0,"dayAmtThreshold":4200000.0,"date":"12-09","date2":"2026-12-09"},
  "sz2hk":{"status":3,"dayNetAmtIn":4200000.0,"dayAmtRemain":0.0,"dayAmtThreshold":4200000.0,"date":"12-09","date2":"2026-12-09"}}}
```

**单位推算（这一步决定会不会差 1 万倍）**

| 通道 | 官方每日额度 | 接口 `dayAmtThreshold` | 若单位为「元」 | 若单位为「万元」 | 结论 |
|---|---|---|---|---|---|
| 沪股通/深股通（北向） | 520 亿元 | 5,200,000 | 520 万元（明显过小） | **520 亿元** ✓ | 万元 |
| 港股通（南向） | 420 亿港元 | 4,200,000 | 420 万元（明显过小） | **420 亿港元** ✓ | 万元 |

→ **单位是万元**，且 `dayNetAmtIn`、`dayAmtRemain`、`dayAmtThreshold` 三者同单位（都乘 1 万即得元/港元）。**不存在「一个字段万元、一个字段元」的错位**。

**但语义仍需多轮实测（这一步决定会不会把「零头」当「满额」）**

- `status=3`：本轮为收盘后状态，四个通道的 `dayAmtRemain` 都是 0；
- `sh2hk.dayNetAmtIn = 4,200,000` 恰好等于 `dayAmtThreshold`，两种解释都成立：
  - ① 它是「当日净买入」，收盘后归零/复位；② 它是「额度上限」的重复字段；
- 判据（盘中复测一次即可定论）：交易时段再取一次，若 `dayNetAmtIn` 随成交变化 → 净买入；若恒等于 `dayAmtThreshold` → 是上限字段，真正的净买要看 `threshold − remain`。

**v1.1 落地建议**：先按「万元」入库并在字段注释写死单位；`dayNetAmtIn` 在盘中复测通过前，不要用它算「南向净买占额度比」，改用 `dayAmtRemain` 反推，并在 `data_gaps` 标注口径未定。

### 3.3 curl 等价命令

```bash
curl -s -H "User-Agent: Mozilla/5.0" -H "Referer: https://quote.eastmoney.com/" \
  "https://push2.eastmoney.com/api/qt/kamt/get?fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54,f55,f56&ut=b2884a393a59ad64002292a3e90d46a5"

curl -s -H "User-Agent: Mozilla/5.0" -H "Referer: https://quote.eastmoney.com/" \
  "https://push2.eastmoney.com/api/qt/stock/get?secid=100.HSI&fields=f43,f57,f58,f59,f86"
```

---

## 4. A-H 溢价历史：本轮拿不到，不能判死

### 4.1 实测

| 目标 | host / 路径 | 结果 |
|---|---|---|
| H 股日 K（`116.03968`，`lmt=300`） | `push2his.eastmoney.com` | ConnectTimeout（21s / 16s） |
| H 股日 K | `1.push2his.eastmoney.com` | `RemoteDisconnected` |
| H 股日 K | `63.push2his.eastmoney.com` | `RemoteDisconnected` |
| H 股日 K | `push2his`（http 80） | ConnectTimeout（20s） |
| A 股日 K（`1.600036`） | `push2his.eastmoney.com` | `RemoteDisconnected` |

对照组：同一时间窗内 `push2.eastmoney.com`、`push2ex.eastmoney.com`、`datacenter-web.eastmoney.com` 都返回 200 —— 所以**不是整网断，而是 `push2his` 这个 host 在本环境不可达**。

### 4.2 结论

- **判定：不可用（本轮网络环境），需多轮实测**。不能凭连接失败推断「接口没有历史数据」。
- 若在有网环境仍然取不到，则：
  - `hk_quote.ah_premium_pct` 只能**逐日入库自建序列**；
  - 250 交易日按每年约 244 个交易日计 ≈ **12 个月**（captain 提到的「5 个月」对应约 100 个交易日，具体窗口需按 `HK-AH-01` 的分位口径确认，不能混用）；
  - 在达标之前，A-H 溢价只能做「当日横截面」（哪些标的溢价高），**不能做分位判断**，`report` 里必须降级为 `data_gaps`。
- 替代路径（按优先级）：
  1. 有网环境复跑本文 §4.3 的 curl；
  2. 用 `datacenter-web` 找 A/H 比价报表（该 host 本轮可用，需要报表名，属下一轮实测）；
  3. 用 `push2` 的 `116.xxxxx` 与 `1.xxxxxx` 当日快照逐日累积（最慢但一定能跑）；
  4. 交易所/港交所日频文件（权威，但要处理文件格式与节假日对齐）。

### 4.3 curl 等价命令（拿到有网环境直接跑）

```bash
curl -s -H "User-Agent: Mozilla/5.0" -H "Referer: https://quote.eastmoney.com/" \
 "https://push2his.eastmoney.com/api/qt/stock/kline/get?secid=116.03968&klt=101&fqt=1&lmt=300&end=20500101&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
```

判读方法：响应 `data.klines` 数组长度即交易日数量；本条 `lmt=300` 应返回最近 300 根日 K，若返回长度 ≥250 且首尾日期跨度 ≥12 个月，则历史**可回填**，否则只能当日积累。

---

## 5. 本轮全部请求的汇总

| 探针 | HTTP | rc | 耗时 | 结论 |
|---|---|---|---|---|
| batch-ulist（17 个 secid 一次问） | 502 | — | 2.9s | 批量接口不可用（502），只能逐个 `stock/get` |
| stock-get-100.DJIA / NDX / SPX | 200 | 0 | 22.7s / 26.8s / 28.6s | 可用，但**单次 20—30 秒**，需并发或缓存 |
| stock-get-100.SOX / PHLX / IXIC / INX | 200 | 100 | 3—14s | 不存在 |
| stock-get-105.SOXX | 200 | 0 | 2.8s | 可用（ETF 代理） |
| stock-get-100.UDI | 200 | 0 | 10.0s | 可用（报价 104.73） |
| stock-get-100.US10Y / UST10Y / US10YR / TNX | 200 | 100 | 2.7—25s | 不存在 |
| stock-get-100.HSI | 200 | 0 | 7.3s | 可用（22443.29） |
| stock-get-100.HSCEI | 200 | 0 | 5.3s | 可用（7518.95） |
| stock-get-100.HSTECH / HSTI / HSTECHI / 124.HSI | 200 | 100 | 5.8—18s | 不存在 |
| kamt-get | 200 | 0 | 2.6s | 可用，单位＝万元 |
| kline（push2his，5 次尝试） | — | — | 1.3—21s | 连接重置/超时，不可用 |

**性能备注**：`push2/stock/get` 在本环境单次 3—30 秒不等（中位数约 10s），批量接口 502。若 20 篇报告要逐只取数，必须做**并发 + 本地缓存（同一交易日同一 secid 只取一次）**，否则盘前窗口（50 分钟）会被网络拖垮。

---

## 6. 对 v1.1 的落地结论

| 数据项 | v1.1 能否上线 | 写法 |
|---|---|---|
| 道指 / 纳指 / 标普 | 能 | `100.DJIA`、`100.NDX`、`100.SPX`，按 `f43 / 10^f59` 还原，保留 `f86` 作为 `data_as_of` |
| 费半 | 不能（用代理） | 要么用 `105.SOXX` 标「SOXX 代理」，要么进 `data_gaps`；不能写「费半指数」 |
| 美元指数 | 能 | `100.UDI`，报价口径 |
| 美债 10Y | 不能 | 进 `data_gaps`，注明「push2 无此标的，待换源」；换源后必须标收益率/价格 |
| 恒指 / 国企指数 | 能 | `100.HSI` / `100.HSCEI` |
| 恒生科技 | 不能 | 进 `data_gaps`，或用成分股合成并标注 |
| 港股通额度 | 能（单位万元） | `dayAmtThreshold/1e4` 得亿元；`dayNetAmtIn` 盘中复测前不参与结论 |
| A-H 溢价分位 | 不能 | 只能当日横截面；分位需 ≥250 交易日序列，按当前进度约 12 个月 |

**必须写进 `data_gaps` 的三条**（否则 v1.1 会算出假结论）：

1. `external_quote.SOX`：费半指数不可得，仅有 SOXX ETF 代理；
2. `fund_flow.northbound.dayNetAmtIn`：字段语义未定（净买入 vs 额度上限），仅 `dayAmtThreshold` 单位已确认；
3. `hk_quote.ah_premium_pct.percentile_250d`：历史序列未回填，分位不可用。

---

## 7. 未完成项（下一轮实测清单）

| # | 项 | 判据 | 负责人 |
|---|---|---|---|
| 1 | 费半 SOX 真身 | 在腾讯/新浪/英为财情找到 SOX 点位并连续两天一致 | ops |
| 2 | 恒生科技指数 secid | 至少再试 5 个候选或换源，能取到 4000—6000 区间点位 | ops |
| 3 | 美债 10Y | 拿到数值并确认是收益率（%）还是价格（面值%） | ops |
| 4 | `dayNetAmtIn` 语义 | 盘中取两次（10:00、14:00），看是否随成交变化 | ops |
| 5 | A-H 日 K 历史 | 有网环境跑 §4.3 curl，`klines` 长度 ≥250 即通过 | ops |

以上 5 项任一未闭环，v1.1 对应字段只能进 `data_gaps`，不得进入 `report.conclusion`（与 `data-contract.md` §0.2 的 `stale` 规则同一条约束）。
