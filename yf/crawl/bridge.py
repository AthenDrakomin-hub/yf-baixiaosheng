# -*- coding: utf-8 -*-
"""爬虫结果 → 采集层信封（t28）：让 `yf.engine.context` 无需改动即可消费。

桥接原则（很重要，别改成"直接返回 dict"）：
  * 字段名、类型、语义必须与 `yf.collectors` 产出的信封**完全一致**
    （schema_version / entity / zone / trade_date / batch_id / data_as_of / produced_at /
      stale / source{name,endpoint,fallback_used,http_status,latency_ms} / count / records）；
  * 爬虫特有的信息只放在 `x_` 前缀里（x_fetch_path / x_fields_missing / x_rows_selector），
    这样下游不用关心数据是接口来的还是爬来的；
  * 抓不到就是 `records=[]` + `x_data_gaps`，**不给空壳对象假装成功**。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

try:
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover
    BeautifulSoup = None  # type: ignore

from ..util import envelope as make_envelope, num, iso_now, to_int


# --------------------------------------------------------------------------- 行抽取


def _field_value(cell: Any, spec: Mapping[str, Any]) -> Any:
    """按 {sel, attr, regex, type, scale} 取一个字段。取不到返回 None（不填 0）。"""
    node = cell
    sel = spec.get("sel")
    if sel and cell is not None:
        node = cell.select_one(str(sel))
    if node is None:
        return spec.get("default")
    attr = str(spec.get("attr") or "text")
    if attr == "text":
        raw = node.get_text(" ", strip=True)
    else:
        raw = node.get(attr)
        if isinstance(raw, list):
            raw = " ".join(str(x) for x in raw)
        raw = str(raw) if raw is not None else ""
    raw = str(raw or "").strip()
    if not raw:
        return spec.get("default")
    rx = spec.get("regex")
    if rx:
        m = re.search(str(rx), raw)
        if not m:
            return spec.get("default")
        raw = m.group(1) if m.groups() else m.group(0)
    typ = str(spec.get("type") or "str")
    if typ == "float":
        v = num(raw)
        if v is None:
            return spec.get("default")
        scale = float(spec.get("scale") or 1)
        nd = spec.get("ndigits")
        v = v * scale
        return round(v, int(nd)) if nd is not None else v
    if typ == "int":
        return to_int(raw)
    return raw


def extract_rows(html: str, src: Mapping[str, Any], *, max_rows: int = 0) -> tuple[list[dict], dict]:
    """从 HTML 抽结构化行。返回 (rows, meta)。

    三种模式：
      * `row_selector` + `fields`：表格型（行情中心、榜单、两融明细）；
      * `mode_parse: links`：列表型（新闻流）——按选择器取 `<a>`，标题=文本、url=href，
        只保留文本长度 ≥ `min_title_len` 的链接，天然过滤导航；
      * `mode_parse: sina_hq`：`var hq_str_xxx="a,b,c";` 这种多行文本接口（新浪港股快照）。
    """
    if not html:
        return [], {"rows": 0, "reason": "空 HTML"}
    if BeautifulSoup is None:
        return [], {"rows": 0, "reason": "bs4 未安装"}
    soup = BeautifulSoup(html, "lxml")
    fields: Mapping[str, Mapping[str, Any]] = src.get("fields") or {}
    mode = str(src.get("mode_parse") or ("links" if src.get("link_selector") else "table"))

    rows: list[dict] = []
    if mode == "sina_hq":
        rows = _parse_sina_hq(html, src)
        return rows[:max_rows] if max_rows else rows, {"rows": len(rows), "parse_mode": "sina_hq"}

    if mode == "links":
        sel = str(src.get("link_selector") or "a")
        min_len = int(src.get("min_title_len") or 8)
        seen: set[str] = set()
        for a in soup.select(sel):
            text = a.get_text(" ", strip=True)
            href = a.get("href") or ""
            if len(text) < min_len:
                continue
            key = f"{text}|{href}"
            if key in seen:
                continue
            seen.add(key)
            rows.append({"title": text, "url": str(href), "source_name": src.get("name")})
            if max_rows and len(rows) >= max_rows:
                break
        return rows, {"rows": len(rows), "parse_mode": "links", "selector": sel}

    row_sel = str(src.get("row_selector") or "")
    nodes = soup.select(row_sel) if row_sel else []
    for node in nodes:
        rec: dict[str, Any] = {}
        for field, spec in fields.items():
            rec[field] = _field_value(node, spec if isinstance(spec, Mapping) else {"sel": spec})
        if not any(v not in (None, "") for v in rec.values()):
            continue
        rec["source_name"] = src.get("name")
        rows.append(rec)
        if max_rows and len(rows) >= max_rows:
            break
    missing = [f for f in fields if rows and all(r.get(f) in (None, "") for r in rows)]
    return rows, {"rows": len(rows), "parse_mode": "table", "selector": row_sel,
                  "fields_missing": missing}


# --------------------------------------------------------------------------- JSON / 文本接口


def _dig(obj: Any, path: str) -> Any:
    """按 `a.b.c` / `a.0.b` 取嵌套值；取不到返回 None（不抛）。"""
    cur = obj
    for part in [p for p in str(path or "").split(".") if p]:
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, Mapping):
            cur = cur.get(part)
        else:
            return None
    return cur


def extract_json_rows(payload: Any, src: Mapping[str, Any], *, max_rows: int = 0) -> tuple[list[dict], dict]:
    """从 JSON 抽行。

    `json_path` 指向**数组**节点；`row_fields` 支持两种写法：
      * 数组型（腾讯）：`{ts: 0, price: 1, volume: 2}` —— 下标取列；
      * 对象型（新浪/东财）：`{ts: day, close: close}` —— 字段名取值；
    每个字段可再给 `regex / type / scale / ndigits`。
    """
    path = str(src.get("json_path") or "")
    if src.get("x_code"):
        try:
            path = path.format(code=src["x_code"])
        except (KeyError, IndexError):
            pass
    node = _dig(payload, path)
    if not isinstance(node, list):
        return [], {"rows": 0, "reason": f"json_path={path!r} 不是数组"}
    spec: Mapping[str, Any] = src.get("row_fields") or {}
    rows: list[dict] = []
    for item in node:
        if max_rows and len(rows) >= max_rows:
            break
        rec: dict[str, Any] = {}
        # 腾讯 minute 这类接口的数组元素是**空格分隔的字符串**（"0930 2.87 76660 22001420.00"），
        # 不是 JSON 数组；这里按空白切开再按下标取，避免整列 null。
        parts = item.split() if isinstance(item, str) else None
        for name, fs in spec.items():
            f = {"attr": fs} if isinstance(fs, (int, str)) else dict(fs)
            key = f.get("attr")
            raw = None
            if isinstance(item, Mapping):
                raw = item.get(str(key))
            elif parts is not None and isinstance(key, int) and 0 <= key < len(parts):
                raw = parts[key]
            elif isinstance(item, list) and isinstance(key, int) and 0 <= key < len(item):
                raw = item[key]
            rec[name] = _coerce(raw, f)
        if src.get("code_field"):
            rec[str(src["code_field"])] = src.get("x_code")
        if any(v not in (None, "") for v in rec.values()):
            rows.append(rec)
    return rows, {"rows": len(rows), "parse_mode": "json", "json_path": path}


def _coerce(raw: Any, spec: Mapping[str, Any]) -> Any:
    if raw is None:
        return spec.get("default")
    txt = str(raw).strip()
    if not txt:
        return spec.get("default")
    rx = spec.get("regex")
    if rx:
        m = re.search(str(rx), txt)
        if not m:
            return spec.get("default")
        txt = m.group(1) if m.groups() else m.group(0)
    typ = str(spec.get("type") or "str")
    if typ == "float":
        v = num(txt)
        if v is None:
            return spec.get("default")
        scale = float(spec.get("scale") or 1)
        v = v * scale
        nd = spec.get("ndigits")
        return round(v, int(nd)) if nd is not None else v
    if typ == "int":
        return to_int(txt)
    return txt


_SINA_HQ_LINE = re.compile(r'var\s+hq_str_([\w]+)\s*=\s*"([^"]*)"')


def _parse_sina_hq(text: str, src: Mapping[str, Any]) -> list[dict]:
    """新浪 `hq.sinajs.cn/list=rt_hk00700,...` 的多行文本快照。

    港股 rt_hk* 字段（实测 00700）：0 英文名 1 中文名 2 今开 3 昨收 4 最高 5 最低 6 现价
    7 涨跌额 8 涨跌幅 9 买一 10 卖一 11 成交额 12 成交量 13 … 17 日期 18 时间。
    指数（rt_hkHSI）字段位置一致。
    """
    fields = (src.get("hq_positions") or {
        "name": 1, "open": 2, "prev_close": 3, "high": 4, "low": 5, "price": 6,
        "change": 7, "change_pct": 8, "amount": 11, "volume": 12, "date": 17, "time": 18,
    })
    rows: list[dict] = []
    for code, body in _SINA_HQ_LINE.findall(text or ""):
        parts = body.split(",")
        if len(parts) < 10:
            continue
        rec: dict[str, Any] = {"code": code.replace("rt_", ""), "x_raw_code": code}
        for name, idx in fields.items():
            try:
                rec[name] = parts[int(idx)]
            except (IndexError, ValueError):
                rec[name] = None
        for k in ("open", "prev_close", "high", "low", "price", "change", "change_pct", "amount"):
            if rec.get(k) is not None:
                rec[k] = _coerce(rec[k], {"type": "float"})
        if rec.get("volume") is not None:
            rec["volume"] = _coerce(rec["volume"], {"type": "int"})
        rows.append(rec)
    return rows


# --------------------------------------------------------------------------- 信封桥


def to_envelope(entity: str, zone: str, records: Sequence[Mapping[str, Any]], *,
                trade_date: str, source: Mapping[str, Any], fetch_path: str,
                data_as_of: str | None = None, stale: bool = True,
                gaps: Iterable[Mapping[str, Any]] = (), extras: Mapping[str, Any] | None = None) -> dict:
    """包装成与 `yf.collectors` 同构的信封。`stale` 默认 True——爬来的都是页面快照，别当实时。"""
    recs = [dict(r) for r in records]
    extra = {
        "x_fetch_path": fetch_path,
        "x_crawl": True,
        **(dict(extras or {})),
    }
    gap_list = [dict(g) for g in gaps]
    if gap_list:
        extra["x_data_gaps"] = gap_list
    return make_envelope(
        entity=entity, zone=zone, trade_date=trade_date, records=recs,
        source={"name": str(source.get("name") or "crawl"),
                "endpoint": str(source.get("url") or ""),
                "fallback_used": bool(source.get("fallback_used", fetch_path != "http")),
                "http_status": source.get("http_status"),
                "latency_ms": source.get("latency_ms")},
        data_as_of=data_as_of or iso_now(),
        stale=bool(stale),
        extra=extra,
    )


def parse_payload(text: str, src: Mapping[str, Any], *, max_rows: int = 0) -> tuple[list[dict], dict]:
    """统一入口：按 `mode_parse` 分派到 JSON / 新浪文本 / HTML 三条解析路径。

    JSON 源常见于「接口返回 {"code":0,"data":{...}}」这类；有的还会带 `_var=xxx` 前缀
    （腾讯 `min_data={...}`），这里从第一个 `{` 或 `[` 开始解析，避免为每个源写自定义壳。
    """
    mode = str(src.get("mode_parse") or "")
    if mode == "json":
        import json as _json

        t = (text or "").strip()
        i = min([x for x in (t.find("{"), t.find("[")) if x >= 0], default=-1)
        if i < 0:
            return [], {"rows": 0, "reason": "响应里没有 JSON 起始符"}
        try:
            payload = _json.loads(t[i:])
        except _json.JSONDecodeError:
            j = max(t.rfind("}"), t.rfind("]"))
            try:
                payload = _json.loads(t[i:j + 1])
            except _json.JSONDecodeError as e:
                return [], {"rows": 0, "reason": f"JSON 解析失败：{e}"}
        return extract_json_rows(payload, src, max_rows=max_rows)
    return extract_rows(text, src, max_rows=max_rows)


def parse_payload_rows(text: str, src: Mapping[str, Any], *, max_rows: int = 0) -> int:
    """只数行数（用于逐源统计，不构造完整记录）。"""
    try:
        return len(parse_payload(text, src, max_rows=max_rows)[0])
    except Exception:  # noqa: BLE001
        return 0


def rows_to_envelope(entity: str, zone: str, html: str, src: Mapping[str, Any], *,
                     trade_date: str, fetch_path: str, data_as_of: str | None = None,
                     gaps: Iterable[Mapping[str, Any]] = (), source_meta: Mapping[str, Any] | None = None,
                     max_rows: int = 0) -> tuple[dict, dict]:
    """一步到位：payload → rows → 信封。返回 (envelope, parse_meta)。"""
    rows, meta = parse_payload(html, src, max_rows=max_rows)
    extra = {"x_parse": meta, "x_source_id": src.get("name")}
    env = to_envelope(entity, zone, rows, trade_date=trade_date,
                      source={**(dict(source_meta or {})), "name": src.get("name"),
                              "url": src.get("url")},
                      fetch_path=fetch_path, data_as_of=data_as_of, gaps=gaps, extras=extra)
    return env, meta
