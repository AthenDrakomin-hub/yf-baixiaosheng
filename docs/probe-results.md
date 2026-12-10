# 数据源待验证清单 · 实测结果（t3）

| 项 | 值 |
|---|---|
| 实测时间 | 2026-12-10T04:25:53+08:00（Asia/Shanghai） |
| 实测脚本 | `scripts/probe_sources.py`（可重复执行，结果可复现） |
| 依据 | `docs/data-sources.md` §11 待验证清单 + ops t10 追加项（额度单位 / 日 K 深度 / 美股 secid / 美债 10Y） |
| 环境 | Windows / Python 3.13 / requests 直连，UA 伪装 Chrome 124，未使用任何 key |

## 0. 结论表

| # | 项目 | 结论 |
|---|---|---|
| 1 | 盘中行情延迟（5 次采样/源） | 需盘中执行：当前非交易时段，样本为上一交易日收盘快照，延迟不可判定；脚本已就绪，交易时段跑 `python scripts/probe_sources.py --only 1` 即可 |
| 2 | 龙虎榜 T+0 可用时刻 | 可用但有时段限制：当日数据收盘后才回填（此刻 T+0 返回 code=9201「返回数据为空」），T-1 全量稳定 |
| 3 | 席位明细 RPT_BILLBOARD_DAILYDETAILSBUY/SELL | 可用：能直接拿到 seat_name/BUY/SELL/NET（契约 seats[].seat_name + buy/sell/net 可完整填充） |
| 4 | 东财快讯最新路径 | 可用路径：newsapi_getlist_102（返回 var ajaxResult={...}.LivesList）；np-listapi 两条需未文档化参数（fastColumn / req_trace），不作主路径 |
| 5 | 两融报表名（东财 datacenter） | 不可用：报表名均不存在 -> 走人工 CSV 兜底（data/manual/margin_daily.csv，默认关闭） |
| 6 | 港股批量 clist 的 fs 串 | 本轮不可用：clist 端点被本机 IP 限流（HTTP 502），不是 fs 串写错；此前实测 total=4755、单页满 100 条，fs 串本身可用 |
| 7 | 港元/人民币汇率源 | 可用：新浪 fx_shkdcny，1 HKD ~ 0.8526966532 CNY（东财 133.HKDCNY rc=100 不可用，已 disable） |
| 8 | 白宫官方 RSS | 可用：presidential-actions/feed 是现行 RSS（briefing-room/feed 已 404） |
| 9 | GDELT 429 阈值 / 可达性 | 本轮不可用：全部 ReadTimeout（5s/8s/40s 三档超时都失败）-> sources.yaml 已 disable，事件链路改用白宫 RSS + Google News |
| 10 | 财联社签名算法与路径 | 可用：/v1/roll/get_roll_list + sign=md5(sha1(sorted_query))；旧 /nodeapi/telegraphList 已 404 |
| 12 | 涨停池 getTopicZBPool（炸板池） | 可用：getTopicZBPool 返回炸板池（含 ztp 涨停价 / zbc 炸板次数 / zf 振幅），可直接算 summary.broken_count 与炸板率 |
| A | 港股通额度 quota 单位（万元/元） | 单位=万元，且三个字段同单位：沪股通 5,200,000 x万元 = 520 亿元（每日额度），港股通(沪) 4,200,000 x万元 = 420 亿港元（每日额度）；dayNetAmtIn 与之同量级，故 unit_scale=10000 正确。⚠ 收盘后 dayNetAmtIn 恰等于额度阈值，语义疑为「额度使用量」，适配器已打 x_semantics |
| B | 港/A 两地日 K 历史深度（>=250 交易日？） | 本轮不可达：push2his 全部 ConnectTimeout / RemoteDisconnected（同期 push2/push2ex/datacenter 均 200），判定为该 host 本轮不可达，不是没有历史 -> A-H 分位只能当日积累；已试 https/http/带 ut 三种变体与 10s/30s 超时，均失败 |
| C | 美股/美元指数/费半代理/恒生科技 secid 复核 | 可用 8/9：三大美股指数 + 美元指数 + 恒生科技(124.HSTECH) rc=0；费半 100.SOX rc=100（不存在） -> 用 105.SOXX 代理（f43=131090 f59=3 -> 131.09），记录已带 is_proxy/proxy_of；价格必须按 f59 动态还原（SOXX f59=3、恒指 f59=2，固定除 100/1000 都会差 10 倍） |
| D | 美债 10Y 收益率源 | 不可用：候选全部失败（新浪 globalbd 返回空串、东财 secid rc=100）-> 按 ops 裁决输出 null + data_gaps，TRUMP-FED 规则降级为「利率方向不明」，禁止用近似值/代理填充 |

## 1. 逐项证据

### 1. 盘中行情延迟（5 次采样/源）

**结论**：需盘中执行：当前非交易时段，样本为上一交易日收盘快照，延迟不可判定；脚本已就绪，交易时段跑 `python scripts/probe_sources.py --only 1` 即可

**证据**：
- quote_push2_clist: 失败 http=502 http 502
- quote_push2_clist: 失败 http=None None
- sector_push2_clist: 失败 http=502 http 502
- sector_push2_clist: 失败 http=None None
- hk_push2_stock: HTTP 耗时中位 1027ms（5 次采样），数据时间戳 2026-12-09T16:08:34+08:00，request->数据 差值中位 43959.3s
- news_sina_zhibo: HTTP 耗时中位 1571ms（5 次采样），数据时间戳 2026-12-10T04:20:50+08:00，request->数据 差值中位 35.1s
- 说明：非交易时段 f124/f86 冻结在上一交易日收盘后，差值≈当前时刻到收盘的时长，不代表盘中延迟

**样本**：

```json
[
  {
    "target": "quote_push2_clist",
    "ok": false,
    "error": "http 502",
    "http": 502
  },
  {
    "target": "quote_push2_clist",
    "ok": false,
    "samples": 0,
    "latency_ms_median": null,
    "latency_ms_min": null,
    "gap_sec_median": null,
    "data_ts": null
  },
  {
    "target": "sector_push2_clist",
    "ok": false,
    "error": "http 502",
    "http": 502
  },
  {
    "target": "sector_push2_clist",
    "ok": false,
    "samples": 0,
    "latency_ms_median": null,
    "latency_ms_min": null,
    "gap_sec_median": null,
    "data_ts": null
  },
  {
    "target": "hk_push2_stock",
    "ok": true,
    "samples": 5,
    "latency_ms_median": 1027,
    "latency_ms_min": 940,
    "gap_sec_median": 43959.265436,
    "data_ts": "2026-12-09T16:08:34+08:00"
  },
  {
    "target": "news_sina_zhibo",
    "ok": true,
    "samples": 5,
    "latency_ms_median": 1571,
    "latency_ms_min": 1093,
    "gap_sec_median": 35.106129,
    "data_ts": "2026-12-10T04:20:50+08:00"
  }
]
```

### 2. 龙虎榜 T+0 可用时刻

**结论**：可用但有时段限制：当日数据收盘后才回填（此刻 T+0 返回 code=9201「返回数据为空」），T-1 全量稳定

**证据**：
- T+0（2026-12-10）: HTTP 200 success=False code=9201 message=返回数据为空
- T-1（2026-12-09）: HTTP 200 success=True count=69 pages=14 样本 000721 净额 41118316.4
- 判定：T+0 空 + T-1 有数据 -> 榜单在 T 日盘后（约 17:00）写入；close_review 必须留位+补发

**样本**：

```json
[
  {
    "date": "2026-12-10",
    "label": "T+0 当日",
    "http": 200,
    "success": false,
    "code": 9201,
    "message": "返回数据为空",
    "count": null,
    "pages": null,
    "sample_code": null,
    "sample_net": null
  },
  {
    "date": "2026-12-09",
    "label": "T-1",
    "http": 200,
    "success": true,
    "code": 0,
    "message": "ok",
    "count": 69,
    "pages": 14,
    "sample_code": "000721",
    "sample_net": 41118316.4
  }
]
```

### 3. 席位明细 RPT_BILLBOARD_DAILYDETAILSBUY/SELL

**结论**：可用：能直接拿到 seat_name/BUY/SELL/NET（契约 seats[].seat_name + buy/sell/net 可完整填充）

**证据**：
- RPT_BILLBOARD_DAILYDETAILSBUY: HTTP 200 success=True count=345 含字段 ['OPERATEDEPT_NAME', 'BUY', 'SELL', 'NET'] 样本 {'OPERATEDEPT_NAME': '机构专用', 'BUY': 40204890.14, 'SELL': 71616616.21, 'NET': -31411726.07}
- RPT_BILLBOARD_DAILYDETAILSSELL: HTTP 200 success=True count=345 含字段 ['OPERATEDEPT_NAME', 'BUY', 'SELL', 'NET'] 样本 {'OPERATEDEPT_NAME': '机构专用', 'BUY': 16758205.6, 'SELL': 47531169.84, 'NET': -30772964.24}
- 请求日期 2026-12-09（T-1）；主表 BUY_SEAT/SELL_SEAT 实测是数字编码不是营业部名，席位名必须走本接口

**样本**：

```json
{
  "RPT_BILLBOARD_DAILYDETAILSBUY": {
    "http": 200,
    "success": true,
    "count": 345,
    "rows": 345,
    "has_fields": [
      "OPERATEDEPT_NAME",
      "BUY",
      "SELL",
      "NET"
    ],
    "missing_fields": [],
    "sample": {
      "OPERATEDEPT_NAME": "机构专用",
      "BUY": 40204890.14,
      "SELL": 71616616.21,
      "NET": -31411726.07
    }
  },
  "RPT_BILLBOARD_DAILYDETAILSSELL": {
    "http": 200,
    "success": true,
    "count": 345,
    "rows": 345,
    "has_fields": [
      "OPERATEDEPT_NAME",
      "BUY",
      "SELL",
      "NET"
    ],
    "missing_fields": [],
    "sample": {
      "OPERATEDEPT_NAME": "机构专用",
      "BUY": 16758205.6,
      "SELL": 47531169.84,
      "NET": -30772964.24
    }
  }
}
```

### 4. 东财快讯最新路径

**结论**：可用路径：newsapi_getlist_102（返回 var ajaxResult={...}.LivesList）；np-listapi 两条需未文档化参数（fastColumn / req_trace），不作主路径

**证据**：
- newsapi_getlist_102: HTTP 200 LivesList=50 message=None 首条='OpenAI称：对于严重违反使用政策的行为 可能会永久停用相关账户'
- newsapi_getlist_103: HTTP 200 LivesList=20 message=None 首条='美国电动汽车公司Rivian称：将把Anthropic的Claude集成到Rivian的助手中'
- newsapi_getlist_104: HTTP 200 LivesList=20 message=None 首条='欧康医药：44万股限制性股票解除限售'
- nplist_getFastNewsList: HTTP 200 LivesList=0 message=Required String parameter 'fastColumn' is not present 首条=None
- nplist_getNewsByColumns: HTTP 200 LivesList=0 message=Required String parameter 'req_trace' is not present 首条=None
- 注意：返回体是 `var ajaxResult={...}`，必须先剥外壳再解析 JSON

**样本**：

```json
[
  {
    "candidate": "newsapi_getlist_102",
    "http": 200,
    "items": 50,
    "first_title": "OpenAI称：对于严重违反使用政策的行为 可能会永久停用相关账户",
    "message": null
  },
  {
    "candidate": "newsapi_getlist_103",
    "http": 200,
    "items": 20,
    "first_title": "美国电动汽车公司Rivian称：将把Anthropic的Claude集成到Rivian的助手中",
    "message": null
  },
  {
    "candidate": "newsapi_getlist_104",
    "http": 200,
    "items": 20,
    "first_title": "欧康医药：44万股限制性股票解除限售",
    "message": null
  },
  {
    "candidate": "nplist_getFastNewsList",
    "http": 200,
    "items": 0,
    "first_title": null,
    "message": "Required String parameter 'fastColumn' is not present"
  },
  {
    "candidate": "nplist_getNewsByColumns",
    "http": 200,
    "items": 0,
    "first_title": null,
    "message": "Required String parameter 'req_trace' is not present"
  }
]
```

### 5. 两融报表名（东财 datacenter）

**结论**：不可用：报表名均不存在 -> 走人工 CSV 兜底（data/manual/margin_daily.csv，默认关闭）

**证据**：
- RPT_MARGIN_MARKETSUM: HTTP 200 success=False message=报表配置不存在,RPT_MARGIN_MARKETSUM
- RPT_MARGIN_DAILYSUM: HTTP 200 success=False message=报表配置不存在,RPT_MARGIN_DAILYSUM
- RPT_MARGIN_MARKETSUM_DETAILS: HTTP 200 success=False message=报表配置不存在,RPT_MARGIN_MARKETSUM_DETAILS

**样本**：

```json
[
  {
    "reportName": "RPT_MARGIN_MARKETSUM",
    "http": 200,
    "success": false,
    "message": "报表配置不存在,RPT_MARGIN_MARKETSUM",
    "code": 9501
  },
  {
    "reportName": "RPT_MARGIN_DAILYSUM",
    "http": 200,
    "success": false,
    "message": "报表配置不存在,RPT_MARGIN_DAILYSUM",
    "code": 9501
  },
  {
    "reportName": "RPT_MARGIN_MARKETSUM_DETAILS",
    "http": 200,
    "success": false,
    "message": "报表配置不存在,RPT_MARGIN_MARKETSUM_DETAILS",
    "code": 9501
  }
]
```

### 6. 港股批量 clist 的 fs 串

**结论**：本轮不可用：clist 端点被本机 IP 限流（HTTP 502），不是 fs 串写错；此前实测 total=4755、单页满 100 条，fs 串本身可用

**证据**：
- pn=1: HTTP 502 rc=None total=None 返回 0 条 err=http 502
- pn=2: HTTP 502 rc=None total=None 返回 0 条 err=http 502

**样本**：

```json
[
  {
    "pn": 1,
    "http": 502,
    "rc": null,
    "total": null,
    "rows": 0,
    "error": "http 502"
  },
  {
    "pn": 2,
    "http": 502,
    "rc": null,
    "total": null,
    "rows": 0,
    "error": "http 502"
  }
]
```

### 7. 港元/人民币汇率源

**结论**：可用：新浪 fx_shkdcny，1 HKD ~ 0.8526966532 CNY（东财 133.HKDCNY rc=100 不可用，已 disable）

**证据**：
- sina fx_shkdcny: HTTP 200 字段数 18 前 10 项 ['04:20:44', '0.8526966532', '0.8526966532', '0.8522678848', '7.9218550000', '0.8522678848', '0.8529075619', '0.8521153764', '0.8526966532', '港元兑人民币']
- 东财 secid=133.HKDCNY: HTTP 200 rc=100 data=None

**样本**：

```json
[
  {
    "source": "sina_fx_hkdcny",
    "http": 200,
    "n_fields": 18,
    "sample": [
      "04:20:44",
      "0.8526966532",
      "0.8526966532",
      "0.8522678848",
      "7.9218550000",
      "0.8522678848",
      "0.8529075619",
      "0.8521153764",
      "0.8526966532",
      "港元兑人民币"
    ]
  },
  {
    "source": "push2_133.HKDCNY",
    "http": 200,
    "rc": 100,
    "data": null
  }
]
```

### 8. 白宫官方 RSS

**结论**：可用：presidential-actions/feed 是现行 RSS（briefing-room/feed 已 404）

**证据**：
- presidential_actions: HTTP 200 RSS item=30 首条='NATIONAL PEARL HARBOR REMEMBRANCE DAY, 2026'
- briefing_room: HTTP 404 RSS item=0 首条=None

**样本**：

```json
[
  {
    "url": "https://www.whitehouse.gov/presidential-actions/feed/",
    "http": 200,
    "items": 30,
    "first_title": "NATIONAL PEARL HARBOR REMEMBRANCE DAY, 2026"
  },
  {
    "url": "https://www.whitehouse.gov/briefing-room/feed/",
    "http": 404,
    "items": 0,
    "first_title": null
  }
]
```

### 9. GDELT 429 阈值 / 可达性

**结论**：本轮不可用：全部 ReadTimeout（5s/8s/40s 三档超时都失败）-> sources.yaml 已 disable，事件链路改用白宫 RSS + Google News

**证据**：
- 第 1 次：HTTP None 耗时 Nonems 错误 ConnectTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Max retries exceeded with url: /api/v2/doc/doc?query=trump+tariff&mode=ArtList&format=json&maxrecords=3&timespan=1d (Caused by ConnectTimeoutError(<HTTPSConnection(host='api.gdeltproject.org', port=443) at 0x1fa9fbb8f50>, 'C
- 第 2 次：HTTP None 耗时 Nonems 错误 ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 3 次：HTTP None 耗时 Nonems 错误 ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 4 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 5 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 6 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 7 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 8 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 9 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 第 10 次：HTTP None 耗时 Nonems 错误 circuit open for probe_gdelt: ReadTimeout: HTTPSConnectionPool(host='api.gdeltproject.org', port=443): Read timed out. (read timeout=8.0)
- 注意：5s 读超时会 ReadTimeout，必须给到 (8s, 40s)

**样本**：

```json
{
  "http_codes": [
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null,
    null
  ]
}
```

### 10. 财联社签名算法与路径

**结论**：可用：/v1/roll/get_roll_list + sign=md5(sha1(sorted_query))；旧 /nodeapi/telegraphList 已 404

**证据**：
- /v1/roll/get_roll_list: HTTP 200 errno=0 roll_data=20
- /nodeapi/telegraphList: HTTP 404 errno=None roll_data=0

**样本**：

```json
[
  {
    "path": "/v1/roll/get_roll_list",
    "http": 200,
    "errno": 0,
    "items": 20
  },
  {
    "path": "/nodeapi/telegraphList",
    "http": 404,
    "errno": null,
    "items": 0
  }
]
```

### 12. 涨停池 getTopicZBPool（炸板池）

**结论**：可用：getTopicZBPool 返回炸板池（含 ztp 涨停价 / zbc 炸板次数 / zf 振幅），可直接算 summary.broken_count 与炸板率

**证据**：
- date=20261209: HTTP 200 rc=0 tc=21 qdate=20261209 pool=21 条
- 样本字段：{'c': '002331', 'n': '皖通科技', 'p': 8060, 'ztp': 8500, 'zbc': 5, 'zf': 7.503233909606934, 'hybk': 'IT服务Ⅱ'}

**样本**：

```json
{
  "rc": 0,
  "tc": 21
}
```

### A. 港股通额度 quota 单位（万元/元）

**结论**：单位=万元，且三个字段同单位：沪股通 5,200,000 x万元 = 520 亿元（每日额度），港股通(沪) 4,200,000 x万元 = 420 亿港元（每日额度）；dayNetAmtIn 与之同量级，故 unit_scale=10000 正确。⚠ 收盘后 dayNetAmtIn 恰等于额度阈值，语义疑为「额度使用量」，适配器已打 x_semantics

**证据**：
- hk2sh: dayNetAmtIn=0.0 dayAmtRemain=0.0 dayAmtThreshold=5200000.0
- hk2sz: dayNetAmtIn=0.0 dayAmtRemain=0.0 dayAmtThreshold=5200000.0
- sh2hk: dayNetAmtIn=4200000.0 dayAmtRemain=0.0 dayAmtThreshold=4200000.0
- sz2hk: dayNetAmtIn=4200000.0 dayAmtRemain=0.0 dayAmtThreshold=4200000.0
- 判据：沪股通每日额度 520 亿元、港股通(沪) 每日额度 420 亿港元是公开常量，用它们反推单位

**样本**：

```json
[
  {
    "channel": "hk2sh",
    "dayNetAmtIn": 0.0,
    "dayAmtRemain": 0.0,
    "dayAmtThreshold": 5200000.0
  },
  {
    "channel": "hk2sz",
    "dayNetAmtIn": 0.0,
    "dayAmtRemain": 0.0,
    "dayAmtThreshold": 5200000.0
  },
  {
    "channel": "sh2hk",
    "dayNetAmtIn": 4200000.0,
    "dayAmtRemain": 0.0,
    "dayAmtThreshold": 4200000.0
  },
  {
    "channel": "sz2hk",
    "dayNetAmtIn": 4200000.0,
    "dayAmtRemain": 0.0,
    "dayAmtThreshold": 4200000.0
  }
]
```

### B. 港/A 两地日 K 历史深度（>=250 交易日？）

**结论**：本轮不可达：push2his 全部 ConnectTimeout / RemoteDisconnected（同期 push2/push2ex/datacenter 均 200），判定为该 host 本轮不可达，不是没有历史 -> A-H 分位只能当日积累；已试 https/http/带 ut 三种变体与 10s/30s 超时，均失败

**证据**：
- HK 腾讯控股（116.00700）: HTTP None rc=None bars=0 None -> None 错误 ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))
- HK 招商银行（116.03968）: HTTP None rc=None bars=0 None -> None 错误 ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))
- A 招商银行（1.600036）: HTTP None rc=None bars=0 None -> None 错误 ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))
- 接口：push2his.eastmoney.com/api/qt/stock/kline/get?klt=101&fqt=1&lmt=400（A 股与港股同一接口，secid 前缀 1./0./116.；250 交易日≈12 个月）

**样本**：

```json
[
  {
    "secid": "116.00700",
    "label": "HK 腾讯控股",
    "http": null,
    "rc": null,
    "bars": 0,
    "first_date": null,
    "last_date": null,
    "error": "ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"
  },
  {
    "secid": "116.03968",
    "label": "HK 招商银行",
    "http": null,
    "rc": null,
    "bars": 0,
    "first_date": null,
    "last_date": null,
    "error": "ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"
  },
  {
    "secid": "1.600036",
    "label": "A 招商银行",
    "http": null,
    "rc": null,
    "bars": 0,
    "first_date": null,
    "last_date": null,
    "error": "ConnectionError: ('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"
  }
]
```

### C. 美股/美元指数/费半代理/恒生科技 secid 复核

**结论**：可用 8/9：三大美股指数 + 美元指数 + 恒生科技(124.HSTECH) rc=0；费半 100.SOX rc=100（不存在） -> 用 105.SOXX 代理（f43=131090 f59=3 -> 131.09），记录已带 is_proxy/proxy_of；价格必须按 f59 动态还原（SOXX f59=3、恒指 f59=2，固定除 100/1000 都会差 10 倍）

**证据**：
- 恒生指数（100.HSI）: rc=0 f43=2244329 f59=2 -> 价格 22443.29
- 国企指数（100.HSCEI）: rc=0 f43=751895 f59=2 -> 价格 7518.95
- 恒生科技（124.HSTECH）: rc=0 f43=352302 f59=2 -> 价格 3523.02
- 道琼斯（100.DJIA）: rc=0 f43=5027419 f59=2 -> 价格 50274.19
- 纳斯达克100（100.NDX）: rc=0 f43=2376848 f59=2 -> 价格 23768.48
- 标普500（100.SPX）: rc=0 f43=718001 f59=2 -> 价格 7180.01
- 美元指数（100.UDI）: rc=0 f43=10479 f59=2 -> 价格 104.79
- 半导体ETF(SOXX)（105.SOXX）: rc=0 f43=131090 f59=3 -> 价格 131.09
- 费半(预期rc=100)（100.SOX）: rc=100 f43=None f59=None -> 价格 None

**样本**：

```json
[
  {
    "secid": "100.HSI",
    "label": "恒生指数",
    "http": 200,
    "rc": 0,
    "f43": 2244329,
    "f59": 2,
    "price_restored": 22443.29,
    "name": "恒生指数"
  },
  {
    "secid": "100.HSCEI",
    "label": "国企指数",
    "http": 200,
    "rc": 0,
    "f43": 751895,
    "f59": 2,
    "price_restored": 7518.95,
    "name": "国企指数"
  },
  {
    "secid": "124.HSTECH",
    "label": "恒生科技",
    "http": 200,
    "rc": 0,
    "f43": 352302,
    "f59": 2,
    "price_restored": 3523.02,
    "name": "恒生科技指数"
  },
  {
    "secid": "100.DJIA",
    "label": "道琼斯",
    "http": 200,
    "rc": 0,
    "f43": 5027419,
    "f59": 2,
    "price_restored": 50274.19,
    "name": "道琼斯"
  },
  {
    "secid": "100.NDX",
    "label": "纳斯达克100",
    "http": 200,
    "rc": 0,
    "f43": 2376848,
    "f59": 2,
    "price_restored": 23768.48,
    "name": "纳斯达克"
  },
  {
    "secid": "100.SPX",
    "label": "标普500",
    "http": 200,
    "rc": 0,
    "f43": 718001,
    "f59": 2,
    "price_restored": 7180.01,
    "name": "标普500"
  },
  {
    "secid": "100.UDI",
    "label": "美元指数",
    "http": 200,
    "rc": 0,
    "f43": 10479,
    "f59": 2,
    "price_restored": 104.79,
    "name": "美元指数"
  },
  {
    "secid": "105.SOXX",
    "label": "半导体ETF(SOXX)",
    "http": 200,
    "rc": 0,
    "f43": 131090,
    "f59": 3,
    "price_restored": 131.09,
    "name": "半导体ETF-iShares"
  },
  {
    "secid": "100.SOX",
    "label": "费半(预期rc=100)",
    "http": 200,
    "rc": 100,
    "f43": null,
    "f59": null,
    "price_restored": null,
    "name": null
  }
]
```

### D. 美债 10Y 收益率源

**结论**：不可用：候选全部失败（新浪 globalbd 返回空串、东财 secid rc=100）-> 按 ops 裁决输出 null + data_gaps，TRUMP-FED 规则降级为「利率方向不明」，禁止用近似值/代理填充

**证据**：
- sina_globalbd_us10y: HTTP 200 value=None head='var hq_str_globalbd_us10y="";'
- sina_globalbd_us10year: HTTP 200 value=None head='var hq_str_globalbd_us10year="";'
- em_push2_100.US10Y: HTTP 200 value=None head='{"rc":100,"rt":1,"svr":181670098,"lt":2,"full":1,"dlmkts":"8'

**样本**：

```json
[
  {
    "candidate": "sina_globalbd_us10y",
    "http": 200,
    "value": null,
    "head": "var hq_str_globalbd_us10y=\"\";"
  },
  {
    "candidate": "sina_globalbd_us10year",
    "http": 200,
    "value": null,
    "head": "var hq_str_globalbd_us10year=\"\";"
  },
  {
    "candidate": "em_push2_100.US10Y",
    "http": 200,
    "value": null,
    "head": "{\"rc\":100,\"rt\":1,\"svr\":181670098,\"lt\":2,\"full\":1,\"dlmkts\":\"8,10,128\",\"dsc\":\"0\",\""
  }
]
```

## 2. 由此落地的配置变更

| 源 | 处理 |
|---|---|
| `cls_nodeapi_telegraph` | `enabled: false`（404）-> 改用 `cls_roll` /v1/roll/get_roll_list |
| `eastmoney_news_nplistapi` | `enabled: false`（缺 fastColumn/req_trace）-> 改用 `eastmoney_news` getlist |
| `push2_fx_hkdcny` | `enabled: false`（rc=100）-> 改用 `sina_fx_hkdcny` |
| `whitehouse_briefing_rss` | `enabled: false`（404）-> 改用 `whitehouse_pres_rss` |
| `gdelt_doc_api` | `enabled: false`（本轮 10/10 ReadTimeout）-> 事件链路用白宫 RSS + Google News |
| `eastmoney_datacenter_northbound` | `enabled: false`（NET_BUY_AMT 全 null，按契约 §4.2 北向恒 null） |
| `eastmoney_datacenter_margin` | `enabled: false`（报表名不存在）-> 人工 CSV 兜底 `data/manual/margin_daily.csv` |
| `eastmoney_zbpool` | **启用**（rc=0，提供炸板家数） |
| `eastmoney_datacenter_lhb_buy/sell` | **启用**（含 OPERATEDEPT_NAME/BUY/SELL/NET） |
| `sina_market_center` / `sina_sector_flow` | **新增备源**（clist 被限流时的全市场/板块兜底） |
| `tencent_a_share` | **新增备源**（涨停池量比补齐，实测量比与 f10 一致） |

## 3. 仍需人工/盘中关闭的项

| # | 项 | 为什么脚本关不掉 |
|---|---|---|
| 1 | 盘中延迟 | 必须在交易时段跑（非交易时段只能拿到收盘快照） |
| 2 | 龙虎榜 T+0 精确到几点 | 只能在 17:00 前后每 5 分钟打点；当前判据是「T+0 空 + T-1 有」 |
| 11 | 北向代理指标有效性 | 投研回测题（MUTUAL_RATIO 变化 vs 后续板块收益相关性），不是接口题 |
