# -*- coding: utf-8 -*-
"""每日归档（t7）：std JSONL + bt 宽表 + 5min 快照。

三层的分工（T11 的「样本倒计时今天是 0 天」，所以这是最高优先级）：
  1. **std 层** `data\\std\\{date}\\{entity}.jsonl`：当日全部采集信封逐行落盘（带 batch_id / trade_date / rules_version）
  2. **bt 宽表** `data\\bt\\{date}.csv`：一行一标的，把「复权与剔除判断」在这里一次性固化，
     下游（回测、验证、分位）只读这张表，不许各自再算一套
  3. **5min 快照** `data\\snapshots\\{date}\\{HHMM}.json`：只存当日进过 picks / 主线 / watch 的标的
     （控制 <1MB/日），供算 30min/2h alpha 衰减；不存全市场

归档失败不阻断出报告：调用方（run_day）捕获异常并写 run-log 的 archive_status。

用法：
    python scripts/archive.py --date 2026-12-10 --offline
    python scripts/archive.py --date 2026-12-10 --snapshot 0945 --offline
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.config import get_config                      # noqa: E402
from yf.engine import build_context                   # noqa: E402
from yf.util import current_trade_date, dg, iso_now, num, now, to_int  # noqa: E402

STD_KINDS = ("quote", "limit_up_pool", "lhb", "sector_flow", "stock_flow",
             "hk_quote", "southbound", "index_global", "index_cn", "news",
             "event_trump", "event_ai")

# bt 宽表的列（顺序固定；下游按列名读，不要改顺序）
BT_COLUMNS = (
    "trade_date", "code", "name", "market", "board",
    "open", "close", "high", "low", "prev_close", "change_pct", "volume", "amount",
    "vol_ratio", "turnover_rate", "is_limit_up", "is_limit_down", "is_one_word",
    "is_suspended", "is_delisted", "adjust_factor", "adjust_source", "float_mv",
    "in_limit_up_pool", "consecutive_days", "in_lhb", "lhb_net_buy",
    "data_source", "stale", "rules_version",
)

# --backfill 用日 K 历史补的基准列（补不到一律 null，不插值、不前值填充）
BACKFILL_COLUMNS = (
    "hist_close", "hist_ma5", "hist_ma20", "hist_ret_20d_pct", "hist_ret_60d_pct",
    "hist_vol_ma5", "hist_bars", "hist_as_of", "hist_adjust",
)


def _jsonl_path(cfg, date: str, entity: str) -> Path:
    return cfg.data_dir / "std" / date / f"{entity}.jsonl"


def write_std(ctx, *, cfg=None) -> dict:
    """std 层：每类信封一行 JSONL（覆盖写，保证幂等）。"""
    cfg = cfg or ctx.cfg
    rules_version = {
        "scoring": (cfg.rules("scoring") or {}).get("version"),
        "playbook": (cfg.rules("playbook") or {}).get("version"),
        "event_mapping": (cfg.rules("event_mapping") or {}).get("version"),
        "seat_type": (cfg.rules("seat_type") or {}).get("version"),
    }
    written = {}
    for kind in STD_KINDS:
        env = ctx.env(kind)
        if not env:
            continue
        entity = str(env.get("entity") or kind)
        p = _jsonl_path(cfg, ctx.trade_date, kind)
        p.parent.mkdir(parents=True, exist_ok=True)
        head = {
            "schema_version": env.get("schema_version"),
            "entity": entity,
            "zone": env.get("zone"),
            "kind": kind,
            "trade_date": env.get("trade_date") or ctx.trade_date,
            "batch_id": env.get("batch_id"),
            "data_as_of": env.get("data_as_of"),
            "produced_at": env.get("produced_at"),
            "stale": env.get("stale"),
            "source": env.get("source"),
            "rules_version": rules_version,
            "archived_at": iso_now(),
        }
        with p.open("w", encoding="utf-8") as f:
            for rec in (env.get("records") or []):
                row = dict(head)
                row["record"] = rec
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        written[kind] = {"path": str(p), "lines": len(env.get("records") or [])}
    return written


def _is_one_word(q: Mapping[str, Any]) -> bool | None:
    """一字板：开盘=最高=最低=收盘=涨停价。字段缺失返回 None（不猜）。"""
    price, open_, high, low = num(q.get("price")), num(q.get("open")), num(q.get("high")), num(q.get("low"))
    lu = num(q.get("limit_up_price"))
    if None in (price, open_, high, low):
        return None
    if lu is None or not q.get("is_limit_up"):
        return False
    return bool(abs(open_ - price) < 0.005 and abs(high - price) < 0.005 and abs(low - price) < 0.005)


def build_bt_rows(ctx, *, cfg=None) -> tuple[list[dict], dict]:
    """bt 宽表行。**复权与剔除判断只在这里固化**：
    * 复权因子：当前数据源没有前复权/后复权价（quote 是当日快照），所以 `adjust_factor=1.0` 且
      `adjust_source="none_snapshot_only"` —— 明确写「无复权」而不是留空让人猜；
    * 剔除判断：`is_delisted` / `is_suspended` 由当日行情推断，`is_one_word` 按四价相等判定；
    * 只保留有行情的标的（quote 全市场），涨停池/龙虎榜作为附加列。
    """
    cfg = cfg or ctx.cfg
    rules_version = f"scoring{(cfg.rules('scoring') or {}).get('version')}"
    quotes = ctx.records("quote")
    rows: list[dict] = []
    for q in quotes:
        code = str(q.get("code") or "")
        if not code:
            continue
        pool = ctx.pool_by_code.get(code) or {}
        lhb = ctx.lhb_by_code.get(code) or {}
        rows.append({
            "trade_date": ctx.trade_date,
            "code": code,
            "name": q.get("name"),
            "market": q.get("market"),
            "board": q.get("board"),
            "open": num(q.get("open")),
            "close": num(q.get("price")),
            "high": num(q.get("high")),
            "low": num(q.get("low")),
            "prev_close": num(q.get("prev_close")),
            "change_pct": num(q.get("change_pct")),
            "volume": to_int(q.get("volume")),
            "amount": num(q.get("amount")),
            "vol_ratio": num(q.get("vol_ratio")),
            "turnover_rate": num(q.get("turnover_rate")),
            "is_limit_up": bool(q.get("is_limit_up")) if q.get("is_limit_up") is not None else None,
            "is_limit_down": bool(q.get("is_limit_down")) if q.get("is_limit_down") is not None else None,
            "is_one_word": _is_one_word(q),
            "is_suspended": bool(q.get("suspended")),
            "is_delisted": None,          # 当日行情无法判定退市（需上市状态表），明确留 null
            "adjust_factor": 1.0,
            "adjust_source": "none_snapshot_only",
            "float_mv": num(q.get("float_mv")),
            "in_limit_up_pool": bool(pool),
            "consecutive_days": to_int(pool.get("consecutive_days")),
            "in_lhb": bool(lhb),
            "lhb_net_buy": num(lhb.get("net_buy")),
            "data_source": dg(ctx.env("quote"), "source", "name"),
            "stale": bool(dg(ctx.env("quote"), "stale", default=False)),
            "rules_version": rules_version,
        })
    meta = {"rows": len(rows), "adjust_source": "none_snapshot_only",
            "delisted_judgement": "null（需上市状态表，未接入）",
            "note": "复权与剔除判断只在本表固化，下游不得各算一套"}
    return rows, meta


def write_bt(ctx, rows: Sequence[Mapping[str, Any]], *, cfg=None) -> dict:
    cfg = cfg or ctx.cfg
    p = cfg.data_dir / "bt" / f"{ctx.trade_date}.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(BT_COLUMNS), extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in BT_COLUMNS})
    return {"path": str(p), "rows": len(rows)}


def collect_watch_codes(*envs: Mapping[str, Any]) -> list[str]:
    """从报告/扫描/联动里收集需要做 5min 快照的标的（picks + 主线 + watch）。"""
    codes: list[str] = []
    for env in envs:
        if not env:
            continue
        for rec in (dg(env, "records", default=[]) or []):
            for p in (rec.get("picks") or []):
                c = str(p.get("code") or "")
                if c and c not in codes:
                    codes.append(c)
            for s in (rec.get("sectors") or []):
                for c in (s.get("x_codes") or []):
                    if c and c not in codes:
                        codes.append(str(c))
            for w in (rec.get("watchlist") or []):
                c = w.get("code")
                if c and str(c) not in codes:
                    codes.append(str(c))
    return codes


def write_snapshot(ctx, *, hhmm: str | None = None, codes: Sequence[str] | None = None,
                   extra: Mapping[str, Any] | None = None, cfg=None) -> dict:
    """5min 快照：只存 watch 名单内标的的行情切片（控制体积）。"""
    cfg = cfg or ctx.cfg
    stamp = hhmm or now().strftime("%H%M")
    watch = [str(c) for c in (codes or [])]
    quotes = []
    for code in watch:
        q = ctx.quote_by_code.get(code)
        if not q:
            continue
        quotes.append({k: q.get(k) for k in ("code", "name", "price", "change_pct", "vol_ratio",
                                             "turnover_rate", "amount", "is_limit_up", "ts")})
    payload = {
        "trade_date": ctx.trade_date,
        "snapshot_at": iso_now(),
        "slot": stamp,
        "watch_count": len(watch),
        "quotes": quotes,
        "x_extra": dict(extra or {}),
    }
    p = cfg.data_dir / "snapshots" / ctx.trade_date / f"{stamp}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"path": str(p), "codes": len(quotes), "watch": len(watch), "bytes": p.stat().st_size}


def write_series(ctx, series_env=None, *, cfg=None) -> dict:
    """分时序列按标的落 `data\\series\\{date}\\{code}.jsonl`（一行一点，供衰减曲线复算）。

    数据来源优先级：传入的 series 信封 → 现场抓（run_day 已抓过就复用）→ fixture/last_good。
    一条都没有就返回 status=empty 并在 notes 说明，**绝不写空文件冒充成功**。
    """
    cfg = cfg or ctx.cfg
    env = series_env
    if not env:
        try:
            from yf.collectors import collect

            env = collect("series", cfg=cfg, ctx=ctx, trade_date=ctx.trade_date)
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "error": f"{type(e).__name__}: {e}"[:200], "series": 0}
    recs = [r for r in (dg(env, "records", default=[]) or []) if len(r.get("points") or []) >= 2]
    if not recs:
        return {"status": "empty", "series": 0, "note": "无可用序列（两源与 fixture 均空）"}
    d = cfg.data_dir / "series" / ctx.trade_date
    d.mkdir(parents=True, exist_ok=True)
    total = 0
    for rec in recs:
        code = str(rec.get("code") or "")
        if not code:
            continue
        p = d / f"{code}.jsonl"
        with p.open("w", encoding="utf-8") as f:
            for pt in rec["points"]:
                f.write(json.dumps({
                    "trade_date": ctx.trade_date, "code": code,
                    "ts": pt.get("ts"), "price": pt.get("price"), "volume": pt.get("volume"),
                    "scale": rec.get("scale"), "source": rec.get("source"),
                    "is_proxy": rec.get("is_proxy"), "archived_at": iso_now(),
                }, ensure_ascii=False) + "\n")
                total += 1
    return {"status": "ok", "path": str(d), "series": len(recs), "points": total,
            "origin": str(dg(env, "x_trace", "origin", default="primary"))}


def backfill_bt(ctx, *, top: int = 0, cfg=None) -> dict:
    """用新浪日 K（scale=240，250 根）给 `data\\bt\\{date}.csv` 补基准列。

    * 只补「有日 K 的标的」，补不到写 null —— 不插值、不前值填充；
    * 复权口径固定 `none`（新浪该接口不复权），写进 `hist_adjust` 列，别让下游再猜；
    * top>0 时只补成交额最大的 top 只（默认 120，控请求量），top=0 表示全量。
    """
    cfg = cfg or ctx.cfg
    p = cfg.data_dir / "bt" / f"{ctx.trade_date}.csv"
    if not p.is_file():
        return {"status": "failed", "error": f"bt 表不存在：{p}"}
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {"status": "empty", "rows": 0}

    import requests

    from yf.collectors.series import _a_symbol, _points_from_sina

    src = cfg.source("sina_kline_daily") or {}
    base = str(src.get("base") or "")
    if not base:
        return {"status": "failed", "error": "sina_kline_daily 未配置"}
    batch = sorted(rows, key=lambda r: -(num(r.get("amount")) or 0.0))
    batch = batch[: int(top)] if int(top) > 0 else batch

    sess = requests.Session()
    sess.headers.update({"User-Agent": (cfg.get("http.user_agent") or "Mozilla/5.0"),
                         "Referer": src.get("referer") or "https://finance.sina.com.cn/"})
    filled = 0
    misses = 0
    stats: dict[str, dict] = {}
    for r in batch:
        sym = _a_symbol(str(r.get("code") or ""))
        if not sym:
            continue
        try:
            resp = sess.get(base, params={"symbol": sym, "scale": 240, "ma": "no", "datalen": 250},
                            timeout=(6, 25))
            payload = resp.json() if resp.status_code == 200 else None
        except Exception:  # noqa: BLE001
            payload = None
        bars = _points_from_sina(payload) if payload else []
        closes = [b["price"] for b in bars if b.get("price") is not None]
        if len(closes) < 2:
            misses += 1
            stats[r["code"]] = {c: None for c in BACKFILL_COLUMNS}
            stats[r["code"]]["hist_adjust"] = "none"
            continue
        filled += 1
        ma5 = round(sum(closes[-5:]) / 5, 4) if len(closes) >= 5 else None
        ma20 = round(sum(closes[-20:]) / 20, 4) if len(closes) >= 20 else None
        ret20 = round((closes[-1] / closes[-21] - 1) * 100, 3) if len(closes) >= 21 else None
        ret60 = round((closes[-1] / closes[-61] - 1) * 100, 3) if len(closes) >= 61 else None
        vols = [b.get("volume") for b in bars if b.get("volume") is not None]
        stats[r["code"]] = {
            "hist_close": closes[-1], "hist_ma5": ma5, "hist_ma20": ma20,
            "hist_ret_20d_pct": ret20, "hist_ret_60d_pct": ret60,
            "hist_vol_ma5": round(sum(vols[-5:]) / 5, 2) if len(vols) >= 5 else None,
            "hist_bars": len(closes), "hist_as_of": bars[-1].get("ts"), "hist_adjust": "none",
        }
        time.sleep(0.12)

    cols = list(BT_COLUMNS) + list(BACKFILL_COLUMNS)
    for r in rows:
        st = stats.get(r.get("code") or "")
        for c in BACKFILL_COLUMNS:
            r[c] = (st or {}).get(c)
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in cols})
    return {"status": "ok", "path": str(p), "rows": len(rows), "requested": len(batch),
            "filled": filled, "missing": misses, "adjust": "none",
            "note": "补不到写 null，不插值；复权口径 none（新浪日 K 不复权）"}


def run_archive(ctx, *, hhmm: str | None = None, extra_envs: Sequence[Mapping[str, Any]] = (),
                series_env: Mapping[str, Any] | None = None, cfg=None) -> dict:
    """一次跑完四层归档（std / bt / 5min 快照 / 分时序列），返回摘要。

    失败抛异常由调用方（run_day）记 run-log 的 archive_status；分时序列单独兜一层，
    它失败不影响 std/bt/快照落盘。
    """
    cfg = cfg or ctx.cfg
    std = write_std(ctx, cfg=cfg)
    rows, meta = build_bt_rows(ctx, cfg=cfg)
    bt = write_bt(ctx, rows, cfg=cfg)
    codes = collect_watch_codes(*extra_envs)
    snap = write_snapshot(ctx, hhmm=hhmm, codes=codes, extra={"picks": codes[:20]}, cfg=cfg)
    try:
        ser = write_series(ctx, series_env=series_env, cfg=cfg)
    except Exception as e:  # noqa: BLE001
        ser = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:200], "series": 0}
    return {
        "status": "ok",
        "archived_at": iso_now(),
        "std": std,
        "std_lines": sum(v["lines"] for v in std.values()),
        "bt": bt,
        "bt_rows": bt["rows"],
        "bt_meta": meta,
        "snapshot": snap,
        "snapshot_codes": snap["codes"],
        "watch_codes": len(codes),
        "series": ser,
        "series_count": ser.get("series"),
        "notes": ["bt 表已固化「无复权快照」口径（adjust_source=none_snapshot_only）",
                  "is_delisted 需上市状态表，当前 null，不用 False 冒充",
                  "分时序列落 data/series/{date}/{code}.jsonl，供 alpha_decay 复算"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="每日归档：std JSONL + bt 宽表 + 5min 快照")
    ap.add_argument("--date", default="", help="交易日 YYYY-MM-DD")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--snapshot", default="", help="快照时间 HHMM（默认当前时刻）")
    ap.add_argument("--codes", default="", help="额外监控代码（逗号分隔）")
    ap.add_argument("--backfill", action="store_true", help="用新浪日 K 补 bt 表基准列（补不到 null）")
    ap.add_argument("--backfill-top", type=int, default=120, help="只补成交额前 N 只（0=全量）")
    ap.add_argument("--json", default="", help="摘要另存 JSON")
    args = ap.parse_args(argv)

    cfg = get_config()
    if args.offline:
        cfg.raw["offline"] = True
    td = args.date or current_trade_date(holidays=cfg.holidays)
    try:
        ctx = build_context(td, cfg=cfg)
        extra_codes = [c.strip() for c in args.codes.split(",") if c.strip()]
        res = run_archive(ctx, hhmm=args.snapshot or None, cfg=cfg)
        if extra_codes:
            res["extra_snapshot"] = write_snapshot(ctx, hhmm=args.snapshot or None,
                                                   codes=extra_codes, cfg=cfg)
        if args.backfill:
            res["backfill"] = backfill_bt(ctx, top=args.backfill_top, cfg=cfg)
        print("=" * 92)
        print(f"归档完成  date={td}  offline={cfg.offline}")
        print(f"  std : {res['std_lines']} 行 -> {cfg.data_dir / 'std' / td}")
        print(f"  bt  : {res['bt_rows']} 行 -> {res['bt']['path']}")
        print(f"  snap: {res['snapshot']['codes']}/{res['watch_codes']} 只 -> {res['snapshot']['path']} "
              f"({res['snapshot']['bytes']} bytes)")
        ser = res.get("series") or {}
        print(f"  分时: {ser.get('series')} 条序列 / {ser.get('points')} 点 -> {ser.get('path')} "
              f"({ser.get('status')}, origin={ser.get('origin')})")
        if args.backfill:
            bf = res.get("backfill") or {}
            print(f"  backfill: {bf.get('status')} 请求 {bf.get('requested')} 只 / 成功 {bf.get('filled')} / "
                  f"缺 {bf.get('missing')} -> {bf.get('path')}")
        for k, v in res["std"].items():
            print(f"    {k:14} {v['lines']:6d} 行")
        if args.json:
            p = Path(args.json)
            p = p if p.is_absolute() else (ROOT / p)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  摘要 -> {p}")
        return 0
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
