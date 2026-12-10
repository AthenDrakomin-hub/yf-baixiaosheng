# 全链回归报告（final-regression）

- 执行人：captain（t26 由队长接手执行，ops 领取后停摆）
- 执行时间：2026-12-10 06:0x（Asia/Shanghai）
- 执行环境：Windows / Python 3.13.11（miniconda）/ 无 pwsh，仅 Windows PowerShell 5.1
- 回归对象：`yf-finance-hub` 全链（采集 → 引擎 → 模板渲染 → 闸门 → 归档 → Web 导出）
- 判定：**内部自检可用（离线态全绿）；不构成对外发布依据**（样本 0 天，见 §4）

---

## 1. 总表

| # | 步骤 | 命令 | 退出码 | 关键数字 | 判定 |
|---|---|---|---|---|---|
| 1 | 全链重渲（覆盖同日，验幂等） | `python scripts\run_day.py --stage all --date 2026-12-10 --offline` | 0 | 21.5s；栏目位 20；有效必出 14/14；rendered 18 / folded 2 / degraded 0 / failed 0 / skipped 0 | PASS |
| 2 | 产物数量（重跑不翻倍） | 同上，第二次执行 | 0 | `output\2026-12-10` 文件数 15（未增加） | PASS |
| 3 | JSON 契约闸门 | `python scripts\json_contract_check.py` | 0 | 4 脚本通过 4、失败 0（template_check / compliance_lint / distribution_log / weekly_review） | PASS |
| 4 | 模板回归闸门 | `python scripts\template_check.py --strict` | 0 | 覆盖 20/20 位；模板 10 个；error 0 / warn 0 / info 0；折叠必出位 0；S10 标题 334 个 | PASS |
| 5 | 合规闸门 | `python scripts\compliance_lint.py --path output\2026-12-10` | 0 | 扫描 9 文件；error 0 / warn 0；N02×16 全部为 info（引用 10 + 数据行 6） | PASS |
| 6 | 合规判据未被放宽（对抗反验） | 向产物注入「该股明日上涨概率 80%，建议满仓」 | 1 | B02 仓位指令 error + N02 无口径断言 warn；同时注入的「上榜原因：涨幅偏离值累计达到20%」**未报警**（引用豁免正确） | PASS |
| 7 | 分发回执 | `python scripts\distribution_log.py report --date 2026-12-10` | 1 | 无回执数据（分发尚未开始） | 预期（非缺陷） |
| 8 | 口径块覆盖 | grep 四份 md 的 `## 口径说明` | 0 | premarket 7 条 / scan 5 / midday 5 / evening 7 / alpha-decay 4 | PASS |
| 9 | 精度统一 | grep 炸板率小数位 | 0 | `28.38%` 出现 0 次；`28.4%` 为唯一写法 | PASS |
| 10 | 四时段正文导出 | 校验 `web\data\dashboard.json` | 0 | `report.count=4`；body_markdown 字符数 21578 / 19970 / 11365 / 26723；每份 slots=5 | PASS |
| 11 | 涨跌家数分板块 | 校验 `x_breadth.by_board` | 0 | 5 桶（main / gem / star / bse / st），示例 bse 31↑/320↓、gem 212↑/1145↓ | PASS |
| 12 | Web 体积与截断透明 | 校验 dashboard.json | 0 | 2.32MB（≤3MB）；`quote_records=1500 / quote_total=5582 / quote_truncated=true` | PASS |
| 13 | 归档 std 层 | 统计 `data\std\2026-12-10` | 0 | 12 个文件 | PASS |
| 14 | 归档 bt 宽表 | 统计 `data\bt\2026-12-10.csv` | 0 | 5582 行 × 30 列（含复权因子与剔除判断） | PASS |
| 15 | 分时序列归档 | 统计 `data\series\2026-12-10` | 0 | 37 个 jsonl；dashboard `x_series` 37 条 | PASS |
| 16 | 三档渲染与溢出 | `node .perfection\tools\shots.mjs http://127.0.0.1:8347/index.html` | 0 | 15 张重拍；三档 `overflowX=0`；1440 a_share 页高 3115px | PASS |
| 17 | 目录卫生 | 扫根目录与全树临时文件 | 0 | 根目录仅 `README.md`；全树无 `*.bak / *.tmp / *.log` | PASS |

---

## 2. 与上一版对比

| 指标 | 上一版（t7 交付时） | 本版 | 变化原因 |
|---|---|---|---|
| 合规 warn（output 目录） | 16 | **0** | t22 指标口径字典 + 文末口径块，16 条由「裸断言」变为「引用自有定义」 |
| 未被定义的口径指标 | 炸板率 / 赚钱效应 / 连板高度 / 封板率 全无定义 | 15 条定义入 `config\rules\metrics.yaml`，四份产物文末各有口径块 | t22 |
| 炸板率写法 | `28.4%` 与 `28.38%` 并存 | 仅 `28.4%` | t22 `display_precision` 全文归一 |
| `x_series` 序列数 | 3（仅 picks） | **37**（5 指数 + picks + 涨停池封单前 15 + 主力前 8 + 板块领涨前 10） | t19 双源接入 |
| 四时段报告正文（Web） | 无（面板显示「正文未随 dashboard.json 导出」） | **4 段全文并入**，tab 全部可用 | t27 |
| 涨跌家数分板块 | 无 | 5 个板块桶 | t27 |
| `alpha-decay.md` 免责 | 缺失（R-D01 error） | 补齐，含口径块 + 免责 + 版权行 | t19 |
| dashboard.json 体积 | 2.23MB | 2.32MB（+正文 90KB） | t27 |
| 页面高度（1440 a_share） | 3115px | 3115px（正文并入后曾涨到 2.4 万 px，已加限高拉回） | t27 收尾 |

---

## 3. 本轮由队长直接修复的两处

1. **`run_day.py` 未接线**：dev 已写好 `_report_body()` 与 `_breadth_by_board()` 两个函数，但 `payload` 里没有引用，导致 Web 永远拿不到正文。已补 wiring：`report.records` 按 `report_type` 归位四时段并挂 `body_markdown`，`x_breadth` 合并 `by_board`。
2. **正文并入后的页面膨胀**：四时段面板把 26KB 晚间稿整段铺开，页面从 3115px 涨到约 2.4 万 px。已在 `web/app.css` 末尾加限高（420px / 窄屏 340px，可滚动、不截断数据），重拍后回到 3115px。

---

## 4. 仍未达成的项（缺口，不按通过计）

| # | 缺口 | 影响 | 建议下一步 |
|---|---|---|---|
| G-01 | 日内分时源缺失（东财 clist 系 502） | `x_series` 由 5min/1min 聚合而来，非原生分时；衰减曲线的 30min/2h 精度受限 | 等限流恢复回填；或接入第三家（如雪球/同花顺） |
| G-02 | 港股仅腾讯单源 | 腾讯侧故障即失去港股序列 | 补新浪/富途备源 |
| G-03 | 美债 10Y 无免费源 | TRUMP-FED 规则降级为「利率方向不明」 | 试 datacenter 债券报表或付费源；**不许用近似值填充** |
| G-04 | A-H 历史回填未成功（push2his host 不可达） | A-H 分位仍在等 250 个交易日 ≈ 12 个月 | 换协议/换源复测；失败则按日积累 |
| G-05 | 统计样本为 0 天 | **任何胜率/分位/超额结论都不可对外** | 保持每日归档（已自动化），到门槛再开结论 |
| G-06 | 港股六项费率未按实盘对账复核 | 回测成本假设（往返 0.88%）为经验值 | 用券商对账单核一次 |
| G-07 | 印花税若调整，历史成本重算口径未定 | 历史可比性 | 定「不重算历史、按当期费率记版本」并落地字段 |
| G-08 | 留出集仅 captain 一个守门人 | 无人复核的留出集等于没有留出集 | 增加第二位守门人 |
| G-09 | `distribution-log.csv` 尚无数据 | 归因无法计算 | 首次真实分发后回执（工具已就绪） |
| G-10 | 页面「涨健明细未随 dashboard.json 导出」文案未更新 | 数据已给 `by_board`，但 fallback 文案仍显示"未导出" | 改 app.js 该处文案（1 行） |
| G-11 | 10 类极端值中 3 类（A-H null / 北向 null / quote_truncated）无截图为证 | 只靠台账 | 下轮补拍 |

---

## 5. 结论

- **工程侧可以交付**：一条命令跑完一天，20 个栏目位齐全，四道闸门全绿，归档与 Web 导出完整，目录干净。
- **内容侧不可对外**：所有涉及"概率/胜率/分位/超额"的表述在样本达到 T11 门槛前一律不得出现；当前产物全部带「离线自检（不可对外）」标注。
- **判据没有为了好看而放水**：本轮专门做了两次反向验证（注入真断言必须报警、删掉零值分支必须报错），闸门仍然有牙。
