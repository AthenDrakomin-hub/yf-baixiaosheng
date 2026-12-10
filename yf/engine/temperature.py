"""情绪温度（`FLOW-01`）：单一数字 + 三档状态 + 四分量拆解。

公式（权重来自 playbook.yaml FLOW-01.formula.weights）：
    temperature = w_main*S_main + w_margin*S_margin + w_south*S_south + w_limit*S_limit

数据口径（**必须如实标注，不允许拿代理当分位**）：
  * 有 `data/bt/*.csv`（≥20 个交易日）→ 用真分位，`x_percentile_source=history`；
  * 没有历史 → 用 playbook.yaml `temperature_points` 的分段映射做横截面代理，
    标 `x_percentile_source=cross_section_proxy`，并在 data_gaps 说明「250 日分位待回填」；
  * 任一分量完全缺失（如两融未启用）→ 该分量 null，权重按剩余项归一化，
    **绝不用 50 填充**（契约 FLOW-01 missing_policy）。
"""

from __future__ import annotations

from typing import Any, Mapping

from ..config import Config, get_config
from ..util import num, to_int
from .context import EngineContext, HistoryStore
from .loader import get_playbook, interp, normalize_weights

__all__ = ["compute_temperature", "TemperatureResult"]


class TemperatureResult(dict):
    """dict 子类，方便直接塞进 money_signal。"""


def _limit_component(ctx: EngineContext, playbook) -> tuple[float | None, dict]:
    """涨停结构分量：连板高度、1-炸板率、涨停家数的分段得分均值。"""
    parts: dict[str, float | None] = {}
    mc = to_int(ctx.metric("max_consecutive"))
    parts["max_consecutive"] = interp(playbook.points("max_consecutive"), mc)
    br = num(ctx.metric("broken_rate"))
    parts["broken_rate"] = interp(playbook.points("broken_rate"), br)
    luc = to_int(ctx.metric("limit_up_count"))
    parts["limit_up_count"] = interp(playbook.points("limit_up_count"), luc)
    usable = [v for v in parts.values() if v is not None]
    if not usable:
        return None, {"parts": parts, "raw": {"max_consecutive": mc, "broken_rate": br, "limit_up_count": luc}}
    return round(sum(usable) / len(usable), 2), {
        "parts": parts,
        "raw": {"max_consecutive": mc, "broken_rate": br, "limit_up_count": luc},
    }


def _main_component(ctx: EngineContext, playbook) -> tuple[float | None, dict, str | None]:
    """主力资金分量：只有拿到真分位/真全量口径才参与打分。

    板块净额 Top-N 合计是正偏的（只含净流入榜），拿它冒充全市场主力净额会让温度虚高，
    因此 `temperature_components.main.allow_sector_proxy` 默认为 false：
    该分量返回 None（权重按剩余项归一化），把 Top-N 合计留在 detail 里做参考。
    """
    net_sum = 0.0
    seen = 0
    for s in ctx.records("sector_flow"):
        v = num(s.get("net_amount"))
        if v is not None:
            net_sum += v
            seen += 1
    amount = num(ctx.metric("amount_total"))
    spec = playbook.temp_components.get("main") or {}
    detail = {"net_sum": round(net_sum, 2) if seen else None, "amount_total": amount,
              "sectors": seen, "caliber": "sector_top_n_sum"}
    if not seen or not amount:
        return None, detail, "板块主力净额或成交额缺失"
    ratio = net_sum / amount
    detail["ratio"] = round(ratio, 6)
    if not bool(spec.get("allow_sector_proxy", False)):
        return None, detail, str(spec.get("proxy_gap") or "全市场主力净额口径不可得")
    return interp(playbook.points("main_intraday_ratio"), ratio), detail, None


def _south_component(ctx: EngineContext, playbook) -> tuple[float | None, dict, str | None]:
    bn = num(ctx.metric("south_net_hkd_bn"))
    semantics = ctx.metric("south_semantics")
    spec = playbook.temp_components.get("south") or {}
    detail = {"south_net_hkd_bn": bn, "x_semantics": semantics}
    if bn is None:
        return None, detail, "南向净买入缺失"
    exclude = str(spec.get("exclude_when_semantics") or "")
    if exclude and str(semantics) == exclude:
        return None, detail, ("南向源字段语义存疑（dayNetAmtIn 收盘后等于额度阈值，"
                              "疑为额度使用量）→ 不进温度，仅作背景")
    return interp(playbook.points("south_intraday_bn"), bn), detail, None


def _margin_component(ctx: EngineContext, playbook) -> tuple[float | None, dict, str | None]:
    margin = next((r for r in ctx.records("margin") if r.get("flow_type") == "margin"), None)
    if not margin:
        margin = next((r for r in ctx.records("southbound") if r.get("flow_type") == "margin"), None)
    ratio = num((margin or {}).get("margin_buy_ratio"))
    if ratio is None:
        return None, {"margin_buy_ratio": None}, "两融未接入或当日无数据（T+1 口径）"
    return interp(playbook.points("margin_buy_ratio"), ratio), {"margin_buy_ratio": ratio}, None


def compute_temperature(ctx: EngineContext, *, cfg: Config | None = None) -> TemperatureResult:
    cfg = cfg or ctx.cfg
    playbook = get_playbook(cfg)
    weights = ((playbook.flow01.get("formula") or {}).get("weights") or {})
    history = HistoryStore(cfg)

    detail: dict[str, Any] = {}
    gaps: list[str] = []
    scores: dict[str, float | None] = {}

    main_score, main_detail, main_err = _main_component(ctx, playbook)
    p_main = history.percentile("main_net_yi", num(main_detail.get("net_sum", 0)) / 1e8) if history.ready else None
    scores["main"] = p_main if p_main is not None else main_score
    detail["main"] = {**main_detail, "percentile": p_main,
                      "source": "history" if p_main is not None else "cross_section_proxy"}
    if main_err:
        gaps.append(main_err)

    margin_score, margin_detail, margin_err = _margin_component(ctx, playbook)
    p_margin = history.percentile("margin_buy_ratio", num(margin_detail.get("margin_buy_ratio"))) if history.ready else None
    scores["margin"] = p_margin if p_margin is not None else margin_score
    detail["margin"] = {**margin_detail, "percentile": p_margin,
                        "source": "history" if p_margin is not None else ("cross_section_proxy" if margin_score is not None else None)}
    if margin_err:
        gaps.append(margin_err)

    south_score, south_detail, south_err = _south_component(ctx, playbook)
    p_south = history.percentile("south_net_hkd_bn", num(south_detail.get("south_net_hkd_bn"))) if history.ready else None
    scores["south"] = p_south if p_south is not None else south_score
    detail["south"] = {**south_detail, "percentile": p_south,
                       "source": "history" if p_south is not None else "cross_section_proxy"}
    if south_err:
        gaps.append(south_err)

    limit_score, limit_detail = _limit_component(ctx, playbook)
    p_limit = None
    if history.ready:
        ps = [history.percentile(k, num(limit_detail["raw"].get(k)))
              for k in ("max_consecutive", "broken_rate", "limit_up_count")]
        ps = [p for p in ps if p is not None]
        p_limit = round(sum(ps) / len(ps), 2) if ps else None
    scores["limit"] = p_limit if p_limit is not None else limit_score
    detail["limit"] = {**limit_detail, "percentile": p_limit,
                       "source": "history" if p_limit is not None else "cross_section_proxy"}

    available = [k for k, v in scores.items() if v is not None]
    w = normalize_weights(weights, available)
    temperature = round(sum(float(scores[k]) * wk for k, wk in w.items()), 2) if w else None
    state = playbook.state_of_temperature(temperature)
    state_spec = playbook.state_spec(state)
    used = len(available)
    total = len(weights) or len(scores)
    formula = playbook.flow01.get("formula") or {}
    min_comp = int(formula.get("min_components_for_position") or 2)
    low_conf = used < min_comp
    scope_labels = formula.get("component_scope_label") or {}
    scope_txt = "、".join(str(scope_labels.get(k) or k) for k in available) or "无"

    for k, v in scores.items():
        if v is None:
            gaps.append(f"temperature.{k} 分量缺失（权重已按剩余项归一化）")
    if not history.ready:
        gaps.append("温度分位：历史样本不足（需 ≥20 交易日，目标 250 日），当前用横截面代理")
    if low_conf:
        gaps.append(f"温度仅 {used}/{total} 个分量有效（{scope_txt}），"
                    f"按裁决不得据此给仓位建议，picks 上限压到 {formula.get('picks_cap_when_low_confidence', 3)}")

    return TemperatureResult({
        "temperature": temperature,
        "state": state,
        "state_label": {"attack": "进攻", "balanced": "均衡", "defense": "防守"}.get(state, state),
        "components": {k: (round(v, 2) if v is not None else None) for k, v in scores.items()},
        "components_used": used,
        "components_total": total,
        "components_scope": scope_txt,
        "low_confidence": low_conf,
        "low_confidence_label": str(formula.get("low_confidence_suffix") or "低置信") if low_conf else None,
        "weights_effective": w,
        "weights_normalized": bool(used and used < total),
        "weights_note": (f"原权重 {weights} 按有效分量归一化为 {w}" if used and used < total else "全分量有效，未做归一化"),
        "picks_cap": int(formula.get("picks_cap_when_low_confidence") or 3) if low_conf
        else int(state_spec.get("picks_max") or 3),
        "position_available": not low_conf,
        "position_unavailable_text": (str(formula.get("position_unavailable_template") or
                                          "仓位建议不可得：温度分量不足（{used}/{total}）")
                                      .format(used=used, total=total)) if low_conf else None,
        "detail": detail,
        "state_spec": state_spec,
        "x_percentile_source": "history" if history.ready else "cross_section_proxy",
        "x_history_rows": len(history.rows),
        "x_history_files": history.loaded_files,
        "gaps": gaps,
    })
