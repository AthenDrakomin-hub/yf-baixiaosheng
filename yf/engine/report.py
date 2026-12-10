"""report 实体的构造与 C1—C7 发布前校验（data-contract.md §7 / §7.1）。

引擎侧先把能自动修的修掉（裁剪 picks、补默认风险、剔除无板块的 sector），
修完再报 fail 的才是真的需要人工介入——这样 t7 的 template_check 看到的是「已自愈」的稿。
"""

from __future__ import annotations

import json

from typing import Any, Iterable, Mapping, Sequence

from ..config import Config, get_config
from ..util import dg, envelope as make_envelope, fill_missing_keys, iso_now, num, to_int
from .loader import get_disclaimer, get_playbook, get_scoring
from .metrics import get_metrics

__all__ = ["REPORT_FIELDS", "build_report", "scan_to_picks", "validate_report", "fix_report",
           "get_disclaimer_text"]

REPORT_FIELDS = (
    "report_id", "report_type", "version", "title", "subtitle", "conclusion", "key_points",
    "headline", "sectors", "picks", "risks", "money_signal", "watchlist", "data_gaps",
    "source_refs", "published_at", "disclaimer", "rendered",
)

_DISCLAIMER_CACHE: dict[str, str] = {}


def get_disclaimer_text(cfg: Config | None = None) -> str:
    """免责声明文本（C7 的事实来源）。懒加载，避免 import 时就读配置。"""
    key = str(getattr(cfg, "root", "default"))
    if key not in _DISCLAIMER_CACHE:
        _DISCLAIMER_CACHE[key] = str((get_disclaimer(cfg) or {}).get("text") or "").strip()
    return _DISCLAIMER_CACHE[key]


def build_report(
    *,
    ctx,
    zone: str,
    report_type: str,
    title: str,
    subtitle: str | None,
    conclusion: str,
    key_points: Sequence[str],
    headline: Sequence[Mapping[str, Any]] | None = None,
    sectors: Sequence[Mapping[str, Any]] | None = None,
    picks: Sequence[Mapping[str, Any]] | None = None,
    risks: Sequence[Mapping[str, Any]] | None = None,
    money_signal: Mapping[str, Any] | None = None,
    watchlist: Sequence[Mapping[str, Any]] | None = None,
    rendered: Mapping[str, Any] | None = None,
    temperature_gaps: Sequence[str] | None = None,
    version: int = 1,
) -> dict:
    """构造 entity=report 的契约信封（单条记录）。

    stale 传播（captain 裁决）：参与结论的任一输入 stale → 整份报告 stale=true，
    并显式列出 `x_inputs_stale` 与 `x_stale_ratio`；离线模式在 subtitle 前置
    「离线自检数据，不可对外」，避免离线稿被当生产稿分发给出去。
    """
    gaps = [dict(g) for g in (ctx.gaps or [])]
    for g in (temperature_gaps or []):
        gaps.append({"field": str(g), "reason": "情绪温度分量缺失，权重已按剩余项归一化",
                     "since": ctx.trade_date})

    consumed = [k for k in ctx.envelopes if ctx.envelopes.get(k)]
    inputs_stale = [k for k in consumed if bool(dg(ctx.env(k), "stale", default=False))]
    stale_ratio = round(len(inputs_stale) / len(consumed), 3) if consumed else 0.0
    report_stale = bool(inputs_stale) or bool(getattr(ctx, "offline", False))
    if inputs_stale:
        gaps.append({"field": "report.stale_inputs", "reason": f"输入 stale：{inputs_stale}",
                     "since": ctx.trade_date})
    if getattr(ctx, "offline", False):
        gaps.append({"field": "report.offline", "reason": "离线自检模式（fixture/last-good），不可对外分发",
                     "since": ctx.trade_date})

    sub = (subtitle or "").strip()
    if getattr(ctx, "offline", False):
        sub = ("离线自检数据，不可对外｜" + sub)[:40] if sub else "离线自检数据，不可对外"
    else:
        sub = sub[:40]

    # 指标口径（t22）：正文用到哪些派生指标，就只列哪些定义；缺定义的进 x_undefined_metrics
    metrics = get_metrics(ctx.cfg)
    body_text = " ".join([str(title or ""), str(subtitle or ""), str(conclusion or "")]
                         + [str(x) for x in (key_points or [])]
                         + [str(x) for x in (risks or [])]
                         + [json.dumps(x, ensure_ascii=False) for x in (picks or [])[:5]])
    metrics_used = metrics.used_in(body_text)
    metrics_block = metrics.block(metrics_used)
    undefined = metrics.check(body_text, [str(x) for x in metrics_used])

    rec = fill_missing_keys({
        "report_id": f"{zone}-{report_type}-{ctx.trade_date.replace('-', '')}",
        "report_type": report_type,
        "version": int(version),
        "title": title[:24],
        "subtitle": sub or None,
        "conclusion": conclusion[:120],
        "key_points": list(key_points)[:5],
        "headline": list(headline or [])[:6],
        "sectors": list(sectors or [])[:3],
        "picks": list(picks or [])[:5],
        "risks": list(risks or []),
        "money_signal": dict(money_signal or {}),
        "watchlist": list(watchlist or [])[:8],
        "data_gaps": gaps,
        "source_refs": ctx.source_refs(),
        "published_at": iso_now(),
        "disclaimer": get_disclaimer_text(ctx.cfg),
        "rendered": dict(rendered or {}),
        "stale": report_stale,
        "x_inputs_stale": inputs_stale,
        "x_stale_ratio": stale_ratio,
        "x_consumed_kinds": consumed,
        "x_offline": bool(getattr(ctx, "offline", False)),
        "x_metrics_used": metrics_used,
        "x_metrics_version": metrics.version,
        "x_metrics_block": metrics_block,
        "x_undefined_metrics": undefined,
    }, REPORT_FIELDS + ("stale", "x_inputs_stale", "x_stale_ratio", "x_consumed_kinds", "x_offline",
                        "x_metrics_used", "x_metrics_version", "x_metrics_block", "x_undefined_metrics"))
    env = make_envelope(
        entity="report", zone=zone, trade_date=ctx.trade_date, records=[rec],
        source={"name": "engine", "endpoint": "", "fallback_used": False,
                "http_status": None, "latency_ms": None},
        data_as_of=dg(ctx.env("quote"), "data_as_of") or iso_now(),
        stale=report_stale,
        extra={"x_engine": report_type, "x_offline": bool(getattr(ctx, "offline", False)),
               "x_inputs_stale": inputs_stale, "x_stale_ratio": stale_ratio},
    )
    return env


def _temp_gaps(ctx) -> list[tuple[str, str]]:
    """兼容旧调用：温度缺口现在由 build_report(temperature_gaps=...) 显式传入。"""
    return [(g, "情绪温度分量缺失，权重已按剩余项归一化") for g in (getattr(ctx, "_temperature_gaps", None) or [])]


# --------------------------------------------------------------------------- picks


def scan_to_picks(
    scan_rows: Sequence[Mapping[str, Any]],
    *,
    ctx,
    max_picks: int,
    state: str,
    cfg: Config | None = None,
) -> list[dict]:
    """把 scan 记录转成契约 picks[]（含 entry_zone / invalid_conditions / risk_tags）。"""
    cfg = cfg or ctx.cfg
    scoring = get_scoring(cfg)
    out_cfg = scoring.output or {}
    zone_cfg = out_cfg.get("entry_zone") or {}
    low_pct = float(zone_cfg.get("low_pct", -3.0))
    high_pct = float(zone_cfg.get("high_pct", 2.5))
    horizon = str(out_cfg.get("horizon_default") or "T+3")
    spec = get_playbook(cfg).state_spec(state)
    forbid = set(spec.get("forbid_tags") or [])

    picks: list[dict] = []
    for row in scan_rows:
        if len(picks) >= max_picks:
            break
        tags = list(row.get("risk_tags") or [])
        if forbid & set(tags):
            continue
        price = num(row.get("price"))
        if price is None:
            continue
        low = round(price * (1 + low_pct / 100), 2)
        high = round(price * (1 + high_pct / 100), 2)
        score = num(row.get("score")) or 0.0
        # confidence：综合分线性映射到 0.35—0.85，再按情绪档位 ±0.05
        conf = 0.35 + (min(100.0, score) / 100.0) * 0.5
        conf += {"attack": 0.05, "balanced": 0.0, "defense": -0.05}.get(state, 0.0)
        invalids = [
            f"所属板块当日涨停家数少于 2 家则放弃（当前 {(row.get('sector') or {}).get('limit_up_count')} 家）",
            "次日高开超过 7% 则放弃",
            f"跌破 {low} 元（区间下沿）则止损",
        ]
        picks.append({
            "code": str(row.get("code")),
            "name": row.get("name"),
            "reason": str(row.get("reason") or "")[:120],
            "entry_zone": {"low": low, "high": high},
            "invalid_conditions": invalids,
            "risk_tags": tags or [],
            "horizon": horizon,
            "confidence": round(max(0.2, min(0.9, conf)), 2),
            "x_score": score,
            "x_components": row.get("components"),
            "x_seal_ratio": num(row.get("seal_ratio")),
            "x_vol_ratio": num(row.get("vol_ratio")),
            "x_consecutive": to_int(row.get("consecutive_days")),
        })
    return picks


# --------------------------------------------------------------------------- 校验


def validate_report(rec: Mapping[str, Any], ctx, *, cfg: Config | None = None) -> dict:
    """C1—C7 逐条校验。返回 {ok, checks:[{id, level, message, auto_fixable}]}。"""
    cfg = cfg or ctx.cfg
    checks: list[dict] = []

    def add(cid: str, level: str, msg: str, fix: str | None = None) -> None:
        checks.append({"id": cid, "level": level, "message": msg, "auto_fixable": fix})

    # C1 picks 必须在当日（或上一交易日）行情快照里存在
    for p in (rec.get("picks") or []):
        code = str(p.get("code") or "")
        if code and code not in ctx.quote_by_code and code not in ctx.pool_by_code:
            add("C1", "error", f"picks 中的 {code} 不在行情快照/涨停池内")
    # C2 sectors[].code 必须存在于 fund_flow（scope=sector）
    for s in (rec.get("sectors") or []):
        code = str(s.get("code") or "")
        if code and code not in ctx.sector_by_code:
            add("C2", "error", f"sectors 中的 {s.get('name')}（{code}）不在板块资金字典内")
    # C3 conclusion 提到的板块必须出现在 sectors[].name 里
    names = [str(s.get("name")) for s in (rec.get("sectors") or []) if s.get("name")]
    concl = str(rec.get("conclusion") or "")
    if names and not any(n and n in concl for n in names):
        add("C3", "error", "conclusion 未提及任何 sectors[].name，板块与结论不一致")
    # C4 防守档：picks ≤2 且不得含高位连板
    ms = rec.get("money_signal") or {}
    if str(ms.get("state")) == "defense":
        picks = rec.get("picks") or []
        if len(picks) > 2:
            add("C4", "error", f"防守档 picks={len(picks)} > 2", "trim_picks")
        if any("高位连板" in (p.get("risk_tags") or []) for p in picks):
            add("C4", "error", "防守档出现「高位连板」标的", "drop_high_board")
    # C5 数据穿越：source_refs.data_as_of 不得晚于 published_at
    pub = str(rec.get("published_at") or "")
    for ref in (rec.get("source_refs") or []):
        dao = str(ref.get("data_as_of") or "")
        if dao and pub and dao > pub:
            add("C5", "error", f"{ref.get('entity')} 的 data_as_of {dao} 晚于 published_at {pub}")
    # C6 risks 至少 1 条 high
    risks = rec.get("risks") or []
    if not any(str(r.get("level")) == "high" for r in risks):
        add("C6", "error", "risks 缺少 level=high", "add_default_risk")
    if len(risks) < 2:
        add("C6", "warn", f"risks 仅 {len(risks)} 条（契约要求 ≥2）", "add_default_risk")
    # C7 disclaimer 与配置逐字符一致
    want = get_disclaimer_text(cfg)
    got = str(rec.get("disclaimer") or "")
    if want and got != want:
        add("C7", "error", "disclaimer 与模板文本不一致", "reset_disclaimer")

    errors = [c for c in checks if c["level"] == "error"]
    return {"ok": not errors, "checks": checks, "errors": len(errors)}


def fix_report(rec: dict, ctx, *, cfg: Config | None = None) -> dict:
    """自动修复可修项，返回修复后的记录（原地修改 + 记录修复动作）。"""
    cfg = cfg or ctx.cfg
    actions: list[str] = []
    ms = rec.get("money_signal") or {}
    if str(ms.get("state")) == "defense":
        picks = list(rec.get("picks") or [])
        kept = [p for p in picks if "高位连板" not in (p.get("risk_tags") or [])]
        if len(kept) != len(picks):
            actions.append(f"C4: 剔除高位连板 {len(picks) - len(kept)} 只")
        if len(kept) > 2:
            actions.append(f"C4: picks 由 {len(kept)} 裁到 2")
            kept = kept[:2]
        rec["picks"] = kept
    # C2/C1：剔除不存在的板块与标的
    sectors = [s for s in (rec.get("sectors") or [])
               if not s.get("code") or str(s.get("code")) in ctx.sector_by_code]
    if len(sectors) != len(rec.get("sectors") or []):
        actions.append("C2: 剔除不在板块资金字典内的板块")
    rec["sectors"] = sectors
    picks = [p for p in (rec.get("picks") or [])
             if not p.get("code") or str(p.get("code")) in ctx.quote_by_code or str(p.get("code")) in ctx.pool_by_code]
    if len(picks) != len(rec.get("picks") or []):
        actions.append("C1: 剔除不在行情快照内的标的")
    rec["picks"] = picks
    # C6：补默认风险
    risks = list(rec.get("risks") or [])
    if not any(str(r.get("level")) == "high" for r in risks):
        risks.insert(0, {"level": "high", "type": "liquidity",
                         "text": "市场系统性风险：极端行情下板块与个股的阿尔法会被系统性风险覆盖"})
        actions.append("C6: 补默认 high 风险")
    if len(risks) < 2:
        risks.append({"level": "medium", "type": "liquidity",
                      "text": "成交额与涨停家数同步走弱时，个股逻辑会失效"})
        actions.append("C6: 补足 risks 到 2 条")
    rec["risks"] = risks
    # C7：恢复免责
    want = get_disclaimer_text(cfg)
    if want and rec.get("disclaimer") != want:
        rec["disclaimer"] = want
        actions.append("C7: 恢复固定免责声明")
    rec["x_fix_actions"] = actions
    return rec
