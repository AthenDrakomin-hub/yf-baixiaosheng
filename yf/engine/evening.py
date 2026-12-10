"""晚间复盘（evening）：全天赚钱效应、龙虎榜席位拆解、主线持续性评分、明日预案。

席位拆解口径（data-contract §3 + t3 实测）：
  「机构专用 / 沪股通深股通 / 其余营业部(游资)」三类净额由 lhb.seats[].seat_type 汇总而来，
  机构净额为正说明是机构在买，为负说明机构在出——两者对次日含义相反，必须分开讲。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..util import dg, num, to_int
from .context import EngineContext
from .loader import get_playbook
from .narrative import evening_copy, n, pct, rate, risk_lines, signed
from .premarket import link_state_of, mainline_sectors, money_signal_block
from .report import build_report, fix_report, scan_to_picks, validate_report
from .scanner import scan_records
from .temperature import compute_temperature

__all__ = ["build_evening", "seat_breakdown", "mainline_persistence"]


def seat_breakdown(ctx: EngineContext, top_n: int = 5) -> dict:
    """龙虎榜席位拆解：机构 / 陆股通 / 游资三类净额 + 买一与卖一最大的个股。"""
    lhb = ctx.records("lhb")
    agg = {"institution": 0.0, "northbound": 0.0, "broker_seat": 0.0}
    for r in lhb:
        for k in ("institution_net", "northbound_net", "broker_seat_net"):
            v = num(r.get(k))
            if v is not None:
                agg[{"institution_net": "institution", "northbound_net": "northbound",
                     "broker_seat_net": "broker_seat"}[k]] += v
    buyers = sorted([r for r in lhb if num(r.get("net_buy")) is not None],
                    key=lambda r: -(num(r.get("net_buy")) or 0))[:top_n]
    sellers = sorted([r for r in lhb if num(r.get("net_buy")) is not None],
                     key=lambda r: (num(r.get("net_buy")) or 0))[:top_n]
    return {
        "institution_net": round(agg["institution"], 2) if lhb else None,
        "northbound_net": round(agg["northbound"], 2) if lhb else None,
        "broker_seat_net": round(agg["broker_seat"], 2) if lhb else None,
        "top_buyers": [{"code": r.get("code"), "name": r.get("name"), "net_buy": num(r.get("net_buy")),
                        "institution_net": num(r.get("institution_net")),
                        "seat_agreement": to_int(r.get("seat_agreement"))} for r in buyers],
        "top_sellers": [{"code": r.get("code"), "name": r.get("name"), "net_buy": num(r.get("net_buy"))}
                        for r in sellers],
        "count": len(lhb),
    }


def mainline_persistence(ctx: EngineContext, sectors: Sequence[Mapping[str, Any]], cfg: Config | None = None) -> list[dict]:
    """主线持续性评分：FLOW-02 三条件各自给分，合计 0—100。"""
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    trig = (playbook.flow02 or {}).get("trigger") or {}
    out = []
    for s in sectors:
        ind = ctx.pool_by_industry.get(str(s.get("name") or "")) or {}
        c1 = (to_int(s.get("x_net_amount")) is not None and
              to_int(s.get("rank")) is not None and to_int(s.get("rank")) <= int(trig.get("main_net_rank_lte", 10)))
        c2 = ((to_int(ind.get("count")) or 0) >= int(trig.get("sector_limit_up_gte", 3)) and
              (to_int(ind.get("max_consecutive")) or 0) >= int(trig.get("sector_max_consecutive_gte", 2)))
        # 成交占比 5 日上升需要多日数据；缺失时该条按 None 处理并在 x 里标注
        c3 = None
        score = (40 if c1 else 0) + (40 if c2 else 0)
        out.append({
            "name": s.get("name"), "code": s.get("code"),
            "criteria": {"main_net_rank_ok": c1, "limit_up_structure_ok": c2, "turnover_share_5d_rising": c3},
            "persistence_score": score if c3 is not None else round(score * 0.86, 1),
            "x_turnover_share_missing": c3 is None,
        })
    if out:
        ctx.add_gap("fund_flow.sector.turnover_share_5d", "板块成交额占比 5 日序列未落盘",
                    "持续性评分按两条件折算（×0.86）")
    return out


def build_evening(ctx: EngineContext, *, cfg: Config | None = None, version: int = 1) -> dict:
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    temp = compute_temperature(ctx, cfg=cfg)
    temp_gaps = list(temp.get("gaps") or [])
    state = str(temp.get("state") or "balanced")
    spec = playbook.state_spec(state)
    max_picks = int(spec.get("picks_max") or 3)

    sectors = mainline_sectors(ctx, limit=3, cfg=cfg)
    persistence = mainline_persistence(ctx, sectors, cfg=cfg)
    rows, scan_summary = scan_records(ctx, top_n=max(8, max_picks + 2), state=state, cfg=cfg)
    picks = scan_to_picks(rows, ctx=ctx, max_picks=max_picks, state=state, cfg=cfg)
    seats = seat_breakdown(ctx)
    copy = evening_copy(ctx, temp, sectors, picks)
    risks = risk_lines(ctx, temp)

    key_points = list(copy["key_points"])
    if seats["count"]:
        key_points.append(
            f"席位拆解：机构 {signed(seats['institution_net'])}、陆股通 {signed(seats['northbound_net'])}、"
            f"游资 {signed(seats['broker_seat_net'])}"
        )
    if persistence:
        key_points.append("持续性：" + "；".join(
            f"{p['name']} {p['persistence_score']:.0f} 分" for p in persistence[:2]))

    watchlist = [
        {"time": f"{ctx.trade_date}T15:05:00+08:00", "item": "龙虎榜补发与席位明细",
         "why": "T+0 榜单 17:00 后才全，本份复盘先用手上数据"},
        {"time": f"{ctx.trade_date}T09:25:00+08:00", "item": "明日竞价强度",
         "why": "决定预案是否执行"},
    ]

    inst_txt = (f"机构 {signed(seats['institution_net'])}" if seats["institution_net"] is not None
                else "机构席位未取到")
    title = (f"复盘｜涨停 {n(ctx.m.get('limit_up_count'))} 家，{inst_txt}")[:24]
    for key in ("subtitle", "conclusion"):
        if isinstance(copy.get(key), str):
            copy[key] = copy[key].replace("None", "未取到")
    env = build_report(
        ctx=ctx, zone="a_share", report_type="close_review", title=title,
        subtitle=copy["subtitle"], conclusion=copy["conclusion"], key_points=key_points[:5],
        headline=[{"rank": i + 1, "text": f"{b.get('name')} 净买 {signed(b.get('net_buy'))}",
                   "impact": "positive" if (num(b.get("net_buy")) or 0) > 0 else "negative",
                   "sectors": []}
                  for i, b in enumerate((seats.get("top_buyers") or [])[:4])],
        sectors=sectors, picks=picks, risks=risks,
        money_signal=money_signal_block(temp), watchlist=watchlist, version=version,
        temperature_gaps=temp_gaps,
    )
    rec = env["records"][0]
    fix_report(rec, ctx, cfg=cfg)
    rec["x_validation"] = validate_report(rec, ctx, cfg=cfg)
    rec["x_seats"] = seats
    rec["x_persistence"] = persistence
    rec["x_scan_summary"] = scan_summary
    rec["x_breadth"] = ctx.breadth()
    rec["x_link_state"] = link_state_of(ctx, cfg)
    return env
