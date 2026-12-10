# 事件流爬虫（yf.crawl.events_crawl）

| 项 | 值 |
|---|---|
| 入口 | `python -m yf.crawl.events_crawl --once [--offline] [--source ID] [--limit N] [--json]` |
| 配置 | `config\events_sources.yaml` |
| 产出 | `data\cache\events_stream\{date}.json`（news_stream，供 `events.py` 的 `extra_streams` 读） |
| 职责 | **只采集与清洗**；事件判定（event_type/intensity/mapped_sectors）仍归 `yf.collectors.events`，本模块不引用任何词表 |
| 依赖 | `yf.crawl.fetch`（http/playwright/cache 三级）、`clean`（HTML→Markdown）、`throttle`（限速/robots/熔断） |

## 1. 源清单与刷新频率

| id | 名称 | 类型 | 列表页 | 模式 | robots | 频率 | 实测 |
|---|---|---|---|---|---|---|---|
| `whitehouse_briefing` | 白宫简报室 | official | whitehouse.gov/briefing-room/ | http | allowed | **15 分钟** | 200，列表 3 条/页 |
| `ustr_press` | USTR 新闻稿 | official | ustr.gov/…/press-releases | http | allowed | **15 分钟** | 200，列表 30 条 |
| `federal_register` | 联邦公报（总统文件） | official | federalregister.gov/documents/search?…PRESDOCU | http | allowed | **15 分钟** | 200，列表 40 条 |
| `cls_telegraph` | 财联社电报 | media | cls.cn/telegraph | — | allowed | — | **不可用，已关闭**：JSON 接口需签名（`/v1/roll/get_roll_list` 返回 `errno=10012 签名错误`），页面渲染 `goto` 超时（20s×3，45s 无 DOM） |
| `reuters_policy` | 路透政策页 | media | reuters.com/markets/ | http | **disallowed** | — | **不抓**（robots + 反爬），配置里 `enabled: false` 且写明原因 |

官方源 15 分钟、媒体源 5 分钟；调度侧与 `schedule.ps1` 对齐时按这两个数字排任务。

## 2. 处理链

```
列表页 (fetch_source: http→playwright→cache)
  → extract_items（item_selector / link_selector / href_pattern / time / summary，全在 YAML）
  → 去重（URL 规范化 + 标题相似度 > 0.9）
  → 正文 fetch_source
  → 容器切片段（main_selectors 依次试，取清洗后最长）
  → clean.html_to_markdown
  → StreamRecord(source_name, source_type, url, title, published_at, lang, md, raw_len)
  → 合并写 data/cache/events_stream/{date}.json（只跑子集时与已有流按 URL 合并）
```

**踩过的坑（重要）**：整页直接 `html_to_markdown(html, main_selector=…)` 在白宫页上只出 15 字（「Skip to content」）——噪声剔除把正文容器一起带走了。正确做法是**先用选择器切出容器片段，再对片段清洗**，实测 1900 字正文 → md 1854 字。这条已写进实现注释。

## 3. 去重规则

1. **URL 规范化**：去 `utm_*`/`gclid`/`ref` 等跟踪参数、去 fragment、host 小写、路径去尾斜杠；
2. **标题相似度**：去掉标点与空白后做 `SequenceMatcher`，`ratio > 0.9` 视为同条（同一事件被官方站与媒体各发一次时只留先到的）；
3. **跨次合并**：`--source` 子集运行时读当日已有流，按规范化 URL 合并，不覆盖别的源。

实测：白宫连抓两次，流内始终 9 条 / 唯一 URL 9；同一 URL 二次判定 `is_duplicate=True`，全新 URL `False`。

## 4. 失败降级

| 情况 | 行为 |
|---|---|
| `--offline` | 不抓取，返回 0 条，逐源写 `data_gaps`，退出码 **0**（离线不是错误） |
| 列表页失败 | 该源 0 条 + gap（`events_crawl.{id}.list`），不影响其他源 |
| 选择器失配 | 0 条 + gap（`…​.parse`），提示「选择器失配或 JS 未渲染」 |
| 正文失败/清洗过短（<80 字） | 丢弃该条 + gap（`…​.article` / `…​.clean`） |
| 在线全部源 0 条 | 退出码 **1** |
| robots 不允许 | 配置层 `enabled: false`，运行时不发请求，只在输出里打印「跳过（原因）」 |

## 5. 与 events.py 的接口

```python
from yf.crawl.events_crawl import load_stream
from yf.collectors.events import fetch_events

stream = load_stream("2026-12-10")
env = fetch_events(zone="trump", extra_streams=stream)
```

`fetch_events(extra_streams=…)` 只做形状转换：`md → summary/content`、`published_at → event_time`、`source_name → source`，其余交给既有判定。**判定逻辑与词表零改动**；官方流排在候选最前，避免被 40 条上限挤掉（实测 40 → 40，但 official 事件 0 → 7）。

## 6. 已知限制

| 限制 | 说明 |
|---|---|
| 财联社 0 条 | 页面 JS 渲染，Playwright 选择器未命中；未对抗反爬，如实记 gap。下一步可换公开 API（`nodeapi/telegraphList`）或补渲染后的 DOM 选择器 |
| 路透不抓 | robots 限制 + 403/JS 挑战；按纪律不抓，官方源覆盖同类信息 |
| 分页只有第一页 | 白宫 3 条/页、USTR 30 条、联邦公报 40 条；要更全需翻页（配置留 `per_run_limit` 控制跑批时长） |
| 时间精度 | USTR/联邦公报列表只有日期（无时分），`published_at` 记为当日 00:00+08:00；白宫带完整 `-05:00` 时区 |
| 缓存 TTL | 900 秒（`CrawlCache`），`--force` 可绕过；同一源 15 分钟内重复跑会命中缓存（0ms） |
| 限速/熔断单机态 | 与 t28 同：多进程需 Redis，文档见 `crawl-layer.md` §10 |


---

## 7. t33 补强（2026-12-10）

### 7.1 财联社：接口需签名，页面渲染超时 → 放弃

| 步骤 | 实测 |
|---|---|
| `GET /nodeapi/telegraphList?app=CailianpressWeb&os=web&sv=8.4.6&rn=20` | **404**（路径已下线） |
| `GET /v1/roll/get_roll_list?app=CailianpressWeb&os=web&sv=7.7.5&rn=20` | 200，`{"errno":"10012","msg":"签名错误"}` → **需要签名参数** |
| `GET /api/sw?…type=telegram` | 200，`{"error":…}` 空数据 |
| Playwright 渲染 `cls.cn/telegraph` | `Page.goto: Timeout 20000ms exceeded`，tries=3，chars=0 |

结论：**需要签名 + 渲染不可用 → 放弃**，配置 `enabled: false` 并写明原因。不猜签名参数（那是逆向对抗，不在本层职责内）。若后续要接，正路是自己实现官方签名算法或采购授权接口。

### 7.2 翻页

新增配置：`max_pages`（默认 1）、`page_param`（默认 `page`）、`page_start`（0 或 1，随站点）。

| 源 | max_pages | page_start | 列表条数（1 页 → 2 页） |
|---|---|---|---|
| 白宫简报室 | 1 | — | 3 → 3（本来只有一页） |
| USTR 新闻稿 | 2 | 0（`?page=1` 是第 2 页） | **30 → 60** |
| 联邦公报 | 2 | 1（`?page=2` 是第 2 页） | **40 → 240**（页 2 一次返回 200 条） |

页间 `sleep(rate_sec)`，翻页同样经 `fetch_source` 与 `throttle`（同源限速 + robots + 熔断）；空页即停止，不无限翻。

**注意**：翻页扩大的是**候选池**；实际抓取条数仍受 `--limit` 与 `per_run_limit` 控制（默认 6/源）。实测 `--limit 6` 时两页合计抓取仍 6 条，这是设计如此——避免一次跑批抓几百篇正文。

### 7.3 时间粒度

| 源 | 时间来源 | `published_at` 示例 | `x_time_granularity` |
|---|---|---|---|
| 白宫简报室 | `time[datetime]` | `2026-12-09T15:15:56-05:00` | `datetime` |
| USTR 新闻稿 | 列表文本 `2026-12-07` | `2026-12-07`（**不再补 00:00**） | `date` |
| 联邦公报 | 列表文本 `12/09/2026` | `2026-12-09T00:00:00+08:00` | `date` |
| 财联社（若恢复） | 列表 `HH:MM` | `2026-12-10T09:33:00+08:00` | `time` |

下游只按日期用的条目（`x_time_granularity=date`）**不要**参与「几小时前」这类时效判断；`events.py` 的 `event_time` 排序不受影响（同日按字符串比较稳定）。

## t34 / t35 复盘（队长 2026-12-10 收口）

### 根因：同一文件里两份 `fetch_events`

`yf/collectors/events.py` 同时存在第 426 行与第 510 行两个 `fetch_events` 定义，后者覆盖前者；而后者 `_primary()` 引用了两个未定义变量：

| # | 位置 | 变量 | 后果 |
|---|---|---|---|
| 1 | `notes=[… f"stream_accepted={accepted}"]` | `accepted` 不在作用域 | `_primary` 抛 NameError |
| 2 | `_stream_breakdown` → `rejected_by={"dedupe": int(dedupe)}` | `dedupe` 未定义 | 同上 |

`run_chain` 把异常兜底成 last_good / fixture，于是**爬虫条目永远进不了最终 records**，`x_stream` 也只能是 null。t34 报「候选能建 15 条、流水线 0 条」与 t35 报「x_stream 恒 null、accepted=0」是**同一根因的两种表现**。

### 修复

- 删除 `stream_accepted={accepted}` 引用；
- `_stream_breakdown` 补 `dedupe = dg(env,"x_skipped","dedupe",default=0)`，`cap = max(0, pending-dedupe)`，fixture 路径仍计 `unattributed`（保留 t35 F3 的口径）；
- `compliance_lint` 的 D 类补**引用豁免**：整行为转载（含【】「」“”/据/消息/报道/公告）降为 info，独立断言仍报 error（最小化文件反验通过）。

### 端到端结果（在线全链 exit 0）

```
event rows        80（trump 40 + ai 40）
x_stream          accepted 19 / prefiltered 22
rejected_by       type_filter 8 / dedupe 0 / cap 3 / unattributed 0
x_effective       true
来源分布          cls 19 · google 17 · sina 12 · 联邦公报 9 · eastmoney 9 · USTR 8 · whitehouse_pres_rss 4 · 白宫总统行动 2
meta.data_gaps    5 条，已无 event.stream.accepted=0
```

### 教训（写进规范）

1. **同一文件两个同名函数**，Python 不报错、只静默取后者——改之前先 `grep "^def "` 查重；
2. **统计字段不能只看输入侧**：`input 15` 与 `accepted 0` 可以同时成立，汇报只说前者就是误导；
3. **兜底链会吃掉异常**：`run_chain` 降级到 fixture 是保护，但必须把降级原因写进 `x_trace`/`x_data_gaps`，否则排查时只看到「没数据」，看不到「为什么没数据」。
