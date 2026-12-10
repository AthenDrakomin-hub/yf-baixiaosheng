"""港股 / 全球指数 / 南向资金适配器。

实测口径（data-sources.md §6 + t3 probe + ops t10 复核）：
  * `stock/get` 的价格是放大整数，还原倍率由 `f59`（小数位数）决定，**不能写死**：
        港股 00700   f59=3 -> 347600/10^3 = 347.600
        恒指 100.HSI  f59=2 -> 2244329/10^2 = 22443.29
        SOXX 105.SOXX f59=3 -> 133100/10^3 = 133.100
    固定除 100 或除 1000 都会让某一类标的差 10 倍（ops 实测踩过）。
  * 恒生科技 secid 是 `124.HSTECH`（`100.HSTECH` / `124.HSI` 均 rc=100）；拿不到就记 data_gap，
    **禁止用恒指冒充恒科**。
  * 费半 `100.SOX` 不存在 -> 用 `105.SOXX`（半导体 ETF）代理，记录带 `is_proxy/proxy_of`。
  * 南向 `kamt` 的 `dayNetAmtIn` 单位万元，与 `dayAmtThreshold` 同单位（沪股通 5,200,000 万 = 520 亿）。
    但收盘后该值恰等于额度阈值，语义疑为「额度使用量」而非净买入 -> 同时存 quota 字段并打 x_semantics。
  * 北向 `hk2sh/hk2sz.dayNetAmtIn` 恒为 0（2024-08-19 起停止披露）-> 按契约 §4.2 恒 null。
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..http import HttpClient, get_client
from ..mapping import map_fields
from ..util import (
    apply_instrument_type,
    current_trade_date,
    dg,
    epoch_to_iso,
    fill_missing_keys,
    first_num,
    iso_now,
    market_of_code,
    midnight_epoch_diff_sec,
    now,
    num,
    parse_dt,
    pct,
    secid_of,
    to_int,
)
from .a_share import _fund_flow_record
from .base import (
    CollectorError,
    SourceRun,
    fetch_json_source,
    list_of,
    require_rc,
    run_chain,
    src_cfg,
)

__all__ = [
    "fetch_hk_quotes",
    "fetch_southbound",
    "fetch_index_global",
    "fetch_index_cn",
    "fetch_hk_fx",
    "HK_QUOTE_FIELDS",
]

HK_QUOTE_FIELDS = (
    "ts", "code", "market", "secid", "name", "price_hkd", "prev_close_hkd", "open_hkd",
    "high_hkd", "low_hkd", "change_pct", "volume", "amount_hkd", "turnover_rate",
    "pe_ttm", "pb", "total_mv_hkd", "hk_board", "is_hk_connect", "a_share_code",
    "a_share_price", "fx_hkd_cny", "ah_premium_pct", "adr_symbol", "adr_implied_open_hkd",
    "suspended",
)

_HK_CONNECT_CODES = {
    "00700", "09988", "03690", "01810", "02318", "00941", "00005", "00388",
    "01024", "06618", "00939", "03968", "01398", "00883", "02628", "01288",
    "00902", "01088", "09618", "09888", "09999", "02020", "02331", "01177",
}


def _td(cfg: Config, trade_date: str | None) -> str:
    return trade_date or current_trade_date(holidays=cfg.holidays)


def _us_session_anchor(iso_ts: str | None) -> tuple[str, str]:
    """北京时间行情戳 -> (所属美股交易日, 该日 16:00 ET 收盘时刻)。

    美股 16:00 ET 收盘 = 北京时间次日 04:00-05:00，故北京 hour < 8 要归到前一自然日。
    不这么做的话，每天凌晨 index_global 都会因「日期不匹配」被判 stale。
    """
    dt = parse_dt(iso_ts) or now()
    d = dt.date()
    if dt.hour < 8:
        d = d - timedelta(days=1)
    us_td = d.strftime("%Y-%m-%d")
    return us_td, f"{us_td}T16:00:00-05:00"


# --------------------------------------------------------------------------- 汇率


def fetch_hk_fx(*, cfg: Config | None = None, client: HttpClient | None = None) -> dict | None:
    """港元兑人民币（1 HKD = ? CNY）。源失败返回 None，调用方把 ah_premium_pct 置 null。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    kc = cfg.kind_cfg("hk.hk_quote")
    sid = kc.get("fx_source", "sina_fx_hkdcny")
    try:
        s = src_cfg(cfg, sid)
    except CollectorError:
        return None
    res = client.get(str(s.get("base")), source_id=sid, encoding=s.get("encoding"), expect="text")
    if not res.ok or not res.text:
        return None
    body = res.text.split("=", 1)[-1].strip().strip('";')
    fields = body.split(",")
    pos = s.get("positions") or {}

    def at(k: str):
        i = pos.get(k)
        return fields[int(i)] if isinstance(i, int) and int(i) < len(fields) else None

    price = first_num(at("price"), num(fields[1]) if len(fields) > 1 else None)
    if price is None or not (0.5 < price < 2.0):
        return None
    return {"fx_hkd_cny": round(price, 6), "prev_close": num(at("prev_close")),
            "time": at("time"), "source": sid}


# --------------------------------------------------------------------------- 价格还原


def _decimals(raw: Mapping[str, Any], default: int = 3) -> int:
    d = to_int(raw.get("decimals"))
    if d is None or d < 0 or d > 6:
        return default
    return d


def _restore(raw: Mapping[str, Any], key: str, dec: int) -> float | None:
    """按 10^dec 还原放大整数（f59 驱动）。"""
    v = num(raw.get(key))
    if v is None:
        return None
    return round(v / (10.0 ** dec), dec)


def _hk_record(
    raw: Mapping[str, Any],
    *,
    ts_fallback: str | None,
    is_index: bool = False,
    already_decimal: bool = False,
    market_hint: str = "HK",
    instrument_type: str | None = None,
    is_proxy: bool = False,
    proxy_of: str | None = None,
) -> dict:
    code = str(raw.get("code") or "").strip()
    dec = _decimals(raw, default=2 if market_hint in ("US", "INDEX_CN") else 3)
    if already_decimal:
        price, prev_close = num(raw.get("price")), num(raw.get("prev_close"))
        high, low, open_ = num(raw.get("high")), num(raw.get("low")), num(raw.get("open"))
        change_amt = num(raw.get("change_amt"))
    else:
        price, prev_close = _restore(raw, "price", dec), _restore(raw, "prev_close", dec)
        high, low = _restore(raw, "high", dec), _restore(raw, "low", dec)
        open_, change_amt = _restore(raw, "open", dec), _restore(raw, "change_amt", dec)
    change_pct = pct(raw.get("change_pct"))
    if change_pct is None and price and prev_close:
        change_pct = round((price / prev_close - 1) * 100, 2)
    pe_raw = num(raw.get("pe_ttm_raw"))
    it = instrument_type or ("index" if is_index else "equity")
    rec = {
        "ts": epoch_to_iso(first_num(raw.get("quote_ts_epoch"), raw.get("quote_ts_epoch_fallback"))) or ts_fallback,
        "code": code or None,
        "market": market_hint,
        "secid": secid_of(code, "HK") if (code.isdigit() and len(code) == 5) else None,
        "name": raw.get("name") or code,
        "price_hkd": price,
        "prev_close_hkd": prev_close,
        "open_hkd": open_,
        "high_hkd": high,
        "low_hkd": low,
        "change_pct": change_pct,
        "volume": to_int(raw.get("volume")),
        "amount_hkd": num(raw.get("amount")),
        "turnover_rate": pct(raw.get("turnover_rate")),
        "pe_ttm": pe_raw if pe_raw not in (None, 0) else None,
        "pb": num(raw.get("pb")),
        "total_mv_hkd": num(raw.get("total_mv")),
        "hk_board": "main" if market_hint == "HK" else None,
        "is_hk_connect": bool(code in _HK_CONNECT_CODES) if market_hint == "HK" else False,
        "a_share_code": None,
        "a_share_price": None,
        "fx_hkd_cny": None,
        "ah_premium_pct": None,
        "adr_symbol": None,
        "adr_implied_open_hkd": None,
        "suspended": bool(price is None or price == 0),
    }
    rec = fill_missing_keys(rec, HK_QUOTE_FIELDS)
    rec["x_is_index"] = bool(is_index)
    rec["x_decimals"] = dec
    rec["is_proxy"] = bool(is_proxy)
    rec["proxy_of"] = proxy_of
    unit = {"equity": "hkd_share" if market_hint == "HK" else "usd_share",
            "index": "index_pt", "fx": "index_pt", "rate": "pct"}.get(it)
    rec = apply_instrument_type(rec, it, value_unit=unit)
    if it != "equity":
        rec["is_hk_connect"] = False
    return rec


# --------------------------------------------------------------------------- 单只 / 批量


def _hk_single(cfg: Config, client: HttpClient, sid: str, secid: str) -> tuple[dict | None, Mapping[str, Any]]:
    s = src_cfg(cfg, sid)
    res = fetch_json_source(cfg, client, sid, overrides={"secid": secid})
    if not res.ok:
        return None, {"error": res.error, "http": res.http_status}
    try:
        require_rc(res.json, sid)
    except CollectorError as e:
        return None, {"error": str(e)}
    data = dg(res.json, "data")
    if not isinstance(data, Mapping):
        return None, {"error": "data is null"}
    return map_fields(data, s.get("field_map") or {}), {"http": res.http_status, "latency_ms": res.latency_ms}


def _hk_ulist(cfg: Config, client: HttpClient, codes: Sequence[str]) -> dict[str, dict]:
    """港股批量（ulist.np）：一次拿多只，失败返回 {}，调用方退回单只/腾讯。"""
    if not codes:
        return {}
    sid = "eastmoney_push2_ulist"
    try:
        s = src_cfg(cfg, sid)
    except CollectorError:
        return {}
    secids = ",".join(secid_of(c, "HK") for c in codes)
    res = fetch_json_source(cfg, client, sid, overrides={"secids": secids})
    if not res.ok:
        return {}
    fmap = s.get("field_map") or {}
    out: dict[str, dict] = {}
    for item in list_of(res.json, ("data", "diff")):
        row = map_fields(item, fmap)
        code = str(row.get("code") or "")
        if code:
            row["_already_decimal"] = True
            out[code] = row
    return out


def _hk_from_tencent(cfg: Config, client: HttpClient, code: str) -> dict | None:
    """备源：腾讯港股行情。用时间串做锚点定位，不硬编码下标（位序会漂）。"""
    sid = "tencent_hk"
    try:
        s = src_cfg(cfg, sid)
    except CollectorError:
        return None
    url = f"{s.get('base')}hk{code}"
    res = client.get(url, source_id=sid, encoding=s.get("encoding"), expect="text")
    if not res.ok or not res.text:
        return None
    body = res.text.split("=", 1)[-1].strip().strip('";')
    parts = body.split("~")
    if len(parts) < 40:
        return None
    anchor = None
    pat = re.compile(str(s.get("time_pattern") or r"^\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}$"))
    for i, p in enumerate(parts):
        if pat.match(p.strip()):
            anchor = i
            break
    if anchor is None:
        return None
    off = s.get("offsets_from_time") or {}

    def at(k: str, default=None):
        if k in ("price", "prev_close", "open", "name", "code"):
            i = (s.get("anchors") or {}).get(k)
        else:
            o = off.get(k)
            i = anchor + int(o) if o is not None else None
        return parts[int(i)] if isinstance(i, int) and 0 <= int(i) < len(parts) else default

    return {
        "code": str(at("code") or code).zfill(5),
        "name": at("name"),
        "price": num(at("price")),
        "prev_close": num(at("prev_close")),
        "open": num(at("open")),
        "high": num(at("high")),
        "low": num(at("low")),
        "change_amt": num(at("change_amt")),
        "change_pct": num(at("change_pct")),
        "amount": num(at("amount")),
        "volume": None,
        "quote_ts_epoch": None,
        "x_ts_raw": at("time"),
        "_already_decimal": True,
    }


# --------------------------------------------------------------------------- 港股行情


def fetch_hk_quotes(
    *,
    trade_date: str | None = None,
    codes: Sequence[str] | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """港股行情（entity=hk_quote）：主要指数 + 热门标的 + A-H 溢价。

    指数取不到时写 `x_data_gaps`，报告层显示「数据缺失」，绝不拿别的指数冒充。
    """
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("hk.hk_quote")
    sid = kc.get("primary", "eastmoney_push2_hk")
    hot_codes = [str(c) for c in (codes or kc.get("hot_codes") or [])]
    ah_map = {str(k): v for k, v in (kc.get("ah_map") or {}).items() if v}

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        records: list[dict] = []
        diag: list[dict] = []
        data_gaps: list[dict] = []
        ts_fallback = iso_now()

        # 1) 港股指数
        for idx in (s.get("indexes") or []):
            secid = str(idx.get("secid"))
            raw, meta = _hk_single(cfg, client, sid, secid)
            if raw is None:
                diag.append({"secid": secid, **{k: v for k, v in meta.items() if k != "latency_ms"}})
                data_gaps.append({"field": f"hk_quote.index.{idx.get('code')}",
                                  "reason": f"{idx.get('name')} 取不到（{meta.get('error') or meta.get('http')}）",
                                  "since": td})
                continue
            if not raw.get("code"):
                raw["code"] = idx.get("code") or secid.split(".")[-1]
            if not raw.get("name"):
                raw["name"] = idx.get("name")
            rec = _hk_record(raw, ts_fallback=ts_fallback, is_index=True,
                             market_hint=str(idx.get("market") or "HK"))
            rec["x_index_name"] = idx.get("name")
            records.append(rec)

        # 2) 热门标的：ulist 一次拿完 -> 逐只 -> 腾讯
        batch = _hk_ulist(cfg, client, hot_codes)
        for code in hot_codes:
            raw = batch.get(code)
            already = bool((raw or {}).get("_already_decimal"))
            if raw is None:
                raw, meta = _hk_single(cfg, client, sid, secid_of(code, "HK") or code)
                already = False
                if raw is None:
                    alt = _hk_from_tencent(cfg, client, code)
                    if alt is None:
                        diag.append({"code": code, **{k: v for k, v in meta.items() if k != "latency_ms"}})
                        continue
                    raw, already = alt, True
            records.append(_hk_record(raw, ts_fallback=ts_fallback, already_decimal=already))

        if not records:
            raise CollectorError(f"{sid}: 港股行情 0 条（指数与热股全失败）")

        # 3) A-H 溢价：A 股价 + 汇率，三者同时点（<=300s）才计算
        fx = fetch_hk_fx(cfg=cfg, client=client)
        a_codes = sorted({ah_map[r["code"]] for r in records if r.get("code") in ah_map})
        a_prices: dict[str, dict] = {}
        if a_codes:
            secids = ",".join(secid_of(c, market_of_code(c)) for c in a_codes)
            res = fetch_json_source(cfg, client, "eastmoney_push2_ulist", overrides={"secids": secids})
            if res.ok:
                for item in list_of(res.json, ("data", "diff")):
                    row = map_fields(item, cfg.source("eastmoney_push2_ulist").get("field_map") or {})
                    if row.get("code"):
                        a_prices[str(row["code"])] = row
        for rec in records:
            a_code = ah_map.get(rec.get("code"))
            if not a_code:
                continue
            rec["a_share_code"] = a_code
            arow = a_prices.get(a_code) or {}
            a_price = num(arow.get("price"))
            rec["a_share_price"] = a_price
            if fx:
                rec["fx_hkd_cny"] = fx["fx_hkd_cny"]
            h_price, fx_rate = rec.get("price_hkd"), rec.get("fx_hkd_cny")
            if a_price and h_price and fx_rate:
                a_ts = epoch_to_iso(arow.get("quote_ts_epoch"))
                gap = abs(midnight_epoch_diff_sec(a_ts, rec.get("ts")) or 0.0) if a_ts else 0.0
                if gap <= 300:
                    rec["ah_premium_pct"] = round((a_price / (h_price * fx_rate) - 1) * 100, 2)
                else:
                    rec["x_ah_skipped"] = f"时间差 {int(gap)}s > 300s"

        data_as_of = max((r["ts"] for r in records if r.get("ts")), default=ts_fallback)
        return SourceRun.of(
            records, {"name": sid, "endpoint": s.get("base")},
            data_as_of=data_as_of, endpoint=str(s.get("base")),
            extra={"x_index_diag": diag, "x_fx": fx, "x_hot_batch": len(batch),
                   "x_data_gaps": data_gaps,
                   "x_ah_note": "A-H 历史分位需日 K：push2his 本轮不可达，只能当日积累（见 probe-results）"},
            notes=[f"indexes+hot={len(records)}",
                   f"ah={sum(1 for r in records if r.get('ah_premium_pct') is not None)}",
                   f"gaps={len(data_gaps)}"],
            trade_date=td,
        )

    def _fallback_tencent() -> SourceRun:
        recs = []
        for code in hot_codes:
            raw = _hk_from_tencent(cfg, client, code)
            if raw:
                recs.append(_hk_record(raw, ts_fallback=iso_now(), already_decimal=True))
        if not recs:
            raise CollectorError("tencent_hk: 全部失败")
        return SourceRun.of(recs, {"name": "tencent_hk", "endpoint": "https://qt.gtimg.cn/q="},
                            data_as_of=iso_now(), notes=["备源腾讯：不含指数与 A-H 溢价"], trade_date=td)

    fallbacks = []
    for fid in (kc.get("fallback") or []):
        if fid == "tencent_hk":
            fallbacks.append(("tencent_hk", _fallback_tencent))

    return run_chain(
        kind="hk_quote", entity="hk_quote", zone="hk_stock",
        primary=_primary, fallbacks=fallbacks, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "name", "price_hkd", "prev_close_hkd", "change_pct"),
    )


# --------------------------------------------------------------------------- 指数


def _index_records(
    cfg: Config, client: HttpClient, source_id: str, entries: Sequence[Mapping[str, Any]]
) -> tuple[list[dict], list[dict]]:
    """按 secid 列表逐个取指数/汇率行情。返回 (records, diag)。"""
    recs: list[dict] = []
    diag: list[dict] = []
    for e in entries:
        secid = str(e.get("secid"))
        raw, meta = _hk_single(cfg, client, source_id, secid)
        if raw is None:
            diag.append({"secid": secid, **{k: v for k, v in meta.items() if k != "latency_ms"}})
            continue
        if not raw.get("code"):
            raw["code"] = e.get("code") or secid.split(".")[-1]
        if not raw.get("name"):
            raw["name"] = e.get("name")
        it = str(e.get("instrument_type") or "index")
        market = str(e.get("market") or "US")
        rec = _hk_record(raw, ts_fallback=iso_now(), is_index=(it == "index"), market_hint=market,
                         instrument_type=it, is_proxy=bool(e.get("is_proxy")), proxy_of=e.get("proxy_of"))
        rec["x_display_name"] = e.get("name")
        rec["secid"] = secid
        if it != "equity":
            # 指数/汇率没有「港元价格」语义，改由 price_index 承载点位
            dec = _decimals(raw, 2 if market in ("US", "INDEX_CN") else 3)
            rec["price_hkd"] = None
            rec["price_index"] = _restore(raw, "price", dec)
            rec["prev_close_index"] = _restore(raw, "prev_close", dec)
        recs.append(rec)
    return recs, diag


def _us10y_record(cfg: Config, client: HttpClient) -> tuple[dict, list[str]]:
    """美债 10Y：ops 裁决最多试 2 个候选；都失败就 null + data_gap，禁止近似值/代理填充。"""
    tried: list[str] = []
    cands = [
        ("sina_globalbd_us10y", "https://hq.sinajs.cn/list=globalbd_us10y", "gb18030",
         "https://finance.sina.com.cn/"),
        ("em_datacenter_bond_yield", "RPT_BOND_YIELD(报表名未公开，按 ops 裁决跳过)", "utf-8",
         "https://data.eastmoney.com/"),
    ]
    value = None
    for tag, url, enc, ref in cands:
        if not url.startswith("http"):
            tried.append(f"{tag}: 跳过（{url}）")
            continue
        res = client.get(url, source_id=f"probe_{tag}", refer=ref, encoding=enc, expect="text")
        body = (res.text or "").split("=", 1)[-1].strip().strip('";')
        val = None
        if body:
            try:
                val = float(body.split(",")[0])
            except ValueError:
                val = None
        if val and 0.2 < val < 15:
            value = val
        tried.append(f"{tag}: http={res.http_status} body={(res.text or '')[:60]!r}")
    rec = {
        "ts": iso_now(),
        "code": "US10Y",
        "market": "US",
        "secid": None,
        "name": "美债10年期收益率",
        "price_hkd": None,
        "price_index": value,
        "prev_close_hkd": None,
        "change_pct": None,
        "suspended": False,
        "x_unavailable": value is None,
        "x_data_gap": None if value is not None else {
            "field": "quote.US10Y.yield_pct",
            "reason": "10Y 收益率无可用免费源（sina globalbd 返回空串；东财 datacenter 报表名不可用；"
                      "东财 secid 100.US10Y/US10Y/UST10Y/TNX 均 rc=100）",
            "since": current_trade_date(holidays=cfg.holidays),
            "impact": "TRUMP-FED-01/02 规则缺该输入，应降级为「利率方向不明」，禁止用近似值替代",
        },
    }
    rec = fill_missing_keys(rec, HK_QUOTE_FIELDS)
    rec = apply_instrument_type(rec, "rate", value_unit="pct")
    rec["price_hkd"] = None
    rec["x_tried"] = tried
    return rec, tried


def fetch_index_global(
    *, trade_date: str | None = None, cfg: Config | None = None, client: HttpClient | None = None
) -> dict:
    """全球指数 + 美元指数 + 半导体 ETF 代理 + 美债 10Y（entity=quote, zone=trump）。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("cross.index_global")
    sid = kc.get("primary", "eastmoney_push2_hk")

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        recs, diag = _index_records(cfg, client, sid, list(s.get("global_indexes") or []))
        us10y, tried = _us10y_record(cfg, client)
        recs.append(us10y)
        if len(recs) <= 1:
            raise CollectorError(f"index_global: 指数全失败 {diag}")
        gaps = [r["x_data_gap"] for r in recs if r.get("x_data_gap")]
        max_ts = max((r["ts"] for r in recs if r.get("ts")), default=iso_now())
        us_td, us_as_of = _us_session_anchor(max_ts)
        return SourceRun.of(
            recs, {"name": sid, "endpoint": s.get("base")},
            data_as_of=us_as_of, endpoint=str(s.get("base")),
            extra={"x_diag": diag, "x_data_gaps": gaps, "x_us10y_tried": tried,
                   "x_us_session_date": us_td,
                   "x_proxy_note": "费半 100.SOX 不存在 -> 105.SOXX 代理，记录带 is_proxy/proxy_of"},
            notes=[f"indexes={len(recs)}", f"gaps={len(gaps)}"], trade_date=us_td,
        )

    return run_chain(
        kind="index_global", entity="quote", zone="trump",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "market", "name"),
    )


def fetch_index_cn(
    *, trade_date: str | None = None, cfg: Config | None = None, client: HttpClient | None = None
) -> dict:
    """国内指数（上证/深成/创业板，entity=quote, market=INDEX_CN, zone=a_share）。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("cross.index_cn")
    sid = kc.get("primary", "eastmoney_push2_quote_index")

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        recs, diag = _index_records(cfg, client, sid, list(s.get("indexes") or []))
        if not recs:
            raise CollectorError(f"index_cn: 全部失败 {diag}")
        return SourceRun.of(
            recs, {"name": sid, "endpoint": s.get("base")},
            data_as_of=max((r["ts"] for r in recs if r["ts"]), default=iso_now()),
            endpoint=str(s.get("base")), extra={"x_diag": diag},
            notes=[f"indexes={len(recs)}"], trade_date=td,
        )

    return run_chain(
        kind="index_cn", entity="quote", zone="a_share",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("code", "market", "name"),
    )


# --------------------------------------------------------------------------- 南向 / 北向


def fetch_southbound(
    *,
    trade_date: str | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """沪深港通资金（entity=fund_flow）。

    * 南向：`sh2hk`/`sz2hk` 的 `dayNetAmtIn`（万元 -> 元，x10000）；
      语义待定（收盘后恰等于额度阈值，疑为额度使用量），故同时存 quota 字段并打 x_semantics。
    * 北向：`hk2sh`/`hk2sz` 恒为 0，按契约 §4.2 输出 net_amount=null + net_buy_available=false。
    """
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = _td(cfg, trade_date)
    kc = cfg.kind_cfg("hk.southbound")
    sid = kc.get("primary", "eastmoney_push2_kamt")
    unit = float(kc.get("unit_scale") or 10000)

    def _primary() -> SourceRun:
        s = src_cfg(cfg, sid)
        res = fetch_json_source(cfg, client, sid, trade_date=td)
        if not res.ok:
            raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
        require_rc(res.json, sid)
        data = dg(res.json, "data")
        if not isinstance(data, Mapping):
            raise CollectorError(f"{sid}: data 为空")

        channels = s.get("channels") or {}
        records: list[dict] = []
        south_total = 0.0
        south_seen = False
        for key, conf in channels.items():
            block = data.get(key)
            if not isinstance(block, Mapping):
                continue
            flow_type = str(conf.get("flow_type") or "southbound")
            channel = str(conf.get("channel") or key)
            net_raw = num(block.get("dayNetAmtIn"))
            amount = round(net_raw * unit, 2) if net_raw is not None else None
            quota = num(block.get("dayAmtThreshold"))
            remain = num(block.get("dayAmtRemain"))
            quota_yuan = round(quota * unit, 2) if quota is not None else None
            if flow_type == "northbound":
                rec = _fund_flow_record(
                    flow_type="northbound", scope="market",
                    scope_id=f"northbound_{channel}", scope_name=str(conf.get("name") or channel),
                    period="daily", net_amount=None, rank=None,
                    extras={
                        "channel": channel, "turnover_amount": None,
                        "net_buy_available": False, "data_granularity": "daily", "top_active": None,
                        "note": "北向实时净买入自 2024-08-19 起停止披露，源 dayNetAmtIn 恒为 0，本字段按契约恒 null",
                        "x_status": num(block.get("status")),
                        "x_quota_threshold": quota_yuan,
                        "x_quota_remain": round(remain * unit, 2) if remain is not None else None,
                        "x_date": block.get("date2") or block.get("date"),
                    },
                )
            else:
                south_seen = True
                if amount is not None:
                    south_total += amount
                rec = _fund_flow_record(
                    flow_type="southbound", scope="market",
                    scope_id=f"southbound_{channel}", scope_name=str(conf.get("name") or channel),
                    period="daily", net_amount=amount, rank=None,
                    extras={
                        "channel": channel, "turnover_amount": None,
                        "net_buy_available": True, "data_granularity": "daily", "top_active": None,
                        "note": ("源字段 dayNetAmtIn（万元 x10000 -> 元，港元）。收盘后该值恰等于额度阈值，"
                                 "语义疑为「额度使用量」而非净买入，待盘中复测；x_semantics=quota_usage_suspected"),
                        "x_semantics": "quota_usage_suspected",
                        "x_review_required": True,
                        "x_quota_threshold": quota_yuan,
                        "x_quota_remain": round(remain * unit, 2) if remain is not None else None,
                        "x_status": num(block.get("status")),
                        "x_date": block.get("date2") or block.get("date"),
                    },
                )
            records.append(rec)

        if south_seen:
            records.insert(
                0,
                _fund_flow_record(
                    flow_type="southbound", scope="market", scope_id="southbound_total",
                    scope_name="南向合计", period="daily",
                    net_amount=round(south_total, 2) if south_total else None, rank=1,
                    extras={
                        "channel": "total", "turnover_amount": None, "net_buy_available": True,
                        "data_granularity": "daily", "top_active": None,
                        "note": "港股通(沪)+港股通(深) 合计（港元，万元 x10000）；语义同上，疑为额度使用量",
                        "x_semantics": "quota_usage_suspected",
                    },
                ),
            )
        if not records:
            raise CollectorError(f"{sid}: 未解析到任何通道数据")
        src_date = dg(res.json, "data", "sh2hk", "date2") or dg(res.json, "data", "date2")
        data_as_of = f"{src_date}T16:00:00+08:00" if src_date and len(str(src_date)) == 10 else iso_now()
        return SourceRun.of(
            records, {"name": sid, "endpoint": s.get("base")},
            data_as_of=data_as_of, endpoint=str(s.get("base")),
            http_status=res.http_status, latency_ms=res.latency_ms,
            extra={"x_channels": list(channels.keys()), "x_raw": {k: data.get(k) for k in channels},
                   "x_unit": "万元 x10000 -> 元（与 dayAmtThreshold 同单位，ops t10 复核）"},
            notes=["南向可用（语义待复测）；北向按契约输出 null"], trade_date=td,
        )

    return run_chain(
        kind="southbound", entity="fund_flow", zone="money_flow",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("flow_type", "scope", "scope_id"),
    )
