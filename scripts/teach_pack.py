"""讲课文案包（teach pack）：把当日数据压成**可直接复制到群里/平台**的几段话。

设计原则（按用户 2026-12-10 反馈重做）：
  1. 只要人话，不要技术参数：不出现毫秒、批次号、英文键名、契约字段；
  2. 每段都能整段复制：一段导语 + 几句话 + 一句解读；
  3. 竞价选股按老师自己的四步法（输入60 → 量比排行 → 前30只 → 涨幅筛 3%—5%）；
  4. 龙虎榜/事件类必须配一句"所以呢"，不是罗列数据；
  5. 主题（港股 / AI / 特朗普 / 金流政策）给"新闻 + 对 A 股的影响"。

用法：
    python scripts/teach_pack.py --date 2026-12-10
    python scripts/teach_pack.py --date 2026-12-10 --offline
输出：
    output/{date}/teach/01-盘前策略.md
    output/{date}/teach/02-竞价选股.md
    output/{date}/teach/03-午评.md
    output/{date}/teach/04-晚间复盘.md
    output/{date}/teach/05-主题简报.md
    output/{date}/teach/00-全部文案.md
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DISCLAIMER = "以上内容来自公开数据整理，仅供学习交流，不构成任何投资建议。市场有风险，决策请独立判断。"


# ---------------------------------------------------------------- 工具


def _num(v: Any, default: float | None = None) -> float | None:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _fmt_pct(v: Any) -> str:
    n = _num(v)
    return "—" if n is None else f"{n:+.2f}%".replace("-", "−")


def _short(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- 数据装载


def load_dashboard(date: str) -> dict:
    p = ROOT / "web" / "data" / "dashboard.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {}


def load_engine_report(date: str, stage: str) -> dict:
    p = ROOT / "output" / date / f"{stage}.json"
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    env = d.get("envelope") if isinstance(d.get("envelope"), Mapping) else d
    recs = env.get("records") or []
    return recs[0] if recs else {}


# ---------------------------------------------------------------- 01 盘前


def build_premarket(d: Mapping[str, Any], date: str) -> str:
    pool = (d.get("limit_up_pool") or {}).get("records") or []
    breadth = d.get("x_breadth") or {}
    sectors = (d.get("fund_flow") or {}).get("records") or []
    rpt = load_engine_report(date, "premarket")

    limit_up = len(pool) or int(_num(breadth.get("limit_up_count"), 0) or 0)
    broken = int(_num(breadth.get("limit_down_count"), 0) or 0)
    up = int(_num(breadth.get("up_count"), 0) or 0)
    down = int(_num(breadth.get("down_count"), 0) or 0)
    cons = max((int(_num(r.get("consecutive_days"), 0) or 0) for r in pool), default=0)

    hot: list[str] = []
    for r in sectors:
        name = str(r.get("scope_name") or r.get("scope_id") or "").strip()
        amt = _num(r.get("net_amount"))
        if name and amt is not None and amt > 0 and len(hot) < 3:
            hot.append(f"{name}（净流入 {_yi(amt)} 亿）")

    lines: list[str] = []
    lines.append(f"**{date} 盘前策略**\n")
    lines.append(
        f"昨天市场涨停 {limit_up} 家、最高 {cons} 板，涨跌家数 {up}:{down}，"
        f"情绪处在{'偏暖' if up > down else '偏冷'}的一侧。"
    )
    if hot:
        lines.append(f"资金昨天主要去了{'、'.join(hot)}，这三块今天是重点盯的方向。")
    else:
        lines.append("资金面没有明显的主线，今天按轮动看待，不追高。")
    lines.append(
        "\n**今天怎么做**：\n"
        "1. 开盘先看这三块里有没有高开抢筹的，没有就别急着动手；\n"
        "2. 高标（连板最高的那只）能不能顶住，决定今天情绪能不能延续；\n"
        "3. 仓位别重，等 9:35 之后再确认方向。"
    )
    tone = "偏冷" if up <= down else "偏暖"
    top_hot = "、".join([h.split("（")[0] for h in hot[:2]]) or "有没有新方向"
    lines.append(
        f"\n**一句话**：昨天涨停 {limit_up} 家、最高 {cons} 板，市场情绪{tone}，"
        f"今天先看{top_hot}能不能接上，接不上就等。"
    )
    lines.append(f"\n{DISCLAIMER}")
    return "\n".join(lines)


def _yi(amount: float | None) -> str:
    if amount is None:
        return "—"
    return f"{amount / 1e8:.1f}"


# ---------------------------------------------------------------- 02 竞价选股


def _tencent_vol_ratios(codes: Sequence[str], batch: int = 60) -> dict[str, float]:
    """用腾讯行情补「量比」——这一步是竞价选股的命门。

    背景：东财 push2 被本机限流后，主源降级到新浪全市场快照，而**新浪快照没有量比字段**，
    于是 quote.vol_ratio 全为 null，选股必然选不出来（实测 1501 条全 null）。
    腾讯 `qt.gtimg.cn` 一次可查多只，第 49 个字段就是量比，编码 GBK。
    """
    out: dict[str, float] = {}
    if not codes:
        return out
    import urllib.request

    for i in range(0, len(codes), batch):
        chunk = list(codes[i:i + batch])
        q = ",".join(("sh" if c.startswith(("6", "5", "9")) else "sz") + c for c in chunk)
        url = "https://qt.gtimg.cn/q=" + q
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                "Referer": "https://gu.qq.com/",
            })
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
                raw = resp.read().decode("gbk", "ignore")
        except Exception:  # noqa: BLE001
            continue
        for line in raw.split(";"):
            if "~" not in line:
                continue
            f = line.split("~")
            if len(f) < 50:
                continue
            code, vr = f[2].strip(), _num(f[49])
            if code and vr is not None and vr > 0:
                out[code] = vr
    return out


def build_auction(d: Mapping[str, Any], date: str, *, live: bool = True) -> str:
    quotes = (d.get("quote") or {}).get("records") or []
    # 量比优先用快照里的，没有就用腾讯补（竞价时点这一列必须真实，不能拿空值凑）
    need = [str(r.get("code")) for r in quotes
            if r.get("code") and _num(r.get("vol_ratio")) is None]
    filled = _tencent_vol_ratios(need) if (need and live) else {}

    rows: list[dict] = []
    for r in quotes:
        chg = _num(r.get("change_pct"))
        vr = _num(r.get("vol_ratio")) or filled.get(str(r.get("code") or ""))
        name = str(r.get("name") or "").strip()
        code = str(r.get("code") or "").strip()
        if not name or not code or chg is None or vr is None:
            continue
        if 3.0 <= chg <= 5.0:          # 老师的筛选口径：删掉 5% 以上、3% 以下
            rows.append({"name": name, "code": code, "vr": vr, "chg": chg,
                         "price": _num(r.get("price")), "amount": _num(r.get("amount"))})
    rows.sort(key=lambda x: -x["vr"])
    top = rows[:30]
    pick = top[0] if top else None

    lines: list[str] = []
    lines.append(f"**{date} 早盘集合竞价擒牛选股**\n")
    lines.append("**四步照着做**：")
    lines.append("1. 打开看盘软件，输入 60，打开排行榜；")
    lines.append("2. 点量比排行；")
    lines.append("3. 选前 30 只加进新建板块，板块名用今天的日期；")
    lines.append("4. 按涨幅排序，把涨幅 5% 以上和 3% 以下的删掉，剩下的就是今天的候选。\n")

    if top:
        lines.append(f"**今天筛完剩 {len(top)} 只**，量比从高到低是：")
        for i, r in enumerate(top[:10], 1):
            lines.append(f"{i}. {r['name']}（{r['code']}）量比 {r['vr']:.2f}，涨幅 {_fmt_pct(r['chg'])}")
        if len(top) > 10:
            lines.append(f"……后面还有 {len(top) - 10} 只，名单见文末。")
    else:
        lines.append("**今天筛完是 0 只**——量比和涨幅同时达标的没有，说明早盘资金没形成合力，这种日子不勉强做。")

    if pick:
        lines.append(
            f"\n**今天重点盯这 1 只：{pick['name']}（{pick['code']}）**\n"
            f"量比 {pick['vr']:.2f} 是筛完这批里最高的，说明竞价阶段资金关注度最强；"
            f"涨幅 {_fmt_pct(pick['chg'])} 还在可跟的区间里，没被抢到高位。"
            f"开盘后看它能不能在 9:31—9:35 站稳均线，站住才跟，站不住就放过。"
        )
        lines.append("\n**为什么不选更高的**：涨幅超过 5% 的，追进去就是给别人抬轿；低于 3% 的，说明资金根本没兴趣。3%—5% 这个区间是量比和涨幅都还有空间的位置。")
    lines.append(f"\n{DISCLAIMER}")
    if len(top) > 10:
        lines.append("\n---\n完整候选名单：")
        for i, r in enumerate(top, 1):
            lines.append(f"{i}. {r['name']}（{r['code']}）｜量比 {r['vr']:.2f}｜涨幅 {_fmt_pct(r['chg'])}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 03 午评


def build_midday(d: Mapping[str, Any], date: str) -> str:
    pool = (d.get("limit_up_pool") or {}).get("records") or []
    breadth = d.get("x_breadth") or {}
    sectors = (d.get("fund_flow") or {}).get("records") or []
    rpt = load_engine_report(date, "midday")

    limit_up = len(pool)
    up = int(_num(breadth.get("up_count"), 0) or 0)
    down = int(_num(breadth.get("down_count"), 0) or 0)
    leaders = [str(r.get("name") or "") for r in pool[:3] if r.get("name")]
    hot = []
    for r in sectors:
        name = str(r.get("scope_name") or "").strip()
        amt = _num(r.get("net_amount"))
        if name and amt is not None and amt > 0:
            hot.append(name)
        if len(hot) >= 2:
            break

    lines = [f"**{date} 午评（14:00 发群版）**\n"]
    lines.append(
        f"上午收盘，涨停 {limit_up} 家，涨跌家数 {up}:{down}，"
        f"{'红盘占多数，情绪还可以' if up > down else '绿盘居多，赚钱效应一般'}。"
    )
    if leaders:
        lines.append(f"领涨的是{'、'.join(leaders)}，资金主要在这几个方向里转。")
    if hot:
        lines.append(f"板块上{'、'.join(hot)}净流入靠前，下午看它们能不能延续。")
    lines.append(
        "\n**下午两个观察点**：\n"
        "1. 上午涨停的能不能封住到尾盘，封不住就是分歧；\n"
        "2. 有没有新的方向站出来接力，没有的话下午就是磨。"
    )
    lines.append(
        f"\n**一句话**：上午{'红了' if up > down else '绿了'}大半，涨停 {limit_up} 家，"
        f"下午看高标能不能撑住、有没有新方向接力，两个都没有就收工。"
    )
    lines.append(f"\n{DISCLAIMER}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 04 晚间复盘


def build_evening(d: Mapping[str, Any], date: str) -> str:
    pool = (d.get("limit_up_pool") or {}).get("records") or []
    lhb = (d.get("lhb") or {}).get("records") or []
    breadth = d.get("x_breadth") or {}
    rpt = load_engine_report(date, "evening")

    limit_up = len(pool)
    up = int(_num(breadth.get("up_count"), 0) or 0)
    down = int(_num(breadth.get("down_count"), 0) or 0)
    cons = max((int(_num(r.get("consecutive_days"), 0) or 0) for r in pool), default=0)
    top_boards = [r for r in pool if int(_num(r.get("consecutive_days"), 0) or 0) >= max(2, cons - 1)][:3]

    lines = [f"**{date} 晚间复盘**\n"]
    lines.append("**一、今天盘面**")
    lines.append(
        f"涨停 {limit_up} 家，最高 {cons} 板，涨跌家数 {up}:{down}。"
        f"{'指数和情绪同步走强，属于能做的日子。' if up > down else '指数一般但个股偏弱，属于要小心的日子。'}"
    )
    if top_boards:
        names = "、".join(f"{r.get('name')}（{int(_num(r.get('consecutive_days'), 0) or 0)} 板）" for r in top_boards)
        lines.append(f"高标是 {names}，明天它们能不能晋级，直接决定情绪往哪走。")

    lines.append("\n**二、龙虎榜说了什么**")
    picked = 0
    for r in lhb:
        name = str(r.get("name") or "").strip()
        net = _num(r.get("net_buy"))
        if not name or net is None or abs(net) < 1e8:
            continue
        direction = "买入" if net > 0 else "卖出"
        lines.append(
            f"{name}（{r.get('code')}）今天被资金净{direction} {abs(net) / 1e8:.2f} 亿，"
            f"{'说明有主力在这个位置承接。' if net > 0 else '说明有人在借反弹出货，别接。'}"
        )
        picked += 1
        if picked >= 3:
            break
    if not picked:
        lines.append("今天龙虎榜没有单笔过亿的买卖，说明大资金也在观望，没有明确表态。")
    if picked:
        lines.append("从这几只看，短线资金还是围着当下最热的那条线在做，没有扩散到别的地方。")

    lines.append("\n**三、明天看什么**")
    lines.append(
        f"今天涨停 {limit_up} 家、最高 {cons} 板，"
        f"{'赚钱效应还在，明天可以接着做。' if limit_up >= 40 else '涨停家数不多，明天要谨慎。'}"
    )
    lines.append(
        f"1. 高标能不能继续晋级——能，情绪延续；不能，就要防分歧；\n"
        f"2. 今天涨停的这批明天有没有溢价，低开就是资金不认；\n"
        f"3. 仓位保持轻，等方向明确了再加。"
    )
    lines.append(f"\n{DISCLAIMER}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 05 主题简报


HK_IMPACT = "港股这边动，A 股同产业链的方向开盘往往会跟着反应，可以提前留意联动。"
AI_IMPACT = "AI 这条线只要海外还在往前推，A 股的算力、应用端就有反复活跃的理由。"
TRUMP_IMPACT = "特朗普的动作主要影响出口链和避险方向，遇到相关消息先看这两头。"
FLOW_KEYS = ("外汇", "跨境", "取现", "港卡", "银行卡", "黄金", "购汇", "结汇", "限额", "反洗钱", "资金出境")
FLOW_POLICY_WORDS = ("外汇局", "人民银行", "央行", "银保监", "金融监管", "海关", "国务院", "政策", "新规",
                     "通知", "办法", "规定", "额度", "限制", "试点")
FLOW_NOISE = ("股价", "报价", "美元", "涨跌", "收盘", "开盘", "市值", "评级", "目标价")

TYPE_CN = {
    "tariff": "关税", "fed_rate": "美联储利率", "chip_export": "芯片出口管制",
    "sanction": "制裁", "geopolitics": "地缘政治", "defense": "国防",
    "energy": "能源", "regulation": "监管",
}


def _event_line(e: Mapping[str, Any]) -> str:
    """把事件压成一句中文：类型 + 原文标题 + 影响板块。"""
    et = str(e.get("event_type") or "")
    head = TYPE_CN.get(et, "")
    title = _short(e.get("title"), 52)
    sectors = [str(s.get("sector_name") or "") for s in (e.get("mapped_sectors") or []) if s.get("sector_name")]
    tail = f"（影响：{'、'.join(sectors[:3])}）" if sectors else ""
    return f"- 【{head}】{title}{tail}" if head else f"- {title}{tail}"


TRUMP_TYPES = {"tariff", "fed_rate", "chip_export", "sanction", "geopolitics",
               "energy", "defense", "regulation"}
AI_KEYS = ("人工智能", "大模型", "算力", "GPU", "英伟达", "OpenAI", "AI芯片", "智算", "机器人")


def _split_events(events: Sequence[Mapping[str, Any]]) -> tuple[list, list]:
    """把合并后的事件流拆成「AI」与「特朗普/宏观」两堆。

    事件记录里没有 zone 字段（zone 在信封上，dashboard 合并后丢了），
    所以按 event_type + 标题关键词判定，宁可漏判也不硬凑。
    """
    ai, tr = [], []
    for e in events:
        text = f"{e.get('title') or ''}{e.get('summary') or ''}"[:300]
        et = str(e.get("event_type") or "")
        if any(k in text for k in AI_KEYS):
            ai.append(e)
        elif et in TRUMP_TYPES:
            tr.append(e)
    ai.sort(key=lambda x: -(_num(x.get("intensity"), 0) or 0))
    tr.sort(key=lambda x: -(_num(x.get("intensity"), 0) or 0))
    return ai, tr


def build_topics(d: Mapping[str, Any], date: str, *, live: bool = True) -> str:
    events = (d.get("event") or {}).get("records") or []
    hk = (d.get("hk_quote") or {}).get("records") or []
    news = load_news_stream(date, live=live)
    ai_events, tr_events = _split_events(events)

    lines = [f"**{date} 主题简报（讲课素材）**\n"]

    lines.append("## 一、港股")
    hk_rows = [r for r in hk if r.get("name")][:3]
    if hk_rows:
        for r in hk_rows:
            lines.append(f"- {r.get('name')} {_fmt_pct(r.get('change_pct'))}")
        lines.append(f"\n{HK_IMPACT}")
    else:
        lines.append("今天港股没有拿到报价数据，这条先跳过。")

    lines.append("\n## 二、人工智能")
    if ai_events:
        for e in ai_events[:2]:
            lines.append(_event_line(e))
        lines.append(f"\n{AI_IMPACT}")
    else:
        lines.append("今天没有高强度的 AI 事件。")

    lines.append("\n## 三、特朗普")
    if tr_events:
        for e in tr_events[:2]:
            lines.append(_event_line(e))
        lines.append(f"\n{TRUMP_IMPACT}")
    else:
        lines.append("今天没有高强度的特朗普相关事件。")

    lines.append("\n## 四、金流政策（银行卡 / 港卡 / 黄金 / 取现）")
    # 只认「政策类」命中：标题命中，或正文命中且同句出现监管机构/政策词；剔除行情噪音
    flow_hits: list[Mapping[str, Any]] = []
    for n in news:
        title = str(n.get("title") or "")
        body = str(n.get("content") or "")[:600]
        if any(k in body for k in FLOW_NOISE) and not any(k in title for k in FLOW_KEYS):
            continue
        hit_title = any(k in title for k in FLOW_KEYS)
        hit_policy = any(k in body for k in FLOW_KEYS) and any(k in body for k in FLOW_POLICY_WORDS)
        if hit_title or hit_policy:
            flow_hits.append(n)
    if flow_hits:
        for n in flow_hits[:3]:
            lines.append(f"- {_short(n.get('title'), 60)}")
        lines.append("\n这类政策直接影响跨境资金和黄金买卖的便利度，讲课可以按「政策变了 → 普通人怎么办」这个思路展开。")
    else:
        lines.append("今天没有检索到银行卡/港卡/黄金/取现相关的新政策。")
    lines.append(f"\n{DISCLAIMER}")
    return "\n".join(lines)


def load_news_stream(date: str, *, live: bool = True) -> list[dict]:
    """先读落盘的快讯；没有再现场取一次（讲课包要能独立跑，不依赖 run_day 先跑过）。"""
    for p in (ROOT / "data" / "std" / date / "news_stream.jsonl",
              ROOT / "data" / "cache" / "news" / f"{date}.json"):
        if not p.is_file():
            continue
        try:
            if p.suffix == ".jsonl":
                return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
            return json.loads(p.read_text(encoding="utf-8")).get("records") or []
        except Exception:  # noqa: BLE001
            continue
    if not live:
        return []
    try:
        from yf.collectors.news import fetch_news

        env = fetch_news(trade_date=date)
        return env.get("records") or []
    except Exception:  # noqa: BLE001
        return []


# ---------------------------------------------------------------- main


def build(date: str, out_dir: Path | None = None) -> Path:
    d = load_dashboard(date)
    out = out_dir or (ROOT / "output" / date / "teach")
    out.mkdir(parents=True, exist_ok=True)
    parts = [
        ("01-盘前策略.md", build_premarket(d, date)),
        ("02-竞价选股.md", build_auction(d, date)),
        ("03-午评.md", build_midday(d, date)),
        ("04-晚间复盘.md", build_evening(d, date)),
        ("05-主题简报.md", build_topics(d, date)),
    ]
    for name, text in parts:
        (out / name).write_text(text + "\n", encoding="utf-8")
    all_text = "\n\n---\n\n".join(t for _, t in parts)
    (out / "00-全部文案.md").write_text(all_text + "\n", encoding="utf-8")
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成讲课用文案包")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    out = build(args.date, Path(args.out) if args.out else None)
    files = sorted(p.name for p in out.glob("*.md"))
    print(f"文案包已生成：{out}")
    for f in files:
        print("  -", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
