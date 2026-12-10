# 分发回执字段规范（distribution-log.csv v1）

| 项 | 值 |
|---|---|
| 版本 | v1.0（G11 裁决：v1 不进数据契约，落 CSV） |
| 文件 | `output/{YYYY-MM-DD}/distribution-log.csv`，一天一个文件 |
| 编码 | UTF-8 **无 BOM**（默认）；需要 Excel 双击直开时加 `--bom` 写 UTF-8 with BOM |
| 写入方 | `scripts/distribution_log.py append`（分发层在每次推送后调用一次） |
| 读取方 | `distribution_log.py report`、`weekly_review.py`、运营手工对账 |
| 行数 | 一行 = 一个 (栏目位 × 平台 × 消息) 的投递结果；同键重复写入是更新，不新增 |

---

## 1. 字段表（7 必填 + 2 可选）

| # | 列名 | 类型 | 枚举 / 约束 | 示例 | 谁写 |
|---|---|---|---|---|---|
| 1 | `zone` | string | `a_share` / `hk_stock` / `trump` / `ai` / `money_flow` | `a_share` | 分发层（按 report.zone） |
| 2 | `slot_id` | string | `位01`—`位20`，共 20 个；非法值直接拒绝 | `位16` | 分发层（按栏目位） |
| 3 | `platform` | string | `wechat` / `xiaohongshu` / `x` / `video` | `wechat` | 分发层 |
| 4 | `msgid` | string | 平台返回的消息 ID；平台无回执时用 `平台-日期-序号` | `wx-20261210-01` | 分发层 |
| 5 | `published_at` | datetime | ISO 8601 带时区（Asia/Shanghai） | `2026-12-10T18:00:12+08:00` | 分发层（实际发出时间） |
| 6 | `status` | enum | `published` / `failed` / `pending` | `published` | 分发层 |
| 7 | `error_code` | string | 失败时**必填**；成功时为空 | `E_UPLOAD_TIMEOUT` | 分发层 |
| 8 | `url` | string | 可选，成品可访问链接 | `https://mp.weixin.qq.com/s/xxx` | 分发层 |
| 9 | `note` | string | 可选，补充说明（如「补发第 2 版」） | `补发 v2` | 运营 |

**为什么是这 7 列**：`zone/slot_id` 定位栏目位，`platform/msgid` 定位渠道与消息，`published_at/status` 回答「什么时候发、成没成」，`error_code` 回答「没成是为什么」。归因需要的阅读/涨粉/订阅数**不在**这张表里——那些是另一份 `metrics.csv`（见 `ops-execution-pack.md` §3.5），两者用 `(slot_id, platform)` 关联。

---

## 2. 幂等与冲突规则

**幂等键**：`(slot_id, platform, msgid)` 三元组。

| 场景 | 行为 |
|---|---|
| 同键第一次写入 | 追加一行，`action=appended` |
| 同键再次写入（内容相同） | 覆盖该行，`action=updated`，**不新增行** |
| 同键从 `pending` → `published`/`failed` | 更新 `status` 与 `error_code`（允许的升级） |
| 同键从 `published` → `pending` | 拒绝回退：保留 `published`（已发布不能变回待发） |
| 同键从 `failed` → `published`（补发成功） | 更新 `status`，并**清空 `error_code`**（避免「成功但带错误码」自相矛盾） |
| 同一 `slot_id` 换 `msgid`（重发第二版） | 视为新消息，新增一行；在 `note` 写「补发 v2」 |
| 同一 `msgid` 换平台 | 不同键，各记一行 |

**校验（不合法一律退出码 2，不写盘）**

1. `slot_id` 必须是 `位01`—`位20`；`位21` 会报「--slot 非法：位21（合法范围 位01—位20）」；
2. `status` 必须是三枚举之一；
3. `status=failed` 必须给 `--error-code`，否则失败无法归因；
4. `zone`/`platform` 必须在枚举内。

**写入方式**：先写 `.csv.tmp` 再原子替换，进程被杀不会留下半行。并发下最后写入者胜（同键），跨进程并发不在 v1 支持范围（分发层串行调用）。

---

## 3. 与 G11 / 数据契约的关系

| 层 | 形态 | 版本 | 说明 |
|---|---|---|---|
| v1（当前） | `output/{date}/distribution-log.csv` | 无版本号，字段表以本文为准 | 不进 `data-contract.md`；`report.rendered` 只记本地文件路径 |
| v2（评估中） | `distribution` 实体（JSON Lines，信封同 §0.2） | `schema_version 2.0.0` | 升主版本，需双写一个交易日再切换；字段：`report_id`/`platform`/`post_id`/`published_at`/`status`/`error_code`/`url` |

**边界**：CSV 是**运维回执**，不是报告内容；`report.conclusion` 等结论字段永远不依赖它。反过来，周报与加投/停投判定依赖它——所以「发了没记」等于归因断链，分发层必须写。

---

## 4. CLI 用法与退出码

```bat
:: 写一条回执
python scripts\distribution_log.py append --zone a_share --slot 位16 --platform wechat ^
  --msgid wx-20261210-01 --status published --url https://mp.weixin.qq.com/s/xxx --date 2026-12-10

:: 失败要带错误码
python scripts\distribution_log.py append --zone ai --slot 位19 --platform video ^
  --msgid vid-20261210-01 --status failed --error-code E_UPLOAD_TIMEOUT --date 2026-12-10

:: 只演练不写盘
python scripts\distribution_log.py append ... --dry-run

:: 聚合
python scripts\distribution_log.py report --date 2026-12-10
python scripts\distribution_log.py report --range 2026-12-10:2026-12-16 --json

:: 周报
python scripts\weekly_review.py --week 2026-W50
python scripts\weekly_review.py --date 2026-12-10 --json
```

| 退出码 | 含义 |
|---|---|
| 0 | 成功：append 已写入/已更新；report 有数据并完成统计；周报已生成 |
| 1 | 无数据：目标日期/区间没有 CSV、文件只有表头、或该周没有任何记录（**给提示，不抛栈**） |
| 2 | 参数或校验错误（slot/status/platform/zone 非法、range 格式错误、failed 缺 error_code） |

`--json` 输出 UTF-8 JSON：`append` 返回 `{action,file,rows,row}`；`report` 返回 `{ok,range,files,missing_dates,total,published,failed,pending,success_rate,by_platform,by_zone,error_codes,distinct_slots}`。

---

## 5. 周报口径（weekly_review.py）

| 指标 | 口径 | 缺数时 |
|---|---|---|
| 发布量 / 成功率 | `published ÷ 总记录`，按平台与整体各算一次 | 成功率照算（0 记录不出周报） |
| 专区对齐率 | 该专区有回执的位 ÷ 该专区 4 位 | — |
| 必出位覆盖 | 14 个必出位中有回执的数量 | 缺的列进「下周建议」 |
| Top / Flop | 按 `metrics.csv` 的 24h 完读率（无则落地页点击）排序，Top3/Flop3 | **不做排序**，写「指标缺失，本期不排序」，不造假数据 |
| 下周建议 | 规则生成：必出位缺口、pending 未结、平台失败率 >10%、指标缺失/覆盖不足 | — |

输出路径：`output/weekly/{YYYY-Www}.md`（ISO 周，周一到周日）。

---

## 6. 对账方式

**Excel**：`数据 → 从文本/CSV` 导入，分隔符逗号，编码选 UTF-8；若中文乱码，用 `--bom` 重写当天的 CSV 后再导入（BOM 只影响编码识别，不改内容）。建议用数据透视表：行 `slot_id`、列 `status`、值计数。

**脚本对账**（三行就能跑）：

```python
import csv, collections, pathlib
rows = [r for p in pathlib.Path("output").glob("*/distribution-log.csv")
          for r in csv.DictReader(p.open(encoding="utf-8"))]
print("总记录", len(rows))
print("成功率", round(sum(r["status"] == "published" for r in rows) / len(rows) * 100, 2), "%")
print(collections.Counter(r["error_code"] for r in rows if r["status"] == "failed"))
```

**与 metrics.csv 关联**：`(slot_id, platform)` 两列做 join，`window` 取 `24h` 或 `72h`。两边条数不一致时，以回执为准（有发布才该有指标），多出的指标行视为脏数据。

**日常检查（每天 19:30）**：当天 20 个栏目位的回执是否齐全 → `report --date` 看 `distinct_slots`；有 `pending` 的当天必须结清；`failed` 的要有人认领。

---

## 7. 已知限制（v2 再解）

1. 无版本列：字段变了只能靠本文追溯，v2 进契约后由 `schema_version` 承担；
2. 无并发控制：多进程同时写同一天文件可能互相覆盖，分发层需串行；
3. 无 `report_id`/`version` 列：同一篇重发只体现在 `note` 文本里，v2 用 `report_id + version` 结构化；
4. 无删除语义：写错只能覆盖或人工改行，不做 tombstone。
