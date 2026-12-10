"""午盘综述（midday）：上午封板结构、炸板率、板块轮动、量能、下午关注点。

离线/无分时数据时的口径（诚实标注，不编造）：
  * 「上午封板」= 涨停池里 first_seal_time < 11:30:00 的记录（真实字段，可算）；
  * 「量能对比」需要分时或昨日成交额，当前未接入 → `amount_vs_prev=null` + data_gaps；
  * 「梯队列变化」需要昨日涨停池，单日 fixture 拿不到 → 用当日 distribution 代替并标 `x_need_prior_day`。
"""

from __future__ import annotations

from typing import Any, Mapping

from ..config import Config, get_config
from ..util import num, to_int
from .context import EngineContext
from .loader import get_playbook
from .narrative import amt_yi, midday_copy, n, pct, rate, risk_lines
from .premarket import link_state_of, mainline_sectors, money_signal_block
from .report import build_report, fix_report, validate_report
from .temperature import compute_temperature

__all__ = ["build_midday"]


def _rotation(ctx: EngineContext, limit: int = 5) -> dict:
    """板块轮动：当日主力净额 Top5 与涨停集中度。"""
    tops = []
    for s in ctx.records("sector_flow")[:limit]:
        name = str(s.get("scope_name") or "")
        ind = ctx.pool_by_industry.get(name) or {}
        tops.append({"name": name, "code": s.get("scope_id"), "net_yi": round((num(s.get("net_amount")) or 0) / 1e8, 2),
                     "limit_up_count": to_int(ind.get("count"))})
    hot_industries = sorted(ctx.pool_by_industry.values(), key=lambda x: -x["count"])[:limit]
    return {"net_inflow_top": tops,
            "limit_up_concentration": [{"industry": h["industry"], "count": h["count"],
                                        "max_consecutive": h["max_consecutive"]} for h in hot_industries]}


def build_midday(ctx: EngineContext, *, cfg: Config | None = None, version: int = 1) -> dict:
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    temp = compute_temperature(ctx, cfg=cfg)
    temp_gaps = list(temp.get("gaps") or [])
    state = str(temp.get("state") or "balanced")
    spec = playbook.state_spec(state)

    copy = midday_copy(ctx, temp)
    rotation = _rotation(ctx)
    m = ctx.m
    dist = m.get("distribution") or {}

    ctx.add_gap("metric.amount_vs_prev", "日内量能对比需分时或昨日成交额，当前未接入",
                "量能结论只给绝对额，不做同比")
    ctx.add_gap("limit_up_pool.prior_day", "梯队变化需昨日涨停池，多日历史未落盘",
                "梯队只给当日分布")

    key_points = list(copy["key_points"])
    key_points.append(
        f"连板分布：首板 {dist.get('first_board')} / 二板 {dist.get('second_board')} / "
        f"三板 {dist.get('third_board')} / 四板以上 {dist.get('fourth_plus')}"
    )

    risks = risk_lines(ctx, temp)
    if num(m.get("broken_rate")) is not None and num(m.get("broken_rate")) >= 20:
        risks.insert(0, {"level": "medium", "type": "structure",
                         "text": f"上午炸板率 {num(m.get('broken_rate')):.1f}%，下午若继续抬升说明接力资金撤退"})
    watchlist = [
        {"time": f"{ctx.trade_date}T13:30:00+08:00", "item": "涨停家数是否重回上午高点",
         "why": "下午补板是情绪二次确认"},
        {"time": f"{ctx.trade_date}T14:30:00+08:00", "item": "尾盘炸板与封单变化",
         "why": "决定次日溢价与是否留仓"},
    ]

    title = f"午盘｜涨停 {n(m.get('limit_up_count'))} 家，炸板率 {rate(m.get('broken_rate'), 0)}"[:24]
    sectors = mainline_sectors(ctx, limit=2, cfg=cfg)
    # C3：conclusion 必须提到 sectors[].name 里的板块，否则正文与板块诊断不一致
    if sectors:
        lead = str(sectors[0].get("name") or "")
        copy["conclusion"] = (f"上午涨停 {n(copy.get('am_sealed'))} 家（全池 {n(m.get('limit_up_count'))} 家），"
                              f"资金主线在{lead}；下午看炸板率能否回落。")[:120]
    for key in ("subtitle", "conclusion"):
        if isinstance(copy.get(key), str):
            copy[key] = copy[key].replace("None", "未取到")
    env = build_report(
        ctx=ctx, zone="a_share", report_type="midday", title=title,
        subtitle=copy["subtitle"], conclusion=copy["conclusion"], key_points=key_points[:5],
        headline=[{"rank": i + 1, "text": f"{t['name']} 主力净流入 {t['net_yi']:+.1f} 亿，涨停 {t['limit_up_count']} 家",
                   "impact": "positive", "sectors": [t["name"]]}
                  for i, t in enumerate(rotation["net_inflow_top"][:4])],
        sectors=sectors, picks=[], risks=risks,
        money_signal=money_signal_block(temp), watchlist=watchlist, version=version,
        temperature_gaps=temp_gaps,
    )
    rec = env["records"][0]
    fix_report(rec, ctx, cfg=cfg)
    rec["x_validation"] = validate_report(rec, ctx, cfg=cfg)
    rec["x_rotation"] = rotation
    rec["x_am_sealed"] = copy.get("am_sealed")
    rec["x_amount_total"] = m.get("amount_total")
    rec["x_amount_text"] = amt_yi(m.get("amount_total"))
    rec["x_link_state"] = link_state_of(ctx, cfg)
    rec["x_state_spec"] = spec
    return env
