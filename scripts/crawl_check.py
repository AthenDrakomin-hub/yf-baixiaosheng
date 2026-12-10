# -*- coding: utf-8 -*-
"""爬虫逐源探测 CLI（t28）。

打印：源 / 取数路径 / HTTP 或渲染耗时 / 产出条数 / 字段缺失 / 是否降级，退出码 0/1。

用法：
    python scripts\\crawl_check.py                            # 全部 target
    python scripts\\crawl_check.py --targets quote,news       # 指定 target
    python scripts\\crawl_check.py --targets quote --repeat 3 # 同页连抓 3 次，验证缓存命中
    python scripts\\crawl_check.py --targets quote --dump     # 落 HTML 到 data\\cache\\crawl\\dump\\
    python scripts\\crawl_check.py --offline                  # 断网演练：全源降级（cache/fixture）
    python scripts\\crawl_check.py --json                    # 机器可读（紧凑单行，无 BOM）
    python scripts\\crawl_check.py --leave-open               # 不主动关浏览器（用于验证僵尸进程）

纪律（与 run_day 一致的 t24 口径）：`--json` 输出**紧凑单行、无 BOM**；要缩进用 `--json-pretty`。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.crawl import (close_pool, crawl_target, get_pool, html_to_markdown,  # noqa: E402
                      load_crawl_config)
from yf.crawl.fetch import CrawlCache  # noqa: E402
from yf.crawl.throttle import Throttle  # noqa: E402
from yf.util import current_trade_date, iso_now  # noqa: E402


def _dump(name: str, html: str) -> str:
    d = ROOT / "data" / "cache" / "crawl" / "dump"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}-{int(time.time())}.html"
    p.write_text(html, encoding="utf-8")
    return str(p)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="爬虫逐源探测")
    ap.add_argument("--targets", default="", help="逗号分隔；默认全部")
    ap.add_argument("--offline", action="store_true", help="断网演练")
    ap.add_argument("--repeat", type=int, default=1, help="同一 target 连抓 N 次（验证缓存）")
    ap.add_argument("--dump", action="store_true", help="落 HTML 便于调选择器")
    ap.add_argument("--md", action="store_true", help="额外跑 HTML→Markdown 并打印摘要")
    ap.add_argument("--max-rows", type=int, default=0, help="每源最多取多少行（0=不限）")
    ap.add_argument("--force", action="store_true", help="跳过新鲜缓存强制重抓（验证各源真实路径）")
    ap.add_argument("--leave-open", action="store_true", help="不关浏览器（验证僵尸进程用）")
    ap.add_argument("--json", action="store_true", help="紧凑单行 JSON")
    ap.add_argument("--json-pretty", action="store_true", help="缩进 JSON（与 --json 互斥）")
    args = ap.parse_args(argv)

    if args.json and args.json_pretty:
        ap.error("--json 与 --json-pretty 不能同时用（两者不许混用）")

    conf = load_crawl_config()
    defaults = dict(conf.get("defaults") or {})
    targets = ([t.strip() for t in args.targets.split(",") if t.strip()]
               or list((conf.get("targets") or {}).keys()))
    trade_date = current_trade_date()
    cache = CrawlCache(ROOT / str(conf.get("cache_dir") or "data/cache/crawl"),
                       ttl_sec=float(defaults.get("cache_ttl_sec") or 900))
    throttle = Throttle.from_config(defaults)
    pool = get_pool(defaults)

    out: dict[str, Any] = {"tool": "crawl_check", "version": "1.0.0", "generated_at": iso_now(),
                           "offline": bool(args.offline), "targets": {}, "browser": pool.info()}
    rc = 0
    t_all = time.time()
    for target in targets:
        runs: list[dict] = []
        for i in range(max(1, args.repeat)):
            r = crawl_target(target, cfg=conf, offline=args.offline, throttle=throttle,
                             pool=pool, cache=cache, trade_date=trade_date,
                             max_rows=args.max_rows, force_refresh=args.force)
            env = r.get("envelope") or {}
            run_info = {
                "iter": i + 1,
                "fetch_path": r.get("fetch_path"),
                "ok": bool(r.get("ok")),
                "count": env.get("count"),
                "ms": r.get("ms"),
                "parse": r.get("parse"),
                "sources": r.get("sources"),
                "gaps": len(r.get("gaps") or []),
                "md": None,
            }
            if args.dump and r.get("ok"):
                src_rows = r.get("sources") or []
                picked = next((x for x in src_rows if x.get("fetch_path") in ("http", "playwright", "cache", "cache_stale")), None)
                if picked:
                    # 用选中源的 HTML 落一份，便于调选择器
                    got = cache.get(picked.get("url") or "")
                    if got:
                        run_info["dump"] = _dump(f"{target}-{i + 1}", got[0])
            if args.md and r.get("ok"):
                got = cache.get(next((x.get("url") for x in (r.get("sources") or []) if x.get("ok")), "") or "")
                if got:
                    md = html_to_markdown(got[0])
                    run_info["md"] = {"title": md.get("title"), "text_len": md.get("text_len"),
                                      "md_chars": len(md.get("md") or ""),
                                      "lang": md.get("lang"),
                                      "published_at": md.get("published_at")}
            runs.append(run_info)
        last = runs[-1]
        out["targets"][target] = {"runs": runs, "final_path": last["fetch_path"],
                                  "ok": last["ok"], "count": last["count"]}
        # 离线演练时，「无缓存/无 fixture」属预期降级，不算失败（不抛异常就是达标）
        if not last["ok"] and not args.offline:
            rc = 1

    out["throttle"] = throttle.snapshot()
    out["ms_total"] = int((time.time() - t_all) * 1000)

    if not args.leave_open:
        pool.close()
        close_pool()

    if args.json or args.json_pretty:
        payload = json.dumps(out, ensure_ascii=False,
                             indent=(2 if args.json_pretty else None))
        sys.stdout.buffer.write(payload.encode("utf-8"))   # 无 BOM 直出
        sys.stdout.write("\n")
        return rc

    # ---- 人类可读 ----
    print("=" * 108)
    print(f"crawl_check  offline={args.offline}  targets={targets}  浏览器={out['browser'].get('channel')}")
    print("=" * 108)
    print(f"{'target':10}{'src':26}{'path':12}{'耗时':>8}{'条数':>6}{'字段缺失':>10}  降级")
    print("-" * 108)
    for target, info in out["targets"].items():
        for run in info["runs"]:
            for s in (run.get("sources") or []):
                missing = ((run.get("parse") or {}).get("fields_missing") or [])
                print(f"{target:10}{str(s.get('source'))[:24]:26}{str(s.get('fetch_path')):12}"
                      f"{str(s.get('ms')) + 'ms':>8}{(s.get('rows') or 0):>6}"
                      f"{(','.join(missing) if missing else '—'):>10}  "
                      f"{'是' if s.get('fetch_path') not in ('http', 'playwright', 'cache') else '否'}")
            if args.repeat > 1:
                print(f"           iter{run['iter']}: path={run['fetch_path']} count={run['count']} "
                      f"md={run.get('md')}")
        print("-" * 108)
    print("限速（域名 → 间隔秒）：", json.dumps(out["throttle"].get("buckets"), ensure_ascii=False))
    print("熔断状态：", json.dumps(out["throttle"].get("breaker"), ensure_ascii=False) or "{}")
    print(f"总耗时 {out['ms_total']}ms  退出码 {rc}")
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
