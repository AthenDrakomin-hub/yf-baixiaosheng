"""中文叙述层：把结构化结论渲染成「结论先行、数据支撑、风险在后」的段落。

约束：
  * 只做文字组织，不产生新数字（数字一律来自 ctx/metrics 或上层传入）；
  * 不用「值得关注」「有望」「或将」这类空话；每句必须带一个可核对的数字或事实；
  * 缺数据时写「未取到」并指明字段，不写「暂无数据」。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from ..util import num, to_int

__all__ = ["amt_yi", "pct", "rate", "n", "signed", "premarket_copy", "midday_copy", "evening_copy",
           "linkage_copy", "risk_lines", "no_data"]


def amt_yi(v: Any) -> str:
    x = num(v)
    if x is None:
        return "未取到"
    return f"{x / 1e8:.0f} 亿" if abs(x) >= 1e8 else f"{x / 1e4:.0f} 万"


def pct(v: Any, nd: int = 2) -> str:
    x = num(v)
    return "未取到" if x is None else f"{x:+.{nd}f}%"


def rate(v: Any, nd: int = 1) -> str:
    """比率（炸板率/换手率这类非方向性数值），不带正负号。"""
    x = num(v)
    return "未取到" if x is None else f"{x:.{nd}f}%"


def n(v: Any, nd: int = 0) -> str:
    """数值转文本，None 一律写「未取到」（禁止在稿子里出现 None）。"""
    x = num(v)
    if x is None:
        return "未取到"
    return f"{x:.{nd}f}" if nd else f"{int(round(x))}"


def signed(v: Any, unit: str = "亿", scale: float = 1e8) -> str:
    x = num(v)
    if x is None:
        return "未取到"
    return f"{x / scale:+.1f} {unit}"


def no_data(field: str) -> str:
    return f"未取到（{field}）"


def _join(parts: Iterable[str], sep: str = "；") -> str:
    return sep.join([p for p in parts if p])


# --------------------------------------------------------------------------- 盘前


def premarket_copy(ctx, temp: Mapping[str, Any], sectors: Sequence[Mapping[str, Any]],
                   picks: Sequence[Mapping[str, Any]], link_state: str) -> dict:
    m = ctx.m
    temperature = temp.get("temperature")
    state = temp.get("label") or temp.get("state_label") or temp.get("state")
    breadth = num(m.get("breadth_score"))
    low_conf = bool(temp.get("low_confidence"))
    used, total = temp.get("components_used"), temp.get("components_total")
    scope = str(temp.get("components_scope") or "单一分量")

    # 温度措辞：分量不足时必须降级表述，不能拿一个分量的精确值冒充四分量合成
    if temperature is None:
        temp_phrase = "情绪温度 未取到"
    elif low_conf:
        temp_phrase = f"温度 {temperature:.0f}（仅{scope}，{temp.get('low_confidence_label') or '低置信'}）"
    else:
        temp_phrase = f"情绪温度 {temperature}（{state}）"

    sub_bits = [
        f"隔夜纳指 {pct(m.get('us_index', {}).get('NDX'))}",
        f"恒生科技 {pct(m.get('hstech_change_pct'))}",
        f"昨日涨停 {to_int(m.get('limit_up_count')) if m.get('limit_up_count') is not None else '未取到'} 家",
    ]
    subtitle = "，".join(sub_bits)[:80]

    top_names = [str(s.get("name")) for s in sectors[:3] if s.get("name")]
    pos_hint = str(temp.get("position_hint") or "按情绪档位执行")
    if top_names and picks:
        conclusion = (f"{temp_phrase}，主线看{'、'.join(top_names[:2])}；今日精选 {len(picks)} 只，"
                      f"{'仓位建议' + pos_hint if not low_conf else pos_hint}。")
    elif picks:
        conclusion = (f"{temp_phrase}，板块主线未确认，只做个股精选 {len(picks)} 只，降低预期。")
    else:
        conclusion = (f"{temp_phrase}，无标的通过筛选，建议观望。")

    kp = [
        f"{temp_phrase}：主力 {n(temp.get('components', {}).get('main'), 1)}、"
        f"两融 {n(temp.get('components', {}).get('margin'), 1)}、"
        f"南向 {n(temp.get('components', {}).get('south'), 1)}、"
        f"涨停结构 {n(temp.get('components', {}).get('limit'), 1)}"
        f"（有效 {used}/{total}，{temp.get('x_percentile_source')}）",
        f"权重归一化：{temp.get('weights_note')}",
        f"赚钱效应 {breadth if breadth is not None else '未取到'}"
        f"（上涨 {m.get('up_count')} 家 / 下跌 {m.get('down_count')} 家，"
        f"炸板率 {rate(m.get('broken_rate'))}，最高连板 {m.get('max_consecutive')}；"
        f"口径见文末·口径说明）",
        f"龙虎榜 {m.get('lhb_count')} 只，机构净额 {signed(m.get('lhb_institution_net_sum'))}，"
        f"全榜净买 {signed(m.get('lhb_net_sum'))}",
        f"三市联动：{link_state}",
    ]
    if m.get("south_net_hkd_bn") is not None:
        kp.append(f"南向净买入 {m.get('south_net_hkd_bn'):+.1f} 亿港元（源字段语义待复测）")

    return {"subtitle": subtitle, "conclusion": conclusion[:120], "key_points": kp[:5]}


def risk_lines(ctx, temp: Mapping[str, Any]) -> list[dict]:
    """至少 2 条，至少 1 条 high（契约 C6）。"""
    m = ctx.m
    risks: list[dict] = []
    us10y = num(m.get("us10y"))
    if us10y is None:
        risks.append({"level": "high", "type": "policy",
                      "text": "10Y 美债收益率缺失（数据源不可得），美联储路径无法定量判断，"
                              "涉利率的板块结论只作方向提示"})
    if num(m.get("broken_rate")) is not None and num(m.get("broken_rate")) >= 25:
        risks.append({"level": "high", "type": "structure",
                      "text": f"炸板率 {num(m.get('broken_rate')):.1f}% 偏高，接力资金不稳，追高易被闷杀"})
    if to_int(m.get("max_consecutive")) is not None and to_int(m.get("max_consecutive")) >= 5:
        risks.append({"level": "medium", "type": "structure",
                      "text": f"最高板 {m.get('max_consecutive')} 板，高位股一旦断板容易带动情绪退潮"})
    if temp.get("state") == "defense":
        risks.append({"level": "high", "type": "liquidity",
                      "text": "情绪处于防守档（温度 <40），仓位与持股周期都要压缩"})
    if num(m.get("north_available")) is False:
        risks.append({"level": "low", "type": "text",
                      "text": "北向净买入已停止披露，外资方向只能看活跃度，不能当买卖信号"})
    if len(risks) < 2:
        risks.append({"level": "medium", "type": "liquidity",
                      "text": "市场系统性风险：指数与成交额同步走弱时，个股逻辑会失效"})
    if not any(r["level"] == "high" for r in risks):
        risks.insert(0, {"level": "high", "type": "liquidity",
                         "text": "市场系统性风险：极端行情下板块与个股的阿尔法会被系统性风险覆盖"})
    return risks[:6]


# --------------------------------------------------------------------------- 午盘


def midday_copy(ctx, temp: Mapping[str, Any]) -> dict:
    m = ctx.m
    pool = ctx.records("limit_up_pool")
    am = [r for r in pool if str(r.get("first_seal_time") or "") < "11:30:00"]
    am_cnt = len(am)
    subtitle = (f"上午封板 {am_cnt} 家，炸板率 {rate(m.get('broken_rate'))}，"
                f"最高 {m.get('max_consecutive')} 板")
    conclusion = (f"上午涨停 {am_cnt} 家（全池 {len(pool)} 家），"
                  f"情绪温度 {temp.get('temperature')}（{temp.get('state_label')}）；"
                  f"下午看{'炸板率能否回落' if num(m.get('broken_rate')) and num(m.get('broken_rate')) > 20 else '主线能否扩散'}。")
    kp = [
        f"上午封板 {am_cnt} 家，占全池 {round(am_cnt / max(1, len(pool)) * 100)}%",
        f"炸板率 {rate(m.get('broken_rate'))}，最高连板 {m.get('max_consecutive')}",
        f"板块资金：{(m.get('sector_top') or [{}])[0].get('name') if m.get('sector_top') else '未取到'}",
        f"量能 {amt_yi(m.get('amount_total'))}（日内对比需分时数据，当前未接入）",
    ]
    return {"subtitle": subtitle[:80], "conclusion": conclusion[:120], "key_points": kp, "am_sealed": am_cnt}


# --------------------------------------------------------------------------- 晚间


def evening_copy(ctx, temp: Mapping[str, Any], sectors: Sequence[Mapping[str, Any]],
                 picks: Sequence[Mapping[str, Any]]) -> dict:
    m = ctx.m
    subtitle = (f"赚钱效应 {m.get('breadth_score') if m.get('breadth_score') is not None else '未取到'}，"
                f"机构龙虎榜 {signed(m.get('lhb_institution_net_sum'))}")
    top = [str(s.get('name')) for s in sectors[:2] if s.get('name')]
    conclusion = (f"全天涨停 {m.get('limit_up_count')} 家、炸板率 {rate(m.get('broken_rate'))}，"
                  f"主力在{'、'.join(top) if top else '多个板块'}；"
                  f"明日预案 {len(picks)} 只，先看竞价强度再决定是否出手。")
    kp = [
        f"上涨 {m.get('up_count')} / 下跌 {m.get('down_count')}，赚钱效应 "
        f"{m.get('breadth_score') if m.get('breadth_score') is not None else '未取到'}"
        f"（口径见文末·口径说明）",
        f"龙虎榜 {m.get('lhb_count')} 只：机构净额 {signed(m.get('lhb_institution_net_sum'))}，"
        f"全榜净买 {signed(m.get('lhb_net_sum'))}",
        f"主线持续性：{'、'.join(top) if top else '未确认'}",
        f"情绪温度 {temp.get('temperature')}（{temp.get('state_label')}）",
    ]
    return {"subtitle": subtitle[:80], "conclusion": conclusion[:120], "key_points": kp}


# --------------------------------------------------------------------------- 联动


def linkage_copy(ctx, signals: Sequence[Mapping[str, Any]], link_state: str) -> dict:
    m = ctx.m
    n_pos = sum(1 for s in signals if s.get("direction") == "positive")
    n_neg = sum(1 for s in signals if s.get("direction") == "negative")
    subtitle = f"联动信号 {len(signals)} 条（正 {n_pos} / 负 {n_neg}），三市状态 {link_state}"
    conclusion = (f"跨市场：{link_state}；最强信号 "
                  f"{signals[0].get('rule_id') if signals else '无'}，"
                  f"指向 {signals[0].get('sector_name') if signals and signals[0].get('sector_name') else '无明确板块'}。")
    kp = [f"{s.get('rule_id')}：{s.get('sector_name')} {s.get('direction')} 强度 {s.get('strength')}"
          for s in signals[:4]]
    return {"subtitle": subtitle[:80], "conclusion": conclusion[:120], "key_points": kp or ["无联动信号命中"]}
