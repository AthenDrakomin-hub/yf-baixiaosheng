# -*- coding: utf-8 -*-
"""逐源健康检查 CLI（t3 验收工具）。

用法：
    python scripts/collect_check.py                 # 联网全量检查
    python scripts/collect_check.py --quick         # 少翻页（行情 2 页），快速冒烟
    python scripts/collect_check.py --offline       # 离线：只读 data/fixtures，不发请求
    python scripts/collect_check.py --capture       # 抓通后把真实结果存成 offline baseline
    python scripts/collect_check.py --only quote,lhb --json data\\cache\\check.json
    python scripts/collect_check.py --list          # 只列数据种类与开关状态

输出：每个数据种类的 状态 / 耗时 / 条数 / 降级来源 / 字段缺失，末尾附验收专项。
状态：ok（主源或备源拿到数据）/ degraded（来自 cache|last-good|fixture）/ fail / disabled。
退出码：0 = 无 fail（ok 与 degraded 都算通过）；1 = 有 fail 或验收专项未过。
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

from yf import __version__                      # noqa: E402
from yf.cache import get_cache                  # noqa: E402
from yf.collectors import REGISTRY, collect     # noqa: E402
from yf.config import get_config                # noqa: E402
from yf.http import HttpClient                  # noqa: E402
from yf.util import current_trade_date, dg, iso_now  # noqa: E402

STATUS_OK = "ok"
STATUS_DEGRADED = "degraded"
STATUS_FAIL = "fail"
STATUS_DISABLED = "disabled"

_ORIGIN_LABEL = {
    "primary": "主源",
    "fallback": "备源",
    "cache": "当日缓存",
    "last_good": "last-good",
    "fixture": "离线fixture",
    "none": "无",
}


def _pad(s: Any, width: int) -> str:
    t = str(s if s is not None else "")
    disp = sum(2 if ord(c) > 0x2E80 else 1 for c in t)
    return t + " " * max(0, width - disp)


def _origin_of(env: Mapping[str, Any]) -> str:
    return str(dg(env, "x_trace", "origin", default="none") or "none")


def _fields_report(records: Sequence[Mapping[str, Any]], required: Sequence[str]) -> dict[str, int]:
    if not records:
        return {f: 0 for f in required}
    return {
        f: sum(1 for r in records if not isinstance(r, Mapping) or f not in r or r.get(f) is None)
        for f in required
    }


def _check_one(kind: str, cfg, client: HttpClient, *, quick: bool, capture: bool) -> dict:
    spec = REGISTRY[kind]
    if not cfg.enabled(spec.cfg_path, default=True):
        return {"kind": kind, "label": spec.label, "status": STATUS_DISABLED, "ms": 0, "count": 0,
                "origin": "-", "stale": None, "missing": [], "missing_detail": {},
                "error": "config enabled=false（无可信数据源）", "note": spec.note, "envelope": {}}
    kwargs: dict[str, Any] = {}
    if quick and kind == "quote":
        kwargs["max_pages"] = 2
    t0 = time.time()
    err = None
    try:
        env = collect(kind, cfg=cfg, client=client, **kwargs)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        env = {"records": [], "count": 0}
    ms = int((time.time() - t0) * 1000)

    records = dg(env, "records", default=[]) or []
    origin = _origin_of(env)
    stale = bool(dg(env, "stale", default=False))
    degraded_flag = bool(dg(env, "x_degraded", default=False))
    detail = _fields_report(records, spec.required)
    missing = [f for f, n in detail.items() if n > 0]
    hard_missing = [f for f, n in detail.items() if n >= max(1, len(records))]

    if err or degraded_flag or not records:
        status = STATUS_FAIL
    elif origin in ("fixture", "last_good", "cache"):
        status = STATUS_DEGRADED
    elif hard_missing:
        status = STATUS_FAIL
    else:
        status = STATUS_OK

    if capture and status == STATUS_OK and records:
        try:
            p = get_cache(cfg).save_fixture(kind, env, note=f"collect_check --capture @ {iso_now()}")
            err = f"fixture saved -> {p.name}"
        except OSError as e:
            err = f"fixture save failed: {e}"

    trace = dg(env, "x_trace", default={}) or {}
    return {
        "kind": kind, "label": spec.label, "status": status, "ms": ms, "count": len(records),
        "origin": origin, "stale": stale, "missing": missing, "missing_detail": detail,
        "error": err or ("; ".join((trace.get("errors") or [])[:2]) if trace.get("errors") else None),
        "note": spec.note, "envelope": env,
    }


def _special_checks(results: Mapping[str, dict]) -> list[dict]:
    """验收专项：涨停池量比、龙虎榜营业部+净额、fixture 覆盖。只在对应种类本轮跑过时检查。"""
    out: list[dict] = []

    if "limit_up_pool" in results:
        recs = dg(results["limit_up_pool"].get("envelope") or {}, "records", default=[]) or []
        n_vr = sum(1 for r in recs if r.get("vol_ratio") is not None)
        out.append({"item": "涨停池 vol_ratio 非空", "value": f"{n_vr}/{len(recs)}",
                    "pass": n_vr > 0, "detail": (recs[0].get("summary") if recs else None)})

    if "lhb" in results:
        recs = dg(results["lhb"].get("envelope") or {}, "records", default=[]) or []
        n_seat = n_net = n_both = 0
        for r in recs:
            seats = r.get("seats") or []
            has_name = any(s.get("seat_name") for s in seats)
            has_net = any(s.get("net") is not None for s in seats)
            n_seat += 1 if has_name else 0
            n_net += 1 if has_net else 0
            n_both += 1 if (has_name and has_net and r.get("net_buy") is not None) else 0
        out.append({
            "item": "龙虎榜 营业部名称 + 净额",
            "value": f"有营业部 {n_seat}/{len(recs)}，有席位净额 {n_net}/{len(recs)}，"
                     f"营业部+席位净额+股票净买额齐备 {n_both}/{len(recs)}",
            "pass": n_both > 0, "detail": (recs[0].get("seats") or [])[:2] if recs else None,
        })

    n_fix = sum(1 for r in results.values() if r.get("origin") == "fixture")
    out.append({"item": "fixture 降级覆盖", "value": f"{n_fix}/{len(results)} 个种类来自 fixture",
                "pass": True, "detail": None})
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="YF 数据采集层逐源健康检查")
    ap.add_argument("--offline", action="store_true", help="离线：不发请求，只读 data/fixtures")
    ap.add_argument("--quick", action="store_true", help="少翻页（行情 2 页）")
    ap.add_argument("--capture", action="store_true", help="把本次成功结果存成离线 fixture")
    ap.add_argument("--only", default="", help="只跑这些种类（逗号分隔）")
    ap.add_argument("--json", default="", help="完整结果另存 JSON")
    ap.add_argument("--list", action="store_true", help="只列数据种类与开关")
    ap.add_argument("--trade-date", default="", help="指定交易日 YYYY-MM-DD")
    args = ap.parse_args(argv)

    cfg = get_config()
    if args.offline:
        cfg.raw["offline"] = True
    kinds = [k.strip() for k in args.only.split(",") if k.strip()] or list(REGISTRY)
    unknown = [k for k in kinds if k not in REGISTRY]
    if unknown:
        print(f"[FATAL] 未知种类：{unknown}；可用：{sorted(REGISTRY)}")
        return 1

    if args.list:
        print(f"{_pad('kind', 16)}{_pad('enabled', 9)}{_pad('entity', 14)}{_pad('zone', 12)}label")
        for k in kinds:
            spec = REGISTRY[k]
            print(f"{_pad(k, 16)}{_pad(str(cfg.enabled(spec.cfg_path, True)), 9)}"
                  f"{_pad(spec.entity, 14)}{_pad(spec.zone, 12)}{spec.label}")
        return 0

    td = args.trade_date or current_trade_date(holidays=cfg.holidays)
    client = HttpClient(cfg)
    print("=" * 118)
    print(f"YF 数据采集层健康检查  v{__version__}   {iso_now()}")
    print(f"root={ROOT}")
    print(f"offline={cfg.offline}  trade_date={td}  quick={args.quick}  capture={args.capture}  "
          f"yaml={cfg.describe().get('yaml_backend')}")
    print(f"cache={cfg.cache_dir}")
    print(f"fixtures={cfg.fixtures_dir}  ({len(get_cache(cfg).list_fixtures())} 个)")
    print("=" * 118)

    results: dict[str, dict] = {}
    for k in kinds:
        r = _check_one(k, cfg, client, quick=args.quick, capture=args.capture)
        results[k] = r
        origin = _ORIGIN_LABEL.get(str(r["origin"]), str(r["origin"]))
        miss = (",".join(r["missing"][:4]) + ("…" if len(r["missing"]) > 4 else "")) if r["missing"] else "-"
        print(f"{_pad(k, 16)}{_pad(r['status'], 10)}{_pad(str(r['ms']) + 'ms', 9)}"
              f"{_pad(str(r['count']), 8)}{_pad(origin, 10)}{_pad(str(r['stale']).lower(), 7)}{miss}")
        if r["error"]:
            print(f"{'':16}|- {str(r['error'])[:150]}")
        nm = {f: n for f, n in (r["missing_detail"] or {}).items() if n}
        if nm and r["status"] in (STATUS_OK, STATUS_DEGRADED):
            print(f"{'':16}|- 字段缺失计数：{nm}")

    print("-" * 118)
    print("验收专项")
    specials = _special_checks(results)
    for s in specials:
        print(f"  [{'PASS' if s['pass'] else 'FAIL'}] {s['item']}：{s['value']}")

    stats = client.summary()
    if stats:
        print("-" * 118)
        print("HTTP 统计（源级）：")
        for sid, st in sorted(stats.items()):
            print(f"  {_pad(sid, 30)} req={_pad(st['requests'], 5)} fail={_pad(st['failures'], 4)} "
                  f"429={_pad(st['rate_limited'], 4)} avg={st['avg_latency_ms']}ms")

    fails = [k for k, r in results.items() if r["status"] == STATUS_FAIL]
    degraded = [k for k, r in results.items() if r["status"] == STATUS_DEGRADED]
    ok = [k for k, r in results.items() if r["status"] == STATUS_OK]
    disabled = [k for k, r in results.items() if r["status"] == STATUS_DISABLED]
    print("=" * 118)
    print(f"汇总：ok={len(ok)} degraded={len(degraded)} failed={len(fails)} disabled={len(disabled)}")
    if degraded:
        print(f"  降级：{degraded}")
    if disabled:
        print(f"  跳过：{disabled}")
    bad_specials = [s for s in specials if not s["pass"]]
    if bad_specials:
        print(f"  验收项未过：{[s['item'] for s in bad_specials]}")

    if args.json:
        payload = {
            "generated_at": iso_now(), "offline": cfg.offline, "trade_date": td,
            "summary": {"ok": ok, "degraded": degraded, "failed": fails, "disabled": disabled},
            "specials": specials, "http_stats": stats,
            "results": {
                k: {**{kk: vv for kk, vv in r.items() if kk != "envelope"},
                    "envelope_head": {
                        "entity": dg(r["envelope"], "entity"),
                        "count": dg(r["envelope"], "count"),
                        "batch_id": dg(r["envelope"], "batch_id"),
                        "data_as_of": dg(r["envelope"], "data_as_of"),
                        "source": dg(r["envelope"], "source"),
                    }}
                for k, r in results.items()
            },
        }
        p = Path(args.json)
        p = p if p.is_absolute() else (ROOT / p)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"详细结果已写入 {p}")

    exit_code = 1 if (fails or bad_specials) else 0
    print(f"退出码 = {exit_code}")
    return exit_code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
