# -*- coding: utf-8 -*-
"""爬虫底座（t28）：Playwright 会话池 + 三级取数 + HTML→Markdown + 限速熔断 + 信封桥接。

模块划分（谁负责什么，一眼能看清）：

    session.py   浏览器池：启动/复用/关停、UA 与视口、拦图片字体媒体、页级 20s / 整体 45s、重试 2 次
    fetch.py     三级取数：新鲜缓存 → HTTP(requests) → Playwright → 过期缓存/fixture，写 x_fetch_path
    clean.py     HTML→Markdown：去噪 + 密度启发式正文抽取 + 表格/标题/列表保留
    throttle.py  按域名令牌桶 + robots.txt(24h 缓存) + 熔断(连续 5 次 5xx/403 冷却 10min)
    bridge.py    把结果包成与 yf.collectors 同构的信封，供 yf.engine.context 直接消费

依赖边界：只用 `requests` / `playwright` / `beautifulsoup4` / `lxml`（均已在本机）。
**不装 crawl4ai、不装 scrapy**——前者只是 HTML→md，后者是规模化调度方案，见 docs/crawl-layer.md。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .bridge import (extract_rows, parse_payload, parse_payload_rows, rows_to_envelope,
                     to_envelope)
from .clean import html_to_markdown
from .fetch import CrawlCache, FetchOutcome, fetch_source
from .session import BrowserPool, close_pool, get_pool
from .throttle import Throttle

__all__ = [
    "load_crawl_config", "crawl_target", "html_to_markdown", "extract_rows", "parse_payload",
    "to_envelope", "rows_to_envelope", "fetch_source", "FetchOutcome",
    "BrowserPool", "get_pool", "close_pool", "Throttle", "CrawlCache",
]


def load_crawl_config(path: str | Path | None = None) -> dict:
    """读 config/crawl.yaml（相对项目根）。缺失时返回空 dict，调用方按默认值走。"""
    import yaml

    p = Path(path) if path else (Path(__file__).resolve().parent.parent.parent / "config" / "crawl.yaml")
    if not Path(p).is_file():
        return {}
    return yaml.safe_load(Path(p).read_text(encoding="utf-8")) or {}


def _fmt_url(tpl: Any, *, code: Any = None, date: str = "") -> str:
    """URL 模板：支持 `{code}` 与 `{date}`（日期用于龙虎榜/两融这类按日查询的接口）。"""
    s = str(tpl or "")
    try:
        return s.format(code=code or "", date=date or "")
    except (KeyError, IndexError, ValueError):
        return s


def crawl_target(target: str, *, cfg: Mapping[str, Any] | None = None, offline: bool = False,
                 force_refresh: bool = False, throttle: Throttle | None = None,
                 pool: BrowserPool | None = None, cache: CrawlCache | None = None,
                 trade_date: str = "", max_rows: int = 0) -> dict:
    """抓一个 target（如 quote / news）的所有源，返回汇总结果。

    返回 `{target, entity, zone, fetch_path, envelope, sources[], gaps[], ms}`：
    第一个成功的源决定信封内容；后续源只记状态（备源的意义是「主源挂了还能出数」）。
    全部失败 → `envelope.records=[]` + `gaps` 写明每个源失败在哪一级。
    """
    conf = dict(cfg or load_crawl_config())
    defaults = dict(conf.get("defaults") or {})
    tconf = dict((conf.get("targets") or {}).get(target) or {})
    sources = list(tconf.get("sources") or [])
    entity = str(tconf.get("entity") or target)
    zone = str(tconf.get("zone") or "a_share")
    th = throttle or Throttle.from_config({**defaults, **(tconf.get("throttle") or {})})
    th.apply_intervals((tconf.get("throttle") or {}).get("per_domain_interval") or {})
    ca = cache or CrawlCache(Path(conf.get("cache_dir") or "data/cache/crawl"),
                             ttl_sec=float(defaults.get("cache_ttl_sec") or 900))
    pl = pool or get_pool({**defaults, **(tconf.get("browser") or {})})

    import time as _t

    # 按日查询的源（龙虎榜 T-1、两融 T-1）用 `date_offset_days` 回退，别拿今天的日期去查还没发布的日报
    from datetime import date as _date, timedelta as _td

    def _shift(offset: int) -> str:
        if not offset:
            return trade_date
        try:
            d = _date.fromisoformat(trade_date or _date.today().isoformat())
        except ValueError:
            return trade_date
        return (d + _td(days=offset)).isoformat()

    t0 = _t.time()
    results: list[dict] = []
    gaps: list[dict] = []
    chosen: dict | None = None
    chosen_out: FetchOutcome | None = None
    chosen_rows: list[dict] = []
    chosen_meta: dict = {}

    for src in sources:
        # `codes` 支持：同一模板对多个标的轮询（1min 分时、港股快照、A-H 历史都要）
        codes = list(src.get("codes") or [])
        jobs = codes or [None]
        merged: list[dict] = []
        per_code: dict[str, int] = {}
        src_out: FetchOutcome | None = None
        src_meta: dict = {}
        for code in jobs:
            one = dict(src)
            one["url"] = _fmt_url(src.get("url"), code=code,
                                  date=_shift(int(src.get("date_offset_days") or 0)))
            if code:
                one["name"] = f"{src.get('name')}#{code}"
                one["x_code"] = code
                if src.get("code_field"):
                    one["code_field"] = src["code_field"]
            elif src.get("code_field") and src.get("x_code"):
                one["x_code"] = src["x_code"]
            out = fetch_source(one, throttle=th, pool=pl, cache=ca, offline=offline,
                              force_refresh=force_refresh, defaults=defaults)
            gaps.extend(out.gaps)
            rows_n = parse_payload_rows(out.html, one, max_rows=max_rows) if out.ok else 0
            per_code[code or str(src.get("name"))] = rows_n
            if out.ok and rows_n:
                try:
                    rws, meta = parse_payload(out.html, one, max_rows=max_rows)
                    norm = dict(src.get("x_normalize") or {})
                    if norm:
                        for r in rws:
                            for k, v in norm.items():
                                r.setdefault(k, v)
                    merged.extend(rws)
                    src_meta = meta
                except Exception as e:  # noqa: BLE001
                    gaps.append({"field": f"crawl.{target}.parse", "reason": f"{type(e).__name__}: {str(e)[:80]}"})
            if src_out is None and out.ok:
                src_out = out
        item = (src_out.as_dict() if src_out else
                {"ok": False, "source": src.get("name"), "fetch_path": "none", "ms": 0,
                 "http_status": None, "error": "全部代码均失败", "rows": 0})
        item["source"] = str(src.get("name"))
        item["rows"] = len(merged)
        item["codes"] = per_code
        results.append(item)
        if merged and chosen is None:
            chosen, chosen_out, chosen_rows, chosen_meta = src, src_out, merged, src_meta

    if chosen is None or chosen_out is None:
        env = to_envelope(entity, zone, [], trade_date=trade_date,
                          source={"name": "crawl", "url": ""}, fetch_path="none",
                          gaps=gaps or [{"field": f"crawl.{target}", "reason": "无源配置或全部失败"}])
        return {"target": target, "entity": entity, "zone": zone, "fetch_path": "none",
                "envelope": env, "sources": results, "gaps": gaps,
                "ms": int((_t.time() - t0) * 1000), "ok": False}

    extra = {"x_parse": chosen_meta, "x_source_id": chosen.get("name")}
    if chosen.get("codes"):
        extra["x_codes"] = list(chosen.get("codes") or [])
    if chosen.get("x_scale"):
        extra["x_scale"] = chosen.get("x_scale")
    if chosen.get("x_date_path"):
        extra["x_date_path"] = chosen.get("x_date_path")
    env = to_envelope(entity, zone, chosen_rows, trade_date=trade_date,
                      source={"name": str(chosen.get("name")), "url": str(chosen.get("url")),
                              "http_status": chosen_out.http_status,
                              "latency_ms": chosen_out.ms},
                      fetch_path=chosen_out.fetch_path, gaps=gaps, extras=extra)
    count = int(env.get("count") or 0)
    if count == 0:
        gaps.append({"field": f"crawl.{target}.parse", "reason": "页面已取到但解析出 0 行（选择器可能失效）",
                     "impact": "该源视为失败，按 data_gaps 降级"})
        env.setdefault("x_data_gaps", []).append(gaps[-1])
        return {"target": target, "entity": entity, "zone": zone,
                "fetch_path": chosen_out.fetch_path, "envelope": env, "sources": results,
                "gaps": gaps, "parse": chosen_meta, "ok": False,
                "ms": int((_t.time() - t0) * 1000)}
    return {"target": target, "entity": entity, "zone": zone,
            "fetch_path": chosen_out.fetch_path, "envelope": env, "sources": results,
            "gaps": gaps, "parse": chosen_meta, "ok": True,
            "ms": int((_t.time() - t0) * 1000)}
