# YF 百晓生 · Web 控制台

五专区（A 股 / 港股 / 特朗普 / 人工智能 / 金流）的交易日情报看板。纯静态、零构建、零依赖，双击 `index.html` 就能打开。

```
web/
├── index.html          单页骨架：顶栏 + 四时段刻度条 + 左侧专区导航 + 内容区
├── app.css             设计系统与全部样式（token / 版式 / 组件 / 三档响应式）
├── app.js              渲染层：读快照 → 算派生指标 → 出面板
└── data/
    ├── manifest.json   快照清单（有哪些交易日、契约版本、扩展块说明）
    ├── manifest.js     ↑ 的离线包装（window.YF_MANIFEST）
    ├── day-YYYY-MM-DD.json   某交易日的全部实体信封（契约原文）
    ├── day-YYYY-MM-DD.js     ↑ 的离线包装（window.YF_DATA["YYYY-MM-DD"]）
    └── build.mjs       .json → .js 的生成脚本（约 40 行，只做包装）
```

## 1. 怎么打开

| 方式 | 命令 / 操作 | 说明 |
|---|---|---|
| 直接双击 | 打开 `web/index.html` | 用 `<script>` 加载 `data/*.js`，`file://` 下不受跨域限制 |
| 本地服务 | `cd web && python -m http.server 8347` | 之后可换成 `fetch('data/day-2026-12-10.json')` 直读 JSON |

两种方式渲染结果一致。页面没有构建步骤，改完保存刷新即可。

## 2. 数据文件约定

### 2.1 一天一个文件，内部是 7 个实体信封

`data/day-2026-12-10.json` 的顶层形状：

```jsonc
{
  "trade_date": "2026-12-10",
  "meta": { … },              // 扩展：交易日 / 时段 / 在线状态 / 数据源健康
  "quote":          { …信封 }, // 契约实体 1：A 股行情快照
  "limit_up_pool":  { …信封 }, // 契约实体 2：涨停池（records[0].summary 为全池汇总）
  "lhb":            { …信封 }, // 契约实体 3：龙虎榜（含 seats[] 席位明细）
  "fund_flow":      { …信封 }, // 契约实体 4：主力 / 北向 / 南向 / 两融
  "hk_quote":       { …信封 }, // 契约实体 5：港股行情 + A-H 溢价字段
  "event":          { …信封 }, // 契约实体 6：特朗普 / 政策 / AI 事件
  "report":         { …信封 }, // 契约实体 7：四时段报告（含 body_markdown）
  "x_index":        [ … ],    // 扩展：指数读数条（上证/深成/创业板/科创50/沪深300/中证1000）
  "x_series":       { … },    // 扩展：恒指 / 恒生科技 / 上证的分时序列（48 点）
  "x_breadth":      { … },    // 扩展：涨跌家数（涨停 / 跌停 / 赚钱效应）
  "x_ai_theme":     { … }     // 扩展：AI 主题热力网格 + 传导链 + 催化日历
}
```

**信封（envelope）字段**与 `docs/data-contract.md` §0.2 完全一致，逐字段含义见该文档：

| 字段 | 本页怎么用 |
|---|---|
| `entity` / `zone` / `trade_date` | 面板归类与快照日期 |
| `data_as_of` | 每个面板右上角的读数行（`15:05:00 · ztpool · 186ms`） |
| `produced_at` | 不展示，仅供回溯 |
| `stale` | 为 `true` 时该批数据不得进入结论，只能进 `report.data_gaps` |
| `source.name` / `latency_ms` | 读数行与「数据源健康」列表 |
| `count` / `records` | 各面板的列表与表格 |

### 2.2 `x_` 前缀的三个扩展块

契约只定义了 7 个实体，页面还需要三样东西，按 `data-contract.md` §8 的扩展约定以 `x_` 前缀单列，**不进契约、不参与校验**：

| 块 | 为什么需要 | 将来怎么替换 |
|---|---|---|
| `x_index` | 指数条不是 `quote`（`quote.records[]` 是股票），契约没有指数实体 | 换成指数源后在 `x_index` 里按同样字段填，或新增指数实体后改 `app.js: panelIndices` |
| `x_series` | 走势条需要 48 个分时点，契约的 `quote` / `hk_quote` 只有单点快照 | 接分时接口后，把 `points` 换成真实分时数组即可 |
| `x_breadth` | 情绪温度计要显示 `涨停 / 跌停 / 连板高度 / 赚钱效应`，契约的 `limit_up_pool` 只有涨停侧，没有跌停与涨跌家数 | 换源后填 `up_count` / `down_count` / `limit_down_count`；赚钱效应 = 上涨家数 ÷（上涨 + 下跌） |
| `x_ai_theme` | AI 专区的热力网格与传导链是 `fund_flow` + `event.mapped_sectors` 的派生视图，契约无对应实体 | 由引擎算好后写入，或删掉该块、改为在 `app.js` 里实时派生 |

### 2.3 报告正文

`report.records[].body_markdown` 是**扩展字段**：契约里 `report` 只有结构化字段（title / conclusion / key_points / sectors / picks / risks…），没有正文。本页的四时段面板要渲染成稿，所以把 markdown 放在这里。

渲染器只支持报告中真实用到的语法：`##` 标题、`-` 列表、`**加粗**`、`>` 引用、`|` 表格。**先转义再解析**，不执行任何 HTML。

### 2.4 换成真实产出

1. 引擎按 `docs/data-contract.md` 落盘，一天一份 `day-YYYY-MM-DD.json`，7 个实体各一个信封。
2. 把文件放进 `data/`，把 `meta` 与三个 `x_` 块按现状补齐（或从 `app.js` 里删掉对应面板）。
3. 跑 `node data/build.mjs`，自动生成同名 `.js` 包装并更新 `manifest.json` / `manifest.js` 的 `trade_dates`。
4. 刷新页面，顶栏「快照」下拉里会自动出现新日期。

`.json` 是唯一真源，`.js` 是派生物（为了让 `file://` 可用）。**不要手改 `.js`**。

### 2.5 样例数据的边界

`data/day-2026-12-09.json` 与 `data/day-2026-12-10.json` 是构造的样例：价格、封单、资金、事件均为编造值，只为让页面在满密度下可评审。字段口径、枚举、单位、时间格式严格按契约；真实接入后数值会被整体替换。

## 3. 页面里哪些是算出来的

面板不直接显示 JSON，有几处是渲染时算的，看代码时不要当成缺失字段：

| 面板 | 算法 | 位置 |
|---|---|---|
| 量比涨停选股榜 | 评分 = 0.30 量比 + 0.25 封单率 + 0.20 换手 + 0.15 连板 + 0.10 题材浓度；每项先转成**分位秩**再加权，取 ≥60 的前 12 只 | `app.js: scoredPool()` |
| 涨停梯队 | 按 `consecutive_days` 分组，行首缩进 = 连板数，最高板在最外沿 | `app.js: panelLadder()` |
| 情绪温度三档 | 直接取 `report.money_signal.state`；点档位会覆盖它并按 C4 预演选股约束 | `app.js: activeMode()` |
| 发布前自检 | C1—C7 七条跨字段校验实时算（C4 会随档位翻转） | `app.js: panelAudit()` |
| 板块净映射 | Σ(方向 × strength)，方向由 `mapped_sectors[].direction` 决定 | `app.js: panelEventMatrix()` |
| A-H 分位 | 同一时点 9 只标的的**横截面**排序，不是历史分位 | `app.js: ahRows()` |
| 热力图浓度 | 每列独立归一（列内可比、跨列不可比） | `app.js: heatColor()` / `panelHeatMap()` |

## 4. 设计系统速查

| 项 | 值 | 为什么 |
|---|---|---|
| 底色 | `#18191b` | 石墨，接近黑但不是纯黑，长时间盯盘不刺眼 |
| 面板 | `#222427` | 与底色只差一档调性，**不靠描边分卡片** |
| 动作色 | `#ff4a1f` | 全站唯一装饰色，只标「当前在哪」：顶栏细线、当前时段、导航选中、仪表指针 |
| 涨跌 | `#ff5a3c` / `#43a07e` | A 股口径（红涨绿跌）；永远和 `+/-` 号、单位一起出现，颜色只是冗余编码 |
| 事件方向 | `#ff4a1f` / `#6b93d6` | 红 = 利空、蓝 = 利好，图例写在事件流顶部 |
| 数字 | STIX Two Text + `tabular-nums` | 真等宽数字，读数列能对齐；中文走系统无衬线 |
| 字阶 | 72 / 28 / 20 / 16 / 14 / 13 px | 六级，展示级只给情绪温度 |
| 圆角 | 2px | 一处值，终端感而非卡片感 |

三档响应式：≥1240 用 12 栏错落网格；900—1240 收成整行；≤900 侧栏转顶部标签；≤1024 宽表转卡片；≤820 单列。断点与实测截图见仓库根部 `.taste-skill/`。

## 5. 无障碍与降级

- 跳转链接、`aria-current`（导航/时段）、`aria-pressed`（档位）、`aria-selected`（时段 tab）、`role="tablist"`。
- 所有交互控件都是真 `<button>` / `<a>`，有 `:focus-visible` 焦点环。
- 涨跌与方向都带文字或符号，不靠颜色单独表意。
- `prefers-reduced-motion: reduce` 时全部动画降到 0.001ms，内容不受影响。
- 关闭 JavaScript 时显示提示，并指向同源 JSON。
