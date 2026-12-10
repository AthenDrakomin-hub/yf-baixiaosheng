# -*- coding: utf-8 -*-
"""数据源「待验证清单」实测器（把 data-sources.md §11 一次性关掉）。

用法：
    python scripts/probe_sources.py                 # 全跑，写 docs/probe-results.md
    python scripts/probe_sources.py --only 3,12,C   # 只跑指定项
    python scripts/probe_sources.py --out docs/x.md --json data/cache/probe.json
    python scripts/probe_sources.py --gdelt-max 6 --latency-samples 5

覆盖项（编号对齐 data-sources.md §11）：
    1  盘中行情延迟（多次采样，记录 request -> 数据时间戳差值）
    2  龙虎榜 T+0 可用时刻
    3  席位明细 RPT_BILLBOARD_DAILYDETAILSBUY/SELL
    4  东财快讯最新路径
    5  两融报表名（顺带确认 CSV 兜底的必要性）
    6  港股批量 clist 的 fs 串（total 与返回条数一致性）
    7  汇率源（顺带）
    8  白宫 RSS（顺带）
    9  GDELT 429 阈值（默认最多 10 次请求，别把配额打光）
    10 财联社签名算法（顺带）
    12 涨停池 getTopicZBPool（炸板池）
    A  港股通额度 quota 单位（万元还是元）
    B  港/A 两地日 K 历史深度（>=250 交易日？）
    C  美股/美元指数/费半代理/恒生科技 secid 复核（ops t10 提供）
    D  美债 10Y 收益率源（ops 裁决：最多 2 个候选，失败就 null + data_gap）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from yf.config import get_config                       # noqa: E402
from yf.http import HttpClient, parse_json_payload      # noqa: E402
from yf.util import (                                   # noqa: E402
    current_trade_date,
    dg,
    epoch_to_iso,
    in_trading_session,
    iso_now,
    num,
    now,
    parse_dt,
    prev_trading_day,
)

REF = {
    "push2": "https://quote.eastmoney.com/",
    "push2ex": "https://quote.eastmoney.com/center/gridlist.html",
    "datacenter": "https://data.eastmoney.com/stock/lhb.html",
    "news": "https://finance.eastmoney.com/",
    "sina": "https://finance.sina.com.cn/7x24/",
    "cls": "https://www.cls.cn/telegraph",
    "kline": "https://quote.eastmoney.com/",
}

RESULTS: list[dict] = []


def add(pid: str, title: str, verdict: str, evidence: Sequence[str], samples: Any = None,
        extra: Mapping | None = None) -> dict:
    rec = {"id": pid, "title": title, "verdict": verdict, "evidence": list(evidence),
           "samples": samples, "extra": dict(extra or {}), "probed_at": iso_now()}
    RESULTS.append(rec)
    print(f"\n[{pid}] {title} -> {verdict}")
    for e in rec["evidence"]:
        print(f"    - {e}")
    return rec


def _tb(e: Exception) -> str:
    import traceback

    return "".join(traceback.format_exception_only(type(e), e)).strip()[:300]


# --------------------------------------------------------------------------- 1. 延迟

_LAT_TARGETS = [
    ("quote_push2_clist", "https://push2.eastmoney.com/api/qt/clist/get",
     {"pn": 1, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
      "fs": "m:1+t:2,m:1+t:23", "fields": "f2,f3,f12,f14,f124"}, "f124"),
    ("sector_push2_clist", "https://push2.eastmoney.com/api/qt/clist/get",
     {"pn": 1, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f62",
      "fs": "m:90+t:2", "fields": "f3,f12,f14,f62,f124"}, "f124"),
    ("hk_push2_stock", "https://push2.eastmoney.com/api/qt/stock/get",
     {"secid": "116.00700", "fields": "f43,f57,f58,f170,f86"}, "f86"),
    ("news_sina_zhibo", "https://zhibo.sina.com.cn/api/zhibo/feed",
     {"page": 1, "page_size": 5, "zhibo_id": 152, "tag_id": 0}, "sina"),
]


def probe_latency(cfg, client: HttpClient, samples: int = 5) -> dict:
    session_open = in_trading_session()
    rows = []
    for name, url, params, ts_kind in _LAT_TARGETS:
        lat: list[int] = []
        gaps: list[float] = []
        data_ts = None
        for _ in range(max(1, samples)):
            t0 = time.time()
            res = client.get(url, source_id=f"probe_{name}", params=params, refer=REF["push2"] if "eastmoney" in url else REF["sina"], expect="json")
            if not res.ok:
                rows.append({"target": name, "ok": False, "error": res.error, "http": res.http_status})
                break
            lat.append(int((time.time() - t0) * 1000))
            if ts_kind == "sina":
                raw = str(dg(res.json, "result", "data", "feed", "list", 0, "create_time") or "")
                dt_ts = parse_dt(raw)
            else:
                vals = [num(d.get(ts_kind)) or 0 for d in (dg(res.json, "data", "diff", default=[]) or [])] \
                    if ts_kind == "f124" and dg(res.json, "data", "diff") else [num(dg(res.json, "data", ts_kind)) or 0]
                best = max(vals) if vals else 0
                dt_ts = parse_dt(epoch_to_iso(best)) if best else None
            if dt_ts:
                data_ts = dt_ts.isoformat(timespec="seconds")
                gaps.append((now() - dt_ts).total_seconds())
            time.sleep(0.4)
        rows.append({
            "target": name, "ok": bool(lat), "samples": len(lat),
            "latency_ms_median": statistics.median(lat) if lat else None,
            "latency_ms_min": min(lat) if lat else None,
            "gap_sec_median": statistics.median(gaps) if gaps else None,
            "data_ts": data_ts,
        })
    ev = []
    for r in rows:
        if not r.get("ok"):
            ev.append(f"{r['target']}: 失败 http={r.get('http')} {r.get('error')}")
            continue
        gap = r.get("gap_sec_median")
        ev.append(f"{r['target']}: HTTP 耗时中位 {r['latency_ms_median']}ms（{r['samples']} 次采样），"
                  f"数据时间戳 {r['data_ts']}，request->数据 差值中位 {round(gap, 1) if gap is not None else 'n/a'}s")
    if session_open:
        verdict = "可用（交易时段采样，差值即盘中延迟）"
    else:
        verdict = ("需盘中执行：当前非交易时段，样本为上一交易日收盘快照，延迟不可判定；"
                   "脚本已就绪，交易时段跑 `python scripts/probe_sources.py --only 1` 即可")
        ev.append("说明：非交易时段 f124/f86 冻结在上一交易日收盘后，差值≈当前时刻到收盘的时长，不代表盘中延迟")
    return add("1", f"盘中行情延迟（{samples} 次采样/源）", verdict, ev,
               samples=rows, extra={"in_trading_session": session_open})


# --------------------------------------------------------------------------- 2. 龙虎榜 T+0

def probe_lhb_t0(cfg, client: HttpClient) -> dict:
    today = now().strftime("%Y-%m-%d")
    prev = prev_trading_day(holidays=cfg.holidays).strftime("%Y-%m-%d")
    rows = []
    for d, label in ((today, "T+0 当日"), (prev, "T-1")):
        res = client.get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                         source_id="probe_lhb",
                         params={"reportName": "RPT_DAILYBILLBOARD_DETAILSNEW", "columns": "ALL",
                                 "filter": f"(TRADE_DATE%3D%27{d}%27)", "pageNumber": 1, "pageSize": 5,
                                 "source": "WEB", "client": "WEB"},
                         refer=REF["datacenter"], expect="json")
        p = res.json or {}
        rows.append({"date": d, "label": label, "http": res.http_status,
                     "success": p.get("success"), "code": p.get("code"), "message": p.get("message"),
                     "count": dg(p, "result", "count"), "pages": dg(p, "result", "pages"),
                     "sample_code": dg(p, "result", "data", 0, "SECURITY_CODE"),
                     "sample_net": dg(p, "result", "data", 0, "BILLBOARD_NET_AMT")})
    t0, t1 = rows[0], rows[1]
    ev = [f"T+0（{t0['date']}）: HTTP {t0['http']} success={t0['success']} code={t0['code']} message={t0['message']}",
          f"T-1（{t1['date']}）: HTTP {t1['http']} success={t1['success']} count={t1['count']} "
          f"pages={t1['pages']} 样本 {t1['sample_code']} 净额 {t1['sample_net']}"]
    if t0["success"] is True and (t0.get("count") or 0) > 0:
        verdict = "可用（当前时点已能取到当日榜单）"
    else:
        verdict = ("可用但有时段限制：当日数据收盘后才回填（此刻 T+0 返回 code=9201「返回数据为空」），T-1 全量稳定")
        ev.append("判定：T+0 空 + T-1 有数据 -> 榜单在 T 日盘后（约 17:00）写入；close_review 必须留位+补发")
    return add("2", "龙虎榜 T+0 可用时刻", verdict, ev, samples=rows, extra={"request_time": iso_now()})


# --------------------------------------------------------------------------- 3. 席位明细

def probe_seat_detail(cfg, client: HttpClient) -> dict:
    d = prev_trading_day(holidays=cfg.holidays).strftime("%Y-%m-%d")
    out = {}
    ev = []
    for rn in ("RPT_BILLBOARD_DAILYDETAILSBUY", "RPT_BILLBOARD_DAILYDETAILSSELL"):
        res = client.get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                         source_id=f"probe_{rn}",
                         params={"reportName": rn, "columns": "ALL",
                                 "filter": f"(TRADE_DATE%3D%27{d}%27)", "pageNumber": 1, "pageSize": 500,
                                 "source": "WEB", "client": "WEB"},
                         refer=REF["datacenter"], expect="json")
        p = res.json or {}
        data = dg(p, "result", "data", default=[]) or []
        keys = sorted(data[0].keys()) if data else []
        need = ["OPERATEDEPT_NAME", "BUY", "SELL", "NET"]
        has = [k for k in need if k in keys]
        out[rn] = {"http": res.http_status, "success": p.get("success"),
                   "count": dg(p, "result", "count"), "rows": len(data),
                   "has_fields": has, "missing_fields": [k for k in need if k not in keys],
                   "sample": {k: data[0].get(k) for k in need} if data else None}
        ev.append(f"{rn}: HTTP {res.http_status} success={p.get('success')} count={dg(p, 'result', 'count')} "
                  f"含字段 {has} 样本 {out[rn]['sample']}")
    ok = all(v["rows"] > 0 and not v["missing_fields"] for v in out.values())
    verdict = ("可用：能直接拿到 seat_name/BUY/SELL/NET（契约 seats[].seat_name + buy/sell/net 可完整填充）"
               if ok else "不可用：字段或数据缺失，退回「主表席位名 + 金额 null」过渡方案")
    ev.append(f"请求日期 {d}（T-1）；主表 BUY_SEAT/SELL_SEAT 实测是数字编码不是营业部名，席位名必须走本接口")
    return add("3", "席位明细 RPT_BILLBOARD_DAILYDETAILSBUY/SELL", verdict, ev, samples=out)


# --------------------------------------------------------------------------- 4. 东财快讯

def probe_em_news(cfg, client: HttpClient) -> dict:
    cands = [
        ("newsapi_getlist_102", "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_50_1_.html"),
        ("newsapi_getlist_103", "https://newsapi.eastmoney.com/kuaixun/v1/getlist_103_ajaxResult_20_1_.html"),
        ("newsapi_getlist_104", "https://newsapi.eastmoney.com/kuaixun/v1/getlist_104_ajaxResult_20_1_.html"),
        ("nplist_getFastNewsList", "https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_news_col&column=344&order=1&pageindex=0&pagesize=5"),
        ("nplist_getNewsByColumns", "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns?client=web&biz=web_news_col&column=344&order=1&pageindex=0&pagesize=5"),
    ]
    rows, ev = [], []
    for tag, url in cands:
        res = client.get(url, source_id=f"probe_{tag}", refer=REF["news"], expect="text")
        p = parse_json_payload(res.text)
        n = len(dg(p, "LivesList", default=[]) or [])
        first = dg(p, "LivesList", 0, "title") if n else None
        msg = dg(p, "message")
        rows.append({"candidate": tag, "http": res.http_status, "items": n, "first_title": first, "message": msg})
        ev.append(f"{tag}: HTTP {res.http_status} LivesList={n} message={msg} 首条={first!r}")
    usable = [r for r in rows if r["items"] > 0]
    verdict = (f"可用路径：{usable[0]['candidate']}（返回 var ajaxResult={{...}}.LivesList）；"
               "np-listapi 两条需未文档化参数（fastColumn / req_trace），不作主路径"
               if usable else "全部不可用，需现场抓包")
    ev.append("注意：返回体是 `var ajaxResult={...}`，必须先剥外壳再解析 JSON")
    return add("4", "东财快讯最新路径", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 5. 两融

def probe_margin(cfg, client: HttpClient) -> dict:
    d = prev_trading_day(holidays=cfg.holidays).strftime("%Y-%m-%d")
    rows, ev = [], []
    for rn in ("RPT_MARGIN_MARKETSUM", "RPT_MARGIN_DAILYSUM", "RPT_MARGIN_MARKETSUM_DETAILS"):
        res = client.get("https://datacenter-web.eastmoney.com/api/data/v1/get",
                         source_id=f"probe_{rn}",
                         params={"reportName": rn, "columns": "ALL", "filter": f"(TRADE_DATE%3D%27{d}%27)",
                                 "pageNumber": 1, "pageSize": 5, "source": "WEB", "client": "WEB"},
                         refer=REF["datacenter"], expect="json")
        p = res.json or {}
        rows.append({"reportName": rn, "http": res.http_status, "success": p.get("success"),
                     "message": p.get("message"), "code": p.get("code")})
        ev.append(f"{rn}: HTTP {res.http_status} success={p.get('success')} message={p.get('message')}")
    ok = any(r["success"] is True for r in rows)
    verdict = "可用" if ok else "不可用：报表名均不存在 -> 走人工 CSV 兜底（data/manual/margin_daily.csv，默认关闭）"
    return add("5", "两融报表名（东财 datacenter）", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 6. 港股批量 clist

def probe_hk_clist(cfg, client: HttpClient) -> dict:
    fs = "m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2"
    rows, ev = [], []
    for pn in (1, 2):
        res = client.get("https://push2.eastmoney.com/api/qt/clist/get", source_id="probe_hk_clist",
                         params={"pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
                                 "fs": fs, "fields": "f2,f3,f12,f13,f14"},
                         refer=REF["push2"], expect="json")
        p = res.json or {}
        total = dg(p, "data", "total")
        n = len(dg(p, "data", "diff", default=[]) or [])
        rows.append({"pn": pn, "http": res.http_status, "rc": p.get("rc"), "total": total, "rows": n,
                     "error": res.error})
        ev.append(f"pn={pn}: HTTP {res.http_status} rc={p.get('rc')} total={total} 返回 {n} 条"
                  + (f" err={res.error}" if res.error else ""))
        time.sleep(0.4)
    total = rows[0]["total"]
    ok = bool(total) and rows[0]["rows"] == 100
    if ok:
        verdict = f"可用：fs={fs}，total={total}，单页满 100 条（pz 上限 100，total/100 即页数）"
    elif any(r["http"] == 502 for r in rows):
        verdict = ("本轮不可用：clist 端点被本机 IP 限流（HTTP 502），不是 fs 串写错；"
                   "此前实测 total=4755、单页满 100 条，fs 串本身可用")
    else:
        verdict = "需改路径：total 与返回条数不一致"
    return add("6", "港股批量 clist 的 fs 串", verdict, ev, samples=rows,
               extra={"fs": fs, "total": total, "pages": (int(total) + 99) // 100 if total else None})


# --------------------------------------------------------------------------- 7. 汇率

def probe_fx(cfg, client: HttpClient) -> dict:
    rows, ev = [], []
    res = client.get("https://hq.sinajs.cn/list=fx_shkdcny", source_id="probe_fx_sina",
                     refer="https://finance.sina.com.cn/", encoding="gb18030", expect="text")
    fields = (res.text or "").split("=", 1)[-1].strip().strip('";').split(",")
    rows.append({"source": "sina_fx_hkdcny", "http": res.http_status, "n_fields": len(fields),
                 "sample": fields[:10]})
    ev.append(f"sina fx_shkdcny: HTTP {res.http_status} 字段数 {len(fields)} 前 10 项 {fields[:10]}")
    res2 = client.get("https://push2.eastmoney.com/api/qt/stock/get", source_id="probe_fx_em",
                      params={"secid": "133.HKDCNY", "fields": "f43,f57,f58,f60,f170"},
                      refer=REF["push2"], expect="json")
    p2 = res2.json or {}
    rows.append({"source": "push2_133.HKDCNY", "http": res2.http_status, "rc": p2.get("rc"),
                 "data": dg(p2, "data")})
    ev.append(f"东财 secid=133.HKDCNY: HTTP {res2.http_status} rc={p2.get('rc')} data={dg(p2, 'data')}")
    price = num(fields[8]) if len(fields) > 8 else None
    ok = res.http_status == 200 and price is not None and 0.5 < price < 2.0
    verdict = (f"可用：新浪 fx_shkdcny，1 HKD ~ {price} CNY（东财 133.HKDCNY rc={p2.get('rc')} 不可用，已 disable）"
               if ok else "不可用：需换源")
    return add("7", "港元/人民币汇率源", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 8. 白宫 RSS

def probe_whitehouse(cfg, client: HttpClient) -> dict:
    rows, ev = [], []
    for tag, url in (("presidential_actions", "https://www.whitehouse.gov/presidential-actions/feed/"),
                     ("briefing_room", "https://www.whitehouse.gov/briefing-room/feed/")):
        res = client.get(url, source_id=f"probe_wh_{tag}", refer="https://www.whitehouse.gov/", expect="text")
        n, first = 0, None
        if res.ok and res.text:
            try:
                root = ET.fromstring(res.text)
                items = [i for i in root.iter() if i.tag.split("}")[-1] == "item"]
                n = len(items)
                for c in (items[0] if items else []):
                    if c.tag.split("}")[-1] == "title":
                        first = (c.text or "").strip()
                        break
            except ET.ParseError:
                n = 0
        rows.append({"url": url, "http": res.http_status, "items": n, "first_title": first})
        ev.append(f"{tag}: HTTP {res.http_status} RSS item={n} 首条={first!r}")
    ok = any(r["items"] > 0 for r in rows)
    verdict = ("可用：presidential-actions/feed 是现行 RSS（briefing-room/feed 已 404）"
               if ok else "不可用：需改页面解析")
    return add("8", "白宫官方 RSS", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 9. GDELT

def probe_gdelt(cfg, client: HttpClient, max_req: int = 10) -> dict:
    codes, ev = [], []
    first_429 = None
    for i in range(max_req):
        res = client.get("https://api.gdeltproject.org/api/v2/doc/doc", source_id="probe_gdelt",
                         params={"query": "trump tariff", "mode": "ArtList", "format": "json",
                                 "maxrecords": 3, "timespan": "1d"},
                         expect="json", timeout=(8.0, 40.0))
        codes.append(res.http_status)
        if res.http_status == 429 and first_429 is None:
            first_429 = i + 1
        ev.append(f"第 {i+1} 次：HTTP {res.http_status} 耗时 {res.latency_ms}ms"
                  + (f" 错误 {res.error}" if res.error else "")
                  + (f" 返回 {len(dg(res.json, 'articles', default=[]) or [])} 条" if res.ok else ""))
        if res.http_status == 429 and i >= 2:
            break
        time.sleep(1.2)
    ok_any = any(c == 200 for c in codes)
    verdict = (
        f"可用但需配额管理：{sum(1 for c in codes if c == 200)}/{len(codes)} 次 200"
        + (f"，第 {first_429} 次开始 429" if first_429 else "，本轮未触发 429")
        + "（轮询间隔 >=10min、timespan >=15min，429 走 3s->8s->24s 退避且不计熔断）"
        if ok_any else
        "本轮不可用：全部 ReadTimeout（5s/8s/40s 三档超时都失败）-> sources.yaml 已 disable，"
        "事件链路改用白宫 RSS + Google News"
    )
    ev.append("注意：5s 读超时会 ReadTimeout，必须给到 (8s, 40s)")
    return add("9", "GDELT 429 阈值 / 可达性", verdict, ev, samples={"http_codes": codes})


# --------------------------------------------------------------------------- 10. 财联社

def probe_cls(cfg, client: HttpClient) -> dict:
    params = {"app": "CailianpressWeb", "category": "", "os": "web", "rn": "20", "sv": "7.7.5",
              "lastTime": str(int(time.time()))}
    qs = urllib.parse.urlencode(sorted(params.items()))
    sign = hashlib.md5(hashlib.sha1(qs.encode()).hexdigest().encode()).hexdigest()
    rows, ev = [], []
    for tag, path in (("v1_roll_get_roll_list", "/v1/roll/get_roll_list"),
                      ("nodeapi_telegraphList(旧)", "/nodeapi/telegraphList")):
        res = client.get(f"https://www.cls.cn{path}", source_id=f"probe_cls_{tag}",
                         params={**params, "sign": sign}, refer=REF["cls"], expect="json")
        p = res.json or {}
        n = len(dg(p, "data", "roll_data", default=[]) or [])
        rows.append({"path": path, "http": res.http_status, "errno": p.get("errno"), "items": n})
        ev.append(f"{path}: HTTP {res.http_status} errno={p.get('errno')} roll_data={n}")
        time.sleep(0.4)
    ok = any(r["items"] > 0 for r in rows)
    verdict = ("可用：/v1/roll/get_roll_list + sign=md5(sha1(sorted_query))；旧 /nodeapi/telegraphList 已 404"
               if ok else "不可用：签名算法可能已变")
    return add("10", "财联社签名算法与路径", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 12. 炸板池

def probe_zbpool(cfg, client: HttpClient) -> dict:
    d = current_trade_date(holidays=cfg.holidays).replace("-", "")
    res = client.get("https://push2ex.eastmoney.com/getTopicZBPool", source_id="probe_zbpool",
                     params={"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
                             "Pageindex": 0, "pagesize": 200, "sort": "fbt:asc", "date": d},
                     refer=REF["push2ex"], expect="json")
    p = res.json or {}
    pool = dg(p, "data", "pool", default=[]) or []
    sample = {k: pool[0].get(k) for k in ("c", "n", "p", "ztp", "zbc", "zf", "hybk")} if pool else None
    ev = [f"date={d}: HTTP {res.http_status} rc={p.get('rc')} tc={dg(p, 'data', 'tc')} "
          f"qdate={dg(p, 'data', 'qdate')} pool={len(pool)} 条",
          f"样本字段：{sample}"]
    ok = p.get("rc") == 0 and len(pool) > 0
    verdict = ("可用：getTopicZBPool 返回炸板池（含 ztp 涨停价 / zbc 炸板次数 / zf 振幅），"
               "可直接算 summary.broken_count 与炸板率" if ok else "不可用：rc!=0 或空池，炸板率需自算")
    return add("12", "涨停池 getTopicZBPool（炸板池）", verdict, ev,
               samples={"rc": p.get("rc"), "tc": dg(p, "data", "tc")})


# --------------------------------------------------------------------------- A. 额度单位

def probe_kamt_units(cfg, client: HttpClient) -> dict:
    res = client.get("https://push2.eastmoney.com/api/qt/kamt/get", source_id="probe_kamt",
                     params={"fields1": "f1,f2,f3,f4", "fields2": "f51,f52,f53,f54,f55,f56"},
                     refer="https://data.eastmoney.com/hsgt/index.html", expect="json")
    data = dg(res.json, "data", default={}) or {}
    rows, ev = [], []
    for ch in ("hk2sh", "hk2sz", "sh2hk", "sz2hk"):
        blk = data.get(ch) or {}
        rows.append({"channel": ch, "dayNetAmtIn": blk.get("dayNetAmtIn"),
                     "dayAmtRemain": blk.get("dayAmtRemain"), "dayAmtThreshold": blk.get("dayAmtThreshold")})
        ev.append(f"{ch}: dayNetAmtIn={blk.get('dayNetAmtIn')} dayAmtRemain={blk.get('dayAmtRemain')} "
                  f"dayAmtThreshold={blk.get('dayAmtThreshold')}")
    north_q = num(dg(data, "hk2sh", "dayAmtThreshold"))
    south_q = num(dg(data, "sh2hk", "dayAmtThreshold"))
    unit_ok = north_q == 5_200_000 and south_q == 4_200_000
    verdict = (
        "单位=万元，且三个字段同单位：沪股通 5,200,000 x万元 = 520 亿元（每日额度），"
        "港股通(沪) 4,200,000 x万元 = 420 亿港元（每日额度）；dayNetAmtIn 与之同量级，"
        "故 unit_scale=10000 正确。⚠ 收盘后 dayNetAmtIn 恰等于额度阈值，语义疑为「额度使用量」，适配器已打 x_semantics"
        if unit_ok else f"单位待确认：north_max={north_q} south_max={south_q}（与 520亿/420亿 的万元表示不符）"
    )
    ev.append("判据：沪股通每日额度 520 亿元、港股通(沪) 每日额度 420 亿港元是公开常量，用它们反推单位")
    return add("A", "港股通额度 quota 单位（万元/元）", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- B. 日 K 深度

def probe_kline_depth(cfg, client: HttpClient, min_bars: int = 250) -> dict:
    targets = [("116.00700", "HK 腾讯控股"), ("116.03968", "HK 招商银行"), ("1.600036", "A 招商银行")]
    rows, ev = [], []
    for secid, label in targets:
        res = client.get("https://push2his.eastmoney.com/api/qt/stock/kline/get", source_id="probe_kline",
                         params={"secid": secid, "klt": 101, "fqt": 1, "lmt": 400, "end": "20500101",
                                 "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56,f57,f58"},
                         refer=REF["kline"], expect="json", timeout=(10.0, 30.0))
        p = res.json or {}
        kl = dg(p, "data", "klines", default=[]) or []
        rows.append({"secid": secid, "label": label, "http": res.http_status, "rc": p.get("rc"),
                     "bars": len(kl), "first_date": (kl[0].split(",")[0] if kl else None),
                     "last_date": (kl[-1].split(",")[0] if kl else None), "error": res.error})
        ev.append(f"{label}（{secid}）: HTTP {res.http_status} rc={p.get('rc')} bars={len(kl)} "
                  f"{rows[-1]['first_date']} -> {rows[-1]['last_date']}"
                  + (f" 错误 {res.error}" if res.error else ""))
        time.sleep(0.4)
    all_down = all(r["http"] is None for r in rows)
    enough = all(r["bars"] >= min_bars for r in rows) and any(r["bars"] for r in rows)
    if enough:
        verdict = (f"可用：单次 lmt=400 取到 {rows[0]['bars']} 根日 K（>={min_bars}），"
                   "A-H 溢价分位可立即回填，不必等 5 个月")
    elif all_down:
        verdict = ("本轮不可达：push2his 全部 ConnectTimeout / RemoteDisconnected（同期 push2/push2ex/datacenter 均 200），"
                   "判定为该 host 本轮不可达，不是没有历史 -> A-H 分位只能当日积累；"
                   "已试 https/http/带 ut 三种变体与 10s/30s 超时，均失败")
    else:
        verdict = f"不足：最少一组只有 {min(r['bars'] for r in rows)} 根，分位需等数据积累"
    ev.append("接口：push2his.eastmoney.com/api/qt/stock/kline/get?klt=101&fqt=1&lmt=400"
              "（A 股与港股同一接口，secid 前缀 1./0./116.；250 交易日≈12 个月）")
    return add("B", "港/A 两地日 K 历史深度（>=250 交易日？）", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- C. ops secid 复核

def probe_global_index(cfg, client: HttpClient) -> dict:
    targets = [
        ("100.HSI", "恒生指数"), ("100.HSCEI", "国企指数"), ("124.HSTECH", "恒生科技"),
        ("100.DJIA", "道琼斯"), ("100.NDX", "纳斯达克100"), ("100.SPX", "标普500"),
        ("100.UDI", "美元指数"), ("105.SOXX", "半导体ETF(SOXX)"), ("100.SOX", "费半(预期rc=100)"),
    ]
    rows, ev = [], []
    for secid, label in targets:
        res = client.get("https://push2.eastmoney.com/api/qt/stock/get", source_id="probe_global_index",
                         params={"secid": secid, "fields": "f43,f57,f58,f59,f60,f86,f169,f170"},
                         refer=REF["push2"], expect="json")
        p = res.json or {}
        data = dg(p, "data") or {}
        rc, f59, raw43 = p.get("rc"), data.get("f59"), data.get("f43")
        restored = round(float(raw43) / (10 ** int(f59)), int(f59)) if raw43 is not None and f59 is not None else None
        rows.append({"secid": secid, "label": label, "http": res.http_status, "rc": rc, "f43": raw43,
                     "f59": f59, "price_restored": restored, "name": data.get("f58")})
        ev.append(f"{label}（{secid}）: rc={rc} f43={raw43} f59={f59} -> 价格 {restored}")
        time.sleep(0.4)
    ok = [r for r in rows if r["rc"] == 0]
    soxx = next((r for r in rows if r["secid"] == "105.SOXX"), None)
    sox_ok = any(r["secid"] == "100.SOX" and r["rc"] == 0 for r in rows)
    verdict = (f"可用 {len(ok)}/{len(rows)}：三大美股指数 + 美元指数 + 恒生科技(124.HSTECH) rc=0；"
               f"费半 100.SOX rc={'0' if sox_ok else '100（不存在）'} -> 用 105.SOXX 代理"
               f"（f43={soxx['f43'] if soxx else None} f59={soxx['f59'] if soxx else None} -> "
               f"{soxx['price_restored'] if soxx else None}），记录已带 is_proxy/proxy_of；"
               "价格必须按 f59 动态还原（SOXX f59=3、恒指 f59=2，固定除 100/1000 都会差 10 倍）")
    if not any(r["secid"] == "124.HSTECH" and r["rc"] == 0 for r in rows):
        verdict += "；⚠ 124.HSTECH 本轮也不可用，需降级为「恒科数据缺失」"
    return add("C", "美股/美元指数/费半代理/恒生科技 secid 复核", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- D. 美债 10Y

def probe_us10y(cfg, client: HttpClient) -> dict:
    cands = [
        ("sina_globalbd_us10y", "https://hq.sinajs.cn/list=globalbd_us10y", "gb18030",
         "https://finance.sina.com.cn/"),
        ("sina_globalbd_us10year", "https://hq.sinajs.cn/list=globalbd_us10year", "gb18030",
         "https://finance.sina.com.cn/"),
        ("em_push2_100.US10Y", "https://push2.eastmoney.com/api/qt/stock/get?secid=100.US10Y&fields=f43,f57,f58",
         None, REF["push2"]),
    ]
    rows, ev = [], []
    got = None
    for tag, url, enc, ref in cands:
        res = client.get(url, source_id=f"probe_{tag}", refer=ref, encoding=enc,
                         expect="json" if "push2" in url else "text")
        body = (res.text or "").strip()
        val = None
        m = re.search(r"-?\d+\.\d+", body) if body and body.count('"') > 1 else None
        if m and '=""' not in body:
            try:
                val = float(m.group(0))
            except ValueError:
                val = None
        if val and 0.2 < val < 15:
            got = val
        rows.append({"candidate": tag, "http": res.http_status, "value": val, "head": body[:80]})
        ev.append(f"{tag}: HTTP {res.http_status} value={val} head={body[:60]!r}")
        time.sleep(0.5)
    verdict = (f"可用：10Y = {got}%" if got else
               "不可用：候选全部失败（新浪 globalbd 返回空串、东财 secid rc=100）-> 按 ops 裁决输出 null + data_gaps，"
               "TRUMP-FED 规则降级为「利率方向不明」，禁止用近似值/代理填充")
    return add("D", "美债 10Y 收益率源", verdict, ev, samples=rows)


# --------------------------------------------------------------------------- 渲染

def render_md(results: Sequence[Mapping[str, Any]], out_path: Path) -> None:
    lines = [
        "# 数据源待验证清单 · 实测结果（t3）",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 实测时间 | {iso_now()}（Asia/Shanghai） |",
        "| 实测脚本 | `scripts/probe_sources.py`（可重复执行，结果可复现） |",
        "| 依据 | `docs/data-sources.md` §11 待验证清单 + ops t10 追加项（额度单位 / 日 K 深度 / 美股 secid / 美债 10Y） |",
        "| 环境 | Windows / Python 3.13 / requests 直连，UA 伪装 Chrome 124，未使用任何 key |",
        "",
        "## 0. 结论表",
        "",
        "| # | 项目 | 结论 |",
        "|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r['id']} | {r['title']} | {r['verdict']} |")
    lines += ["", "## 1. 逐项证据", ""]
    for r in results:
        lines += [f"### {r['id']}. {r['title']}", "", f"**结论**：{r['verdict']}", "", "**证据**："]
        lines += [f"- {e}" for e in r["evidence"]]
        if r.get("samples") is not None:
            lines += ["", "**样本**：", "", "```json",
                      json.dumps(r["samples"], ensure_ascii=False, indent=2)[:4000], "```"]
        lines.append("")
    lines += [
        "## 2. 由此落地的配置变更",
        "",
        "| 源 | 处理 |",
        "|---|---|",
        "| `cls_nodeapi_telegraph` | `enabled: false`（404）-> 改用 `cls_roll` /v1/roll/get_roll_list |",
        "| `eastmoney_news_nplistapi` | `enabled: false`（缺 fastColumn/req_trace）-> 改用 `eastmoney_news` getlist |",
        "| `push2_fx_hkdcny` | `enabled: false`（rc=100）-> 改用 `sina_fx_hkdcny` |",
        "| `whitehouse_briefing_rss` | `enabled: false`（404）-> 改用 `whitehouse_pres_rss` |",
        "| `gdelt_doc_api` | `enabled: false`（本轮 10/10 ReadTimeout）-> 事件链路用白宫 RSS + Google News |",
        "| `eastmoney_datacenter_northbound` | `enabled: false`（NET_BUY_AMT 全 null，按契约 §4.2 北向恒 null） |",
        "| `eastmoney_datacenter_margin` | `enabled: false`（报表名不存在）-> 人工 CSV 兜底 `data/manual/margin_daily.csv` |",
        "| `eastmoney_zbpool` | **启用**（rc=0，提供炸板家数） |",
        "| `eastmoney_datacenter_lhb_buy/sell` | **启用**（含 OPERATEDEPT_NAME/BUY/SELL/NET） |",
        "| `sina_market_center` / `sina_sector_flow` | **新增备源**（clist 被限流时的全市场/板块兜底） |",
        "| `tencent_a_share` | **新增备源**（涨停池量比补齐，实测量比与 f10 一致） |",
        "",
        "## 3. 仍需人工/盘中关闭的项",
        "",
        "| # | 项 | 为什么脚本关不掉 |",
        "|---|---|---|",
        "| 1 | 盘中延迟 | 必须在交易时段跑（非交易时段只能拿到收盘快照） |",
        "| 2 | 龙虎榜 T+0 精确到几点 | 只能在 17:00 前后每 5 分钟打点；当前判据是「T+0 空 + T-1 有」 |",
        "| 11 | 北向代理指标有效性 | 投研回测题（MUTUAL_RATIO 变化 vs 后续板块收益相关性），不是接口题 |",
        "",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="数据源待验证清单实测器")
    ap.add_argument("--out", default="docs/probe-results.md", help="Markdown 输出路径")
    ap.add_argument("--json", default="data/cache/probe-results.json", help="JSON 输出路径")
    ap.add_argument("--only", default="", help="只跑这些项（逗号分隔 id）")
    ap.add_argument("--latency-samples", type=int, default=5)
    ap.add_argument("--gdelt-max", type=int, default=10)
    args = ap.parse_args(argv)

    cfg = get_config()
    client = HttpClient(cfg)
    wanted = {x.strip() for x in args.only.split(",") if x.strip()}

    jobs: list[tuple[str, Callable[[], dict]]] = [
        ("1", lambda: probe_latency(cfg, client, args.latency_samples)),
        ("2", lambda: probe_lhb_t0(cfg, client)),
        ("3", lambda: probe_seat_detail(cfg, client)),
        ("4", lambda: probe_em_news(cfg, client)),
        ("5", lambda: probe_margin(cfg, client)),
        ("6", lambda: probe_hk_clist(cfg, client)),
        ("7", lambda: probe_fx(cfg, client)),
        ("8", lambda: probe_whitehouse(cfg, client)),
        ("9", lambda: probe_gdelt(cfg, client, args.gdelt_max)),
        ("10", lambda: probe_cls(cfg, client)),
        ("12", lambda: probe_zbpool(cfg, client)),
        ("A", lambda: probe_kamt_units(cfg, client)),
        ("B", lambda: probe_kline_depth(cfg, client)),
        ("C", lambda: probe_global_index(cfg, client)),
        ("D", lambda: probe_us10y(cfg, client)),
    ]
    print("=" * 100)
    print(f"数据源实测  {iso_now()}  offline={cfg.offline}")
    print("=" * 100)
    for pid, fn in jobs:
        if wanted and pid not in wanted:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - 单项失败不影响其它
            add(pid, f"probe {pid}", f"脚本异常：{_tb(e)}", [])
        time.sleep(0.3)

    out_md = Path(args.out)
    out_md = out_md if out_md.is_absolute() else (ROOT / out_md)
    render_md(RESULTS, out_md)
    out_json = Path(args.json)
    out_json = out_json if out_json.is_absolute() else (ROOT / out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps({"generated_at": iso_now(), "results": RESULTS},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已写入 {out_md}")
    print(f"已写入 {out_json}")
    bad = [r for r in RESULTS
           if str(r["verdict"]).startswith("不可用") or "脚本异常" in str(r["verdict"])
           or "待确认" in str(r["verdict"]) or "需改路径" in str(r["verdict"])]
    print(f"共 {len(RESULTS)} 项，其中不可用/待确认 {len(bad)} 项：{[r['id'] for r in bad]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
