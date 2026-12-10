# JSON 输出契约（脚本间机器接口）

| 项 | 值 |
|---|---|
| 版本 | v1.0（2026-12-10） |
| 适用范围 | `scripts\*.py` 中所有支持 `--json` 的 CLI |
| 自检命令 | `python scripts\json_contract_check.py [--verbose]`（退出码 0=全过 / 1=有脚本违约 / 2=参数错） |
| 强制校验 | 首字节非 BOM、`json.loads` 成功、顶层含 `tool` 与 `version` |

---

## 1. BOM 政策（硬约束）

**所有 `--json` 输出必须是 UTF-8 无 BOM。** 首个字节必须是 `0x7b`（`{`）。

- 实现方式：`sys.stdout.buffer.write(text.encode("utf-8") + b"\n")`，绕开平台默认编码与 BOM；
- **禁止**用 PowerShell `>` 或 `Out-File` 做验收（它们会写 UTF-16/带 BOM），验收一律用 `cmd /c "... > file"` 或 `subprocess` 抓 bytes；
- 消费端**不许**用 `utf-8-sig` 兜底：兜底会把 BOM 问题藏起来，换个消费者（CI、Excel Power Query、别的语言）立刻炸；
- PowerShell 管道 `python x.py --json | python -c ...` 也不可靠（管道会转码），验收用 `subprocess`。

## 2. 两个开关，不许混用

| 开关 | 输出 | 用途 |
|---|---|---|
| `--json` | **单行紧凑**（`separators=(",", ":")`） | 机器读（run_day、CI、jq） |
| `--json-pretty` | 缩进 2 空格 | 人读、排查 |
| 不带 `--json*` | 文本模式 | 人读；**文本内容不随 JSON 改动而变化** |

`compliance_lint` 与 `template_check` 两个开关都支持；`distribution_log report`、`weekly_review` 只有 `--json`（紧凑由实现决定，均可被 `json.loads` 直接解析）。

## 3. 各脚本 JSON 契约

| 脚本 | 顶层 `tool` | `version` | 稳定字段（**不可变**） | 可变字段（下游必须容忍新增/扩展） |
|---|---|---|---|---|
| `template_check.py` | `template_check` | `1.0.0` | `passed`、`strict`、`summary.errors/warnings/infos`、`matrix[].position/render_state/required` | `findings[]` 的附加键（如 `exempt_reason`）、`summary` 新增计数（`s10_*`、`s11_*`）、`matrix` 新增列 |
| `compliance_lint.py` | `compliance_lint` | `1.0.0` | `passed`、`strict`、`summary.errors/warnings/infos`、`findings[].rule/level/file/line` | `findings[]` 的 `message/excerpt/exempt_reason`、`files[]` 结构、`summary.by_rule` 键集合 |
| `distribution_log.py`（`report`） | `distribution_log` | `1.0.0` | `ok`、`total/published/failed/pending`、`success_rate` | `by_platform`/`by_zone`/`error_codes` 的具体键 |
| `weekly_review.py` | `weekly_review` | `1.0.0` | `ok`、`week`、`file`、`total`、`success_rate` | `required_coverage`、`missing_required`、后续新增的统计键 |

**版本语义**：`version` 是脚本自身版本（`MAJOR.MINOR.PATCH`）。破坏性变更（删字段、改类型、改语义）必须升 `MAJOR`，并在本文档记一行变更说明；新增字段升 `MINOR`。下游按 `tool + version` 分支适配，不靠字段存在性猜。

## 4. 自检输出样例

```
PASS  template_check: 首字节=0x7b, json.loads ok, tool=template_check, version=1.0.0
PASS  compliance_lint: 首字节=0x7b, json.loads ok, tool=compliance_lint, version=1.0.0
PASS  distribution_log: 首字节=0x7b, json.loads ok, tool=distribution_log, version=1.0.0
PASS  weekly_review: 首字节=0x7b, json.loads ok, tool=weekly_review, version=1.0.0

共 4 个脚本，通过 4，失败 0
结论：PASS
```

自检会在临时目录里造 3 天回执（含一条 failed），保证 `distribution_log`/`weekly_review` 走的是**有数据**分支，而不是只验证空数据路径。

## 5. 给 run_day 的接入约定

1. 调 `--json`（紧凑），`subprocess.run(capture_output=True)` 拿 `bytes`，先断言 `stdout[0] != 0xef`；
2. `json.loads(stdout.decode("utf-8"))`；
3. 断言 `payload["tool"] == "template_check"`（或对应脚本名）且 `version` 以 `1.` 开头；
4. 用 `summary.errors/warnings` 做闸门判断，用 `findings[]` 写 run-log（rule/level/file/line 四列稳定）；
5. 发布前跑一次 `json_contract_check.py`，退出码非 0 直接中止发布会话。

## 6. 已知边界

| 项 | 说明 |
|---|---|
| `distribution_log append --json` | 输出不含 `tool/version`（写入确认结构），**不在本契约范围**；机器应读 `report` 子命令 |
| 空数据分支 | `distribution_log report` 无数据时仍输出 JSON（`ok:false` + `reason`），`weekly_review` 无数据时退出码 1 且不产出 JSON |
| 文本模式 | 有人读格式（含中文对齐、`｜` 分隔），**不承诺稳定**，机器请走 `--json` |
| 大 payload | `template_check --json` 约 7KB、`compliance_lint` 约 6.5KB；`--json-pretty` 会膨胀到 10 倍，别用在管道里 |
