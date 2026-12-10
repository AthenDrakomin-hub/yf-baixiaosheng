# 爬虫技术选型：Crawl4AI / Scrapy / Crawlee / Playwright

- 决策人：captain
- 决策时间：2026-12-10（Asia/Shanghai）
- 适用版本：`yf-finance-hub` v1.0.x
- 结论一句话：**Playwright 作底座（渲染/反爬），Scrapy 作为规模化演进路径（不现在引入），Crawl4AI 的「HTML→干净 Markdown」自研轻量实现（不装库），Crawlee 不引入。**

---

## 1. 四个项目的本来面目

| 项目 | 核心定位 | 真正的杀手锏 | 在本项目里的处境 |
|---|---|---|---|
| **Crawl4AI** | 面向 LLM/RAG 的抓取器 | 把复杂页面洗成干净 Markdown，直接可喂模型；异步 + 无头浏览器 + 内置反爬策略 | 我们**只需要它的清洗能力**，而清洗本身 60—100 行可自研；装它等于为一个函数引入一整套运行时（含浏览器依赖） |
| **Scrapy** | 工程化/分布式爬虫框架 | 成熟异步调度、中间件生态、`scrapy-redis` 可做千万级集群；长期运行稳定 | 我们是**日内 4—6 次、每次几十个请求**的量级，用不上调度框架；但它是将来做「全市场公告/研报/舆情」时的正确演进方向 |
| **Crawlee** | Apify 出品的现代浏览器爬虫 | 深度整合 Playwright/Puppeteer，自带指纹伪装、代理轮换、自动重试 | 能力与 Playwright 高度重叠；Node 版成熟、Python 版生态弱于 Scrapy；本项目 Node 只用于截图工具，不引入第二套爬虫运行时 |
| **Playwright** | 浏览器自动化底座 | 真浏览器渲染、拦截路由、可注入脚本、能处理 SPA/加密接口/复杂交互 | **唯一现在就非它不可的**：东财 clist 系 502、港股分时、CNBC 报价页都需要真渲染或真会话 |

---

## 2. 评分矩阵（1—5，5 最好；权重按本项目实际需求）

| 维度 | 权重 | Crawl4AI | Scrapy | Crawlee | Playwright |
|---|---|---|---|---|---|
| 动态渲染 / SPA 能力 | 25% | 4 | 1 | 5 | **5** |
| 反爬与指纹 | 20% | 3 | 2 | **5** | 4 |
| 结构化产出（字段可预期） | 15% | 2 | **5** | 3 | 2 |
| 调度/规模化 | 15% | 2 | **5** | 3 | 1 |
| 依赖重量与离线友好 | 15% | 1 | 4 | 2 | 3 |
| 与现有 Python/信封链路契合 | 10% | 3 | 4 | 2 | **4** |
| **加权得分** | | 2.85 | 3.15 | 3.45 | **3.70** |

> 说明：Crawlee 分数不低，但它的优势项（指纹/代理）我们当前用不到——目标站没有 Cloudflare 级防护，实测 `aastocks.com`、`cnbc.com`、`whitehouse.gov`、`ustr.gov` 均直接 200。为一个用不上的能力引入 Node 运行时，属于负收益。

---

## 3. 决策与理由

### 3.1 采用：Playwright（Python）作底座
- 已验证：`playwright` Python 包已装，chromium 安装中；`quote.eastmoney.com`、`web.ifzq.gtimg.cn` 分时、`aastocks.com`、`cnbc.com/quotes/US10Y` 全部 200。
- 需要它的场景是**确定的四个**：美债 10Y（报价页结构）、1min 分时（东财 trends2）、港股分时（aastocks）、A-H 历史（分页）。
- 用法上**不是"全站上浏览器"**：`fetch.py` 三级顺序 `HTTP → Playwright → cache/fixture`，只有 HTTP 拿不到或拿到空壳时才升级渲染。这样 90% 请求仍是轻量 HTTP。

### 3.2 采用：Crawl4AI 的思想，自研 `clean.py`
- 我们真正需要的只是「正文抽取 + HTML→Markdown」，用于把白宫/USTR/路透的政策原文洗成可给引擎读的文本。
- 自研成本 60—100 行（去 script/style/nav/footer、按文本密度选正文容器、保留表格与标题层级、输出 md + 标题 + 发布时间）。
- 不装 `crawl4ai` 的理由：它会带进整套浏览器与向量相关依赖，而本项目要求**离线可跑、依赖可枚举**；一个函数不值得换一个运行时。

### 3.3 暂不采用：Scrapy（保留为演进路径）
- 当前量级：日内 4—6 次采集，单次几十到几百请求，自研轻量调度 + 令牌桶足够。
- 触发引入的**明确条件**（写进文档，避免拍脑袋）：出现以下任一即迁移到 Scrapy/Scrapy-Redis——
  1. 需要采集的源 > 30 个，或单轮请求 > 5000；
  2. 需要多机分布式或 7×24 常驻；
  3. 需要中间件级去重/断点续爬/分布式队列。
- 迁移成本可控：`yf\crawl\` 的适配器已按「取数—清洗—信封」三段分离，换成 Scrapy 只需替换取数段。

### 3.4 不采用：Crawlee
- 与 Playwright 能力重叠，Python 版成熟度低于 Scrapy；本项目 Node 侧仅用于截图（`shots.mjs`），不引入第二套爬虫运行时。

---

## 4. 落地架构

```
                    ┌─────────────── config\crawl.yaml ───────────────┐
                    │ 域名 / 限速 / 是否渲染 / 选择器 / robots / 备用源 │
                    └───────────────────────┬─────────────────────────┘
                                            │
   yf\crawl\throttle.py  令牌桶(1req/2s/域名) + robots 缓存24h + 熔断(5连败冷却10min)
                                            │
   yf\crawl\fetch.py     ① HTTP(requests) ──失败/空壳──▶ ② Playwright 渲染 ──失败──▶ ③ cache/fixture
                         每次结果写 x_fetch_path = http|playwright|cache|fixture；三级全败 → null + data_gaps
                                            │
   yf\crawl\clean.py     HTML→Markdown（正文密度抽取、保留表格、标题层级）→ {md,title,published_at,lang}
                                            │
   yf\crawl\bridge.py    包装成统一信封(schema_version/entity/zone/batch_id/data_as_of/stale/source/count/records)
                                            │
                              context.py（不改动）→ engine → 模板 → 闸门 → 归档 → Web
```

**四条硬纪律**（与项目既有口径一致）：
1. 三级取数全失败 → 字段 `null` + `data_gaps`，**不许用近似值或 0 填充**；
2. 任何渲染路径都要能被 `--offline` 短路到 fixture；
3. 遵守 robots，不伪造登录态、不绕付费墙；
4. 抓到的原始 HTML 落盘压缩存 90 天，供复算与追责。

---

## 5. 风险与退出策略

| 风险 | 触发信号 | 退出策略 |
|---|---|---|
| 目标站升级反爬 | Playwright 返回挑战页/空壳 | 降级 HTTP+指纹头，或换备源；评估引入 Crawlee 指纹能力（此时它才值得） |
| chromium 内存/僵死 | 进程残留、内存 > 1GB | 会话池限 1—2 并发、每 50 页重启 browser、`finally` 强制 close |
| 量级暴涨 | 源 > 30 或单轮 > 5000 请求 | 迁移 Scrapy + scrapy-redis（见 §3.3 触发条件） |
| 法务/合规 | 收到站点声明或 robots 变更 | 立即停抓该源，改官方 API 或人工录入 |

---

## 6. 与「缺口全部用爬虫解决」的对应关系（T31 按实测定稿）

**这张表是 T29/T30 跑完之后回填的**：原版是按「计划怎么爬」写的，定稿版改成「实际怎么爬、拿到多少」。改动的 5 处都在 §6.1 列了原因，**一律以实测为准**。

| 缺口 | 原状态 | 实际爬虫路径 | 结果 | 任务 |
|---|---|---|---|---|
| G-03 美债 10Y 无源 | 5 个接口全 rc=100 | CNBC `quotes/US10Y` 渲染解析（`.QuoteStrip-lastPrice`） | **已关闭**：playwright 5.0s → 4.927% | T29 |
| G-01 日内分时为 5min 聚合 | 非原生分时 | **腾讯 `minute/query`（http，未用渲染）** | **已关闭**：222ms，11 只 × 220 点，`scale=1min` | T29 |
| G-02 港股单源 | 仅腾讯 | aastocks 报价页（render）+ 新浪港股 `/list` | **爬虫也拿不到**：aastocks 只出 11 条指数条；新浪 `hq.sinajs.cn` robots 禁止 `/list` | T29 |
| G-04 A-H 历史取不到 | push2his 不可达 | **H 腾讯 `hkfqkline` + A 新浪 `CN_MarketDataService`（scale=240）** | **已关闭**：H 5×250=750 行（qfq）／A 5×250=1250 行（不复权） | T29 |
| 两融报表名不存在 | 人工 CSV 兜底 | **新浪 `vInvestConsult/kind/rzrq` 明细页**（东财三报表名全 9501） | **部分关闭**：2.8s → 480 行；金额单位未明写 → `x_semantics=pending_header_confirmation` | T29 |
| 龙虎榜席位明细未验证 | 待验证 | 东财 `RPT_BILLBOARD_DAILYDETAILSBUY/SELL`（`date_offset_days=-1`） | **已关闭（已验证）**：buy 100 / sell 100 行，字段齐全 | T29 |
| 事件源单一 + GDELT 429 | GDELT 超时 | **白宫 / USTR / 联邦公报（官方 3）+ 财联社（JS，当前 0 条）**；**路透按 robots 不抓** | **部分关闭**：官方 9 条可出、联合跑 40 条（official 7）；GDELT 降为末位备源 + 429 冷却 30 分钟 | T30 |

### 6.1 定稿校对记录（改动 5 处，均以实测为准）

| # | 原写法 | 定稿写法 | 依据 |
|---|---|---|---|
| 1 | G-01「东财 trends2 / 腾讯 1min」 | 只写腾讯 `minute/query`，**并注明 http 不渲染** | t29 实际只用腾讯；东财 trends2 未采用（同域限流） |
| 2 | G-02「aastocks + 新浪港股」 | 改为「**爬虫也拿不到**」，写清两道墙 | aastocks 个股由 JS 注入（只出 11 条指数条）；新浪 `hq.sinajs.cn` robots 禁止 `/list` |
| 3 | G-04「aastocks 历史页分页」 | 改为「H 腾讯 `hkfqkline` + A 新浪 `scale=240`」 | aastocks 历史页未采用；实际两源各 250 根/只 |
| 4 | 两融「交易所两融页面」 | 改为「新浪 `vInvestConsult/rzrq`」，并标注单位未确认 | 东财三报表名实测 9501；新浪页 480 行但未写单位 |
| 5 | 事件源「白宫 / USTR / 路透官网」 | 改为「白宫 / USTR / **联邦公报** + 财联社」，**路透明确不抓** | 路透 robots 限制 + 403/JS 挑战；联邦公报实测 200、列表 80 条 |

> 校对结论：§3.1/§3.2/§3.3/§3.4 的**选型判断全部维持不变**（Playwright 底座 + Crawl4AI 思想自研 + Scrapy 演进路径 + Crawlee 不引入）。改动只在 §6 的「爬虫路径」列，属**事实订正**，不影响选型。

> 唯一**爬虫也解决不了**的是北向资金净买入（2024-08-19 起监管停止披露），这一条不是技术问题，永远保持 `null` + `data_gaps`。
