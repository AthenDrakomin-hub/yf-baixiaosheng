"""跨市场联动信号（linkage.py）：把 playbook.yaml 的 21 条规则跑成可执行信号。

每条信号：{rule_id, zone, direction, strength, sector_name, sector_code, horizon, rationale,
          trigger_evidence[], invalidated[], grade}
强度算法：`strength = round(event_intensity × relation_weight × exposure)`（契约 §6.1），
事件强度取事件的 intensity；A-H / 南向 / 三市联动这类「无事件」规则用规则自带的
`strength_base` 做锚，再按实际偏离度线性缩放。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from ..config import Config, get_config
from ..rules import get_sectors as get_sector_vocab
from ..util import envelope as make_envelope, dg, fill_missing_keys, iso_now, num, to_int
from .context import EngineContext
from .loader import get_playbook
from .narrative import linkage_copy
from .premarket import link_state_of

__all__ = ["build_linkage", "SIGNAL_FIELDS"]

SIGNAL_FIELDS = (
    "rule_id", "label", "zone", "direction", "strength", "grade", "relation",
    "sector_name", "sector_code", "horizon", "rationale", "trigger_evidence",
    "invalidated", "event_id", "event_type", "source",
)


def _rule_hits(rule: Mapping[str, Any], event: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """判断一条事件是否满足规则的 trigger。返回 (命中, 证据链)。"""
    trig = rule.get("trigger") or {}
    ev = []
    et = str(rule.get("event_type") or "")
    if et and et != str(event.get("event_type")):
        return False, [f"事件类型不符（{event.get('event_type')} != {et}）"]
    ig = trig.get("intensity_gte")
    if ig is not None:
        val = to_int(event.get("intensity"))
        if val is None or val < int(ig):
            return False, [f"强度 {val} < 阈值 {ig}"]
        ev.append(f"强度 {val} ≥ {ig}")
    text = " ".join(str(x) for x in (event.get("title"), event.get("summary")) if x)
    any_kw = trig.get("text_any") or []
    if any_kw:
        hit = [k for k in any_kw if k and str(k) in text]
        if not hit:
            return False, [f"未命中关键词 {any_kw[:3]}"]
        ev.append(f"命中关键词 {'、'.join(hit[:3])}")
    none_kw = trig.get("text_none") or []
    if none_kw:
        bad = [k for k in none_kw if k and str(k) in text]
        if bad:
            return False, [f"命中排除词 {bad}"]
    need_ent = trig.get("require_entities") or []
    if need_ent:
        ids = {str(e.get("canonical_id")) for e in (event.get("entities") or [])}
        if not (set(need_ent) & ids):
            return False, [f"缺少实体 {need_ent}"]
        ev.append(f"实体含 {'、'.join(sorted(set(need_ent) & ids))}")
    return True, ev


def _signals_from_events(ctx: EngineContext, playbook, api, vocab) -> list[dict]:
    """事件类规则（TRUMP-* / AI-*）。

    同一事件的同一 event_type 只取**关键词命中最多**的一条规则：FED-01(鸽派) 与 FED-02(鹰派)
    可能同时被同一段文本命中，两条都输出会让报告自相矛盾。
    """
    signals: list[dict] = []
    events = ctx.events("trump") + ctx.events("ai")
    events.sort(key=lambda e: (-(to_int(e.get("intensity")) or 0), str(e.get("event_id"))))
    claimed: dict[tuple[str, str], tuple[str, int]] = {}
    for rule in playbook.rules:
        if not rule.get("event_type"):
            continue
        for event in events:
            ok, ev = _rule_hits(rule, event)
            if not ok:
                continue
            intensity = to_int(event.get("intensity")) or 0
            key = (str(event.get("event_id")), str(event.get("event_type")))
            hits = len(ev)
            prev = claimed.get(key)
            if prev is not None:
                # 已有一条规则占了该事件：命中更多者胜；平手保持先到者（规则表顺序即优先级）
                if prev[1] >= hits:
                    continue
            claimed[key] = (str(rule.get("rule_id")), hits)
            invalidations = []
            for inv in (rule.get("invalid") or []):
                cond = inv.get("when") or {}
                if "us10y_missing" in cond and num(ctx.metric("us10y")) is None:
                    invalidations.append(str(inv.get("text")))
            for mp in (rule.get("mapping") or []):
                entry = api.entry(str(mp.get("key"))) if api else None
                exposure = float((entry or {}).get("exposure", 0.8))
                rw = {"direct": 1.0, "indirect": 0.7, "inverse": 0.8}.get(str(mp.get("relation")), 1.0)
                strength = int(round(intensity * rw * exposure)) if intensity else int(mp.get("strength_base") or 0)
                grade = str(mp.get("grade") or "grade3")
                signals.append(fill_missing_keys({
                    "rule_id": rule.get("rule_id"), "label": rule.get("label"),
                    "zone": rule.get("zone"), "direction": mp.get("direction"),
                    "strength": min(100, strength), "grade": grade, "relation": mp.get("relation"),
                    "sector_name": (entry or {}).get("name") or mp.get("key"),
                    "sector_code": (entry or {}).get("code"),
                    "horizon": str((rule.get("window") or {}).get("horizon") or "T+3"),
                    "rationale": (rule.get("extra") or {}).get("risk_note") or "",
                    "trigger_evidence": ev,
                    "invalidated": invalidations,
                    "event_id": event.get("event_id"), "event_type": event.get("event_type"),
                    "source": "event",
                }, SIGNAL_FIELDS))
            break     # 每条规则只取强度最高的一条事件，避免同一规则刷屏
    return signals


def _signals_from_market(ctx: EngineContext, playbook) -> list[dict]:
    """非事件类规则：HK-AH-01 / HK-SOUTH-01 / HK-LINK-01 / FLOW-04。"""
    out: list[dict] = []
    ah = ctx.metric("ah_premium") or []
    for row in ah:
        prem = num(row.get("premium_pct"))
        if prem is None:
            continue
        side = "H 股相对占优" if prem >= 20 else ("A 股相对占优" if prem <= -20 else None)
        out.append(fill_missing_keys({
            "rule_id": "HK-AH-01", "label": "A-H 溢价", "zone": "hk_stock",
            "direction": "positive" if side else "mixed",
            "strength": min(100, int(abs(prem) * 2)), "grade": "grade3", "relation": "indirect",
            "sector_name": row.get("name"), "sector_code": None, "horizon": "T+20-T+60",
            "rationale": f"溢价率 {prem:+.2f}%（{side or '区间内'}）；分位需 250 日历史，当前只能按绝对值提示",
            "trigger_evidence": [f"ah_premium_pct={prem}"], "invalidated": [], "source": "market",
        }, SIGNAL_FIELDS))

    south_bn = num(ctx.metric("south_net_hkd_bn"))
    if south_bn is not None:
        rule = playbook.by_id.get("HK-SOUTH-01") or {}
        trig = rule.get("trigger") or {}
        hit = south_bn >= float(trig.get("or_single_day_hkd_bn_gte", 8))
        out.append(fill_missing_keys({
            "rule_id": "HK-SOUTH-01", "label": "南向资金", "zone": "hk_stock",
            "direction": "positive" if hit else "mixed",
            "strength": min(100, int(abs(south_bn) * 2)) if hit else 30,
            "grade": "grade2", "relation": "direct",
            "sector_name": "恒生科技", "sector_code": "HSTECH", "horizon": "T+10",
            "rationale": (f"南向净买入 {south_bn:+.1f} 亿港元，"
                          + ("超过单日 80 亿阈值" if hit else "未达单日阈值，仅作背景")
                          + "；源字段语义疑为额度使用量，待盘中复测"),
            "trigger_evidence": [f"south_net_hkd_bn={south_bn}"],
            "invalidated": [], "source": "market",
        }, SIGNAL_FIELDS))

    lk = link_state_of(ctx)
    spec = (playbook.link_states.get(lk) or {})
    out.append(fill_missing_keys({
        "rule_id": "HK-LINK-01", "label": "三市联动", "zone": "hk_stock",
        "direction": {"risk_on": "positive", "risk_off": "negative"}.get(lk, "mixed"),
        "strength": {"risk_on": 70, "risk_off": 72}.get(lk, 45),
        "grade": "grade3", "relation": "indirect",
        "sector_name": "三市风险偏好", "sector_code": None, "horizon": "T+1",
        "rationale": f"状态 {lk}：{spec.get('tone') or ''}",
        "trigger_evidence": [f"us_NDX={num(dg(ctx.m, 'us_index', 'NDX'))}",
                             f"hstech={num(ctx.metric('hstech_change_pct'))}"],
        "invalidated": [], "source": "market",
    }, SIGNAL_FIELDS))

    # FLOW-04 两融温度（T-1 口径）
    margin = next((r for r in ctx.records("southbound") if r.get("flow_type") == "margin"), None)
    ratio = num((margin or {}).get("margin_buy_ratio"))
    out.append(fill_missing_keys({
        "rule_id": "FLOW-04", "label": "两融温度", "zone": "money_flow",
        "direction": "mixed", "strength": 50 if ratio is None else min(100, int(ratio * 6)),
        "grade": "grade3", "relation": "direct", "sector_name": "杠杆情绪", "sector_code": None,
        "horizon": "T+1",
        "rationale": ("两融未接入（东财报表名不存在，需人工 CSV），杠杆温度留空"
                      if ratio is None else f"融资买入额占成交额 {ratio:.2f}%（截至 T-1）"),
        "trigger_evidence": [f"margin_buy_ratio={ratio}"],
        "invalidated": [], "source": "market",
    }, SIGNAL_FIELDS))
    return out


def build_linkage(ctx: EngineContext, *, cfg: Config | None = None) -> dict:
    """产出扩展信封 entity=linkage（契约 §8），并附三市联动状态与规则命中统计。"""
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    api = get_sector_vocab(cfg)

    ev_signals = _signals_from_events(ctx, playbook, api, None)
    mk_signals = _signals_from_market(ctx, playbook)
    signals = ev_signals + mk_signals
    # 排序：有事件驱动的优先（强度高），再按 rule_id 稳定排序，保证两次运行一致
    signals.sort(key=lambda s: (-(s.get("strength") or 0), str(s.get("rule_id")), str(s.get("sector_name"))))
    for i, s in enumerate(signals, start=1):
        s["rank"] = i

    used_rules = sorted({str(s.get("rule_id")) for s in signals})
    all_rules = [str(r.get("rule_id")) for r in playbook.rules]
    lk = link_state_of(ctx)
    copy = linkage_copy(ctx, signals, lk)

    env = make_envelope(
        entity="linkage", zone="money_flow", trade_date=ctx.trade_date, records=signals,
        source={"name": "engine.linkage", "endpoint": "playbook.yaml", "fallback_used": False,
                "http_status": None, "latency_ms": None},
        data_as_of=iso_now(),
        extra={
            "x_summary": {"signals": len(signals), "rules_hit": len(used_rules),
                          "rules_total": len(all_rules), "unhit_rules": sorted(set(all_rules) - set(used_rules)),
                          "link_state": lk, "rules_version": playbook.version},
            "x_copy": copy,
            "x_market": {"us_index": ctx.metric("us_index"), "us10y": ctx.metric("us10y"),
                         "hstech": ctx.metric("hstech_change_pct"), "south_net_hkd_bn": ctx.metric("south_net_hkd_bn"),
                         "ah_premium": ctx.metric("ah_premium")},
        },
    )
    env["count"] = len(signals)
    return env
