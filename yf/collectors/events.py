"""事件适配器：特朗普 / 政策 / 美联储 / AI 事件流。

输入两路：
  1. 新闻流（news_stream，来自 news.py）——关键词命中；
  2. 可选 web 抓取（白宫 RSS / Google News RSS / GDELT）——官方原文与英文媒体。

输出严格按 data-contract.md §6 的 `event` 实体：
  * intensity 由 intensity_factors 四项加权求和（契约 §6.1），禁止人工直填；
  * mapped_sectors 的 sector_code 来自规则板块词表，relation/direction/strength 可解释；
  * 不可解释的事件（无板块映射或 confidence<0.7）标 needs_review=true，不进表。

实测：白宫 `/briefing-room/feed/` 404，用 `/presidential-actions/feed/`；
GDELT 本轮 10/10 超时（配置里已 disable）；路透/AP 公开 RSS 已关闭，用 Google News 聚合。
"""

from __future__ import annotations

import os

import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..http import HttpClient, get_client
from ..rules import get_event_rules, get_sectors
from ..util import (
    TZ,
    current_trade_date,
    dg,
    fill_missing_keys,
    iso_now,
    now,
    parse_dt,
    parse_dt_iso,
    short_hash,
    strip_html,
)
from .base import CollectorError, SourceRun, run_chain, src_cfg
from .news import fetch_news

__all__ = ["fetch_events", "EVENT_FIELDS"]

EVENT_FIELDS = (
    "event_id", "cluster_id", "event_time", "ingest_time", "source_type", "source_name",
    "source_url", "title", "summary", "raw_text_ref", "language", "entities", "event_type",
    "direction", "intensity", "intensity_factors", "mapped_sectors", "mapped_stocks",
    "observation_window", "verification_metrics", "confidence", "needs_review",
    "review_status", "flash_level",
)

# 事件 -> 事后验证指标（须存在于指标字典；t6 的评估模块按此 key 取数）
_VERIFY_METRICS: dict[str, list[str]] = {
    "tariff": ["sector_excess_return_1d", "sector_excess_return_5d", "usdcny_change_pct", "export_chain_turnover_ratio"],
    "chip_export": ["sector_excess_return_1d", "sector_excess_return_5d", "sector_turnover_ratio", "sector_limit_up_count"],
    "fed_rate": ["sector_excess_return_1d", "hk_index_change_pct", "usdcny_change_pct", "southbound_net_amount"],
    "sanction": ["sector_excess_return_1d", "sector_excess_return_5d", "sector_limit_up_count"],
    "geopolitics": ["sector_excess_return_1d", "commodity_change_pct", "sector_turnover_ratio"],
    "energy": ["sector_excess_return_1d", "sector_excess_return_5d", "commodity_change_pct"],
    "defense": ["sector_excess_return_1d", "sector_excess_return_5d", "sector_limit_up_count"],
    "regulation": ["sector_excess_return_1d", "sector_turnover_ratio", "policy_event_followup_count"],
    "product": ["sector_excess_return_1d", "sector_excess_return_5d", "sector_turnover_ratio"],
    "capex": ["sector_excess_return_5d", "sector_turnover_ratio", "sector_limit_up_count"],
    "earnings": ["sector_excess_return_1d", "sector_excess_return_5d"],
    "election": ["sector_excess_return_5d", "sector_turnover_ratio"],
    "other": ["sector_excess_return_1d", "sector_turnover_ratio"],
}

_COUNTRIES = {
    "US": ["美国", "美方", "united states", "u.s.", "usa", "washington", "白宫"],
    "CN": ["中国", "中方", "china", "chinese", "北京"],
    "EU": ["欧盟", "欧元区", "european union"],
    "JP": ["日本", "japan"],
}
_PERSONS = {
    "PERSON-TRUMP": ["特朗普", "trump"],
    "PERSON-POWELL": ["鲍威尔", "powell"],
    "PERSON-BESSENT": ["贝森特", "bessent"],
    "PERSON-MUSK": ["马斯克", "musk"],
}
_ORGS = {
    "ORG-FED": ["美联储", "federal reserve", "fomc"],
    "ORG-USTR": ["美国贸易代表办公室", "ustr"],
    "ORG-MOFCOM": ["商务部", "mofcom"],
    "ORG-SEC": ["sec", "证监会"],
}


def _extract_entities(text: str) -> list[dict]:
    low = (text or "").lower()
    out: list[dict] = []
    for cid, kws in _COUNTRIES.items():
        if any(k in low for k in kws):
            name = {"US": "美国", "CN": "中国"}.get(cid, cid)
            out.append({"entity_type": "country", "name": name, "canonical_id": cid})
    for pid, kws in _PERSONS.items():
        if any(k in low for k in kws):
            out.append({"entity_type": "person", "name": kws[0], "canonical_id": pid})
    for oid, kws in _ORGS.items():
        if any(k in low for k in kws):
            out.append({"entity_type": "org", "name": kws[0], "canonical_id": oid})
    return out[:10]


def _hash_title(title: str) -> str:
    return hashlib.md5(re.sub(r"\s+", "", title or "").encode("utf-8")).hexdigest()[:12]


def _parse_rss(text: str, *, limit: int = 25) -> list[dict]:
    out: list[dict] = []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    for item in root.iter():
        if item.tag.split("}")[-1] != "item":
            continue
        row = {c.tag.split("}")[-1]: (c.text or "").strip() for c in item}
        title = strip_html(row.get("title"))
        if not title:
            continue
        pub = row.get("pubDate") or row.get("published") or row.get("updated") or ""
        et = None
        if pub:
            try:
                dt = parsedate_to_datetime(pub)
                et = dt.astimezone(TZ).isoformat(timespec="seconds") if dt.tzinfo else None
            except (TypeError, ValueError):
                et = parse_dt_iso(pub)
        out.append({
            "title": title,
            "summary": strip_html(row.get("description"))[:400],
            "url": row.get("link") or "",
            "event_time": et or iso_now(),
            "source_kind": "rss",
        })
        if len(out) >= limit:
            break
    return out


def _parse_gdelt(payload: Any, *, limit: int = 20) -> list[dict]:
    out: list[dict] = []
    for a in (dg(payload, "articles", default=[]) or [])[:limit]:
        title = strip_html(a.get("title"))
        if not title:
            continue
        et = None
        seen = a.get("seendate")
        if seen:
            m = re.match(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z", str(seen))
            if m:
                y, mo, d, hh, mm, ss = (int(x) for x in m.groups())
                et = (parse_dt(f"{y}-{mo:02d}-{d:02d} {hh:02d}:{mm:02d}:{ss:02d}") or now())
                et = et.astimezone(TZ).isoformat(timespec="seconds")
        out.append({
            "title": title,
            "summary": "",
            "url": a.get("url"),
            "event_time": et or iso_now(),
            "source_kind": "gdelt",
            "language": "en" if str(a.get("language", "")).lower().startswith("english") else None,
            "domain": a.get("domain"),
        })
    return out


def _observation_window(event_time: str | None, horizon: str = "T+5") -> dict:
    base = parse_dt(event_time) or now()
    start = base.replace(hour=9, minute=30, second=0, microsecond=0)
    if base.hour >= 15:
        start = start + timedelta(days=1)
    while start.weekday() >= 5:
        start = start + timedelta(days=1)
    days = int(str(horizon).replace("T+", "") or 5)
    end = start + timedelta(days=max(1, days))
    while end.weekday() >= 5:
        end = end + timedelta(days=1)
    end = end.replace(hour=15, minute=0, second=0, microsecond=0)
    return {
        "start": start.isoformat(timespec="seconds"),
        "end": end.isoformat(timespec="seconds"),
        "horizon": horizon if horizon in ("T+1", "T+3", "T+5") else "T+5",
    }


def _flash_level(intensity: int, n_sectors: int) -> str:
    if intensity >= 75 and n_sectors >= 2:
        return "P0"
    if intensity >= 55:
        return "P1"
    if intensity >= 35:
        return "P2"
    return "none"


def _source_type_of(name: str, default: str = "media") -> str:
    n = (name or "").lower()
    if any(k in n for k in ("whitehouse", "白宫", "federalregister", "sec.gov")):
        return "official"
    if "gdelt" in n:
        return "media"
    return default


def _build_events(
    candidates: Sequence[Mapping[str, Any]],
    *,
    cfg: Config,
    zone: str,
    allowed_types: Sequence[str],
    max_events: int = 40,
    official_floor: int = 10,
) -> tuple[list[dict], dict]:
    """构造事件记录。

    **上限策略（t32）**：`max_events` 只约束「非官方」事件；**官方源（白宫/USTR/联邦公报）不参与截断**，
    且至少保底 `official_floor` 条。理由：官方口径是事实基准，媒体快讯爆量时把它挤掉是不可接受的。
    两个数值都来自 config（`events_sources.yaml limits.*`），可用环境变量临时覆盖（验收用）。
    """
    rules = get_event_rules(cfg)
    vocab = get_sectors(cfg)
    seen_cluster: dict[str, int] = {}
    seen_title: set[str] = set()
    events: list[dict] = []
    skipped = {"no_keyword": 0, "dup": 0}
    # 口径统计（t35）：只统计，不参与任何过滤判断。用来拆清「流里有几条」与「最终进记录几条」。
    st = {"input": 0, "type_filter": 0, "dedupe": 0, "prefiltered": 0, "accepted": 0}
    seq = 0

    for cand in candidates:
        is_stream = str(cand.get("_origin") or "") == "stream"
        if is_stream:
            st["input"] += 1
        title = str(cand.get("title") or "")
        text = " ".join(x for x in (title, str(cand.get("summary") or "")) if x)
        hits = rules.classify(text, allowed_types=allowed_types)
        if not hits:
            skipped["no_keyword"] += 1
            if is_stream:
                st["type_filter"] += 1
            continue
        etype = hits[0]["event_type"]
        kw_hits = hits[0]["hits"]
        th = _hash_title(title)
        if th in seen_title:
            skipped["dup"] += 1
            if is_stream:
                st["dedupe"] += 1
            continue
        seen_title.add(th)
        if is_stream:
            st["prefiltered"] += 1

        sectors = rules.sectors_of(etype, vocab)
        event_time = str(cand.get("event_time") or iso_now())
        source_name = str(cand.get("source") or cand.get("source_name") or "news")
        source_type = str(cand.get("source_type") or _source_type_of(source_name))
        cluster_key = f"{zone}-{etype}-{short_hash('|'.join(sorted(kw_hits)), 6)}"
        first_seen = seen_cluster.get(cluster_key, 0)
        seen_cluster[cluster_key] = first_seen + 1
        novelty_rank = "first" if first_seen == 0 else ("follow" if first_seen < 3 else "repeat")

        credibility = rules.credibility_of(source_type)
        magnitude = rules.magnitude(etype, text)
        novelty = rules.novelty_of(novelty_rank)
        fac = rules.intensity(sector_count=len(sectors), magnitude=magnitude,
                              credibility=credibility, novelty=novelty)
        intensity = fac["intensity"]

        mapped = []
        for s in sectors:
            mapped.append({
                "sector_code": s["sector_code"],
                "sector_name": s["sector_name"],
                "relation": s["relation"],
                "direction": s["direction"],
                "strength": rules.strength(intensity, s["relation"], s.get("exposure", 0.8)),
                "rationale": s["rationale"] or f"{etype} 事件对该板块的传导",
            })
        directions = [s["direction"] for s in mapped]
        direction = "neutral"
        if directions:
            pos, neg = directions.count("positive"), directions.count("negative")
            direction = "positive" if pos > neg else ("negative" if neg > pos else "mixed")

        n_hits = len(kw_hits)
        confidence = round(min(0.95, 0.55 + 0.06 * n_hits + (0.1 if source_type == "official" else 0.0)), 2)

        seq += 1
        rec = {
            "event_id": f"evt-{now().strftime('%Y%m%d')}-{seq:04d}",
            "cluster_id": f"clu-{now().strftime('%Y%m%d')}-{cluster_key}",
            "event_time": event_time,
            "ingest_time": iso_now(),
            "source_type": source_type,
            "source_name": source_name,
            "source_url": cand.get("url"),
            "title": title[:120] or (str(cand.get("summary") or "")[:60]),
            "summary": strip_html(cand.get("summary") or cand.get("content") or "")[:400] or None,
            "raw_text_ref": f"data/raw/{now().strftime('%Y-%m-%d')}/event/{source_name}/{seq:04d}.json",
            "language": cand.get("language") or ("en" if re.search(r"[a-zA-Z]{4}", title) else "zh"),
            "entities": _extract_entities(text),
            "event_type": etype,
            "direction": direction,
            "intensity": intensity,
            "intensity_factors": {
                "scope_score": fac["scope_score"],
                "magnitude_score": fac["magnitude_score"],
                "credibility_score": fac["credibility_score"],
                "novelty_score": fac["novelty_score"],
                "raw_total": fac["raw_total"],
                "rules_version": fac["rules_version"],
                "x_magnitude_rank": novelty_rank,
            },
            "mapped_sectors": mapped,
            "mapped_stocks": cand.get("stocks") or None,
            "observation_window": _observation_window(event_time, "T+5"),
            "verification_metrics": _VERIFY_METRICS.get(etype, _VERIFY_METRICS["other"]),
            "confidence": confidence,
            "needs_review": bool(confidence < 0.7 or not mapped),
            "review_status": "auto",
            "flash_level": _flash_level(intensity, len(mapped)),
        }
        rec = fill_missing_keys(rec, EVENT_FIELDS)
        rec["x_keyword_hits"] = kw_hits[:10]
        events.append(rec)

    # 上限与官方保底（不再在循环里 break：先收全再按规则裁剪）
    official = [e for e in events if str(e.get("source_type")) == "official"]
    others = [e for e in events if str(e.get("source_type")) != "official"]
    keep_official = official[: max(len(official), int(official_floor))]   # 官方全留，floor 只是下限
    room = max(0, int(max_events) - len(keep_official))
    kept = keep_official + others[:room]
    skipped["truncated"] = max(0, len(events) - len(kept))
    skipped["x_cap"] = {"max_events": int(max_events), "official_floor": int(official_floor),
                        "official_total": len(official), "official_kept": len(keep_official),
                        "media_kept": len(kept) - len(keep_official),
                        "media_dropped": max(0, len(others) - room)}
    kept.sort(key=lambda r: (-(r.get("intensity") or 0), str(r.get("event_time") or "")))
    # 被上限截掉的流条目（policy 之外的唯一损失）
    stream_urls = {str(c.get("url") or "") for c in candidates
                   if str(c.get("_origin") or "") == "stream" and c.get("url")}
    st["accepted"] = sum(1 for e in kept if str(e.get("source_url") or "") in stream_urls)
    st["cap"] = max(0, st["prefiltered"] - st["accepted"])
    skipped["x_stream_stats"] = st
    return kept, skipped


def _news_candidates(cfg: Config, client: HttpClient, td: str) -> tuple[list[dict], list[str]]:
    """取新闻候选：优先当日 news 缓存/last-good，没有再抓一次（会顺带写缓存）。"""
    notes: list[str] = []
    env = None
    try:
        from ..cache import get_cache

        hit = get_cache(cfg).get("news", trade_date=td, allow_expired=True)
        if hit:
            env = hit.envelope
            notes.append(f"news_from_cache age={int(hit.age_sec)}s")
    except Exception:  # noqa: BLE001
        env = None
    if env is None:
        try:
            env = fetch_news(trade_date=td, cfg=cfg, client=client)
            notes.append("news_fetched")
        except Exception as e:  # noqa: BLE001
            notes.append(f"news_fetch_failed: {e}")
            return [], notes
    out = []
    for r in (dg(env, "records", default=[]) or []):
        out.append({
            "title": r.get("title"),
            "summary": r.get("summary") or r.get("content"),
            "url": r.get("url"),
            "event_time": r.get("publish_time"),
            "source": r.get("source"),
            "source_type": "media",
            "language": r.get("language"),
            "stocks": r.get("stocks"),
            "cluster_id": r.get("cluster_id"),
        })
    return out, notes


# GDELT 降级：连续两次 429 即冷却 30 分钟（t30）。状态仅本进程内存，跨进程不共享。
_GDELT_429 = {"count": 0, "until": 0.0}


def _gdelt_cooling() -> bool:
    import time as _t
    return _t.time() < _GDELT_429["until"]


def _gdelt_note_429() -> None:
    import time as _t
    _GDELT_429["count"] += 1
    if _GDELT_429["count"] >= 2:
        _GDELT_429["until"] = _t.time() + 1800
        _GDELT_429["count"] = 0


def _web_candidates(
    cfg: Config, client: HttpClient, source_ids: Sequence[str], queries: Sequence[str]
) -> tuple[list[dict], list[str]]:
    out: list[dict] = []
    notes: list[str] = []
    for sid in source_ids:
        if "gdelt" in sid and _gdelt_cooling():
            notes.append(f"{sid}: cooldown(30m, 连续429)")
            continue
        try:
            s = src_cfg(cfg, sid)
        except CollectorError as e:
            notes.append(str(e))
            continue
        parser = str(s.get("parser") or "rss")
        base = str(s.get("base"))
        params = dict(s.get("params") or {})
        for q in (queries or [""]):
            p = {k: (q if str(v) == "{query}" else v) for k, v in params.items()}
            res = client.get(base, source_id=sid, params=p if p else None,
                             encoding=s.get("encoding"),
                             expect="text" if parser == "rss" else "json")
            if not res.ok:
                notes.append(f"{sid}: {res.error}")
                if "gdelt" in sid and str(getattr(res, "status", "")) == "429":
                    _gdelt_note_429()
                continue
            items = _parse_gdelt(res.json) if parser == "gdelt" else _parse_rss(res.text or "")
            for it in items:
                it["source"] = sid
                it["source_type"] = str(s.get("source_type") or "media")
                it["source_name"] = s.get("label") or sid
            out.extend(items)
            notes.append(f"{sid}:{len(items)}")
    return out, notes


def _stream_items_from(extra_streams: Sequence[Mapping[str, Any]] | None) -> list[dict]:
    """把爬虫流记录转成候选形状（带 `_origin=stream` 便于统计）。"""
    out: list[dict] = []
    for rec in (extra_streams or []):
        out.append({
            "title": rec.get("title"),
            "summary": rec.get("md") or rec.get("summary") or "",
            "content": rec.get("md") or "",
            "url": rec.get("url"),
            "event_time": rec.get("published_at"),
            "source": rec.get("source_name"),
            "source_name": rec.get("source_name"),
            "source_type": rec.get("source_type") or "official",
            "language": rec.get("lang"),
            "_origin": "stream",
        })
    return out


def _stream_breakdown(env: Mapping[str, Any], items: Sequence[Mapping[str, Any]], *,
                      cfg: Config, allowed_types: Sequence[str]) -> dict:
    """三段口径（t35）：input / prefiltered / accepted + rejected_by。

    **accepted 用最终信封的 records 求交集**（按 source_url），所以无论信封来自主源还是 fixture 都成立；
    prefiltered/type_filter 只是用同一个 classifier 再数一遍（纯函数，不改判定）。
    """
    rules = get_event_rules(cfg)
    records = env.get("records") or []
    rec_urls = {str(r.get("source_url") or "") for r in records if r.get("source_url")}
    by_source: dict[str, int] = {}
    in_off = in_media = prefiltered = type_filter = 0
    for it in items:
        nm = str(it.get("source_name") or "unknown")
        by_source[nm] = by_source.get(nm, 0) + 1
        if str(it.get("source_type")) == "official":
            in_off += 1
        else:
            in_media += 1
        text = " ".join(x for x in (str(it.get("title") or ""), str(it.get("summary") or "")) if x)
        if rules.classify(text, allowed_types=allowed_types):
            prefiltered += 1
        else:
            type_filter += 1
    accepted = sum(1 for it in items if str(it.get("url") or "") in rec_urls)
    origin = str(dg(env, "x_trace", "origin", default="primary"))
    # 预筛通过却没进记录：主源路径下就是被上限截掉（cap）；降级到 fixture/last_good 时
    # 记录根本不是这批候选生成的，不能算 cap —— 记为 unattributed，避免给出错误的因果。
    dedupe = int(dg(env, "x_skipped", "dedupe", default=0) or 0)
    # 预筛通过却没进记录：主源路径下先扣掉上游已记的 dedupe，其余才算被上限截掉（cap）；
    # 降级到 fixture/last_good 时记录根本不是这批候选生成的，不能算 cap —— 记为 unattributed，
    # 避免给出错误的因果（这正是 dev 在 t35 findings F3 里指出的坑）。
    pending = max(0, prefiltered - accepted)
    cap = max(0, pending - dedupe) if origin == "primary" else 0
    unattributed = 0 if origin == "primary" else pending
    return {
        "source_name": "yf.crawl.events_crawl",
        "input": {"count": len(items), "official": in_off, "media": in_media,
                  "by_source": by_source},
        "prefiltered": {"count": prefiltered,
                        "x_note": "按 event_type 关键词能命中的条数（用同一 classifier 复算，不改判定）"},
        "accepted": int(accepted),
        "rejected_by": {"type_filter": int(type_filter), "dedupe": int(dedupe), "cap": int(cap),
                        "unattributed": int(unattributed)},
        "x_effective": bool(accepted > 0),
        "count": len(items), "official": in_off, "media": in_media,
        "by_source_type": {"official": in_off, "media": in_media},
        "x_read_path": "envelope.x_stream（不是 envelope.source.x_stream）",
        "x_env_origin": origin,
    }


def fetch_events(
    *,
    zone: str = "trump",
    trade_date: str | None = None,
    include_web: bool = True,
    cfg: Config | None = None,
    client: HttpClient | None = None,
    extra_streams: Sequence[Mapping[str, Any]] | None = None,
) -> dict:
    """事件流（entity=event）。

    extra_streams：外部爬虫（yf.crawl.events_crawl）产出的 news_stream 记录，
    形如 {title, md, url, published_at, source_name, source_type, lang}。
    这里只做**形状转换**（md → summary/正文），判定逻辑与词表一概不动。
    """
    """事件流（entity=event）。zone in {trump, ai} -> kind in {event_trump, event_ai}。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = trade_date or current_trade_date(holidays=cfg.holidays)
    kind = f"event_{zone}"
    kc = cfg.kind_cfg(f"events.{kind}")
    allowed_types = list(kc.get("event_types") or [])
    web_sources = list(kc.get("web_sources") or []) if include_web else []
    queries = list(kc.get("web_queries") or [])

    def _primary() -> SourceRun:
        news_items, notes_n = _news_candidates(cfg, client, td)
        web_items: list[dict] = []
        notes_w: list[str] = []
        if web_sources:
            web_items, notes_w = _web_candidates(cfg, client, web_sources, queries)
        stream_items: list[dict] = []
        for rec in (extra_streams or []):
            stream_items.append({
                "title": rec.get("title"),
                # 与采集侧预筛同窗口（1200 字），否则判定层只看到标题、正文关键词被截断
                "summary": (rec.get("md") or rec.get("summary") or "")[:1200],
                "content": (rec.get("md") or "")[:1200],
                "url": rec.get("url"),
                "event_time": rec.get("published_at"),
                "source": rec.get("source_name"),
                "source_name": rec.get("source_name"),
                "source_type": rec.get("source_type") or "official",
                "language": rec.get("lang"),
                "_origin": "stream",      # 只用于统计口径（t35），不影响任何判定
            })
        # 官方爬虫源排在前面：40 条上限下若放在末尾会被新闻挤掉（判定逻辑不变，只调顺序）
        candidates = list(stream_items) + list(news_items) + list(web_items)
        if not candidates:
            raise CollectorError(f"{kind}: 无候选事件（新闻与 web 源都为空）")
        # 上限与官方保底：配置优先，环境变量可临时覆盖（验收用，勿在生产常开）
        lim = dict(cfg.event_sources_limits() or {})
        max_events = int(os.environ.get("YF_EVENTS_MAX_EVENTS") or lim.get("max_events") or 40)
        official_floor = int(os.environ.get("YF_EVENTS_OFFICIAL_FLOOR")
                             or lim.get("official_floor") or 10)
        events, skipped = _build_events(candidates, cfg=cfg, zone=zone,
                                        allowed_types=allowed_types,
                                        max_events=max_events, official_floor=official_floor)
        if not events:
            raise CollectorError(f"{kind}: 候选 {len(candidates)} 条但无关键词命中（allowed={allowed_types}）")
        so = cfg.source("whitehouse_pres_rss") if web_items else {}
        return SourceRun.of(
            events,
            {"name": f"{kind}_multi", "endpoint": str(so.get("base") or "")},
            data_as_of=max((e.get("event_time") for e in events if e.get("event_time")), default=iso_now()),
            extra={"x_candidates": len(candidates), "x_news": len(news_items), "x_web": len(web_items),
                   "x_stream_count": len(stream_items),
                   "x_skipped": skipped, "x_notes": notes_n + notes_w},
            notes=[f"events={len(events)}", f"candidates={len(candidates)}",
                   f"stream_in={len(stream_items)}"],
            trade_date=td,
        )

    env = run_chain(
        kind=kind, entity="event", zone=zone,
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("event_id", "event_type", "intensity", "mapped_sectors"),
    )
    # t35：无论信封来自主源还是 fixture，都把三段口径挂上去（fixture 里没有 x_stream，
    # 直接读它会得到 None —— 这正是 t32 之后「看起来有流、其实没生效」的根源之一）。
    if extra_streams:
        try:
            items = _stream_items_from(extra_streams)
            stats = _stream_breakdown(env, items, cfg=cfg, allowed_types=allowed_types)
            env["x_stream"] = stats
            gaps_list = list(env.get("x_data_gaps") or [])
            if stats["input"]["count"] and stats["accepted"] == 0:
                gaps_list.append({
                    "field": "event.stream.accepted=0",
                    "reason": f"爬虫流 {stats['input']['count']} 条，命中 event_type 0 条"
                              f"（type_filter {stats['rejected_by']['type_filter']}、"
                              f"dedupe {stats['rejected_by']['dedupe']}、"
                              f"cap {stats['rejected_by']['cap']}）",
                    "impact": "本轮事件记录全部来自新闻/RSS，爬虫流对结论无贡献"})
            if gaps_list:
                env["x_data_gaps"] = gaps_list
        except Exception as e:  # noqa: BLE001
            env.setdefault("x_data_gaps", []).append(
                {"field": "event.stream.stats", "reason": f"{type(e).__name__}: {str(e)[:120]}"})
    return env
