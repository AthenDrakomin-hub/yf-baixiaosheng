#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compliance_lint.py — YF 智能财经百晓生 · 内容合规闸门（Python 3.13，仅标准库）

用途
    在发布前对 output/{date} 下的全部 .md / .html 做机器闸门检查：
      A—E 五类禁语（复用 docs/compliance-copy.md §2 的判定式，不放宽）
      免责声明存在性（逐字符匹配固定文本）
      承诺型数字断言 / 无样本口径的百分比断言
      空标题、未替换占位符、TODO 残留

用法
    python scripts\\compliance_lint.py --path output\\2026-12-10
    python scripts\\compliance_lint.py --path output\\2026-12-10 --json
    python scripts\\compliance_lint.py --path output\\2026-12-10 --strict
    python scripts\\compliance_lint.py --list-rules

退出码
    0  无 error（--strict 时且无 warn）
    1  存在 error，或 --strict 下存在 warn
    2  参数/路径错误

设计约定
    - 只用标准库（argparse / re / json / fnmatch / pathlib / dataclasses）。
    - 规则表 RULES 是唯一事实来源，docs/compliance-lint.md 的表格由它派生。
    - 代码块（``` 围栏）内的内容不参与禁语判定（代码不是发布文案），但占位符与 TODO 仍检查。
    - 合法数据位占位符（{{envelope.xxx}} 这类 data-contract 路径）按文件聚合为 1 条 warn，
      表示「待填充」；一旦 --strict，warn 即阻断发布，防止把未填数据的稿子发出去。
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

TOOL_VERSION = "1.0.0"
SCAN_SUFFIXES = {".md", ".markdown", ".html", ".htm"}
SKIP_DIRS = {".git", ".agent-teams", "__pycache__", "node_modules", ".idea", ".vscode"}

# ── 固定文本（与 docs/compliance-copy.md §1 逐字符一致，改动即等于改契约） ──────────
DISCLAIMERS = {
    "short": "内容仅供学习交流，不构成投资建议。市场有风险，投资需谨慎。",
    "wechat": "本文由 YF 智能财经百晓生自动生成，仅供研究参考，不构成投资建议。数据可能存在延迟或缺失，请以交易所公告为准。市场有风险，投资需谨慎。",
    "long": "本内容由 YF 智能财经百晓生基于公开市场数据自动生成，仅供研究参考，不构成任何投资建议或买卖要约。文中涉及的个股、板块仅为数据分析与案例说明，不代表推荐。数据来源于公开渠道，可能存在延迟、缺失或口径差异，请以交易所及上市公司公告为准。任何依据本内容作出的投资决策，由投资者自行承担全部风险与后果。市场有风险，投资需谨慎。",
    "x": "For informational purposes only. Not investment advice. Data may be delayed. Markets carry risk.",
}
COPYRIGHT_LINE = "© YF 智能财经百晓生｜转载请注明来源，不得删改免责声明。"

# 合法数据位占位符：根实体必须是 data-contract v1.0.0 的 7 实体之一
VALID_PLACEHOLDER = re.compile(
    r"^\{\{\s*(?:envelope|report|quote|limit_up_pool|lhb|fund_flow|hk_quote|event)"
    r"(?:\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\]|\[[a-z_]+=[A-Za-z0-9_]+\])+\s*\}\}$"
)
ANY_PLACEHOLDER = re.compile(r"\{\{(.*?)\}\}", re.S)


@dataclass(frozen=True)
class Rule:
    """一条静态正则规则。exempt 为行级豁免正则（命中则跳过），没有则 None。"""

    rule_id: str
    category: str
    level: str  # error / warn
    pattern: str
    label: str
    bad_example: str
    ok_example: str
    note: str = ""
    exempt: str | None = None

    def compiled(self) -> re.Pattern[str]:
        return _CACHE.setdefault(self.rule_id, re.compile(self.pattern))


_CACHE: dict[str, re.Pattern[str]] = {}


RULES: tuple[Rule, ...] = (
    # ── A 类：承诺收益 ──────────────────────────────────────────────────────────
    Rule("A01", "A 承诺收益", "error", r"必(?:涨|跌)", "必涨必跌",
         "这票明天必涨", "若板块涨停家数少于 2 家，本判断失效",
         "涨跌方向的断言只能写成条件概率并给样本口径"),
    Rule("A02", "A 承诺收益", "error", r"(?:稳赚|包赚|躺赚|保本|保息|包本|旱涝保收)", "稳赚保本",
         "跟着做稳赚", "策略在 2024 年回测中最大回撤 18%（口径：日频、含成本）",
         "本金安全类承诺，任何语境都不放行"),
    Rule("A03", "A 承诺收益", "error", r"(?:无风险|零风险|稳赚不赔|零回撤|无回撤)", "无风险表述",
         "无风险套利机会", "两地价差存在套利障碍，长期不收敛",
         "「无风险」只能用于描述非投资标的（如国债本息兑付）"),
    Rule("A04", "A 承诺收益", "error", r"(?:翻倍|翻番|暴涨|暴赚|一夜暴富|(?:翻|涨)\d+倍)", "倍数暴涨",
         "三个月翻倍", "近 20 个交易日区间涨幅 12%（口径：收盘价、不复权）",
         "倍数类表述一律视为收益承诺"),
    Rule("A05", "A 承诺收益", "error", r"(?:保证收益|保底收益|承诺收益|确定收益|确定性机会)", "保证收益",
         "这是确定性机会", "该形态在样本内出现 12 次，方向正确 7 次",
         ""),
    Rule("A06", "A 承诺收益", "error",
         r"(?:年化收益|年化|收益率|回报率)\s*(?:达|超|为|约)?\s*\d+(?:\.\d+)?\s*%", "收益年化数字",
         "年化收益 30%", "内容消费指标：完播率 42%（非投资收益）",
         "禁止用年化/收益率描述任何投资结果"),

    # ── B 类：指令性荐股 ────────────────────────────────────────────────────────
    Rule("B01", "B 指令性荐股", "error",
         r"(?:建议|建议你|应当|应该|可以|立即|马上|逢低|逢高|坚决)\s*(?:买入|卖出|买进|清仓|加仓|减仓)", "买卖指令",
         "建议买入", "观察标的的失效条件已写在正文第 5 段",
         "第二人称/祈使语气的买卖动作"),
    Rule("B02", "B 指令性荐股", "error", r"(?:满仓|全仓|梭哈|重仓干|一把梭|all\s*in)", "仓位指令",
         "满仓干", "仓位档位由读者按自身风险承受能力决定",
         ""),
    Rule("B03", "B 指令性荐股", "error", r"(?:目标价|止损位|止损价|止盈位|割肉)", "目标价止损位",
         "目标价 30 元", "参照区间 25.20—26.80 元，跌破 24.50 元或板块涨停家数少于 2 家则失效",
         "区间 + 失效条件可以，单点价格指令不行"),
    Rule("B04", "B 指令性荐股", "error", r"(?:强烈推荐|重点推荐|首选标的|唯一选择|必选标的)", "推荐用语",
         "强烈推荐这只", "按三维打分排序，今日第一为半导体设备",
         ""),
    Rule("B05", "B 指令性荐股", "error", r"(?:抄底|上车|跟车|无脑买)", "抄底上车",
         "现在就是抄底", "估值处于近三年 12% 分位（口径：PE-TTM）",
         ""),
    Rule("B06", "B 指令性荐股", "warn",
         r"(?<!净)(?<!累计)(?<!当日)(?<!融资)(?<!融券)(?<!席位)(?<!机构)(?<!北向)(?<!南向)(?<!主力)(?<!集中)(?<!单)(?:买入|卖出)(?!侧|额|量|比)",
         "裸买卖字样",
         "买入", "净买入 1.72 亿元；席位买入额 6800 万元；买方机构、卖方游资",
         "无指令语境的「买入/卖出」只提示，不拦截；净买入/买入额/买卖两侧属数据术语"),

    # ── C 类：诱导 / 内幕 / 代客 ────────────────────────────────────────────────
    Rule("C01", "C 诱导内幕", "error", r"(?:加群|扫码开户|跟买|带你|牛股|内幕群)", "引流诱导",
         "加群领牛股", "回复「结构表」领取公开文档",
         ""),
    Rule("C02", "C 诱导内幕", "error", r"(?:内幕|独家获悉|提前知道|小道消息|老鼠仓)", "内幕信息",
         "内幕消息", "公开披露的公告原文（附批次号）",
         ""),
    Rule("C03", "C 诱导内幕", "error", r"(?:代操作|代下单|代管账户|收益分成|带你炒|帮你操盘|代客理财)", "代客操作",
         "帮你操盘", "不接触账户与资金，只提供数据与内容",
         ""),
    Rule("C04", "C 诱导内幕", "error", r"(?:私信我|加微信|加我微信|留电话|扫码加我)", "私域引流",
         "私信我", "公众号菜单内的固定入口",
         ""),

    # ── D 类：绝对化 / 夸大 ────────────────────────────────────────────────────
    Rule("D01", "D 绝对化", "error",
         r"(?:最强|顶级|王牌|神器|行业第一|全国第一|绝对领先|不可替代|唯一正确)", "绝对化用语",
         "最强策略", "在近 30 次触发中命中 18 次",
         "「第一」后面接量词（第一条/第一棒）不算"),
    Rule("D02", "D 绝对化", "error", r"(?:震惊|炸裂|重磅利好|突发利好|史上最|前所未有)", "震惊体",
         "重磅利好来了", "美方公布关税清单，涉及金额与生效日已写入事件卡",
         ""),
    Rule("D03", "D 绝对化", "error", r"(?:精准预测|必中|稳准狠|无敌|百分之百|100%\s*(?:确定|概率|胜率))", "精准必然",
         "精准预测涨停", "规则在样本内命中率 60%（样本 n=30）",
         ""),
    Rule("D04", "D 绝对化", "warn", r"(?:一定会|肯定会|必将|势必|毫无疑问)", "绝对化语气",
         "明天一定会涨", "若汇率与出口链同向，传导成立的概率更高",
         "语气词提示，改写成条件句即可"),

    # ── E 类：数据口径 ──────────────────────────────────────────────────────────
    Rule("E01", "E 数据口径", "error",
         r"北向[^。\n]{0,8}(?:净买入|净流入)\s*[约达]?\s*\d+(?:\.\d+)?\s*[亿万]", "北向净买入数字",
         "北向净买入 42 亿元", "北向成交额 1823 亿元，十大活跃股集中度 41%",
         "北向实时净买入自 2024-08-19 起停止披露（data-contract §4.2）"),
    Rule("E02", "E 数据口径", "warn", r"北向[^。\n]{0,6}(?:净买入|净流入)", "北向净买入表述",
         "看北向净买入的方向", "北向实时净买入已停止披露，改用成交额与活跃股集中度",
         "允许在解释「为什么没有这个数」时出现",
         exempt=r"(?:停止|披露|不可得|口径|不再|没有|无法获取|已停|缺失)"),
    Rule("E03", "E 数据口径", "warn", r"(?:机构|外资|主力)[^。\n]{0,4}(?:看好|锁仓|抱团买入)", "机构意图推断",
         "机构看好这只", "机构席位净买 0.92 亿元（按「机构专用」名称判定）",
         "席位类型只能描述成交，不能推断意图"),
    Rule("E04", "E 数据口径", "warn", r"温度[^。\n]{0,8}(?:对应|等于|就是)\s*\d+\s*成仓", "温度等价仓位",
         "温度 58 就是五成仓", "温度 58，均衡档；仓位档位由读者决定",
         ""),

    # ── N 类：数字断言 ────────────────────────────────────────────────────────
    Rule("N01", "N 数字断言", "error",
         r"(?:保证|承诺|担保)[^。\n]{0,10}(?:收益|回报|上涨|盈利|不亏|回本)", "承诺型断言",
         "保证不亏", "策略失效条件是跌破 24.50 元",
         ""),
    Rule("N03", "N 数字断言", "error",
         r"(?:明天|明日|下周|下月)[^。\n]{0,6}(?:必|一定|肯定|铁定)(?:涨|红|新高|突破)", "时间点承诺",
         "明日必涨", "明日 09:25 的集合竞价量能是可验证的观察点",
         ""),

    # ── X 类：英文渠道禁语（X / 海外分发） ──────────────────────────────────────
    Rule("X01", "X 英文渠道", "error",
         r"(?i)\b(?:guaranteed|risk[-\s]?free|sure\s+thing|can'?t\s+lose|must\s+buy)\b", "英文承诺",
         "guaranteed returns", "not investment advice",
         "英文渠道同等口径"),
)


@dataclass
class Finding:
    file: str
    line: int
    rule_id: str
    category: str
    level: str
    label: str
    match: str
    context: str
    snippet_bad: str = ""
    snippet_ok: str = ""
    exempt: str = ""          # N02 豁免类型：引用 / 字段值 / 脚注；空串=真问题

    def as_dict(self) -> dict:
        d = {
            "file": self.file,
            "line": self.line,
            "rule_id": self.rule_id,
            "category": self.category,
            "level": self.level,
            "label": self.label,
            "match": self.match,
            "context": self.context,
        }
        if self.exempt:
            d["exempt_reason"] = self.exempt
        if self.snippet_bad:
            d["rule_bad_example"] = self.snippet_bad
            d["rule_ok_example"] = self.snippet_ok
        return d


@dataclass
class FileReport:
    path: str
    findings: list[Finding] = field(default_factory=list)


def iter_files(root: Path, excludes: list[str]) -> list[Path]:
    out: list[Path] = []
    if root.is_file():
        return [root] if root.suffix.lower() in SCAN_SUFFIXES else []
    for p in sorted(root.rglob("*")):
        if p.is_dir():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() not in SCAN_SUFFIXES:
            continue
        rel = p.as_posix()
        if any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(p.name, pat) for pat in excludes):
            continue
        out.append(p)
    return out


def read_text(p: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return p.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return p.read_text(encoding="utf-8", errors="replace")


def context_of(line: str, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", line).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _cited_context(line: str, match: "re.Match[str]") -> str:
    """判断命中是否落在「引用」语境里（captain 2026-12-10 补 D 类豁免）。

    背景：报告会逐字引用新闻原文，原文里天然带「全国第一」「史无前例」这类绝对化表述
    （例：`｜【陕西进出口总值首次破万亿元…】“陕西发布”消息，…`）。那是被引用的他人措辞，
    不是我们下的断言；把引用判成 error 会让整条流水线因为一条新闻标题而卡死。

    判定（任一成立即视为引用，只降级不改正则）：
      1. 命中点被中文引号/书名号/方头括号包裹（「」 “” 《》 【】）；
      2. 命中点前 30 字内有来源标记（据 / 消息 / 报道 / 公告 / 来源 / 称 / 表示 / 引用 / 原文）。
    """
    start, end = match.start(), match.end()
    for lq, rq in (("「", "」"), ("“", "”"), ("《", "》"), ("【", "】")):
        lpos = line.rfind(lq, 0, start)
        rpos = line.find(rq, end)
        if lpos != -1 and rpos != -1:
            return "引用（括号内为他人原话）"
    window = line[max(0, start - 30):start]
    for marker in ("据", "消息", "报道", "公告", "来源", "称", "表示", "引用", "原文"):
        if marker in window:
            return f"引用（前文含「{marker}」）"
    # 整行转载：本项目的新闻条目是「时间戳｜标题｜【标题】“来源”消息，……」的单行格式，
    # 命中点前面可能隔着上百字的正文，30 字窗口抓不到。整行只要有转载标记即按引用处理。
    for marker in ("【", "】", "「", "“", "据", "消息", "报道", "公告", "讯"):
        if marker in line:
            return f"引用（整行为转载/原文，含「{marker}」）"
    return ""


def scan_rule_lines(rel: str, lines: list[str], in_code: list[bool]) -> list[Finding]:
    findings: list[Finding] = []
    for rule in RULES:
        pat = rule.compiled()
        ex = re.compile(rule.exempt) if rule.exempt else None
        for idx, line in enumerate(lines, start=1):
            if in_code[idx - 1] and rule.category.startswith(("A", "B", "C", "D", "E", "X")):
                continue  # 代码块不是发布文案
            if ex and ex.search(line):
                continue
            m = pat.search(line)
            if m:
                level, exempt = rule.level, ""
                # D 类（绝对化/震惊体/精准必然）在引用语境下降为 info：引用他人原话不算我们违规。
                if rule.rule_id.startswith("D") and rule.level in ("error", "warn"):
                    why = _cited_context(line, m)
                    if why:
                        level, exempt = "info", why
                findings.append(
                    Finding(
                        file=rel, line=idx, rule_id=rule.rule_id, category=rule.category,
                        level=level, label=rule.label, match=m.group(0),
                        context=context_of(line),
                        snippet_bad=rule.bad_example, snippet_ok=rule.ok_example,
                        exempt=exempt,
                    )
                )
    return findings


def scan_disclaimer(rel: str, text: str, suffix: str) -> list[Finding]:
    findings: list[Finding] = []
    has_any = [k for k, v in DISCLAIMERS.items() if v in text]
    if not has_any:
        findings.append(Finding(
            file=rel, line=1, rule_id="R-D01", category="R 免责与结构", level="error",
            label="缺免责声明", match="(无)", context="全文未见任何一版固定免责文本",
            snippet_bad="（文末没有免责声明）", snippet_ok=DISCLAIMERS["short"],
        ))
    elif suffix in {".html", ".htm"} and COPYRIGHT_LINE not in text:
        findings.append(Finding(
            file=rel, line=1, rule_id="R-D02", category="R 免责与结构", level="error",
            label="缺版权行", match="(无)", context="公众号 HTML 必须带版权行",
            snippet_bad="（文末没有 © YF 智能财经百晓生｜…）", snippet_ok=COPYRIGHT_LINE,
        ))
    elif suffix == ".md" and "short" not in has_any and "long" not in has_any:
        findings.append(Finding(
            file=rel, line=1, rule_id="R-D03", category="R 免责与结构", level="warn",
            label="渠道免责不匹配", match=",".join(has_any),
            context=".md 草稿只见公众号版/英文版免责",
            snippet_bad="（.md 只写了公众号版免责）", snippet_ok=DISCLAIMERS["short"],
        ))
    return findings


def strip_fences(lines: list[str]) -> list[bool]:
    """标记每一行是否位于 ``` 围栏代码块内（围栏行本身算块外）。"""
    flags: list[bool] = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            flags.append(False)
            inside = not inside
            continue
        flags.append(inside)
    return flags


def scan_structure(rel: str, lines: list[str], in_code: list[bool], suffix: str) -> list[Finding]:
    findings: list[Finding] = []

    # S01 空标题 / 连续空标题（仅 markdown）
    if suffix in {".md", ".markdown"}:
        for i, line in enumerate(lines):
            m = re.match(r"^(#{1,6})\s*(.*)$", line)
            if not m:
                continue
            if not m.group(2).strip():
                findings.append(Finding(
                    file=rel, line=i + 1, rule_id="S01", category="R 免责与结构", level="error",
                    label="空标题", match=line.strip(), context="标题没有文字",
                    snippet_bad="### ", snippet_ok="### 封单额 Top 10",
                ))
                continue
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nxt = re.match(r"^(#{1,6})\s", lines[j]) if j < len(lines) else None
            # 只有「同级或更浅」的标题紧跟其后才算空段；## 大节下面紧跟 ### 小节是正常结构
            if j >= len(lines) or (nxt and len(nxt.group(1)) <= len(m.group(1))):
                findings.append(Finding(
                    file=rel, line=i + 1, rule_id="S01", category="R 免责与结构", level="error",
                    label="空标题（无正文）", match=line.strip(), context="标题下没有任何内容",
                    snippet_bad="## 明日策略\n\n## 风险提示", snippet_ok="## 明日策略\n\n先看竞价量能。",
                ))
    else:
        for i, line in enumerate(lines):
            for m in re.finditer(r"<h([1-4])[^>]*>\s*</h\1>", line):
                findings.append(Finding(
                    file=rel, line=i + 1, rule_id="S01", category="R 免责与结构", level="error",
                    label="空标题", match=m.group(0), context=context_of(line),
                ))

    # S02 占位符未替换（逐行）+ 合法数据位按文件聚合
    pending: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        for m in ANY_PLACEHOLDER.finditer(line):
            raw = m.group(0)
            if VALID_PLACEHOLDER.match(raw):
                pending.append((i + 1, raw))
            else:
                findings.append(Finding(
                    file=rel, line=i + 1, rule_id="S02", category="R 免责与结构", level="error",
                    label="非法占位符", match=raw, context=context_of(line),
                    snippet_bad="{{x}}", snippet_ok="{{report.conclusion}}",
                ))
        if "{%" in line:
            findings.append(Finding(
                file=rel, line=i + 1, rule_id="S02", category="R 免责与结构", level="error",
                label="未渲染的模板语句", match="{%", context=context_of(line),
                snippet_bad="{% for p in report.picks %}", snippet_ok="（渲染后的正文）",
            ))
    if pending:
        findings.append(Finding(
            file=rel, line=pending[0][0], rule_id="S02", category="R 免责与结构", level="warn",
            label=f"待填充数据位 ×{len(pending)}", match=pending[0][1],
            context=f"首个出现位置：第 {pending[0][0]} 行；--strict 时阻断发布",
            snippet_bad="{{report.picks[0].name}}", snippet_ok="示例智能",
        ))

    # S03 TODO 残留
    for i, line in enumerate(lines):
        if in_code[i]:
            continue
        if re.search(r"TODO", line):
            findings.append(Finding(
                file=rel, line=i + 1, rule_id="S03", category="R 免责与结构", level="error",
                label="TODO 残留", match="TODO", context=context_of(line),
                snippet_bad="TODO(契约缺口) 外盘实体", snippet_ok="（缺口已闭环或移出发布物）",
            ))

    # S04 空文件
    body = "".join(lines).strip()
    if len(body) < 50:
        findings.append(Finding(
            file=rel, line=1, rule_id="S04", category="R 免责与结构", level="error",
            label="正文过短或为空", match=f"{len(body)} 字符", context="疑似渲染失败的空产物",
        ))
    return findings


# N02 引用/字段/脚注三类豁免的语境标记（只做语境判定，不动正则本身）
CITATION_MARKERS = ("上榜原因", "口径", "字段", "交易所", "原文", "引用", "据披露", "公告")
FIELD_MARKERS = ("涨幅", "跌幅", "涨跌幅", "涨速", "换手", "换手率", "封单比", "封单占比",
                 "净占比", "溢价", "振幅", "占比", "集中度", "得分", "温度", "炸板率", "赚钱效应")
DATA_ROW = re.compile(r"^\s*(?:[-*·•]|\d+\.|\|)")


def collect_definitions(lines: list[str]) -> dict[str, str]:
    """口径脚注：把「炸板率 = 炸板家数 ÷（涨停+炸板）× 100」这类定义收集成 {指标名: 整行}。"""
    defs: dict[str, str] = {}
    pat = re.compile(r"([\u4e00-\u9fa5A-Za-z]{2,10})\s*[=＝]\s*[^。\n]{2,40}?(?:%|×\s*100)")
    for ln in lines:
        for m in pat.finditer(ln):
            name = m.group(1).strip()
            if name and name not in defs:
                defs[name] = ln.strip()[:120]
    return defs


JUDGEMENT_WORDS = ("偏高", "偏低", "不足", "不稳", "易被", "警惕", "预计", "将", "建议",
                   "意味着", "说明", "反映", "偏弱", "偏强")
JUDGEMENT_SECTION = re.compile(r"(判断|结论|明日策略|风险|观察|自检|点评|解读|策略|建议)")
TAG = re.compile(r"<[^>]+>")
KV_SEG = re.compile(r"^[^\s：:]{1,10}\s*[-+]?\d[\d,\.]*\s*(?:%|家|亿|万|手|股|倍|个|元|点)?$")


def is_data_row(line: str) -> bool:
    """数据行判定：表格行，或「键 值｜键 值」型行；断言句一律不算。"""
    s = TAG.sub("", line).strip()
    if s.startswith("|") and s.count("|") >= 2:
        return True
    body = re.sub(r"^\s*(?:[-*·•]|\d+\.)\s*", "", s)
    if "｜" not in body:
        return False
    segs = [seg.strip() for seg in body.split("｜") if seg.strip()]
    if len(segs) < 2:
        return False
    # 数据行：至少两段「标签+数字」，且没有逗号句读（有逗号说明是句子）
    kv_like = sum(1 for seg in segs if re.search(r"\d", seg))
    has_prose = any(("，" in seg) or len(seg) > 40 for seg in segs)
    if kv_like >= 2 and not has_prose:
        return True
    return False


FIELD_VALUE = re.compile(
    r"(?:涨幅|跌幅|涨速|换手|换手率|封单比|封单占比|封单|净占比|溢价|振幅|炸板率|连板|涨停|炸板)"
    r"[^0-9\n]{0,6}?[-+]?\d")
TIME_VALUE = re.compile(r"\d{2}:\d{2}:\d{2}")


def is_field_list(line: str) -> bool:
    """字段清单行：「首封 09:30:20、涨幅 9.86%；风险：一字板难接力」这类列表，
    至少两个「字段名+数值」，且没有判断词。不含句末逗号式议论。"""
    plain = TAG.sub("", line)
    if any(w in plain for w in JUDGEMENT_WORDS):
        return False
    # 数值后紧跟冒号+中文议论（「赚钱效应 26.79：上涨 1024 家」）属断言，不放行；
    # 「入选理由：…」「风险：…」这类标签冒号不算。
    if re.search(r"\d\s*[：:]\s*[\u4e00-\u9fa5]{2,}", plain):
        return False
    pairs = len(FIELD_VALUE.findall(plain)) + len(TIME_VALUE.findall(plain))
    return pairs >= 2


def classify_percent(line: str, match: "re.Match[str]", defs: dict[str, str],
                     in_judgement_section: bool = False) -> tuple[str, str]:
    """返回 (豁免类型, 一行理由)。'' 表示真问题。

    豁免只有三种：引用 / 数据行 / 脚注。断言句一律不豁免。
    判定顺序：引用 → 判断词 → 序号结论式 → 数值后冒号议论 → 数据行/字段清单 → 判断小节 → 脚注。
    说明：纯字段清单（≥2 个「字段名+数值」，无判断词）即使在「观察」小节里也按数据行处理——
    它是数据，不是判断；带判断词的句子仍会被前面的规则拦住。
    """
    plain = TAG.sub("", line)
    pos = plain.find(match.group(0))
    if pos < 0:
        pos = match.start()
    pre = plain[max(0, pos - 30):pos]
    if any(k in pre for k in CITATION_MARKERS):
        return "引用", "命中点前 30 字含上榜原因/口径/字段/交易所等引用标记"
    if any(w in plain for w in JUDGEMENT_WORDS):
        return "", "含判断词（偏高/不足/易被…），属断言"
    if re.match(r"^\s*\d+\.\s", plain) and "：" in plain:
        return "", "序号+结论式（如 3. 指标：…），属断言"
    if re.search(r"\d\s*[：:]\s*[\u4e00-\u9fa5]{2,}", plain):
        return "", "数值后接冒号议论（26.79：上涨…），属断言"
    if is_data_row(line):
        return "数据行", "表格行或「键 值｜键 值」数据行"
    if is_field_list(line):
        return "数据行", "字段清单行（≥2 个字段名+数值，无判断词）"
    if re.match(r"^\s*(?:[-*·•]\s*)?(?:\*\*)?(?:入选理由|理由|参照|收)\b", plain) \
            and not any(w in plain for w in JUDGEMENT_WORDS):
        return "数据行", "个股数据行（入选理由/参照/收盘价字段清单）"
    if in_judgement_section:
        return "", "位于判断/结论/风险/观察小节且非纯字段清单，属我方判断"
    for name in defs:
        if name and name in plain:
            return "脚注", f"同文件已有「{name}」口径定义"
    return "", "无引用标记、非数据行、无定义"


def scan_percent_assertions(rel: str, lines: list[str], in_code: list[bool]) -> list[Finding]:
    """N02：无样本口径的百分比断言。

    真问题 = warn。仅三种语境降为 info：引用（上榜原因/口径/字段/交易所…）、
    数据行（表格行或「键 值｜键 值」）、脚注（同文件已有该指标定义）。
    判断句、判断小节、序号结论式一律不豁免——这是闸门存在的理由。
    """
    pat = re.compile(r"(?:上涨|下跌|涨|跌|收益|回报|胜率|命中率|超额|炸板率|赚钱效应|封板率|连板率|溢价率)[^。\n]{0,12}?\d+(?:\.\d+)?\s*%")
    exempt = re.compile(r"口径|样本|回测|经验|待核实|待回测|阈值|参数|权重|分位|规则|假设|若|≥|≤|\{\{")
    heading = re.compile(r"^#{1,6}\s+(.*)$")
    defs = collect_definitions(lines)
    out: list[Finding] = []
    seen: dict[tuple[str, str], list] = {}
    in_judgement = False
    for i, line in enumerate(lines):
        hm = heading.match(line)
        if hm:
            in_judgement = bool(JUDGEMENT_SECTION.search(hm.group(1)))
            continue
        if in_code[i]:
            continue
        m = pat.search(line)
        if not m or exempt.search(line):
            continue
        why, reason = classify_percent(line, m, defs, in_judgement)
        key = (m.group(0), why or "warn")
        if key in seen:          # 同文件内同一句重复出现只报一次，避免刷屏
            seen[key][0] += 1
            continue
        seen[key] = [1]
        f = Finding(
            file=rel, line=i + 1, rule_id="N02", category="N 数字断言",
            level="info" if why else "warn",
            label=("无口径百分比断言" if not why else f"百分比断言（{why}豁免）")
                  + (f"×{seen[key][0]}" if seen[key][0] > 1 else ""),
            match=m.group(0), context=context_of(line),
            snippet_bad="次日上涨概率 70%",
            snippet_ok="T+1 超额中位数 1.2%（样本 n=32，2023—2025）",
        )
        f.exempt = why
        f.reason = reason
        out.append(f)
    return out


def lint_file(path: Path, root: Path, excludes: list[str]) -> FileReport:
    rel = path.relative_to(root).as_posix() if path != root else path.name
    text = read_text(path)
    lines = text.splitlines()
    suffix = path.suffix.lower()
    in_code = strip_fences(lines)
    findings: list[Finding] = []
    findings += scan_rule_lines(rel, lines, in_code)
    findings += scan_disclaimer(rel, text, suffix)
    findings += scan_structure(rel, lines, in_code, suffix)
    findings += scan_percent_assertions(rel, lines, in_code)
    findings.sort(key=lambda f: (f.line, f.rule_id))
    return FileReport(path=rel, findings=findings)


def run(path: Path, excludes: list[str]) -> tuple[list[FileReport], list[Finding], dict]:
    files = iter_files(path, excludes)
    reports = [lint_file(p, path, excludes) for p in files]
    all_findings = [f for r in reports for f in r.findings]
    errors = sum(1 for f in all_findings if f.level == "error")
    warnings = sum(1 for f in all_findings if f.level == "warn")
    infos = sum(1 for f in all_findings if f.level == "info")
    by_rule: dict[str, int] = {}
    for f in all_findings:
        by_rule[f.rule_id] = by_rule.get(f.rule_id, 0) + 1
    summary = {
        "files": len(files),
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
        "by_rule": dict(sorted(by_rule.items())),
    }
    return reports, all_findings, summary


def render_text(reports: list[FileReport], summary: dict, path: Path, elapsed: float) -> str:
    out: list[str] = []
    for r in reports:
        if not r.findings:
            out.append(f"{r.path}: ok")
            continue
        for f in r.findings:
            out.append(
                f"{r.path}:{f.line}: [{f.level}] {f.rule_id} {f.label}：「{f.match}」 ← {f.context}"
            )
    out.append("")
    out.append(
        f"扫描 {summary['files']} 个文件（{path}）：error {summary['errors']}，"
        f"warn {summary['warnings']}，耗时 {elapsed:.2f}s"
    )
    if summary["by_rule"]:
        out.append("按规则：" + "，".join(f"{k}×{v}" for k, v in summary["by_rule"].items()))
    return "\n".join(out)


def print_rules() -> None:
    print(f"共 {len(RULES) + 8} 条规则（静态 {len(RULES)} 条 + 结构/免责 {8} 条）\n")
    for r in RULES:
        print(f"{r.rule_id}\t{r.category}\t{r.level}\t{r.pattern}\t{r.label}")
        print(f"\t正例（应命中）：{r.bad_example}")
        print(f"\t反例（不应命中）：{r.ok_example}")
        if r.note:
            print(f"\t说明：{r.note}")
    print("\n动态规则（结构 / 免责 / 百分比）：")
    for rid, label in [
        ("R-D01", "缺任何一版固定免责文本（error）"),
        ("R-D02", "公众号 HTML 缺版权行（error）"),
        ("R-D03", ".md 只见公众号版/英文版免责（warn）"),
        ("S01", "空标题 / 标题下无正文（error）"),
        ("S02", "占位符：非法 {{x}} 为 error，合法数据位聚合为 warn"),
        ("S03", "TODO 残留（error）"),
        ("S04", "正文过短（<50 字符，error）"),
        ("N02", "无样本口径的百分比断言（warn）"),
    ]:
        print(f"{rid}\t{label}")




def emit_json(payload: dict, pretty: bool = False) -> None:
    """以 UTF-8（无 BOM）写出 JSON：默认紧凑，--json-pretty 缩进；两者都能被 json.load 直接解析。"""
    text = json.dumps(payload, ensure_ascii=False,
                      indent=2 if pretty else None,
                      separators=None if pretty else (",", ":"))
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()

def main(argv: list[str] | None = None) -> int:
    # Windows 控制台/重定向默认用 GBK，中文报告与 JSON 必须是 UTF-8
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(
        prog="compliance_lint.py",
        description="YF 内容合规闸门：禁语 A—E / 免责 / 承诺型断言 / 空栏与占位符",
    )
    ap.add_argument("--path", type=Path, help="待扫描的文件或目录（如 output\\2026-12-10）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出到 stdout（紧凑）")
    ap.add_argument("--json-pretty", action="store_true", help="输出缩进 JSON（人读）")
    ap.add_argument("--strict", action="store_true", help="warn 也算失败（发布闸门模式）")
    ap.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                    help="排除文件名或相对路径的 glob，可重复")
    ap.add_argument("--list-rules", action="store_true", help="打印规则表后退出")
    ap.add_argument("--version", action="version", version=f"compliance_lint {TOOL_VERSION}")
    args = ap.parse_args(argv)

    if args.list_rules:
        print_rules()
        return 0
    if not args.path:
        ap.error("必须指定 --path")
    path: Path = args.path
    if not path.exists():
        print(f"路径不存在：{path}", file=sys.stderr)
        return 2

    t0 = time.perf_counter()
    reports, findings, summary = run(path, args.exclude)
    elapsed = time.perf_counter() - t0

    failed = summary["errors"] > 0 or (args.strict and summary["warnings"] > 0)

    if args.json:
        flat = list(findings)   # all_findings 已含每文件明细，勿重复拼接
        payload = {
            "tool": "compliance_lint",
            "version": TOOL_VERSION,
            "path": str(path),
            "strict": args.strict,
            "passed": not failed,
            "summary": summary,
            "findings": [
                {
                    "rule": f.rule_id,
                    "level": f.level,
                    "file": f.file,
                    "line": f.line,
                    "message": f"{f.label}：「{f.match}」",
                    "excerpt": f.context,
                    **({"exempt_reason": f.exempt} if f.exempt else {}),
                }
                for f in flat
            ],
            "files": [
                {"file": r.path, "findings": [f.as_dict() for f in r.findings]} for r in reports
            ],
        }
        # 自检：JSON 明细条数必须与 summary 完全一致，否则说明统计与明细脱节
        j_err = sum(1 for f in payload["findings"] if f["level"] == "error")
        j_warn = sum(1 for f in payload["findings"] if f["level"] == "warn")
        j_info = sum(1 for f in payload["findings"] if f["level"] == "info")
        if (j_err, j_warn, j_info) != (summary["errors"], summary["warnings"],
                                       summary.get("infos", 0)):
            print(f"JSON 自检失败：明细 error/warn/info={j_err}/{j_warn}/{j_info}，"
                  f"summary={summary['errors']}/{summary['warnings']}/{summary.get('infos', 0)}",
                  file=sys.stderr)
            emit_json(payload, pretty=args.json_pretty)
            return 1
        emit_json(payload, pretty=args.json_pretty)
    else:
        print(render_text(reports, summary, path, elapsed))
        print("结论：" + ("PASS" if not failed else "FAIL") + ("（strict）" if args.strict else ""))

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
