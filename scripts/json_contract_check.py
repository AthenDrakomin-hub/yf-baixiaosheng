#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""json_contract_check.py — 跨脚本 JSON 契约自检（仅标准库）

为什么需要它
    run_day / CI / Excel Power Query 都是**机器读**各脚本的 --json 输出。
    一旦某个脚本的 stdout 带上 UTF-8 BOM，`json.load` 直接炸（Unexpected UTF-8 BOM），
    而这种问题在人工看输出时完全看不出来。本脚本把「首字节无 BOM / 可解析 / 带 tool+version」
    三件事固化成一条命令。

用法
    python scripts\\json_contract_check.py
    python scripts\\json_contract_check.py --verbose

退出码
    0  全部通过
    1  有脚本不满足契约（逐条打印原因）
    2  参数错误 / 脚本缺失
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BOM = b"\xef\xbb\xbf"
ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, cwd=str(ROOT))


def check_payload(name: str, proc: subprocess.CompletedProcess, verbose: bool) -> tuple[bool, str]:
    raw = proc.stdout or b""
    if not raw:
        return False, f"{name}: stdout 为空（stderr: {proc.stderr[:120]!r}）"
    if raw.startswith(BOM):
        return False, f"{name}: 首字节是 BOM（0xefbbbf），json.load 会失败"
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return False, f"{name}: json.loads 失败：{type(e).__name__}: {e}"
    if not isinstance(data, dict):
        return False, f"{name}: 顶层不是 object"
    missing = [k for k in ("tool", "version") if k not in data]
    if missing:
        return False, f"{name}: 顶层缺字段 {missing}（下游无法按版本适配）"
    extra = ""
    if verbose:
        extra = f"｜bytes={len(raw)}｜keys={len(data)}"
    return True, f"{name}: 首字节=0x{raw[0]:02x}, json.loads ok, tool={data['tool']}, version={data['version']}{extra}"


def seed_distribution(tmp: Path) -> None:
    """在临时 root 里造 3 天回执，供 distribution_log / weekly_review 有数据可报。"""
    rows = [
        ("2026-12-10", "a_share", "位16", "wechat", "wx-1", "published", ""),
        ("2026-12-10", "ai", "位19", "video", "vid-1", "failed", "E_UPLOAD_TIMEOUT"),
        ("2026-12-11", "hk_stock", "位02", "xiaohongshu", "xhs-1", "published", ""),
    ]
    for day, zone, slot, pf, mid, st, code in rows:
        cmd = [PY, "scripts/distribution_log.py", "append", "--zone", zone, "--slot", slot,
               "--platform", pf, "--msgid", mid, "--status", st, "--date", day,
               "--root", str(tmp)]
        if code:
            cmd += ["--error-code", code]
        p = run(cmd)
        if p.returncode != 0:
            raise RuntimeError(f"seed 失败：{p.stderr[:160]}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="json_contract_check.py",
                                 description="跨脚本 JSON 契约自检（无 BOM / 可解析 / tool+version）")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--version", action="version", version="json_contract_check 1.0.0")
    args = ap.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="json_contract_"))
    try:
        seed_distribution(tmp)
    except Exception as e:  # noqa: BLE001
        print(f"准备测试数据失败：{e}", file=sys.stderr)
        return 1

    cases: list[tuple[str, subprocess.CompletedProcess]] = []
    cases.append(("template_check", run([PY, "scripts/template_check.py", "--json"])))
    cases.append(("compliance_lint", run([PY, "scripts/compliance_lint.py", "--path", "content", "--json"])))
    cases.append(("distribution_log", run([PY, "scripts/distribution_log.py", "report",
                                           "--date", "2026-12-10", "--json", "--root", str(tmp)])))
    cases.append(("weekly_review", run([PY, "scripts/weekly_review.py", "--date", "2026-12-10",
                                        "--json", "--root", str(tmp)])))

    failed = 0
    for name, proc in cases:
        ok, msg = check_payload(name, proc, args.verbose)
        print(("PASS  " if ok else "FAIL  ") + msg)
        if not ok:
            failed += 1

    print()
    print(f"共 {len(cases)} 个脚本，通过 {len(cases) - failed}，失败 {failed}")
    print("结论：" + ("PASS" if failed == 0 else "FAIL"))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
