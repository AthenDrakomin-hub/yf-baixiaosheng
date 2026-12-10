# -*- coding: utf-8 -*-
"""投研引擎 CLI（t5 交付）。

用法：
    python scripts/run_engine.py --stage premarket --date 2026-12-09 --offline
    python scripts/run_engine.py --stage scan      --offline --top 10
    python scripts/run_engine.py --stage all       --offline
    python scripts/run_engine.py --stage evening   --date 2026-12-09           # 联网

输出：
    * stdout 打印摘要（每个 stage 的关键数字与产物路径）
    * 完整 JSON 落 output\\{date}\\engine\\{stage}.json
    * 复现用：两次运行结果逐字节一致（无随机、无时间参与排序）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.config import get_config                    # noqa: E402
from yf.engine import STAGES, build_context, run_stage  # noqa: E402
from yf.util import current_trade_date, dg, iso_now, num, to_int  # noqa: E402


def _write(path: Path, payload: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False), encoding="utf-8")
    return path


def _summary(stage: str, env: Mapping[str, Any]) -> list[str]:
    recs = dg(env, "records", default=[]) or []
    lines: list[str] = []
    if stage == "scan":
        summ = dg(env, "x_summary", default={}) or {}
        lines.append(f"candidates={summ.get('candidates')} passed={summ.get('passed')} "
                     f"excluded={summ.get('excluded')} top={len(recs)} state={summ.get('state')}")
        for r in recs[:3]:
            lines.append(f"  #{r.get('rank')} {r.get('code')} {r.get('name')} score={r.get('score')} "
                         f"vol_ratio={r.get('vol_ratio')} | {str(r.get('reason'))[:70]}")
        return lines
    if stage == "linkage":
        summ = dg(env, "x_summary", default={}) or {}
        lines.append(f"signals={len(recs)} rules_hit={summ.get('rules_hit')}/{summ.get('rules_total')} "
                     f"link_state={summ.get('link_state')}")
        for r in recs[:5]:
            lines.append(f"  {r.get('rule_id')} {r.get('sector_name')} {r.get('direction')} "
                         f"strength={r.get('strength')} grade={r.get('grade')}")
        return lines
    rec = recs[0] if recs else {}
    ms = rec.get("money_signal") or {}
    val = rec.get("x_validation") or {}
    lines.append(f"title={rec.get('title')}")
    lines.append(f"conclusion={rec.get('conclusion')}")
    lines.append(f"temperature={ms.get('temperature')} state={ms.get('state')} "
                 f"components={ms.get('components')}")
    lines.append(f"sectors={len(rec.get('sectors') or [])} picks={len(rec.get('picks') or [])} "
                 f"risks={len(rec.get('risks') or [])} gaps={len(rec.get('data_gaps') or [])}")
    lines.append(f"C1-C7: ok={val.get('ok')} errors={val.get('errors')}")
    for s in (rec.get("sectors") or [])[:3]:
        lines.append(f"  主线#{s.get('rank')} {s.get('name')}({s.get('code')}) score={s.get('score')} "
                     f"{'资金确认' if s.get('x_flow_confirmed') else '待确认'}")
    for p in (rec.get("picks") or [])[:5]:
        lines.append(f"  精选 {p.get('code')} {p.get('name')} conf={p.get('confidence')} "
                     f"entry={p.get('entry_zone')}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="YF 投研引擎")
    ap.add_argument("--stage", default="all", help=f"premarket|scan|midday|evening|linkage|all")
    ap.add_argument("--date", default="", help="交易日 YYYY-MM-DD（默认按当前时刻推断）")
    ap.add_argument("--offline", action="store_true", help="只用 fixture，不联网")
    ap.add_argument("--online", action="store_true", help="强制联网（默认跟随配置）")
    ap.add_argument("--top", type=int, default=0, help="scan 的 top N 覆盖")
    ap.add_argument("--version", type=int, default=1, help="report.version")
    ap.add_argument("--out-dir", default="", help="产物目录（默认 output/{date}/engine）")
    args = ap.parse_args(argv)

    cfg = get_config()
    if args.offline:
        cfg.raw["offline"] = True
    if args.online:
        cfg.raw["offline"] = False
    td = args.date or current_trade_date(holidays=cfg.holidays)
    stages = list(STAGES) if args.stage == "all" else [args.stage]
    bad = [s for s in stages if s not in STAGES]
    if bad:
        print(f"[FATAL] 未知 stage {bad}，可用 {STAGES}")
        return 2

    out_dir = Path(args.out_dir) if args.out_dir else (ROOT / "output" / td / "engine")
    t0 = time.time()
    print("=" * 100)
    print(f"YF 投研引擎  date={td}  offline={cfg.offline}  stages={stages}")
    print("=" * 100)

    try:
        ctx = build_context(td, cfg=cfg)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1

    print(f"context: kinds={len(ctx.envelopes)} gaps={len(ctx.gaps)} "
          f"fixture_kinds={len(ctx.kinds_from_fixture())} stale={ctx.stale_kinds()}")
    print(f"quote={ctx.metric('quote_count')} pool={ctx.metric('limit_up_count')} "
          f"up/down={ctx.metric('up_count')}/{ctx.metric('down_count')} "
          f"broken_rate={ctx.metric('broken_rate')} max_cons={ctx.metric('max_consecutive')}")
    _write(out_dir / "_context.json", ctx.as_dict())

    exit_code = 0
    for st in stages:
        try:
            env = run_stage(st, ctx, version=args.version, cfg=cfg)
        except Exception as e:  # noqa: BLE001 - 一个 stage 崩不该打断其它
            print(f"\n[{st}] FAILED: {type(e).__name__}: {e}")
            traceback.print_exc()
            exit_code = 1
            continue
        if st == "scan" and args.top:
            env["x_summary"]["top_n"] = args.top
        p = _write(out_dir / f"{st}.json", env)
        print(f"\n[{st}] -> {p}")
        for line in _summary(st, env):
            print("  " + line)
        val = dg(env, "records", 0, "x_validation", default=None)
        if val and not val.get("ok"):
            exit_code = 1

    print("\n" + "-" * 100)
    print(f"完成：{len(stages)} 个 stage，用时 {int((time.time() - t0) * 1000)}ms，退出码 {exit_code}")
    print(f"产物目录：{out_dir}")
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
