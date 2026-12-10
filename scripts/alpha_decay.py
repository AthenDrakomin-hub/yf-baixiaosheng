# -*- coding: utf-8 -*-
"""Alpha 衰减基线（t19）：算 30min / 2h / 收盘的超额收益，**只算不解释**。

设计边界（写死，别改口径）：
  * 入场价 = 当日第一根 5min K 的**真实收盘价**（09:35），不做开盘价假设、不插值；
  * 30min 视窗 = 入场后第 6 根（10:05），2h = 第 24 根（11:35），收盘 = 当日最后一根；
  * 超额收益 = 标的区间收益 − 基准区间收益（同一时间戳对齐；基准缺该时点则置 null，不补点）；
  * 样本 N < 30 只打印描述性明细并显式写「样本 N<30，不做统计判断」，
    **不输出胜率/均值/分位**——那些要 t11 的门槛表在足够样本下才允许出现。

用法：
    python scripts/alpha_decay.py --date 2026-12-10
    python scripts/alpha_decay.py --date 2026-12-10 --benchmark sz399006
    python scripts/alpha_decay.py --date 2026-12-10 --codes 600255,002467    # 指定标的
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.config import get_config                    # noqa: E402
from yf.util import dg, iso_now, num, parse_dt      # noqa: E402

# 窗口定义（5min 桶）：第 n 根即入场后 n×5 分钟
WINDOWS = (("30min", 6), ("2h", 24), ("close", None))
BENCHMARKS = {"sz399006": "创业板指", "sh000001": "上证指数", "sh000852": "中证1000",
              "sz399001": "深证成指"}
MIN_SAMPLE = 30
# 与 ops 的 compliance_lint.COPYRIGHT_LINE 逐字符一致（R-D02）
COPYRIGHT_LINE = "© YF 智能财经百晓生｜转载请注明来源，不得删改免责声明。"


# --------------------------------------------------------------------------- 数据装载


def _a_symbol(code: str) -> str:
    c = str(code or "").strip()
    if c.startswith(("sh", "sz", "bj", "hk")):
        return c
    if c.startswith(("60", "68", "5", "11")):
        return "sh" + c
    if c.startswith(("4", "8", "92")):
        return "bj" + c
    return "sz" + c


def load_series_points(code: str, date: str, cfg) -> tuple[list[dict], str]:
    """按优先级取一条序列：data/series 归档 → series fixture/last_good。返回 (points, origin)。"""
    sym = _a_symbol(code)
    p = cfg.data_dir / "series" / date / f"{sym}.jsonl"
    if p.is_file():
        pts = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if num(row.get("price")) is not None and row.get("ts"):
                pts.append({"ts": row["ts"], "price": num(row["price"]), "volume": row.get("volume")})
        if len(pts) >= 2:
            return pts, "archive"
    # fixture / last_good
    try:
        from yf.cache import get_cache

        cache = get_cache(cfg)
        hit = cache.last_good("series") or cache.load_fixture("series")
        for rec in (dg(hit.envelope if hit else None, "records", default=[]) or []):
            if str(rec.get("code")) != sym:
                continue
            pts = [{"ts": p2.get("ts"), "price": num(p2.get("price")), "volume": p2.get("volume")}
                   for p2 in (rec.get("points") or []) if num(p2.get("price")) is not None]
            if len(pts) >= 2:
                return pts, f"{hit.origin}"
    except Exception:  # noqa: BLE001
        pass
    return [], "none"


def load_picks(date: str, cfg, codes: Sequence[str] | None = None) -> list[dict]:
    """取当日 picks：premarket + evening 合并去重（同一标的只算一行）。"""
    out: list[dict] = []
    seen: set[str] = set()

    def add(pk: Mapping[str, Any]) -> None:
        c = str(pk.get("code") or "")
        if c and c not in seen:
            seen.add(c)
            out.append({"code": c, "name": pk.get("name")})

    if codes:
        return [{"code": c, "name": c} for c in codes]
    for name in ("premarket.json", "evening.json"):
        p = cfg.root / "output" / date / name
        if not p.is_file():
            continue
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        env = payload.get("envelope") or payload
        for rec in (dg(env, "records", default=[]) or []):
            for pk in (rec.get("picks") or []):
                add(pk)
    if out:
        return out
    for kind in ("premarket", "evening"):
        p = cfg.cache_dir / "last_good" / f"{kind}.json"
        if not p.is_file():
            continue
        try:
            env = json.loads(p.read_text(encoding="utf-8")).get("envelope") or {}
        except (OSError, json.JSONDecodeError):
            continue
        for rec in (dg(env, "records", default=[]) or []):
            for pk in (rec.get("picks") or []):
                add(pk)
        if out:
            return out
    return []


# --------------------------------------------------------------------------- 计算


def _price_map(points: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    return {str(p.get("ts")): num(p.get("price")) for p in points if p.get("ts") and num(p.get("price")) is not None}


def _ret(entry: float | None, exit_: float | None) -> float | None:
    if not entry or exit_ is None:
        return None
    return round((exit_ / entry - 1) * 100, 3)


def compute_decay(points: Sequence[Mapping[str, Any]], bench_pts: Sequence[Mapping[str, Any]]) -> dict:
    """单标的的分窗口收益 + 相对基准超额。任何缺时点 → 该窗口 null（不补点）。

    对齐策略：优先**时间戳对齐**（同一 5min 网格）。若标的首根时间戳在基准里找不到（不同源的
    第一根可能错开 1—2 分钟），退回**按根号对齐**（两边都从当日第一根开始，第 k 根对第 k 根），
    并在行内标 `x_align=index`，让下游知道这一行的对齐方式——绝不插入基准里不存在的时点。
    """
    pts = sorted([p for p in points if p.get("ts")], key=lambda p: str(p["ts"]))
    if len(pts) < 2:
        return {"ok": False, "reason": "点数 <2"}
    entry_ts = str(pts[0]["ts"])
    entry = num(pts[0]["price"])
    bmap = _price_map(bench_pts)
    bpts = sorted([p for p in bench_pts if p.get("ts")], key=lambda p: str(p["ts"]))
    use_index = entry_ts not in bmap or entry not in (None, 0) and bmap.get(entry_ts) is None
    bench_entry = num(bpts[0]["price"]) if (use_index and bpts) else bmap.get(entry_ts)
    row: dict[str, Any] = {"entry_ts": entry_ts, "entry": entry, "bars": len(pts),
                           "x_align": "index" if use_index else "timestamp"}
    for label, idx in WINDOWS:
        if idx is None:
            exit_pt = pts[-1]
            bench_exit_ts = str(exit_pt.get("ts"))
            bench_exit = (num(bpts[-1]["price"]) if use_index and bpts
                          else bmap.get(bench_exit_ts))
        elif idx < len(pts):
            exit_pt = pts[idx]
            bench_exit_ts = str(exit_pt.get("ts"))
            bench_exit = (num(bpts[idx]["price"]) if (use_index and idx < len(bpts))
                          else bmap.get(bench_exit_ts))
        else:
            exit_pt = None
            bench_exit = None
        r = _ret(entry, num(exit_pt.get("price")) if exit_pt else None)
        b = _ret(bench_entry, bench_exit)
        row[f"ret_{label}"] = r
        row[f"bench_{label}"] = b
        row[f"excess_{label}"] = round(r - b, 3) if (r is not None and b is not None) else None
        row[f"exit_ts_{label}"] = str(exit_pt.get("ts")) if exit_pt else None
        if exit_pt is None:
            row[f"x_note_{label}"] = f"仅 {len(pts)} 根，未到第 {idx} 根"
    return {"ok": True, **row}


# --------------------------------------------------------------------------- 输出


def render_md(date: str, rows: Sequence[Mapping[str, Any]], *, benchmark: str, bench_name: str,
              n: int, sources: Mapping[str, str], gaps: Sequence[str]) -> str:
    from yf.engine.report import get_disclaimer_text
    from yf.util import current_trade_date  # noqa: F401  (仅为口径说明引用同一模块)

    batch = f"{date.replace('-', '')}-{iso_now()[11:19].replace(':', '')}-alpha_decay-01"
    lines = [
        f"# Alpha 衰减基线 · {date}",
        "",
        f"> 生成 {iso_now()}｜批次 {batch}｜基准 {bench_name}（{benchmark}）｜样本 N={n}"
        f"｜窗口 30min / 2h / 收盘｜入场价 = 当日首根 5min 真实收盘价",
        "",
        "> 本表**只算不解释**：不做胜率/均值/分位判断，是否成立交给 `docs/backtest-spec.md` 的门槛表"
        "（口径见文末·口径说明）。",
        "",
    ]
    if n < MIN_SAMPLE:
        lines += [f"> ⚠ 样本 N={n} < {MIN_SAMPLE}，**不做统计判断**（下列为逐笔描述性明细，"
                  f"不构成任何策略结论）。", ""]
    lines += [
        "| # | 代码 | 名称 | 入场 | 30min | 2h | 收盘 | 基准30m | 基准2h | 基准收盘 | 超额30m | 超额2h | 超额收盘 | 点数 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    def fmt(v: Any, suf: str = "%") -> str:
        x = num(v)
        return "—" if x is None else f"{x:+.2f}{suf}"

    for i, r in enumerate(rows, start=1):
        lines.append(
            f"| {i} | {r.get('code')} | {r.get('name') or ''} | {num(r.get('entry')) if r.get('entry') is not None else '—'} "
            f"| {fmt(r.get('ret_30min'))} | {fmt(r.get('ret_2h'))} | {fmt(r.get('ret_close'))} "
            f"| {fmt(r.get('bench_30min'))} | {fmt(r.get('bench_2h'))} | {fmt(r.get('bench_close'))} "
            f"| {fmt(r.get('excess_30min'))} | {fmt(r.get('excess_2h'))} | {fmt(r.get('excess_close'))} "
            f"| {r.get('bars')} |")
    lines += ["", "## 数据来源与缺口", ""]
    for code, origin in sorted(sources.items()):
        lines.append(f"- `{code}` ← {origin}")
    if gaps:
        lines += ["", "**缺口（未补点、未插值）**：", ""]
        lines += [f"- {g}" for g in gaps]

    # 口径说明（标题固定五个字，ops 的 lint 按脚注机制识别；位置固定在免责声明之前）
    lines += ["", "## 口径说明", "",
              "- 区间收益 = 窗口末价 ÷ 入场价 − 1 × 100（样本：当日 picks 及同批监控标的；"
              "窗口：30min=第 6 根 5min K、2h=第 24 根、收盘=当日最后一根；单位：%，保留 2 位）",
              "- 超额收益 = 标的区间收益 − 基准同期区间收益（样本：同上；"
              f"窗口：同区间；单位：百分点，保留 2 位；基准 {bench_name} {benchmark}）",
              "- 入场价 = 当日第一根 5min K 的收盘价（样本：有分时序列的标的；窗口：09:35；单位：元）",
              "- 样本 N = 成功算出区间收益的标的数（样本：当日 picks；窗口：当日；单位：只）",
              "- 对齐方式 = 时间戳对齐优先，首根错开时退按根号对齐并在行内标 x_align"
              "（样本：同上；窗口：当日；单位：枚举 timestamp/index）",
              ]
    lines += ["> 缺时点一律置 `—`，不补点、不插值、不前值填充；复权口径 `none`（5min 与日 K 均不复权）。",
              "",
              f"> {get_disclaimer_text()}",
              "",
              f"> {COPYRIGHT_LINE}",
              ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Alpha 衰减基线：30min / 2h / 收盘超额")
    ap.add_argument("--date", default="")
    ap.add_argument("--benchmark", default="sz399006", help="基准指数代码（默认创业板指）")
    ap.add_argument("--codes", default="", help="指定标的（逗号分隔，默认取当日 picks）")
    ap.add_argument("--out", default="", help="输出 md 路径（默认 output/{date}/alpha-decay.md）")
    args = ap.parse_args(argv)

    cfg = get_config()
    date = args.date or "2026-12-10"
    codes = [c.strip() for c in args.codes.split(",") if c.strip()] or None
    picks = load_picks(date, cfg, codes)
    if not picks:
        print(f"[alpha_decay] {date} 没有 picks（output 与缓存都没有），无法计算。"
              f"先跑 `python scripts/run_day.py --stage premarket --date {date} --offline`。")
        return 2

    bench_pts, bench_origin = load_series_points(args.benchmark, date, cfg)
    rows: list[dict] = []
    sources: dict[str, str] = {args.benchmark: bench_origin}
    gaps: list[str] = []
    if not bench_pts:
        gaps.append(f"基准 {args.benchmark} 无序列 → 所有超额列置 —")
    for pk in picks:
        code = str(pk.get("code") or "")
        pts, origin = load_series_points(code, date, cfg)
        sources[code] = origin
        if not pts:
            gaps.append(f"{code} 无分时序列（archive/fixture 都没有）→ 跳过，不用其他标的替代")
            continue
        res = compute_decay(pts, bench_pts)
        if not res.get("ok"):
            gaps.append(f"{code} 序列不足：{res.get('reason')}")
            continue
        rows.append({"code": code, "name": pk.get("name"), **{k: v for k, v in res.items() if k != "ok"}})

    n = len(rows)
    bench_name = BENCHMARKS.get(args.benchmark, args.benchmark)
    md = render_md(date, rows, benchmark=args.benchmark, bench_name=bench_name, n=n,
                   sources=sources, gaps=gaps)
    out = Path(args.out) if args.out else (cfg.root / "output" / date / "alpha-decay.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")

    print("=" * 96)
    print(f"alpha_decay  date={date}  benchmark={args.benchmark}({bench_name})  样本 N={n}")
    print("=" * 96)
    hdr = f"{'code':10}{'entry':>9}{'30min':>9}{'2h':>9}{'close':>9}{'ex30m':>9}{'ex2h':>9}{'exclose':>10}{'bars':>6}"
    print(hdr)
    for r in rows:
        def f(v):
            x = num(v)
            return "—" if x is None else f"{x:+.2f}"
        print(f"{str(r.get('code')):10}{num(r.get('entry')) if r.get('entry') is not None else '—':>9}"
              f"{f(r.get('ret_30min')):>9}{f(r.get('ret_2h')):>9}{f(r.get('ret_close')):>9}"
              f"{f(r.get('excess_30min')):>9}{f(r.get('excess_2h')):>9}{f(r.get('excess_close')):>10}"
              f"{r.get('bars'):>6}")
    if n < MIN_SAMPLE:
        print(f"\n样本 N={n} < {MIN_SAMPLE}：不做统计判断（无胜率/均值/分位），只出逐笔明细。")
    if gaps:
        print("\n缺口：")
        for g in gaps[:6]:
            print("  -", g)
    print(f"\n已写入 {out}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
