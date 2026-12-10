# YF 智能财经百晓生 · 文档索引

用于 dev / design / ops 快速定位交付物。所有路径为绝对路径。

| 文件 | 内容 | 主要读者 | 何时看 |
|---|---|---|---|
| `D:\自动化任务\yf-finance-hub\docs\PRD.md` | 产品定义：用户画像、五专区信息架构、四时段时间轴与自动化 DAG、成功指标 | 全员 | 开工第一份 |
| `D:\自动化任务\yf-finance-hub\docs\data-contract.md` | 7 类实体的 JSON 字段契约（逐字段：类型/含义/示例）、校验规则、演进策略 | dev、design | 写代码/画界面前 |
| `D:\自动化任务\yf-finance-hub\docs\data-sources.md` | 12 个数据源的实测结论、字段映射、换算倍率、限频、降级方案、待验证清单 | ops、dev | 接入数据前 |
| `D:\自动化任务\yf-finance-hub\docs\cross-market-playbook.md` | 21 条规则的联动矩阵（特朗普/A-H 溢价/AI 传导/金流择时），每条含触发条件、窗口、验证指标 | 投研、dev | 写引擎规则前 |
| `D:\自动化任务\yf-finance-hub\docs\architecture.md` | 五层架构、模块清单、调度表、存储、可观测性、ADR | dev、ops | 搭架子前 |
| `D:\自动化任务\yf-finance-hub\docs\commercialization.md` | 内容矩阵、订阅分层与定价、投顾路径、免责声明六版固定文本 | 商务、运营 | 上线前 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture.mmd` | 架构图 Mermaid 源码（5 层 20 模块，模块级真值） | dev | 看全貌 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture-mermaid.svg` | 上面的 Mermaid 渲染产物（已校验可解析） | dev、design | 要矢量图时 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture.html` | 架构概览图（9 节点，浏览器直接打开，无外部依赖） | design、商务 | 5 分钟看懂 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\architecture-preview.png` | 概览图预览 PNG（1400×1000） | 全员 | 转发/截图 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\timeline.mmd` | 四时段时间轴 Mermaid 源码 | 全员 | 理解节拍 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\timeline.svg` | 时间轴渲染产物 | 全员 | 理解节拍 |
| `D:\自动化任务\yf-finance-hub\docs\diagrams\validate-mermaid.html` | `.mmd` 解析校验页（改了图就跑一次，需联网） | dev | 改图后 |

## 阅读顺序建议

1. **新同学**：`architecture.html` → `PRD.md` §3—§5 → `data-contract.md` §0
2. **dev**：`data-contract.md` → `architecture.md` → `data-sources.md` §10（工程规则）
3. **design**：`data-contract.md` §7（report 字段）→ `commercialization.md` §2.4（平台规范）
4. **ops**：`data-sources.md` 全文（尤其 §0 结论表与 §11 待验证清单）→ `architecture.md` §6/§8/§10
5. **投研**：`cross-market-playbook.md` → `PRD.md` §7.2（质量指标）

## 三处最容易踩的坑（先看这三条）

1. **涨停池价格要 ÷1000**：`p:6680` 是 6.68 元。未对账就上线会全表错 3 个数量级（见 `data-sources.md` §3.1）。
2. **北向资金净买入不存在**：2024-08-19 起停止披露，接口里 `NET_BUY_AMT` 恒为 `null`。用 0 填充会静默污染所有择时信号（见 `data-sources.md` §5.2、`data-contract.md` §4.2）。
3. **东财涨停池缺参会静默失败**：不带 `ut` 或 `date` 时返回 `{"rc":102,"data":null}` 且 HTTP 200。必须校验 `rc==0 && data.pool` 非空（见 `data-sources.md` §3.1）。
