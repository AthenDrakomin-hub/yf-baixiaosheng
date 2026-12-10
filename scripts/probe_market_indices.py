#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_market_indices.py — 一次性源实测脚本（t10 追加项，非流水线组件）

用途
    实测东财 push2 系列接口，回答四个问题：
      1) 美股指数（道指/纳指/标普/费半）的 secid 前缀到底是什么
      2) 美元指数、美债 10Y 收益率能否取到，返回的是报价还是收益率
      3) 港股指数（恒指/恒科）与港股通额度 quota_* 的单位（万元 or 元）
      4) A-H 溢价的历史能否回填（两地日 K 是否 ≥250 交易日）

用法
    python scripts\\probe_market_indices.py            # 结果同时打印并写入 probe-result.jsonl
    python scripts\\probe_market_indices.py --out x.jsonl

说明
    - 只用 requests（已安装 2.32.x）；每个请求 25s 超时、失败重试 1 次。
    - 每条结果都记：request / http_status / rc / elapsed / fields / sample / ts。
    - 不写业务文件，只落一份 jsonl 供文档引用；不参与 run_day。
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests

CST = timezone(timedelta(hours=8))
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "*/*",
}
PUSH2 = "https://push2.eastmoney.com/api/qt"
PUSH2HIS = "https://push2his.eastmoney.com/api/qt"


def now() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def fetch(tag: str, url: str, timeout: int = 25, retries: int = 1) -> dict:
    last = None
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        try:
            r = requests.get(url, headers=UA, timeout=timeout)
            elapsed = round(time.perf_counter() - t0, 2)
            try:
                body = r.json()
            except ValueError:
                body = None
            return {
                "probe": tag, "url": url, "http_status": r.status_code,
                "elapsed_s": elapsed, "attempt": attempt + 1,
                "rc": (body or {}).get("rc") if isinstance(body, dict) else None,
                "body": body, "text_head": r.text[:400], "ts": now(),
            }
        except Exception as e:  # noqa: BLE001 - 探测脚本要记录所有异常
            last = {
                "probe": tag, "url": url, "http_status": None,
                "elapsed_s": round(time.perf_counter() - t0, 2), "attempt": attempt + 1,
                "error": f"{type(e).__name__}: {str(e)[:200]}", "ts": now(),
            }
            time.sleep(1.5)
    return last or {}


def summarize(res: dict) -> dict:
    """把响应压成「字段 + 样本值」，避免整包 JSON 污染文档。"""
    out = {"probe": res.get("probe"), "http": res.get("http_status"), "rc": res.get("rc"),
           "elapsed": res.get("elapsed_s"), "ts": res.get("ts")}
    if res.get("error"):
        out["error"] = res["error"]
        return out
    body = res.get("body") or {}
    data = body.get("data")
    if isinstance(data, dict):
        if "diff" in data and isinstance(data["diff"], list):
            rows = []
            for item in data["diff"][:20]:
                rows.append({k: item.get(k) for k in ("f12", "f13", "f14", "f2", "f3", "f124")
                             if k in item})
            out["rows"] = rows
        else:
            flat = {k: v for k, v in data.items()
                    if not isinstance(v, (dict, list))}
            out["fields"] = flat
            for key in ("diff", "klines", "pool"):
                if key in data and isinstance(data[key], list):
                    out[key] = data[key][:3]
                    out[f"{key}_len"] = len(data[key])
            for key in ("hk2sh", "hk2sz", "sh2hk", "sz2hk"):
                if key in data:
                    out[key] = data[key]
    elif data is None:
        out["data"] = None
        out["text_head"] = res.get("text_head", "")[:160]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="probe-result.jsonl")
    args = ap.parse_args()
    out_path = Path(args.out)
    lines: list[str] = []

    def emit(res: dict) -> None:
        s = summarize(res)
        line = json.dumps(s, ensure_ascii=False)
        print(line)
        lines.append(line)

    # ── 1. 美股指数 + 港股指数 + 美元/美债候选：一次批量问 16 个 secid ──────────
    candidates = [
        "100.DJIA", "100.NDX", "100.SPX", "100.SOX", "100.IXIC", "100.INX",
        "100.DJI", "100.NASDAQ", "100.HSI", "100.HSCEI", "100.HSTECH",
        "100.UDI", "100.DXY", "100.US10Y", "100.UST10Y", "100.US10YR", "124.HSI",
    ]
    url = (f"{PUSH2}/ulist.np/get?fltt=2&secids={','.join(candidates)}"
           "&fields=f1,f2,f3,f4,f12,f13,f14,f18,f124")
    emit(fetch("batch-ulist-17secids", url))

    # ── 2. 对批量命中的 secid 逐个取详情（名称 f58 / 价 f43 / 涨幅 f170 / 时间 f86）──
    for secid in ("100.DJIA", "100.NDX", "100.SPX", "100.SOX", "100.HSI", "100.HSTECH",
                  "100.UDI", "100.US10Y", "100.UST10Y"):
        url = (f"{PUSH2}/stock/get?secid={secid}"
               "&fields=f43,f44,f45,f46,f57,f58,f59,f60,f86,f169,f170,f171")
        emit(fetch(f"stock-get-{secid}", url))

    # ── 3. 港股通额度（单位争议点）────────────────────────────────────────────────
    url = (f"{PUSH2}/kamt/get?fields1=f1,f2,f3,f4"
           "&fields2=f51,f52,f53,f54,f55,f56&ut=b2884a393a59ad64002292a3e90d46a5")
    emit(fetch("kamt-get", url))

    # ── 4. A-H 历史：H 股 03968 与 A 股 600036 的日 K（lmt=300）──────────────────
    for secid, tag in (("116.03968", "kline-H-03968"), ("1.600036", "kline-A-600036")):
        url = (f"{PUSH2HIS}/stock/kline/get?secid={secid}&klt=101&fqt=1&lmt=300&end=20500101"
               "&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58")
        emit(fetch(tag, url, timeout=30))

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n写入 {out_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
