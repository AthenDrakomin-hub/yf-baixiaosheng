"""引擎上下文：一次装载 13 类采集信封，合成派生指标，登记数据缺口。

原则：
  * **不直连网络**——所有数据来自 yf.collect（它自己处理 offline/fixture/降级）；
  * **指标只算一次**，各 stage 共享（premarket/midday/evening/scanner/linkage 读同一份 ctx）；
  * **缺失一律 null + gap**，绝不填 0（契约与 t14 裁决同一个理）。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..cache import get_cache
from ..collectors import collect
from ..config import Config, get_config
from ..util import current_trade_date, dg, num, to_int

__all__ = ["EngineContext", "build_context"]

# 引擎默认装载的数据种类（顺序即缺口检查顺序）
DEFAULT_KINDS = (
    "quote", "limit_up_pool", "sector_flow", "stock_flow", "lhb",
    "hk_quote", "southbound", "index_global", "index_cn", "news",
    "event_trump", "event_ai",
)

# 种类 -> 契约 entity（用于 report.source_refs）
ENTITY_OF = {
    "quote": "quote", "limit_up_pool": "limit_up_pool", "sector_flow": "fund_flow",
    "stock_flow": "fund_flow", "lhb": "lhb", "hk_quote": "hk_quote",
    "southbound": "fund_flow", "index_global": "quote", "index_cn": "quote",
    "news": "news_stream", "event_trump": "event", "event_ai": "event",
}


@dataclass
class EngineContext:
    trade_date: str
    cfg: Config
    envelopes: dict[str, dict] = field(default_factory=dict)
    gaps: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    offline: bool = False
    # 派生指标
    m: dict[str, Any] = field(default_factory=dict)
    # 索引
    quote_by_code: dict[str, dict] = field(default_factory=dict)
    lhb_by_code: dict[str, dict] = field(default_factory=dict)
    pool_by_code: dict[str, dict] = field(default_factory=dict)
    sector_by_name: dict[str, dict] = field(default_factory=dict)
    sector_by_code: dict[str, dict] = field(default_factory=dict)
    pool_by_industry: dict[str, dict] = field(default_factory=dict)
    hk_by_code: dict[str, dict] = field(default_factory=dict)
    idx_by_code: dict[str, dict] = field(default_factory=dict)

    # -- 便捷访问 -----------------------------------------------------------
    def env(self, kind: str) -> dict:
        return self.envelopes.get(kind) or {}

    def records(self, kind: str) -> list[dict]:
        return list(dg(self.env(kind), "records", default=[]) or [])

    def events(self, zone: str = "trump") -> list[dict]:
        return self.records(f"event_{zone}")

    def stale_kinds(self) -> list[str]:
        return [k for k, e in self.envelopes.items() if dg(e, "stale", default=False)]

    def kinds_from_fixture(self) -> list[str]:
        return [k for k, e in self.envelopes.items()
                if str(dg(e, "x_trace", "origin", default="")) in ("fixture", "last_good", "cache")]

    def add_gap(self, field: str, reason: str, impact: str = "", since: str | None = None) -> None:
        if any(g.get("field") == field for g in self.gaps):
            return
        self.gaps.append({"field": field, "reason": reason, "impact": impact,
                          "since": since or self.trade_date})

    def source_refs(self) -> list[dict]:
        refs = []
        for kind, env in self.envelopes.items():
            if not env or not env.get("batch_id"):
                continue
            refs.append({"entity": ENTITY_OF.get(kind, kind),
                         "batch_id": env.get("batch_id"),
                         "data_as_of": env.get("data_as_of"),
                         "x_kind": kind,
                         "x_origin": dg(env, "x_trace", "origin", default=None)})
        return refs

    # -- 指标 ---------------------------------------------------------------
    def metric(self, name: str, default: Any = None) -> Any:
        return self.m.get(name, default)

    def breadth(self) -> dict:
        """涨跌家数 / 赚钱效应（t4 的 x_breadth 用同一套数）。"""
        return {
            "trade_date": self.trade_date,
            "up_count": self.m.get("up_count"),
            "down_count": self.m.get("down_count"),
            "flat_count": self.m.get("flat_count"),
            "limit_down_count": self.m.get("limit_down_count"),
            "adv_decl_ratio": self.m.get("adv_decl_ratio"),
            "breadth_score": self.m.get("breadth_score"),
            "source": "quote",
        }

    def as_dict(self) -> dict:
        return {"trade_date": self.trade_date, "offline": self.offline,
                "metrics": self.m, "gaps": self.gaps, "notes": self.notes,
                "stale_kinds": self.stale_kinds(), "fixture_kinds": self.kinds_from_fixture()}


# --------------------------------------------------------------------------- 派生指标


def _safe_div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or float(b) == 0:
        return None
    return float(a) / float(b)


def _derive(ctx: EngineContext, playbook) -> None:
    quotes = ctx.records("quote")
    pool = ctx.records("limit_up_pool")
    summary = (pool[0].get("summary") if pool else None) or {}
    sectors = ctx.records("sector_flow")
    south = ctx.records("southbound")
    hk = ctx.records("hk_quote")
    idx_global = ctx.records("index_global")
    idx_cn = ctx.records("index_cn")
    lhb = ctx.records("lhb")
    stock_flow = ctx.records("stock_flow")

    # --- 行情横截面
    up = down = flat = limit_down = 0
    amounts = 0.0
    amount_known = False
    vr_vals: list[float] = []
    tr_vals: list[float] = []
    for q in quotes:
        chg = num(q.get("change_pct"))
        if chg is None:
            continue
        if chg > 0:
            up += 1
        elif chg < 0:
            down += 1
        else:
            flat += 1
        if q.get("is_limit_down"):
            limit_down += 1
        amt = num(q.get("amount"))
        if amt:
            amounts += amt
            amount_known = True
        vr = num(q.get("vol_ratio"))
        if vr is not None:
            vr_vals.append(vr)
        tr = num(q.get("turnover_rate"))
        if tr is not None:
            tr_vals.append(tr)
    ctx.m.update({
        "quote_count": len(quotes),
        "up_count": up, "down_count": down, "flat_count": flat,
        "limit_down_count": limit_down,
        "adv_decl_ratio": round(_safe_div(up, down), 4) if _safe_div(up, down) is not None else None,
        "amount_total": round(amounts, 2) if amount_known else None,
        "vol_ratio_median": sorted(vr_vals)[len(vr_vals) // 2] if vr_vals else None,
        "turnover_median": sorted(tr_vals)[len(tr_vals) // 2] if tr_vals else None,
    })

    # --- 赚钱效应（breadth）
    bw = (playbook.breadth or {}).get("weights") or {}
    b_adv = playbook.breadth.get("adv_decl_ratio_points")
    b_lu = playbook.breadth.get("limit_up_ratio_points")
    from .loader import interp

    adv_score = interp(b_adv, ctx.m.get("adv_decl_ratio")) if b_adv else None
    lu_ratio = _safe_div(to_int(summary.get("limit_up_count")), len(quotes))
    lu_score = interp(b_lu, lu_ratio) if b_lu else None
    if adv_score is not None and lu_score is not None:
        w1, w2 = float(bw.get("adv_decl", 0.6)), float(bw.get("limit_up", 0.4))
        ctx.m["breadth_score"] = round(adv_score * w1 + lu_score * w2, 2)
    else:
        ctx.m["breadth_score"] = None
        ctx.add_gap("metric.breadth_score", "涨跌家数或涨停占比不可得", "赚钱效应刻度留空")

    # --- 涨停结构
    ctx.m.update({
        "limit_up_count": to_int(summary.get("limit_up_count")),
        "broken_count": to_int(summary.get("broken_count")),
        "broken_rate": num(summary.get("broken_rate")),
        "max_consecutive": to_int(summary.get("max_consecutive")),
        "total_seal_amount": num(summary.get("total_seal_amount")),
        "distribution": summary.get("distribution") or {},
    })
    if summary.get("broken_count") is None:
        ctx.add_gap("limit_up_pool.summary.broken_count", "炸板池不可得", "炸板率留空，不用 0 冒充")

    # 板块内涨停家数
    by_ind: dict[str, dict] = {}
    for rec in pool:
        ind = rec.get("industry") or "未分类"
        slot = by_ind.setdefault(ind, {"industry": ind, "count": 0, "max_consecutive": 0,
                                       "codes": [], "seal_amount": 0.0})
        slot["count"] += 1
        slot["max_consecutive"] = max(slot["max_consecutive"], to_int(rec.get("consecutive_days")) or 0)
        slot["codes"].append(rec.get("code"))
        slot["seal_amount"] += num(rec.get("seal_amount")) or 0.0
    ctx.pool_by_industry = by_ind

    # --- 板块资金
    ctx.m["sector_count"] = len(sectors)
    ctx.m["sector_top"] = [
        {"name": s.get("scope_name"), "code": s.get("scope_id"), "net_amount": num(s.get("net_amount")),
         "rank": to_int(s.get("rank"))}
        for s in sectors[:10]
    ]
    # --- 个股主力
    ctx.m["stock_flow_top"] = [
        {"code": s.get("scope_id"), "name": s.get("scope_name"), "net_amount": num(s.get("net_amount"))}
        for s in stock_flow[:10]
    ]
    ctx.m["stock_flow_net_sum"] = round(sum((num(s.get("net_amount")) or 0.0) for s in stock_flow), 2) or None
    if not stock_flow:
        ctx.add_gap("fund_flow.main.stock", "个股主力净额不可得", "个股资金确认缺失")

    # --- 南向 / 北向
    south_total = next((s for s in south if s.get("scope_id") == "southbound_total"), None)
    south_net = num(dg(south_total or {}, "net_amount"))
    ctx.m["south_net_hkd"] = south_net
    ctx.m["south_net_hkd_bn"] = round(south_net / 1e8, 3) if south_net is not None else None
    ctx.m["south_semantics"] = dg(south_total or {}, "x_semantics")
    north = [s for s in south if s.get("flow_type") == "northbound"]
    ctx.m["north_available"] = False if north else None
    if north:
        ctx.add_gap("fund_flow.northbound.net_amount",
                    "北向净买入自 2024-08-19 起停止披露", "北向只能做活跃度提示，不参与温度", "2024-08-19")

    # --- 港股
    hsi = next((h for h in hk if h.get("code") == "HSI"), None)
    hstech = next((h for h in hk if h.get("code") == "HSTECH"), None)
    ctx.m["hsi_change_pct"] = num(dg(hsi or {}, "change_pct"))
    ctx.m["hstech_change_pct"] = num(dg(hstech or {}, "change_pct"))
    ah = [{"code": h.get("code"), "name": h.get("name"), "a_share_code": h.get("a_share_code"),
           "premium_pct": num(h.get("ah_premium_pct")), "price_hkd": num(h.get("price_hkd")),
           "fx": num(h.get("fx_hkd_cny"))} for h in hk if h.get("ah_premium_pct") is not None]
    ctx.m["ah_premium"] = ah
    if not ah:
        ctx.add_gap("hk_quote.ah_premium_pct", "A-H 溢价需三源同时点对齐且 A 股价格可得",
                    "A-H 联动只做方向提示")
    if hstech is None:
        ctx.add_gap("hk_quote.index.HSTECH", "恒生科技指数不可得", "港股走势条缺一条")

    # --- 美股 / 美元 / 10Y
    def _idx(code: str) -> dict:
        return next((x for x in idx_global if x.get("code") == code), {}) or {}

    ctx.m["us_index"] = {
        "DJIA": num(dg(_idx("DJIA"), "change_pct")),
        "NDX": num(dg(_idx("NDX"), "change_pct")),
        "SPX": num(dg(_idx("SPX"), "change_pct")),
        "UDI": num(dg(_idx("UDI"), "change_pct")),
        "SOXX": num(dg(_idx("SOXX"), "change_pct")),
        "SOXX_is_proxy": bool(dg(_idx("SOXX"), "is_proxy")),
    }
    us10y = _idx("US10Y")
    ctx.m["us10y"] = num(dg(us10y, "price_index"))
    if ctx.m["us10y"] is None:
        ctx.add_gap("quote.US10Y.yield_pct",
                    dg(us10y, "x_data_gap", "reason", default="10Y 收益率无可用免费源"),
                    "TRUMP-FED 规则降级为「利率方向不明」")
    ctx.m["cn_index"] = {x.get("code"): num(x.get("price_index")) for x in idx_cn}
    ctx.m["cn_index_change"] = {x.get("code"): num(x.get("change_pct")) for x in idx_cn}

    # --- 龙虎榜质量
    inst = [num(l.get("institution_net")) or 0.0 for l in lhb]
    ctx.m["lhb_count"] = len(lhb)
    ctx.m["lhb_institution_net_sum"] = round(sum(inst), 2) if lhb else None
    ctx.m["lhb_net_sum"] = round(sum((num(l.get("net_buy")) or 0.0) for l in lhb), 2) if lhb else None

    # --- 指数/索引
    ctx.quote_by_code = {str(q.get("code")): q for q in quotes if q.get("code")}
    ctx.pool_by_code = {str(p.get("code")): p for p in pool if p.get("code")}
    ctx.lhb_by_code = {str(l.get("code")): l for l in lhb if l.get("code")}
    ctx.sector_by_name = {str(s.get("scope_name")): s for s in sectors if s.get("scope_name")}
    ctx.sector_by_code = {str(s.get("scope_id")): s for s in sectors if s.get("scope_id")}
    ctx.hk_by_code = {str(h.get("code")): h for h in hk if h.get("code")}
    ctx.idx_by_code = {str(x.get("code")): x for x in list(idx_global) + list(idx_cn) if x.get("code")}


# --------------------------------------------------------------------------- 历史分位


class HistoryStore:
    """读 data/bt/*.csv（t7 产出的宽表）做真分位；样本不足返回 None。

    没有历史时不报错、不填充，调用方退化为横截面代理并打 x_percentile_source。
    """

    def __init__(self, cfg: Config, min_points: int = 20):
        self.cfg = cfg
        self.min_points = int(min_points)
        self.rows: list[dict] = []
        self.loaded_files: list[str] = []
        self._load()

    def _load(self) -> None:
        d = self.cfg.data_dir / "bt"
        if not d.is_dir():
            return
        for p in sorted(d.glob("*.csv")):
            try:
                with p.open("r", encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        self.rows.append(row)
                self.loaded_files.append(str(p))
            except OSError:
                continue

    def series(self, key: str, limit: int = 250) -> list[float]:
        out: list[float] = []
        for r in self.rows[-limit:]:
            v = num(r.get(key))
            if v is not None:
                out.append(v)
        return out

    @property
    def ready(self) -> bool:
        return len(self.rows) >= self.min_points

    def percentile(self, key: str, value: float | None) -> float | None:
        from .loader import percentile as pct

        if not self.ready or value is None:
            return None
        return pct(value, self.series(key))


# --------------------------------------------------------------------------- 构建


def build_context(
    trade_date: str | None = None,
    *,
    cfg: Config | None = None,
    offline: bool | None = None,
    kinds: Sequence[str] | None = None,
    client=None,
) -> EngineContext:
    """装载 13 类信封并推导指标。单个种类失败不影响其它（各自带 x_degraded）。"""
    cfg = cfg or get_config()
    if offline is not None:
        cfg.raw["offline"] = bool(offline)
    td = trade_date or current_trade_date(holidays=cfg.holidays)
    ctx = EngineContext(trade_date=td, cfg=cfg, offline=cfg.offline)

    from .loader import get_playbook

    playbook = get_playbook(cfg)
    for kind in (kinds or DEFAULT_KINDS):
        try:
            env = collect(kind, cfg=cfg, client=client, trade_date=td)
        except Exception as e:  # noqa: BLE001 - 单个源异常不该打断引擎
            ctx.notes.append(f"{kind}: collect failed {type(e).__name__}: {e}"[:200])
            ctx.envelopes[kind] = {"records": [], "count": 0, "x_degraded": True}
            ctx.add_gap(f"{kind}.all", f"采集失败：{type(e).__name__}", "该块降级")
            continue
        ctx.envelopes[kind] = env
        if dg(env, "x_degraded", default=False):
            ctx.notes.append(f"{kind}: degraded（全部源失败）")
            ctx.add_gap(f"{kind}.all", "全部源失败，走降级", "该块无数据")
        origin = dg(env, "x_trace", "origin", default=None)
        if origin in ("fixture", "last_good", "cache"):
            ctx.notes.append(f"{kind}: 来自 {origin}（stale={dg(env, 'stale')}）")

    _derive(ctx, playbook)
    ctx.notes.insert(0, f"context loaded: {len(ctx.envelopes)} kinds, gaps={len(ctx.gaps)}")
    return ctx
