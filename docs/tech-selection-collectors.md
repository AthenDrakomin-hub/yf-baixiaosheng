# 数据采集技术选型结论：自研 requests 直连 vs akshare / efinance

| 项 | 值 |
|---|---|
| 文档版本 | v1.0（t3 交付） |
| 调研方法 | `github-tech-optimizer` 技能流程：技术栈扫描 → GitHub 开源方案调研 → 量化对比 → 结论 |
| 结论 | **实时链路自研 requests 直连**；akshare 仅作离线批处理补充（默认关闭，不进实时链路） |
| 代码落地 | `yf/http.py`（文件头写有简版结论）、`yf/collectors/*`、`config/sources.yaml` |

---

## 1. 技术现状诊断（Step 1）

项目已有的技术栈（扫描 `docs/` + 环境实测）：

| 维度 | 现状 | 结论 |
|---|---|---|
| 语言/运行时 | Python 3.13.11（miniconda） | 锁定 |
| 已装库 | requests 2.32.5、pandas 3.0.1、PyYAML 6.0.3、tzdata | 够用，无需新增 |
| 硬约束 | 只能用 requests / pandas / 标准库，**禁止需编译的重依赖** | 排除 py-mini-racer、lxml、TA-Lib 一类 |
| 数据契约 | `docs/data-contract.md` 冻结 7 实体，字段名/单位/比率口径/null 语义全部写死 | 采集层必须精确产出，不接受「库给什么用什么」 |
| 已关闭的坑 | 涨停池需 `ut+date`（缺参 rc=102）、龙虎榜需 `filter=`、涨停池价格 ×1000、港股价格 ×1000、北向净买入已不可得 | 这些是「按源写死口径」，直连最省事 |
| UI/设计系统 | 不涉及（本任务无前端交付） | 视觉走查不适用 |

**现状问题**：T1 的实测结论（`data-sources.md` §11）里有 12 项待验证，说明这些免费源本身
不稳（路径改版、字段为 null、限频 429）。采集层的核心难点不是「怎么发请求」，而是
**降级、限频、口径防御、可复现**——这四点第三方库都不给。

---

## 2. 调研结论（Step 2 + Step 3）

### 2.1 候选方案量化对比

| 维度 | 自研 requests 直连（**采用**） | akshare | efinance | tushare |
|---|---|---|---|---|
| 定位 | 本项目自建适配器 | 开源财经接口聚合库 | 东财数据封装库 | 积分制数据服务 |
| Star | —（本项目） | **23k**（fork 4k） | **4.1k**（fork 757） | — |
| 最近更新 | 本仓库持续维护 | 活跃（最新 1.17.84，pushed 10 天内） | 活跃（最新 0.5.9，月下载 44,917） | 服务型 |
| 提交人数 | — | 社区（多） | **2 人 / 71 commits** | 官方 |
| 依赖体积 | requests（已装） | pandas + lxml + openpyxl + py-mini-racer(可选) + tqdm…，纯 Python 但很重 | pandas 版本区间偏旧 | 需注册+积分 |
| 费用 | 0 | 0 | 0 | **积分换频次（捐款制）→ 排除** |
| 与 pandas 3.0.1 兼容 | 无耦合 | 需验证（其依赖链含 pandas 上限） | **高风险**（依赖旧 pandas 行为） | — |
| 字段命名 | 契约字段，一处定义 | 自己的中文列名，需再映射一层 | 同 | 同 |
| 单位口径 | 自己控（手/股、元/万、百分数） | 由库决定，跨接口不一致 | 由库决定 | 由库决定 |
| 限频/退避/熔断 | `yf/http.py` 统一实现，按源配 | 库内部实现，改不动 | 无 | 平台侧限 |
| 主备切换 | `config/sources.yaml` 写死顺序 | 无此概念 | 无此概念 | 无此概念 |
| 离线 fixture | 天然（抓一次落盘） | 需自己包一层 | 需自己包一层 | 需自己包一层 |
| 接口改版时 | 改一处 YAML/解析 | 等上游发版 | 等上游发版（2 人维护） | 等官方 |
| 覆盖广度 | 本项目所需 12 源全覆盖（已实测） | **更广**（复权、板块成分、财报、宏观） | 窄（东财系） | 广 |

**排除规则命中**：tushare 属「核心功能付费/积分门槛」→ 直接排除（技能 Step 2 排除规则第 1 条）。
efinance 仅 2 名提交者、依赖旧 pandas → 维护度与兼容性双风险。

### 2.2 推荐方案：自研 requests 直连

**推荐理由（按权重）**

1. **契约刚性**（权重最高）：`data-contract.md` 对 7 个实体逐字段定义，连「比率是百分数不是小数」
   「null ≠ 0」「成交量单位是手」都写死了。用 akshare 拿到的 DataFrame 要再做一层映射+单位换算，
   代码量与自研解析相当，却多了一个不可控依赖。
2. **降级链是刚需**：契约 §10.4 要求「主源 → 备源 → last-good → fixture → data_gaps」五级降级，
   还要 429 不计熔断、熔断 30min、令牌桶限频、抖动。这些只能自己实现（`yf/http.py` 240 行）。
3. **源口径已实测清楚**：T1 已把每个源的坑挖出来（缺 ut → rc=102、涨停池 ×1000、港股 ×1000、
   北向 null），直连只需照单实现；用库反而要逆向它的封装去看它有没有处理这些坑。
4. **可复现与离线**：t5（引擎）/t7（集成）要在无网环境跑通，必须落真实快照 fixture。
   自研天然支持；库方案要自己再包一层。
5. **依赖风险**：本项目跑在客户的 Windows + 固定 conda 环境里，pandas 3.0.1 已装。
   akshare/efinance 都有 pandas 版本区间约束，装进来可能降级 pandas —— 这个代价远大于收益。

**不推荐 akshare 做实时链路，但保留离线用途**：akshare 的覆盖广度确实更强（复权价、
板块成分股、财报三张表、宏观、期货），这些**不是本项目采集层的 P0**。已在
`config/sources.yaml` 留开关位：

```yaml
supplementary:
  enable_akshare: false
  note: "两融/板块成分股/财报若需要更广覆盖，用 akshare 做离线批处理；实时链路保持自研直连"
```

**迁移/实施成本**：自研方案已在本任务落地（约 2,300 行含配置），无迁移成本；
若改用 akshare 需额外 1.5—2 人日做字段映射与单位归一，且仍缺降级/限频/熔断。

**风险与注意事项**

| 风险 | 处理 |
|---|---|
| 免费源随时改版（本次实测已发现 4 处路径失效） | 所有解析走 `yf/mapping.py` 配置驱动 + 防御式取值；`scripts/probe_sources.py` 一键复测 |
| 单 IP 限频（本次实测 pz>100 → 502，密集请求 → 502/超时） | 令牌桶按 host 限速 + 指数退避 + 熔断 30min + 抖动 |
| 北向净买入不可得 | 按契约 §4.2 输出 `net_amount=null` + `net_buy_available=false`，**禁止 0 填充** |
| 两融无公开源 | 人工 CSV 兜底入口，默认关闭，不造假数据 |

---

## 3. 执行计划（已落地，Step 4 已完成）

| # | 交付 | 状态 |
|---|---|---|
| 1 | `yf/config.py` 配置加载 + 环境变量覆盖 | ✅ |
| 2 | `yf/http.py` 会话复用/UA/超时/指数退避/令牌桶/gzip/fallback | ✅ |
| 3 | `yf/mapping.py` 字段映射引擎（配置驱动） | ✅ |
| 4 | `yf/cache.py` 三层落盘（当日缓存/last-good/fixture） | ✅ |
| 5 | `yf/rules.py` 板块词表/席位类型/事件强度 | ✅ |
| 6 | 四个适配器：`a_share` / `hk` / `news` / `events` | ✅ |
| 7 | `config/sources.yaml`（27 源 + 11 数据种类 + 字段映射） | ✅ |
| 8 | `config/rules/{sectors,seat_type,event_mapping}.yaml` | ✅ |
| 9 | `scripts/collect_check.py` 逐源健康检查 | ✅ |
| 10 | `scripts/probe_sources.py` 待验证清单实测器 | ✅ |
| 11 | `data/fixtures/` 真实抓取基线 | ✅ |

---

## 4. 清理清单

| 项 | 处理 |
|---|---|
| 未引入 akshare / efinance / tushare | 无需清理（从未加入依赖） |
| `data-sources.md` 里已失效的路径（`/nodeapi/telegraphList`、`/briefing-room/feed/`、`133.HKDCNY`、`np-listapi`） | 已在 `config/sources.yaml` 置 `enabled: false` 并写 `disabled_reason`，代码不再引用 |
| 两融东财报表名尝试 | 已放弃，改人工 CSV（`data/manual/margin_daily.csv`） |
| 临时探针脚本 | 只在系统临时目录（未进仓库）；正式替代品是 `scripts/probe_sources.py` |

---

## 5. 一句话结论

**不要为了「少写几行 HTTP」引入一个会拖慢依赖树、还要再包一层映射的库。**
采集层的价值在降级、限频、口径防御与可复现，这四件事只能自研；先用 `requests` 直连把
12 个源吃透，需要更广覆盖时再用 akshare 做**离线**补充（开关已留）。

### 引用来源

- [akshare（deps.dev: 23k stars / 4k forks / 1.17.84）](https://deps.dev/pypi/akshare/1.17.84)
- [efinance（4,090 stars / 757 forks / 0.5.9 / 月下载 44,917）](https://packages.ecosyste.ms/registries/pypi.org/packages/efinance)
- [efinance（Snyk: 3,886 stars）](https://security.snyk.io/package/pip/efinance)
- [tushare 积分与频次权限对应表（付费/积分门槛）](https://tushare.pro/document/1?doc_id=290)
