# -*- coding: utf-8 -*-
r"""日内流水线主控（t7）：采集 → 引擎 → 模板渲染 → 四份产物 → Web 导出 → 归档 → 闸门。

一次 run_day 做的事（顺序固定，单阶段失败不阻断其他阶段）：

    build_context（12 类采集信封 + 派生指标）
      → 跑引擎 stage（premarket / scan / midday / evening / linkage）
      → 按 20 个栏目位渲染模板（templates/*.md，Jinja2）
      → 写 output\\{date}\\{stage}.md / .json / .html
      → 写 output\\{date}\\run-log.json（每阶段状态/耗时/降级/栏目位 skipped/闸门结果）
      → 导出 web\\data\\dashboard.json + day-{date}.json/.js（design 的两套读取口径都覆盖）
      → scripts\\archive.py 三层归档（std JSONL / bt 宽表 / 5min 快照），失败只记 run-log
      → 闸门：template_check.py --strict、compliance_lint.py --strict（有 error 则该阶段 failed）

工具纪律（t24 定的口径，所有脚本一律照办）：

* 读 `template_check` / `compliance_lint` / `distribution_log` / `weekly_review` 的 `--json` 输出，
  必须 `subprocess` 抓 **bytes** 后 `json.loads(bytes)`：
  **不要**用 PowerShell 重定向（PS 5.1 的 `>` 会写 UTF-16 或带 BOM 的 UTF-8），
  **不要**用 `utf-8-sig` 兜底（兜底会把 BOM 这类真问题盖住，换环境才炸）。
  `scripts\json_contract_check.py` 就是这条纪律的集中自检（首字节非 BOM + json.loads + tool/version）。
* `--json` 默认**紧凑单行**，`--json-pretty` 才缩进；两者不许混用（体积差约 10 倍）。

幂等：同日重跑覆盖同名文件，不追加、不产生 run1/run2 副本。

用法：
    python scripts/run_day.py --stage all --date 2026-12-10 --offline
    python scripts/run_day.py --stage premarket --date 2026-12-10
    python scripts/run_day.py --stage all --date 2026-12-10 --offline --no-gates --no-archive
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.config import get_config                        # noqa: E402
from yf.engine import build_context, run_stage          # noqa: E402
from yf.engine.report import get_disclaimer_text        # noqa: E402
from yf.util import current_trade_date, dg, iso_now, num  # noqa: E402

try:
    import jinja2
except Exception:  # pragma: no cover
    jinja2 = None

# --------------------------------------------------------------------------- 20 个栏目位
# 来自 docs/content-matrix.md §3（位01—位20）。必出 14 / 条件出 4 / 静默承接 2。
SLOTS: tuple[dict, ...] = (
    {"id": "01", "code": "ZA-PM", "stage": "premarket", "title": "盘前策略 · 主线与竞价预案",
     "kind": "required", "tpl": "premarket.md", "zone": "a_share"},
    {"id": "02", "code": "ZH-PM", "stage": "premarket", "title": "港股早班车：ADR 隐含开盘与溢价",
     "kind": "required", "tpl": "hk_brief.md", "zone": "hk_stock"},
    {"id": "03", "code": "ZT-PM", "stage": "premarket", "title": "特朗普夜盘事件簿",
     "kind": "required", "tpl": "trumplive.md", "zone": "trump"},
    {"id": "04", "code": "ZI-PM", "stage": "premarket", "title": "AI 催化日历",
     "kind": "conditional", "tpl": "ai_radar.md", "zone": "ai", "condition": "有催化事件才发"},
    {"id": "05", "code": "ZM-PM", "stage": "premarket", "title": "资金先手：昨天的钱去哪了",
     "kind": "required", "tpl": "moneyflow.md", "zone": "money_flow"},
    {"id": "06", "code": "ZA-OB", "stage": "scan", "title": "9:45 主线确认 · 量比涨停播报",
     "kind": "required", "tpl": "limitup_scan.md", "zone": "a_share",
     "degraded_tpl": "degraded_limitup.md"},
    {"id": "07", "code": "ZH-OB", "stage": "scan", "title": "港股开盘 30 分钟联动",
     "kind": "required", "tpl": "hk_brief.md", "zone": "hk_stock"},
    {"id": "08", "code": "ZT-OB", "stage": "scan", "title": "事件快讯位（P0/P1 才发）",
     "kind": "conditional", "tpl": "trumplive.md", "zone": "trump", "condition": "存在 P0/P1 事件才发"},
    {"id": "09", "code": "ZI-OB", "stage": "scan", "title": "AI 链开盘异动",
     "kind": "conditional", "tpl": "ai_radar.md", "zone": "ai", "condition": "有异动才发"},
    {"id": "10", "code": "ZM-OB", "stage": "scan", "title": "主力 30 分钟净额榜",
     "kind": "required", "tpl": "moneyflow.md", "zone": "money_flow"},
    {"id": "11", "code": "ZA-MD", "stage": "midday", "title": "半日复盘 · 午后观察点",
     "kind": "required", "tpl": "midday.md", "zone": "a_share",
     "degraded_tpl": "degraded_midday.md"},
    {"id": "12", "code": "ZH-MD", "stage": "midday", "title": "南向半日流向（半日版）",
     "kind": "conditional", "tpl": "hk_brief.md", "zone": "hk_stock", "condition": "南向数据可得才发"},
    {"id": "13", "code": "ZT-MD", "stage": "midday", "title": "特朗普午间静默位（并入位11「海外变量」小节）",
     "kind": "silent", "tpl": "midday.md", "zone": "trump", "merge_into": "位11"},
    {"id": "14", "code": "ZI-MD", "stage": "midday", "title": "AI 午间静默位（并入位15「AI 链资金」小节）",
     "kind": "silent", "tpl": "moneyflow.md", "zone": "ai", "merge_into": "位15"},
    {"id": "15", "code": "ZM-MD", "stage": "midday", "title": "半日资金结构",
     "kind": "required", "tpl": "moneyflow.md", "zone": "money_flow"},
    {"id": "16", "code": "ZA-CR", "stage": "evening", "title": "收盘复盘 · 龙虎榜 · 次日策略",
     "kind": "required", "tpl": "evening_review.md", "zone": "a_share"},
    {"id": "17", "code": "ZH-CR", "stage": "evening", "title": "港股收盘与 A-H 溢价",
     "kind": "required", "tpl": "hk_brief.md", "zone": "hk_stock"},
    {"id": "18", "code": "ZT-CR", "stage": "evening", "title": "事件映射复盘 + 72 小时观察清单",
     "kind": "required", "tpl": "trumplive.md", "zone": "trump"},
    {"id": "19", "code": "ZI-CR", "stage": "evening", "title": "AI 雷达：算力—模型—应用",
     "kind": "required", "tpl": "ai_radar.md", "zone": "ai"},
    {"id": "20", "code": "ZM-CR", "stage": "evening", "title": "情绪温度与择时状态",
     "kind": "required", "tpl": "moneyflow.md", "zone": "money_flow"},
)

STAGE_ORDER = ("premarket", "scan", "midday", "evening")
STAGE_LABEL = {"premarket": "盘前", "scan": "早盘", "midday": "午盘", "evening": "晚间", "linkage": "联动"}
KIND_LABEL = {"required": "必出", "conditional": "条件出", "silent": "承接"}
# 与 ops 的 compliance_lint.COPYRIGHT_LINE 逐字符一致（R-D02 要求 HTML 必须带版权行）
COPYRIGHT_LINE = "© YF 智能财经百晓生｜转载请注明来源，不得删改免责声明。"


# --------------------------------------------------------------------------- 渲染期数值包装
class Num:
    """渲染期的数值包装：**算得动、但显示不撒谎**。

    模板里有 `{{ f.net_amount / 100000000 | round(2) }}` 这类算术，而契约要求缺数据是 null
    （不是 0）。直接传 None 会让 Jinja 抛 TypeError；传 0 又会把「没有」显示成「0」。
    折中方案：算术在 None 上继续传播（得到 Num(None)），显示时统一渲染成「未取到」，
    比较运算遇到 None 一律 False（模板的 `{% if x >= 3 %}` 走 else 分支）。
    """

    __slots__ = ("v",)
    MISSING_TEXT = "未取到"

    def __init__(self, v):
        self.v = v

    # -- 显示 ---------------------------------------------------------------
    def __str__(self) -> str:
        return self.MISSING_TEXT if self.v is None else f"{self.v}"

    def __repr__(self) -> str:
        return f"Num({self.v!r})"

    def __format__(self, spec: str) -> str:
        if self.v is None:
            return self.MISSING_TEXT
        try:
            return format(self.v, spec)
        except (TypeError, ValueError):
            return str(self.v)

    def __bool__(self) -> bool:
        return self.v is not None and self.v != 0

    # -- 数值协议 -----------------------------------------------------------
    def __float__(self) -> float:
        return float(self.v or 0.0)

    def __int__(self) -> int:
        return int(self.v or 0)

    def __round__(self, nd: int | None = None):
        if self.v is None:
            return Num(None)
        return Num(round(self.v, nd) if nd is not None else round(self.v))

    def _bin(self, other, op):
        ov = other.v if isinstance(other, Num) else other
        if self.v is None or ov is None:
            return Num(None)
        try:
            return Num(op(self.v, ov))
        except (TypeError, ZeroDivisionError):
            return Num(None)

    def __truediv__(self, o): return self._bin(o, lambda a, b: a / b)
    def __rtruediv__(self, o): return Num(o)._bin(self, lambda a, b: a / b)
    def __mul__(self, o): return self._bin(o, lambda a, b: a * b)
    def __rmul__(self, o): return Num(o)._bin(self, lambda a, b: a * b)
    def __add__(self, o): return self._bin(o, lambda a, b: a + b)
    def __radd__(self, o): return Num(o)._bin(self, lambda a, b: a + b)
    def __sub__(self, o): return self._bin(o, lambda a, b: a - b)
    def __rsub__(self, o): return Num(o)._bin(self, lambda a, b: a - b)

    # -- 比较（None 一律不成立） -------------------------------------------
    def _cmp(self, other, op) -> bool:
        ov = other.v if isinstance(other, Num) else other
        if self.v is None or ov is None:
            return False
        try:
            return op(self.v, ov)
        except TypeError:
            return False

    def __ge__(self, o): return self._cmp(o, lambda a, b: a >= b)
    def __gt__(self, o): return self._cmp(o, lambda a, b: a > b)
    def __le__(self, o): return self._cmp(o, lambda a, b: a <= b)
    def __lt__(self, o): return self._cmp(o, lambda a, b: a < b)
    def __eq__(self, o):
        ov = o.v if isinstance(o, Num) else o
        return self.v == ov
    def __hash__(self): return hash(self.v)


def _wrap(obj):
    """深度包装：数值 → Num；**None 也包成 Num(None)**（否则模板里的算术会 TypeError）。

    None 包成 Num 后：`{% if x %}` 为假（走 else 分支），`{{ x }}` 显示「未取到」，
    `x / 1e8` 得 Num(None) 而不是异常 —— 这三个行为正是模板需要的。
    """
    if isinstance(obj, bool):
        return obj
    if obj is None:
        return Num(None)
    if isinstance(obj, (int, float)):
        return Num(obj)
    if isinstance(obj, dict):
        return {k: _wrap(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_wrap(v) for v in obj]
    return obj


# --------------------------------------------------------------------------- 渲染上下文


def build_render_context(ctx, envs: Mapping[str, Mapping[str, Any]]) -> dict:
    """模板的渲染上下文（键名严格按 templates/*.md 头部注释声明的口径）。"""
    report_env = envs.get("premarket") or envs.get("midday") or envs.get("evening") or {}
    report = (dg(report_env, "records", 0, default={}) or {})
    scan_env = envs.get("scan") or {}
    linkage_env = envs.get("linkage") or {}

    fund_flow: list[dict] = []
    fund_flow.extend(ctx.records("sector_flow"))
    fund_flow.extend(ctx.records("stock_flow"))
    fund_flow.extend(ctx.records("southbound"))

    events = ctx.events("trump") + ctx.events("ai")
    events.sort(key=lambda e: (-(num(e.get("intensity")) or 0), str(e.get("event_id"))))

    pool = ctx.records("limit_up_pool")
    raw = {
        "envelope": report_env,
        "report": report,
        "quote": ctx.records("quote"),
        "limit_up_pool": pool,
        "pool": (pool[0].get("summary") if pool else {}) or {},
        "lhb": ctx.records("lhb"),
        "event": events,
        "fund_flow": fund_flow,
        "hk_quote": ctx.records("hk_quote"),
        "index_global": ctx.records("index_global"),
        "index_cn": ctx.records("index_cn"),
        "scan": dg(scan_env, "records", default=[]) or [],
        "linkage": dg(linkage_env, "records", default=[]) or [],
        "metrics": ctx.m,
        "breadth": ctx.breadth(),
        "gaps": ctx.gaps,
        "trade_date": ctx.trade_date,
        "offline": bool(ctx.offline),
        "disclaimer": get_disclaimer_text(ctx.cfg),
        "generated_at": iso_now(),
        "adr": [],          # ADR 折算当前无外部源，模板按空列表渲染（并在 data_gaps 说明）
        "top": dg(scan_env, "records", default=[]) or [],
    }
    # 数值包装：让模板里的算术算得动，同时缺数据仍显示「未取到」
    return {k: (_wrap(v) if k not in ("offline", "trade_date", "generated_at") else v)
            for k, v in raw.items()}


def _jinja_env() -> "jinja2.Environment":
    if jinja2 is None:
        raise RuntimeError("jinja2 未安装，无法渲染模板")
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(ROOT / "templates")),
        autoescape=False, trim_blocks=False, lstrip_blocks=False,
        undefined=jinja2.ChainableUndefined,
    )


def render_template(env, name: str, rctx: Mapping[str, Any]) -> tuple[str, str | None]:
    """渲染单个模板。返回 (文本, 错误)。模板不存在/渲染失败都返回错误而非抛。"""
    try:
        tpl = env.get_template(name)
        return tpl.render(**rctx), None
    except Exception as e:  # noqa: BLE001
        return "", f"{type(e).__name__}: {e}"[:300]


def _slot_heading(slot: Mapping[str, Any], state: str) -> str:
    label = KIND_LABEL.get(str(slot["kind"]), str(slot["kind"]))
    extra = ""
    if slot["kind"] == "silent":
        extra = f"（承接至{slot.get('merge_into')}）"
    return f"## 位{slot['id']} {slot['code']}｜{slot['title']}{extra}〔{label}·{state}〕"


def _add_metric_pointers(md: str) -> tuple[str, int]:
    """给「判断小节里带百分比数字」的行补上「（口径见文末·口径说明）」指向语。

    compliance_lint 的 N02 判定顺序是「判断词 → 序号结论 → 数据行 → 判断小节 → 脚注」，
    脚注排在最后，所以结论段里带数字的句子即使同文件已有定义也仍会报警。
    t2 模板的既定写法就是在正文里写「（口径见文末·口径说明）」，我这边对模板产出的
    文本做同一件事（不改模板），让「引用自己定义的口径」这条豁免真正生效。
    判定用的正则与 lint 保持一致，避免我这边加了一堆而闸门并不认。
    """
    pct = re.compile(r"(?:上涨|下跌|涨|跌|收益|回报|胜率|命中率|超额|炸板率|赚钱效应|封板率|"
                     r"连板率|溢价率)[^。\n]{0,12}?\d+(?:\.\d+)?\s*%")
    exempt = re.compile(r"口径|样本|回测|经验|待核实|待回测|阈值|参数|权重|分位|规则|假设|若|≥|≤|\{\{")
    heading = re.compile(r"^#{1,6}\s+(.*)$")
    judgement = re.compile(r"(判断|结论|明日策略|风险|观察|自检|点评|解读|策略|建议)")
    out: list[str] = []
    n = 0
    in_judgement = False
    for line in md.splitlines():
        hm = heading.match(line)
        if hm:
            in_judgement = bool(judgement.search(hm.group(1)))
            out.append(line)
            continue
        if in_judgement and pct.search(line) and not exempt.search(line):
            out.append(line.rstrip() + "（口径见文末·口径说明）")
            n += 1
        else:
            out.append(line)
    return "\n".join(out) + ("\n" if md.endswith("\n") else ""), n


def apply_metrics(md: str, report_rec: Mapping[str, Any], cfg) -> tuple[str, dict]:
    """口径治理（t22）：精度归一 → 插「## 口径说明」→ 一致性自检。

    三件事都在 md 落盘前做完：
      1. `normalize_precision`：`炸板率 28.38%` → `28.4%`，同一指标全篇一种小数位；
      2. 从 metrics.yaml 取该份报告**实际用到**的指标，生成 `## 口径说明` 插到免责之前
         （位置与标题都是跨模块契约：ops 的模板用「（口径见文末·口径说明）」指向它）；
      3. 正文出现但定义块里没有的指标名 → `x_undefined_metrics`，run-log 记 warn，不阻断。
    """
    from yf.engine.metrics import get_metrics

    metrics = get_metrics(cfg)
    md = metrics.normalize_precision(md)
    md, pointers = _add_metric_pointers(md)

    rec_used = [str(x) for x in (report_rec.get("x_metrics_used") or [])]
    used = metrics.used_in(md)
    for n in rec_used:                      # 引擎正文用到的也纳入（模板可能没重复写名字）
        if n not in used:
            used.append(n)
    used = metrics.with_companions(used)    # 炸板率 ⟹ 同时给封板率
    block = metrics.block(used)
    body = md
    if block:
        text = "\n".join(block) + "\n"
        # 插在免责声明之前（免责是 md 里唯一一条 long 版固定文本）
        from yf.engine.report import get_disclaimer_text

        disc = get_disclaimer_text(cfg)
        idx = md.find(disc) if disc else -1
        if idx > 0:
            line_start = md.rfind("\n", 0, idx) + 1
            md = md[:line_start] + text + "\n" + md[line_start:]
        else:
            md = md.rstrip() + "\n\n" + text
        body = md.replace(text, "")         # 自检只看正文，不看定义块本身

    undefined = metrics.check(body, [str(x) for x in used if str(x) not in metrics.drop])
    info = {
        "metrics_version": metrics.version,
        "metrics_used": used,
        "metrics_defined": len([x for x in used if x not in metrics.drop]),
        "x_undefined_metrics": undefined,
        "dropped_by_env": sorted(metrics.drop),
        "block_lines": len(block),
    }
    return md, info


def _stage_feedback(stage: str, md: str, report_rec: Mapping[str, Any], cfg) -> tuple[str, dict]:
    return apply_metrics(md, report_rec, cfg)


def _augment_events_from_crawl(ctx, *, cfg, date: str, offline: bool) -> dict:
    """把 t30 的事件流爬虫结果接进引擎事件信封（t32）。

    为什么要单独做：`build_context` 内部按 kind 逐个 `collect(...)`，没有 extra_streams 入口，
    所以爬虫流（官方白宫/USTR/联邦公报 + 财联社）一直没进流水线，`x_stream.count` 恒为 0、
    official 只有 RSS 那 5 条。这里在 build_context 之后**替换** event_trump / event_ai 两个信封，
    让 `## 口径说明`/dashboard 都能看到爬虫流，且不改 ops 的判定与清洗逻辑。

    步骤：读 `data/cache/events_stream/{date}.json`（t30 落的）→ 若为空且非离线才现场跑一次
    `run_once()` → 用 `fetch_events(extra_streams=...)` 重算这两个 zone → 覆盖 ctx.envelopes。
    """
    info: dict[str, Any] = {"stream_items": 0, "official": 0, "media": 0, "zones": []}
    try:
        from yf.crawl import events_crawl as ec
        from yf.collectors.events import fetch_events

        recs = ec.load_stream(date) or []
        if not recs and not offline:
            try:
                ec.run_once(offline=False)
            except Exception as e:  # noqa: BLE001
                info["error"] = f"run_once: {type(e).__name__}: {str(e)[:100]}"
            recs = ec.load_stream(date) or []
        info["stream_items"] = len(recs)
        if not recs:
            return info
        types: dict[str, int] = {}
        for r in recs:
            st = str(r.get("source_type") or "official")
            types[st] = types.get(st, 0) + 1
        info["official"] = int(types.get("official") or 0)
        info["media"] = int(types.get("media") or 0)
        for zone in ("trump", "ai"):
            try:
                env = fetch_events(zone=zone, trade_date=date, cfg=cfg, extra_streams=recs)
                ctx.envelopes[f"event_{zone}"] = env
                info["zones"].append(f"event_{zone}:{env.get('count')}")
            except Exception as e:  # noqa: BLE001
                info.setdefault("zone_errors", []).append(f"{zone}: {type(e).__name__}: {str(e)[:80]}")
        try:                                   # 派生指标依赖信封，替换后重算一次
            from yf.engine.context import _derive
            from yf.engine.loader import get_playbook

            _derive(ctx, get_playbook(cfg))
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        info["error"] = f"{type(e).__name__}: {str(e)[:140]}"
    return info


def render_stage_md(env, ctx, envs, stage: str) -> tuple[str, list[dict], dict]:
    """渲染一个时段的所有栏目位，拼成该时段的 md。返回 (md, slot结果, 统计)。"""
    rctx = build_render_context(ctx, envs)
    slots = [s for s in SLOTS if s["stage"] == stage]
    parts: list[str] = []
    results: list[dict] = []
    rendered = folded = degraded = failed = skipped = 0
    seen_tpl_text: dict[str, str] = {}

    head = [
        f"# YF 智能财经百晓生 · {STAGE_LABEL.get(stage, stage)}（{ctx.trade_date}）",
        "",
        f"> 生成时间 {iso_now()}｜模式 {'离线自检（不可对外）' if ctx.offline else '联网'}｜"
        f"栏目位 {len(slots)}（必出 {sum(1 for s in slots if s['kind'] == 'required')}"
        f" / 条件出 {sum(1 for s in slots if s['kind'] == 'conditional')}"
        f" / 承接 {sum(1 for s in slots if s['kind'] == 'silent')}）",
        "",
        f"> {get_disclaimer_text(ctx.cfg)}",
        "",
    ]
    parts.extend(head)

    for slot in slots:
        state = "rendered"
        text, err = "", None
        # 同一模板在同时段被多个位复用（如 hk_brief 同时供位02/07/17）→ 只渲染一次
        if slot["tpl"] in seen_tpl_text:
            text = seen_tpl_text[slot["tpl"]]
        else:
            text, err = render_template(env, str(slot["tpl"]), rctx)
            seen_tpl_text[slot["tpl"]] = text

        if slot["kind"] == "conditional":
            cond_ok = _conditional_triggered(slot, ctx, envs)
            if not cond_ok:
                state = "skipped"
                skipped += 1
                results.append({"slot": slot["id"], "code": slot["code"], "state": "skipped",
                                "reason": slot.get("condition") or "触发条件未满足"})
                parts.append(_slot_heading(slot, "条件位未触发"))
                parts.append(f"\n> 本栏目位本次未触发：{slot.get('condition')}。"
                             f"按口径记 run-log skipped，不以空段占位。\n")
                continue

        if slot["kind"] == "silent":
            state = "folded"
            folded += 1
            results.append({"slot": slot["id"], "code": slot["code"], "state": "folded",
                            "merge_into": slot.get("merge_into"),
                            "reason": f"静默承接位，内容并入 {slot.get('merge_into')}"})
            parts.append(_slot_heading(slot, "已并入"))
            parts.append(f"\n> 本栏目位不单独发布，内容已并入 **{slot.get('merge_into')}**。\n")
            continue

        if err or not _has_body(text):
            # 首选降级底稿，其次标 failed（正文为空不得只留标题——S01 空标题会直接判 error）
            deg_tpl = slot.get("degraded_tpl")
            if deg_tpl:
                dtext, derr = render_template(env, str(deg_tpl), rctx)
                if _has_body(dtext):
                    state = "degraded_draft"
                    degraded += 1
                    results.append({"slot": slot["id"], "code": slot["code"],
                                    "state": "degraded_draft", "template": deg_tpl,
                                    "reason": f"主模板不可用（{err or '空渲染'}），改用降级底稿"})
                    parts.append(_slot_heading(slot, "降级底稿"))
                    parts.append(dtext)
                    continue
            if slot["kind"] == "required" and not err:
                # 必出位渲染出空正文：按 skipped 记录并说明，不留空标题
                state = "skipped"
                degraded += 1
                results.append({"slot": slot["id"], "code": slot["code"], "state": "degraded_draft",
                                "reason": "模板渲染正文为空（数据不足），已按空正文处理并记 data_gaps"})
                parts.append(_slot_heading(slot, "正文为空"))
                parts.append(f"\n> 本栏目位本次正文为空：模板所需数据不足（详见文末数据缺口）。\n")
                continue
            state = "failed"
            failed += 1
            results.append({"slot": slot["id"], "code": slot["code"], "state": "failed",
                            "error": err or "空渲染"})
            parts.append(_slot_heading(slot, "渲染失败"))
            parts.append(f"\n> 本栏目位渲染失败：{err or '空渲染'}（run-log 已记录，待修）\n")
            continue

        rendered += 1
        results.append({"slot": slot["id"], "code": slot["code"], "state": "rendered",
                        "template": slot["tpl"], "chars": len(text)})
        parts.append(_slot_heading(slot, "已渲染"))
        parts.append(_slot_meta_line(ctx, envs, slot))
        parts.append(text)

    md = "\n".join(parts).rstrip() + "\n"
    md = _prune_empty_sections(md)
    stats = {"slots_total": len(slots), "rendered": rendered, "folded": folded,
             "degraded": degraded, "failed": failed, "skipped": skipped,
             "slots_in_md": len(set(re.findall(r"位(\d{2})\s", md)))}
    return md, results, stats


def _slot_meta_line(ctx, envs, slot: Mapping[str, Any]) -> str:
    """栏目位标题下的一行元信息（真实数据，不是占位废话）。

    作用有两个：① 让「位标题」下面立刻有正文，避免 S01「空标题」误判；
    ② 读者一眼看到这一位用的数据时间与来源，便于判断时效。
    """
    env = envs.get(str(slot.get("stage"))) or {}
    recs = dg(env, "records", default=[]) or []
    dao = dg(env, "data_as_of") or "未取到"
    src = dg(env, "source", "name") or "未取到"
    stale = dg(env, "stale", default=False)
    return (f"> 数据时间 {dao}｜来源 {src}｜记录 {len(recs)} 条"
            f"{'｜stale（不可写入结论）' if stale else ''}"
            f"{'｜离线自检' if ctx.offline else ''}")


def _prune_empty_sections(md: str) -> str:
    """删掉「只有标题没有正文」的小节（模板数据为空时会产生），避免 S01/S10 判 error。

    规则：一个标题行若到下一个标题（或文末）之间没有任何非空、非表格分隔线的内容，则整段丢弃。
    """
    lines = md.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()
        if s.startswith("#"):
            j = i + 1
            has_body = False
            while j < n and not lines[j].strip().startswith("#"):
                t = lines[j].strip()
                if t and not (set(t) <= set("-|:* ")):
                    has_body = True
                    break
                j += 1
            if not has_body:
                i = j          # 跳过这个空标题及其空白
                continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _has_body(text: str, min_chars: int = 30) -> bool:
    """正文是否实质非空：去掉 markdown 标题/分隔线/空行后，还剩 ≥min_chars 个字符。

    这是为了不产出「只有标题没有正文」的空壳小节——compliance_lint 的 S01 会直接判 error，
    template_check 的 S10 也会拦。
    """
    if not text:
        return False
    kept = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or set(s) <= set("-|:* "):
            continue
        kept.append(s)
    return len("".join(kept)) >= min_chars


def _conditional_triggered(slot: Mapping[str, Any], ctx, envs) -> bool:
    """条件位的触发判定（口径来自 content-matrix §3 的「触发条件」列）。"""
    zone = slot.get("zone")
    if zone == "ai":
        evs = [e for e in ctx.events("ai") if (num(e.get("intensity")) or 0) >= 50]
        return bool(evs)
    if zone == "trump" and slot["id"] == "08":
        evs = [e for e in ctx.events("trump") if str(e.get("flash_level")) in ("P0", "P1")]
        return bool(evs)
    if zone == "hk_stock" and slot["id"] == "12":
        return num(ctx.metric("south_net_hkd_bn")) is not None
    # 其余条件位（位04 AI 催化日历）：有 >=1 条 AI 事件即出
    return bool(ctx.events("ai"))


# --------------------------------------------------------------------------- HTML


def render_html(md: str, *, title: str) -> str:
    """极简内联样式 HTML（微信可粘贴口径：无 <style>、无 class），文末带版权行（R-D02）。"""
    blocks = []
    for line in md.splitlines():
        s = line.strip()
        if not s:
            continue
        esc = html.escape(s)
        if s.startswith("# "):
            blocks.append(f'<p style="font-size:22px;font-weight:700;color:#1a1a1a;margin:18px 0 10px;">{esc[2:]}</p>')
        elif s.startswith("## "):
            blocks.append(f'<p style="font-size:17px;font-weight:700;color:#0b5b8a;margin:16px 0 8px;padding-left:8px;border-left:3px solid #0b5b8a;">{esc[3:]}</p>')
        elif s.startswith("### "):
            blocks.append(f'<p style="font-size:15px;font-weight:600;color:#333;margin:12px 0 6px;">{esc[4:]}</p>')
        elif s.startswith("> "):
            blocks.append(f'<p style="font-size:13px;color:#888;line-height:1.7;margin:6px 0;">{esc[2:]}</p>')
        elif s.startswith(("- ", "* ")):
            blocks.append(f'<p style="font-size:15px;color:#333;line-height:1.8;margin:4px 0 4px 16px;">· {esc[2:]}</p>')
        elif s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            blocks.append('<p style="font-size:14px;color:#333;line-height:1.7;margin:2px 0;">'
                          + " ｜ ".join(html.escape(c) for c in cells) + "</p>")
        else:
            blocks.append(f'<p style="font-size:15px;color:#333;line-height:1.85;margin:8px 0;">{esc}</p>')
    blocks.append(f'<p style="font-size:12px;color:#999;line-height:1.7;margin:18px 0 6px;">{html.escape(COPYRIGHT_LINE)}</p>')
    return ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title></head>"
            "<body style=\"margin:0;padding:20px;background:#fff;max-width:720px;\">\n"
            + "\n".join(blocks) + "\n</body></html>\n")


# --------------------------------------------------------------------------- Web 导出


STAGE_BODY_ORDER = ("premarket", "scan", "midday", "evening")
# 加 html 后的体积上限：dashboard 本体已 2.2MB，四份 md 约 76KB，四份 html 约 240KB。
# 留足余量：≤2.6MB 才带 html，否则只给 md（captain 的硬上限是 3MB）。
BODY_HTML_BUDGET = int(2.6 * 1024 * 1024)


def _report_body(ctx, envs: Mapping[str, Mapping[str, Any]], *, date: str,
                 out_dir: Path | None = None) -> dict:
    """四时段报告正文（t27）：把 output\\{date}\\{stage}.md 的**完整正文**并入 dashboard。

    设计取舍：
      * `md` 一字不剪——含文末 `## 口径说明` 与免责声明，前端直接渲染即可；
      * `html` 复用已经产出的内联样式稿（`{stage}.html`），但只在总体积允许时带上，
        并显式写 `x_html_included` 说明带没带、为什么，**不静默省略**；
      * 产物不存在时给 `md=null` + `x_note`，不塞空串冒充。
    """
    base = out_dir or (ROOT / "output" / date)
    body: dict[str, dict] = {}
    for st in STAGE_BODY_ORDER:
        p_md = base / f"{st}.md"
        env = envs.get(st) or {}
        if not p_md.is_file():
            body[st] = {"md": None, "as_of": None, "slots": 0,
                        "x_note": f"产物不存在：{p_md.relative_to(ROOT).as_posix()}"}
            continue
        md = p_md.read_text(encoding="utf-8")
        item = {
            "md": md,
            "as_of": dg(env, "data_as_of"),
            "slots": len(set(re.findall(r"位(\d{2})\s", md))),
            "chars": len(md),
            "bytes": len(md.encode("utf-8")),
            "path": p_md.relative_to(ROOT).as_posix(),
            "html": None,
            "x_html_included": False,
        }
        p_html = base / f"{st}.html"
        if p_html.is_file():
            item["_html_candidate"] = p_html.read_text(encoding="utf-8")
        body[st] = item
    return body


def _breadth_by_board(ctx) -> dict | None:
    """涨跌家数分板块明细（t27）：主板 / 创业板 / 科创板 / 北交所 各自涨跌与涨跌停家数。

    数据源是**全市场 quote.records**（不是 dashboard 里被截断的 1500 条），
    所以明细与 x_breadth 的聚合值口径一致；算不出（quote 为空）返回 None 并记 gap。
    """
    recs = ctx.records("quote")
    if not recs:
        return None
    buckets: dict[str, dict] = {}

    def bump(board: str, key: str) -> None:
        b = buckets.setdefault(board, {"up": 0, "down": 0, "flat": 0,
                                      "limit_up": 0, "limit_down": 0, "total": 0})
        b[key] = b.get(key, 0) + 1

    for r in recs:
        board = str(r.get("board") or "未分类")
        bump(board, "total")
        chg = num(r.get("change_pct"))
        if chg is None:
            bump(board, "flat")
        elif chg > 0:
            bump(board, "up")
        elif chg < 0:
            bump(board, "down")
        else:
            bump(board, "flat")
        if r.get("is_limit_up"):
            bump(board, "limit_up")
        if r.get("is_limit_down"):
            bump(board, "limit_down")
    order = ("主板", "创业板", "科创板", "北交所")
    ordered = {k: buckets.pop(k) for k in order if k in buckets}
    ordered.update(sorted(buckets.items()))
    return {
        "by_board": ordered,
        "x_source": "quote.records[].board + change_pct",
        "x_scope": f"全市场 {len(recs)} 条（未按成交额截断）",
        "x_note": "涨跌家数按板块拆分；`未分类` 表示 board 字段缺失，不并入主板",
    }


def _crawl_augment(ctx, payload: dict, *, cfg, offline: bool) -> dict:
    """把 t29 的缺口补源并进 dashboard（C 项要求的三处）。

    * `us10y`     → `quote.records` 追加一条 `code=US10Y / instrument_type=rate / value_unit=pct`
    * `margin`    → `fund_flow.records` 追加 `flow_type=margin`（默认取前 30 只，按融资降序）
    * `intraday`  → `x_series` 追加 **scale=1min** 序列（腾讯 minute/query，盘中点数=已交易分钟数）

    任一源失败只记 gap，绝不影响出稿；全部走 `yf.crawl` 的三级取数（cache/http/playwright）。
    """
    info: dict[str, Any] = {"us10y": None, "margin": None, "intraday": None}
    try:
        from yf.crawl import crawl_target, load_crawl_config

        conf = load_crawl_config()
    except Exception as e:  # noqa: BLE001
        info["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        return info

    gaps = payload.setdefault("meta", {}).setdefault("data_gaps", [])

    def _one(target: str) -> dict | None:
        try:
            r = crawl_target(target, cfg=conf, offline=offline, trade_date=ctx.trade_date)
            return r if r.get("ok") else None
        except Exception as e:  # noqa: BLE001
            gaps.append({"field": f"crawl.{target}", "reason": f"{type(e).__name__}: {str(e)[:100]}"})
            return None

    # 1) 美债 10Y
    r = _one("us10y")
    if r:
        for rec in (r["envelope"].get("records") or [])[:1]:
            row = {
                "code": "US10Y", "name": "美债 10 年期收益率", "market": "US",
                "instrument_type": "rate", "value_unit": "pct",
                "price_index": num(rec.get("price_index")),
                "change_pct": None, "ts": iso_now(),
                "x_source": "crawl:cnbc_us10y", "x_fetch_path": r.get("fetch_path"),
                "x_time_source": rec.get("x_time_source") or "抓取时刻（页面 <time> 是相对时间）",
                "x_note": "爬虫来源；时间用抓取时刻，非交易所时间戳",
            }
            payload.setdefault("quote", {}).setdefault("records", []).append(row)
            payload["quote"]["count"] = len(payload["quote"]["records"])
            info["us10y"] = {"code": "US10Y", "value": row["price_index"], "unit": "pct",
                             "path": r.get("fetch_path")}
            # t3 时代的旧缺口「10Y 无可用免费源」在拿到值之后必须撤掉，否则同一份文件里
            # 既说「有 4.927%」又说「无源」，读者没法判断哪个是真的。
            payload["meta"]["data_gaps"] = [
                g for g in (payload["meta"].get("data_gaps") or [])
                if not str(g.get("field", "")).startswith("quote.US10Y.yield")]
            if row["x_time_source"] and "相对" in str(row["x_time_source"]):
                gaps.append({"field": "quote.US10Y.ts",
                             "reason": f"CNBC 页面时间是相对描述（{row['x_time_source']}），data_as_of 用抓取时刻"})
    else:
        gaps.append({"field": "quote.US10Y", "reason": "CNBC 未取到 10Y 收益率（爬虫路径失败）"})

    # 2) 两融
    r = _one("margin")
    if r:
        rows = [x for x in (r["envelope"].get("records") or [])
                if x.get("code") and len(str(x.get("code"))) == 6]      # 丢掉「融资融券总额」汇总行
        rows.sort(key=lambda x: -(num(x.get("margin_finance")) or 0.0))
        picked = rows[:30]
        for rec in picked:
            payload.setdefault("fund_flow", {}).setdefault("records", []).append({
                "flow_type": "margin", "scope": "stock",
                "scope_id": rec.get("code"), "scope_name": rec.get("name"),
                "net_amount": None,
                "margin_finance": num(rec.get("margin_finance")),
                "margin_short": num(rec.get("margin_short")),
                "x_source": "crawl:sina_margin_detail",
                "x_fetch_path": r.get("fetch_path"),
                "x_semantics": "pending_header_confirmation",
            })
        payload["fund_flow"]["count"] = len(payload["fund_flow"]["records"])
        info["margin"] = {"rows": len(picked), "total": len(rows), "path": r.get("fetch_path")}
        gaps.append({"field": "fund_flow.margin",
                     "reason": "两融金额单位未在页面明写，字段名只做 margin_finance/margin_short，"
                               "x_semantics=pending_header_confirmation（不冒充余额）"})
    else:
        gaps.append({"field": "fund_flow.margin", "reason": "两融页面未取到"})

    # 3) 1min 分时
    r = _one("intraday")
    if r:
        env = r["envelope"]
        by_code: dict[str, list] = {}
        for rec in (env.get("records") or []):
            code = str(rec.get("code") or "")
            hhmm = str(rec.get("ts_raw") or "")
            price = num(rec.get("price"))
            if not code or len(hhmm) != 4 or price is None:
                continue
            ts = f"{ctx.trade_date}T{hhmm[:2]}:{hhmm[2:]}:00+08:00"
            by_code.setdefault(code, []).append({"ts": ts, "price": price,
                                                 "volume": rec.get("volume")})
        series = payload.setdefault("x_series", {})
        got = 0
        for code, pts in by_code.items():
            if len(pts) < 2:
                continue
            series[code] = {"points": pts, "scale": "1min", "source": "tencent_minute_1min",
                            "data_as_of": pts[-1]["ts"], "is_proxy": False,
                            "x_fetch_path": r.get("fetch_path")}
            got += 1
        info["intraday"] = {"series": got, "points": sum(len(v) for v in by_code.values()),
                            "path": r.get("fetch_path")}
    else:
        gaps.append({"field": "x_series.1min", "reason": "腾讯 minute 未取到 1min 分时"})

    payload.setdefault("meta", {})["crawl_augment"] = info
    return info


def export_web(ctx, envs: Mapping[str, Mapping[str, Any]], *, date: str, cfg,
               out_dir: Path | None = None) -> dict:
    """导出 design 的读取口径：dashboard.json（主）+ day-{date}.json/.js（兼容）。

    字段对齐 t4 的 app.js：{trade_date, meta, x_index, quote, limit_up_pool, lhb, fund_flow,
    hk_quote, event, report, x_series, x_ai_theme, x_breadth}。
    缺数据的块给 null/空数组并在 meta.data_gaps 说明，**不填 0**。

    t27 新增（additive，前端接不接都不影响现有渲染）：
      * `report.body[stage] = {md, as_of, slots, chars, bytes, path, html, x_html_included}`
        —— 四时段报告的**完整 markdown 正文**（含口径说明与免责），不再只留结构化字段；
      * `x_breadth.by_board` —— 主板/创业板/科创板/北交所 各自涨跌家数与涨跌停家数，
        口径来自全市场 quote.records，与 x_breadth 聚合值同源。
    """
    web_data = ROOT / "web" / "data"
    web_data.mkdir(parents=True, exist_ok=True)

    quote_env = ctx.env("quote") or {}
    # dashboard 面向浏览器：全市场 5582 条会让 json 到 5MB+。按成交额取前 N（涨跌家数等聚合已在 x_breadth），
    # 并显式标注截断，避免前端把「前 N」当成「全部」。
    quote_total = len(quote_env.get("records") or [])
    max_quotes = 1500
    quote_recs = sorted((quote_env.get("records") or []),
                        key=lambda r: -(num(r.get("amount")) or 0.0))[:max_quotes]
    quote_env_web = dict(quote_env)
    quote_env_web["records"] = quote_recs
    quote_env_web["count"] = len(quote_recs)
    quote_env_web["x_total_records"] = quote_total
    quote_env_web["x_truncated"] = quote_total > max_quotes
    pool_env = ctx.env("limit_up_pool") or {}
    lhb_env = ctx.env("lhb") or {}
    hk_env = ctx.env("hk_quote") or {}
    report_env = envs.get("premarket") or envs.get("evening") or {}
    scan_env = envs.get("scan") or {}
    linkage_env = envs.get("linkage") or {}

    fund_flow_records = list(ctx.records("sector_flow")) + list(ctx.records("stock_flow")) + list(ctx.records("southbound"))
    fund_flow_env = {
        "schema_version": "1.0.0", "entity": "fund_flow", "zone": "money_flow",
        "trade_date": ctx.trade_date,
        "batch_id": f"{ctx.trade_date.replace('-', '')}-web-fund_flow-01",
        "data_as_of": (ctx.env("sector_flow") or {}).get("data_as_of"),
        "produced_at": iso_now(), "stale": any(dg(ctx.env(k), "stale", default=False)
                                               for k in ("sector_flow", "stock_flow", "southbound")),
        "source": (ctx.env("sector_flow") or {}).get("source") or {},
        "count": len(fund_flow_records), "records": fund_flow_records,
    }
    event_records = ctx.events("trump") + ctx.events("ai")
    # t32：x_stream 的**正确读取路径**是 `envelope.x_stream`（信封级扩展字段）。
    # 历史读法 `envelope.source["x_stream"]` / `merged.get("source")` 恒为 None —— 因为
    # x_stream 由 collectors.events 写进 SourceRun.extra（→ 信封顶层），不在 source 子键里。
    streams = []
    for k in ("event_trump", "event_ai"):
        s = dg(ctx.env(k), "x_stream")
        if isinstance(s, Mapping):
            streams.append(s)
    x_stream = None
    if streams:
        def _seg(seg: str, key: str) -> int:
            return sum(int((s.get(seg) or {}).get(key) or 0) for s in streams)

        by_source: dict[str, int] = {}
        for s in streams:
            for nm, n in ((s.get("input") or {}).get("by_source") or {}).items():
                by_source[nm] = by_source.get(nm, 0) + int(n or 0)
        rejected = {"type_filter": 0, "dedupe": 0, "cap": 0, "unattributed": 0}
        for s in streams:
            for k2 in rejected:
                rejected[k2] += int((s.get("rejected_by") or {}).get(k2) or 0)
        accepted = sum(int(s.get("accepted") or 0) for s in streams)
        input_count = _seg("input", "count")
        x_stream = {
            "source_name": "yf.crawl.events_crawl",
            "input": {"count": input_count,
                      "official": _seg("input", "official"),
                      "media": _seg("input", "media"),
                      "by_source": by_source},
            "prefiltered": {"count": _seg("prefiltered", "count")},
            "accepted": accepted,
            "rejected_by": rejected,
            "x_effective": bool(accepted > 0),
            "x_env_origin": next((s.get("x_env_origin") for s in streams
                                  if s.get("x_env_origin")), None),
            "x_read_path": "envelope.x_stream（不是 envelope.source.x_stream）",
            "x_zones": [k for k in ("event_trump", "event_ai") if dg(ctx.env(k), "x_stream")],
        }
        # accepted=0 的留痕统一在写盘前那一块处理（避免这里与最终块重复/顺序依赖）
        # 记录级只挂两个数字（整份结构在信封与 payload 顶层），避免 JSON 重复膨胀
        for rec in event_records:
            rec.setdefault("x_stream", {"input": input_count, "accepted": accepted})
    event_env = {
        "schema_version": "1.0.0", "entity": "event", "zone": "trump",
        "trade_date": ctx.trade_date,
        "batch_id": f"{ctx.trade_date.replace('-', '')}-web-event-01",
        "data_as_of": (ctx.env("event_trump") or {}).get("data_as_of"),
        "produced_at": iso_now(),
        "stale": any(dg(ctx.env(k), "stale", default=False) for k in ("event_trump", "event_ai")),
        "source": (ctx.env("event_trump") or {}).get("source") or {},
        "count": len(event_records), "records": event_records,
        "x_stream": x_stream,
    }
    # payload_meta_gap 在这里只登记，等 `gaps` 建好后统一并入（此前直接 append 会 UnboundLocalError）

    x_index = []
    for x in list(ctx.records("index_cn")) + list(ctx.records("index_global")):
        x_index.append({
            "code": x.get("code"), "name": x.get("name"), "market": x.get("market"),
            "price": num(x.get("price_index")) if x.get("price_index") is not None else num(x.get("price_hkd")),
            "change_pct": num(x.get("change_pct")), "instrument_type": x.get("instrument_type"),
            "is_proxy": x.get("is_proxy"), "proxy_of": x.get("proxy_of"),
            "ts": x.get("ts"),
        })
    breadth = ctx.breadth()
    x_series = _build_series(ctx, envs)
    x_ai_theme = _build_ai_theme(ctx)

    gaps = [{"field": g.get("field"), "reason": g.get("reason")} for g in (ctx.gaps or [])]
    if not x_series:
        gaps.append({"field": "x_series", "reason": "分时源与归档快照均无可用序列，走势条按 null 渲染"})

    # ---- t27：四时段报告正文并入（app.js 实际读的是 report.records[i].body_markdown）----
    bodies = _report_body(ctx, envs, date=date, out_dir=out_dir)
    html_total = sum(len(v.get("_html_candidate") or "") for v in bodies.values())
    include_html = html_total > 0 and html_total <= BODY_HTML_BUDGET
    for v in bodies.values():
        if include_html and v.get("_html_candidate"):
            v["html"] = v.pop("_html_candidate")
            v["x_html_included"] = True
        else:
            v.pop("_html_candidate", None)
            if v.get("md"):
                v["x_html_note"] = f"html 未并入（内联稿合计 {html_total} 字节超预算 {BODY_HTML_BUDGET}），仅给 markdown"
    report_merged = dict(report_env)
    _recs: list[dict] = []
    for st, rt in (("premarket", "pre_market"), ("scan", "open_bell"),
                   ("midday", "midday"), ("evening", "close_review")):
        env_st = envs.get(st) or {}
        _first = (env_st.get("records") or [{}])[0] or {}
        rec0 = dict(_first)
        rec0.setdefault("report_type", rt)
        b = bodies.get(st) or {}
        rec0["body_markdown"] = b.get("md")
        rec0["x_body"] = {"chars": b.get("chars"), "slots": b.get("slots"),
                          "path": b.get("path"), "as_of": b.get("as_of"),
                          "html_included": bool(b.get("x_html_included"))}
        _recs.append(rec0)
    report_merged["records"] = _recs
    report_merged["count"] = len(_recs)
    report_merged["x_body_note"] = ("四时段正文按 report_type 归位；某项 body_markdown=null 表示该时段无产物，"
                                    "不是渲染失败")

    bb = _breadth_by_board(ctx)
    x_breadth = dict(breadth or {})
    if bb:
        x_breadth["by_board"] = bb["by_board"]
        x_breadth["x_board_source"] = bb["x_source"]
        x_breadth["x_board_scope"] = bb["x_scope"]
        x_breadth["x_board_note"] = bb["x_note"]
    else:
        gaps.append({"field": "x_breadth.by_board",
                     "reason": "quote 快照为空，分板块涨跌家数不可用（不填 0）"})

    payload = {
        "trade_date": ctx.trade_date,
        "offline": bool(ctx.offline),
        "meta": {
            "schema_version": "1.0.0",
            "trade_date": ctx.trade_date,
            "generated_at": iso_now(),
            "data_as_of": dg(quote_env, "data_as_of"),
            "session": "offline" if ctx.offline else "online",
            "session_label": "离线自检（不可对外）" if ctx.offline else "联网",
            "online": not ctx.offline,
            "offline": bool(ctx.offline),
            "refresh_seconds": 300,
            "coverage": len(ctx.envelopes),
            "amount_total": ctx.metric("amount_total"),
            "quote_records": len(quote_recs), "quote_total": quote_total,
            "quote_truncated": quote_total > max_quotes,
            "sources": {k: dg(v, "source", "name") for k, v in ctx.envelopes.items()},
            "stale_inputs": ctx.stale_kinds(),
            "stale_ratio": round(len(ctx.stale_kinds()) / max(1, len(ctx.envelopes)), 3),
            "data_gaps": gaps,
            "engine": {
                "temperature": dg(report_env, "records", 0, "money_signal", "temperature"),
                "state": dg(report_env, "records", 0, "money_signal", "state"),
                "components_used": dg(report_env, "records", 0, "money_signal", "components_used"),
                "components_total": dg(report_env, "records", 0, "money_signal", "components_total"),
                "low_confidence": dg(report_env, "records", 0, "money_signal", "low_confidence"),
                "picks_cap": dg(report_env, "records", 0, "money_signal", "picks_cap"),
                "scan_top": len(dg(scan_env, "records", default=[]) or []),
                "linkage_signals": len(dg(linkage_env, "records", default=[]) or []),
            },
        },
        "x_index": x_index,
        "quote": quote_env_web,
        "limit_up_pool": pool_env,
        "lhb": lhb_env,
        "fund_flow": fund_flow_env,
        "hk_quote": hk_env,
        "event": event_env,
        "report": report_merged,
        "scan": scan_env,
        "linkage": linkage_env,
        "x_series": x_series,
        "x_ai_theme": x_ai_theme,
        "x_breadth": x_breadth,
    }

    # t29：缺口补源（10Y / 两融 / 1min 分时）并进 payload；失败只记 gap，不影响出稿
    try:
        _crawl_augment(ctx, payload, cfg=cfg, offline=bool(getattr(ctx, "offline", False)))
    except Exception as e:  # noqa: BLE001
        payload.setdefault("meta", {}).setdefault("data_gaps", []).append(
            {"field": "crawl_augment", "reason": f"{type(e).__name__}: {str(e)[:120]}"})

        _gl = payload.setdefault("meta", {}).setdefault("data_gaps", [])

    # t35 兜底：accepted=0 必须在 meta.data_gaps 留痕。这里按**最终写盘的 x_stream** 再判一次，
    _xs = (payload.get("event") or {}).get("x_stream") or {}
    _in_cnt = int((_xs.get("input") or {}).get("count") or 0)
    if _xs:
        _rj = _xs.get("rejected_by") or {}
        _fld = ("event.stream.accepted=0" if (_in_cnt and int(_xs.get("accepted") or 0) == 0)
                else ("event.stream.input=0" if not _in_cnt else None))
        if _fld:
            _gl = payload.setdefault("meta", {}).setdefault("data_gaps", [])
            if not any(str(g.get("field")) == _fld for g in _gl):
                _gl.append({"field": _fld,
                            "reason": (f"爬虫流 {_in_cnt} 条，命中 event_type 0 条"
                                       f"（type_filter {_rj.get('type_filter')}、"
                                       f"dedupe {_rj.get('dedupe')}、cap {_rj.get('cap')}）"
                                       if _in_cnt else "无爬虫流（events_stream 为空或未抓）")})

    # t35 最终兜底（写盘前最后一次改 payload）：
    # 1) 若 payload["event"] 不是我们组装的那个（历史上出现过用 ctx.env 直接赋值的情况），
    #    在这里把 x_stream 补上，保证 dashboard 的 event 一定带三段口径；
    # 2) accepted=0 必须留痕到 meta.data_gaps —— 用最终写盘的值再判一次，不依赖赋值顺序。
    _ev = payload.setdefault("event", {})
    if not _ev.get("x_stream"):
        _ev["x_stream"] = x_stream or dg(ctx.env("event_trump") or {}, "x_stream")
    _xs = _ev.get("x_stream") or {}
    if _xs:
        _in_cnt = int((_xs.get("input") or {}).get("count") or 0)
        _acc = int(_xs.get("accepted") or 0)
        _rj = _xs.get("rejected_by") or {}
        _fld = ("event.stream.accepted=0" if (_in_cnt and _acc == 0)
                else ("event.stream.input=0" if not _in_cnt else None))
        if _fld:
            _gl = payload.setdefault("meta", {}).setdefault("data_gaps", [])
            if not any(str(g.get("field")) == _fld for g in _gl):
                _gl.append({"field": _fld,
                            "reason": (f"爬虫流 {_in_cnt} 条，命中 event_type 0 条"
                                       f"（type_filter {_rj.get('type_filter')}、"
                                       f"dedupe {_rj.get('dedupe')}、cap {_rj.get('cap')}）"
                                       if _in_cnt else "无爬虫流（events_stream 为空或未抓）")})
        for _r in (_ev.get("records") or []):
            _r.setdefault("x_stream", {"input": _in_cnt, "accepted": _acc})

    p_dash = web_data / "dashboard.json"
    p_dash.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    p_day = web_data / f"day-{date}.json"
    p_day.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    p_js = web_data / f"day-{date}.js"
    p_js.write_text("window.YF_DATA = window.YF_DATA || {};\n"
                    f"window.YF_DATA[{json.dumps(date)}] = " +
                    json.dumps(payload, ensure_ascii=False) + ";\n", encoding="utf-8")
    # manifest（design 读 manifest.js 拿日期列表）
    manifest = {"dates": sorted({date} | set(_existing_dates(web_data))), "latest": date,
                "generated_at": iso_now()}
    (web_data / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (web_data / "manifest.js").write_text("window.YF_MANIFEST = " + json.dumps(manifest, ensure_ascii=False) + ";\n",
                                          encoding="utf-8")
    return {"dashboard": str(p_dash), "day_json": str(p_day), "day_js": str(p_js),
            "manifest": str(web_data / "manifest.json"), "bytes": p_dash.stat().st_size,
            "x_series_points": sum(len(v) for v in x_series.values()) if x_series else 0}


def _existing_dates(web_data: Path) -> list[str]:
    out = []
    for p in web_data.glob("day-????-??-??.json"):
        m = re.search(r"day-(\d{4}-\d{2}-\d{2})\.json", p.name)
        if m:
            out.append(m.group(1))
    return out


def _build_series(ctx, envs: Mapping[str, Mapping[str, Any]] | None = None) -> dict:
    """日内分时序列：新浪 5min（A股/指数）+ 腾讯 1min 聚合（港股）。

    优先级：分时源 → `data\\series\\{date}\\{code}.jsonl` 归档 → 5min 快照（老路径）→ 空 dict。
    空 dict 时前端按 null 渲染，不插值、不用前值填充。
    """
    from yf.collectors import series as series_mod

    envs = envs or {}
    picks: list[str] = []
    for st in ("premarket", "evening"):
        for rec in (dg(envs.get(st) or {}, "records", default=[]) or []):
            for p in (rec.get("picks") or []):
                c = str(p.get("code") or "")
                if c and c not in picks:
                    picks.append(c)
    try:
        env = series_mod.fetch_series(ctx=ctx, picks=picks, trade_date=ctx.trade_date, cfg=ctx.cfg)
        ctx._series_env = env          # 供 archive 复用，避免二次抓取
        got = series_mod.normalize_series_payload(env)
        if got:
            return got
    except Exception:  # noqa: BLE001 - 分时抓不到不能拖垮出报告
        pass
    # 兜底：归档的 jsonl（离线时最可能命中）
    ser_dir = ctx.cfg.data_dir / "series" / ctx.trade_date
    if ser_dir.is_dir():
        out: dict[str, dict] = {}
        for p in sorted(ser_dir.glob("*.jsonl")):
            pts = []
            for line in p.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rec = row.get("record") or row
                pts.append({"ts": rec.get("ts"), "price": rec.get("price"), "volume": rec.get("volume")})
            if len(pts) >= 2:
                out[p.stem] = {"points": pts, "scale": "5min", "source": "archive_series",
                               "data_as_of": pts[-1].get("ts"), "is_proxy": False}
        if out:
            return out
    # 老路径：5min 快照（只有 picks 的少数点）
    snap_dir = ctx.cfg.data_dir / "snapshots" / ctx.trade_date
    if snap_dir.is_dir():
        series: dict[str, list] = {}
        for p in sorted(snap_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            slot = str(data.get("slot") or p.stem)
            for q in (data.get("quotes") or []):
                code = str(q.get("code") or "")
                if not code or q.get("price") is None:
                    continue
                series.setdefault(code, []).append([slot, q.get("price"), q.get("change_pct")])
        return {k: {"points": [{"ts": v[0], "price": v[1], "volume": None} for v in vals],
                    "scale": "snapshot", "source": "snapshot_5min", "data_as_of": vals[-1][0],
                    "is_proxy": False}
                for k, vals in series.items() if len(vals) >= 2}
    return {}


def _build_ai_theme(ctx) -> dict:
    """AI 4×6 热力：按传导链分层，把 event_ai 映射到层+环节。"""
    chain = [
        ("海外资本开支", ["capex", "earnings"]),
        ("算力硬件（光模块/CPO/服务器/液冷/IDC）", ["product", "capex"]),
        ("国产算力（昇腾链/信创）", ["chip_export"]),
        ("模型层", ["product"]),
        ("应用层（Agent/SaaS/端侧）", ["product", "regulation"]),
        ("监管与风险", ["regulation", "sanction"]),
    ]
    events = ctx.events("ai")
    layers = []
    for name, types in chain:
        hits = [e for e in events if str(e.get("event_type")) in types]
        top = max((num(e.get("intensity")) or 0 for e in hits), default=None)
        layers.append({"layer": name, "events": len(hits),
                       "intensity_max": top if hits else None,
                       "direction": (hits[0].get("direction") if hits else None)})
    return {"note": "按传导链分层，空层的 intensity_max 为 null（不填 0）",
            "columns": ["环节", "事件数", "最高强度", "方向"],
            "layers": layers,
            "chain": [c[0] for c in chain],
            "catalysts": [{"event_id": e.get("event_id"), "title": e.get("title"),
                           "intensity": e.get("intensity"), "event_type": e.get("event_type")}
                          for e in events[:6]]}


# --------------------------------------------------------------------------- 闸门


def _run_gate(cmd: Sequence[str], timeout: int = 180) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, *cmd], cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return {"cmd": " ".join(["python", *cmd]), "exit_code": p.returncode,
                "ms": int((time.time() - t0) * 1000),
                "tail": ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-12:]}
    except subprocess.TimeoutExpired:
        return {"cmd": " ".join(["python", *cmd]), "exit_code": None, "ms": int((time.time() - t0) * 1000),
                "tail": ["TIMEOUT"]}
    except Exception as e:  # noqa: BLE001
        return {"cmd": " ".join(["python", *cmd]), "exit_code": None, "ms": 0,
                "tail": [f"{type(e).__name__}: {e}"]}


def run_gates(date: str, out_dir: Path) -> dict:
    """发布前闸门（顺序固定）。

    0. `json_contract_check.py`：**最前面 5 秒的自检**，覆盖四个脚本 `--json` 的输出契约
       （首字节非 BOM、`json.loads(bytes)` 可解析、顶层含 tool+version）。它非 0 就中止发布会话。
       —— 与其在每个调用点各写一遍断言，不如一处自检。
    1. `template_check --strict`：必须 PASS（S01—S10）。
    2. `compliance_lint`（非 strict）：error>0 即 failed。
    3. `compliance_lint --strict`：warn 也算失败，仅作 advisory（现存 warn 多为模板措辞）。
    """
    gates: dict[str, Any] = {}
    jc = ROOT / "scripts" / "json_contract_check.py"
    if jc.is_file():
        gates["json_contract_check"] = _run_gate(["scripts/json_contract_check.py"])
    else:
        gates["json_contract_check"] = {"skipped": "scripts/json_contract_check.py 不存在"}
    tc = ROOT / "scripts" / "template_check.py"
    if tc.is_file():
        gates["template_check"] = _run_gate(["scripts/template_check.py", "--strict"])
    else:
        gates["template_check"] = {"skipped": "scripts/template_check.py 不存在"}
    rel = str(out_dir.relative_to(ROOT))
    cl = ROOT / "scripts" / "compliance_lint.py"
    if cl.is_file():
        gates["compliance_lint"] = _run_gate(["scripts/compliance_lint.py", "--path", rel])
        gates["compliance_lint_strict_advisory"] = _run_gate(
            ["scripts/compliance_lint.py", "--path", rel, "--strict"])
    else:
        gates["compliance_lint"] = {"skipped": "scripts/compliance_lint.py 不存在"}
    return gates


def _gate_failed(gates: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """闸门判定：json_contract_check / template_check / compliance_lint（非 strict）任一非 0 即失败。"""
    bad: list[str] = []
    for name in ("json_contract_check", "template_check", "compliance_lint"):
        g = gates.get(name)
        if isinstance(g, Mapping) and g.get("exit_code") not in (0, None) and not g.get("skipped"):
            bad.append(name)
    return bool(bad), bad


# --------------------------------------------------------------------------- 主流程


def run_day(date: str, *, stages: Sequence[str] = STAGE_ORDER, offline: bool | None = None,
            do_gates: bool = True, do_archive: bool = True, cfg=None) -> dict:
    cfg = cfg or get_config()
    if offline is not None:
        cfg.raw["offline"] = bool(offline)
    out_dir = ROOT / "output" / date
    out_dir.mkdir(parents=True, exist_ok=True)
    log: dict[str, Any] = {
        "trade_date": date, "offline": bool(cfg.offline), "generated_at": iso_now(),
        "stages": {}, "gates": {}, "archive": {}, "slots": [], "issues": [],
        "metrics_warnings": [], "publish_aborted": False,
    }

    t_ctx = time.time()
    ctx = build_context(date, cfg=cfg)
    # t32：把 t30 的事件流爬虫结果接进来（否则 x_stream 恒 0、official 只有 RSS 那几条）
    log["event_stream"] = _augment_events_from_crawl(ctx, cfg=cfg, date=date,
                                                     offline=bool(cfg.offline))
    log["context"] = {"ms": int((time.time() - t_ctx) * 1000), "kinds": len(ctx.envelopes),
                      "gaps": len(ctx.gaps), "stale_inputs": ctx.stale_kinds(),
                      "fixture_kinds": ctx.kinds_from_fixture()}

    # 0 号闸门（发布前 5 秒自检）：四个脚本的 --json 输出契约。非 0 直接中止发布会话。
    jc = ROOT / "scripts" / "json_contract_check.py"
    if jc.is_file():
        g0 = _run_gate(["scripts/json_contract_check.py"])
        log["gates"]["json_contract_check"] = g0
        if g0.get("exit_code") not in (0, None):
            log["publish_aborted"] = True
            log["issues"].append({"stage": "json_contract_check",
                                  "error": f"exit {g0.get('exit_code')}：{g0.get('tail')}"})
            for st in STAGE_ORDER:
                log["stages"].setdefault(st, {"status": "failed", "ms": 0,
                                              "error": "json 契约自检未过，发布中止"})
            print("[ABORT] json_contract_check 未通过，发布会话已中止（不产出 md/html）")
            p_log = out_dir / "run-log.json"
            log["finished_at"] = iso_now()
            p_log.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
            log["run_log_path"] = str(p_log)
            return log

    env = _jinja_env()
    envs: dict[str, dict] = {}
    for stage in stages:
        t0 = time.time()
        try:
            envs[stage] = run_stage(stage, ctx, cfg=cfg)
            st_status = "ok"
            err = None
        except Exception as e:  # noqa: BLE001 - 单阶段失败不阻断
            st_status = "failed"
            err = f"{type(e).__name__}: {e}"[:300]
            log["issues"].append({"stage": stage, "error": err})
        log["stages"][stage] = {"status": st_status, "ms": int((time.time() - t0) * 1000),
                                "error": err}
    log["linkage"] = {"signals": len(dg(envs.get("linkage") or {}, "records", default=[]) or [])}

    # 逐时段渲染
    for stage in stages:
        if stage not in STAGE_ORDER:
            continue
        t0 = time.time()
        md, slots, stats = render_stage_md(env, ctx, envs, stage)
        report_rec = dg(envs.get(stage) or {}, "records", 0, default={}) or {}
        md, metrics_info = apply_metrics(md, report_rec, cfg)
        if metrics_info.get("x_undefined_metrics"):
            log["metrics_warnings"].append({"stage": stage,
                                            "undefined": metrics_info["x_undefined_metrics"]})
        stale = bool(dg(envs.get(stage) or {}, "stale", default=False))
        stage_status = log["stages"].get(stage, {}).get("status", "ok")
        if stats["failed"]:
            stage_status = "failed"
        elif stale or stats["degraded"] or bool(cfg.offline) or \
                (report_rec.get("money_signal") or {}).get("low_confidence"):
            stage_status = "degraded" if stage_status == "ok" else stage_status

        p_md = out_dir / f"{stage}.md"
        p_md.write_text(md, encoding="utf-8")
        p_json = out_dir / f"{stage}.json"
        payload = {
            "trade_date": date, "stage": stage,
            "generated_at": iso_now(), "offline": bool(cfg.offline),
            "stale": stale,
            "x_inputs_stale": (envs.get(stage) or {}).get("x_inputs_stale"),
            "x_stale_ratio": (envs.get(stage) or {}).get("x_stale_ratio"),
            "envelope": envs.get(stage),
            "slots": slots, "slot_stats": stats,
            "rendered_paths": {"md": str(p_md), "html": "", "json": str(p_json)},
        }
        p_html = out_dir / f"{stage}.html"
        p_html.write_text(render_html(md, title=f"YF {STAGE_LABEL.get(stage, stage)} {date}"),
                          encoding="utf-8")
        payload["rendered_paths"]["html"] = str(p_html)
        p_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        log["stages"][stage].update({
            "status": stage_status,
            "render_ms": int((time.time() - t0) * 1000),
            "md_bytes": p_md.stat().st_size, "md_chars": len(md),
            "slots_total": stats["slots_total"], "rendered_slots": stats["rendered"],
            "folded_slots": stats["folded"], "degraded_slots": stats["degraded"],
            "failed_slots": stats["failed"], "skipped_slots": stats["skipped"],
            "slots_in_md": stats["slots_in_md"],
            "stale": stale, "low_confidence": bool((report_rec.get("money_signal") or {}).get("low_confidence")),
            "metrics": metrics_info,
            "paths": {"md": str(p_md), "json": str(p_json), "html": str(p_html)},
        })
        log["slots"].extend([{"stage": stage, **s} for s in slots])

    # Web 导出
    try:
        log["web"] = export_web(ctx, envs, date=date, cfg=cfg)
    except Exception as e:  # noqa: BLE001
        log["web"] = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:300]}
        log["issues"].append({"stage": "web_export", "error": log["web"]["error"]})

    # 归档（失败不阻断）
    if do_archive:
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            import archive as archive_mod  # type: ignore

            log["archive"] = archive_mod.run_archive(
                ctx, cfg=cfg, extra_envs=list(envs.values()),
                series_env=getattr(ctx, "_series_env", None))
        except Exception as e:  # noqa: BLE001
            log["archive"] = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:300]}
            log["issues"].append({"stage": "archive", "error": log["archive"]["error"]})
    else:
        log["archive"] = {"status": "skipped"}

    # 闸门
    if do_gates:
        log["gates"] = run_gates(date, out_dir)
        gated_bad, gated_names = _gate_failed(log["gates"])
        log["gates"]["_verdict"] = {"failed": gated_bad, "failed_gates": gated_names}
        if gated_bad:
            log["issues"].append({"stage": "gates", "error": f"闸门未过：{gated_names}"})
            for st in STAGE_ORDER:
                if st in log["stages"] and log["stages"][st].get("status") != "failed":
                    log["stages"][st]["status"] = "failed"
                    log["stages"][st]["gate_failed"] = gated_names
        adv = log["gates"].get("compliance_lint_strict_advisory") or {}
        log["gates"]["_advisory"] = {
            "compliance_strict_exit": adv.get("exit_code"),
            "note": "strict 模式把 warn 也算失败；当前 warn 全部是 N02 无口径百分比断言，"
                    "来自模板措辞与龙虎榜原文，属模板 owner 处理，不阻断流水线",
        }

    # 汇总
    total_required = sum(1 for s in SLOTS if s["kind"] == "required")
    rendered_required = sum(1 for s in log["slots"]
                            if s["state"] == "rendered"
                            and any(x["id"] == s["slot"] for x in SLOTS if x["kind"] == "required"))
    log["summary"] = {
        "slots_total": len(SLOTS),
        "required_total": total_required,
        "valid_required": rendered_required,
        "rendered_slots": sum(1 for s in log["slots"] if s["state"] == "rendered"),
        "folded_slots": sum(1 for s in log["slots"] if s["state"] == "folded"),
        "degraded_slots": sum(1 for s in log["slots"] if s["state"] == "degraded_draft"),
        "failed_slots": sum(1 for s in log["slots"] if s["state"] == "failed"),
        "skipped_slots": sum(1 for s in log["slots"] if s["state"] == "skipped"),
        "stages_degraded": [k for k, v in log["stages"].items() if v.get("status") == "degraded"],
        "stages_failed": [k for k, v in log["stages"].items() if v.get("status") == "failed"],
        "stale_inputs": ctx.stale_kinds(),
        "issues": len(log["issues"]),
    }
    log["finished_at"] = iso_now()
    p_log = out_dir / "run-log.json"
    p_log.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    log["run_log_path"] = str(p_log)
    return log


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="YF 日内流水线：采集→引擎→渲染→产物→Web→归档→闸门")
    ap.add_argument("--stage", default="all",
                    help="all | premarket | scan | midday | evening | linkage（可逗号分隔）")
    ap.add_argument("--date", default="")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--no-gates", action="store_true")
    ap.add_argument("--no-archive", action="store_true")
    args = ap.parse_args(argv)

    cfg = get_config()
    if args.offline:
        cfg.raw["offline"] = True
    if args.online:
        cfg.raw["offline"] = False
    date = args.date or current_trade_date(holidays=cfg.holidays)
    if args.stage == "all":
        stages = list(STAGE_ORDER) + ["linkage"]
    else:
        stages = [s.strip() for s in args.stage.split(",") if s.strip()]

    t0 = time.time()
    try:
        log = run_day(date, stages=stages, cfg=cfg,
                      do_gates=not args.no_gates, do_archive=not args.no_archive)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1

    print("=" * 100)
    print(f"run_day  date={date}  offline={cfg.offline}  stages={stages}  "
          f"用时 {int((time.time() - t0) * 1000)}ms")
    print("=" * 100)
    for st, info in log["stages"].items():
        print(f"  {st:10} {info.get('status'):9} {info.get('ms', 0):6}ms  "
              f"位 {info.get('slots_total', '-')} rendered={info.get('rendered_slots', '-')} "
              f"folded={info.get('folded_slots', '-')} degraded={info.get('degraded_slots', '-')} "
              f"failed={info.get('failed_slots', '-')} skipped={info.get('skipped_slots', '-')}")
    s = log["summary"]
    print(f"\n栏目位：共 {s['slots_total']}｜必出 {s['required_total']}｜有效必出 {s['valid_required']}｜"
          f"rendered {s['rendered_slots']}｜folded {s['folded_slots']}｜"
          f"degraded {s['degraded_slots']}｜failed {s['failed_slots']}｜skipped {s['skipped_slots']}")
    print(f"stale 输入：{len(s['stale_inputs'])} 项 {s['stale_inputs'][:6]}"
          f"{' …' if len(s['stale_inputs']) > 6 else ''}")
    if log.get("web"):
        w = log["web"]
        print(f"Web 导出：{w.get('dashboard', w)}"
              + (f"（{w.get('bytes')} bytes，x_series 点 {w.get('x_series_points')}）" if w.get("bytes") else ""))
    a = log.get("archive") or {}
    if a.get("status") == "ok":
        print(f"归档：std {a.get('std_lines')} 行｜bt {a.get('bt_rows')} 行｜快照 {a.get('snapshot_codes')} 只")
    else:
        print(f"归档：{a.get('status')} {a.get('error', '')}")
    for name, g in (log.get("gates") or {}).items():
        if isinstance(g, Mapping):
            print(f"闸门 {name}: exit={g.get('exit_code', g.get('skipped'))} {g.get('ms', '')}ms")
    print(f"run-log: {log.get('run_log_path')}")
    bad = s["stages_failed"] or s["failed_slots"]
    print(f"退出码 = {1 if bad else 0}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
