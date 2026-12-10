"""早盘 60 量比涨停选股（scanner.py）。

流程（全部阈值来自 config/rules/scoring.yaml）：
  1) 候选 = 涨停池（当日仍封板的标的）；
  2) 硬性排除（量比不足、反复炸板、换手过高、封单过薄、连板过高、低价股）；
  3) 8 个分量各自折线插值成 0—100，按权重合成综合分（缺失分量按剩余权重归一化）；
  4) 风险标签按 scoring.yaml risk_tags 的 when 条件打标，防守档拉黑「高位连板」；
  5) 输出排序（score desc → vol_ratio desc → code asc，保证同一份数据两次运行完全一致）。

产出是**扩展实体 scan**（契约 §8 演进），不是 7 个冻结实体之一；
premarket/evening 会把它转成契约 `report.picks[]`（含 entry_zone / invalid_conditions）。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..util import envelope as make_envelope
from ..util import dg, fill_missing_keys, iso_now, num, parse_hhmmss, to_int
from .context import EngineContext
from .loader import get_scoring, interp

__all__ = ["scan", "scan_records", "SCAN_FIELDS"]

SCAN_FIELDS = (
    "code", "market", "name", "industry", "price", "change_pct", "vol_ratio", "turnover_rate",
    "seal_amount", "seal_ratio", "consecutive_days", "first_seal_time", "seal_minutes",
    "broken_count", "score", "components", "weights_used", "missing_components",
    "reason", "risk_tags", "excluded", "exclude_reason", "lhb", "sector",
)


def _seal_minutes(first_seal_time: Any, open_hhmm: str = "09:30") -> int | None:
    t = parse_hhmmss(first_seal_time)
    if not t:
        return None
    try:
        hh, mm = (int(x) for x in t.split(":")[:2])
    except ValueError:
        return None
    try:
        oh, om = (int(x) for x in open_hhmm.split(":"))
    except ValueError:
        oh, om = 9, 30
    mins = (hh * 60 + mm) - (oh * 60 + om)
    # 集合竞价封板（09:25 之前）按 0 分钟处理：一字板
    return 0 if mins < 0 else mins


def _sector_score(ctx: EngineContext, industry: str | None, scoring) -> tuple[float | None, dict]:
    """板块热度：主力净额排名 + 板块内涨停家数 + 该板块最高连板。"""
    d = scoring.derived.get("sector_score") or {}
    weights = d.get("weights") or {}
    sector = ctx.sector_by_name.get(str(industry or "")) or {}
    rank = to_int(sector.get("rank"))
    ind = ctx.pool_by_industry.get(str(industry or "")) or {}
    count = to_int(ind.get("count"))
    max_cons = to_int(ind.get("max_consecutive"))
    s_rank = interp(d.get("rank_points") or [], rank)
    s_count = interp(d.get("limit_up_count_points") or [], count)
    s_cons = interp(d.get("max_consecutive_points") or [], max_cons)
    pairs = [("rank", s_rank), ("limit_up_count", s_count), ("max_consecutive", s_cons)]
    used = [(v, float(weights.get(k, 0))) for k, v in pairs if v is not None]
    if not used:
        return None, {"rank": rank, "limit_up_count": count, "max_consecutive": max_cons}
    tw = sum(w for _, w in used)
    score = round(sum(v * w for v, w in used) / tw, 2) if tw else None
    return score, {"rank": rank, "limit_up_count": count, "max_consecutive": max_cons,
                   "sector_net_amount": num(sector.get("net_amount"))}


def _lhb_score(lhb: Mapping[str, Any] | None, scoring) -> tuple[float | None, dict]:
    d = scoring.derived.get("lhb_seat_score") or {}
    weights = d.get("weights") or {}
    if not lhb:
        return None, {"on_list": False}
    inst = num(lhb.get("institution_net"))
    agree = to_int(lhb.get("seat_agreement"))
    net = num(lhb.get("net_buy"))
    pairs = [
        ("institution_net", interp(d.get("institution_net_points") or [], inst)),
        ("seat_agreement", interp(d.get("seat_agreement_points") or [], agree)),
        ("net_buy", interp(d.get("net_buy_points") or [], net)),
    ]
    used = [(v, float(weights.get(k, 0))) for k, v in pairs if v is not None]
    if not used:
        return None, {"on_list": True}
    tw = sum(w for _, w in used)
    return round(sum(v * w for v, w in used) / tw, 2), {
        "on_list": True, "institution_net": inst, "seat_agreement": agree, "net_buy": net,
        "seat_count": len(lhb.get("seats") or []),
    }


def _risk_tags(rec: Mapping[str, Any], scoring, state: str | None) -> list[str]:
    """按 risk_tags 的 when 条件打标；命中 blocks_in_states 时该标签生效（用于后续禁用）。"""
    tags: list[str] = []
    for key, spec in (scoring.risk_tags or {}).items():
        when = spec.get("when") or {}
        hit = True
        for cond, thr in when.items():
            val = {
                "consecutive_days_gte": to_int(rec.get("consecutive_days")),
                "turnover_rate_gte": num(rec.get("turnover_rate")),
                "float_mv_lt": num(rec.get("float_mv")),
                "seal_ratio_lt": num(rec.get("seal_ratio")),
                "seal_minutes_le": rec.get("seal_minutes"),
            }.get(cond)
            if cond.endswith("_gte"):
                hit = hit and (val is not None and float(val) >= float(thr))
            elif cond.endswith("_lt"):
                hit = hit and (val is not None and float(val) < float(thr))
            elif cond.endswith("_le"):
                hit = hit and (val is not None and float(val) <= float(thr))
            else:
                hit = False
            if not hit:
                break
        if hit:
            tags.append(str(spec.get("text") or key))
    return tags


def _excluded(rec: Mapping[str, Any], scoring) -> str | None:
    """硬性排除，返回原因（None 表示通过）。"""
    ex = scoring.exclude or {}
    checks = [
        ("vol_ratio_lt", "vol_ratio", lambda v, t: v < t, "量比不足"),
        ("broken_count_gte", "broken_count", lambda v, t: v >= t, "反复炸板"),
        ("turnover_gt", "turnover_rate", lambda v, t: v > t, "换手过高"),
        ("consecutive_gte", "consecutive_days", lambda v, t: v >= t, "连板过高"),
        ("seal_ratio_lt", "seal_ratio", lambda v, t: v < t, "封单过薄"),
        ("price_lt", "price", lambda v, t: v < t, "低价股"),
    ]
    for key, field_name, fn, label in checks:
        if key not in ex:
            continue
        v = num(rec.get(field_name))
        if v is None:
            continue
        if fn(float(v), float(ex[key])):
            return f"{label}（{field_name}={v}，阈值 {ex[key]}）"
    return None


def _reason(rec: Mapping[str, Any], comps: Mapping[str, float | None], scoring) -> str:
    """一句话理由：结论先行 + 两个最强分项的真实数字 + 一条风险。禁止套话模板。"""
    labeled = {k: (v, (scoring.components.get(k) or {}).get("label", k))
               for k, v in comps.items() if v is not None}
    top = sorted(labeled.items(), key=lambda kv: -float(kv[1][0]))[:2]
    bits: list[str] = []
    for key, (val, label) in top:
        if key == "vol_ratio":
            bits.append(f"量比 {num(rec.get('vol_ratio')):.2f}")
        elif key == "seal_ratio":
            bits.append(f"封单占流通市值 {num(rec.get('seal_ratio')):.2f}%")
        elif key == "consecutive":
            bits.append(f"{to_int(rec.get('consecutive_days'))} 连板")
        elif key == "sector_heat":
            bits.append(f"所属{rec.get('industry')}板块热度 {float(val):.0f} 分")
        elif key == "turnover_rate":
            bits.append(f"换手 {num(rec.get('turnover_rate')):.1f}%")
        elif key == "lhb_quality":
            bits.append(f"昨日龙虎榜席位质量 {float(val):.0f} 分")
        elif key == "seal_time":
            bits.append(f"{rec.get('first_seal_time')} 首封")
        elif key == "change_pct":
            bits.append(f"涨幅 {num(rec.get('change_pct')):.2f}%")
        else:
            bits.append(f"{label} {float(val):.0f} 分")
    strongest = "、".join(bits) if bits else "分项均缺失"
    weak = sorted(labeled.items(), key=lambda kv: float(kv[1][0]))[:1]
    weak_txt = ""
    if weak and float(weak[0][1][0]) < 45:
        k, (v, label) = weak[0]
        weak_txt = f"；短板是{label}（{float(v):.0f} 分）"
    tags = rec.get("risk_tags") or []
    risk_txt = f"；风险：{'、'.join(tags)}" if tags else ""
    return f"{strongest}{weak_txt}{risk_txt}"


def scan_records(
    ctx: EngineContext,
    *,
    top_n: int | None = None,
    state: str | None = None,
    cfg: Config | None = None,
) -> tuple[list[dict], dict]:
    """核心打分：返回 (按 score 排序的记录, 统计摘要)。不构造信封。"""
    cfg = cfg or ctx.cfg
    scoring = get_scoring(cfg)
    n = int(top_n if top_n is not None else (scoring.output.get("top_n") or 10))
    open_hhmm = str((scoring.derived.get("seal_minutes") or {}).get("session_open") or "09:30")
    blocked_tags = set()
    if state:
        from .loader import get_playbook

        spec = get_playbook(cfg).state_spec(state)
        blocked_tags = set(spec.get("forbid_tags") or [])

    records: list[dict] = []
    for pool_rec in ctx.records("limit_up_pool"):
        code = str(pool_rec.get("code") or "")
        if not code:
            continue
        quote = ctx.quote_by_code.get(code) or {}
        lhb = ctx.lhb_by_code.get(code) or {}
        seal_minutes = _seal_minutes(pool_rec.get("first_seal_time"), open_hhmm)
        sector_score, sector_detail = _sector_score(ctx, pool_rec.get("industry"), scoring)
        lhb_score, lhb_detail = _lhb_score(lhb, scoring)

        base = {
            "code": code,
            "market": pool_rec.get("market") or quote.get("market"),
            "name": pool_rec.get("name") or quote.get("name"),
            "industry": pool_rec.get("industry"),
            "price": num(pool_rec.get("price")) or num(quote.get("price")),
            "change_pct": num(pool_rec.get("change_pct")),
            "vol_ratio": num(pool_rec.get("vol_ratio")) or num(quote.get("vol_ratio")),
            "turnover_rate": num(pool_rec.get("turnover_rate")),
            "seal_amount": num(pool_rec.get("seal_amount")),
            "seal_ratio": num(pool_rec.get("seal_ratio")),
            "consecutive_days": to_int(pool_rec.get("consecutive_days")),
            "first_seal_time": pool_rec.get("first_seal_time"),
            "seal_minutes": seal_minutes,
            "broken_count": to_int(pool_rec.get("broken_count")),
            "float_mv": num(pool_rec.get("float_mv")),
            "lhb": lhb_detail,
            "sector": sector_detail,
        }
        base["risk_tags"] = _risk_tags(base, scoring, state)

        metrics = {
            "vol_ratio": base["vol_ratio"],
            "seal_ratio": base["seal_ratio"],
            "consecutive": base["consecutive_days"],
            "sector_heat": sector_score,
            "turnover_rate": base["turnover_rate"],
            "lhb_quality": lhb_score,
            "seal_time": seal_minutes,
            "change_pct": base["change_pct"],
        }
        comps = {k: scoring.component_score(k, v) for k, v in metrics.items()}
        score, comps_and_all, missing = scoring.combined(comps)
        reason = _reason(base, comps, scoring)

        exclude_reason = _excluded(base, scoring)
        if exclude_reason is None and blocked_tags & set(base["risk_tags"]):
            exclude_reason = f"当前 {state} 档禁用标签：{'、'.join(sorted(blocked_tags & set(base['risk_tags'])))}"

        rec = dict(base)
        rec.update({
            "score": None if exclude_reason else score,
            "components": {k: (round(v, 2) if v is not None else None) for k, v in comps.items()},
            "weights_used": scoring.weights,
            "missing_components": missing,
            "reason": reason,
            "excluded": bool(exclude_reason),
            "exclude_reason": exclude_reason,
        })
        records.append(fill_missing_keys(rec, SCAN_FIELDS))

    passed = [r for r in records if not r["excluded"]]
    passed.sort(key=lambda r: (-(r.get("score") or 0.0), -(num(r.get("vol_ratio")) or 0.0), str(r.get("code"))))
    for i, r in enumerate(passed, start=1):
        r["rank"] = i
    min_score = float(scoring.output.get("min_score") or 0)
    top = passed[:n]
    dropped = [r for r in passed if (r.get("score") or 0) < min_score]
    summary = {
        "candidates": len(records),
        "excluded": len([r for r in records if r["excluded"]]),
        "passed": len(passed),
        "below_min_score": len(dropped),
        "top_n": n,
        "min_score": min_score,
        "state": state,
        "blocked_tags": sorted(blocked_tags),
        "weights": scoring.weights,
        "rules_version": scoring.version,
    }
    return top, summary


def scan(
    ctx: EngineContext,
    *,
    top_n: int | None = None,
    state: str | None = None,
    cfg: Config | None = None,
) -> dict:
    """产出扩展信封 entity=scan（契约 §8），供 premarket/evening 转 picks。"""
    cfg = cfg or ctx.cfg
    top, summary = scan_records(ctx, top_n=top_n, state=state, cfg=cfg)
    env = make_envelope(
        entity="scan", zone="a_share", trade_date=ctx.trade_date, records=top,
        source={"name": "engine.scanner", "endpoint": "scoring.yaml", "fallback_used": False,
                "http_status": None, "latency_ms": None},
        data_as_of=dg(ctx.env("limit_up_pool"), "data_as_of") or iso_now(),
        extra={"x_summary": summary, "x_engine": "scanner",
               "x_contract_note": "entity=scan 是 §8 扩展类型；进入 report 前转成 picks[]"},
    )
    env["count"] = len(top)
    return env
