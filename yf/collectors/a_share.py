"""A 股适配器：行情快照 / 涨停池 / 板块资金 / 个股主力净额 / 龙虎榜（含营业部明细）。

对外每个 fetch_* 返回**契约信封**（data-contract.md §0.2），失败时返回带 x_degraded 的信封
并从 fixture/last-good 降级，绝不抛异常。

实测口径（T1 data-sources.md + t3 probe-results.md）：
  * clist 的 pz 上限 100（>100 直接 502）；全市场 5567 条 -> 56 页；
  * clist 带 fltt=2 时价格已是小数，**不要再除 1000**；
  * 涨停池 p 字段是 x1000 整数（6680 -> 6.68），fbt/lbt 是 HHMMSS 整数需补零再切片；
  * 涨停池必须带 ut + date，缺参 HTTP 200 但 rc=102 -> 必须显式抛错，不许当空数据；
  * 涨停池不含量比，靠 ulist.np/get 补齐，ulist 挂了退腾讯 qt.gtimg.cn（实测量比一致）；
  * 龙虎榜必须带 filter=(TRADE_DATE='YYYY-MM-DD')，否则返回 2015 年数据；
  * 龙虎榜主表的 BUY_SEAT/SELL_SEAT 是数字编码不是营业部名，席位明细必须走
    RPT_BILLBOARD_DAILYDETAILSBUY / ...SSELL（实测可用，含 BUY/SELL/NET）。
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..http import HttpClient, get_client
from ..mapping import map_fields
from ..rules import get_seat_rules, get_sectors
from ..util import (
    apply_instrument_type,
    board_of,
    current_trade_date,
    dg,
    epoch_to_iso,
    fill_missing_keys,
    first_num,
    iso_now,
    is_at_limit,
    limit_prices,
    market_of_code,
    num,
    parse_dt_iso,
    pct,
    secid_of,
    strip_html,
    to_int,
)
from .base import (
    CollectorError,
    SourceRun,
    fetch_json_source,
    fetch_pages,
    list_of,
    require_rc,
    require_success,
    run_chain,
    src_cfg,
)

__all__ = [
    "fetch_quotes",
    "fetch_limit_up_pool",
    "fetch_sector_flow",
    "fetch_stock_flow",
    "fetch_lhb",
    "fetch_margin",
    "QUOTE_FIELDS",
    "LIMIT_UP_FIELDS",
    "LHB_FIELDS",
    "FUND_FLOW_FIELDS",
]

# --------------------------------------------------------------------------- 契约字段表

QUOTE_FIELDS = (
    "ts", "code", "market", "secid", "name", "price", "prev_close", "open", "high", "low",
    "change_pct", "change_amt", "volume", "amount", "amplitude_pct", "turnover_rate",
    "vol_ratio", "speed_pct", "limit_up_price", "limit_down_price", "is_limit_up",
    "is_limit_down", "pe_ttm", "pb", "total_mv", "float_mv", "board", "industry",
    "industry_std", "suspended",
)

LIMIT_UP_FIELDS = (
    "pool_date", "summary", "code", "market", "name", "price", "change_pct",
    "first_seal_time", "last_seal_time", "seal_amount", "seal_ratio", "broken_count",
    "is_broken", "consecutive_days", "stat_days", "stat_boards", "turnover_rate",
    "vol_ratio", "amount", "float_mv", "industry", "reason_tags",
)

LHB_FIELDS = (
    "trade_date", "code", "market", "name", "close_price", "change_pct", "reason",
    "market_amount", "buy_amount", "sell_amount", "net_buy", "net_ratio", "turnover_rate",
    "institution_net", "northbound_net", "broker_seat_net", "seat_agreement", "seats",
)

FUND_FLOW_FIELDS = (
    "flow_type", "scope", "scope_id", "scope_name", "period", "net_amount", "buy_amount",
    "sell_amount", "net_ratio", "cumulative_net_5d", "rank", "constituent_count",
    "limit_up_count", "channel", "turnover_amount", "net_buy_available", "data_granularity",
    "top_active", "margin_balance", "margin_buy_amount", "margin_buy_ratio", "short_balance",
    "share_total", "share_change", "note",
)


def _td(cfg: Config, trade_date: str | None) -> str:
    return trade_date or current_trade_date(holidays=cfg.holidays)


# --------------------------------------------------------------------------- 行情快照


def _quote_record(raw: Mapping[str, Any], *, ts_fallback: str | None, cfg: Config | None = None) -> dict | None:
    """clist 一条记录 -> 契约 quote 记录。

    v1.1 前向兼容：
      * market 白名单取自 config.markets.known，代码不写死；
      * 港股个股禁止出现在 A 股 quote（只能走 hk_quote），避免同一标的两个真值；
      * 非股票走 apply_instrument_type，把估值/市值/涨跌停字段清成 null。
    """
    code = raw.get("code")
    name = raw.get("name")
    market = market_of_code(code, raw.get("f13_raw"))
    if cfg is not None:
        if str(market) == cfg.hk_equity_market:
            return None
        if not cfg.market_known(market):
            return None
    prev_close = num(raw.get("prev_close"))
    price = num(raw.get("price"))
    lu, ld = limit_prices(prev_close, code, name)
    rec = {
        "ts": epoch_to_iso(raw.get("quote_ts_epoch")) or ts_fallback,
        "code": str(code) if code else None,
        "market": market,
        "secid": secid_of(code, market),
        "name": name,
        "price": price,
        "prev_close": prev_close,
        "open": num(raw.get("open")),
        "high": num(raw.get("high")),
        "low": num(raw.get("low")),
        "change_pct": pct(raw.get("change_pct")),
        "change_amt": num(raw.get("change_amt")),
        "volume": to_int(raw.get("volume")),
        "amount": num(raw.get("amount")),
        "amplitude_pct": pct(raw.get("amplitude_pct")),
        "turnover_rate": pct(raw.get("turnover_rate")),
        "vol_ratio": pct(raw.get("vol_ratio")),
        "speed_pct": pct(raw.get("speed_pct")),
        "limit_up_price": lu,
        "limit_down_price": ld,
        "is_limit_up": is_at_limit(price, lu),
        "is_limit_down": is_at_limit(price, ld),
        "pe_ttm": first_num(raw.get("pe_ttm"), raw.get("pe_dynamic")),
        "pb": num(raw.get("pb")),
        "total_mv": num(raw.get("total_mv")),
        "float_mv": num(raw.get("float_mv")),
        "board": board_of(code, name),
        "industry": raw.get("industry"),
        "industry_std": "EM" if raw.get("industry") else None,
        "suspended": bool(price is None or price == 0),
    }
    rec = fill_missing_keys(rec, QUOTE_FIELDS)
    return apply_instrument_type(rec, "equity", value_unit="cny_share")


def _quotes_from_push2(cfg: Config, client: HttpClient, td: str, max_pages: int, page_size: int | None) -> SourceRun:
    sid = "eastmoney_push2_clist"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    items, meta = fetch_pages(cfg, client, sid, list_path=("data", "diff"), total_path=("data", "total"),
                              page_size=page_size, max_pages=max_pages, trade_date=td)
    fallback_ts = iso_now()
    built = [_quote_record(map_fields(it, fmap), ts_fallback=fallback_ts, cfg=cfg) for it in items]
    records = [r for r in built if r is not None]
    skipped = len(built) - len(records)
    if not records:
        raise CollectorError(f"{sid}: 解析 0 条有效行情（市场枚举全部不合法）")
    stamps = [r["ts"] for r in records if r.get("ts")]
    data_as_of = max(stamps) if stamps else fallback_ts
    return SourceRun.of(
        records, {"name": sid, "endpoint": s.get("base")},
        data_as_of=data_as_of, endpoint=str(s.get("base")),
        http_status=meta.get("http_status"), latency_ms=meta.get("latency_ms"),
        notes=[f"pages={meta.get('pages')} total={meta.get('total')} pz={page_size or 100}",
               f"skipped_market={skipped}"],
        extra={"x_total": meta.get("total"), "x_pages": meta.get("pages"), "x_skipped_market": skipped},
        trade_date=td,
    )


def _parse_sina_payload(text: str) -> dict[str, list[str]]:
    """`var hq_str_sh600036="名称,今开,...";` -> {"sh600036": [字段...]}"""
    out: dict[str, list[str]] = {}
    for m in re.finditer(r'var hq_str_([a-z]{2}\d{6})="([^"]*)"', text or ""):
        key, body = m.group(1), m.group(2)
        if body:
            out[key] = body.split(",")
    return out


def _quotes_from_sina(cfg: Config, client: HttpClient, td: str, codes: Sequence[str] | None = None) -> SourceRun:
    """备源：新浪按代码批量。必须显式给 codes（无法拉全市场）。"""
    sid = "sina_hq"
    s = src_cfg(cfg, sid)
    pos = s.get("positions") or {}
    codes = list(codes or [])[:100]
    if not codes:
        raise CollectorError("sina_hq fallback needs explicit code list")
    res = client.get(f"{s.get('base')}{','.join(codes)}", source_id=sid,
                     encoding=s.get("encoding"), expect="text")
    if not res.ok:
        raise CollectorError(f"{sid}: {res.error}")
    parsed = _parse_sina_payload(res.text or "")
    records = []
    for key, fields in parsed.items():
        def at(k: str, _f=fields):
            i = pos.get(k)
            return _f[int(i)] if isinstance(i, int) and int(i) < len(_f) else None

        code = key[2:]
        market = "SH" if key.startswith("sh") else ("BJ" if key.startswith("bj") else "SZ")
        price, prev_close = num(at("price")), num(at("prev_close"))
        lu, ld = limit_prices(prev_close, code, at("name"))
        ts = parse_dt_iso(f"{at('date')} {at('time')}") if at("date") and at("time") else iso_now()
        high, low = num(at("high")), num(at("low"))
        rec = {
            "ts": ts, "code": code, "market": market, "secid": secid_of(code, market),
            "name": at("name"), "price": price, "prev_close": prev_close,
            "open": num(at("open")), "high": high, "low": low,
            "change_pct": pct((price / prev_close - 1) * 100) if price and prev_close else None,
            "change_amt": round(price - prev_close, 2) if price is not None and prev_close else None,
            "volume": to_int(at("volume_shares"), 0.01),   # 股 -> 手
            "amount": num(at("amount")),
            "amplitude_pct": pct((high - low) / prev_close * 100) if high is not None and low is not None and prev_close else None,
            "turnover_rate": None, "vol_ratio": None, "speed_pct": None,
            "limit_up_price": lu, "limit_down_price": ld,
            "is_limit_up": is_at_limit(price, lu), "is_limit_down": is_at_limit(price, ld),
            "pe_ttm": None, "pb": None, "total_mv": None, "float_mv": None,
            "board": board_of(code, at("name")), "industry": None, "industry_std": None,
            "suspended": bool(price is None or price == 0),
        }
        records.append(apply_instrument_type(fill_missing_keys(rec, QUOTE_FIELDS), "equity", value_unit="cny_share"))
    if not records:
        raise CollectorError(f"{sid}: 解析 0 条（返回体可能被拦）")
    return SourceRun.of(
        records, {"name": sid, "endpoint": s.get("base")},
        data_as_of=max((r["ts"] for r in records if r.get("ts")), default=iso_now()),
        endpoint=str(s.get("base")), http_status=res.http_status, latency_ms=res.latency_ms,
        notes=["备源：量比/换手/市值/估值类字段为 null（新浪不提供）"], trade_date=td,
    )


def _quotes_from_sina_market(cfg: Config, client: HttpClient, td: str, max_pages: int = 0) -> SourceRun:
    """备源：新浪行情中心全市场分页（push2 clist 被限流时的全市场兜底）。

    实测 `Market_Center.getHQNodeData?node=hs_a` num 上限 100，total 5582 -> 56 页。
    缺量比/涨速（源不提供，给 null）；成交量是「股」要 /100，市值是「万元」要 x10000。
    """
    sid = "sina_market_center"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    size = int(min(int(s.get("page_size_max") or 100), int((s.get("params") or {}).get("num") or 100)))
    items: list[dict] = []
    pages = 0
    total = None
    cnt_url = str(s.get("count_base") or "")
    if cnt_url:
        cres = client.get(cnt_url, source_id=sid, params=dict(s.get("total_probe") or {}),
                          encoding=s.get("encoding"), expect="text")
        if cres.ok and cres.text:
            total = to_int(cres.text.strip().strip('"'))
    hard_cap = max_pages or (int(total / size) + 2 if total else 60)
    for page in range(1, hard_cap + 1):
        res = fetch_json_source(cfg, client, sid, overrides={"page": page, "num": size})
        if not res.ok:
            if page == 1:
                raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
            break
        chunk = res.json if isinstance(res.json, list) else []
        if not chunk:
            break
        items.extend(chunk)
        pages = page
        if len(chunk) < size or (total and len(items) >= total):
            break
    if not items:
        raise CollectorError(f"{sid}: 分页结果为空 (total={total})")
    ts_fallback = iso_now()
    records = []
    for it in items:
        raw = map_fields(it, fmap)
        sym = str(raw.get("symbol") or "")
        code = str(raw.get("code") or "").strip()
        if not code:
            continue
        market = "SH" if sym.startswith("sh") else ("BJ" if sym.startswith("bj") else "SZ")
        if cfg is not None and not cfg.market_known(market):
            continue
        prev_close, price = num(raw.get("prev_close")), num(raw.get("price"))
        high, low = num(raw.get("high")), num(raw.get("low"))
        lu, ld = limit_prices(prev_close, code, raw.get("name"))
        rec = {
            "ts": ts_fallback, "code": code, "market": market, "secid": secid_of(code, market),
            "name": raw.get("name"), "price": price, "prev_close": prev_close,
            "open": num(raw.get("open")), "high": high, "low": low,
            "change_pct": pct(raw.get("change_pct")), "change_amt": num(raw.get("change_amt")),
            "volume": to_int(raw.get("volume_shares"), 0.01),      # 股 -> 手
            "amount": num(raw.get("amount")),
            "amplitude_pct": pct((high - low) / prev_close * 100) if high is not None and low is not None and prev_close else None,
            "turnover_rate": pct(raw.get("turnover_rate")),
            "vol_ratio": None,       # 新浪不提供量比
            "speed_pct": None,
            "limit_up_price": lu, "limit_down_price": ld,
            "is_limit_up": is_at_limit(price, lu), "is_limit_down": is_at_limit(price, ld),
            "pe_ttm": num(raw.get("pe_ttm")), "pb": num(raw.get("pb")),
            "total_mv": num(raw.get("total_mv_wan"), 10000.0),
            "float_mv": num(raw.get("float_mv_wan"), 10000.0),
            "board": board_of(code, raw.get("name")), "industry": None, "industry_std": None,
            "suspended": bool(price is None or price == 0),
        }
        records.append(apply_instrument_type(fill_missing_keys(rec, QUOTE_FIELDS), "equity", value_unit="cny_share"))
    if not records:
        raise CollectorError(f"{sid}: 解析 0 条")
    return SourceRun.of(
        records, {"name": sid, "endpoint": s.get("base")},
        data_as_of=ts_fallback, endpoint=str(s.get("base")),
        notes=[f"pages={pages} total={total}", "备源：vol_ratio/speed_pct/industry 为 null（新浪不提供）"],
        extra={"x_total": total, "x_pages": pages, "x_backup": "sina_market_center"},
        trade_date=td,
    )


def fetch_quotes(
    *,
    trade_date: str | None = None,
    max_pages: int | None = None,
    page_size: int | None = None,
    codes: Sequence[str] | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """全市场行情快照（entity=quote）。

    降级链：东财 clist（主）-> 新浪行情中心全市场（备）-> 新浪按代码批量（需 codes）。
    max_pages=0 表示拉全市场。
    """
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.quote")
    pages = int(kc.get("max_pages", 0) if max_pages is None else max_pages)
    psize = int(page_size or kc.get("page_size") or 100)
    primary_id = kc.get("primary", "eastmoney_push2_clist")
    if primary_id != "eastmoney_push2_clist":
        raise CollectorError(f"unsupported primary for quote: {primary_id}")

    fallbacks = []
    for fid in (kc.get("fallback") or []):
        if fid == "sina_market_center":
            fallbacks.append(("sina_market_center", lambda: _quotes_from_sina_market(cfg, client, td, pages)))
        elif fid == "sina_hq" and codes:
            fallbacks.append(("sina_hq", lambda c=codes: _quotes_from_sina(cfg, client, td, c)))

    return run_chain(
        kind="quote", entity="quote", zone="a_share",
        primary=lambda: _quotes_from_push2(cfg, client, td, pages, psize),
        fallbacks=fallbacks, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "market", "price", "prev_close"),
    )


# --------------------------------------------------------------------------- 涨停池


def _tencent_batch_quotes(cfg: Config, client: HttpClient, codes: Sequence[str]) -> dict[str, dict]:
    """腾讯 A 股批量行情（按代码取）：ulist 不可用时的量比/换手/市值备源。

    实测 000521 量比 4.35 / 换手 35.15 / 涨停价 6.68 与 push2 f10/f8 完全一致。
    只支持按代码取，不能拉全市场 -> 只做补齐与备源。
    """
    sid = "tencent_a_share"
    try:
        s = src_cfg(cfg, sid)
    except CollectorError:
        return {}
    pos = s.get("positions") or {}
    scale = s.get("unit_scale") or {}
    chunk_size = int(s.get("max_codes_per_call") or 60)
    out: dict[str, dict] = {}

    def at(fields: Sequence[str], key: str):
        i = pos.get(key)
        if not isinstance(i, int) or not (0 <= i < len(fields)):
            return None
        return fields[i]

    for i in range(0, len(codes), chunk_size):
        chunk = [str(c) for c in codes[i:i + chunk_size]]
        q = ",".join(("sh" if c.startswith("6") else ("bj" if c.startswith(("4", "8", "92")) else "sz")) + c
                     for c in chunk)
        res = client.get(f"{s.get('base')}{q}", source_id=sid, encoding=s.get("encoding"), expect="text")
        if not res.ok or not res.text:
            continue
        for line in (res.text or "").split(";"):
            line = line.strip()
            if not line or "=" not in line:
                continue
            fields = line.split("=", 1)[-1].strip().strip('"').split("~")
            if len(fields) < 50:
                continue
            code = str(at(fields, "code") or "")[-6:]
            if not code:
                continue
            out[code] = {
                "code": code,
                "name": at(fields, "name"),
                "price": num(at(fields, "price")),
                "prev_close": num(at(fields, "prev_close")),
                "open": num(at(fields, "open")),
                "high": num(at(fields, "high")),
                "low": num(at(fields, "low")),
                "change_amt": num(at(fields, "change_amt")),
                "change_pct": num(at(fields, "change_pct")),
                "volume": to_int(at(fields, "volume_lots")),
                "amount": num(at(fields, "amount_wan"), float(scale.get("amount_wan", 10000))),
                "turnover_rate": num(at(fields, "turnover_rate")),
                "pe_ttm": num(at(fields, "pe_ttm")),
                "amplitude_pct": num(at(fields, "amplitude_pct")),
                "float_mv": num(at(fields, "float_mv_yi"), 1e8),
                "total_mv": num(at(fields, "total_mv_yi"), 1e8),
                "pb": num(at(fields, "pb")),
                "limit_up_price": num(at(fields, "limit_up_price")),
                "limit_down_price": num(at(fields, "limit_down_price")),
                "vol_ratio": num(at(fields, "vol_ratio")),
                "quote_ts_epoch": None,
                "x_ts_raw": at(fields, "time"),
            }
    return out


def _fetch_ulist_quotes(
    cfg: Config, client: HttpClient, secids: Sequence[str], codes: Sequence[str] | None = None
) -> dict[str, dict]:
    """批量取行情给涨停池补 vol_ratio / turnover_rate。ulist 失败退腾讯。"""
    sid = cfg.kind_cfg("a_share.limit_up_pool").get("quote_join", "eastmoney_push2_ulist")
    if not secids and not codes:
        return {}
    out: dict[str, dict] = {}
    try:
        s = src_cfg(cfg, sid)
    except CollectorError:
        s = None
    if s is not None and secids:
        fmap = s.get("field_map") or {}
        chunk_size = int(s.get("max_secids_per_call") or 60)
        for i in range(0, len(secids), chunk_size):
            res = fetch_json_source(cfg, client, sid, overrides={"secids": ",".join(secids[i:i + chunk_size])})
            if not res.ok or not isinstance(res.json, Mapping):
                continue
            for item in list_of(res.json, ("data", "diff")):
                row = map_fields(item, fmap)
                code = str(row.get("code") or "")
                if code:
                    out[code] = row
    if not out and codes:
        out = _tencent_batch_quotes(cfg, client, list(codes))
    elif codes:
        missing = [c for c in codes if not (out.get(c) or {}).get("vol_ratio")]
        if missing:
            for code, row in _tencent_batch_quotes(cfg, client, missing[:60]).items():
                cur = out.setdefault(code, {})
                for k, v in row.items():
                    if cur.get(k) is None:
                        cur[k] = v
    return out


def _pool_summary(records: Sequence[Mapping[str, Any]], broken_count: int | None, broken_source: str | None) -> dict:
    limit_up_count = sum(1 for r in records if not r.get("is_broken"))
    dist = {"first_board": 0, "second_board": 0, "third_board": 0, "fourth_plus": 0}
    for r in records:
        cd = to_int(r.get("consecutive_days")) or 0
        if cd <= 1:
            dist["first_board"] += 1
        elif cd == 2:
            dist["second_board"] += 1
        elif cd == 3:
            dist["third_board"] += 1
        else:
            dist["fourth_plus"] += 1
    max_cons = max((to_int(r.get("consecutive_days")) or 0) for r in records) if records else 0
    total_seal = sum(num(r.get("seal_amount")) or 0.0 for r in records) or None
    by_ind: dict[str, dict] = {}
    for r in records:
        ind = r.get("industry") or "未分类"
        slot = by_ind.setdefault(ind, {"industry": ind, "count": 0, "max_consecutive": 0})
        slot["count"] += 1
        slot["max_consecutive"] = max(slot["max_consecutive"], to_int(r.get("consecutive_days")) or 0)
    top_ind = sorted(by_ind.values(), key=lambda x: (-x["count"], -x["max_consecutive"]))[:5]
    # 炸板率：炸板池不可得时给 None，禁止用 0 冒充
    if broken_count is None:
        broken_rate = None
    else:
        denom = limit_up_count + broken_count
        broken_rate = round(broken_count / denom * 100, 2) if denom else None
    return {
        "limit_up_count": limit_up_count,
        "broken_count": broken_count,
        "broken_rate": broken_rate,
        "max_consecutive": max_cons,
        "distribution": dist,
        "total_seal_amount": round(total_seal, 2) if total_seal is not None else None,
        "top_industries": top_ind,
        "x_broken_source": broken_source,
    }


def _fetch_broken_pool(cfg: Config, client: HttpClient, td: str) -> tuple[list[dict], str | None]:
    kc = cfg.kind_cfg("a_share.limit_up_pool")
    sid = kc.get("broken_primary") or "eastmoney_zbpool"
    try:
        s = src_cfg(cfg, sid)
    except CollectorError as e:
        return [], str(e)
    res = fetch_json_source(cfg, client, sid, trade_date=td)
    if not res.ok:
        return [], f"{sid}: {res.error}"
    try:
        require_rc(res.json, sid)
    except CollectorError as e:
        return [], str(e)
    return [map_fields(it, s.get("field_map") or {}) for it in list_of(res.json, ("data", "pool"))], None


def fetch_limit_up_pool(
    *,
    trade_date: str | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """涨停池（entity=limit_up_pool）：封单/连板/换手/首封时间/量比 + 炸板家数。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.limit_up_pool")
    sid = kc.get("primary", "eastmoney_ztpool")
    sectors = get_sectors(cfg)

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        fmap = s.get("field_map") or {}
        res = fetch_json_source(cfg, client, sid, trade_date=td)
        if not res.ok:
            raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
        require_rc(res.json, sid)     # 缺 ut/date 时 rc=102，必须显式抛错
        items = list_of(res.json, ("data", "pool"))
        if not items:
            raise CollectorError(f"{sid}: data.pool 为空（rc=0 但无数据，检查 date 是否为交易日）")
        qdate = dg(res.json, "data", "qdate")
        pool_date = td
        if qdate and re.fullmatch(r"\d{8}", str(qdate)):
            qd = str(qdate)
            pool_date = f"{qd[0:4]}-{qd[4:6]}-{qd[6:8]}"

        rows = [map_fields(it, fmap) for it in items]
        secids, codes = [], []
        for r in rows:
            if r.get("code"):
                mk = "1" if str(r.get("market_raw")) == "1" else "0"
                secids.append(f"{mk}.{r.get('code')}")
                codes.append(str(r.get("code")))
        qmap = _fetch_ulist_quotes(cfg, client, secids, codes)

        broken_rows, broken_err = _fetch_broken_pool(cfg, client, pool_date)
        broken_count = len(broken_rows) if broken_rows else (0 if broken_err is None else None)
        broken_source = "eastmoney_zbpool" if broken_rows else (broken_err or "eastmoney_zbpool empty")

        records = []
        for r in rows:
            code = str(r.get("code") or "")
            q = qmap.get(code) or {}
            float_mv, seal = num(r.get("float_mv")), num(r.get("seal_amount"))
            industry = r.get("industry")
            rec = {
                "pool_date": pool_date,
                "code": code or None,
                "market": market_of_code(code, r.get("market_raw")),
                "name": r.get("name"),
                "price": num(r.get("price")),
                "change_pct": pct(r.get("change_pct")),
                "first_seal_time": r.get("first_seal_time"),
                "last_seal_time": r.get("last_seal_time"),
                "seal_amount": seal,
                "seal_ratio": round(seal / float_mv * 100, 2) if seal and float_mv else None,
                "broken_count": to_int(r.get("broken_count")),
                "is_broken": False,      # 池内标的 = 收盘/当前仍封涨停
                "consecutive_days": to_int(r.get("consecutive_days")),
                "stat_days": to_int(r.get("stat_days")),
                "stat_boards": to_int(r.get("stat_boards")),
                "turnover_rate": pct(r.get("turnover_rate")) if r.get("turnover_rate") is not None else pct(q.get("turnover_rate")),
                "vol_ratio": pct(q.get("vol_ratio")),
                "amount": num(r.get("amount")),
                "float_mv": float_mv,
                "industry": industry,
                "reason_tags": [h["name"] for h in sectors.match(str(industry or ""), limit=3)],
            }
            rec = fill_missing_keys(rec, LIMIT_UP_FIELDS)
            rec["summary"] = None
            records.append(rec)

        summary = _pool_summary(records, broken_count, broken_source)
        for rec in records:
            rec["summary"] = summary

        # data_as_of：优先同日的行情时间戳，否则用「池日 15:05」这个语义时间
        data_as_of = None
        stamps = [q.get("quote_ts_epoch") for q in qmap.values() if q.get("quote_ts_epoch")]
        if stamps:
            cand = epoch_to_iso(max(stamps))
            if cand and cand[:10] == pool_date:
                data_as_of = cand
        data_as_of = data_as_of or f"{pool_date}T15:05:00+08:00"
        return SourceRun.of(
            records, {"name": sid, "endpoint": s.get("base")},
            data_as_of=data_as_of, endpoint=str(s.get("base")),
            http_status=res.http_status, latency_ms=res.latency_ms,
            extra={"x_broken_pool": broken_rows[:200], "x_vol_ratio_joined": len(qmap)},
            notes=[f"pool_date={pool_date} tc={len(records)}", f"broken={broken_count} ({broken_source})"],
            trade_date=pool_date,
        )

    return run_chain(
        kind="limit_up_pool", entity="limit_up_pool", zone="a_share",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "name", "price", "first_seal_time", "seal_amount", "consecutive_days", "vol_ratio"),
    )


# --------------------------------------------------------------------------- 资金流


def _fund_flow_record(
    *,
    flow_type: str,
    scope: str,
    scope_id: str | None,
    scope_name: str | None,
    period: str,
    net_amount: float | None,
    rank: int | None = None,
    amount: float | None = None,
    extras: Mapping[str, Any] | None = None,
) -> dict:
    net_ratio = round(net_amount / amount * 100, 2) if net_amount is not None and amount else None
    rec = {
        "flow_type": flow_type, "scope": scope, "scope_id": scope_id, "scope_name": scope_name,
        "period": period, "net_amount": net_amount,
        "buy_amount": None, "sell_amount": None,     # 东财只给主力净额，分项需 fflow 专用接口
        "net_ratio": net_ratio, "cumulative_net_5d": None, "rank": rank,
        "constituent_count": None, "limit_up_count": None, "channel": None,
        "turnover_amount": None, "net_buy_available": None, "data_granularity": "intraday",
        "top_active": None, "margin_balance": None, "margin_buy_amount": None,
        "margin_buy_ratio": None, "short_balance": None, "share_total": None, "share_change": None,
        "note": "net_amount 为东财 f62 主力净流入（大单+超大单），非全部资金净流入",
    }
    if extras:
        # extras 是要真正写进去的字段，允许覆盖基础字典里的同名 None（否则 channel 永远是 null）
        rec.update(extras)
    return fill_missing_keys(rec, FUND_FLOW_FIELDS)


def _sector_flow_from_sina(cfg: Config, client: HttpClient, td: str, top_n: int = 100) -> SourceRun:
    """备源：新浪板块资金流（`MoneyFlow.ssl_bkzj_bk`）。

    比东财 f62 更细：直接给 inamount/outamount（买卖分项）。fenlei=1 概念、2 行业，两个都拉。
    ⚠ ratioamount / avg_changeratio / ts_changeratio 都是**小数**（0.0068=0.68%），必须 x100。
    """
    sid = "sina_sector_flow"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    rows: list[dict] = []
    notes: list[str] = []
    for fenlei in (2, 1):
        res = fetch_json_source(cfg, client, sid, overrides={"fenlei": fenlei, "page": 1, "num": 100})
        if not res.ok:
            notes.append(f"fenlei={fenlei}: {res.error}")
            continue
        chunk = res.json if isinstance(res.json, list) else []
        notes.append(f"fenlei={fenlei}: {len(chunk)} 条")
        for it in chunk:
            row = map_fields(it, fmap)
            raw_net, raw_chg, raw_lead = num(row.get("net_ratio_raw")), num(row.get("change_pct_raw")), num(row.get("leader_change_raw"))
            rows.append(_fund_flow_record(
                flow_type="main", scope="sector",
                scope_id=str(row.get("scope_id") or "") or None, scope_name=row.get("scope_name"),
                period="intraday", net_amount=num(row.get("net_amount")), rank=None, amount=None,
                extras={
                    "buy_amount": num(row.get("buy_amount")),
                    "sell_amount": num(row.get("sell_amount")),
                    "net_ratio": pct(raw_net * 100) if raw_net is not None else None,
                    "x_change_pct": pct(raw_chg * 100) if raw_chg is not None else None,
                    "x_leader_name": row.get("leader_name"),
                    "x_leader_code": str(row.get("leader_symbol") or "")[2:] or None,
                    "x_leader_change_pct": pct(raw_lead * 100) if raw_lead is not None else None,
                    "x_turnover": num(row.get("turnover")),
                    "x_board_kind": "concept" if fenlei == 1 else "industry",
                    "x_backup": "sina_sector_flow",
                    "note": "新浪板块资金流（含买卖分项）；比率字段已从源小数换算为百分数",
                },
            ))
    if not rows:
        raise CollectorError(f"{sid}: 解析 0 条（{' | '.join(notes)}）")
    rows.sort(key=lambda r: -(r.get("net_amount") or 0.0))
    for i, r in enumerate(rows[:top_n]):
        r["rank"] = i + 1
    return SourceRun.of(rows[:top_n], {"name": sid, "endpoint": s.get("base")},
                        data_as_of=iso_now(), endpoint=str(s.get("base")),
                        notes=notes, extra={"x_backup": "sina_sector_flow"}, trade_date=td)


def fetch_sector_flow(
    *,
    trade_date: str | None = None,
    top_n: int | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """板块主力净额 + 板块涨幅（entity=fund_flow, flow_type=main, scope=sector）。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.sector_flow")
    sid = kc.get("primary", "eastmoney_push2_sector")
    n = int(top_n or kc.get("top_n") or 100)

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        fmap = s.get("field_map") or {}
        items, meta = fetch_pages(cfg, client, sid, list_path=("data", "diff"), total_path=("data", "total"),
                                  max_pages=max(1, (n + 99) // 100), trade_date=td)
        records = []
        for i, r in enumerate([map_fields(it, fmap) for it in items][:n]):
            up, down = to_int(r.get("up_count")), to_int(r.get("down_count"))
            records.append(_fund_flow_record(
                flow_type="main", scope="sector",
                scope_id=str(r.get("scope_id") or "") or None, scope_name=r.get("scope_name"),
                period="intraday", net_amount=num(r.get("net_amount")), rank=i + 1,
                amount=num(r.get("amount")),
                extras={
                    "constituent_count": (up + down) if up is not None and down is not None else None,
                    "x_change_pct": pct(r.get("change_pct")),
                    "x_up_count": up, "x_down_count": down,
                    "x_leader_name": r.get("leader_name"), "x_leader_code": r.get("leader_code"),
                    "x_leader_change_pct": pct(r.get("leader_change_pct")),
                    "x_turnover_rate": pct(r.get("turnover_rate")), "x_total_mv": num(r.get("total_mv")),
                },
            ))
        if not records:
            raise CollectorError(f"{sid}: 解析 0 条板块")
        return SourceRun.of(records, {"name": sid, "endpoint": s.get("base")},
                            data_as_of=iso_now(), endpoint=str(s.get("base")),
                            http_status=meta.get("http_status"), latency_ms=meta.get("latency_ms"),
                            extra={"x_total": meta.get("total"), "x_pages": meta.get("pages")},
                            notes=[f"sectors={len(records)}/{meta.get('total')}"], trade_date=td)

    fallbacks = []
    for fid in (kc.get("fallback") or []):
        if fid == "sina_sector_flow":
            fallbacks.append(("sina_sector_flow", lambda: _sector_flow_from_sina(cfg, client, td, n)))

    return run_chain(
        kind="sector_flow", entity="fund_flow", zone="money_flow",
        primary=_primary, fallbacks=fallbacks, cfg=cfg, client=client, trade_date=td,
        required_fields=("flow_type", "scope", "scope_id", "scope_name", "net_amount"),
    )


def _stock_flow_from_sina(cfg: Config, client: HttpClient, td: str, top_n: int = 100) -> SourceRun:
    """备源：新浪个股资金流（`MoneyFlow.ssi_ssfx_flzjtj?daima=sh600036`），**部分覆盖**。

    只能逐只查，所以股票池取「涨停池 + 龙虎榜」里出现过的标的（这两个池子就是主力的战场），
    记录带 `x_backup=sina_money_flow_partial` 与 `x_coverage`，绝不冒充全市场排行。
    主力净额 = (r0_in + r1_in) - (r0_out + r1_out)（超大单 + 大单）。
    """
    from ..cache import get_cache

    sid = "sina_stock_moneyflow"
    s = src_cfg(cfg, sid)
    fmap = s.get("fields_map") or {}
    cache = get_cache(cfg)
    universe: list[str] = []
    for kind in ("limit_up_pool", "lhb"):
        hit = cache.last_good(kind) or cache.load_fixture(kind)
        for rec in (dg(hit.envelope if hit else None, "records", default=[]) or []):
            code = str(rec.get("code") or "")
            if code and code not in universe:
                universe.append(code)
    if not universe:
        raise CollectorError(f"{sid}: 无股票池（涨停池/龙虎榜都没有 last-good），无法做部分覆盖")
    universe = universe[: int(s.get("max_codes") or 120)]

    rows: list[dict] = []
    errors = 0
    for code in universe:
        prefix = "sh" if code.startswith("6") else ("bj" if code.startswith(("4", "8", "92")) else "sz")
        res = client.get(str(s.get("base")), source_id=sid, params={"daima": f"{prefix}{code}"},
                         encoding=s.get("encoding"), expect="json")
        if not res.ok or not isinstance(res.json, Mapping):
            errors += 1
            continue
        row = map_fields(res.json, fmap)
        xl_in, xl_out = num(row.get("xl_in")), num(row.get("xl_out"))
        l_in, l_out = num(row.get("l_in")), num(row.get("l_out"))
        buy = (xl_in or 0.0) + (l_in or 0.0)
        sell = (xl_out or 0.0) + (l_out or 0.0)
        net = round(buy - sell, 2)
        rows.append(_fund_flow_record(
            flow_type="main", scope="stock", scope_id=code, scope_name=row.get("name"),
            period="intraday", net_amount=net, rank=None, amount=None,
            extras={
                "buy_amount": round(buy, 2), "sell_amount": round(sell, 2),
                "x_market": market_of_code(code),
                "x_price": num(row.get("price")),
                "x_change_pct": pct((num(row.get("change_pct_raw")) or 0.0) * 100) if row.get("change_pct_raw") is not None else None,
                "x_float_shares": num(row.get("float_shares")),
                "x_backup": "sina_money_flow_partial",
                "x_coverage": f"universe=涨停池+龙虎榜（{len(universe)} 只，成功 {len(rows)}）",
                "note": "新浪单只资金流（超大单+大单），非全市场排行；仅供部分覆盖与校验",
            },
        ))
    if not rows:
        raise CollectorError(f"{sid}: 逐只查询全部失败（{errors} 只）")
    rows.sort(key=lambda r: -(r.get("net_amount") or 0.0))
    for i, r in enumerate(rows[:top_n]):
        r["rank"] = i + 1
    return SourceRun.of(rows[:top_n], {"name": sid, "endpoint": s.get("base")},
                        data_as_of=iso_now(), endpoint=str(s.get("base")),
                        notes=[f"partial coverage: {len(rows)}/{len(universe)} 只，失败 {errors}"],
                        extra={"x_backup": "sina_money_flow_partial", "x_failed": errors},
                        trade_date=td)


def fetch_stock_flow(
    *,
    trade_date: str | None = None,
    top_n: int | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """个股主力净额排行（entity=fund_flow, flow_type=main, scope=stock）。无同等级备源。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.stock_flow")
    sid = kc.get("primary", "eastmoney_push2_stockflow")
    n = int(top_n or kc.get("top_n") or 100)

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        fmap = s.get("field_map") or {}
        items, meta = fetch_pages(cfg, client, sid, list_path=("data", "diff"), total_path=("data", "total"),
                                  max_pages=max(1, (n + 99) // 100), trade_date=td)
        records = []
        for i, r in enumerate([map_fields(it, fmap) for it in items][:n]):
            code = str(r.get("scope_id") or "")
            records.append(_fund_flow_record(
                flow_type="main", scope="stock", scope_id=code or None, scope_name=r.get("scope_name"),
                period="intraday", net_amount=num(r.get("net_amount")), rank=i + 1, amount=num(r.get("amount")),
                extras={
                    "x_market": market_of_code(code, r.get("f13_raw")),
                    "x_change_pct": pct(r.get("change_pct")), "x_price": num(r.get("price")),
                    "x_turnover_rate": pct(r.get("turnover_rate")), "x_industry": r.get("industry"),
                },
            ))
        if not records:
            raise CollectorError(f"{sid}: 解析 0 条个股资金流")
        return SourceRun.of(records, {"name": sid, "endpoint": s.get("base")},
                            data_as_of=iso_now(), endpoint=str(s.get("base")),
                            http_status=meta.get("http_status"), latency_ms=meta.get("latency_ms"),
                            notes=[f"stocks={len(records)}"], trade_date=td)

    fallbacks = []
    for fid in (kc.get("fallback") or []):
        if fid == "sina_stock_moneyflow":
            fallbacks.append(("sina_stock_moneyflow", lambda: _stock_flow_from_sina(cfg, client, td, n)))

    return run_chain(
        kind="stock_flow", entity="fund_flow", zone="money_flow",
        primary=_primary, fallbacks=fallbacks, cfg=cfg, client=client, trade_date=td,
        required_fields=("flow_type", "scope", "scope_id", "net_amount"),
    )


# --------------------------------------------------------------------------- 龙虎榜


def _build_seats(
    buy_rows: Sequence[Mapping[str, Any]],
    sell_rows: Sequence[Mapping[str, Any]],
    code: str,
    seat_rules,
    top_n: int = 5,
) -> list[dict]:
    """把买/卖明细拼成契约 seats[]（rank/side/seat_name/seat_type/buy/sell/net）。"""
    seats: list[dict] = []
    emitted: set[tuple[str, float]] = set()

    def _key(row: Mapping[str, Any]) -> tuple[str, float]:
        return (str(row.get("seat_name") or ""), round(num(row.get("net")) or 0.0, 2))

    def _mk(row: Mapping[str, Any], rank: int, side: str) -> dict:
        name = row.get("seat_name")
        buy, sell = num(row.get("buy")), num(row.get("sell"))
        net = num(row.get("net"))
        if net is None and buy is not None and sell is not None:
            net = round(buy - sell, 2)
        return {"rank": rank, "side": side, "seat_name": name,
                "seat_type": seat_rules.classify(name), "buy": buy, "sell": sell, "net": net}

    buys = sorted([r for r in buy_rows if str(r.get("code")) == code], key=lambda r: -(num(r.get("buy")) or 0.0))
    sells = sorted([r for r in sell_rows if str(r.get("code")) == code], key=lambda r: -(num(r.get("sell")) or 0.0))
    for i, r in enumerate(buys[:top_n], start=1):
        seats.append(_mk(r, i, "buy"))
        emitted.add(_key(r))
    sell_count = 0
    for r in sells:
        if _key(r) in emitted:
            continue
        sell_count += 1
        seats.append(_mk(r, sell_count, "sell"))
        if sell_count >= top_n:
            break
    return seats


def _seat_aggregates(seats: Sequence[Mapping[str, Any]]) -> dict:
    """按席位类型汇总净额。有席位但该类型缺席 = 确实为 0（不是「不可得」）。"""
    agg = {"institution_net": None, "northbound_net": None, "broker_seat_net": None, "seat_agreement": None}
    if not seats:
        return agg
    sums: dict[str, float] = defaultdict(float)
    for s in seats:
        sums[str(s.get("seat_type") or "broker_seat")] += num(s.get("net")) or 0.0
    agg["institution_net"] = round(sums.get("institution", 0.0), 2)
    agg["northbound_net"] = round(sums.get("northbound", 0.0), 2)
    agg["broker_seat_net"] = round(sums.get("broker_seat", 0.0), 2)
    buy_types = [str(s.get("seat_type")) for s in seats if s.get("side") == "buy"]
    if buy_types:
        agg["seat_agreement"] = max(buy_types.count(t) for t in set(buy_types))
    return agg


def fetch_lhb(
    *,
    trade_date: str | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """龙虎榜（entity=lhb）：当日榜单 + 营业部买卖明细（含净额、席位类型）。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.lhb")
    sid = kc.get("primary", "eastmoney_datacenter_lhb")
    sid_buy = kc.get("seat_buy", "eastmoney_datacenter_lhb_buy")
    sid_sell = kc.get("seat_sell", "eastmoney_datacenter_lhb_sell")
    seat_top = int(kc.get("seat_top_n") or 5)
    seat_rules = get_seat_rules(cfg)

    def _main_rows() -> tuple[list[dict], dict]:
        s = src_cfg(cfg, sid)
        fmap = s.get("field_map") or {}
        max_pages = int(kc.get("max_pages") or 4)
        rows: list[dict] = []
        meta = {"pages": 0, "http_status": None, "latency_ms": 0, "count": None}
        page = 1
        while page <= max_pages:
            res = fetch_json_source(cfg, client, sid, trade_date=td,
                                    overrides={"pageNumber": page}, with_filter=True)
            meta["http_status"] = res.http_status
            meta["latency_ms"] = (meta["latency_ms"] or 0) + (res.latency_ms or 0)
            if not res.ok:
                if page == 1:
                    raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
                break
            require_success(res.json, sid)
            chunk = list_of(res.json, ("result", "data"))
            if meta["count"] is None:
                meta["count"] = dg(res.json, "result", "count")
                meta["pages"] = dg(res.json, "result", "pages") or 1
            if not chunk:
                break
            rows.extend(map_fields(it, fmap) for it in chunk)
            if len(chunk) < int((s.get("params") or {}).get("pageSize", 500)):
                break
            page += 1
        if not rows:
            raise CollectorError(f"{sid}: 当日榜单为空（T+0 数据通常 17:00 后才可用）")
        return rows, meta

    def _seat_rows(source_id: str) -> tuple[list[dict], str | None]:
        try:
            s = src_cfg(cfg, source_id)
        except CollectorError as e:
            return [], str(e)
        fmap = s.get("field_map") or {}
        rows: list[dict] = []
        page = 1
        while page <= 4:
            res = fetch_json_source(cfg, client, source_id, trade_date=td,
                                    overrides={"pageNumber": page}, with_filter=True)
            if not res.ok:
                return rows, f"{source_id}: {res.error}"
            try:
                require_success(res.json, source_id)
            except CollectorError as e:
                return rows, str(e)
            chunk = list_of(res.json, ("result", "data"))
            if not chunk:
                break
            rows.extend(map_fields(it, fmap) for it in chunk)
            if page >= int(dg(res.json, "result", "pages") or 1):
                break
            page += 1
        return rows, None

    def _primary() -> SourceRun:
        rows, meta = _main_rows()
        buy_rows, buy_err = _seat_rows(sid_buy)
        sell_rows, sell_err = _seat_rows(sid_sell)

        grouped: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            code = str(r.get("code") or "")
            if code:
                grouped[code].append(r)

        records = []
        for code, group in grouped.items():
            head = group[0]
            uniq_reasons: list[str] = []
            for g in group:
                x = strip_html(g.get("reason"))
                if x and x not in uniq_reasons:
                    uniq_reasons.append(x)
            seats = _build_seats(buy_rows, sell_rows, code, seat_rules, top_n=seat_top)
            buy_amt, sell_amt = num(head.get("buy_amount")), num(head.get("sell_amount"))
            net = num(head.get("net_buy"))
            if net is None and buy_amt is not None and sell_amt is not None:
                net = round(buy_amt - sell_amt, 2)
            head_td = parse_dt_iso(head.get("trade_date_raw"))
            rec = {
                "trade_date": head_td[:10] if head_td else td,
                "code": code,
                "market": (str(head.get("market_raw") or "").upper() or market_of_code(code)),
                "name": head.get("name"),
                "close_price": num(head.get("close_price")),
                "change_pct": pct(head.get("change_pct")),
                "reason": "；".join(uniq_reasons) if uniq_reasons else None,
                "market_amount": num(head.get("market_amount")),
                "buy_amount": buy_amt, "sell_amount": sell_amt, "net_buy": net,
                "net_ratio": pct(head.get("net_ratio")),
                "turnover_rate": pct(head.get("turnover_rate")),
                "seats": seats,
                **_seat_aggregates(seats),
            }
            rec = fill_missing_keys(rec, LHB_FIELDS)
            rec["x_seat_explain"] = head.get("seat_explain")
            rec["x_free_market_cap"] = num(head.get("free_market_cap"))
            rec["x_next_1d_pct"] = num(head.get("next_1d_pct"))
            rec["x_next_5d_pct"] = num(head.get("next_5d_pct"))
            rec["x_net_buy_check"] = num(head.get("net_buy_check"))
            rec["x_reason_count"] = len(uniq_reasons)
            records.append(rec)
        records.sort(key=lambda r: -(r.get("net_buy") or 0.0))
        notes = [f"stocks={len(records)} list_count={meta.get('count')}"]
        if buy_err:
            notes.append(f"seat_buy_degraded: {buy_err}")
        if sell_err:
            notes.append(f"seat_sell_degraded: {sell_err}")
        # 榜单是 T 日盘后披露的数据，data_as_of 用「交易日 18:00」而非抓取时刻
        return SourceRun.of(
            records, {"name": sid, "endpoint": cfg.source(sid).get("base")},
            data_as_of=f"{td}T18:00:00+08:00", endpoint=str(cfg.source(sid).get("base")),
            http_status=meta.get("http_status"), latency_ms=meta.get("latency_ms"),
            extra={"x_seat_buy_rows": len(buy_rows), "x_seat_sell_rows": len(sell_rows)},
            notes=notes, trade_date=td,
        )

    return run_chain(
        kind="lhb", entity="lhb", zone="a_share",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "name", "net_buy", "seats"),
    )


# --------------------------------------------------------------------------- 两融（人工 CSV）

MARGIN_CSV_FIELDS = ("trade_date", "margin_balance", "margin_buy_amount", "short_balance")


def fetch_margin(
    *,
    trade_date: str | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """两融（entity=fund_flow, flow_type=margin）。

    东财 RPT_MARGIN_* 报表实测不存在（data-sources.md §9），交易所接口需 cookie 且易变，
    故 MVP 走**人工录入 CSV**：data/manual/margin_daily.csv
    列：trade_date,margin_balance,margin_buy_amount,short_balance[,a_share_amount]
    默认 `collectors.a_share.margin.enabled=false`。
    """
    cfg = cfg or get_config()
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("a_share.margin")
    p = Path(kc.get("csv") or "data/manual/margin_daily.csv")
    p = p if p.is_absolute() else (cfg.root / p)

    def _primary() -> SourceRun:
        if not p.is_file():
            raise CollectorError(f"margin CSV 不存在：{p}（人工录入兜底入口）")
        rows: list[dict] = []
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if str(row.get("trade_date") or "").strip()[:10] == td:
                    rows.append(row)
        if not rows:
            raise CollectorError(f"margin CSV 无 {td} 数据：{p}")
        row = rows[-1]
        mb, mba = num(row.get("margin_balance")), num(row.get("margin_buy_amount"))
        a_amt = num(row.get("a_share_amount"))
        rec = _fund_flow_record(
            flow_type="margin", scope="market", scope_id="margin_total",
            scope_name="两市融资融券", period="daily", net_amount=None, rank=None,
            extras={
                "margin_balance": mb, "margin_buy_amount": mba,
                "margin_buy_ratio": round(mba / a_amt * 100, 2) if mba and a_amt else None,
                "short_balance": num(row.get("short_balance")),
                "data_granularity": "daily",
                "note": f"人工录入 CSV（{p.name}），非接口抓取",
            },
        )
        return SourceRun.of([rec], {"name": "margin_csv", "endpoint": str(p)},
                            data_as_of=iso_now(), endpoint=str(p),
                            notes=[f"source_file={p}"], trade_date=td)

    return run_chain(
        kind="margin", entity="fund_flow", zone="money_flow",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("flow_type", "margin_balance"),
    )
