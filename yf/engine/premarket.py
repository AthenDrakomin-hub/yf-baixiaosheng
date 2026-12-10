"""盘前策略（premarket）：隔夜外盘 + 昨日龙虎榜 + 事件 + 板块资金 → 温度/主线/精选/风险。

契约对齐：输出 `report`，report_type=premarket。
主线评分按 `FLOW-02`（资金排名前 10 + 板块内涨停 ≥3 且最高连板 ≥2 + 成交占比上升），
三条同时满足才加 15 分并标「资金确认」；只满足第一条标「资金关注但缺接力」。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..util import dg, iso_now, num, to_int
from .context import EngineContext
from .loader import get_playbook, get_scoring, interp
from .narrative import amt_yi, pct, premarket_copy, risk_lines, signed
from .report import build_report, fix_report, scan_to_picks, validate_report
from .scanner import scan_records
from .temperature import compute_temperature

__all__ = ["build_premarket", "mainline_sectors", "money_signal_block", "link_state_of"]


def link_state_of(ctx: EngineContext, cfg: Config | None = None) -> str:
    """HK-LINK-01：三市联动状态（纳指 / 恒生科技 / A 股成长近似用创业板指+深成指均值）。"""
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    m = ctx.m
    us = num(dg(m, "us_index", "NDX"))
    hk = num(m.get("hstech_change_pct"))
    growth_vals = [num(v) for k, v in (m.get("cn_index_change") or {}).items()
                   if k in ("399006.SZ", "399001.SZ") and num(v) is not None]
    a_growth = round(sum(growth_vals) / len(growth_vals), 3) if growth_vals else None
    if us is not None and hk is not None and a_growth is not None:
        up = {"us_index_pct_gte": us, "hk_tech_pct_gte": hk, "a_growth_pct_gte": a_growth}
        dn = {"us_index_pct_lte": us, "hk_tech_pct_lte": hk, "a_growth_pct_lte": a_growth}
        for name, conds in (("risk_on", up), ("risk_off", dn)):
            spec = (playbook.link_states.get(name) or {}).get("when") or {}
            if all(_cmp(k, v, spec.get(k)) for k, v in conds.items() if spec.get(k) is not None):
                return name
    return "divergent"


def _cmp(kind: str, value: float | None, threshold: Any) -> bool:
    if value is None or threshold is None:
        return False
    return value >= float(threshold) if kind.endswith("_gte") else value <= float(threshold)


def mainline_sectors(ctx: EngineContext, *, limit: int = 3, cfg: Config | None = None) -> list[dict]:
    """主线板块：资金排名 + 板块内涨停结构 + 事件驱动，按 FLOW-02 打分。"""
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    scoring = get_scoring(cfg)
    rank_points = (scoring.derived.get("sector_score") or {}).get("rank_points") or []
    flow2 = playbook.flow02 or {}
    trig = flow2.get("trigger") or {}
    bonus = float(flow2.get("bonus_score") or 15)
    partial_label = str(flow2.get("partial_label") or "资金关注但缺接力")

    # 事件驱动：把 trump/ai 事件映射到板块名
    event_hits: dict[str, list[dict]] = {}
    for zone in ("trump", "ai"):
        for ev in ctx.events(zone):
            for ms in (ev.get("mapped_sectors") or []):
                nm = str(ms.get("sector_name") or "")
                if nm:
                    event_hits.setdefault(nm, []).append({
                        "event_id": ev.get("event_id"), "event_type": ev.get("event_type"),
                        "intensity": to_int(ev.get("intensity")), "direction": ms.get("direction"),
                        "relation": ms.get("relation"), "rationale": ms.get("rationale"),
                        "strength": to_int(ms.get("strength")),
                    })

    out: list[dict] = []
    for s in ctx.records("sector_flow")[:40]:
        name, code = str(s.get("scope_name") or ""), str(s.get("scope_id") or "")
        rank = to_int(s.get("rank"))
        ind = ctx.pool_by_industry.get(name) or {}
        base = interp(rank_points, rank) or 0.0
        confirmed = (
            rank is not None and rank <= int(trig.get("main_net_rank_lte", 10))
            and (to_int(ind.get("count")) or 0) >= int(trig.get("sector_limit_up_gte", 3))
            and (to_int(ind.get("max_consecutive")) or 0) >= int(trig.get("sector_max_consecutive_gte", 2))
        )
        score = round(min(100.0, base + (bonus if confirmed else 0.0)), 2)
        drivers: list[str] = []
        evidence: list[str] = []
        for hit in (event_hits.get(name) or [])[:2]:
            drivers.append(f"{hit.get('event_type')} 事件（强度 {hit.get('intensity')}）")
            if hit.get("rationale"):
                evidence.append(str(hit["rationale"])[:60])
        if ind:
            drivers.append(f"板块内涨停 {ind.get('count')} 家、最高 {ind.get('max_consecutive')} 板")
        if not drivers:
            drivers.append(f"主力净额排名第 {rank}")
        net = num(s.get("net_amount"))
        if net is not None:
            evidence.append(f"主力净额 {net / 1e8:+.1f} 亿（排名 {rank}）")
        if ind:
            evidence.append(f"涨停 {ind.get('count')} 家 / 最高连板 {ind.get('max_consecutive')}")
        out.append({
            "rank": 0,
            "name": name,
            "code": code,
            "score": score,
            "drivers": drivers[:3],
            "evidence": evidence[:3],
            "x_flow_confirmed": bool(confirmed),
            "x_flow_label": "资金确认" if confirmed else partial_label,
            "x_net_amount": net,
            "x_limit_up_count": to_int(ind.get("count")),
            "x_max_consecutive": to_int(ind.get("max_consecutive")),
            "x_events": (event_hits.get(name) or [])[:3],
        })
    out.sort(key=lambda r: (-(r.get("score") or 0), str(r.get("code"))))
    for i, r in enumerate(out[:limit], start=1):
        r["rank"] = i
    return out[:limit]


def money_signal_block(temp: Mapping[str, Any]) -> dict:
    """契约 money_signal：{temperature, state, components{4 个固定 key}}。

    额外显式给出分量计数与归一化信息——一个分量撑起的数字不能被当成四分量合成值。
    """
    comp = temp.get("components") or {}
    return {
        "temperature": temp.get("temperature"),
        "state": temp.get("state"),
        "components": {
            "main_net_5d": comp.get("main"),
            "margin_ratio": comp.get("margin"),
            "southbound": comp.get("south"),
            "limit_up_structure": comp.get("limit"),
        },
        "components_used": temp.get("components_used"),
        "components_total": temp.get("components_total"),
        "components_scope": temp.get("components_scope"),
        "low_confidence": bool(temp.get("low_confidence")),
        "low_confidence_label": temp.get("low_confidence_label"),
        "picks_cap": temp.get("picks_cap"),
        "position_available": temp.get("position_available"),
        "position_unavailable_text": temp.get("position_unavailable_text"),
        "weights_effective": temp.get("weights_effective"),
        "weights_normalized": temp.get("weights_normalized"),
        "weights_note": temp.get("weights_note"),
        "x_percentile_source": temp.get("x_percentile_source"),
        "x_state_label": temp.get("state_label"),
        "x_detail": temp.get("detail"),
    }


def _headline(ctx: EngineContext) -> list[dict]:
    evs = [e for e in (ctx.events("trump") + ctx.events("ai")) if e.get("intensity") is not None]
    evs.sort(key=lambda e: (-(to_int(e.get("intensity")) or 0), str(e.get("event_id"))))
    out = []
    for i, e in enumerate(evs[:6], start=1):
        secs = [str(ms.get("sector_name")) for ms in (e.get("mapped_sectors") or [])][:2]
        out.append({"rank": i, "text": str(e.get("title") or "")[:60],
                    "impact": str(e.get("direction") or "neutral"),
                    "sectors": secs,
                    "x_event_id": e.get("event_id"), "x_intensity": to_int(e.get("intensity"))})
    return out


def build_premarket(ctx: EngineContext, *, cfg: Config | None = None, version: int = 1) -> dict:
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    temp = compute_temperature(ctx, cfg=cfg)
    temp_gaps = list(temp.get("gaps") or [])
    state = str(temp.get("state") or "balanced")
    spec = playbook.state_spec(state)
    # 分量不足时按裁决取最保守上限（不因「均衡档」放宽）
    max_picks = int(temp.get("picks_cap") or spec.get("picks_max") or 3)
    max_sectors = int(spec.get("sectors_max") or 3)

    sectors = mainline_sectors(ctx, limit=max_sectors, cfg=cfg)
    rows, scan_summary = scan_records(ctx, top_n=max(10, max_picks + 3), state=state, cfg=cfg)
    picks = scan_to_picks(rows, ctx=ctx, max_picks=max_picks, state=state, cfg=cfg)
    lk = link_state_of(ctx, cfg)
    copy = premarket_copy(ctx, {**temp, "position_hint": _position_hint(spec, temp)}, sectors, picks, lk)
    risks = risk_lines(ctx, temp)

    watchlist = [
        {"time": f"{ctx.trade_date}T09:25:00+08:00", "item": "集合竞价量能与高开幅度",
         "why": "验证昨日封板资金是否愿意继续接力"},
        {"time": f"{ctx.trade_date}T10:00:00+08:00", "item": "首板晋级二板数量",
         "why": "判断接力资金强弱"},
    ]
    if num(ctx.metric("us10y")) is None:
        watchlist.append({"time": f"{ctx.trade_date}T21:30:00+08:00", "item": "美债 10Y 与美元指数",
                          "why": "10Y 数据源缺失，只能通过新闻口径跟踪利率方向"})

    title = _title(sectors, state)
    env = build_report(
        ctx=ctx, zone="a_share", report_type="premarket", title=title,
        subtitle=copy["subtitle"], conclusion=copy["conclusion"], key_points=copy["key_points"],
        headline=_headline(ctx), sectors=sectors, picks=picks, risks=risks,
        money_signal=money_signal_block(temp),
        watchlist=watchlist, version=version, temperature_gaps=temp_gaps,
    )
    rec = env["records"][0]
    fix_report(rec, ctx, cfg=cfg)
    rec["x_validation"] = validate_report(rec, ctx, cfg=cfg)
    rec["x_scan_summary"] = scan_summary
    rec["x_link_state"] = lk
    rec["x_temperature"] = {k: temp.get(k) for k in ("temperature", "state", "components",
                                                     "x_percentile_source", "weights_effective")}
    env["x_temperature_detail"] = temp.get("detail")
    return env


def _position_hint(spec: Mapping[str, Any], temp: Mapping[str, Any] | None = None) -> str:
    """仓位建议：分量不足时**明确说不可得**，不给区间（captain 裁决）。"""
    if temp is not None and not bool(temp.get("position_available", True)):
        return str(temp.get("position_unavailable_text") or
                   f"仓位建议不可得：温度分量不足（{temp.get('components_used')}/{temp.get('components_total')}）")
    n = spec.get("picks_max")
    if n is None:
        return "按情绪档位执行"
    if int(n) >= 5:
        return "5—7 成（进攻档）"
    if int(n) >= 3:
        return "3—5 成（均衡档）"
    return "≤2 成（防守档）"


def _title(sectors: Sequence[Mapping[str, Any]], state: str) -> str:
    label = {"attack": "进攻", "balanced": "均衡", "defense": "防守"}.get(state, state)
    if sectors:
        top = str(sectors[0].get("name") or "")[:6]
        second = str(sectors[1].get("name") or "")[:4] if len(sectors) > 1 else ""
        head = f"{top}接棒" if not second else f"{top}领涨"
        return f"盘前｜{label}档，{head}"[:24]
    return f"盘前｜{label}档，主线待确认"[:24]
