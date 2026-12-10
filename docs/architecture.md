# YF 智能财经百晓生 · 系统架构

| 项 | 值 |
|---|---|
| 文档版本 | v1.0 |
| 读者 | dev（实现）、ops（部署与运维）、design（渲染层输入） |
| 配套 | 字段见 `data-contract.md`；源见 `data-sources.md`；规则见 `cross-market-playbook.md`；产品见 `PRD.md` |
| 图 | `docs/diagrams/architecture.mmd`（Mermaid 源码，模块级）· `docs/diagrams/architecture.html`（概览图，浏览器直接打开）· `docs/diagrams/timeline.mmd`（四时段时间轴） |

---

## 1. 结论先行

系统分**五个逻辑层 + 一条横切面**，数据单向流动，不允许反向依赖：

```
采集层 COLLECT → 引擎层 ENGINE → 渲染层 RENDER → 分发层 DISPATCH
                        ▲
                 Web 控制台 CONSOLE（横切：只读快照、下发指令、看健康）
```

三条硬约束，违反任何一条都会让系统在第一个真实交易日崩掉：

1. **原始响应必须落盘再加工。** 报告出错时，唯一能复算的就是当时的原始 JSON。
2. **每一层只认上一层的契约格式。** 引擎层不解析 HTML，渲染层不碰数据源，分发层不拼内容。
3. **失败必须是显式的。** 任何缺失都写进 `data_gaps` / `stale`，不允许用默认值、0、或「跳过该节」悄悄吞掉。

---

## 2. 分层职责

| 层 | 职责 | 不做什么 | 关键产出 |
|---|---|---|---|
| **采集层** | 定时拉取 12 个数据源，落原始响应，做字段映射与单位换算 | 不做业务判断、不算强度、不拼文案 | `data/raw/**`、`data/std/**` |
| **引擎层** | 归一化、事件抽取、映射打分、报告合成、一致性校验 | 不做 HTTP 请求、不渲染 HTML | `report.json`、`event.jsonl` |
| **渲染层** | 把同一份 `report` 渲染成 4 种形态 | 不改数据、不补内容 | `output/*.png` `.html` `.wechat.html` `.script.md` |
| **分发层** | 按渠道规范发布，记录到达时间与结果 | 不改内容 | 分发回执 `dispatch.log` |
| **控制台** | 五专区看板、时间轴、数据健康、报告工坊、事件工作台 | **不参与主链路**，挂了不影响出报告 | 运维动作审计日志 |

**为什么控制台必须能独立挂掉**：报告生产是定时任务，控制台是人工界面。二者耦合的结果是「有人打开页面卡住，盘前报告没发出去」——这是不可接受的失败模式。

---

## 3. 模块清单

模块 ID 前缀：`COL`采集 / `ENG`引擎 / `RND`渲染 / `DSP`分发 / `CON`控制台 / `SHR`公共。

### 3.1 采集层

| ID | 模块 | 输入 | 输出 | 失败策略 |
|---|---|---|---|---|
| `COL-01` | `quote_adapter` A 股行情 | push2 clist / 新浪 | `quote` 信封 | 主备切换 → last-good 缓存(60s) → 该批 `stale` |
| `COL-02` | `limit_up_adapter` 涨停池 | push2ex | `limit_up_pool` 信封 | 重试 2 次 → 降级为自算（全量行情+涨跌停规则） |
| `COL-03` | `lhb_adapter` 龙虎榜 | datacenter | `lhb` 信封 | 重试 3 次（17:00—18:30 窗口内每 5min） → 报告留位+补发 |
| `COL-04` | `fund_flow_adapter` 资金流 | push2 / datacenter / kamt | `fund_flow` 信封（5 种 flow_type） | 分 type 独立降级，单 type 失败不影响其余 |
| `COL-05` | `hk_adapter` 港股 | push2 stock/get + 腾讯 | `hk_quote` 信封 | 双源交叉校验，差异 >0.5% 标 `source_conflict` |
| `COL-06` | `fx_adapter` 汇率 | 汇率源 | `fx` 字典 | 用上一交易日并标 `stale` |
| `COL-07` | `event_adapter` 事件 | GDELT / 白宫 / 新浪 / 财联社 | `event` 信封（原始） | 429 走退避队列，不计熔断 |
| `COL-08` | `news_adapter` 快讯 | 新浪 7×24 / 东财 | `news` 原始条目 | 单源失败不影响，双源合并去重 |
| `COL-09` | `health_probe` 源健康巡检 | 各源轻量探针 | 源健康快照 | 每 10min 一次，写 `state/source_health.json` |

**采集层统一纪律**

- 每次请求必须记 `latency_ms` / `http_status` / `fallback_used`，写进信封的 `source` 对象。
- 原始响应按 `data/raw/{trade_date}/{source_id}/{HHMMSS}.json` 落盘，**Gzip 压缩，保留 90 天**。
- 单位换算只在适配器内发生一次（手/股、元/万元、放大整数/小数），出了适配器只认契约单位。
- 缺参静默失败必须拦：东财涨停池缺 `ut`/`date` 返回 `rc=102` 且 `data=null`，适配器必须校验 `rc==0 && data.pool` 非空，否则视为失败并告警。

### 3.2 引擎层

| ID | 模块 | 输入 | 输出 | 说明 |
|---|---|---|---|---|
| `ENG-01` | `normalizer` 归一化 | 采集层信封 | 契约格式 `std` 记录 | 补 `limit_up_price`、`is_limit_up`、`board`、`secid` |
| `ENG-02` | `extractor` 事件抽取 | `event` 原始 | 结构化 `event`（实体/类型/时间） | 规则优先，模型兜底；`confidence<0.7` → `needs_review` |
| `ENG-03` | `mapper` 映射打分 | `event` + 规则表 | `mapped_sectors[]` + `intensity` | 规则表 `rules/event_mapping.yaml` 带 `rules_version` |
| `ENG-04` | `flow_scorer` 资金打分 | `fund_flow` 历史 | `temperature` / `state` / `components` | 分位数计算需 250 交易日历史，冷启动用可得样本并标注 |
| `ENG-05` | `sector_ranker` 板块打分 | `quote`+`fund_flow`+`limit_up_pool` | `sectors[]`（含 score） | 三维打分：主力净额排名、涨停家数、涨幅中位数 |
| `ENG-06` | `picker` 个股筛选 | `quote`+`lhb`+`limit_up_pool`+`sectors` | `picks[]` | 必须生成 `invalid_conditions`，无则丢弃该 pick |
| `ENG-07` | `composer` 报告合成 | 上述全部 | `report` | 按 `report_type` 选模板骨架，注入 `disclaimer` |
| `ENG-08` | `validator` 一致性校验 | `report` | 通过/拦截 | 执行 `data-contract.md` §7.1 的 C1—C7 |
| `ENG-09` | `rule_guard` 规则守卫 | `report` | 修订后 `report` | 禁词表、`picks` 数量上限、`risks` 下限 |

**引擎层的顺序是刚性的**：`normalizer → (extractor → mapper) ∥ (flow_scorer) → sector_ranker → picker → composer → validator → rule_guard`。并行只发生在括号内，因为 `sector_ranker` 同时需要事件映射资金打分两侧的结果。

### 3.3 渲染层

| ID | 模块 | 输出 | 规格 |
|---|---|---|---|
| `RND-01` | `long_image` | 长图 PNG，宽 1080，高自适应 | 九宫格可切；标题区 + 主线区 + 精选区 + 风险区 + 免责声明 |
| `RND-02` | `html_page` | 独立 HTML | 单文件，无外部依赖（除字体），可直接归档 |
| `RND-03` | `wechat_html` | 公众号内联样式 HTML | 全内联 style，无 `class`、无 `<style>`，粘贴到编辑器不走版 |
| `RND-04` | `pdf` | A4 PDF | 供 B 端研究交付 |
| `RND-05` | `video_script` | Markdown 脚本 | 60—90 秒口播稿，含分镜提示与字幕要点 |

**渲染层唯一输入**是 `report` JSON。若发现渲染需要某个字段而契约没有，正确做法是**改契约**，不是从别处取数。

### 3.4 分发层

| ID | 模块 | 渠道 | 关键约束 |
|---|---|---|---|
| `DSP-01` | `wechat` | 公众号 | 草稿箱 API 或人工粘贴；标题 64 字内；图片需先上传素材 |
| `DSP-02` | `xhs` | 小红书 | 图文 9 图；正文 1000 字内；话题标签 5—10 个 |
| `DSP-03` | `x` | X | 单条 ≤280 字符，多语言可发 thread；附免责声明缩写 |
| `DSP-04` | `video` | 视频号 | 脚本 + 字幕 + 封面；人工录制或数字人 |
| `DSP-05` | `web_push` | Web / 小程序 | 站内推送与订阅消息 |
| `DSP-06` | `receipt` | 回执汇总 | 记录 `scheduled_at` / `published_at` / `channel_msg_id`，用于 SLA 计算 |

**分发必须幂等**：同一 `report_id` + `version` + `channel` 只发一次；重发需显式带 `force=true` 并记录操作人。

### 3.5 控制台与公共模块

| ID | 模块 | 说明 |
|---|---|---|
| `CON-01` | `dashboard` 五专区看板 | 只读 `report` 与 `std` 快照 |
| `CON-02` | `timeline` 时间轴 | 读任务执行记录，支持手动重跑单步（走 `SHR-04`） |
| `CON-03` | `health` 数据健康 | 读 `state/source_health.json`，熔断开关 |
| `CON-04` | `studio` 报告工坊 | 编辑标题/结论 → 生成新 `version`，不覆盖旧版 |
| `CON-05` | `event_desk` 事件工作台 | 修正映射，写回 `rules/event_mapping.yaml` 的待审区 |
| `SHR-01` | `trading_calendar` 交易日历 | 法定节假日 + 临时休市；每年初更新，提前 1 年 |
| `SHR-02` | `scheduler` 调度器 | cron + 抖动；单机即可，任务锁防重入 |
| `SHR-03` | `store` 存储 | JSONL 事实源 + SQLite 索引 |
| `SHR-04` | `taskbus` 任务总线 | 任务状态机（pending/running/ok/failed/degraded）、重试、死信 |
| `SHR-05` | `audit` 审计 | 所有人工操作留痕（谁、何时、改了什么、为什么） |

---

## 4. 数据流

### 4.1 主链路（四个时段共用一条管道，只是输入集不同）

```
SHR-02 触发
   ↓
COL-01..08 并发拉取（并发 4，超时见 §6.3）
   ↓ 每个源一个信封，落 data/raw
ENG-01 归一化 → data/std
   ↓
ENG-02 抽取 → ENG-03 映射   （事件支线）
ENG-04 资金打分              （资金支线）
   ↓ 两线汇合
ENG-05 板块打分 → ENG-06 选股 → ENG-07 合成
   ↓
ENG-08 校验（不过则拦截）→ ENG-09 规则守卫
   ↓ report.json 落盘
RND-01..05 并行渲染
   ↓
DSP-01..05 按时段策略分发 → DSP-06 回执
   ↓
CON-01/02/03 读快照呈现
```

### 4.2 事件快讯链路（旁路，不进主链路）

```
COL-07 轮询 → event(原始) → ENG-02 抽取 → ENG-03 打分
   ↓ 若 flash_level=P0
立即触发 RND-01 + DSP-05（不等时段）
   ↓ 同时写入主链路的输入池，供下一时段合成使用
```

旁路的意义：P0 事件的时效要求是 90 秒，主链路的完整合成需要 3 分钟。**旁路只渲染「事件卡」，不生成完整报告**——避免用半成品冒充完整结论。

### 4.3 控制回路

```
CON-02/03 → SHR-04 下发任务 → 引擎层执行 → 回执写 CON
```

控制回路只允许三种动作：**重跑某个时段**、**重跑某个源**、**跳过某个非必需步骤**。禁止在控制台直接修改 `report` 的字段（要改走 `CON-04` 生成新版本）。

---

## 5. 目录结构

```
D:\自动化任务\yf-finance-hub\
├─ docs\                     本文档与图
│  └─ diagrams\              .mmd 源 + .html 渲染产物
├─ config\
│  ├─ sources.yaml           数据源清单与限频参数
│  ├─ slots.yaml             四时段 DAG 与超时
│  ├─ rules\
│  │  ├─ event_mapping.yaml  事件→板块规则（带 rules_version）
│  │  ├─ seat_type.yaml      龙虎榜席位类型关键词
│  │  └─ banned_words.yaml   禁词表
│  └─ channels.yaml          分发渠道与凭证引用（不存明文）
├─ data\
│  ├─ raw\{trade_date}\      原始响应（gz，保留 90 天）
│  ├─ std\{trade_date}\      归一化 JSONL
│  └─ report\{trade_date}\   报告 JSON
├─ output\{trade_date}\      渲染产物
├─ state\
│  ├─ source_health.json     源健康
│  ├─ task_state.db          SQLite：任务与报告索引
│  └─ locks\                 任务锁
└─ logs\                     结构化日志（JSONL，按日切）
```

---

## 6. 调度与运行时

### 6.1 定时任务表

| 任务 | cron（Asia/Shanghai） | 说明 |
|---|---|---|
| `pre_market` 主链 | `30 7 * * 1-5` | 07:30 启动，08:30 前必须完成 |
| `open_bell` 主链 | `20 9 * * 1-5` | 09:20 预热，09:45 首版，10:00 定版 |
| `open_bell` 增量 | `*/1 9-10 * * 1-5` | 09:31—10:00 每分钟刷新涨停池与异动 |
| `midday` 主链 | `30 11 * * 1-5` | 11:30 启动，11:35 首版 |
| 收盘快照 | `5 15 * * 1-5` | 15:05 |
| `close_review` 主链 | `0 17 * * 1-5` | 17:00 启动，18:00 首版，18:30 定版 |
| 补发检查 | `0,30 18-19 * * 1-5` | 龙虎榜/北向迟到补发 |
| 事件轮询 | `*/5 7-23 * * *` | 交易日 5 分钟；非交易日 30 分钟 |
| 源健康巡检 | `*/10 * * * *` | 全天 |
| 历史回填 | 每日 02:00 | 补前一日缺失批次 |

**所有 cron 都带 0—45 秒随机抖动**，避免整点集中打源。

### 6.2 幂等与并发

- **幂等键**：`{trade_date}-{slot}-{module}`。同一键重复触发时，若已有 `ok` 状态则直接返回，不重跑。
- **任务锁**：`state/locks/{key}.lock`，带 pid 与心跳；心跳超 120s 视为死锁可抢占。
- **并发上限**：采集层全局 4；引擎层单线程（保证同一批数据的一致性快照）。
- **数据快照一致性**：引擎层启动时固定 `data_as_of` 上界，之后所有读取都用 `WHERE data_as_of <= T`，避免「前半段用 10:00 数据、后半段用 10:05 数据」的拼接错误。

### 6.3 超时与重试

| 层 | 单步超时 | 重试 | 退避 |
|---|---|---|---|
| 采集 | 15s（GDEBT 30s） | 2 次 | 1s / 3s |
| 引擎单模块 | 60s | 1 次 | 2s |
| 报告合成 | 180s | 0（直接降级） | — |
| 渲染 | 90s/形态 | 1 次 | 2s |
| 分发 | 30s/渠道 | 3 次 | 5s / 15s / 45s，之后入死信 |

**时段级总超时**：`pre_market` 60 分钟、`open_bell` 40 分钟、`midday` 15 分钟、`close_review` 90 分钟。超时后不再等，用已有数据出「降级版」并标注缺项。

---

## 7. 存储设计

| 层 | 介质 | 格式 | 保留 | 用途 |
|---|---|---|---|---|
| 原始层 | 文件 | `.json.gz` | 90 天 | 复算与审计 |
| 标准层 | 文件 | `.jsonl`（一封一行） | 400 交易日 | 回测与看板 |
| 事实层 | SQLite | 表 `report` / `task` / `dispatch` | 永久 | 索引、SLA 统计、版本对比 |
| 产物层 | 文件 | png/html/pdf/md | 永久（冷备） | 分发与归档 |
| 状态层 | JSON/SQLite | — | 30 天 | 健康、锁、任务状态 |

**SQLite 表结构（最小集）**

| 表 | 关键列 |
|---|---|
| `report` | `report_id` PK, `zone`, `report_type`, `trade_date`, `version`, `published_at`, `path`, `stale_fields` |
| `task` | `task_key` PK, `slot`, `module`, `status`, `started_at`, `finished_at`, `attempt`, `error` |
| `dispatch` | `id` PK, `report_id`, `version`, `channel`, `scheduled_at`, `published_at`, `msg_id`, `result` |
| `source_health` | `source_id`, `checked_at`, `ok`, `latency_ms`, `consecutive_fail` |

**为什么用 SQLite 而不是数据库服务**：单机、单写者、数据量小（每日 <100MB），SQLite 足够且零运维。真要上多机，把 `report`/`task` 迁到 Postgres，接口层不改。

---

## 8. 可观测性

### 8.1 必采指标

| 类别 | 指标 | 告警阈值 |
|---|---|---|
| 时效 | 各时段首版发布时间 | 超 SLA 立即告警（P0） |
| 时效 | 报告生成耗时 P95 | > 240s 告警 |
| 数据 | 每个源的成功率（滚动 1h） | < 90% 告警 |
| 数据 | `stale` 字段占比 | 单份报告 >20% 告警 |
| 质量 | 校验拦截次数（C1—C7） | 单日 >5 次告警 |
| 分发 | 渠道失败率 | >5% 告警 |
| 系统 | 磁盘剩余 | <20GB 告警 |

### 8.2 日志字段（JSONL，一行一事件）

```json
{"ts":"2026-12-10T07:30:02.114+08:00","level":"info","task_key":"2026-12-10-pre_market-COL-01","module":"quote_adapter","source":"eastmoney_push2_clist","latency_ms":214,"http_status":200,"rows":5567,"fallback_used":false,"msg":"ok"}
```

必须包含 `task_key`，否则无法把日志串成一条时间线。

### 8.3 一次出报告的「体检清单」（运维每日 08:35 看）

1. 四个时段的 `task` 表是否有 `failed`；
2. `stale` 字段占比；
3. 每个源的 `consecutive_fail`；
4. `report.data_gaps` 是否出现新类型（新缺口意味着某个源静默坏了）；
5. `dispatch` 表各渠道 `result != ok` 的条目。

---

## 9. 部署

| 阶段 | 形态 | 说明 |
|---|---|---|
| MVP | 单机 Windows / 单进程 + 计划任务 | 控制台以本地静态服务方式起 |
| J1 | 单机 Docker Compose（采集+引擎 / 控制台 两个容器） | 控制台可独立重启 |
| J2 | 采集与引擎分离，中间用文件队列（同一挂载卷） | 采集抖动不影响引擎 |
| J3 | 多机：引擎主备 + 共享存储 | 只在 SLA 要求 <1min 时才需要 |

**资源估算**：全量 A 股行情 5567 条 × 约 300B ≈ 1.7MB/批次；盘中每分钟一批，4 小时 ≈ 400MB/日（未压缩）。涨停池、龙虎榜、资金流量级都更小。**单日原始数据压缩后约 60—120MB**，200GB 磁盘可支撑约 3 年。

**进程模型**：一个调度主进程 + 采集子进程池（4）+ 引擎串行执行 + 渲染子进程（按需）。渲染最容易 OOM（长图生成），必须独立进程并限制内存。

---

## 10. 失败模式矩阵

| 失败 | 表现 | 检测 | 处理 |
|---|---|---|---|
| 源返回空 `diff` | HTTP 200 但无数据 | `count==0` 且非休市 | 视为失败，走备源；连续 3 次熔断 |
| 源改了返回结构 | 解析报错 | 解析异常率突增 | 熔断 + 告警 + 保留原始报文供排查 |
| 单位换算错 | 价格差 3 个数量级 | 收盘对账（`quote` vs 涨停池 `p`） | 整批标 `stale`，不发布 |
| 龙虎榜迟到 | 17:00 无数据 | 窗口探测 | 18:00 出「留位版」，18:30 补发 `version+1` |
| 引擎某模块超时 | 单步 >60s | 任务表 `status=failed` | 降级（跳过该模块，报告标注） |
| 校验拦截 | C1—C7 不过 | 拦截清单 | 回退到上一版骨架 + 人工介入 |
| 渲染 OOM | 进程被杀 | 退出码非 0 | 重试一次，仍失败则只出 HTML |
| 渠道限流 | 发布 429 | 回执 | 指数退避，超 3 次转人工 |
| 控制台挂了 | 页面 5xx | 健康探针 | **不影响主链路**（这是设计目标） |
| 系统时间错 | 报告时间戳早于数据 | `published_at < data_as_of` | 启动时校时，偏差 >5s 拒绝启动 |

---

## 11. 安全与合规

| 项 | 要求 |
|---|---|
| 凭证 | 渠道 token / cookie 存环境变量或本地 `config/credentials.local`（git 忽略），**不进配置文件、不进日志** |
| 日志脱敏 | URL 中的 `ut`/`token`/`sign` 参数打印前打码 |
| 控制台访问 | 默认仅本机；对外暴露必须加鉴权（单账号 + 强口令即可，不引入复杂体系） |
| 数据边界 | 只做内部展示与二次加工，不转售原始行情；输出内容必须带免责声明 |
| 审计 | 所有人工操作（改标题、改映射、重跑、强制重发）写 `audit` 表，保留 1 年 |
| 依赖 | 适配器只允许访问 `config/sources.yaml` 白名单内的域名，防止配置错误打到内网 |

---

## 12. 架构决策记录（ADR）

| # | 决策 | 理由 | 代价 |
|---|---|---|---|
| ADR-1 | **文件 + JSONL 为事实源，SQLite 只做索引** | 数据可 `grep`、可 diff、可手工修复；出错时不用写 SQL 恢复 | 查询能力弱，需要索引表维护 |
| ADR-2 | **单机单进程串行引擎** | 四个时段天然串行，A 股数据量小；分布式带来的复杂度远超收益 | 单点；靠「控制台独立」把可用性风险降到界面层 |
| ADR-3 | **规则表用 YAML 而非代码** | 投研改规则不需要 dev 改代码；规则可版本化、可回滚 | 规则表达能力受限，复杂逻辑仍需代码 |
| ADR-4 | **渲染层只吃 report JSON** | 强制「契约先行」，避免渲染层偷偷补数据导致口径分裂 | 初期契约设计压力大 |
| ADR-5 | **北向资金直接承认不可得，不用 0 填充** | 用 0 会静默污染所有择时信号；显式 `null` + `data_gaps` 让缺口可管理 | 看板会出现空值，需要运营解释 |
| ADR-6 | **不引入消息队列** | 任务量级（每日数百个）用文件锁 + SQLite 状态表足够 | 无跨机能力，未来需替换 |

---

## 13. 架构图阅读指引

### 13.1 产物清单，各管一件事

| 文件 | 用途 | 密度 |
|---|---|---|
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture.mmd` | **模块级真值**：5 层 × 20 个模块，Mermaid 源码，可导入任意 Mermaid 渲染器或 IDE 插件 | 高（20 节点） |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture-mermaid.svg` | 上者由 Mermaid 11 渲染出的 SVG（已通过 `mermaid.parse` 校验），丢进浏览器或 PPT 直接可用 | 高 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture.html` | **概览图**：给设计、商务、新同学看的一张图，单文件、无外部请求，浏览器直接打开 | 低（9 节点） |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture-preview.png` | 概览图的 1400×1000 预览（用于 IM 转发、评审截图） | 低 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\timeline.mmd` | 四时段触发时间轴源码（时间为 `HHMM`，避免与 Mermaid 冒号分隔符冲突） | 中 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\timeline.svg` | 时间轴渲染产物 | 中 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\validate-mermaid.html` | 校验页：把两个 `.mmd` 内联后调 Mermaid 11 解析并渲染，底部输出 `OK` 或解析错误。**改了 `.mmd` 就跑一次**（需联网取 CDN） | — |

**校验结论（本次已执行）**：`architecture.mmd` 与 `timeline.mmd` 均通过 `mermaid.parse` 并成功渲染，无 PARSE ERROR。

### 13.2 概览图的取舍（fidelity ledger）

- 详细度：`balanced`（源图 5 层 20 模块 → 画 9 节点）
- 合并：`COL-01/02/04` → 「行情快照 + 榜单与资金」两节点；`COL-05/06` 并入「归一化」的描述
- 合并：`ENG-02` 与 `ENG-03` → 「映射打分」一个节点（它们永远同时出现）
- 合并：`RND-01..05` → 「渲染」；`DSP-01..06` → 「分发」
- 合并：渲染层与分发层共用一个分区（技能的分区上限为 3，5 层压成 3 区）
- 保留：控制台作为横切带，因为「控制台不影响主链路」是本架构的关键主张
- 丢弃：超时、重试、熔断、存储等运行时细节（见本文档 §6—§7）

### 13.3 图规约

- 方向：左→右为主轴，向下为产出与横切
- 强调色：仅 2 处——「映射打分」（决策核心）与「WEB 控制台」（横切面）
- 连线：实线 = 主数据流；虚线 = 控制回路（只读快照 + 下发指令）
- 字体：因离线可用性，采用系统字族（`system` 模式），本机装有 Geist / Instrument Serif 时自动命中，否则回落
