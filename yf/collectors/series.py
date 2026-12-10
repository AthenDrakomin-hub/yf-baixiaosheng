"""分时序列适配器（t19）：新浪 5min K 线 + 腾讯分时，双源主备。

## 选型结论（github-tech-optimizer 流程，详见 docs/series-source.md §1）

| 维度 | 新浪 getKLineData（**主源**） | 腾讯 minute/query（**备源**） | 东财 push2 分时（弃用） |
|---|---|---|---|
| 接口 | `quotes.sina.cn/.../CN_MarketDataService.getKLineData?scale=5&datalen=48` | `web.ifzq.gtimg.cn/appstock/app/minute/query` | `push2/.../stock/fflow`、`stock/trends2` |
| 实测 | 200，**48 点/日**（正好一个交易日 5min），含 open/high/low/close/volume/amount | 200，**1min 全量**（240 点），HHMM 文本行 | clist 系 **502**（本机 IP 限流，t3 起持续不可用） |
| 港股 | ✗（返回 `__ERROR`，CN_MarketDataService 不支持港股） | ✓ `hkHSI` / `hk00700` 均可 | ✗ |
| 指敿 | ✓ `sh000001` | ✓ `sh000001` | ✗ |
| 日 K | ✓ `scale=240&datalen=250`（实测 250 根） | 需 mkline（`web3.ifzq` 连接失败） | ✗ |
| 限频 | 经验 ≤3 req/s，本适配器按 host 走令牌桶 | 经验 ≤5 req/s | — |
| 复权 | 5min **不复权**（当日/近 48 根内无除权影响）；日 K 亦不复权，`adjust=none` 明写 | 同 | — |

结论：**A 股/指数走新浪 5min（一次拿满 48 点），港股与腾讯独有的标的走腾讯 1min 再聚合到 5min**；
腾讯 mkline 不可用（连接被重置），所以「1min→5min 聚合」是备源的唯一路径，聚合≠插值：只取每 5 分钟
桶内**最后一根的真实成交价**并累加成交量，不生成任何不存在的点。

## 输出契约（data-contract §8 扩展）

    x_series = {
      "<code>": {
        "points": [{"ts": "2026-12-09T09:35:00+08:00", "price": 3.02, "volume": 12345}, ...],
        "scale": "5min" | "1min",
        "source": "sina_kline_5min" | "tencent_minute",
        "data_as_of": "...", "is_proxy": false, "code": "sh600255"
      }
    }

失败一律 `None` + `data_gaps`，**不拼凑、不插值、不前值填充**（t19 纪律）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable, Mapping, Sequence

from ..config import Config, get_config
from ..http import HttpClient, get_client
from ..mapping import map_fields
from ..util import (
    dg,
    envelope as make_envelope,
    fill_missing_keys,
    iso_now,
    num,
    parse_dt_iso,
    to_int,
)
from .base import CollectorError, SourceRun, run_chain, src_cfg

__all__ = [
    "fetch_series",
    "SERIES_FIELDS",
    "build_universe",
    "resample_points",
    "normalize_series_payload",
]

SERIES_FIELDS = ("points", "scale", "source", "data_as_of", "is_proxy")

# 指数固定纳入（覆盖 A 股/港股两条走势条）
DEFAULT_INDEXES = ("sh000001", "sz399001", "sz399006", "hkHSI", "hkHSTECH")


# --------------------------------------------------------------------------- 代码规范化


def _a_symbol(code: str) -> str | None:
    """A 股 6 位代码 → 新浪/腾讯 symbol（sh/sz/bj 前缀）。已带前缀原样返回。"""
    c = str(code or "").strip()
    if not c:
        return None
    if re.match(r"^(sh|sz|bj)\d{6}$", c, re.I):
        return c.lower()
    if re.match(r"^\d{6}$", c):
        if c.startswith(("60", "68", "51", "58", "11", "5")):
            return "sh" + c
        if c.startswith(("4", "8", "92")):
            return "bj" + c
        return "sz" + c
    return None


def _is_hk_symbol(sym: str) -> bool:
    return str(sym).lower().startswith("hk")


def _qq_code(sym: str) -> str:
    """腾讯 minute 接口的 code：A 股 sh600255 / 港股 hkHSI、hk00700、hkHSTECH。

    腾讯的港股 code 前缀固定小写 `hk`，后半段原样保留（hsI/HSTECH/00700 都是大小写敏感的键）。
    """
    s = str(sym).strip()
    if _is_hk_symbol(s):
        return "hk" + s[2:]
    return _a_symbol(s) or s


# --------------------------------------------------------------------------- 解析


def _points_from_sina(payload: Any) -> list[dict]:
    """新浪 getKLineData：list[{day, open, high, low, close, volume, amount, ma_*}]。"""
    if not isinstance(payload, list):
        return []
    out: list[dict] = []
    for row in payload:
        ts = parse_dt_iso(dg(row, "day"))
        price = num(dg(row, "close"))
        if not ts or price is None:
            continue
        out.append({"ts": ts, "price": price, "volume": to_int(dg(row, "volume")),
                    "high": num(dg(row, "high")), "low": num(dg(row, "low"))})
    return out


def _points_from_qq_minute(payload: Any, code: str) -> list[dict]:
    """腾讯 minute：{"data":{"<code>":{"data":{"data":["0930 3.00 301605 90481500.00", ...]}}}}。

    文本行格式：`HHMM 价格 成交量(手) 成交额(元)`。没有日期 → 需要外部传入 date 拼成 ts。
    """
    node = dg(payload, "data", code) or {}
    rows = dg(node, "data", "data") or []
    date = str(dg(node, "data", "date") or node.get("date") or "").strip()
    out: list[dict] = []
    for line in rows:
        parts = str(line).split()
        if len(parts) < 3:
            continue
        hhmm = parts[0]
        if len(hhmm) != 4 or not hhmm.isdigit():
            continue
        price = num(parts[1])
        if price is None:
            continue
        ts = None
        if re.fullmatch(r"\d{8}", date):
            ts = parse_dt_iso(f"{date[:4]}-{date[4:6]}-{date[6:]}T{hhmm[:2]}:{hhmm[2:]}:00")
        elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            ts = parse_dt_iso(f"{date}T{hhmm[:2]}:{hhmm[2:]}:00")
        out.append({"ts": ts, "price": price, "volume": to_int(parts[2]),
                    "hhmm": hhmm})
    return out


def resample_points(points: Sequence[Mapping[str, Any]], k: int = 5) -> list[dict]:
    """1min → 5min 聚合：每 k 根取**最后一根的真实价格**，成交量累加。

    这不是插值：每个输出点都能对应到一根真实成交的 K 线；桶内不足 k 根时保留最后真实点。
    """
    if not points or k <= 1:
        return [dict(p) for p in points]
    ordered = sorted(points, key=lambda p: str(p.get("ts") or p.get("hhmm") or ""))
    out: list[dict] = []
    vol_sum = 0
    count = 0
    for p in ordered:
        vol_sum += to_int(p.get("volume")) or 0
        count += 1
        if count % k == 0:
            out.append({"ts": p.get("ts"), "price": p.get("price"), "volume": vol_sum,
                        "hhmm": p.get("hhmm"), "x_aggregated_from": k})
            vol_sum = 0
    if count % k:          # 尾部不足一个桶：保留最后一个真实点，不丢
        last = ordered[-1]
        out.append({"ts": last.get("ts"), "price": last.get("price"), "volume": vol_sum,
                    "hhmm": last.get("hhmm"), "x_aggregated_from": count % k})
    return out


def _series_record(code: str, points: list[dict], *, scale: str, source: str,
                   is_proxy: bool = False, extra: Mapping[str, Any] | None = None) -> dict:
    clean = [{k: v for k, v in p.items() if k in ("ts", "price", "volume")} for p in points]
    rec = {
        "code": code,
        "points": clean,
        "scale": scale,
        "source": source,
        "data_as_of": (clean[-1].get("ts") if clean else None) or iso_now(),
        "is_proxy": bool(is_proxy),
    }
    if extra:
        rec.update({k: v for k, v in extra.items() if k not in ("points",)})
    return fill_missing_keys(rec, ("code",) + SERIES_FIELDS)


# --------------------------------------------------------------------------- 单序列抓取


def _fetch_one(cfg: Config, client: HttpClient, code: str, *, scale: str = "5min",
               datalen: int = 48) -> tuple[dict | None, list[str]]:
    """抓一条序列：A 股/指数走新浪，港股/腾讯专有走腾讯（1min 聚合到 5min）。"""
    notes: list[str] = []
    sym = _qq_code(code)
    is_hk = _is_hk_symbol(sym)

    # 1) 新浪 5min（仅 A 股与 A 股指数）
    if not is_hk:
        sid = "sina_kline_5min"
        try:
            s = src_cfg(cfg, sid)
            res = client.get(str(s.get("base")), source_id=sid, encoding=s.get("encoding"),
                             params={"symbol": sym, "scale": 5, "datalen": int(datalen)},
                             refer=s.get("referer"), expect="json")
            if res.ok:
                pts = _points_from_sina(res.json)
                if len(pts) >= 2:
                    return _series_record(sym, pts, scale="5min", source=sid), notes
                notes.append(f"{sym} sina: 解析 {len(pts)} 点（不足 2 点）")
            else:
                if isinstance(res.json, Mapping) and res.json.get("__ERROR"):
                    notes.append(f"{sym} sina: __ERROR {res.json.get('__ERRORMSG')}")
                else:
                    notes.append(f"{sym} sina: {res.error} (http={res.http_status})")
        except CollectorError as e:
            notes.append(f"{sym} sina: {e}")

    # 2) 腾讯分时（A 股备源 / 港股唯一源）
    sid2 = "tencent_minute"
    try:
        s2 = src_cfg(cfg, sid2)
        res2 = client.get(str(s2.get("base")), source_id=sid2, params={"code": sym, "_var": "min_data"},
                          refer=s2.get("referer"), expect="text")
        if res2.ok and res2.text:
            payload = _parse_qq_var(res2.text)
            raw = _points_from_qq_minute(payload, sym)
            if len(raw) >= 2:
                pts = raw if scale == "1min" else resample_points(raw, 5)
                rec = _series_record(sym, pts, scale=("1min" if scale == "1min" else "5min"),
                                     source=sid2, extra={"x_native_scale": "1min",
                                                         "x_raw_points": len(raw)})
                return rec, notes
            notes.append(f"{sym} tencent: 解析 {len(raw)} 点")
        else:
            notes.append(f"{sym} tencent: {res2.error} (http={res2.http_status})")
    except CollectorError as e:
        notes.append(f"{sym} tencent: {e}")
    return None, notes


def _parse_qq_var(text: str) -> Any:
    """腾讯返回 `min_data={...}`（不是标准 JSON），从第一个 `{` 开始解析。"""
    t = (text or "").strip()
    i = t.find("{")
    if i < 0:
        return None
    try:
        return json.loads(t[i:])
    except json.JSONDecodeError:
        j = t.rfind("}")
        if j > i:
            try:
                return json.loads(t[i:j + 1])
            except json.JSONDecodeError:
                return None
    return None


# --------------------------------------------------------------------------- 股票池


def build_universe(ctx=None, *, limit: int = 40, cfg: Config | None = None,
                   picks: Sequence[str] | None = None) -> list[str]:
    """当日需要拉分时的序列清单（≤limit）：指数 + picks + 涨停池强势股 + 板块领涨股 + 主力净额榜。

    顺序即优先级，去重后截断；**不引入任何未在当日报表里出现过的标的**。
    `picks` 由调用方显式传入（run_day 从 premarket/evening 报告里取），避免本模块去猜报告在哪。
    """
    cfg = cfg or get_config()
    kc = cfg.kind_cfg("series.series")
    uni = (kc.get("universe") or {})
    out: list[str] = []
    seen: set[str] = set()

    def push(code: Any, prefix: bool = True) -> None:
        c = _a_symbol(str(code)) if prefix else str(code or "").strip()
        if not c or c in seen:
            return
        seen.add(c)
        out.append(c)

    for idx in (uni.get("indexes") or DEFAULT_INDEXES):
        push(idx, prefix=False)          # 指数已带前缀（含 hkHSI）

    for code in (picks or []):
        push(code)

    if ctx is not None:
        pool = sorted(ctx.records("limit_up_pool"),
                      key=lambda r: -(num(r.get("seal_ratio")) or 0.0))
        for r in pool[: int(uni.get("limit_up_top") or 15)]:
            push(r.get("code"))
        for r in ctx.records("stock_flow")[: int(uni.get("stock_flow_top") or 8)]:
            push(r.get("scope_id"))
        for r in ctx.records("sector_flow")[: int(uni.get("sector_leaders") or 10)]:
            push(r.get("x_leader_code") or r.get("leader_code"))
    else:
        # 没有 ctx（脚本单独跑）时，从缓存/fixture 里拿同一批池子，保证 CLI 也能覆盖到个股
        for code in _universe_from_cache(cfg, uni):
            push(code)

    return out[:limit]


def _universe_from_cache(cfg: Config, uni: Mapping[str, Any]) -> list[str]:
    """无 ctx 时从 last_good/fixture 取涨停池、主力净额榜、板块领涨股。"""
    try:
        from ..cache import get_cache
    except Exception:  # noqa: BLE001
        return []
    cache = get_cache(cfg)
    out: list[str] = []

    def rows(kind: str) -> list[dict]:
        hit = cache.last_good(kind) or cache.load_fixture(kind)
        return list(dg(hit.envelope if hit else None, "records", default=[]) or [])

    pool = sorted(rows("limit_up_pool"), key=lambda r: -(num(r.get("seal_ratio")) or 0.0))
    out += [str(r.get("code") or "") for r in pool[: int(uni.get("limit_up_top") or 15)]]
    out += [str(r.get("scope_id") or "") for r in rows("stock_flow")[: int(uni.get("stock_flow_top") or 8)]]
    for r in rows("sector_flow")[: int(uni.get("sector_leaders") or 10)]:
        out.append(str(r.get("x_leader_code") or r.get("leader_code") or ""))
    return [c for c in out if c]


# --------------------------------------------------------------------------- 对外入口


def fetch_series(
    *,
    codes: Sequence[str] | None = None,
    picks: Sequence[str] | None = None,
    scale: str = "5min",
    trade_date: str | None = None,
    limit: int | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
    ctx=None,
) -> dict:
    """分时序列（entity=series，扩展实体）。单条失败只记 gap，不影响其它序列。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    kc = cfg.kind_cfg("series.series")
    max_n = int(limit or kc.get("max_series") or 40)
    datalen = int(kc.get("datalen") or 48)
    universe = [str(c) for c in (codes or build_universe(ctx, limit=max_n, cfg=cfg, picks=picks))][:max_n]

    def _primary() -> SourceRun:
        records: list[dict] = []
        gaps: list[dict] = []
        notes: list[str] = []
        for sym in universe:
            rec, nts = _fetch_one(cfg, client, sym, scale=scale, datalen=datalen)
            notes.extend(nts)
            if rec is None:
                gaps.append({"field": f"x_series.{sym}", "reason": "；".join(nts)[:200] or "两源均失败",
                             "since": trade_date or iso_now()[:10], "impact": "该序列在 dashboard 按 null 渲染"})
                continue
            records.append(rec)
        if not records:
            raise CollectorError("series: 全部序列抓取失败 -> " + "；".join(notes[:4]))
        ok = [r for r in records if len(r.get("points") or []) >= 2]
        if not ok:
            raise CollectorError("series: 无有效序列（点数 <2）")
        data_as_of = max((str(r.get("data_as_of")) for r in ok), default=iso_now())
        return SourceRun.of(
            ok, {"name": "series_multi", "endpoint": "sina_kline_5min + tencent_minute"},
            data_as_of=data_as_of,
            extra={"x_gaps": gaps, "x_universe": universe, "x_scale": scale,
                   "x_sources": {r["code"]: r["source"] for r in ok},
                   "x_note": "5min 为新浪原生；腾讯 1min 聚合到 5min（取桶内最后一根真实价，不插值）"},
            notes=notes[:20],
        )

    env = run_chain(
        kind="series", entity="series", zone="mixed",
        primary=_primary, cfg=cfg, client=client, trade_date=trade_date,
        required_fields=("code", "points", "scale", "source"),
    )
    # 把抓取期 gaps 合并进信封（run_chain 的 x_trace 不含业务 gaps）
    trace_gaps = dg(env, "x_gaps", default=None)
    if trace_gaps:
        env.setdefault("x_data_gaps", []).extend(trace_gaps)
    return env


def normalize_series_payload(env: Mapping[str, Any] | None) -> dict[str, dict]:
    """把 series 信封转成 dashboard 需要的 `{code: {points, scale, source, data_as_of, is_proxy}}`。"""
    out: dict[str, dict] = {}
    for rec in (dg(env, "records", default=[]) or []):
        code = str(rec.get("code") or "")
        pts = rec.get("points") or []
        if not code or len(pts) < 2:
            continue
        out[code] = {
            "points": [{"ts": p.get("ts"), "price": p.get("price"), "volume": p.get("volume")}
                       for p in pts],
            "scale": rec.get("scale"),
            "source": rec.get("source"),
            "data_as_of": rec.get("data_as_of"),
            "is_proxy": bool(rec.get("is_proxy")),
        }
    return out
