# YF 智能财经百晓生 · 爬虫运维手册（Crawler Runbook）

| 项 | 值 |
|---|---|
| 文档版本 | v1.0（T31 交付物） |
| 适用对象 | ops（值班）、dev（改源）、投研（判读「为什么这块数据是空的」） |
| 覆盖范围 | `yf\crawl\`（t28 底座）、`config\crawl.yaml` 的 9 个 target + `crawl_target()` 缺口适配器（t29，无独立 gaps 模块）、`yf\crawl\events_crawl.py` 事件流（t30）、`config\crawl.yaml` + `config\events_sources.yaml` |
| 上游 | `docs\crawler-selection.md`（选型结论）、`docs\crawl-layer.md`（模块语义）、`docs\event-crawl.md`、`docs\series-source.md` §11 |
| 一句话 | **这份手册只回答两件事：出问题时先看什么；什么情况下必须停抓。** |

> 关于技能：任务要求用 `skill('diagram-design')` 画运维流程与熔断状态机图。本会话的技能目录里**没有** `diagram-design`（目录在会话中途被替换过），因此 §8 的熔断状态机用 **Mermaid 源码**给（结构与配色沿用项目既有 `docs\diagrams\*.mmd` 的写法），不额外引用该技能。

---

## 0. 三条铁律

1. **robots 禁止的路径不抓。** 新浪 `hq.sinajs.cn/list`（robots 明确禁止）、路透政策页（robots 限制 + 403/JS 挑战）都已按此纪律放弃，代码与配置层留痕，不用「换 UA 试试」绕过。
2. **抓不到就是抓不到。** 拿不到的数据一律写进 `data_gaps` 或 `schema` 的 `x_semantics`，**不用近似值、不用 0 填充**。典型：港股第二源、两融金额单位、北向净买入。
3. **停抓比抓错安全。** 任何一次「页面结构变了还硬解析」的产出，都会以错误数字的形式进入报告，比没有数据危险得多。§3 每个场景都给了硬性停抓条件。

---

## 1. 运行拓扑

```
config\crawl.yaml        目标 → 源 → 选择器（render 决定要不要开浏览器）
config\events_sources.yaml  事件源（官方 3 + 媒体 2，路透 enabled=false）
        │
        ├── yf\crawl\session.py   浏览器池（headless chromium，2 并发上限）
        ├── yf\crawl\throttle.py  按域令牌桶 + robots 24h 缓存 + 域名熔断
        ├── yf\crawl\fetch.py     三级取数：http → playwright → （失败即 gap）
        ├── yf\crawl\clean.py     HTML → Markdown（表格/文章两套启发式）
        ├── yf\crawl\bridge.py    出 t3 同构信封（11 核心字段 + x_ 前缀）
        └── yf\crawl\events_crawl.py  事件流：列表 → 条目 → 正文 → news_stream
        │
        ├── scripts\crawl_check.py   健康检查（--json / --target / --offline）
        └── data\cache\crawl\        原始响应与解析缓存（供复算）
```

**健康检查的唯一入口**：

```powershell
python scripts\crawl_check.py                 # 全量探测
python scripts\crawl_check.py --json          # 机器可读（首字节必须是 0x7b，不是 BOM）
python scripts\crawl_check.py --target us10y  # 单目标
python scripts\crawl_check.py --offline       # 只读缓存，不打外网
```

---

## 2. 域名清单表

> 限速与熔断的**代码事实**在 `yf\crawl\throttle.py`（`TokenBucket` 容量 1、按 interval 补充）+ `config\crawl.yaml` 的 `defaults`：`robots_ttl_sec=86400`、`breaker_threshold=5`、`breaker_cooldown_sec=600`、`page_timeout_ms=20000`、`total_timeout_ms=45000`、`retries=2`、`max_concurrency=2`。下表「限速」列取自 t28/t29/t30 的实测配置与报告。

| 域名 | 用途 | 限速 | 渲染（playwright） | robots 状态 | 熔断 | 备用源 |
|---|---|---|---|---|---|---|
| `q.10jqka.com.cn` | 同花顺行情中心（20 行/页） | **3s** | 是（`render=true`） | 允许 | 5 次 5xx/403 → 冷却 600s | 无（东财行情中心渲染不出表，见下行） |
| `quote.eastmoney.com` | 东财行情中心（A/港股） | **3s** | 是 | 允许 | 同上 | **无**——实测 DOM 无 `#table_wrapper-table`，数据走被限流的 push2，A/港股都不可用 |
| `news.10jqka.com.cn` | 同花顺资讯渲染 | **2s** | 是 | 允许 | 同上 | `finance.sina.com.cn` |
| `finance.sina.com.cn` | 新浪财经滚动 | **1s** | 否（http） | 允许 | 同上 | 同花顺资讯 |
| `www.cnbc.com` | 美债 10Y 报价 | 默认 **2s** | 是（`.QuoteStrip-lastPrice`） | 允许 | 同上 | **无第二源**（另 5 个接口全 rc=100） |
| `web.ifzq.gtimg.cn` | 腾讯 1min 分时 / 港股日线 | 默认 **2s** | 否（http） | 允许 | 同上 | 分时无备源；港股日线备源见下 |
| `quotes.sina.cn` | 新浪 A 股日线（`scale=240`） | 默认 **2s** | 否（http） | 允许 | 同上 | 腾讯 `kline`（t3 既有 5min） |
| `hq.sinajs.cn` | 新浪港股实时快照 | — | 否 | **禁止 `/list`** | — | **按纪律不抓**（t29 结论） |
| `www.aastocks.com` | 港股报价页 | 默认 **2s** | 是 | 允许 | 同上 | 个股报价由 JS 组件注入，**未攻克**；只取到 11 条指数条 |
| `vip.stock.finance.sina.com.cn` | 新浪两融明细 | 默认 **2s** | 否（http） | 允许 | 同上 | 无（东财三报表名均 9501） |
| `datacenter-web.eastmoney.com` | 龙虎榜主表 + 席位明细 | 默认 **2s** | 否（http） | 允许 | 同上 | 龙虎榜主表有同花顺 HTML（t3），席位明细**无备源** |
| `www.whitehouse.gov` | 白宫简报室 | **3s**（`rate_sec`） | 否 | 允许 | 同上 | Google News RSS |
| `ustr.gov` | USTR 新闻稿 | **3s** | 否 | 允许 | 同上 | 白宫 / 联邦公报 |
| `www.federalregister.gov` | 联邦公报总统文件 | **3s** | 否 | 允许 | 同上 | 白宫 / USTR |
| `www.cls.cn` | 财联社电报 | **3s** | 是（JS 渲染） | 允许 | 同上 | 东财快讯 / 新浪 7×24（t3 既有） |
| `www.reuters.com` | 路透政策页 | — | — | **禁止 + 403/JS 挑战** | — | **配置层关闭**（`enabled=false` + `disabled_reason`） |
| `api.gdeltproject.org` | GDELT | — | 否 | 允许 | **另有 429 冷却**：连续 2 次 429 → 冷却 30 分钟（`events.py::_gdelt_note_429`） | 已降为**末位备源** |

**读法**：先看「渲染=是」的六个域名——它们才是浏览器池的负载来源；再看「robots=禁止」的两个——它们永远不会出数，不要浪费时间排查。

---

## 3. 故障处置四场景

每个场景三段：**先看什么 → 先动什么 → 什么情况下必须停抓**。三段必须按顺序走，跳过「先看什么」直接改代码是本项目最常见的返工来源。

### 3.1 场景一：Playwright 返回挑战页（Cloudflare / JS 验证 / 空白壳）

| 阶段 | 动作 |
|---|---|
| **先看什么** | ① `data\cache\crawl\{target}\` 里最新一次响应的大小与首 200 字节：壳页通常 <30KB 且含 `challenge`/`cf-`/`Just a moment`；② `crawl_check --target X` 的 `rows=0` 且 `ms` 明显偏小（<2s，说明没等到内容）；③ 页面 `title` 是否变成 `Attention Required` / `Access denied` |
| **先动什么** | ① 加长 `extra_wait_ms` 或换 `wait_selector`（等真实容器出现，而不是等 `load`）；② 降低该域 interval 到 ≥5s 重试一次；③ 若该站有官方 RSS/JSON（如白宫 RSS、联邦公报 API），**优先换官方源**，不要跟挑战页硬碰 |
| **必须停抓** | ① 连续 **3 次**抓到的都是壳页（同一 UA、同一间隔）；② 响应中出现人机验证/登录要求；③ 站点 `robots` 或条款明确禁止自动化访问。**满足任一即把该源 `enabled=false` 并写 `disabled_reason`**，转入人工/官方源替代——路透页与新浪 `hq.sinajs.cn/list` 就是按这条停的 |

### 3.2 场景二：chromium 僵死 / 内存持续上涨

| 阶段 | 动作 |
|---|---|
| **先看什么** | ① 进程盘点：`Get-Process chrome,chromium -ErrorAction SilentlyContinue \| Measure-Object WorkingSet64 -Sum`；② 僵尸过滤（只看爬虫拉起的）：命令行含 `playwright` / `remote-debugging-pipe` / `--headless` / `ms-playwright` 的 `chrome.exe` 数量——**正常应为 0**（t28 实测 0；剩下的 PID 10128 是用户自己的 Chrome，别杀）；③ `crawl_check` 连续两次耗时 >20s 或直接超时；④ 机器可用内存 <1GB |
| **先动什么** | ① `pool.close()` / `close_pool()`（模块已挂 `atexit`，异常退出也会收）；② 手工兜底：按上面的命令行特征过滤后 `Stop-Process`，**先确认 user-data-dir 是 `ms-playwright` 才杀**；③ 把 `max_concurrency` 从 2 降到 1，`total_timeout_ms` 从 45000 降到 30000 再试一轮 |
| **必须停抓** | ① 杀干净后仍连续 **2 次**出现「进程数 >0 且 CPU>50% 空转」；② 单次采集内存峰值 >2GB（说明页面在跑无限滚动的脚本）；③ 机器可用内存 <500MB。**满足任一即停掉 `render=true` 的六个域名**（`q.10jqka` / `quote.eastmoney` / `news.10jqka` / `cnbc` / `aastocks` / `cls`），保留 http 通道继续跑，并在 run-log 记 `crawl_render_paused=true` |

### 3.3 场景三：目标站 403 / 429

| 阶段 | 动作 |
|---|---|
| **先看什么** | ① 状态码分布：`crawl_check --json` 的 `http_status`；② 是否同一 IP 刚跑过 `collect_check`（t3 的 push2 限流会连带影响同域）；③ `Retry-After` 头；④ 熔断计数：`throttle.DomainBreaker` 的连续失败次数是否已到 5 |
| **先动什么** | ① 立刻停该域 **10 分钟**（`breaker_cooldown_sec=600` 会自动做，别手工重试去覆盖冷却）；② 提高 interval（3s → 8s）；③ 切换 §2 表里的备用源；④ GDELT 走专门的 429 冷却：连续 2 次 → 30 分钟，**不要**用重试绕过 |
| **必须停抓** | ① 该域 **24 小时内累计 429 ≥10 次**；② 出现 `403` 且伴随「禁止自动化」措辞；③ 同一域连续 **5 次**失败（= 熔断阈值），此时熔断器已开，**人工不得强制恢复**，必须等冷却结束。停抓期间该 kind 全部走 t3 的 http 备源或 fixture，并在 `data_gaps` 标注 |

### 3.4 场景四：页面结构改版 → 选择器失效

| 阶段 | 动作 |
|---|---|
| **先看什么** | ① `rows=0` 但 HTTP 200 **且响应体明显变大/变小**（结构变了，不是没数据）；② `clean.py` 产出的 `md_chars` 骤降（例如从 4446 掉到 <300）；③ 选中的容器是不是被「小组件」截胡——t28 踩过：148 字的小组件把正文挤掉，解法是 `chars**0.85 / tags**0.6` + 链接密度惩罚 + 字数下限；④ 噪声正则是否误删正表——t28 踩过：`pager` 正则把 `m-pager-table` 整张行情表删了，解法是加内容否决词 |
| **先动什么** | ① 拿 `data\cache\crawl\{target}\` 里最新的 HTML 离线复跑解析（**不要联网重抓来调选择器**）；② 改 `config\crawl.yaml` 的选择器（`row_selector` / `fields` / `main_selectors`），改一个跑一次 `crawl_check --offline`；③ 加 `text_pattern`（如 USTR 的 `(20\d\d-\d\d-\d\d)`）辅助过滤 |
| **必须停抓** | ① 离线复跑仍 `rows=0`，且**连续 2 个交易日**都如此；② 解析出的字段缺失率 >30%（例如 20 行里 7 行没有价格）——这类「半对」的数据比空更危险；③ 页面改成 JS 注入且无法用 `wait_selector` 稳定等到。**满足任一即停抓该源**，`enabled=false` + 写 `disabled_reason`，并登记到 `docs\data-sources.md` 的待验证清单 |

---

## 4. 定时任务与采集频率

| 类别 | 源 | 频率 | 说明 |
|---|---|---|---|
| **官方源**（白宫 / USTR / 联邦公报） | `whitehouse_briefing` / `ustr_press` / `federal_register` | **15 分钟** | 单次 `per_run_limit=6`；官方源更新慢，抓太勤没收益 |
| **媒体源**（财联社 / 东财快讯 / 新浪 7×24） | `cls_telegraph` / t3 news | **5 分钟** | 财联社 JS 渲染且当前 0 条（记 gap，不对抗） |
| **事件流合并** | `events_crawl` 全链 | 随媒体源（5 分钟） | 列表 → 条目 → 正文；URL/标题去重；t30 实测联合跑 40 条、official 7 |
| **行情日内** | `ths_quote_center` / `tencent_minute_1min` / 港股快照 | **5 分钟**（09:30—15:00） | 1min 分时不插值，盘中点数 = 已交易分钟数 |
| **历史与低频** | A-H 历史（腾讯 hkfqkline / 新浪 scale=240）、两融明细、龙虎榜席位明细 | **每日一次**（收盘后 17:00—18:30 窗口） | 龙虎榜用 `date_offset_days=-1` 取 T-1 |
| **备源巡检** | `crawl_check` 全量 | 每日 01:00 | 只探测不采集，结果进 `run-log` |

**调度位置**：`scripts\schedule.ps1`（13 个任务，`-DryRun` 可预览）。**改频率只改这个文件**，不要在代码里加 `sleep`。

---

## 5. 原始响应留存、清理与磁盘水位

| 项 | 策略 |
|---|---|
| 留存格式 | 原始响应按 **gzip** 落 `data\cache\crawl\{target}\{yyyyMMddHHmmss}.html.gz`（与 t3 `data\raw` 同一策略） |
| 留存期 | **90 天**（复算窗口：覆盖一个季度的回测回溯） |
| 清理 | 每日 01:10 跑一次清理：删除 `mtime > 90 天` 的 gz；**只删缓存，不删 `data\std` / `data\bt` / `output`** |
| 解析产物 | `data\cache\crawl\*.json`（解析后的行）保留 **30 天**，供「不联网复跑解析」用 |
| 磁盘水位 | 三级告警：**<20GB 黄**（清 90 天外的 gz）／**<10GB 橙**（清 30 天外的解析 JSON，并把留存期临时降到 30 天）／**<5GB 红**（暂停所有 `render=true` 采集，只保留 http 与 fixture，发告警） |
| 单次体积参考 | `quote` 全量 HTML 约 300—600KB/次；事件列表页 50—200KB/次。按每日 200 次抓取估算 ≈ 60—120MB/日（压缩后 ≈ 15—30MB/日），90 天 ≈ 1.4—2.7GB |

---

## 6. 新增一个爬虫源的 6 步检查清单

1. **robots 与条款**：`https://{domain}/robots.txt` 拉到本地看一眼；禁止即放弃（写进 `disabled_reason`，不试绕过）。
2. **取数方式**：先 `curl`/`requests` 拿静态 HTML；**有数据就不开浏览器**。只有确认「静态 HTML 里没有目标内容」才把 `render` 设为 `true`，并给出 `wait_selector`。
3. **选择器与字段**：在 `config\crawl.yaml` 里写 `row_selector` + `fields`（每字段一个 CSS/XPath + 可选 `text_pattern`）；**先离线跑通再联网**。
4. **出信封**：确认 `bridge.py` 能映射到 t3 的 11 个核心字段（`code/name/price/change_pct/...`），多余的放 `x_` 前缀；`stale` 默认 `True`，等第一次成功再置 `False`。
5. **限速与降级**：在 `defaults.per_domain_interval` 里给该域设间隔（默认 2s，资讯类 ≥3s）；写明备用源；若没有备用源，在 `docs\data-sources.md` 标注「单源」。
6. **登记与回归**：把源写进 `docs\data-sources.md` 全量源表（标 `kind`）、跑一次 `crawl_check --target X`、把实测（状态码 + 条数 + 耗时）写进 `docs\crawl-layer.md` §6 的实测表。**没有实测记录的源不算接入完成。**

---

## 7. 何时该换架构（Scrapy 迁移触发条件）

抄自 `docs\crawler-selection.md` §3.3，**原样保留**，因为它是「不许拍脑袋换框架」的唯一依据：

> 出现以下**任一**即迁移到 Scrapy / Scrapy-Redis：
> 1. 需要采集的源 **> 30 个**，或单轮请求 **> 5000**；
> 2. 需要**多机分布式**或 **7×24 常驻**；
> 3. 需要**中间件级去重 / 断点续爬 / 分布式队列**。

**当前现状（2026-12-10）**：源 19 个（爬虫 14 + 事件 5），单轮请求 <200，单机日内 4—6 次 → **三条都不满足，维持自研底座**。

**迁移成本可控的原因**：`yf\crawl\` 已按「取数—清洗—信封」三段分离，换 Scrapy 只需替换取数段（`fetch.py`），清洗与 bridge 不动。

---

## 8. 熔断状态机

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Closed
    Closed --> Closed: 成功 / 4xx 非 403 429
    Closed --> Closed: 失败但连续失败数 < 5
    Closed --> Open: 连续失败达 5 次（5xx 或 403 429）
    Open --> HalfOpen: 冷却 600s 结束
    HalfOpen --> Closed: 试探请求成功
    HalfOpen --> Open: 试探请求失败（重新计 600s）
    Open --> Open: 冷却期内任何请求被拒
```

| 状态 | 行为 | 运维动作 |
|---|---|---|
| `Closed` | 正常放行，按域名令牌桶限速 | 无需动作 |
| `Open` | **拒绝该域所有请求**，直接走备用源 | **人工不得强制恢复**；等冷却（600s） |
| `HalfOpen` | 放行 1 个试探请求 | 看这次结果：成功回 `Closed`，失败回 `Open` |

**GDELT 是唯一的例外**：它不走 600s 熔断，走专门的 **429 冷却 30 分钟**（`events.py::_gdelt_note_429`，连续 2 次 429 触发），且它已被降为末位备源。

**多进程注意**：熔断与限速是**单机内存态**。一旦上多进程/多机，必须换成 Redis 共享状态，否则每个进程各算各的，等于把限速放大 N 倍——这也是 §7 迁移条件 2 的一部分。

---

## 9. 变更记录

| 日期 | 变更 | 依据 |
|---|---|---|
| 2026-12-10 | 首版：域名表 18 行、四场景、频率表、留存策略、6 步清单、Scrapy 触发条件、熔断状态机 | t28（底座）· t29（缺口补源）· t30（事件流）实测 + `config\crawl.yaml` / `config\events_sources.yaml` |
