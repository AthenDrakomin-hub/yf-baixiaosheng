"""金流政策爬虫：外汇局 / 央行 / 金监总局 / 海关 / 政府网政策 里挑「跟钱怎么进出有关」的公告。

老师要的不是 A 股资金流，是**银行卡、港卡、购汇结汇、携带现钞、黄金买卖、大额取现**这类
政策动态，讲课时按「政策变了 → 普通人怎么办」展开。所以这个模块只做两件事：

  1. 抓官方发布页（不抓股价、不抓研报、不抓自媒体）；
  2. 用「政策词 + 金流词」双条件过滤，**剔掉行情噪音**（股价/涨跌/报价/评级一律不要）。

用法：
    python -m yf.crawl.policy_crawl --once            # 抓一次，落 data/cache/policy/{date}.json
    python -m yf.crawl.policy_crawl --once --json     # 打印结果
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# 抓哪些页（顺序即优先级）
SOURCES: tuple[dict[str, Any], ...] = (
    {"id": "pbc", "name": "中国人民银行", "url": "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html",
     "render": False, "base": "http://www.pbc.gov.cn"},
    {"id": "gov", "name": "中国政府网·政策", "url": "https://www.gov.cn/zhengce/",
     "render": False, "base": "https://www.gov.cn/zhengce/"},
    {"id": "nfra", "name": "国家金融监督管理总局", "url": "https://www.nfra.gov.cn/cn/view/pages/index/index.html",
     "render": True, "base": "https://www.nfra.gov.cn"},
    {"id": "customs", "name": "海关总署", "url": "http://www.customs.gov.cn/customs/302249/302266/index.html",
     "render": True, "base": "http://www.customs.gov.cn"},
    {"id": "safe", "name": "国家外汇管理局", "url": "https://www.safe.gov.cn/safe/zcfg/index.html",
     "render": True, "base": "https://www.safe.gov.cn"},
)

# 金流词：跟「钱能不能出去、能不能换、能不能带、能不能买金」直接相关
FLOW_WORDS = ("外汇", "购汇", "结汇", "跨境", "跨境理财", "港股通", "港卡", "银行卡", "账户",
              "取现", "现钞", "携带", "黄金", "贵金属", "金条", "积存金", "反洗钱", "大额",
              "限额", "额度", "资金出境", "跨境支付", "人民币跨境", "境外投资", "QDII")
# 政策词：确认这是「规定/通知/办法」而不是新闻评论
POLICY_WORDS = ("通知", "办法", "规定", "公告", "意见", "细则", "指引", "决定", "批复",
                "答记者问", "新闻发布会", "征求意见", "实施", "调整", "规范", "管理")
# 噪音：股价行情、研报、榜单
NOISE_WORDS = ("股价", "涨跌", "涨停", "跌停", "收盘", "开盘", "报价", "市值", "评级",
               "目标价", "龙虎榜", "资金流", "净流入", "净流出", "ETF 行情")


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _http(url: str, timeout: int = 20) -> str:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read()
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def _render(url: str, timeout: int = 25000) -> str:
    """用 Playwright 渲染（金监总局/海关/外汇局对纯 HTTP 有拦截）。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001
        return ""
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            pg = b.new_page(user_agent=UA)
            pg.goto(url, timeout=timeout, wait_until="domcontentloaded")
            pg.wait_for_timeout(1500)
            html = pg.content()
            b.close()
            return html
    except Exception:  # noqa: BLE001
        return ""


NAV_SUFFIX = ("index.html", "/index.htm", "index.shtml")


def _anchors(html: str, base: str) -> list[tuple[str, str]]:
    """抽标题+链接；**栏目页（index.html）单独标出来**，它们是长期规则入口，不是当日新闻。"""
    out: list[tuple[str, str]] = []
    for href, inner in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
        title = _clean(inner)
        if len(title) < 6 or len(title) > 120:
            continue
        url = href if href.startswith("http") else base.rstrip("/") + "/" + href.lstrip("./")
        flag = "nav" if url.rstrip("/").endswith(NAV_SUFFIX) else "article"
        out.append((flag, title, url))  # type: ignore[arg-type]
    return out  # type: ignore[return-value]


def _is_flow_policy(title: str) -> bool:
    """官方发布页上的条目，只要命中金流词就算数——官网本身就代表「政策/权威发布」，
    再强求「通知/办法」这类词会把答记者问、新闻发布会全漏掉。噪音词一律剔。"""
    if any(n in title for n in NOISE_WORDS):
        return False
    return any(w in title for w in FLOW_WORDS)


def fetch_policy(limit_per_source: int = 8) -> dict:
    records: list[dict] = []
    refs: list[dict] = []
    errors: list[str] = []
    stats: dict[str, dict] = {}
    for src in SOURCES:
        try:
            html = _render(src["url"]) if src.get("render") else ""
            if not html:
                html = _http(src["url"])
            items = _anchors(html, src["base"])
            arts = [(t, u) for flag, t, u in items if flag == "article" and _is_flow_policy(t)]
            navs = [(t, u) for flag, t, u in items if flag == "nav" and _is_flow_policy(t)]
            stats[src["id"]] = {"name": src["name"], "anchors": len(items),
                                "articles": len(arts), "refs": len(navs)}
            for t, u in arts[:limit_per_source]:
                records.append({
                    "title": t, "url": u, "source_name": src["name"],
                    "source_id": src["id"], "source_type": "official",
                    "publish_time": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "language": "zh",
                })
            for t, u in navs[:3]:          # 栏目页留作「常备规则入口」
                refs.append({"title": t, "url": u, "source_name": src["name"]})
        except Exception as e:  # noqa: BLE001
            errors.append(f"{src['id']}: {type(e).__name__}: {str(e)[:80]}")
            stats[src["id"]] = {"name": src["name"], "error": errors[-1]}
        time.sleep(1)
    # 标题去重
    seen: set[str] = set()
    uniq: list[dict] = []
    for r in records:
        key = re.sub(r"\s+", "", r["title"])[:40]
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    return {"tool": "policy_crawl", "version": "1.0.0",
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "count": len(uniq), "records": uniq, "references": refs,
            "sources": stats, "errors": errors}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="金流政策爬虫")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = fetch_policy()
    out_dir = ROOT / "data" / "cache" / "policy"
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{datetime.now().strftime('%Y-%m-%d')}.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.json:
        sys.stdout.write(json.dumps(res, ensure_ascii=False))
        return 0
    print(f"金流政策（{res['at']}）共 {res['count']} 条")
    for sid, st in res["sources"].items():
        if "error" in st:
            print(f"  {st['name']}: 失败 {st['error'][:60]}")
        else:
            print(f"  {st['name']}: 锚点 {st['anchors']} → 政策条目 {st.get('articles', 0)}"
                  f"（常备栏目 {st.get('refs', 0)}）")
    for r in res["records"][:8]:
        print(f"  - [{r['source_name']}] {r['title'][:56]}")
    if not res["records"]:
        print("  （今天四个源都没有命中金流政策条目）")
    print(f"落盘：{p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
