"""快讯 / 新闻适配器：财联社 + 东财快讯 + 新浪 7×24。

产出「预实体」流（pre-entity），entity = `news_stream`（扩展类型，见契约 §8）：
契约里 `event` 才是落表实体，新闻是事件的原料；events 适配器负责 news_stream -> event。
这样契约 §6「不可解释的事件只进流、不进表」才落得下去。

能力：
  * 三源归一：{news_id, source, title, summary, content, url, publish_time, ...}
  * 去重：跨源同文用 dedupe_key（标题+正文归一化前 40 字 md5），同源按 news_id
  * 时间归一：全部 ISO 8601 +08:00（源端 epoch 与 "YYYY-MM-DD HH:MM:SS" 都覆盖）
  * 实体抽取：板块词表（config/rules/sectors.yaml）+ 6 位股票代码 + 新浪 ext 关联个股

实测：财联社 `/nodeapi/telegraphList` 已 404，改用 `/v1/roll/get_roll_list` + sign；
东财 `newsapi getlist_102_ajaxResult_50_1_.html` 返回 `var ajaxResult={...}` 需剥壳；
新浪 `zhibo.sina.com.cn/api/zhibo/feed` 直接给 JSON。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
from typing import Any, Mapping, Sequence

from ..config import Config, get_config
from ..http import HttpClient, get_client, parse_json_payload
from ..mapping import map_fields
from ..rules import get_sectors
from ..util import (
    current_trade_date,
    dedupe_key as make_dedupe_key,
    dg,
    epoch_to_iso,
    fill_missing_keys,
    iso_now,
    num,
    parse_dt_iso,
    short_hash,
    strip_html,
)
from .base import CollectorError, SourceRun, fetch_json_source, list_of, run_chain, src_cfg

__all__ = ["fetch_news", "NEWS_FIELDS", "normalize_news_item"]

NEWS_FIELDS = (
    "news_id", "source", "source_type", "title", "summary", "content", "url",
    "publish_time", "publish_epoch", "ingest_time", "language", "tags", "sectors",
    "stocks", "dedupe_key", "cluster_id", "importance",
)

_CODE_RE = re.compile(r"(?<!\d)((?:60|68|00|30|83|87|43|92)\d{4})(?!\d)")


def _extract_entities(text: str, vocab) -> tuple[list[dict], list[str]]:
    """返回 (sectors[], stock_codes[])。板块靠词表，个股靠 6 位代码。"""
    sectors = vocab.match(text, limit=6)
    codes: list[str] = []
    for m in _CODE_RE.finditer(text or ""):
        c = m.group(1)
        if c not in codes:
            codes.append(c)
    return sectors, codes[:10]


def _cls_sign(params: Mapping[str, Any]) -> str:
    """财联社 sign = md5(sha1(按 key 字典序拼接的 query string))。"""
    qs = urllib.parse.urlencode(sorted((str(k), str(v)) for k, v in params.items()))
    return hashlib.md5(hashlib.sha1(qs.encode()).hexdigest().encode()).hexdigest()


def _norm_from_cls(item: Mapping[str, Any], fmap: Mapping[str, Any], source_label: str, vocab) -> dict | None:
    row = map_fields(item, fmap)
    content = strip_html(row.get("content") or row.get("summary") or "")
    title = strip_html(row.get("title") or "") or (content[:40] + ("…" if len(content) > 40 else ""))
    if not title and not content:
        return None
    publish_epoch = num(row.get("publish_epoch"))
    pt = epoch_to_iso(publish_epoch) or iso_now()
    sectors, codes = _extract_entities(f"{title} {content}", vocab)
    rec = {
        "news_id": f"cls-{row.get('news_id') or short_hash(title)}",
        "source": "cls_telegraph",
        "source_type": "media",
        "title": title[:200],
        "summary": content[:300] or None,
        "content": content or None,
        "url": row.get("url"),
        "publish_time": pt,
        "publish_epoch": int(publish_epoch) if publish_epoch else None,
        "ingest_time": iso_now(),
        "language": "zh",
        "tags": [source_label] + ([row.get("category")] if row.get("category") else []),
        "sectors": sectors,
        "stocks": codes,
        "importance": row.get("importance"),
    }
    return fill_missing_keys(rec, NEWS_FIELDS)


def _norm_from_em(item: Mapping[str, Any], fmap: Mapping[str, Any], source_label: str, vocab) -> dict | None:
    row = map_fields(item, fmap)
    title = strip_html(row.get("title") or row.get("title_sim") or "")
    summary = strip_html(row.get("summary") or "")
    if not title and not summary:
        return None
    pt = parse_dt_iso(row.get("publish_time_raw")) or iso_now()
    sectors, codes = _extract_entities(f"{title} {summary}", vocab)
    rec = {
        "news_id": f"em-{row.get('news_id') or short_hash(title)}",
        "source": "eastmoney_news",
        "source_type": "media",
        "title": (title or summary[:40])[:200],
        "summary": summary[:300] or None,
        "content": summary or title or None,
        "url": row.get("url"),
        "publish_time": pt,
        "publish_epoch": None,
        "ingest_time": iso_now(),
        "language": "zh",
        "tags": [source_label],
        "sectors": sectors,
        "stocks": codes,
        "importance": None,
    }
    return fill_missing_keys(rec, NEWS_FIELDS)


def _sina_ext_stocks(ext_raw: Any) -> list[str]:
    """新浪 ext 字段里带关联个股（JSON 字符串）。"""
    if not ext_raw:
        return []
    try:
        data = json.loads(ext_raw) if isinstance(ext_raw, str) else ext_raw
    except (json.JSONDecodeError, TypeError):
        return []
    out = []
    for s in (dg(data, "stocks", default=[]) or []):
        if isinstance(s, Mapping):
            c = s.get("stock_code") or s.get("code") or s.get("symbol")
            if c:
                out.append(str(c)[:6])
        elif isinstance(s, str):
            out.append(s[:6])
    return out[:10]


def _norm_from_sina(item: Mapping[str, Any], fmap: Mapping[str, Any], source_label: str, vocab) -> dict | None:
    row = map_fields(item, fmap)
    content = strip_html(row.get("content") or "")
    if not content:
        return None
    title = content[:60] + ("…" if len(content) > 60 else "")
    pt = parse_dt_iso(row.get("publish_time_raw")) or iso_now()
    sectors, codes = _extract_entities(content, vocab)
    for c in _sina_ext_stocks(row.get("ext_raw")):
        if c not in codes:
            codes.append(c)
    tag_names = []
    for t in (item.get("tag") or []):
        if isinstance(t, Mapping) and t.get("name"):
            tag_names.append(str(t["name"]))
    rec = {
        "news_id": f"sina-{row.get('news_id') or short_hash(content)}",
        "source": "sina_zhibo724",
        "source_type": "media",
        "title": title,
        "summary": content[:300],
        "content": content,
        "url": row.get("url"),
        "publish_time": pt,
        "publish_epoch": None,
        "ingest_time": iso_now(),
        "language": "zh",
        "tags": [source_label] + tag_names,
        "sectors": sectors,
        "stocks": codes,
        "importance": None,
    }
    return fill_missing_keys(rec, NEWS_FIELDS)


def _fetch_cls(cfg: Config, client: HttpClient) -> SourceRun:
    sid = "cls_roll"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    params = dict(s.get("params") or {})
    params["lastTime"] = str(int(time.time()))
    if (s.get("sign") or {}).get("enabled"):
        params["sign"] = _cls_sign(params)
    res = client.get(str(s.get("base")), source_id=sid, params=params,
                     encoding=s.get("encoding"), expect="json")
    if not res.ok:
        raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
    payload = res.json
    if isinstance(payload, Mapping) and payload.get("errno") not in (None, 0, "0"):
        raise CollectorError(f"{sid}: errno={payload.get('errno')} msg={payload.get('msg')}")
    items = list_of(payload, s.get("list_path") or ("data", "roll_data"))
    vocab = get_sectors(cfg)
    recs = [r for r in (_norm_from_cls(it, fmap, "财联社", vocab) for it in items if isinstance(it, Mapping)) if r]
    if not recs:
        raise CollectorError(f"{sid}: 解析 0 条")
    return SourceRun.of(recs, {"name": sid, "endpoint": s.get("base")}, data_as_of=recs[0]["publish_time"],
                        endpoint=str(s.get("base")), http_status=res.http_status,
                        latency_ms=res.latency_ms, notes=[f"items={len(recs)}"])


def _fetch_em_news(cfg: Config, client: HttpClient) -> SourceRun:
    sid = "eastmoney_news"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    res = client.get(str(s.get("base")), source_id=sid, encoding=s.get("encoding"), expect="json")
    if not res.ok:
        raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
    payload = res.json if res.json is not None else parse_json_payload(res.text)
    if not isinstance(payload, Mapping):
        raise CollectorError(f"{sid}: 返回体不是 JSON（可能是反爬页）")
    items = list_of(payload, s.get("list_path") or ("LivesList",))
    vocab = get_sectors(cfg)
    recs = [r for r in (_norm_from_em(it, fmap, "东财快讯", vocab) for it in items if isinstance(it, Mapping)) if r]
    if not recs:
        raise CollectorError(f"{sid}: 解析 0 条")
    return SourceRun.of(recs, {"name": sid, "endpoint": s.get("base")}, data_as_of=recs[0]["publish_time"],
                        endpoint=str(s.get("base")), http_status=res.http_status,
                        latency_ms=res.latency_ms, notes=[f"items={len(recs)}"])


def _fetch_sina(cfg: Config, client: HttpClient) -> SourceRun:
    sid = "sina_zhibo724"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    res = fetch_json_source(cfg, client, sid)
    if not res.ok:
        raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
    ok_code = dg(res.json, "result", "status", "code")
    if ok_code not in (None, 0):
        raise CollectorError(f"{sid}: result.status.code={ok_code}")
    items = list_of(res.json, s.get("list_path") or ("result", "data", "feed", "list"))
    vocab = get_sectors(cfg)
    recs = [r for r in (_norm_from_sina(it, fmap, "新浪7x24", vocab) for it in items if isinstance(it, Mapping)) if r]
    if not recs:
        raise CollectorError(f"{sid}: 解析 0 条")
    return SourceRun.of(recs, {"name": sid, "endpoint": s.get("base")}, data_as_of=recs[0]["publish_time"],
                        endpoint=str(s.get("base")), http_status=res.http_status,
                        latency_ms=res.latency_ms, notes=[f"items={len(recs)}"])


def _norm_from_wscn(item: Mapping[str, Any], fmap: Mapping[str, Any], source_label: str, vocab) -> dict | None:
    """华尔街见闻 7×24（captain 2026-12-10 增加，作为财联社抓取侧不可用时的快讯备源）。

    源端给 `content(html)` 与 `content_text(纯文本)`、`display_time(epoch 秒)`、`uri`、`id`；
    标题常为空，用正文前 60 字兜底，和 _norm_from_sina 的处理保持一致。
    """
    content = strip_html(str(item.get("content_text") or item.get("content") or ""))
    if not content:
        return None
    title = str(item.get("title") or item.get("highlight_title") or "").strip()
    if not title:
        title = content[:60] + ("…" if len(content) > 60 else "")
    ts = item.get("display_time")
    pt = epoch_to_iso(ts) or iso_now()
    sectors, codes = _extract_entities(content, vocab)
    for c in (item.get("fund_codes") or []):
        c = str(c)
        if c not in codes:
            codes.append(c)
    rec = {
        "news_id": f"wscn-{item.get('id') or short_hash(content)}",
        "source": "wscn_lives",
        "source_type": "media",
        "title": title,
        "summary": content[:300],
        "content": content,
        "url": item.get("uri"),
        "publish_time": pt,
        "publish_epoch": int(ts) if isinstance(ts, (int, float)) or str(ts).isdigit() else None,
        "ingest_time": iso_now(),
        "language": "zh",
        "tags": [source_label],
        "sectors": sectors,
        "stocks": codes,
        "importance": item.get("score"),
    }
    return fill_missing_keys(rec, NEWS_FIELDS)


def _fetch_wscn(cfg: Config, client: HttpClient) -> SourceRun:
    sid = "wscn_lives"
    s = src_cfg(cfg, sid)
    fmap = s.get("field_map") or {}
    res = fetch_json_source(cfg, client, sid)
    if not res.ok:
        raise CollectorError(f"{sid}: {res.error} (http={res.http_status})")
    code = dg(res.json, "code")
    if code not in (None, 0, "0", 20000, "20000"):
        raise CollectorError(f"{sid}: code={code} msg={dg(res.json, 'message')}")
    items = list_of(res.json, s.get("list_path") or ("data", "items"))
    vocab = get_sectors(cfg)
    recs = [r for r in (_norm_from_wscn(it, fmap, "华尔街见闻", vocab) for it in items if isinstance(it, Mapping)) if r]
    if not recs:
        raise CollectorError(f"{sid}: 解析 0 条")
    return SourceRun.of(recs, {"name": sid, "endpoint": s.get("base")}, data_as_of=recs[0]["publish_time"],
                        endpoint=str(s.get("base")), http_status=res.http_status,
                        latency_ms=res.latency_ms, notes=[f"items={len(recs)}"])


_FETCHERS = {
    "cls_roll": _fetch_cls,
    "eastmoney_news": _fetch_em_news,
    "sina_zhibo724": _fetch_sina,
    "wscn_lives": _fetch_wscn,
}


def _dedupe(records: Sequence[Mapping[str, Any]], *, limit: int | None = None) -> tuple[list[dict], dict]:
    """跨源去重：先按 news_id，再按 dedupe_key（同文不同源）。保留最早的那条。"""
    by_id: dict[str, dict] = {}
    by_key: dict[str, dict] = {}
    dup_ids = 0
    dup_keys = 0
    stats: dict[str, int] = {}
    for r in records:
        nid = str(r.get("news_id") or "")
        key = str(r.get("dedupe_key") or "") or make_dedupe_key(str(r.get("title") or ""), str(r.get("content") or ""))
        r["dedupe_key"] = key
        town = dict(r)
        if nid and nid in by_id:
            dup_ids += 1
            continue
        if key in by_key:
            dup_keys += 1
            prev = by_key[key]
            prev_tags = list(prev.get("tags") or [])
            for t in (town.get("tags") or []):
                if t not in prev_tags:
                    prev_tags.append(t)
            prev["tags"] = prev_tags
            prev["x_dup_sources"] = sorted(set((prev.get("x_dup_sources") or []) + [town.get("source")]))
            continue
        if nid:
            by_id[nid] = town
        by_key[key] = town
        stats[str(r.get("source"))] = stats.get(str(r.get("source")), 0) + 1
    out = list(by_key.values())
    out.sort(key=lambda r: str(r.get("publish_time") or ""), reverse=True)
    if limit:
        out = out[: int(limit)]
    # cluster_id：按 top-1 板块 + 时间片聚类，供事件侧算 novelty
    for r in out:
        sectors = r.get("sectors") or []
        top_key = (sectors[0] or {}).get("key") if sectors else "none"
        bucket = str(r.get("publish_time") or "")[:13]
        seed = "{}|{}|{}".format(top_key or "", bucket, str(r.get("title") or "")[:12])
        r["cluster_id"] = "clu-" + short_hash(seed, 8)
    return out, {"dup_by_id": dup_ids, "dup_by_key": dup_keys, "kept": len(out), "by_source": stats}


def normalize_news_item(raw: Mapping[str, Any]) -> dict:
    """给 t5/t7 测试用的最小归一化，保证字段齐全。"""
    rec = dict(raw or {})
    rec.setdefault("title", "")
    rec.setdefault("publish_time", iso_now())
    rec.setdefault("dedupe_key", make_dedupe_key(str(rec.get("title")), str(rec.get("content"))))
    rec.setdefault("sectors", [])
    rec.setdefault("stocks", [])
    return fill_missing_keys(rec, NEWS_FIELDS)


def fetch_news(
    *,
    sources: Sequence[str] | None = None,
    limit: int | None = None,
    trade_date: str | None = None,
    cfg: Config | None = None,
    client: HttpClient | None = None,
) -> dict:
    """快讯流（entity=news_stream）。三源任一成功即可；全失败走 fixture 降级。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    td = trade_date or current_trade_date(holidays=cfg.holidays)
    kc = cfg.kind_cfg("news.news")
    wanted = list(sources or kc.get("sources") or list(_FETCHERS))
    per_limit = int(kc.get("per_source_limit") or 30)
    do_dedupe = bool(kc.get("dedupe", True))

    collected: list[dict] = []
    errors: list[str] = []
    source_runs: list[SourceRun] = []
    for sid in wanted:
        fn = _FETCHERS.get(sid)
        if fn is None:
            errors.append(f"{sid}: 未实现该新闻源")
            continue
        try:
            run = fn(cfg, client)
            source_runs.append(run)
            collected.extend(run.records[:per_limit])
        except Exception as e:  # noqa: BLE001
            errors.append(f"{sid}: {type(e).__name__}: {e}"[:300])

    def _primary() -> SourceRun:
        if not collected:
            raise CollectorError("news: 所有新闻源失败 -> " + " | ".join(errors))
        recs, stats = _dedupe(collected, limit=limit or per_limit * len(wanted)) if do_dedupe else (collected, {})
        notes = [f"sources_ok={[r.source_name for r in source_runs]}", f"dedupe={stats}"]
        if errors:
            notes.append("partial_failures: " + " | ".join(errors))
        first = source_runs[0] if source_runs else None
        return SourceRun.of(
            recs,
            {"name": "news_multi",
             "endpoint": ",".join(str(cfg.source(s).get("base")) for s in wanted if cfg.source(s))},
            data_as_of=max((r.get("publish_time") for r in recs if r.get("publish_time")), default=iso_now()),
            http_status=first.http_status if first else None,
            latency_ms=sum((r.latency_ms or 0) for r in source_runs) or None,
            extra={"x_dedupe": stats, "x_source_errors": errors, "x_raw_count": len(collected)},
            notes=notes, trade_date=td,
        )

    return run_chain(
        kind="news", entity="news_stream", zone="mixed",
        primary=_primary, cfg=cfg, client=client, trade_date=td,
        required_fields=("news_id", "title", "publish_time", "source"),
    )
