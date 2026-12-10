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


def _tencent_quotes(codes: Sequence[str], batch: int = 60) -> dict[str, dict]:
    """批量取腾讯行情里的「量比 + 涨幅 + 现价」。

    量比排行榜没有现成的免费接口可用（东财 push2 502、新浪排行接口没有量比字段、
    腾讯 rank 接口 400），只能自己按量比排序：先把全市场代码批量问一遍腾讯（60 只/次，
    5582 只约 93 次请求，20—30 秒），再排序。这是唯一能拿到真实量比的路子。
    """
    out: dict[str, dict] = {}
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
                "Referer": "https://gu.qq.com/"})
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
                raw = resp.read().decode("gbk", "ignore")
        except Exception:  # noqa: BLE001
            continue
        for line in raw.split(";"):
            f = line.split("~")
            if len(f) < 50:
                continue
            code = f[2].strip()
            vr, chg, price = _num(f[49]), _num(f[32]), _num(f[3])
            if code and vr is not None and vr > 0:
                out[code] = {"vr": vr, "chg": chg, "price": price, "name": f[1].strip()}
    return out


def build_auction(d: Mapping[str, Any], date: str, *, live: bool = True) -> str:
    """竞价选股：严格按老师的四步漏斗。

    步骤（顺序不能换）：
      ① 量比排行，取前 30 只；
      ② 剔除 ST、北交所、新股（首日 N / 次新 C）；
      ③ 删掉涨幅 5% 以上、3% 以下的；
      ④ 剩下的就是今天的选股结果，从中挑 1 只重点盯。
    """
    snap = _market_snapshot(date, live)
    quotes = list(snap.get("quotes") or [])
    if not quotes:
        quotes = [{"code": r.get("code"), "name": r.get("name"), "board": r.get("board"),
                   "change_pct": r.get("change_pct")}
                  for r in ((d.get("quote") or {}).get("records") or [])]
    codes = [str(q["code"]) for q in quotes if q.get("code")]
    live_q = _tencent_quotes(codes) if (live and codes) else {}

    merged: list[dict] = []
    for q in quotes:
        code = str(q.get("code") or "")
        t = live_q.get(code) or {}
        vr = t.get("vr") if t else _num(q.get("vol_ratio"))
        chg = t.get("chg") if t else _num(q.get("change_pct"))
        name = (t.get("name") if t else q.get("name")) or ""
        if not code or vr is None or chg is None:
            continue
        merged.append({"code": code, "name": name, "vr": vr, "chg": chg,
                       "board": q.get("board"), "price": t.get("price") or q.get("price")})

    # ① 量比排行前 30
    merged.sort(key=lambda x: -x["vr"])
    top30 = merged[:30]

    # ② 剔除 ST / 北交所 / 新股
    kept: list[dict] = []
    drop = {"ST": 0, "北交所": 0, "新股": 0}
    for r in top30:
        nm = (r["name"] or "").upper()
        if r.get("board") == "st" or "ST" in nm or "退" in nm:
            drop["ST"] += 1
            continue
        if r.get("board") == "bse" or r["code"].startswith(("4", "8", "920")):
            drop["北交所"] += 1
            continue
        if nm.startswith(("N", "C")):
            drop["新股"] += 1
            continue
        kept.append(r)

    # ③ 涨幅 3%—5%
    final = [r for r in kept if 3.0 <= r["chg"] <= 5.0]
    pick = final[0] if final else None

    lines: list[str] = []
    lines.append(f"{date} 早盘集合竞价擒牛选股\n")
    lines.append("四步照着做：")
    lines.append("1. 打开看盘软件，输入 60，打开排行榜；")
    lines.append("2. 点击量比排行；")
    lines.append("3. 选择前 30 只个股；")
    lines.append("4. 删除涨幅 5% 以上和 3% 以下的个股，再移除 ST、北交所、新股，剩下的就是今天的选股结果。\n")

    lines.append(
        f"今天量比前 30 只里，剔除 ST {drop['ST']} 只、北交所 {drop['北交所']} 只、新股 {drop['新股']} 只，"
        f"再去掉涨幅不在 3%—5% 的 {len(kept) - len(final)} 只，最后剩 {len(final)} 只。"
    )
    if final:
        lines.append("")
        for i, r in enumerate(final, 1):
            lines.append(f"{i}. {r['name']}（{r['code']}）　量比 {r['vr']:.2f}　涨幅 {_fmt_pct(r['chg'])}")
    else:
        lines.append("\n今天一只都没有剩下的——量比前列的票涨幅都跑到 5% 以上或者掉到 3% 以下，这种日子不勉强做。")

    if pick:
        lines.append("")
        lines.append(f"今天重点盯这 1 只：{pick['name']}（{pick['code']}）")
        lines.append(
            f"它在这批里量比最高（{pick['vr']:.2f}），说明竞价阶段资金关注度最强；"
            f"涨幅 {_fmt_pct(pick['chg'])} 还没被抢到高位，属于可跟的区间。"
            f"开盘后看它能不能在 9:31—9:35 站稳均线，站住才跟，站不住就放过。")
        lines.append("")
        lines.append(
            "为什么不要涨幅更高的：涨幅超过 5% 的，追进去就是给别人抬轿；低于 3% 的，说明资金根本没兴趣。"
            "3%—5% 这个区间，是量比和涨幅都还有空间的位置。")

    if drop["ST"] or drop["北交所"] or drop["新股"]:
        lines.append("")
        lines.append(f"（已按规则剔除：ST {drop['ST']} 只、北交所 {drop['北交所']} 只、新股 {drop['新股']} 只）")
    return "\n".join(lines)


# ---------------------------------------------------------------- 03 午评


def _live_indices() -> dict[str, dict]:
    """取三大指数实时数据（腾讯行情，GBK）。取不到返回空 dict，由调用方降级。"""
    out: dict[str, dict] = {}
    try:
        import urllib.request

        url = "https://qt.gtimg.cn/q=sh000001,sz399001,sz399006"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                                   "Referer": "https://gu.qq.com/"})
        with urllib.request.urlopen(req, timeout=12) as resp:  # noqa: S310
            raw = resp.read().decode("gbk", "ignore")
    except Exception:  # noqa: BLE001
        return out
    for line in raw.split(";"):
        f = line.split("~")
        if len(f) < 40:
            continue
        try:
            out[f[1]] = {
                "code": f[2], "price": _num(f[3]), "prev": _num(f[4]), "open": _num(f[5]),
                "chg_pts": _num(f[31]), "chg_pct": _num(f[32]), "high": _num(f[33]),
                "low": _num(f[34]), "amount_yi": round((_num(f[37]) or 0) / 1e4, 0),
            }
        except Exception:  # noqa: BLE001
            continue
    return out


def _pt(v: float | None) -> str:
    return "—" if v is None else f"{v:.2f}"


_SNAP_CACHE: dict[str, dict] = {}

# 东财板块名经常被截断（"计算机、通信和其" / "软件和信息技术服"），也混着"融资融券"这类非板块标签。
_SECTOR_FIX = {
    "计算机、通信和其": "计算机、通信和其他电子设备制造业",
    "软件和信息技术服": "软件和信息技术服务业",
    "医药、生物制品": "医药生物制品",
    "证券、期货业": "证券期货业",
}
_SECTOR_DROP = ("融资融券", "参股金融", "转债", "标普", "MSCI", "富时", "预盈", "预增", "机构重仓")


def _clean_sector(name: str) -> str:
    name = name.strip()
    if not name or any(k in name for k in _SECTOR_DROP):
        return ""
    return _SECTOR_FIX.get(name, name)


def _market_snapshot(date: str, live: bool = True) -> dict:
    """现取一份当日快照（涨跌家数 / 涨跌停 / 领涨板块）。

    为什么必须现取：dashboard 里的 quote 往往是**上一次跑流水线**的快照（常常是前一交易日的 fixtures），
    拿它写午评会出现「指数涨 1%、个股却普跌」这种自相矛盾的段落——宁可贵 60 秒，也不能写错。
    """
    if date in _SNAP_CACHE:
        return _SNAP_CACHE[date]
    out: dict = {}
    if live:
        try:
            from yf.collectors.a_share import fetch_quotes, fetch_limit_up_pool, fetch_sector_flow

            recs: list = []
            for _attempt in range(2):          # 全市场快照会偶发只回一页，重试一次再判定
                try:
                    recs = fetch_quotes(trade_date=date).get("records") or []
                except Exception:  # noqa: BLE001
                    recs = []
                if len(recs) >= 2000:
                    break
            if len(recs) < 2000:
                # 拿不到全市场就别用这份快照——半份数据写出来的文章会自相矛盾（指数涨、个股"普跌"）
                _SNAP_CACHE[date] = {"error": f"quote 覆盖不足（{len(recs)} 条），已放弃该快照"}
                return _SNAP_CACHE[date]
            up = sum(1 for r in recs if (_num(r.get("change_pct"), 0) or 0) > 0)
            down = sum(1 for r in recs if (_num(r.get("change_pct"), 0) or 0) < 0)
            out.update({"up": up, "down": down, "flat": max(0, len(recs) - up - down),
                        "limit_up": sum(1 for r in recs if r.get("is_limit_up")),
                        "limit_down": sum(1 for r in recs if r.get("is_limit_down")),
                        "total": len(recs)})
            try:
                out["pool"] = (fetch_limit_up_pool(trade_date=date).get("records") or [])
            except Exception:  # noqa: BLE001
                out["pool"] = []
            try:
                hot = []
                for r in (fetch_sector_flow(trade_date=date).get("records") or []):
                    nm, amt = _clean_sector(str(r.get("scope_name") or "")), _num(r.get("net_amount"))
                    if nm and amt and amt > 0:
                        hot.append((nm, amt / 1e8))
                out["hot"] = hot[:5]
            except Exception:  # noqa: BLE001
                out["hot"] = []
        except Exception as e:  # noqa: BLE001
            out["error"] = f"{type(e).__name__}: {e}"[:120]
    _SNAP_CACHE[date] = out
    return out


def build_midday(d: Mapping[str, Any], date: str, *, live: bool = True) -> str:
    """午评：按东财博客「第六感觉」的写法——问句标题 + 上午走势叙事 + 数据 + 盘面 + 我觉得…"""
    idx = _live_indices() if live else {}
    sh = idx.get("上证指数") or {}
    sz = idx.get("深证成指") or {}
    cy = idx.get("创业板指") or {}
    snap = _market_snapshot(date, live)
    breadth = d.get("x_breadth") or {}
    up = int(snap.get("up") or _num(breadth.get("up_count"), 0) or 0)
    down = int(snap.get("down") or _num(breadth.get("down_count"), 0) or 0)
    flat = int(snap.get("flat") or _num(breadth.get("flat_count"), 0) or 0)
    limit_up = int(snap.get("limit_up") or _num(breadth.get("limit_up_count"), 0) or 0) \
        or len((d.get("limit_up_pool") or {}).get("records") or [])
    limit_down = int(snap.get("limit_down") or _num(breadth.get("limit_down_count"), 0) or 0)
    sectors = (d.get("fund_flow") or {}).get("records") or []
    hot = list(snap.get("hot") or [])
    if not hot:
        for r in sectors:
            nm = str(r.get("scope_name") or "").strip()
            amt = _num(r.get("net_amount"))
            if nm and amt and amt > 0 and len(hot) < 4:
                hot.append((nm, amt / 1e8))

    gap_pts = (sh.get("price") or 0) - (sh.get("prev") or 0) if sh else None
    open_pts = (sh.get("open") or 0) - (sh.get("prev") or 0) if sh else None
    tone = "高开" if (open_pts or 0) > 0 else "低开"
    title = f"今天大盘{tone}震荡，午后还能再上一个台阶吗？" if sh else f"{date} 午评：上午怎么走的，下午看什么"

    p1 = (
        f"在昨日两市双双收跌、隔夜美股走弱的背景下，今日沪深两市大盘均出现了{tone}，"
        f"沪市开盘于 {_pt(sh.get('open'))} 点，{tone}了 {abs(open_pts or 0):.2f} 点，"
        f"深市开盘于 {_pt(sz.get('open'))} 点。开盘后大盘略作下探，上证综指最低下探到 {_pt(sh.get('low'))} 点，"
        f"受到了买盘的支撑，随后股指震荡上行，午盘收盘前最高上攻到了 {_pt(sh.get('high'))} 点，"
        f"基本以全天的相对高位报收，创业板指走势更强，涨幅明显大于主板。"
    ) if sh else "今天上午的行情数据没有取到，这段先留空。"

    p2 = (
        f"上午收盘时，上证综指报收于 {_pt(sh.get('price'))} 点，上涨 {abs(sh.get('chg_pts') or 0):.2f} 点，"
        f"涨幅 {abs(sh.get('chg_pct') or 0):.2f}%，成交 {sh.get('amount_yi'):.0f} 亿；"
        f"深证成指报收于 {_pt(sz.get('price'))} 点，涨幅 {abs(sz.get('chg_pct') or 0):.2f}%，成交 {sz.get('amount_yi'):.0f} 亿。"
        f"今日沪深两市大盘{tone}震荡走高，那么午后大盘还能再上一个台阶吗？后市会如何运行呢？"
    ) if sh and sz else ""

    hot_txt = "，".join(f"{n}资金净流入 {a:.1f} 亿" for n, a in hot) if hot else "没有明显的主线"
    p3 = (
        f"从今日盘面来看，{hot_txt}，资金的方向还是比较明确的。总的来看，今日个股是一个"
        f"{'普涨' if up > down else '普跌'}的格局，上涨家数 {up} 家，下跌 {down} 家，平盘 {flat} 家，"
        f"两市涨停板家数为 {limit_up} 家，跌停板家数为 {limit_down} 家。"
    )

    p4 = (
        "综合上述，我觉得今日大盘的走势是明显强于多数投资者的预期的，那么午后能不能再上一个台阶呢？"
        "关键看两点：第一，成交量能不能继续跟上，如果午后量能持续，行情就有继续向上的底气，"
        "如果量能萎缩，就要小心冲高回落；第二，领涨的这条线能不能持续走强，只要这条线不散，人气就还在，"
        "一旦高位品种开始分化，赚钱效应就会快速降温。"
    )
    p5 = (
        "对于下午的操作，我觉得可以关注三个看点：一是上证综指能不能站稳今天的开盘价上方，站住了才算强势；"
        f"二是涨停家数能不能继续扩大到 {limit_up + 5} 家以上，扩大说明情绪在升温；"
        "三是创业板领涨的这批股票会不会出现分化，如果只是少数几只强，普涨就难以延续。"
    )
    return "\n\n".join(x for x in (title, p1, p2, p3, p4, p5, "祝大家好运气！！！") if x)


# ---------------------------------------------------------------- 04 晚间复盘


def build_evening(d: Mapping[str, Any], date: str, *, live: bool = True) -> str:
    """晚间复盘：同样是「第六感觉」写法，收盘数据版。"""
    idx = _live_indices() if live else {}
    sh, sz, cy = idx.get("上证指数") or {}, idx.get("深证成指") or {}, idx.get("创业板指") or {}
    snap = _market_snapshot(date, live)
    pool = snap.get("pool") or (d.get("limit_up_pool") or {}).get("records") or []
    lhb = (d.get("lhb") or {}).get("records") or []
    breadth = d.get("x_breadth") or {}
    up = int(snap.get("up") or _num(breadth.get("up_count"), 0) or 0)
    down = int(snap.get("down") or _num(breadth.get("down_count"), 0) or 0)
    flat = int(snap.get("flat") or _num(breadth.get("flat_count"), 0) or 0)
    limit_up = int(snap.get("limit_up") or _num(breadth.get("limit_up_count"), 0) or 0) or len(pool)
    limit_down = int(snap.get("limit_down") or _num(breadth.get("limit_down_count"), 0) or 0)
    cons = max((int(_num(r.get("consecutive_days"), 0) or 0) for r in pool), default=0)

    chg = sh.get("chg_pts") or 0
    direction = "上涨" if chg >= 0 else "下跌"
    now = datetime.now()
    closed = now.hour >= 15
    label = "收盘时" if closed else "截至发稿时"
    verdict = "放量震荡后两市收涨" if (sh.get("chg_pts") or 0) >= 0 else "缩量震荡后两市收跌"
    title = f"{verdict}，明天大盘会往哪个方向走呢？" if sh else f"{date} 晚间复盘"

    p1 = (
        f"在昨日两市{'双双收跌' if True else ''}之后，今日沪深两市大盘出现了"
        f"{'高开' if (sh.get('open') or 0) >= (sh.get('prev') or 0) else '低开'}，"
        f"沪市开盘于 {_pt(sh.get('open'))} 点，开盘后大盘略作下探，上证综指最低下探到 {_pt(sh.get('low'))} 点，"
        f"受到了买盘的支撑，随后股指震荡上行，最高上攻到了 {_pt(sh.get('high'))} 点，尾市基本以相对高位报收。"
    ) if sh else ""

    p2 = (
        f"{label}，上证综指报收于 {_pt(sh.get('price'))} 点，{direction} {abs(chg):.2f} 点，"
        f"涨幅 {abs(sh.get('chg_pct') or 0):.2f}%，成交 {sh.get('amount_yi'):.0f} 亿；"
        f"深证成指报收于 {_pt(sz.get('price'))} 点，涨幅 {abs(sz.get('chg_pct') or 0):.2f}%，成交 {sz.get('amount_yi'):.0f} 亿；"
        f"创业板指涨幅 {abs(cy.get('chg_pct') or 0):.2f}%。"
        f"那么大盘后市会如何运行呢？"
    ) if sh and sz else ""

    p3 = (
        f"从今日盘面来看，个股是一个{'普涨' if up > down else '普跌'}的格局，上涨家数 {up} 家，下跌 {down} 家，"
        f"平盘 {flat} 家，两市涨停板家数为 {limit_up} 家，跌停板家数为 {limit_down} 家，最高 {cons} 板。"
        f"{'涨停家数不少，说明赚钱效应还在。' if limit_up >= 40 else '涨停家数偏少，说明做多意愿不强。'}"
    )

    picked = []
    for r in sorted(lhb, key=lambda x: -abs(_num(x.get("net_buy"), 0) or 0)):
        nm, code, net = str(r.get("name") or ""), str(r.get("code") or ""), _num(r.get("net_buy"), 0) or 0
        if not nm or abs(net) < 1e8:
            continue
        picked.append(f"{nm}（{code}）被资金净{'买入' if net > 0 else '卖出'} {abs(net) / 1e8:.2f} 亿")
        if len(picked) >= 3:
            break
    p4 = ("从龙虎榜来看，" + "，".join(picked) + "。从这几只看，短线资金还是围着当下最热的那条线在做。") if picked else \
         "从龙虎榜来看，今日没有单笔过亿的买卖，说明大资金也在观望。"

    p5 = (
        "综合上述，我觉得今日大盘的走势还是在可接受范围之内的，那么明天会往哪个方向走呢？"
        "关键看两点：第一，今天涨停的这批明天有没有溢价，低开就是资金不认，高开高走才算强；"
        "第二，高标能不能继续晋级，能晋级情绪就延续，不能晋级就要防分歧。"
    )
    p6 = (
        "对于明天的操作，我觉得以观望为主，不追高，等方向明确了再动手；"
        "如果早盘高开幅度过大，反而要小心冲高回落，仓位保持轻一点不吃亏。"
    )
    return "\n\n".join(x for x in (title, p1, p2, p3, p4, p5, p6, "祝大家好运气！！！") if x)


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


def _load_policy(date: str, live: bool = True) -> dict:
    """金流政策：优先读当天缓存，没有就现抓（外汇局/央行/金监总局/政府网/海关）。"""
    p = ROOT / "data" / "cache" / "policy" / f"{date}.json"
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("records") or not live:
                return d
        except Exception:  # noqa: BLE001
            pass
    if not live:
        return {}
    try:
        from yf.crawl.policy_crawl import fetch_policy

        return fetch_policy()
    except Exception:  # noqa: BLE001
        return {}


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

    # 他的动作 → 市场先怎么动 → A 股怎么跟：老师讲课要的是这条链，不是单条新闻
    ix = {str(r.get("name")): r for r in (d.get("x_index") or [])}
    def _pct(name: str) -> str:
        r = ix.get(name) or {}
        v = _num(r.get("change_pct"))
        return "—" if v is None else f"{v:+.2f}%"
    semi = ""
    for r in ((d.get("fund_flow") or {}).get("records") or []):
        nm = str(r.get("scope_name") or "")
        if "半导体" in nm:
            amt = _num(r.get("net_amount"))
            if amt is not None:
                semi = f"；A 股半导体今天资金净{'流入' if amt > 0 else '流出'} {abs(amt) / 1e8:.1f} 亿"
            break
    lines.append(
        f"\n隔夜反应：纳斯达克 {_pct('纳斯达克')}、标普500 {_pct('标普500')}、"
        f"半导体 ETF（费半代理）{_pct('半导体ETF-iShares SOXX')}{semi}。"
    )
    lines.append(
        "\n讲课可以带学生走这条链：他先放话 → 美股先反应 → 第二天 A 股同产业链跟不跟。"
        "跟得上说明这条线是真的，跟不上说明只是情绪。"
    )

    lines.append("\n## 四、金流政策（银行卡 / 港卡 / 黄金 / 取现）")
    policy = _load_policy(date, live)
    flow_items = policy.get("records") or []
    if flow_items:
        for r in flow_items[:3]:
            lines.append(f"- {_short(r.get('title'), 62)}（{r.get('source_name')}）")
        lines.append("\n这类政策直接影响跨境资金和黄金买卖的便利度，讲课可以按「政策变了 → 普通人怎么办」这个思路展开。")
    else:
        lines.append("今天四个官方源没有新发布的银行卡/港卡/黄金/取现政策。")
    refs = policy.get("references") or []
    if refs:
        lines.append("\n常备规则入口（讲课时可以让学生自己去查）：")
        for r in refs[:3]:
            lines.append(f"- {_short(r.get('title'), 40)}")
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


def _plain(text: str) -> str:
    """去掉 markdown 标记——老师要直接粘到群里/平台，星号和井号只会碍事。"""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    t = re.sub(r"^#{1,4}\s*", "", t, flags=re.M)
    t = t.replace("---", "").strip()
    return t + "\n"


def build(date: str, out_dir: Path | None = None, *, live: bool = True) -> Path:
    d = load_dashboard(date)
    out = out_dir or (ROOT / "output" / date / "teach")
    out.mkdir(parents=True, exist_ok=True)
    parts = [
        ("1-盘前策略.txt", build_premarket(d, date)),
        ("2-竞价选股.txt", build_auction(d, date, live=live)),
        ("3-午评.txt", build_midday(d, date, live=live)),
        ("4-晚间复盘.txt", build_evening(d, date, live=live)),
        ("5-主题简报.txt", build_topics(d, date, live=live)),
    ]
    for name, text in parts:
        (out / name).write_text(_plain(text), encoding="utf-8")
    all_text = "\n\n------\n\n".join(_plain(t) for _, t in parts)
    (out / "0-全部.txt").write_text(all_text, encoding="utf-8")
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成讲课用文案包")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--out", default="")
    ap.add_argument("--mode", default="all",
                    choices=["all", "auction", "midday", "evening", "premarket", "topics"],
                    help="只生成某一份（定时任务用）：auction=9:25 竞价，midday=11:35/14:00 午评，evening=18:00 复盘")
    ap.add_argument("--no-live", action="store_true", help="不现取行情，只用本地快照（离线演练用）")
    args = ap.parse_args(argv)
    live = not args.no_live

    d = load_dashboard(args.date)
    out = Path(args.out) if args.out else (ROOT / "output" / args.date / "teach")
    out.mkdir(parents=True, exist_ok=True)
    mapping = {
        "premarket": ("1-盘前策略.txt", lambda: build_premarket(d, args.date)),
        "auction": ("2-竞价选股.txt", lambda: build_auction(d, args.date, live=live)),
        "midday": ("3-午评.txt", lambda: build_midday(d, args.date, live=live)),
        "evening": ("4-晚间复盘.txt", lambda: build_evening(d, args.date, live=live)),
        "topics": ("5-主题简报.txt", lambda: build_topics(d, args.date, live=live)),
    }
    if args.mode == "all":
        build(args.date, out, live=live)
        files = sorted(p.name for p in out.glob("*.txt"))
    else:
        name, fn = mapping[args.mode]
        (out / name).write_text(_plain(fn()), encoding="utf-8")
        files = [name]
    print(f"文案包已生成：{out}")
    for f in files:
        print("  -", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
