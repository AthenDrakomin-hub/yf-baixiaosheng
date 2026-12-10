"""引擎规则装载与数学工具：分段线性插值、分位数、权重归一化。

设计约束（t5 验收）：**Python 里不写死任何阈值**。所有数字来自
config/rules/{scoring,playbook}.yaml 与 config/legal/disclaimer.yaml。
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from ..config import Config, get_config
from ..util import num

__all__ = ["KindInterp", "ScoringRules", "PlaybookRules", "get_scoring", "get_playbook",
           "get_disclaimer", "percentile", "weighted_mean", "normalize_weights"]


# --------------------------------------------------------------------------- 数学


def interp(points: Sequence[Sequence[float]], x: float | None) -> float | None:
    """分段线性插值：points=[[x1,y1],...]（x 升序）。超两端取端点，不外推。"""
    if x is None:
        return None
    pts = [(float(p[0]), float(p[1])) for p in points if len(p) >= 2]
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_left(xs, x)
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    if x1 == x0:
        return y1
    ratio = (float(x) - x0) / (x1 - x0)
    return round(y0 + (y1 - y0) * ratio, 4)


def percentile(value: float | None, series: Iterable[float]) -> float | None:
    """value 在 series 中的分位数（0—100）。series 少于 20 个点返回 None（样本不足不下结论）。"""
    if value is None:
        return None
    vals = sorted(float(v) for v in series if v is not None)
    if len(vals) < 20:
        return None
    below = bisect.bisect_right(vals, float(value))
    return round(below / len(vals) * 100, 2)


def normalize_weights(weights: Mapping[str, float], available: Iterable[str]) -> dict[str, float]:
    """缺失分量的权重按剩余项归一化（契约 FLOW-01 missing_policy）。"""
    avail = set(available)
    kept = {k: float(v) for k, v in weights.items() if k in avail and float(v) > 0}
    total = sum(kept.values())
    if total <= 0:
        return {}
    return {k: round(v / total, 6) for k, v in kept.items()}


def weighted_mean(pairs: Iterable[tuple[float | None, float]]) -> float | None:
    """[(value, weight)] → 加权平均；全 None 返回 None。"""
    used = [(float(v), float(w)) for v, w in pairs if v is not None and w > 0]
    if not used:
        return None
    tw = sum(w for _, w in used)
    return round(sum(v * w for v, w in used) / tw, 4) if tw else None


def linear_scale(value: float | None, points: Sequence[Sequence[float]]) -> float | None:
    return interp(points, value)


@dataclass(frozen=True)
class KindInterp:
    points: Sequence[Sequence[float]]

    def score(self, x: float | None) -> float | None:
        return interp(self.points, x)


# --------------------------------------------------------------------------- 规则对象


class ScoringRules:
    """scoring.yaml 的只读视图。"""

    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()
        self.raw = self.cfg.rules("scoring") or {}
        self.version = int(self.raw.get("version", 1))
        self.weights: dict[str, float] = {k: float(v) for k, v in (self.raw.get("weights") or {}).items()}
        self.components: dict[str, dict] = dict(self.raw.get("components") or {})
        self.exclude: dict[str, Any] = dict(self.raw.get("exclude") or {})
        self.risk_tags: dict[str, dict] = dict(self.raw.get("risk_tags") or {})
        self.output: dict[str, Any] = dict(self.raw.get("output") or {})
        self.derived: dict[str, Any] = dict(self.raw.get("derived") or {})
        self.score_max = float(self.raw.get("score_max", 100))

    def component_score(self, name: str, metric_value: float | None) -> float | None:
        spec = self.components.get(name) or {}
        pts = spec.get("points") or []
        return interp(pts, metric_value)

    def combined(self, component_scores: Mapping[str, float | None]) -> tuple[float, dict, list[str]]:
        """按权重合成综合分。缺失分量按剩余权重归一化，返回 (score, 分项, 缺失项)。"""
        available = [k for k, v in component_scores.items() if v is not None and k in self.weights]
        missing = [k for k in self.weights if k not in available]
        w = normalize_weights(self.weights, available)
        total = sum(float(component_scores[k]) * wk for k, wk in w.items())
        return round(total, 2), dict(component_scores), missing


class PlaybookRules:
    """playbook.yaml 的只读视图 + 便捷查询。"""

    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()
        self.raw = self.cfg.rules("playbook") or {}
        self.version = int(self.raw.get("version", 1))
        self.rules: list[dict] = list(self.raw.get("rules") or [])
        self.by_id = {str(r.get("rule_id")): r for r in self.rules}
        self.transmission = dict(self.raw.get("transmission_grade") or {})
        self.link_states = dict(self.raw.get("link_states") or {})
        self.temp_points = dict(self.raw.get("temperature_points") or {})
        self.breadth = dict(self.raw.get("breadth") or {})
        self.temp_components = dict(self.raw.get("temperature_components") or {})
        self.flow01 = self.by_id.get("FLOW-01") or {}
        self.flow02 = self.by_id.get("FLOW-02") or {}
        self.flow03 = self.by_id.get("FLOW-03") or {}
        self.flow04 = self.by_id.get("FLOW-04") or {}

    def rules_for(self, stage: str) -> list[dict]:
        return [r for r in self.rules if stage in (r.get("consumes") or [])]

    def points(self, key: str) -> Sequence[Sequence[float]]:
        return self.temp_points.get(key) or []

    def state_of_temperature(self, temperature: float | None) -> str:
        states = ((self.flow01.get("formula") or {}).get("states") or {})
        if temperature is None:
            return "balanced"
        for name in ("attack", "balanced", "defense"):
            spec = states.get(name) or {}
            gte, lt = spec.get("temperature_gte"), spec.get("temperature_lt")
            if gte is not None and temperature >= float(gte) and (lt is None or temperature < float(lt)):
                return name
        return "balanced"

    def state_spec(self, state: str) -> dict:
        return ((self.flow01.get("formula") or {}).get("states") or {}).get(state) or {}


def get_disclaimer(cfg: Config | None = None) -> dict:
    """免责声明（config/legal/disclaimer.yaml）。

    必须与 ops 的 compliance_lint DISCLAIMERS 逐字符一致（C7 / R-D01），
    所以这里读 legal/ 而不是 rules/，避免被当业务阈值改动。
    """
    cfg = cfg or get_config()
    data = cfg.legal("disclaimer")
    if not data:
        data = cfg.rules("disclaimer")      # 兼容旧位置
    return data or {}


_SCORING: ScoringRules | None = None
_PLAYBOOK: PlaybookRules | None = None


def get_scoring(cfg: Config | None = None) -> ScoringRules:
    global _SCORING
    if _SCORING is None or (cfg is not None and _SCORING.cfg is not cfg):
        _SCORING = ScoringRules(cfg)
    return _SCORING


def get_playbook(cfg: Config | None = None) -> PlaybookRules:
    global _PLAYBOOK
    if _PLAYBOOK is None or (cfg is not None and _PLAYBOOK.cfg is not cfg):
        _PLAYBOOK = PlaybookRules(cfg)
    return _PLAYBOOK
