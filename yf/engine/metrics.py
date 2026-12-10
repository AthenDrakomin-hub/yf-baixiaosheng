# -*- coding: utf-8 -*-
r"""指标口径字典的运行时（T22）：精度、定义块、一致性自检。

三件事，全部由 `config/rules/metrics.yaml` 驱动，代码里**不留任何阈值或小数位**：

1. `Metrics.fmt(name, value)` —— 按 `display_precision` 渲染，报告内同一指标只有一种小数位；
2. `Metrics.block(names)` —— 生成 `## 口径说明` 小节，逐条 `指标名 = 公式（样本；窗口；单位）`；
   格式刻意对齐 `scripts/compliance_lint.py::collect_definitions` 的正则
   `([\u4e00-\u9fa5A-Za-z]{2,10})\s*[=＝]\s*[^。\n]{2,40}?(?:%|×\s*100)`，
   这样 N02（无口径百分比断言）才能把「引用了自己定义的口径」判为豁免而不是漏网；
3. `Metrics.check(text, defined)` —— 正文里出现但定义块里没有的指标名 → `x_undefined_metrics`。

自检开关：环境变量 `YF_METRICS_DROP=炸板率,封板率` 可在不改代码的前提下**故意漏掉定义**，
用于验证一致性自检真的会报警（t22 验收 C），生产运行不要设置。
"""

from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping, Sequence

from ..config import Config, get_config
from ..util import dg, num

__all__ = ["Metrics", "get_metrics", "reset_metrics", "SECTION_TITLE"]

SECTION_TITLE = "口径说明"
_DROP_ENV = "YF_METRICS_DROP"
# 正文里指标名的匹配边界：中文名后紧跟数字才算「引用了一个数」
_NUM = r"([-+]?\d+(?:\.\d+)?)"

UNITS = ("%", "分", "倍", "家", "天", "亿元", "亿港元", "0-1")


class Metrics:
    """指标字典。`cfg.rules("metrics")` 是唯一数据源。"""

    def __init__(self, data: Mapping[str, Any], *, cfg: Config | None = None):
        self.cfg = cfg
        self.data = dict(data or {})
        self.version = str(self.data.get("version") or "")
        self.items: list[dict] = [dict(m) for m in (self.data.get("metrics") or [])]
        self.by_name: dict[str, dict] = {}
        self.by_key: dict[str, dict] = {}
        for m in self.items:
            if m.get("name"):
                self.by_name[str(m["name"])] = m
            if m.get("key"):
                self.by_key[str(m["key"])] = m
        self.policy = dict(self.data.get("precision_policy") or {})
        self.drop: set[str] = {
            s.strip() for s in str(os.environ.get(_DROP_ENV) or "").split(",") if s.strip()
        }

    # -- 查询 ---------------------------------------------------------------
    def get(self, name_or_key: str) -> dict | None:
        return self.by_name.get(name_or_key) or self.by_key.get(name_or_key)

    def names(self) -> list[str]:
        return [str(m["name"]) for m in self.items if m.get("name")]

    def precision(self, name_or_key: str, default: int | None = None) -> int:
        m = self.get(name_or_key)
        if m and m.get("display_precision") is not None:
            return int(m["display_precision"])
        unit = (m or {}).get("unit")
        if unit == "%":
            return int(self.policy.get("percent", default if default is not None else 1))
        if unit in ("家", "天"):
            return int(self.policy.get("count", default if default is not None else 0))
        if unit == "分":
            return int(self.policy.get("score", default if default is not None else 2))
        return int(self.policy.get("default", default if default is not None else 2))

    # -- 渲染 ---------------------------------------------------------------
    def fmt(self, name_or_key: str, value: Any, *, with_unit: bool = True,
            signed: bool = False) -> str:
        v = num(value)
        if v is None:
            return "未取到"
        p = self.precision(name_or_key)
        s = f"{v:+.{p}f}" if signed else f"{v:.{p}f}"
        m = self.get(name_or_key) or {}
        unit = str(m.get("unit") or "")
        if with_unit and unit and unit != "0-1":
            s += unit
        return s

    def definition_line(self, name_or_key: str, *, weights: Mapping[str, Any] | None = None) -> str:
        """一行定义：`指标名 = 公式（样本：…；窗口：…；单位：…，保留 N 位）`。

        公式里若已带「（样本：/窗口：/单位：…）」说明，先剥掉再接统一尾巴，
        避免出现两个括号、也保证 `%` 只出现在一处。
        """
        m = self.get(name_or_key)
        if not m:
            return ""
        formula = str(m.get("formula") or "").strip()
        if weights and "{" in formula:
            try:
                formula = formula.format(**{k.replace(" ", "_"): v for k, v in weights.items()})
            except (KeyError, IndexError, ValueError):
                pass
        formula = re.sub(r"（[^（）]*?(?:样本|窗口|单位)[^（）]*）\s*$", "", formula).strip()
        unit = str(m.get("unit") or "")
        p = self.precision(name_or_key)
        prec = "取整" if p == 0 else f"保留 {p} 位"
        # 非百分比指标：公式后立刻标「不折算为 %」。除了诚实，还为了让 lint 的脚注正则
        # （`= …(?:%|× 100)`，中段 ≤40 字）能定位到这条定义 —— 否则这些指标永远无法被豁免。
        marker = "" if unit == "%" else "（不折算为 %）"
        return (f"{m['name']} = {formula}{marker}（样本：{m.get('sample_scope') or '—'}；"
                f"窗口：{m.get('window') or '—'}；单位：{unit or '—'}，{prec}）")

    def block(self, names: Sequence[str], *, weights: Mapping[str, Any] | None = None,
              title_level: str = "##") -> list[str]:
        """生成口径说明小节（返回行列表）。`names` 只放该份报告实际用到的指标。"""
        dropped = self.drop
        picked: list[dict] = []
        for n in names:
            m = self.get(n)
            if not m or m.get("name") in dropped:
                continue
            if m not in picked:
                picked.append(m)
        if not picked:
            return []
        out = [f"{title_level} {self.data.get('section_title') or SECTION_TITLE}", ""]
        intro = str(self.data.get("section_intro") or "").strip()
        if intro:
            out += [intro, ""]
        for m in picked:
            line = self.definition_line(str(m["name"]), weights=weights)
            if line:
                out.append(f"- {line}")
        # 四分量/子口径（只在用到该指标时展开，避免堆全量）
        for m in picked:
            subs = m.get("sub_components")
            if subs:
                out.append(f"- {m['name']}分量：")
                for k, v in subs.items():
                    out.append(f"  - {k} = {v}")
        return out

    # -- 一致性 -------------------------------------------------------------
    def used_in(self, text: str) -> list[str]:
        """正文里实际引用了数值的指标名（按首次出现排序）。

        除正式名称外还认 `aliases`（如「最高连板」= 连板高度、「涨停数」= 涨停家数），
        否则报告里换个说法就查不到定义。
        """
        out: list[str] = []
        for m in self.items:
            name = str(m.get("name") or "")
            if not name or name in out:
                continue
            terms = [name] + [str(a) for a in (m.get("aliases") or []) if a]
            if any(re.search(re.escape(t) + r"\s*[：:=]?\s*" + _NUM, text) for t in terms):
                out.append(name)
        return out

    def with_companions(self, names: Sequence[str]) -> list[str]:
        """补上「成对出现」的指标：炸板率与封板率分母相同，读者会同时找两个数。"""
        out = [str(n) for n in names]
        if "炸板率" in out and "封板率" not in out:
            out.append("封板率")
        return out

    def check(self, body: str, defined: Iterable[str]) -> list[str]:
        """正文用到但定义块里没有的指标名。`body` 不应包含定义块本身。"""
        have = {str(x) for x in defined}
        return [n for n in self.used_in(body) if n not in have]

    def normalize_precision(self, text: str) -> str:
        """把 `指标名 + 数字` 统一到 display_precision。

        改的是**显示位数**，不动数值本身：`炸板率 28.38%` → `炸板率 28.4%`。
        只处理紧跟指标名后的数字（可带单位），不会误伤价格、日期、批次号；
        单位原样保留（`%` 还是 `%`，`家` 还是 `家`）。
        """
        out = text
        unit_alt = "|".join(re.escape(u) for u in UNITS if u and u != "0-1")
        for m in self.items:
            name = str(m.get("name") or "")
            if not name:
                continue
            p = self.precision(name)
            pat = re.compile(
                re.escape(name) + r"(\s*[：:=]?\s*)([-+]?\d+(?:\.\d+)?)(\s*)(" + unit_alt + r")?")

            def _sub(mo: "re.Match[str]") -> str:
                sep, val, sp, u = mo.group(1), mo.group(2), mo.group(3), mo.group(4)
                try:
                    v = float(val)
                except ValueError:
                    return mo.group(0)
                return f"{name}{sep}{v:.{p}f}{sp}{u or ''}"

            out = pat.sub(_sub, out)
        return out

    def field_precisions(self) -> dict[str, int]:
        """`{ctx.m 字段名: 小数位}`，供引擎按字段统一取整。"""
        return {str(m["field"]): self.precision(str(m["name"]))
                for m in self.items if m.get("field") and m.get("name")}


_CACHE: dict[str, Metrics] = {}


def get_metrics(cfg: Config | None = None) -> Metrics:
    cfg = cfg or get_config()
    key = str(getattr(cfg, "root", "default"))
    if key not in _CACHE:
        _CACHE[key] = Metrics(cfg.rules("metrics") or {}, cfg=cfg)
    return _CACHE[key]


def reset_metrics() -> None:
    _CACHE.clear()
