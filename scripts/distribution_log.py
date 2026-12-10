#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""distribution_log.py — 分发回执 CSV 的写入与聚合（Python 3.13，仅标准库）

背景：G11 裁决 v1 回执不进数据契约，落 output/{date}/distribution-log.csv。
本工具负责写这一行、查这一堆，供运营执行包 §3 的 24h/72h 回收表对账。

用法
    python scripts\\distribution_log.py append --zone a_share --slot 位16 \
        --platform wechat --msgid wx-20261210-01 --status published \
        --url https://mp.weixin.qq.com/s/xxx --date 2026-12-10

    python scripts\\distribution_log.py report --date 2026-12-10
    python scripts\\distribution_log.py report --range 2026-12-10:2026-12-16 --json

退出码
    0  成功（append 已写入/已更新；report 有数据且统计完成）
    1  report 无数据：目标日期没有 CSV、文件为空、或没有一行记录
    2  参数/校验错误（slot_id 不在 位01—位20、status 非法、platform 非法等）
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TOOL_VERSION = "1.0.0"
CST = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]

COLUMNS = ("zone", "slot_id", "platform", "msgid", "published_at",
           "status", "error_code", "url", "note")
REQUIRED = ("zone", "slot_id", "platform", "msgid", "published_at", "status", "error_code")

SLOTS = tuple(f"位{i:02d}" for i in range(1, 21))
ZONES = ("a_share", "hk_stock", "trump", "ai", "money_flow")
PLATFORMS = ("wechat", "xiaohongshu", "x", "video")
STATUSES = ("published", "failed", "pending")
KEY = ("slot_id", "platform", "msgid")


def log_path(root: Path, day: str) -> Path:
    return root / "output" / day / "distribution-log.csv"


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def write_rows(path: Path, rows: list[dict], bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = "utf-8-sig" if bom else "utf-8"
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding=enc, newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(COLUMNS), extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in COLUMNS})
    tmp.replace(path)


def cmd_append(args: argparse.Namespace) -> int:
    errors: list[str] = []
    if args.slot not in SLOTS:
        errors.append(f"--slot 非法：{args.slot}（合法范围 位01—位20）")
    if args.zone not in ZONES:
        errors.append(f"--zone 非法：{args.zone}（合法：{', '.join(ZONES)}）")
    if args.platform not in PLATFORMS:
        errors.append(f"--platform 非法：{args.platform}（合法：{', '.join(PLATFORMS)}）")
    if args.status not in STATUSES:
        errors.append(f"--status 非法：{args.status}（合法：{', '.join(STATUSES)}）")
    if args.status == "failed" and not args.error_code:
        errors.append("--status failed 时必须给 --error-code（否则失败无法归因）")
    if errors:
        for e in errors:
            print(f"参数错误：{e}", file=sys.stderr)
        return 2

    day = args.date or datetime.now(CST).date().isoformat()
    path = log_path(args.root, day)
    rows = read_rows(path)

    row = {
        "zone": args.zone, "slot_id": args.slot, "platform": args.platform,
        "msgid": args.msgid, "published_at": args.published_at or now_iso(),
        "status": args.status, "error_code": args.error_code or "",
        "url": args.url or "", "note": args.note or "",
    }

    action = "appended"
    for i, old in enumerate(rows):
        if all(old.get(k, "") == row[k] for k in KEY):
            merged = dict(old)
            merged.update({k: v for k, v in row.items() if v})
            # 状态升级：pending → published/failed 允许；published 不回退成 pending
            if old.get("status") == "published" and row["status"] == "pending":
                merged["status"] = "published"
            # 状态变成 published 时必须清掉旧的 error_code，否则「成功但带错误码」自相矛盾
            if merged.get("status") == "published" and not row.get("error_code"):
                merged["error_code"] = ""
            rows[i] = merged
            action = "updated"
            row = merged
            break
    else:
        rows.append(row)

    if args.dry_run:
        print(f"[dry-run] {action} → {path}（未写盘）")
        print(json.dumps(row, ensure_ascii=False))
        return 0

    write_rows(path, rows, bom=args.bom)
    if args.json:
        print(json.dumps({"action": action, "file": str(path), "rows": len(rows),
                          "row": row}, ensure_ascii=False, indent=2))
    else:
        print(f"{action}：{path}（当前 {len(rows)} 行）")
        print(" | ".join(f"{k}={row[k]}" for k in REQUIRED))
    return 0


def parse_range(spec: str) -> tuple[date, date]:
    start_s, _, end_s = spec.partition(":")
    start = date.fromisoformat(start_s.strip())
    end = date.fromisoformat(end_s.strip()) if end_s.strip() else start
    if end < start:
        raise ValueError("--range 结束日期早于开始日期")
    return start, end


def cmd_report(args: argparse.Namespace) -> int:
    try:
        if args.range:
            start, end = parse_range(args.range)
        elif args.date:
            start = end = date.fromisoformat(args.date)
        else:
            start = end = datetime.now(CST).date()
    except ValueError as e:
        print(f"参数错误：{e}", file=sys.stderr)
        return 2

    files: list[Path] = []
    missing: list[str] = []
    rows: list[dict] = []
    d = start
    while d <= end:
        p = log_path(args.root, d.isoformat())
        if p.exists():
            files.append(p)
            rows.extend(read_rows(p))
        else:
            missing.append(d.isoformat())
        d += timedelta(days=1)

    if not files:
        msg = f"无回执数据：{start} 至 {end} 未找到 distribution-log.csv（路径示例 {log_path(args.root, start.isoformat())}）"
        if args.json:
            print(json.dumps({"tool": "distribution_log", "version": TOOL_VERSION,
                              "ok": False, "reason": "no_files", "range": [str(start), str(end)],
                              "missing_dates": missing, "message": msg}, ensure_ascii=False, indent=2))
        else:
            print(msg)
        return 1
    if not rows:
        msg = f"回执为空：{', '.join(str(f) for f in files)} 只有表头没有记录"
        if args.json:
            print(json.dumps({"tool": "distribution_log", "version": TOOL_VERSION,
                              "ok": False, "reason": "empty", "files": [str(f) for f in files],
                              "message": msg}, ensure_ascii=False, indent=2))
        else:
            print(msg)
        return 1

    def agg(key: str) -> dict:
        out: dict[str, dict] = {}
        for r in rows:
            k = r.get(key, "") or "(空)"
            b = out.setdefault(k, {"total": 0, "published": 0, "failed": 0, "pending": 0})
            b["total"] += 1
            st = r.get("status", "")
            if st in b:
                b[st] += 1
        for b in out.values():
            b["success_rate"] = round(b["published"] / b["total"] * 100, 2) if b["total"] else 0.0
        return dict(sorted(out.items()))

    errors: dict[str, int] = {}
    for r in rows:
        if r.get("status") == "failed":
            code = r.get("error_code") or "(未填)"
            errors[code] = errors.get(code, 0) + 1

    total = len(rows)
    published = sum(1 for r in rows if r.get("status") == "published")
    failed = sum(1 for r in rows if r.get("status") == "failed")
    pending = sum(1 for r in rows if r.get("status") == "pending")
    summary = {
        "ok": True, "tool": "distribution_log", "version": TOOL_VERSION,
        "range": [str(start), str(end)],
        "files": [str(f) for f in files], "missing_dates": missing,
        "total": total, "published": published, "failed": failed, "pending": pending,
        "success_rate": round(published / total * 100, 2),
        "by_platform": agg("platform"), "by_zone": agg("zone"),
        "error_codes": dict(sorted(errors.items(), key=lambda kv: -kv[1])),
        "distinct_slots": sorted({r.get("slot_id", "") for r in rows if r.get("slot_id")}),
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"分发回执统计｜{start} 至 {end}")
    print(f"文件：{', '.join(str(f) for f in files)}")
    if missing:
        print(f"缺日期：{', '.join(missing)}（按无数据处理，不补零）")
    print(f"总记录 {total}｜published {published}｜failed {failed}｜pending {pending}｜成功率 {summary['success_rate']}%")
    print("\n按平台：")
    for k, v in summary["by_platform"].items():
        print(f"  {k:<12} 共 {v['total']:>3}｜成功 {v['published']:>3}｜失败 {v['failed']:>3}｜待发 {v['pending']:>3}｜成功率 {v['success_rate']}%")
    print("\n按专区：")
    for k, v in summary["by_zone"].items():
        print(f"  {k:<12} 共 {v['total']:>3}｜成功率 {v['success_rate']}%")
    print("\n失败原因分布：")
    if errors:
        for k, v in summary["error_codes"].items():
            print(f"  {k}：{v}")
    else:
        print("  （无 failed 记录）")
    print(f"\n覆盖栏目位 {len(summary['distinct_slots'])}/20：{', '.join(summary['distinct_slots']) or '（无）'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="distribution_log.py",
                                 description="分发回执 CSV 的写入与聚合（v1，G11）")
    ap.add_argument("--version", action="version", version=f"distribution_log {TOOL_VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("append", help="追加或更新一行回执")
    a.add_argument("--zone", required=True)
    a.add_argument("--slot", required=True, help="位01—位20")
    a.add_argument("--platform", required=True)
    a.add_argument("--msgid", required=True)
    a.add_argument("--status", required=True)
    a.add_argument("--published-at", default="", help="ISO8601，默认取当前时间（Asia/Shanghai）")
    a.add_argument("--error-code", default="")
    a.add_argument("--url", default="")
    a.add_argument("--note", default="")
    a.add_argument("--date", default="", help="归属日期 YYYY-MM-DD，默认今天")
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--bom", action="store_true", help="写 UTF-8 BOM（Excel 直接双击打开用）")
    a.add_argument("--json", action="store_true")
    a.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    a.set_defaults(func=cmd_append)

    r = sub.add_parser("report", help="聚合统计")
    r.add_argument("--date", default="")
    r.add_argument("--range", default="", help="YYYY-MM-DD:YYYY-MM-DD")
    r.add_argument("--json", action="store_true")
    r.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    r.set_defaults(func=cmd_report)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
