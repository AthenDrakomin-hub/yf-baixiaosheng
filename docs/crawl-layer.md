# 爬虫底座（t28）

| 项 | 值 |
|---|---|
| 代码 | `yf\crawl\{__init__,session,fetch,clean,throttle,bridge}.py` |
| 配置 | `config\crawl.yaml`（逐源域名/限速/是否渲染/选择器/备用源） |
| CLI | `scripts\crawl_check.py` |
| 运行时依赖 | `requests` / `playwright` / `beautifulsoup4` / `lxml`（均已在本机；**不装 crawl4ai、不装 scrapy**） |
| 浏览器 | Playwright chromium（captain 已装 `chromium-1208`；本机也有 Chrome/Edge，池子会自动退到 `channel=chrome/msedge`） |

## 1. 它解决什么

t3 的采集层是「HTTP 接口直连」，遇到三类源就没办法：
接口被限流（东财 clist / push2his）、数据只在前端渲染（美债 10Y、行情中心表格）、
源站改版没有 API（新闻列表页）。这一层补的就是这三类：**能 HTTP 就 HTTP，HTTP 拿不到才渲染**。

## 2. 三级取数语义（`fetch.py`）

```
0. 新鲜缓存（TTL 内，默认 900s）  → x_fetch_path="cache"
1. HTTP(requests)                → x_fetch_path="http"
2. Playwright 渲染                → x_fetch_path="playwright"
3. 过期缓存 / fixture             → x_fetch_path="cache_stale" / "fixture"
   全失败                          → x_fetch_path="none" + x_data_gaps（不返回空壳对象）
```

**为什么 0 在 1 前面**：任务书写的顺序是「HTTP → Playwright → 缓存」，照抄的话缓存只在全失败时才用，
「同一页第 3 次命中缓存」永远不可能发生（验收 C 就过不了）。冷启动仍然是 HTTP→渲染→兜底，
只是**成功的抓取会被记住**。要拿最新数据用 `force_refresh=True`（CLI `--force`）。

空壳页判定：`_looks_like_shell()` 用「HTML 总长 / script 占比 / 是否有 `#app`/`#root`/`__NEXT`」三条件判定，
命中则跳过 HTTP 直接渲染——东财、雪球这类 SPA 就是靠这个自动切到渲染路径的。

## 3. 浏览器池（`session.py`）

| 参数 | 值 | 说明 |
|---|---|---|
| 并发上限 | 2 | 信号量卡住；再多就是自己打自己 |
| 页级超时 | 20s | `page_timeout_ms` |
| 整体超时 | 45s | 含启动、重试、等待选择器 |
| 重试 | 2 次，指数退避 0.5/1/2s | 只对渲染失败重试 |
| 拦截资源 | image / media / font | 用 `page.route` 拦，省带宽也省渲染时间 |
| 上下文 | 每请求新建 context | 隔离 cookie/localStorage，且用完即关 |
| UA / 视口 | 真实 Chrome UA、1440×900、`locale=zh-CN`、`timezone=Asia/Shanghai` | |
| 关停 | `pool.close()` + `atexit` + `__del__` 三处兜底 | Windows 上僵尸 chrome 会吃掉几百 MB |

实测单页渲染成本：同花顺行情中心 6.5—8.0s，同花顺新闻 5.2—6.6s，东财行情中心 22s 后仍拿不到表（见 §6）。
所以配置里**逐源显式写 `render: true|false`**：港股快照、腾讯分时、新闻列表这类 HTTP 能拿到的，一律 `false`。

## 4. 限速 / robots / 熔断（`throttle.py`）

| 机制 | 参数 | 行为 |
|---|---|---|
| 域名令牌桶 | `default_interval_sec: 2.0`，逐域名可覆盖（行情中心 3s、新闻 1s） | 阻塞到可以发下一次，返回实际等待秒数 |
| robots.txt | `respect_robots: true`，`robots_ttl_sec: 86400` | 按 UA 判 `can_fetch`；403 的 robots 按「禁止」处理；拿不到 robots 按允许并记原因 |
| 熔断 | 连续 5 次 5xx/403 → 冷却 600s | 冷却期内 `gate()` 直接短路，不发请求 |

## 5. HTML→Markdown（`clean.py`）

自研约 220 行，做法与 Crawl4AI 的「先抽正文再转换」一致：
去噪（script/style/nav/footer/aside/form + class/id 命中 `nav|footer|sidebar|comment|ad|share|related|cookie|breadcrumb|pager`）→
选正文根 → 保留标题层级/列表/表格/引用/代码块 →
输出 `{md, title, published_at, lang, text_len, x_root}`。

选正文根分两条路：
* **表格型**（行情中心/榜单）：正文就是表。取行数最多的表，往上找一层容器 —— 实测同花顺行情页
  `text_len=1454 / md_chars=4446`，20 行表格 + 表头（序号/代码/名称/现价/涨跌幅/涨跌…）完整保留；
* **文章/列表型**：密度分最高的容器，字数须 ≥ 最优候选的 30%；
* 都不满意时用 `main_selector` 钉死容器（逐源可配），比继续调启发式可预期。

两个踩过的坑（写在这里免得后人再踩）：
1. 初版打分用 `字数 ÷ (标签数+1)`，结果「上涨：3934只 / 下跌：1303只」这种 148 字小组件分数最高，
   抽出来只剩一行字 → 改为 `chars**0.85 / tags**0.6` + 链接密度惩罚 + 字数下限 100；
2. 噪声正则里的 `pager` 把同花顺的行情表类名 `m-pager-table`（分页表格组件）整块删掉了，
   表格消失、正文退化成小组件 → 加**内容否决词**（class 含 `table/content/article/main/list/data/quote/...` 时不判噪声）。

`published_at` 只认 meta/time 里的**绝对时间串**，不做相对时间换算（"5 Hours Ago" 这类就是拿不到）；
实测新浪文章页能拿到 `2026-12-10T09:33:52+08:00`。

## 6. 逐源实测（2026-12-10 09:5x—10:0x，本机）

| target | 源 | 路径 | 耗时 | 行数 | 结论 |
|---|---|---|---|---|---|
| quote | `ths_quote_center` | **playwright** | 6.5—8.0s | **20** | 可用；标准 `<table>`，前 6 列已映射（序号/代码/名称/现价/涨跌幅/涨跌额），后 9 列带「亿/万」未逐列对表头，先放 `x_cells` |
| quote | `em_quote_center_a` | playwright | 22.2s | **0** | **不可用**：渲染 22s 后 DOM 里仍无 `#table_wrapper-table`，表格数据由前端从 push2 拉（本机被限流）。留作备源记录，失败如实记 gap |
| news | `sina_roll_finance` | **http** | 163—172ms | **191** | 可用；列表页改版，按 `href` 特征取链接（原 `#listZone` 容器已不存在） |
| news | `ths_news_render` | **playwright** | 5.2—6.6s | **50—51** | 可用；第二路渲染源 |
| us10y | `cnbc_us10y` | playwright | — | — | 选择器 `.QuoteStrip-lastPrice`（captain 实测 "4.949%"）；`<time>` 是相对时间不能当 `data_as_of` |

**验收 A 的两条渲染源**：`ths_quote_center`（20 行）+ `ths_news_render`（50 行），都是真渲染、真出数。

## 7. 信封桥接（`bridge.py`）

爬虫结果必须与 `yf.collectors` 同构，下游 `yf.engine.context` 才能零改动消费：

```json
{"schema_version":"1.0.0","entity":"quote","zone":"a_share","trade_date":"2026-12-10",
 "batch_id":"20261210-quote-crawl-01","data_as_of":"...","produced_at":"...","stale":true,
 "source":{"name":"ths_quote_center","endpoint":"http://q.10jqka.com.cn/","fallback_used":true,
           "http_status":200,"latency_ms":8017},
 "count":20,"records":[...],
 "x_fetch_path":"playwright","x_crawl":true,"x_parse":{"rows":20,"fields_missing":[]},
 "x_data_gaps":[...]}
```

* `stale` 默认 **true**：爬来的都是页面快照，别当实时行情；
* 爬虫特有信息全部放 `x_` 前缀（`x_fetch_path` / `x_parse` / `x_data_gaps`），下游不用关心数据怎么来的；
* 抓到页面但解析 0 行 → 视为**失败**并记 `crawl.{target}.parse` gap。否则下游会以为「今天真的没有数据」。

## 8. 如何新增一个爬虫源

1. 在 `config\crawl.yaml` 的对应 target 下加一条 source：`name` / `url` / **`render: true|false`** / `wait_selector` / `row_selector` / `fields`（或 `mode_parse: links` + `link_selector`）；
2. 先跑 `python scripts\crawl_check.py --targets <target> --dump` 把 HTML 落到 `data\cache\crawl\dump\`，用真实 DOM 校选择器（别凭记忆写）；
3. `--md` 看正文抽取质量；`--force` 跳过缓存验证真实路径；
4. 选择器稳定后再接进 `run_day`（把 `crawl_target()` 返回的 `envelope` 当普通信封用）。

## 9. 已知限制

| 限制 | 现状 | 影响 |
|---|---|---|
| 分页只取第一页 | 同花顺行情 20 行/页、东财 0 行 | 全市场 5000+ 标的仍需 HTTP 源（t3 的新浪行情中心） |
| 东财行情中心渲染不出表 | 22s 后 0 行 | A 股/港股均不可用；港股仍只有 t3 的腾讯 HTTP 源 |
| CNBC `<time>` 是相对时间 | 只能记抓取时刻 + `x_time_source` | 10Y 的时间戳不精确，需在 data_gaps 说明 |
| 单机内存态限速/熔断 | 进程重启即清空 | 多进程并发时需换 Redis（规模化演进见 §10） |
| 无登录态 | 明确不伪造 | 付费墙/登录后页面一律拿不到，属预期 |
| robots 不可读时按允许 | 记 `reason` | 灰色地带的选择：宁可记清楚，也不静默放弃 |

## 10. 规模化演进路径（现在不做）

* **调度**：把 `crawl_target` 换成一个 Scrapy spider，item pipeline 复用 `bridge.to_envelope`；Scrapy 的
  `DOWNLOAD_DELAY` / `AUTOTHROTTLE` / `RETRY_TIMES` 与现有 throttle 参数一一对应，迁移成本主要在选择器。
* **分布式**：限速与熔断状态搬到 Redis（令牌桶用 `INCR + EXPIRE`，熔断用带 TTL 的 key），浏览器池换
  Playwright server 模式或 browserless。
* **正文抽取**：若页面结构差异大到维护不过来，再考虑 Crawl4AI（现在 200 行自研够用，且不引入 20+ 依赖）。
