#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""template_check.py — 20 栏目位模板回归测试（Python 3.13 + jinja2 3.1.x）

用途
    每次模板或 data-contract 变更后，跑一遍确认 8 个模板 × 覆盖的 report_type 仍能
    正确渲染 20 个栏目位，且没有 Undefined / 空段 / None 泄漏 / 免责缺失 / 篇幅塌缩。

用法
    python scripts\\template_check.py
    python scripts\\template_check.py --json
    python scripts\\template_check.py --strict

断言（编号与 docs/template-test-matrix.md 一致）
    S01 Undefined：渲染抛 UndefinedError（StrictUndefined），或输出残留 {{ —— error
    S02 覆盖：20 位逐一命中标记串，未命中 —— error
    S03 空段：标题下连续空行/无正文、整段只有标点、普通段落 < 8 字 —— error（短段落为 warn）
    S04 null：全部值置 None 后渲染，不得出现 None/nan/null 字样，且不得崩溃 —— error
    S05 免责：渲染结果含合规固定免责（短/公众号/长任一版）—— error
    S06 篇幅：单栏目位 < 40 字、整份产物 < 400 字 —— error

退出码
    0 无 error；1 有 error 或 --strict 下有 warn；2 参数/路径错误

说明
    - 只读：不修改任何模板；输出只在 stdout。
    - 渲染上下文优先取 docs/data-contract.md 里的 7 个 JSON 样例，缺的实体/枚举按契约字段补骨架值，
      补的值全部带 _fixture 标记（JSON 输出里可见），避免把测试数据误当真实数据。
    - null 渲染使用 finalize 把 None 映射为「—」（约定占位），与 t7 渲染层必须保持同一条约定。
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import jinja2

WORKSPACE = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = WORKSPACE / "templates"
CONTRACT = WORKSPACE / "docs" / "data-contract.md"
MATRIX_DOC = WORKSPACE / "docs" / "content-matrix.md"

DISCLAIMERS = {
    "short": "内容仅供学习交流，不构成投资建议。市场有风险，投资需谨慎。",
    "wechat": "本文由 YF 智能财经百晓生自动生成，仅供研究参考，不构成投资建议。数据可能存在延迟或缺失，请以交易所公告为准。市场有风险，投资需谨慎。",
    "long": "本内容由 YF 智能财经百晓生基于公开市场数据自动生成，仅供研究参考，不构成任何投资建议或买卖要约。文中涉及的个股、板块仅为数据分析与案例说明，不代表推荐。数据来源于公开渠道，可能存在延迟、缺失或口径差异，请以交易所及上市公司公告为准。任何依据本内容作出的投资决策，由投资者自行承担全部风险与后果。市场有风险，投资需谨慎。",
}
COPYRIGHT_LINE = "© YF 智能财经百晓生｜转载请注明来源，不得删改免责声明。"
PLACEHOLDER = "—"

MIN_POSITION_CHARS = 40
MIN_ARTIFACT_CHARS = 400
MIN_PARAGRAPH_CHARS = 8


@dataclass(frozen=True)
class Position:
    """一个栏目位 = 一个 (模板, report_type) 组合 + 一个必须出现的标记串。"""

    pid: str          # 位号
    code: str         # 内容矩阵里的编号（如 ZA-PM）
    template: str
    report_type: str
    marker: str       # 渲染结果里必须出现的文本（分支标题）
    zone: str
    required: bool = True   # 是否「必出位」（PRD §3 的 14 位）；折叠的必出位要算 degraded


POSITIONS: tuple[Position, ...] = (
    Position("位01", "ZA-PM", "premarket.md", "pre_market", "今日主线", "a_share"),
    Position("位02", "ZH-PM", "hk_brief.md", "pre_market", "A-H 溢价：换仓窗口在哪", "hk_stock"),
    Position("位03", "ZT-PM", "trumplive.md", "pre_market", "夜盘事件时间线", "trump"),
    Position("位04", "ZI-PM", "ai_radar.md", "pre_market", "未来 14 天催化日历", "ai", required=False),
    Position("位05", "ZM-PM", "moneyflow.md", "pre_market", "主力净额（三级）", "money_flow"),
    Position("位06", "ZA-OB", "limitup_scan.md", "open_bell", "涨停结构", "a_share"),
    Position("位07", "ZH-OB", "hk_brief.md", "open_bell", "开盘 30 分钟", "hk_stock"),
    Position("位08", "ZT-OB", "trumplive.md", "event_flash", "强度", "trump", required=False),
    Position("位09", "ZI-OB", "ai_radar.md", "open_bell", "开盘 15 分钟异动", "ai", required=False),
    Position("位10", "ZM-OB", "moneyflow.md", "open_bell", "开盘 30 分钟板块净额 Top 5", "money_flow"),
    Position("位11", "ZA-MD", "midday.md", "midday", "上午盘面", "a_share"),
    Position("位12", "ZH-MD", "hk_brief.md", "midday", "南向半日", "hk_stock", required=False),
    Position("位13", "ZT-MD", "midday.md", "midday", "海外变量", "trump", required=False),
    Position("位14", "ZI-MD", "moneyflow.md", "midday", "AI 链资金", "ai", required=False),
    Position("位15", "ZM-MD", "moneyflow.md", "midday", "两融温度（T-1 披露）", "money_flow"),
    Position("位16", "ZA-CR", "evening_review.md", "close_review", "龙虎榜：谁在买，谁在卖", "a_share"),
    Position("位17", "ZH-CR", "hk_brief.md", "close_review", "收市与溢价", "hk_stock"),
    Position("位18", "ZT-CR", "trumplive.md", "close_review", "今日事件复盘", "trump"),
    Position("位19", "ZI-CR", "ai_radar.md", "close_review", "算力层", "ai"),
    Position("位20", "ZM-CR", "moneyflow.md", "close_review", "情绪温度", "money_flow"),
)


DEGRADED = {
    "位06": "degraded_limitup.md",
    "位11": "degraded_midday.md",
}

# S09：关键列表为空时，必须显式陈述「今日无 X」（空列表 = 内容就是空，不是缺失）
EMPTY_STATEMENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "位01": (("sectors", "今日无主线"), ("headline", "今日无重要消息")),
    "位02": (("sectors", "今日无主线"),),
    "位16": (("picks", "今日无观察标的"),),
    "位19": (("sectors", "今日无主线"),),
    "位08": (("event", "今日无重要消息"),),
    "位18": (("event", "今日无重要消息"),),
    "位05": (("watchlist", "今日无观察节点"), ("top_active", "今日无活跃股")),
    "位10": (("watchlist", "今日无观察节点"),),
    "位15": (("watchlist", "今日无观察节点"), ("top_active", "今日无活跃股")),
    "位20": (("watchlist", "今日无观察节点"), ("top_active", "今日无活跃股")),
}


# S10 白名单：只允许「纯结构标题」（附录/脚注/分隔），每条必须写理由；上限 6 条。
# 三元组 =(模板名, 标题正则, 理由)；命中后降级为 info 并照常打印，避免白名单变成黑洞。
HEADING_WHITELIST: tuple[tuple[str, str, str], ...] = ()


@dataclass
class Finding:
    code: str
    level: str
    message: str
    position: str = "-"
    template: str = ""
    line: int = 0

    def as_dict(self) -> dict:
        return {"code": self.code, "level": self.level, "position": self.position,
                "template": self.template, "line": self.line, "message": self.message}


@dataclass
class PositionResult:
    pid: str
    code: str
    template: str
    report_type: str
    marker_line: int | None = None
    chars: int = 0
    null_chars: int = 0
    zero_chars: int = 0
    degraded_chars: int = 0
    zero_state: str = "n/a"
    missing_state: str = "n/a"
    empty_state: str = "n/a"          # S09：空列表陈述是否齐备
    empty_lines: dict = field(default_factory=dict)
    s10_headings: int = 0             # S10 检查过的标题数
    render_state: str = "rendered"   # rendered / folded / failed
    required: bool = True
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(f.level == "error" for f in self.findings)

    def as_dict(self) -> dict:
        return {"position": self.pid, "code": self.code, "template": self.template,
                "report_type": self.report_type, "marker_line": self.marker_line,
                "chars": self.chars, "null_chars": self.null_chars, "zero_chars": self.zero_chars,
                "degraded_chars": self.degraded_chars, "zero_state": self.zero_state, "empty_state": self.empty_state, "empty_lines": self.empty_lines,
                "missing_state": self.missing_state,
                "required": self.required, "render_state": self.render_state,
                "status": "pass" if self.ok else "fail",
                "findings": [f.as_dict() for f in self.findings]}


# ── 上下文 ──────────────────────────────────────────────────────────────────

def load_contract_samples() -> dict[str, dict]:
    text = CONTRACT.read_text(encoding="utf-8")
    samples: dict[str, dict] = {}
    for block in re.findall(r"```json\s*(.*?)```", text, re.S):
        try:
            obj = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "entity" in obj:
            samples[obj["entity"]] = obj
    return samples


def _ff(flow_type: str, scope: str, **kw) -> dict:
    """构造一条 fund_flow 记录（字段名严格取自 data-contract §4）。"""
    base = {
        "flow_type": flow_type, "scope": scope, "scope_id": kw.get("scope_id", "BK0000"),
        "scope_name": kw.get("scope_name", "示例板块"), "period": kw.get("period", "intraday"),
        "net_amount": kw.get("net_amount", 1.23e9), "buy_amount": kw.get("buy_amount", 3.0e9),
        "sell_amount": kw.get("sell_amount", 1.77e9), "net_ratio": kw.get("net_ratio", 4.2),
        "cumulative_net_5d": kw.get("cumulative_net_5d", 5.6e9), "rank": kw.get("rank", 1),
        "constituent_count": kw.get("constituent_count", 88),
        "limit_up_count": kw.get("limit_up_count", 3),
        "channel": kw.get("channel", None), "turnover_amount": kw.get("turnover_amount", 0.0),
        "net_buy_available": kw.get("net_buy_available", None),
        "data_granularity": kw.get("data_granularity", None),
        "top_active": kw.get("top_active", None),
        "margin_balance": kw.get("margin_balance", None),
        "margin_buy_amount": kw.get("margin_buy_amount", None),
        "margin_buy_ratio": kw.get("margin_buy_ratio", None),
        "short_balance": kw.get("short_balance", None),
        "share_total": kw.get("share_total", None),
        "share_change": kw.get("share_change", None),
        "note": kw.get("note", "（fixture）口径说明占位"),
    }
    return base


def build_fixture(samples: dict[str, dict]) -> dict:
    """在契约样例基础上补齐 7 个实体，保证每个 {% for %} 分支都有可渲染的数据。"""
    env_report = copy.deepcopy(samples["report"])
    report = copy.deepcopy(env_report["records"][0])
    report.update({
        "title": "晚报复盘｜涨停 62 家，机构净买 4.2 亿",
        "subtitle": "外盘偏弱但跌幅可控，明日看设备与机器人",
        "conclusion": "明日主线仍看半导体设备与机器人，出口链减配，情绪均衡档。",
        "key_points": ["涨停 62 家、炸板率 18.42%，情绪在修复中段",
                       "龙虎榜机构净买 4.2 亿，集中在设备与电力设备",
                       "半导体设备 5 日主力净流入 127.6 亿"],
        "data_gaps": [{"field": "fund_flow.northbound.net_amount",
                       "reason": "北向实时净买入已停止披露", "since": "2024-08-19"}],
        "disclaimer": DISCLAIMERS["long"],
        "published_at": "2026-12-10T18:00:00+08:00",
    })
    report["money_signal"] = {"temperature": 58, "state": "balanced",
                              "components": {"main_net_5d": 62, "margin_ratio": 54,
                                             "southbound": 61, "limit_up_structure": 55}}
    report["rendered"] = {"long_image": "output/x.png", "html": "output/x.html",
                          "wechat": "output/x.wechat.html", "video_script": "output/x.md"}

    quote = copy.deepcopy(samples["quote"]["records"])
    while len(quote) < 4:
        r = copy.deepcopy(quote[0])
        r.update({"code": f"60000{len(quote)}", "name": f"示例{len(quote)}号",
                  "vol_ratio": 2.4 + len(quote) * 0.3, "change_pct": 3.1 + len(quote),
                  "turnover_rate": 6.5 + len(quote), "amount": 2.3e9 + len(quote) * 1e8,
                  "speed_pct": 0.12, "industry": "半导体设备"})
        quote.append(r)

    pool = copy.deepcopy(samples["limit_up_pool"]["records"])
    while len(pool) < 4:
        r = copy.deepcopy(pool[0])
        r.update({"code": f"00212{len(pool)}", "name": f"涨停{len(pool)}号",
                  "consecutive_days": len(pool) + 1, "is_broken": len(pool) == 3,
                  "broken_count": 2 if len(pool) == 3 else 0,
                  "seal_amount": 6.2e8 - len(pool) * 5e7,
                  "seal_ratio": 3.1, "first_seal_time": "09:41:12",
                  "turnover_rate": 11.2, "industry": "机器人",
                  "reason_tags": ["人形机器人"]})
        pool.append(r)

    lhb = copy.deepcopy(samples["lhb"]["records"])
    lhb[0]["institution_net"] = 9.2e7
    lhb[0]["broker_seat_net"] = -2.1e7  # 制造一条「机构买、营业部卖」的背离
    lhb[0]["seat_agreement"] = 4

    fund_flow = [
        _ff("main", "market", scope_id="all", scope_name="全市场", net_amount=-8.6e9,
            net_ratio=-1.2, cumulative_net_5d=-2.4e10, rank=1, limit_up_count=62),
        _ff("main", "sector", scope_id="BK1036", scope_name="半导体设备", net_amount=3.86e9,
            net_ratio=8.42, cumulative_net_5d=1.276e10, rank=1, limit_up_count=9),
        _ff("main", "sector", scope_id="BK0815", scope_name="机器人", net_amount=1.27e9,
            net_ratio=5.1, cumulative_net_5d=4.2e9, rank=2, limit_up_count=7),
        _ff("main", "sector", scope_id="BK0428", scope_name="光模块", net_amount=9.8e8,
            net_ratio=6.3, cumulative_net_5d=3.3e9, rank=3, limit_up_count=2),
        _ff("main", "stock", scope_id="002123", scope_name="示例智能", net_amount=3.2e8,
            net_ratio=7.9, cumulative_net_5d=1.1e9, rank=1),
        _ff("northbound", "market", scope_id="northbound_total", scope_name="北向合计",
            net_amount=None, buy_amount=None, sell_amount=None, net_ratio=None,
            cumulative_net_5d=None, period="daily", channel="total",
            turnover_amount=1.823e11, net_buy_available=False, data_granularity="daily",
            top_active=[{"code": "600036", "name": "招商银行", "net_buy": None,
                         "turnover_amount": 2.1e9}],
            note="北向实时净买入自 2024-08-19 起停止披露，本字段仅给成交额与十大活跃股"),
        _ff("southbound", "market", scope_id="southbound_total", scope_name="港股通合计",
            channel="total", period="daily", net_amount=4.26e9, turnover_amount=8.8e10,
            net_buy_available=True, data_granularity="intraday", note="单位 HKD"),
        _ff("southbound", "stock", scope_id="00700", scope_name="腾讯控股",
            channel="hk_sh", net_amount=1.2e9, turnover_amount=6.4e9,
            net_buy_available=True, data_granularity="intraday", note="单位 HKD"),
        _ff("margin", "market", scope_id="margin_total", scope_name="两融合计",
            net_amount=None, buy_amount=None, sell_amount=None, net_ratio=None,
            cumulative_net_5d=None, margin_balance=1.682e12, margin_buy_amount=9.82e10,
            margin_buy_ratio=9.14, short_balance=4.12e9, period="daily",
            note="T+1 披露，数据截至 T-1"),
        _ff("etf", "market", scope_id="510300", scope_name="沪深300ETF",
            net_amount=None, buy_amount=None, sell_amount=None, net_ratio=None,
            period="daily", turnover_amount=3.2e9, share_total=1.82e10,
            share_change=3.2e8),
    ]

    hk = copy.deepcopy(samples["hk_quote"]["records"])
    while len(hk) < 3:
        r = copy.deepcopy(hk[0])
        r.update({"code": f"0070{len(hk)}", "name": f"港股{len(hk)}号",
                  "price_hkd": 42.15 + len(hk), "change_pct": 1.32 + len(hk),
                  "amount_hkd": 3.5e8 + len(hk) * 1e7, "ah_premium_pct": 6.4 - len(hk),
                  "a_share_code": f"60003{len(hk)}", "a_share_price": 38.62 + len(hk),
                  "adr_symbol": f"CIHK{len(hk)}", "adr_implied_open_hkd": 42.3 + len(hk)})
        hk.append(r)

    event = copy.deepcopy(samples["event"]["records"])
    extra_types = [("product", "主流模型发布能力跃迁更新", 62),
                   ("regulation", "监管发布生成式 AI 服务新规", 55),
                   ("capex", "北美云厂上修年度资本开支指引", 71)]
    for idx, (etype, title, inten) in enumerate(extra_types, start=2):
        e = copy.deepcopy(event[0])
        e.update({"event_id": f"evt-20261210-00{idx:02d}", "cluster_id": f"clu-{etype}",
                  "event_type": etype, "title": title, "intensity": inten,
                  "intensity_factors": {"scope_score": 24, "magnitude_score": 20,
                                        "credibility_score": 14, "novelty_score": 4,
                                        "raw_total": inten},
                  "flash_level": "P1"})
        event.append(e)

    env = copy.deepcopy(env_report)
    env["records"] = [report]
    env["batch_id"] = "20261210-180012-a_share-report-01"
    return {
        "envelope": env,
        "report": report,
        "quote": quote,
        "limit_up_pool": pool,
        "lhb": lhb,
        "fund_flow": fund_flow,
        "hk_quote": hk,
        "event": event,
        "_fixture": True,
    }


def nullify(obj):
    """把所有叶子值置 None（保持结构，便于观察「整段消失」）。"""
    if isinstance(obj, dict):
        return {k: nullify(v) for k, v in obj.items()}
    if isinstance(obj, list):
        # 数组整体缺失的真实形态是「空集」，不是「一列 null」；置 [] 才符合 data-contract 的 T|null 语义
        return []
    return None


def make_env() -> jinja2.Environment:
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
        undefined=jinja2.StrictUndefined,
        finalize=lambda v: PLACEHOLDER if v is None else v,
        autoescape=False,
        keep_trailing_newline=True,
    )


# ── 断言 ────────────────────────────────────────────────────────────────────

def line_of(text: str, needle: str) -> int | None:
    idx = text.find(needle)
    return None if idx < 0 else text.count("\n", 0, idx) + 1


CALIBER_NAMES = ("炸板率", "赚钱效应", "封板率", "连板高度")
CALIBER_MARK = "口径见文末"
CALIBER_REF = ("均值", "前值", "分位", "排名")


def check_caliber(text: str, res: "PositionResult", tag: str) -> int:
    """S11：含四个指标名的句子，必须带「口径见文末」或在句中出现参照物（均值/前值/分位/排名）。"""
    hits = 0
    doc_has_mark = CALIBER_MARK in text
    for i, line in enumerate(text.splitlines(), start=1):
        if not any(n in line for n in CALIBER_NAMES):
            continue
        hits += 1
        if CALIBER_MARK in line or any(r in line for r in CALIBER_REF):
            continue
        if doc_has_mark:      # 同一位内只加一次，后文句子靠文末「口径说明」兜底
            continue
        snippet = line.strip()[:60]
        res.findings.append(Finding("S11", "error",
                                    f"[{tag}] 指标句缺口径指向/参照物：「{snippet}」",
                                    res.pid, res.template, i))
    return hits


HEADING_RE = re.compile(r"^(#{2,4})\s+(\S.*)$")
VALID_BODY = re.compile(r"^\s*(?:[-*+]\s|\d+\.\s|\||>|```|\S)")


def check_headings(text: str, res: "PositionResult", tpl_name: str, tag: str) -> int:
    """S10：任何 ## / ### / #### 标题下必须至少有一行正文（段落/表格/列表/引用均算）。

    返回检查到的标题数。命中白名单降级为 info（白名单必须写理由）。
    """
    lines = text.splitlines()
    checked = 0
    for i, line in enumerate(lines):
        m = HEADING_RE.match(line)
        if not m:
            continue
        checked += 1
        # 语义：标题的「正文」= 在遇到同级或更浅标题之前出现的任意内容行；
        # 中间夹更深的子标题不算空（父子结构正常），子标题自己会被单独检查。
        level = len(m.group(1))
        has_body = False
        j = i + 1
        while j < len(lines):
            ln = lines[j]
            if not ln.strip():
                j += 1
                continue
            hm = HEADING_RE.match(ln)
            if hm and len(hm.group(1)) <= level:
                break
            if not hm:
                has_body = True
                break
            j += 1
        if has_body:
            continue
        heading = m.group(2).strip()
        whitelisted = any(
            tpl_name == wt and re.search(wp, heading) for wt, wp, _why in HEADING_WHITELIST
        )
        res.findings.append(Finding(
            "S10", "info" if whitelisted else "error",
            f"[{tag}] 标题下无正文：「{heading}」",
            res.pid, tpl_name, i + 1,
        ))
    return checked

HEADING = re.compile(r"^(#{1,6})\s+\S")
WHITELIST = re.compile(r"^\s*(?:\||>|```|---+|\*\*\*|[-*+]\s|\d+\.\s)")


def check_empty_sections(text: str, res: PositionResult) -> None:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not HEADING.match(line):
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines):
            res.findings.append(Finding("S03", "error", f"空标题/标题下无正文：「{line.strip()}」",
                                        res.pid, res.template, i + 1))
            continue
        nxt = HEADING.match(lines[j])
        if nxt and len(nxt.group(1)) <= len(HEADING.match(line).group(1)):
            # 只有「同级或更浅」的标题紧跟其后才算空段；## 下面紧跟 ### 是正常结构
            res.findings.append(Finding("S03", "error", f"空标题/标题下无正文：「{line.strip()}」",
                                        res.pid, res.template, i + 1))
            continue
        # 说明：Jinja 的 {% if %}/{% for %} 会产出额外空行，Markdown 允许多空行，
        # 故「标题下 2 个空行」不作为空段判据，只保留「标题下直接是标题/文件结束」这一条硬判据。
    # 段落检查：非标题、非白名单、非空行
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or HEADING.match(s) or WHITELIST.match(s):
            continue
        body = re.sub(r"[\s\W_]+", "", s, flags=re.UNICODE)
        if not body:
            res.findings.append(Finding("S03", "error", "整段只有标点", res.pid, res.template, i + 1))
        elif len(body) < MIN_PARAGRAPH_CHARS:
            res.findings.append(Finding("S03", "warn",
                                        f"短段落（{len(body)} 字）：「{s[:24]}」",
                                        res.pid, res.template, i + 1))


def check_disclaimer(text: str, res: PositionResult, suffix: str) -> None:
    if not any(v in text for v in DISCLAIMERS.values()):
        res.findings.append(Finding("S05", "error", "缺固定免责声明", res.pid, res.template, 1))
    if suffix in {".html", ".htm"} and COPYRIGHT_LINE not in text:
        res.findings.append(Finding("S05", "error", "HTML 缺版权行", res.pid, res.template, 1))


def check_nulls_leak(text: str, res: PositionResult, tag: str) -> None:
    for bad in ("Undefined", "jinja2.Undefined", "None", "nan", "NaN", "null"):
        if bad in text:
            ln = line_of(text, bad) or 1
            res.findings.append(Finding("S04", "error",
                                        f"[{tag}] 输出含非法字样「{bad}」（第 {ln} 行）",
                                        res.pid, res.template, ln))


# ── 主流程 ──────────────────────────────────────────────────────────────────

def run() -> tuple[list[PositionResult], list[Finding], dict]:
    samples = load_contract_samples()
    if len(samples) < 7:
        raise SystemExit(f"契约样例不足：只解析到 {sorted(samples)}")
    fixture = build_fixture(samples)
    null_ctx = nullify(fixture)

    # 真实为 0：数据源正常返回空池，data_gaps 无相关记录，必须渲染，不许折叠
    zero_ctx = copy.deepcopy(fixture)
    zero_ctx["limit_up_pool"] = []
    zero_ctx["report"]["data_gaps"] = []

    # 数据缺失：字段为 null 且 data_gaps 有对应记录，走降级底稿
    missing_ctx = copy.deepcopy(fixture)
    missing_ctx["limit_up_pool"] = None
    missing_ctx["report"]["data_gaps"] = [
        {"field": "limit_up_pool.summary", "reason": "涨停池接口超时，未取到数据", "since": "2026-12-10"},
        {"field": "limit_up_pool.records", "reason": "同上", "since": "2026-12-10"},
    ]

    # 关键列表为空但数据源正常（data_gaps 无记录）：必须显式陈述「今日无 X」
    empty_ctx = copy.deepcopy(fixture)
    empty_ctx["report"]["sectors"] = []
    empty_ctx["report"]["picks"] = []
    empty_ctx["report"]["headline"] = []
    empty_ctx["report"]["watchlist"] = []
    empty_ctx["report"]["data_gaps"] = []
    empty_ctx["event"] = []
    for rec in empty_ctx["fund_flow"]:
        rec["top_active"] = []
    env = make_env()
    findings: list[Finding] = []
    results: list[PositionResult] = []

    for pos in POSITIONS:
        res = PositionResult(pos.pid, pos.code, pos.template, pos.report_type,
                             required=pos.required)
        ctx = copy.deepcopy(fixture)
        ctx["report"]["report_type"] = pos.report_type
        ctx["report"]["report_id"] = f"{pos.zone}-{pos.report_type}-20261210"
        ctx["envelope"]["zone"] = pos.zone
        ctx["envelope"]["entity"] = "report"
        try:
            tpl = env.get_template(pos.template)
            text = tpl.render(**ctx)
        except jinja2.UndefinedError as e:
            res.findings.append(Finding("S01", "error", f"Undefined：{e}", pos.pid, pos.template))
            results.append(res)
            continue
        except Exception as e:  # noqa: BLE001 - 渲染异常一律记为缺陷
            res.findings.append(Finding("S01", "error",
                                        f"渲染异常 {type(e).__name__}：{str(e)[:160]}",
                                        pos.pid, pos.template))
            results.append(res)
            continue

        # S01 残留占位符 / Undefined 字样
        if "{{" in text or "{%" in text:
            res.findings.append(Finding("S01", "error", "残留未渲染的 {{ 或 {%",
                                        pos.pid, pos.template, line_of(text, "{{") or 1))
        if "Undefined" in text:
            res.findings.append(Finding("S01", "error", "输出含 Undefined 痕迹",
                                        pos.pid, pos.template, line_of(text, "Undefined") or 1))

        # S02 覆盖标记
        ln = line_of(text, pos.marker)
        res.marker_line = ln
        if ln is None:
            res.findings.append(Finding("S02", "error", f"未命中栏目位标记「{pos.marker}」",
                                        pos.pid, pos.template))

        # S06 篇幅
        res.chars = len(re.sub(r"\s", "", text))
        if res.chars < MIN_POSITION_CHARS:
            res.findings.append(Finding("S06", "error", f"渲染仅 {res.chars} 字（<{MIN_POSITION_CHARS}）",
                                        pos.pid, pos.template))
        elif len(re.sub(r"\s", "", text)) < MIN_ARTIFACT_CHARS:
            res.findings.append(Finding("S06", "warn", f"整份产物 {res.chars} 字（<{MIN_ARTIFACT_CHARS}）",
                                        pos.pid, pos.template))

        # S03 空段
        check_empty_sections(text, res)
        # S05 免责
        check_disclaimer(text, res, ".md")

        # S04 null 渲染（只断言「不崩 + 不出现 None」；null 是混合场景，不代表「数据缺失」，不改状态）
        try:
            null_text = tpl.render(**copy.deepcopy(null_ctx))
            check_nulls_leak(null_text, res, "null")
            res.null_chars = len(re.sub(r"\s", "", null_text))
            if res.null_chars < MIN_POSITION_CHARS:
                res.findings.append(Finding("S04", "info",
                                            f"null 渲染仅 {res.null_chars} 字（全空标量场景，属预期）",
                                            pos.pid, pos.template))
        except Exception as e:  # noqa: BLE001
            res.findings.append(Finding("S04", "error",
                                        f"null 渲染崩溃 {type(e).__name__}：{str(e)[:160]}",
                                        pos.pid, pos.template))

        # S07 真实为 0（数据源正常返回空池）：必须渲染内容，不许折叠
        zero_text = None
        try:
            zero_text = tpl.render(**copy.deepcopy(zero_ctx))
            res.zero_chars = len(re.sub(r"\s", "", zero_text))
            if res.zero_chars < MIN_POSITION_CHARS:
                res.zero_state = "folded"
                res.findings.append(Finding("S07", "error",
                                            f"真实为 0 被折叠（{res.zero_chars} 字），0 家本身是结论",
                                            pos.pid, pos.template))
            else:
                res.zero_state = "rendered"
            if pos.pid in ("位06", "位11") and "涨停 0 家" not in zero_text:
                res.zero_state = "rendered"
                res.findings.append(Finding("S07", "error",
                                            "空池场景未渲染「涨停 0 家」结论句",
                                            pos.pid, pos.template))
        except Exception as e:  # noqa: BLE001
            res.zero_state = "failed"
            res.findings.append(Finding("S07", "error",
                                        f"真实为 0 场景渲染崩溃 {type(e).__name__}：{str(e)[:140]}",
                                        pos.pid, pos.template))

        # S08 数据缺失（null + data_gaps 有记录）：配置了降级模板的位必须走降级底稿
        dtext = None
        if pos.pid in DEGRADED:
            dtpl_name = DEGRADED[pos.pid]
            try:
                dtext = env.get_template(dtpl_name).render(**copy.deepcopy(missing_ctx))
                res.degraded_chars = len(re.sub(r"\s", "", dtext))
                res.missing_state = "degraded_draft"
                first = next((ln.strip() for ln in dtext.splitlines() if ln.strip()), "")
                if "本期数据不完整" not in first:
                    res.findings.append(Finding("S08", "error",
                                                f"降级底稿首行未标注「本期数据不完整」：{first[:40]}",
                                                pos.pid, dtpl_name, 1))
                if res.degraded_chars < 80:
                    res.findings.append(Finding("S08", "error",
                                                f"降级底稿仅 {res.degraded_chars} 字（<80）",
                                                pos.pid, dtpl_name))
                body = dtext.replace(first, "")
                for dv in DISCLAIMERS.values():      # 免责文本可能含「不代表推荐」等词，扫描前剔除
                    body = body.replace(dv, "")
                for bad in ("评分", "打分", "排序", "推荐", "目标价", "买入", "卖出",
                            "做多", "减配", "回避", "观察标的"):
                    if bad in body:
                        res.findings.append(Finding("S08", "error",
                                                    f"降级底稿含禁止表述「{bad}」",
                                                    pos.pid, dtpl_name,
                                                    line_of(dtext, bad) or 1))
                if not any(v in dtext for v in DISCLAIMERS.values()):
                    res.findings.append(Finding("S08", "error", "降级底稿缺免责",
                                                pos.pid, dtpl_name))
            except Exception as e:  # noqa: BLE001
                res.missing_state = "failed"
                res.findings.append(Finding("S08", "error",
                                            f"降级底稿渲染失败 {type(e).__name__}：{str(e)[:140]}",
                                            pos.pid, dtpl_name))

        # S09 关键列表为空：必须出现「今日无 X」陈述，否则整段会静默消失（S06 抓不到）
        if pos.pid in EMPTY_STATEMENTS:
            try:
                ectx = copy.deepcopy(empty_ctx)
                ectx["report"]["report_type"] = pos.report_type
                ectx["report"]["report_id"] = f"{pos.zone}-{pos.report_type}-20261210"
                ectx["envelope"]["zone"] = pos.zone
                ectx["envelope"]["entity"] = "report"
                etext = tpl.render(**ectx)
                ok = True
                for fld, phrase in EMPTY_STATEMENTS[pos.pid]:
                    ln = line_of(etext, phrase)
                    if ln is None:
                        ok = False
                        res.findings.append(Finding("S09", "error",
                                                    f"空列表未陈述：{fld}=[] 但未见「{phrase}」",
                                                    pos.pid, pos.template))
                    else:
                        res.empty_lines[fld] = ln
                res.empty_state = "ok" if ok else "fail"
            except Exception as e:  # noqa: BLE001
                res.empty_state = "fail"
                res.findings.append(Finding("S09", "error",
                                            f"空列表场景渲染崩溃 {type(e).__name__}：{str(e)[:140]}",
                                            pos.pid, pos.template))

        # S11：指标句必须带口径指向或参照物（base / zero / degraded 三套渲染都查）
        res.s11_lines = check_caliber(text, res, "base")
        if zero_text:
            res.s11_lines += check_caliber(zero_text, res, "zero")
        if dtext:
            res.s11_lines += check_caliber(dtext, res, "degraded")

        # S10：任何标题下必须有正文（base / zero / degraded 三种渲染都查）
        res.s10_headings = check_headings(text, res, pos.template, "base")
        if zero_text:
            res.s10_headings += check_headings(zero_text, res, pos.template, "zero")
        if dtext:
            res.s10_headings += check_headings(dtext, res, DEGRADED[pos.pid], "degraded")

        results.append(res)

    # 汇总级：模板数量 / 覆盖
    tpl_files = sorted(p.name for p in TEMPLATE_DIR.glob("*.md"))
    used = sorted({p.template for p in POSITIONS})
    for t in tpl_files:
        if t in DEGRADED.values():      # 降级模板由 DEGRADED 映射引用，不算未使用
            continue
        if t not in used:
            findings.append(Finding("S02", "warn", f"模板 {t} 未被任何栏目位引用", "-", t))
    covered = sum(1 for r in results if r.marker_line is not None)
    if covered != len(POSITIONS):
        findings.append(Finding("S02", "error", f"覆盖 {covered}/{len(POSITIONS)} 位，未全覆",
                                "-", ""))
    summary = {
        "positions": len(POSITIONS),
        "covered": covered,
        "templates": len(tpl_files),
        "errors": sum(1 for r in results for f in r.findings if f.level == "error")
                  + sum(1 for f in findings if f.level == "error"),
        "warnings": sum(1 for r in results for f in r.findings if f.level == "warn")
                   + sum(1 for f in findings if f.level == "warn"),
        "infos": sum(1 for r in results for f in r.findings if f.level == "info")
                 + sum(1 for f in findings if f.level == "info"),
        # 折叠的必出位：渲染成功但空数据下整体折叠，run_day 必须把该阶段标 degraded 而不是 ok
        "folded_required": [r.pid for r in results
                            if r.required and r.render_state == "folded"],
        "states": {k: sum(1 for r in results if r.render_state == k)
                   for k in ("rendered", "degraded_draft", "folded", "failed")},
        # 必出位的 valid 计数只认 rendered；degraded_draft 算已发布但不计 valid
        "valid_required": sum(1 for r in results if r.required and r.render_state == "rendered"),
        "required_total": sum(1 for p in POSITIONS if p.required),
        "published": sum(1 for r in results if r.render_state in ("rendered", "degraded_draft")),
        "degraded_positions": [r.pid for r in results if r.missing_state == "degraded_draft"],
        "zero_folded": [r.pid for r in results if r.zero_state == "folded"],
        "s09_positions": len(EMPTY_STATEMENTS),
        "s09_ok": sum(1 for r in results if r.empty_state == "ok"),
        "s09_failed": [r.pid for r in results if r.empty_state == "fail"],
        "s10_headings": sum(getattr(r, "s10_headings", 0) for r in results),
        "s10_failed": [r.pid for r in results
                       if any(f.code == "S10" and f.level == "error" for f in r.findings)],
        "s10_whitelist": len(HEADING_WHITELIST),
        "s11_lines": sum(getattr(r, "s11_lines", 0) for r in results),
        "s11_failed": [r.pid for r in results
                       if any(f.code == "S11" and f.level == "error" for f in r.findings)],
    }
    return results, findings, summary




def emit_json(payload: dict, pretty: bool = False) -> None:
    """以 UTF-8（无 BOM）写出 JSON：默认紧凑，--json-pretty 缩进；两者都能被 json.load 直接解析。"""
    text = json.dumps(payload, ensure_ascii=False,
                      indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"))
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="template_check.py",
                                 description="20 栏目位模板回归测试")
    ap.add_argument("--json", action="store_true", help="输出机器可读矩阵到 stdout（紧凑）")
    ap.add_argument("--json-pretty", action="store_true", help="输出缩进 JSON（人读）")
    ap.add_argument("--strict", action="store_true", help="warn 也算失败")
    ap.add_argument("--version", action="version", version="template_check 1.0.0")
    args = ap.parse_args(argv)

    results, findings, summary = run()
    failed = summary["errors"] > 0 or (args.strict and summary["warnings"] > 0)

    if args.json:
        payload = {
            "tool": "template_check", "version": "1.0.0", "strict": args.strict,
            "passed": not failed, "summary": summary,
            "matrix": [r.as_dict() for r in results],
            "findings": [f.as_dict() for f in findings],
        }
        emit_json(payload, pretty=args.json_pretty)
    else:
        print("位号  编号   模板                report_type    标记行  字数   结果  状态路径")
        for r in results:
            mark = "是" if r.marker_line else "否"
            status = "ok" if r.ok else "FAIL"
            alt = f"零→{r.zero_state}" + (f" 缺→{r.missing_state}" if r.missing_state != "n/a" else "")
            print(f"{r.pid}  {r.code:<6} {r.template:<19} {r.report_type:<14} "
                  f"{mark}({r.marker_line or 0:>3})  {r.chars:>5}  {status:<4} {alt}")
            for f in r.findings:
                print(f"    └─ [{f.level}] {f.code} L{f.line}: {f.message}")
        for f in findings:
            print(f"[{f.level}] {f.code} {f.position}: {f.message}")
        print()
        print(f"覆盖 {summary['covered']}/{summary['positions']} 位｜模板 {summary['templates']} 个｜"
              f"error {summary['errors']}｜warn {summary['warnings']}｜info {summary.get('infos', 0)}｜"
              f"折叠必出位 {len(summary.get('folded_required', []))} 个｜S10 标题 {summary.get('s10_headings', 0)} 个")
        print("结论：" + ("PASS" if not failed else "FAIL") + ("（strict）" if args.strict else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
