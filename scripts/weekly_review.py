#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""weekly_review.py — 读一周的分发回执与回收指标，生成 Markdown 周报（仅标准库）

数据来源
    output/{date}/distribution-log.csv   分发热记（G11 v1，distribution_log.py 写入）
    output/{date}/metrics.csv            24h/72h 回收指标（ops-execution-pack §3，人工或采集脚本填）
    读不到的指标一律留「—」，不做任何估算。

用法
    python scripts\\weekly_review.py --week 2026-W50
    python scripts\\weekly_review.py --date 2026-12-10

输出
    output/weekly/2026-W50.md

退出码
    0  周报已生成（有回执数据）
    1  该周没有任何 distribution-log.csv（不做空周报）
    2  参数错误
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TOOL_VERSION = "1.0.0"
CST = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]

# 必出 14 位（PRD §3）；条件位 04/08/09/12；静默位 13/14 不单独发
REQUIRED_SLOTS = ("位01", "位02", "位03", "位05", "位06", "位07", "位10",
                  "位11", "位15", "位16", "位17", "位18", "位19", "位20")
CONDITIONAL_SLOTS = ("位04", "位08", "位09", "位12")
SILENT_SLOTS = ("位13", "位14")
ALL_SLOTS = tuple(f"位{i:02d}" for i in range(1, 21))
ZONE_OF = {**{s: "a_share" for s in ("位01", "位06", "位11", "位16")},
           **{s: "hk_stock" for s in ("位02", "位07", "位12", "位17")},
           **{s: "trump" for s in ("位03", "位08", "位13", "位18")},
           **{s: "ai" for s in ("位04", "位09", "位14", "位19")},
           **{s: "money_flow" for s in ("位05", "位10", "位15", "位20")}}


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def week_bounds(spec_week: str | None, spec_date: str | None) -> tuple[date, date, str]:
    if spec_week:
        year_s, _, week_s = spec_week.partition("-W")
        monday = date.fromisocalendar(int(year_s), int(week_s), 1)
    else:
        d = date.fromisoformat(spec_date) if spec_date else datetime.now(CST).date()
        monday = d - timedelta(days=d.weekday())
    sunday = monday + timedelta(days=6)
    iso = monday.isocalendar()
    label = f"{iso.year}-W{iso.week:02d}"
    return monday, sunday, label


def num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def fmt(v) -> str:
    return "—" if v is None or v == "" else str(v)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(prog="weekly_review.py", description="分发与回收周报")
    ap.add_argument("--week", default="", help="ISO 周，如 2026-W50")
    ap.add_argument("--date", default="", help="该周任意一天 YYYY-MM-DD")
    ap.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true", help="stdout 输出 JSON 摘要（仍写 Markdown）")
    ap.add_argument("--version", action="version", version=f"weekly_review {TOOL_VERSION}")
    args = ap.parse_args(argv)

    try:
        monday, sunday, label = week_bounds(args.week or None, args.date or None)
    except (ValueError, TypeError) as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2

    days = [monday + timedelta(days=i) for i in range(7)]
    logs: list[dict] = []
    have_days: list[str] = []
    for d in days:
        rows = read_csv(args.root / "output" / d.isoformat() / "distribution-log.csv")
        if rows:
            have_days.append(d.isoformat())
            for r in rows:
                r["_date"] = d.isoformat()
                logs.append(r)

    if not logs:
        print(f"该周无回执：{monday} 至 {sunday} 没有找到任何 distribution-log.csv 记录")
        return 1

    # 回收指标
    metrics: list[dict] = []
    for d in days:
        metrics.extend(read_csv(args.root / "output" / d.isoformat() / "metrics.csv"))
    metric_by_key: dict[tuple[str, str], dict] = {}
    for m in metrics:
        if (m.get("window") or "24h") != "24h":
            continue
        key = (m.get("slot_id", ""), m.get("platform", ""))
        metric_by_key[key] = m

    total = len(logs)
    published = sum(1 for r in logs if r.get("status") == "published")
    failed = sum(1 for r in logs if r.get("status") == "failed")
    pending = sum(1 for r in logs if r.get("status") == "pending")
    success_rate = round(published / total * 100, 2)

    by_platform: dict[str, Counter] = {}
    for r in logs:
        c = by_platform.setdefault(r.get("platform", ""), Counter())
        c["total"] += 1
        c[r.get("status", "")] += 1
    errs = Counter(r.get("error_code") or "(未填)" for r in logs if r.get("status") == "failed")

    slots_seen = {r.get("slot_id", "") for r in logs if r.get("slot_id")}
    missing_required = [s for s in REQUIRED_SLOTS if s not in slots_seen]
    covered_required = len(REQUIRED_SLOTS) - len(missing_required)
    skipped = [s for s in ALL_SLOTS if s not in slots_seen]

    # Top/Flop：仅当有 24h 指标时排序，否则留空
    ranked: list[tuple[float, str, str, dict]] = []
    for r in logs:
        key = (r.get("slot_id", ""), r.get("platform", ""))
        m = metric_by_key.get(key)
        if not m:
            continue
        score = num(m.get("finish_rate")) or num(m.get("landing_clicks"))
        if score is None:
            continue
        ranked.append((score, r.get("slot_id", ""), r.get("platform", ""), m))
    ranked.sort(key=lambda x: -x[0])
    top = ranked[:3]
    flop = ranked[-3:][::-1] if len(ranked) >= 3 else []

    suggestions: list[str] = []
    if missing_required:
        suggestions.append(f"必出位缺口：{'、'.join(missing_required)}——下周逐位确认是「未触发」还是「漏发」，漏发需在 run-log 标 failed 并补发。")
    if pending:
        suggestions.append(f"有 {pending} 条 pending 回执，发布后立即补写 status=published/failed，否则成功率失真。")
    for pf, c in by_platform.items():
        if c["total"] >= 3 and c["failed"] / c["total"] > 0.1:
            suggestions.append(f"{pf} 失败率 {c['failed']}/{c['total']} 超过 10%，先查该平台发布链路与 error_code 分布。")
    if not metrics:
        suggestions.append("本周无 metrics.csv，§3 的 24h/72h 判定线无法执行：下周起每天 19:30 补录，缺数填 n/a 不留空。")
    elif len(metrics) < total:
        suggestions.append(f"指标覆盖 {len(metrics)}/{total} 条，补齐后再判加投/停投。")
    if not suggestions:
        suggestions.append("本周无结构性异常，按既有排期执行；下周只调整 3 个变量（标题句式/封面/首句长度）。")

    lines: list[str] = []
    lines.append(f"# 分发周报 {label}（{monday} 至 {sunday}）\n")
    lines.append(f"| 项 | 值 |\n|---|---|")
    lines.append(f"| 有数据的日期 | {len(have_days)}/7（{', '.join(have_days)}） |")
    lines.append(f"| 总记录 | {total} |")
    lines.append(f"| published / failed / pending | {published} / {failed} / {pending} |")
    lines.append(f"| 成功率 | {success_rate}% |")
    lines.append(f"| 覆盖栏目位 | {len(slots_seen)}/20（必出位 {covered_required}/14） |")
    lines.append(f"| 指标文件 | {'有' if metrics else '无（metrics.csv 缺失，指标列留 —）'} |")
    lines.append("")

    lines.append("## 1. 发布量与成功率（按平台）\n")
    lines.append("| 平台 | 总数 | published | failed | pending | 成功率 |")
    lines.append("|---|---|---|---|---|---|")
    for pf, c in sorted(by_platform.items()):
        rate = round(c["published"] / c["total"] * 100, 2) if c["total"] else 0.0
        lines.append(f"| {pf or '(空)'} | {c['total']} | {c['published']} | {c['failed']} | {c['pending']} | {rate}% |")
    lines.append("")
    lines.append("失败原因分布：" + ("；".join(f"`{k}`×{v}" for k, v in errs.most_common()) if errs else "无 failed 记录"))
    lines.append("")

    lines.append("## 2. 各专区产出与发布对齐率\n")
    lines.append("| 专区 | 有回执的位 | 缺口 |")
    lines.append("|---|---|---|")
    zones = sorted(set(ZONE_OF.values()))
    for z in zones:
        zs = [s for s in ALL_SLOTS if ZONE_OF.get(s) == z]
        seen = [s for s in zs if s in slots_seen]
        miss = [s for s in zs if s not in slots_seen]
        lines.append(f"| {z} | {len(seen)}/{len(zs)}（{'、'.join(seen) or '—'}） | {'、'.join(miss) or '无'} |")
    lines.append("")
    lines.append(f"- 必出位覆盖：{covered_required}/14" + (f"；缺 {'、'.join(missing_required)}" if missing_required else ""))
    lines.append(f"- 未出现回执的位（{len(skipped)} 个）：{'、'.join(skipped) or '无'}（条件位/静默位未触发属正常）")
    lines.append("")

    lines.append("## 3. Top / Flop（按 §3 判定线，24h 完读率优先）\n")
    if not ranked:
        lines.append("指标缺失或格式不符，本期**不做排序**（不造假数据）：请在 `output/{date}/metrics.csv` 补 `slot_id,platform,window=24h,finish_rate` 等字段后重跑。")
    else:
        lines.append("| 排名 | 位 | 平台 | 完读率/点击 | 判定 |")
        lines.append("|---|---|---|---|---|")
        for i, (score, slot, pf, m) in enumerate(top, 1):
            verdict = "加投线" if score >= 45 else "维持区"
            lines.append(f"| Top{i} | {slot} | {pf} | {score} | {verdict} |")
        for i, (score, slot, pf, m) in enumerate(flop, 1):
            verdict = "停投线" if score < 25 else "维持区"
            lines.append(f"| Flop{i} | {slot} | {pf} | {score} | {verdict} |")
        lines.append("")
        lines.append("阈值说明：完读率 ≥45% 加投、<25% 停投（`[经验]`，见 ops-execution-pack §3.4，首月后按实测重设）。")
    lines.append("")

    lines.append("## 4. 下周排期建议\n")
    for s in suggestions:
        lines.append(f"- {s}")
    lines.append("")
    lines.append("---\n")
    lines.append(f"生成时间：{datetime.now(CST).isoformat(timespec='seconds')}｜工具：weekly_review {TOOL_VERSION}｜数据：output/{{date}}/distribution-log.csv + metrics.csv")

    out = args.root / "output" / "weekly" / f"{label}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps({"tool": "weekly_review", "version": TOOL_VERSION,
                          "ok": True, "week": label, "file": str(out), "total": total,
                          "success_rate": success_rate, "required_coverage": covered_required,
                          "missing_required": missing_required, "metrics": len(metrics)},
                         ensure_ascii=False, indent=2))
    else:
        print(f"周报已生成：{out}")
        print(f"  {label}｜记录 {total}｜成功率 {success_rate}%｜必出位 {covered_required}/14｜指标 {len(metrics)} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
