#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事件流爬虫（t30）：官方源 + 媒体源 → news_stream 记录。

职责边界
    **只做采集与清洗**：列表页 → 条目链接 → 正文 HTML → Markdown → 结构化记录。
    事件判定（event_type / intensity / mapped_sectors）仍归 `yf.collectors.events`，
    本模块不 import 任何判定规则，也不改词表。

数据流
    config/events_sources.yaml
        → fetch_source（http / playwright / cache 三级，限速与熔断在 throttle）
        → clean.html_to_markdown（正文清洗，钉死 main_selector）
        → data/cache/events_stream/{date}.json（news_stream，供 events.py 的 extra_streams 读）
        → 打印「源 / 条数 / 最新一条时间 / 清洗后字数」

用法
    python -m yf.crawl.events_crawl --once
    python -m yf.crawl.events_crawl --once --offline
    python -m yf.crawl.events_crawl --once --source whitehouse_briefing --limit 3 --json

退出码
    0  正常（离线 0 条也返回 0，但写 data_gaps）
    1  在线跑完 0 条（全部源失败）
    2  参数/配置错误
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import yaml

from .clean import html_to_markdown
from .fetch import CrawlCache, fetch_source
from .throttle import Throttle

ROOT = Path(__file__).resolve().parents[2]
CST = timezone(timedelta(hours=8))
TOOL = "events_crawl"
VERSION = "1.0.0"
CFG_PATH = ROOT / "config" / "events_sources.yaml"
STREAM_DIR = ROOT / "data" / "cache" / "events_stream"

TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
                   "gclid", "fbclid", "ref", "spm", "from"}


@dataclass
class StreamRecord:
    source_name: str
    source_type: str
    url: str
    title: str
    published_at: str | None
    lang: str
    md: str
    raw_len: int
    x_fetch_path: str = ""
    x_source_id: str = ""
    x_time_granularity: str = "datetime"   # datetime | date | time（只有日期/只有时分）
    x_matched_types: list[str] = field(default_factory=list)  # 命中判定层的 event_type（空=不进流）

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config(path: Path | None = None) -> dict:
    p = path or CFG_PATH
    if not p.exists():
        raise FileNotFoundError(f"缺少配置：{p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    data.setdefault("sources", [])
    data.setdefault("defaults", {})
    return data


def normalize_url(url: str) -> str:
    """URL 规范化：去跟踪参数、去 fragment、统一小写 host、去掉尾部斜杠。"""
    try:
        sp = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    q = [(k, v) for k, v in parse_qsl(sp.query, keep_blank_values=True)
         if k.lower() not in TRACKING_PARAMS]
    path = sp.path.rstrip("/") or "/"
    return urlunsplit((sp.scheme.lower(), sp.netloc.lower(), path, urlencode(q), ""))


def _title_key(title: str) -> str:
    return re.sub(r"[\s\W_]+", "", (title or "").lower())


def is_duplicate(title: str, norm_url: str, seen_urls: set[str], seen_titles: list[str],
                 threshold: float = 0.9) -> bool:
    """去重：URL 规范化相同，或标题相似度 > 0.9。"""
    if norm_url in seen_urls:
        return True
    tk = _title_key(title)
    if not tk:
        return False
    for prev in seen_titles:
        if SequenceMatcher(None, tk, prev).ratio() > threshold:
            return True
    return False


def _abs_url(base: str, href: str) -> str:
    if href.startswith("http"):
        return href
    sp = urlsplit(base)
    if href.startswith("/"):
        return f"{sp.scheme}://{sp.netloc}{href}"
    return f"{sp.scheme}://{sp.netloc}/{href.lstrip('./')}"


def keyword_filter(text: str, include: Sequence[str], exclude: Sequence[str]) -> tuple[bool, str]:
    """关键词预筛：exclude 优先，其次 include。返回 (是否通过, 原因)。"""
    low = (text or "").lower()
    for kw in exclude:
        if kw and kw.lower() in low:
            return False, f"exclude:{kw}"
    if include:
        for kw in include:
            if kw and kw.lower() in low:
                return True, f"include:{kw}"
        return False, "no_include_hit"
    return True, "no_filter"


def matched_event_types(text: str, allowed: Sequence[str]) -> list[str]:
    """用判定层同一份规则算命中类型（只读调用，不修改判定逻辑与词表）。"""
    if not allowed:
        return []
    try:
        from ..config import get_config
        from ..rules import get_event_rules
        rules = get_event_rules(get_config())
        hits = rules.classify(text or "", allowed_types=list(allowed))
        return [str(h.get("event_type")) for h in hits if h.get("event_type")]
    except Exception:  # noqa: BLE001
        return []


def allowed_types_for(cfg_kind: str) -> list[str]:
    try:
        from ..config import get_config
        cfg = get_config()
        return list(cfg.kind_cfg(cfg_kind).get("event_types") or [])
    except Exception:  # noqa: BLE001
        return []


def extract_items(html: str, src: Mapping[str, Any], base_url: str) -> list[dict]:
    """从列表页抽条目：返回 [{url,title,time,summary}]。选择器全部来自配置。"""
    from bs4 import BeautifulSoup

    item_sel = str(src.get("item_selector") or "").strip()
    link_sel = str(src.get("link_selector") or "a[href]")
    href_pat = re.compile(str(src.get("href_pattern") or ".*"))
    title_sel = str(src.get("title_selector") or "").strip()
    time_sel = str(src.get("time_selector") or "").strip()
    text_pat = re.compile(str(src.get("text_pattern") or r"(\d{4}-\d{2}-\d{2})"))
    summary_sel = str(src.get("summary_selector") or "").strip()

    soup = BeautifulSoup(html, "lxml")
    containers = soup.select(item_sel) if item_sel else [soup]
    items: list[dict] = []
    for box in containers:
        anchors = [a for a in box.select(link_sel)
                   if a.get("href") and href_pat.search(a.get("href") or "")]
        # 一个条目里可能有多个合格链接（FedReg 同时有日期链接和标题链接），取文本最长的那个
        anchors.sort(key=lambda a: len(a.get_text(" ", strip=True)), reverse=True)
        for a in anchors[:1]:
            href = a.get("href") or ""
            if not href:
                continue
            url = _abs_url(base_url, href)
            title = ""
            if title_sel:
                node = box.select_one(title_sel)
                title = node.get_text(" ", strip=True) if node else ""
            if not title:
                title = a.get_text(" ", strip=True)
            # 选择器抓到的是元信息行（如 FedReg 的 "AGENCY:"）时，退回链接文本
            if len(title) < 25 or title.rstrip().endswith(":") or title.strip().upper() in ("AGENCY:", "TITLE:"):
                alt = a.get_text(" ", strip=True)
                if len(alt) > len(title):
                    title = alt
            box_text = box.get_text(" ", strip=True)
            if not title and box_text:
                title = box_text[:120]
            # 标题里常带日期前缀，去掉
            title = re.sub(r"^\d{4}-\d{2}-\d{2}\s*", "", title).strip()

            when = None
            gran = "datetime"
            if time_sel:
                node = box.select_one(time_sel)
                if node is not None:
                    when = node.get("datetime") or node.get_text(" ", strip=True)
                    gran = "datetime" if (when and "T" in str(when)) else "date"
            if not when:
                m = text_pat.search(box_text)
                when = m.group(1) if m else None
                if when:
                    gran = "time" if ":" in str(when) and "-" not in str(when) else "date"
            summary = ""
            if summary_sel:
                node = box.select_one(summary_sel)
                summary = node.get_text(" ", strip=True) if node else ""
            if not summary:
                summary = box_text[:300]

            if not title or len(title) < 8:
                continue
            items.append({"url": url, "title": title[:200], "time": when,
                          "granularity": gran, "summary": summary[:300]})
            break  # 一个容器只取第一个合格链接
    return items


def _norm_time(raw: str | None, default: str, declared: str = "datetime") -> tuple[str, str]:
    """返回 (时间字符串, 粒度)。只有日期的源不补 00:00，避免看起来精确到分。"""
    if not raw:
        return default, declared
    raw = raw.strip()
    # 纯日期：保留 YYYY-MM-DD，粒度标 date
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "date"
    for fmt, gran in (("%Y-%m-%dT%H:%M:%S%z", "datetime"),
                      ("%Y-%m-%dT%H:%M:%S", "datetime"),
                      ("%m/%d/%Y", "date"), ("%d/%m/%Y", "date")):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=CST)
            return dt.isoformat(timespec="seconds"), gran
        except ValueError:
            continue
    # 只有时分（HH:MM）：拼到当天，粒度仍标 time
    if re.fullmatch(r"\d{2}:\d{2}", raw):
        today = datetime.now(CST).date().isoformat()
        return f"{today}T{raw}:00+08:00", "time"
    return default, declared


def crawl_source(src: Mapping[str, Any], *, defaults: Mapping[str, Any], throttle: Throttle,
                 cache: CrawlCache | None, offline: bool, limit: int,
                 seen_urls: set[str], seen_titles: list[str],
                 allowed: Sequence[str] = (), force_refresh: bool = False
                 ) -> tuple[list[StreamRecord], list[dict], dict]:
    """抓一个源：列表页 → 条目 → 正文 → 记录。返回 (records, gaps, stats)。"""
    name = str(src.get("name") or src.get("id"))
    sid = str(src.get("id") or name)
    gaps: list[dict] = []
    stats = {"id": sid, "name": name, "items": 0, "fetched": 0, "dups": 0, "errors": 0,
             "latest": None, "md_chars": 0, "fetch_paths": []}
    url = str(src.get("list_url") or "")
    now_iso = datetime.now(CST).isoformat(timespec="seconds")

    if offline:
        gaps.append({"field": f"events_crawl.{sid}", "reason": "离线模式不抓取",
                     "impact": "该源 0 条"})
        return [], gaps, stats

    # 列表页（支持翻页：max_pages / page_param / page_start）
    max_pages = max(1, int(src.get("max_pages") or 1))
    page_param = str(src.get("page_param") or "page")
    page_start = int(src.get("page_start") or 1)
    rate = float(src.get("rate_sec") or defaults.get("rate_sec") or 3.0)
    scan_cap = int(src.get("prefilter_scan") or defaults.get("prefilter_scan") or 40)
    include = list(src.get("include_keywords") or [])
    exclude = list(src.get("exclude_keywords") or [])
    items: list[dict] = []
    entry_urls = list(src.get("entry_urls") or []) or [url]
    page_paths: list[str] = []
    import time as _t
    for entry in entry_urls:
      for page_no in range(1, max_pages + 1):
        if page_no == 1:
            page_url = entry
        else:
            sep = "&" if "?" in entry else "?"
            page_url = f"{entry}{sep}{page_param}={page_start + page_no - 1}"
            _t.sleep(rate)          # 页间 sleep ≥ 配置限速
        list_src = {"name": f"{sid}#list{page_no}", "url": page_url,
                    "mode": src.get("mode") or "auto",
                    "wait_selector": src.get("wait_selector")}
        out = fetch_source(list_src, throttle=throttle, cache=cache, offline=offline,
                           force_refresh=force_refresh, defaults=defaults)
        page_paths.append(f"p{page_no}:{out.fetch_path}")
        if not out.ok or not out.html:
            gaps.append({"field": f"events_crawl.{sid}.list.p{page_no}",
                         "reason": f"列表页失败：{out.error}",
                         "impact": "该页 0 条" if page_no > 1 else "该源 0 条"})
            stats["errors"] += 1
            if page_no == 1:
                stats["fetch_paths"].extend(page_paths)
                return [], gaps, stats
            continue
        got = extract_items(out.html, src, page_url)
        items.extend(got)
        if len(items) >= scan_cap:
            break
        if len(got) == 0:
            break                   # 空页 = 没有更多
    stats["fetch_paths"].extend(page_paths)
    stats["pages"] = len(page_paths)
    stats["items"] = len(items)
    # 关键词预筛（exclude 优先，其次 include）
    passed: list[dict] = []
    dropped: dict[str, int] = {}
    for it in items:
        text = f"{it.get('title') or ''} {it.get('summary') or ''}"
        ok, why = keyword_filter(text, include, exclude)
        if ok:
            passed.append(it)
        else:
            key = why.split(":", 1)[0]
            dropped[key] = dropped.get(key, 0) + 1
    stats["prefiltered"] = len(passed)
    stats["prefilter_dropped"] = dropped
    items = passed
    if not items:
        gaps.append({"field": f"events_crawl.{sid}.parse",
                     "reason": "列表页未解析出条目（选择器失配或 JS 未渲染）",
                     "impact": "该源 0 条"})
        return [], gaps, stats

    records: list[StreamRecord] = []
    for it in items:
        if len(records) >= limit:
            break
        norm = normalize_url(it["url"])
        if is_duplicate(it["title"], norm, seen_urls, seen_titles):
            stats["dups"] += 1
            continue
        art_src = {"name": f"{sid}#item", "url": it["url"], "mode": src.get("mode") or "auto",
                   "wait_selector": src.get("wait_selector")}
        art = fetch_source(art_src, throttle=throttle, cache=cache, offline=offline,
                           force_refresh=force_refresh, defaults=defaults)
        stats["fetch_paths"].append(f"item:{art.fetch_path}")
        if not art.ok or not art.html:
            stats["errors"] += 1
            gaps.append({"field": f"events_crawl.{sid}.article",
                         "reason": f"正文失败（{it['url']}）：{art.error}", "impact": "该条丢弃"})
            continue
        # 正文清洗：先按容器选择器切出片段再清洗（整页清洗会被导航/模板噪声干扰），
        # 多个候选取最长；都失败时退回整页启发式。
        sels = list(src.get("main_selectors") or [])
        if src.get("main_selector"):
            sels.insert(0, str(src["main_selector"]))
        cleaned, md = None, ""
        from bs4 import BeautifulSoup
        page = BeautifulSoup(art.html, "lxml")
        for sel in sels:
            try:
                node = page.select_one(sel)
            except Exception:  # noqa: BLE001
                node = None
            if node is None or len(node.get_text(" ", strip=True)) < 80:
                continue
            cand = html_to_markdown(str(node),
                                    max_chars=int(defaults.get("max_chars") or 200_000))
            if len(cand.get("md") or "") > len(md):
                cleaned, md = cand, cand.get("md") or ""
            if len(md) >= 400:
                break
        if len(md) < 80:
            cand = html_to_markdown(art.html, max_chars=int(defaults.get("max_chars") or 200_000))
            if len(cand.get("md") or "") > len(md):
                cleaned, md = cand, cand.get("md") or ""
        if len(md) < 80:
            stats["errors"] += 1
            gaps.append({"field": f"events_crawl.{sid}.clean",
                         "reason": f"正文清洗过短（{len(md)} 字）：{it['url']}",
                         "impact": "该条丢弃"})
            continue
        published, gran = _norm_time(it.get("time") or cleaned.get("published_at"), now_iso,
                                     it.get("granularity") or "datetime")
        mtext = f"{it.get('title') or ''} {md[:1200]}"
        mtypes = matched_event_types(mtext, allowed)
        if not mtypes:
            stats["unmatched"] = stats.get("unmatched", 0) + 1
            continue
        rec = StreamRecord(
            source_name=name, source_type=str(src.get("source_type") or "media"),
            url=it["url"],
            title=(str(cleaned.get("title") or "") if len(str(cleaned.get("title") or "")) >= 25
                   and not str(cleaned.get("title") or "").rstrip().endswith(":")
                   else str(it["title"]))[:200],
            published_at=published, lang=str(src.get("lang") or cleaned.get("lang") or "en"),
            md=md, raw_len=int(cleaned.get("text_len") or len(md)),
            x_fetch_path=art.fetch_path, x_source_id=sid, x_time_granularity=gran,
            x_matched_types=mtypes,
        )
        records.append(rec)
        stats["fetched"] += 1
        stats["md_chars"] += len(md)
        stats["matched"] = stats.get("matched", 0) + 1
        seen_urls.add(norm)
        seen_titles.append(_title_key(rec.title))
        if not stats["latest"] or str(published) > str(stats["latest"]):
            stats["latest"] = published
    return records, gaps, stats


def write_stream(records: Sequence[StreamRecord], date: str,
                 stats: Sequence[Mapping[str, Any]] | None = None,
                 relevance: Mapping[str, Any] | None = None) -> Path:
    STREAM_DIR.mkdir(parents=True, exist_ok=True)
    path = STREAM_DIR / f"{date}.json"
    payload = {
        "tool": TOOL, "version": VERSION, "date": date,
        "generated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "count": len(records),
        "relevance": dict(relevance or {}),
        "sources": list(stats or []),
        "records": [r.as_dict() for r in records],
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_stream(date: str) -> list[dict]:
    """给 events.py 的 extra_streams 用：读当日 news_stream（无文件返回空）。"""
    path = STREAM_DIR / f"{date}.json"
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    return list(payload.get("records") or [])


def run_once(*, offline: bool = False, only: Sequence[str] = (), limit: int = 0,
             date: str | None = None, force_refresh: bool = False,
             cfg: Mapping[str, Any] | None = None) -> dict:
    conf = dict(cfg or load_config())
    defaults = dict(conf.get("defaults") or {})
    td = date or datetime.now(CST).date().isoformat()
    throttle = Throttle.from_config({"throttle": {"default_interval": float(defaults.get("rate_sec") or 3.0)}})
    cache = None if offline else CrawlCache(ROOT / "data" / "cache" / "crawl", ttl_sec=900.0)

    all_records: list[StreamRecord] = []
    all_gaps: list[dict] = []
    stats: list[dict] = []
    seen_urls: set[str] = set()
    seen_titles: list[str] = []

    rel = dict(conf.get("relevance") or {})
    allowed = allowed_types_for(str(rel.get("kind") or "events.event_trump"))

    for src in conf.get("sources") or []:
        if src.get("enabled") is False:
            stats.append({"id": src.get("id"), "name": src.get("name"), "skipped": True,
                          "reason": src.get("disabled_reason") or "enabled=false"})
            continue
        if only and str(src.get("id")) not in only:
            continue
        per_limit = int(limit or src.get("per_run_limit") or defaults.get("per_run_limit") or 8)
        recs, gaps, st = crawl_source(src, defaults=defaults, throttle=throttle, cache=cache,
                                      offline=offline, limit=per_limit,
                                      seen_urls=seen_urls, seen_titles=seen_titles,
                                      allowed=allowed, force_refresh=force_refresh)
        if not offline and st.get("matched", 0) == 0 and st.get("items", 0) > 0:
            gaps.append({"field": f"crawl.events.relevance.{src.get('id')}",
                         "reason": f"候选 {st.get('items')} 条 → 预筛 {st.get('prefiltered')} 条 → 命中 0 条",
                         "impact": "该源本期无可用事件"})
        all_records.extend(recs)
        all_gaps.extend(gaps)
        stats.append(st)

    # 只跑子集时与当日已有流合并（按 URL 去重），避免把别的源冲掉
    merged: list[StreamRecord] = list(all_records)
    if only:
        seen = {normalize_url(r.url) for r in merged}
        for old in load_stream(td):
            u = normalize_url(str(old.get("url") or ""))
            if not u or u in seen:
                continue
            merged.append(StreamRecord(
                source_name=str(old.get("source_name") or ""),
                source_type=str(old.get("source_type") or "media"),
                url=str(old.get("url") or ""), title=str(old.get("title") or ""),
                published_at=old.get("published_at"), lang=str(old.get("lang") or "en"),
                md=str(old.get("md") or ""), raw_len=int(old.get("raw_len") or 0),
                x_fetch_path=str(old.get("x_fetch_path") or ""),
                x_source_id=str(old.get("x_source_id") or ""),
            ))
            seen.add(u)
    fetched_n = sum(int(st.get("fetched", 0)) for st in stats if not st.get("skipped"))
    pre_n = sum(int(st.get("prefiltered", 0)) for st in stats if not st.get("skipped"))
    matched_n = sum(len(r.x_matched_types) > 0 for r in merged)
    if not offline and matched_n == 0:
        all_gaps.append({"field": "crawl.events.relevance", "reason": "全部源命中 0 条",
                         "impact": "本期事件流无官方原文可用"})

    path = write_stream(merged, td, stats=stats, relevance={
        "fetched": fetched_n, "prefiltered": pre_n, "matched": matched_n,
        "allowed_types": allowed}) if merged else None
    return {"tool": TOOL, "version": VERSION, "date": td, "offline": offline,
            "count": len(all_records), "merged_count": len(merged),
            "relevance": {"fetched": fetched_n, "prefiltered": pre_n, "matched": matched_n}, "stream_path": str(path) if path else None,
            "sources": stats, "gaps": all_gaps}


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="events_crawl", description="事件流爬虫（公开源 → news_stream）")
    ap.add_argument("--once", action="store_true", help="跑一次（默认行为）")
    ap.add_argument("--offline", action="store_true", help="离线：不抓取，返回 0 条并写 data_gaps")
    ap.add_argument("--source", action="append", default=[], help="只跑指定 source id（可多次）")
    ap.add_argument("--limit", type=int, default=0, help="每源最多抓几条正文")
    ap.add_argument("--date", default="", help="归属日期 YYYY-MM-DD，默认今天")
    ap.add_argument("--force", action="store_true", help="忽略新鲜缓存")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--json-pretty", action="store_true")
    args = ap.parse_args(argv)

    if args.json and args.json_pretty:
        print("参数错误：--json 与 --json-pretty 互斥", file=sys.stderr)
        return 2
    try:
        res = run_once(offline=args.offline, only=tuple(args.source), limit=args.limit,
                       date=args.date or None, force_refresh=args.force)
    except FileNotFoundError as e:
        print(f"配置错误：{e}", file=sys.stderr)
        return 2

    if args.json or args.json_pretty:
        text = json.dumps(res, ensure_ascii=False,
                          indent=2 if args.json_pretty else None,
                          separators=None if args.json_pretty else (",", ":"))
        sys.stdout.flush()
        sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    else:
        mode = "离线" if res["offline"] else "在线"
        rel = res.get("relevance") or {}
        print(f"事件流爬虫（{mode}）｜{res['date']}｜共 {res['count']} 条"
              f"｜抓取 {rel.get('fetched', 0)} → 预筛 {rel.get('prefiltered', 0)}"
              f" → 命中 {rel.get('matched', 0)}")
        for st in res["sources"]:
            if st.get("skipped"):
                print(f"  {st['name']:<16} 跳过（{st.get('reason')}）")
                continue
            print(f"  {st['name']:<16} 命中 {st.get('matched', 0):>2}／预筛 {st.get('prefiltered', 0):>2}"
                  f"／候选 {st['items']:>2}"
                  f"｜最新 {st.get('latest') or '—'}｜清洗 {st['md_chars']} 字"
                  f"｜去重 {st['dups']}｜错 {st['errors']}")
        if res["stream_path"]:
            print(f"  落盘：{res['stream_path']}")
        if res["gaps"]:
            print(f"  data_gaps {len(res['gaps'])} 条（前 3）：")
            for g in res["gaps"][:3]:
                print(f"    - {g['field']}：{g['reason']}")

    if res["offline"]:
        return 0
    return 0 if res["count"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
