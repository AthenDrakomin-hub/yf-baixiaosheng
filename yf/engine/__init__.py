"""投研引擎（t5）：输入 yf.collectors 的信封，输出契约 report / 扩展 scan·linkage。

    from yf.engine import run_stage, build_context
    ctx = build_context("2026-12-09", offline=True)
    env = run_stage("premarket", ctx)          # -> contract report envelope

五个 stage：premarket / scan / midday / evening / linkage。
所有阈值来自 config/rules/{scoring,playbook}.yaml，Python 里不写死数字。
"""

from __future__ import annotations

from typing import Any

from ..config import get_config
from .context import EngineContext, build_context
from .evening import build_evening
from .linkage import build_linkage
from .midday import build_midday
from .premarket import build_premarket, link_state_of, mainline_sectors
from .report import get_disclaimer_text, validate_report
from .scanner import scan, scan_records
from .temperature import compute_temperature

__all__ = [
    "STAGES", "build_context", "run_stage", "run_all", "EngineContext",
    "compute_temperature", "scan", "scan_records", "build_premarket", "build_midday",
    "build_evening", "build_linkage", "mainline_sectors", "link_state_of",
    "validate_report", "get_disclaimer_text",
]

STAGES = ("premarket", "scan", "midday", "evening", "linkage")


def run_stage(stage: str, ctx: EngineContext, *, version: int = 1, cfg=None) -> dict:
    """跑单个 stage，返回信封（report 实体或扩展实体）。"""
    cfg = cfg or ctx.cfg
    if stage == "premarket":
        return build_premarket(ctx, cfg=cfg, version=version)
    if stage == "scan":
        temp = compute_temperature(ctx, cfg=cfg)
        return scan(ctx, top_n=None, state=str(temp.get("state") or "balanced"), cfg=cfg)
    if stage == "midday":
        return build_midday(ctx, cfg=cfg, version=version)
    if stage == "evening":
        return build_evening(ctx, cfg=cfg, version=version)
    if stage == "linkage":
        return build_linkage(ctx, cfg=cfg)
    raise KeyError(f"unknown stage '{stage}', available: {STAGES}")


def run_all(
    trade_date: str | None = None,
    *,
    offline: bool | None = None,
    cfg=None,
    stages: tuple[str, ...] = STAGES,
    client=None,
) -> dict[str, dict]:
    """一次装载上下文，跑多个 stage（同一份 ctx，保证口径一致与可复现）。"""
    cfg = cfg or get_config()
    ctx = build_context(trade_date, cfg=cfg, offline=offline, client=client)
    out: dict[str, dict] = {"_context": ctx.as_dict()}
    for st in stages:
        out[st] = run_stage(st, ctx, cfg=cfg)
    return out
